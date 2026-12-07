import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

def database_path() -> str:
    return os.getenv("DATABASE_PATH", "./data/picolo.db")


@contextmanager
def connect(path: str | None = None) -> Iterator[sqlite3.Connection]:
    resolved = path or database_path()
    Path(resolved).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(resolved)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def init_db(path: str | None = None) -> None:
    with connect(path) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS customers (id INTEGER PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, customer_id INTEGER, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tickets (id INTEGER PRIMARY KEY, customer_id INTEGER, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tracking (tracking_number TEXT PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS idempotency (key TEXT PRIMARY KEY, response TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS approvals (id INTEGER PRIMARY KEY, ticket_id INTEGER, status TEXT, approved_at TEXT, rejected_at TEXT);
        CREATE TABLE IF NOT EXISTS write_calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            method TEXT NOT NULL,
            path TEXT NOT NULL,
            body TEXT NOT NULL,
            idempotency_key TEXT,
            timestamp TEXT NOT NULL
        );
        """)


def get(table: str, key_col: str, key: Any, path: str | None = None) -> dict[str, Any] | None:
    with connect(path) as db:
        row = db.execute(f"SELECT data FROM {table} WHERE {key_col} = ?", (key,)).fetchone()
    return json.loads(row["data"]) if row else None


def all_rows(table: str, path: str | None = None) -> list[dict[str, Any]]:
    with connect(path) as db:
        rows = db.execute(f"SELECT data FROM {table}").fetchall()
    return [json.loads(row["data"]) for row in rows]


def record_write_call(method: str, request_path: str, body: Any,
                      idempotency_key: str | None, timestamp: str,
                      path: str | None = None) -> None:
    with connect(path) as db:
        db.execute(
            "INSERT INTO write_calls(method, path, body, idempotency_key, timestamp) VALUES (?, ?, ?, ?, ?)",
            (method, request_path, json.dumps(body, default=str), idempotency_key, timestamp),
        )


def list_write_calls(path: str | None = None) -> list[dict[str, Any]]:
    with connect(path) as db:
        rows = db.execute(
            "SELECT id, method, path, body, idempotency_key, timestamp FROM write_calls ORDER BY id"
        ).fetchall()
    return [
        {**dict(row), "body": json.loads(row["body"])}
        for row in rows
    ]


def reset_write_calls(path: str | None = None) -> None:
    with connect(path) as db:
        db.execute("DELETE FROM write_calls")
