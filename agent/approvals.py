"""Persistent approval queue backed by the project's SQLite database."""

import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel


class ApprovalRecord(BaseModel):
    approval_id: str
    ticket_id: int
    thread_id: str
    status: str
    resolution: str
    summary: str
    recommended_action: str
    idempotency_key: str
    created_at: datetime
    updated_at: datetime
    approver: str | None = None


class ApprovalNotFound(LookupError):
    pass


class ApprovalConflict(RuntimeError):
    pass


class ApprovalStore:
    def __init__(self, database_path: str) -> None:
        self.database_path = database_path
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS approvals (
                    approval_id TEXT PRIMARY KEY,
                    ticket_id INTEGER NOT NULL,
                    thread_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    resolution TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    recommended_action TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    approver TEXT
                )
            """)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def ensure_pending(
        self, ticket_id: int, resolution: str, summary: str,
        recommended_action: str, idempotency_key: str, thread_id: str | None = None,
    ) -> ApprovalRecord:
        now = datetime.now(timezone.utc).isoformat()
        graph_thread_id = thread_id or str(ticket_id)
        with self._connect() as db:
            existing = db.execute(
                "SELECT * FROM approvals WHERE thread_id = ? AND status IN ('pending', 'approved', 'rejected') "
                "ORDER BY created_at DESC LIMIT 1",
                (graph_thread_id,),
            ).fetchone()
            if existing:
                return self._record(existing)
            record = ApprovalRecord(
                approval_id=uuid.uuid4().hex,
                ticket_id=ticket_id,
                thread_id=graph_thread_id,
                status="pending",
                resolution=resolution,
                summary=summary,
                recommended_action=recommended_action,
                idempotency_key=idempotency_key,
                created_at=datetime.fromisoformat(now),
                updated_at=datetime.fromisoformat(now),
            )
            db.execute(
                "INSERT INTO approvals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (record.approval_id, record.ticket_id, record.thread_id, record.status,
                 record.resolution, record.summary, record.recommended_action,
                 record.idempotency_key, now, now, None),
            )
            return record

    def get(self, approval_id: str) -> ApprovalRecord:
        with self._connect() as db:
            row = db.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
        if row is None:
            raise ApprovalNotFound(approval_id)
        return self._record(row)

    def list_pending(self) -> list[ApprovalRecord]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM approvals WHERE status = 'pending' ORDER BY created_at").fetchall()
        return [self._record(row) for row in rows]

    def decide(self, approval_id: str, status: str, approver: str) -> ApprovalRecord:
        if status not in {"approved", "rejected"}:
            raise ValueError("Approval status must be approved or rejected.")
        timestamp = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE approvals SET status = ?, approver = ?, updated_at = ? "
                "WHERE approval_id = ? AND status = 'pending'",
                (status, approver, timestamp, approval_id),
            )
            if cursor.rowcount != 1:
                row = db.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
                if row is None:
                    raise ApprovalNotFound(approval_id)
                raise ApprovalConflict(f"Approval is already {row['status']}.")
            row = db.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
        return self._record(row)

    def invalidate(self, approval_id: str, reason: str) -> None:
        timestamp = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute(
                "UPDATE approvals SET status = 'invalidated', updated_at = ?, summary = ? "
                "WHERE approval_id = ? AND status = 'approved'",
                (timestamp, reason, approval_id),
            )

    def reset_tickets(self, ticket_ids: list[int]) -> None:
        if not ticket_ids:
            return
        marks = ",".join("?" for _ in ticket_ids)
        with self._connect() as db:
            db.execute(f"DELETE FROM approvals WHERE ticket_id IN ({marks})", ticket_ids)

    def reset_all(self) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM approvals")

    @staticmethod
    def _record(row: sqlite3.Row) -> ApprovalRecord:
        return ApprovalRecord(
            approval_id=row["approval_id"],
            ticket_id=row["ticket_id"],
            thread_id=row["thread_id"],
            status=row["status"],
            resolution=row["resolution"],
            summary=row["summary"],
            recommended_action=row["recommended_action"],
            idempotency_key=row["idempotency_key"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            approver=row["approver"],
        )
