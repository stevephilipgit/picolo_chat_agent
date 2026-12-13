"""Persistent customer conversation and capability-token store."""

import hashlib
import hmac
import json
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class ConversationNotFound(LookupError):
    pass


class ConversationConflict(RuntimeError):
    pass


class ConversationStore:
    def __init__(self, database_path: str) -> None:
        self.database_path = database_path
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS conversations (
                conversation_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL,
                customer_id INTEGER, email TEXT NOT NULL, order_id INTEGER,
                ticket_id INTEGER NOT NULL, scenario_ticket_id INTEGER,
                status TEXT NOT NULL, latest_run_json TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                human_owner TEXT, human_owned_at TEXT
            )""")
            conversation_columns = {row[1] for row in db.execute("PRAGMA table_info(conversations)")}
            if "human_owner" not in conversation_columns:
                db.execute("ALTER TABLE conversations ADD COLUMN human_owner TEXT")
            if "human_owned_at" not in conversation_columns:
                db.execute("ALTER TABLE conversations ADD COLUMN human_owned_at TEXT")
            db.execute("""CREATE TABLE IF NOT EXISTS conversation_messages (
                message_id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
                role TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL,
                action_json TEXT, client_message_id TEXT
            )""")
            columns = {row[1] for row in db.execute("PRAGMA table_info(conversation_messages)")}
            if "client_message_id" not in columns:
                db.execute("ALTER TABLE conversation_messages ADD COLUMN client_message_id TEXT")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_conversation_client_message "
                       "ON conversation_messages(conversation_id, client_message_id) "
                       "WHERE client_message_id IS NOT NULL")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def create(self, *, customer_id: int | None, email: str, order_id: int | None,
               ticket_id: int, scenario_ticket_id: int | None = None) -> tuple[dict[str, Any], str]:
        conversation_id = secrets.token_urlsafe(18)
        token = secrets.token_urlsafe(32)
        now = self._now()
        with self._connect() as db:
            db.execute("""INSERT INTO conversations
                (conversation_id, token_hash, customer_id, email, order_id, ticket_id,
                 scenario_ticket_id, status, latest_run_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'open', NULL, ?, ?)""",
                       (conversation_id, self._hash(token), customer_id, email, order_id,
                        ticket_id, scenario_ticket_id, now, now))
        return self.get(conversation_id), token

    @staticmethod
    def _decode(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {"conversation_id": row["conversation_id"], "customer_id": row["customer_id"],
                "email": row["email"], "order_id": row["order_id"], "ticket_id": row["ticket_id"],
                "scenario_ticket_id": row["scenario_ticket_id"], "status": row["status"],
                "latest_run": json.loads(row["latest_run_json"]) if row["latest_run_json"] else None,
                "created_at": row["created_at"], "updated_at": row["updated_at"],
                "human_owner": row["human_owner"] if "human_owner" in row.keys() else None,
                "human_owned_at": row["human_owned_at"] if "human_owned_at" in row.keys() else None,
                "last_message": row["last_message"] if "last_message" in row.keys() else None,
                "latest_customer_message": row["latest_customer_message"]
                if "latest_customer_message" in row.keys() else None}

    def get(self, conversation_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM conversations WHERE conversation_id=?", (conversation_id,)).fetchone()
        return self._decode(row)

    def require_access(self, conversation_id: str, token: str | None) -> dict[str, Any]:
        record = self.get(conversation_id)
        if record is None or not token:
            raise ConversationNotFound(conversation_id)
        with self._connect() as db:
            row = db.execute("SELECT token_hash FROM conversations WHERE conversation_id=?",
                             (conversation_id,)).fetchone()
        if row is None or not hmac.compare_digest(row["token_hash"], self._hash(token)):
            # Do not distinguish an unknown conversation from another user's ID.
            raise ConversationNotFound(conversation_id)
        return record

    def append_message(self, conversation_id: str, role: str, body: str,
                       action: dict[str, Any] | None = None,
                       client_message_id: str | None = None) -> dict[str, Any]:
        now = self._now()
        with self._connect() as db:
            cursor = db.execute("INSERT OR IGNORE INTO conversation_messages"
                                "(conversation_id, role, body, created_at, action_json, client_message_id) "
                                "VALUES (?, ?, ?, ?, ?, ?)",
                                (conversation_id, role, body, now,
                                 json.dumps(action, separators=(",", ":")) if action else None,
                                 client_message_id))
            db.execute("UPDATE conversations SET updated_at=? WHERE conversation_id=?", (now, conversation_id))
            if cursor.rowcount == 0 and client_message_id:
                row = db.execute("SELECT message_id, role, body, created_at, action_json FROM conversation_messages "
                                 "WHERE client_message_id=? AND conversation_id=?",
                                 (client_message_id, conversation_id)).fetchone()
                return {"id": row["message_id"], "role": row["role"], "body": row["body"],
                        "created_at": row["created_at"],
                        "action": json.loads(row["action_json"]) if row["action_json"] else None}
            message_id = cursor.lastrowid
        return {"id": message_id, "role": role, "body": body, "created_at": now, "action": action}

    def messages(self, conversation_id: str) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM conversation_messages WHERE conversation_id=? ORDER BY message_id",
                              (conversation_id,)).fetchall()
        return [{"id": row["message_id"], "role": row["role"], "body": row["body"],
                 "created_at": row["created_at"],
                 "action": json.loads(row["action_json"]) if row["action_json"] else None,
                 "client_message_id": row["client_message_id"]} for row in rows]

    def message_by_client_id(self, conversation_id: str, client_message_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute("""SELECT * FROM conversation_messages
                WHERE conversation_id=? AND client_message_id=?""",
                             (conversation_id, client_message_id)).fetchone()
        if row is None:
            return None
        return {"id": row["message_id"], "role": row["role"], "body": row["body"],
                "created_at": row["created_at"],
                "action": json.loads(row["action_json"]) if row["action_json"] else None,
                "client_message_id": row["client_message_id"]}

    def save_run(self, conversation_id: str, status: str, run: dict[str, Any], action: dict[str, Any] | None) -> None:
        now = self._now()
        with self._connect() as db:
            db.execute("UPDATE conversations SET status=?, latest_run_json=?, updated_at=? WHERE conversation_id=?",
                       (status, json.dumps(run, separators=(",", ":")), now, conversation_id))

    def list_customer(self, customer_id: int) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM conversations WHERE customer_id=? ORDER BY updated_at DESC",
                              (customer_id,)).fetchall()
        return [self._decode(row) for row in rows if row is not None]

    def list_all(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("""SELECT c.*,
                (SELECT body FROM conversation_messages m
                 WHERE m.conversation_id=c.conversation_id ORDER BY m.message_id DESC LIMIT 1) AS last_message,
                (SELECT body FROM conversation_messages m
                 WHERE m.conversation_id=c.conversation_id AND m.role='user'
                 ORDER BY m.message_id DESC LIMIT 1) AS latest_customer_message
                FROM conversations c ORDER BY c.updated_at DESC""").fetchall()
        return [self._decode(row) for row in rows if row is not None]

    def take_over(self, conversation_id: str, operator_name: str) -> dict[str, Any]:
        now = self._now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM conversations WHERE conversation_id=?", (conversation_id,)).fetchone()
            if row is None:
                raise ConversationNotFound(conversation_id)
            if row["status"] == "human_owned":
                if (row["human_owner"] or "").casefold() == operator_name.casefold():
                    return self._decode(row)
                raise ConversationConflict("Conversation is already owned by another operator.")
            if row["status"] != "escalated":
                raise ConversationConflict("Only escalated conversations can be taken over.")
            db.execute("""UPDATE conversations SET status='human_owned', human_owner=?, human_owned_at=?,
                updated_at=? WHERE conversation_id=? AND status='escalated'""",
                       (operator_name, now, now, conversation_id))
            updated = db.execute("SELECT * FROM conversations WHERE conversation_id=?",
                                 (conversation_id,)).fetchone()
        return self._decode(updated)

    def issue_customer_tokens(self, customer_id: int) -> dict[str, str]:
        """Issue fresh short-scope capabilities after email + order verification."""
        issued: dict[str, str] = {}
        with self._connect() as db:
            rows = db.execute("SELECT conversation_id FROM conversations WHERE customer_id=?", (customer_id,)).fetchall()
            for row in rows:
                token = secrets.token_urlsafe(32)
                db.execute("UPDATE conversations SET token_hash=? WHERE conversation_id=?",
                           (self._hash(token), row[0]))
                issued[row[0]] = token
        return issued

    def reset_scenarios(self, ticket_ids: list[int]) -> None:
        if not ticket_ids:
            return
        marks = ",".join("?" for _ in ticket_ids)
        with self._connect() as db:
            ids = [row[0] for row in db.execute(
                f"SELECT conversation_id FROM conversations WHERE scenario_ticket_id IN ({marks})", ticket_ids
            ).fetchall()]
            if ids:
                id_marks = ",".join("?" for _ in ids)
                db.execute(f"DELETE FROM conversation_messages WHERE conversation_id IN ({id_marks})", ids)
                db.execute(f"DELETE FROM conversations WHERE conversation_id IN ({id_marks})", ids)

    def all_thread_ids(self) -> list[str]:
        with self._connect() as db:
            rows = db.execute("SELECT conversation_id FROM conversations").fetchall()
            return [f"conversation:{row[0]}:{turn}"
                    for row in rows
                    for turn in range(1, db.execute(
                        "SELECT COUNT(*) FROM conversation_messages WHERE conversation_id=? AND role='user'",
                        (row[0],)).fetchone()[0] + 1)]

    def reset_all(self) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM conversation_messages")
            db.execute("DELETE FROM conversations")

    def scenario_thread_ids(self, ticket_ids: list[int]) -> list[str]:
        if not ticket_ids:
            return []
        marks = ",".join("?" for _ in ticket_ids)
        with self._connect() as db:
            rows = db.execute(
                f"SELECT conversation_id FROM conversations WHERE scenario_ticket_id IN ({marks})", ticket_ids
            ).fetchall()
            found: list[str] = []
            for row in rows:
                count = db.execute("SELECT COUNT(*) FROM conversation_messages WHERE conversation_id=? AND role='user'",
                                   (row[0],)).fetchone()[0]
                found.extend(f"conversation:{row[0]}:{turn}" for turn in range(1, count + 1))
        return found
