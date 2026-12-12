"""Durable per-ticket API run status and response cache."""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class RunStore:
    def __init__(self, database_path: str) -> None:
        self.database_path = database_path
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS ticket_runs (
                    ticket_id INTEGER PRIMARY KEY,
                    status TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    response_json TEXT,
                    error TEXT,
                    updated_at TEXT NOT NULL
                )
            """)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _decode(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "ticket_id": row["ticket_id"], "status": row["status"], "mode": row["mode"],
            "response": json.loads(row["response_json"]) if row["response_json"] else None,
            "error": row["error"], "updated_at": row["updated_at"],
        }

    def get(self, ticket_id: int) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM ticket_runs WHERE ticket_id = ?", (ticket_id,)).fetchone()
        return self._decode(row)

    def begin(self, ticket_id: int, mode: str) -> bool:
        """Reserve a ticket once. The primary key arbitrates cross-process races."""
        with self._connect() as db:
            cursor = db.execute(
                "INSERT OR IGNORE INTO ticket_runs(ticket_id, status, mode, updated_at) VALUES (?, 'running', ?, ?)",
                (ticket_id, mode, self._now()),
            )
            return cursor.rowcount == 1

    def save(self, ticket_id: int, status: str, mode: str, response: dict[str, Any] | None = None,
             error: str | None = None) -> dict[str, Any]:
        now = self._now()
        response_json = json.dumps(response, separators=(",", ":"), ensure_ascii=False) if response is not None else None
        with self._connect() as db:
            db.execute(
                "INSERT INTO ticket_runs(ticket_id, status, mode, response_json, error, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(ticket_id) DO UPDATE SET "
                "status=excluded.status, mode=excluded.mode, response_json=excluded.response_json, "
                "error=excluded.error, updated_at=excluded.updated_at",
                (ticket_id, status, mode, response_json, error, now),
            )
        return self.get(ticket_id)  # type: ignore[return-value]

    def delete_if_running(self, ticket_id: int) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM ticket_runs WHERE ticket_id = ? AND status = 'running'", (ticket_id,))

    def is_running(self, ticket_id: int) -> bool:
        record = self.get(ticket_id)
        return bool(record and record["status"] == "running")

    def reset(self, ticket_ids: list[int]) -> None:
        if not ticket_ids:
            return
        marks = ",".join("?" for _ in ticket_ids)
        with self._connect() as db:
            db.execute(f"DELETE FROM ticket_runs WHERE ticket_id IN ({marks})", ticket_ids)

    def running_ticket_ids(self) -> list[int]:
        with self._connect() as db:
            return [int(row[0]) for row in db.execute(
                "SELECT ticket_id FROM ticket_runs WHERE status='running'").fetchall()]

    def reset_all(self) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM ticket_runs")
