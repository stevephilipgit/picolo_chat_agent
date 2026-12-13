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
        CREATE TABLE IF NOT EXISTS products (id INTEGER PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS account_credentials (customer_id INTEGER PRIMARY KEY, salt TEXT NOT NULL, password_hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS account_sessions (token_hash TEXT PRIMARY KEY, customer_id INTEGER NOT NULL, expires_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS order_status_history (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL, old_status TEXT, new_status TEXT NOT NULL, actor TEXT NOT NULL, changed_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS idempotency (key TEXT PRIMARY KEY, response TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS replacement_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            replacement_product_id INTEGER,
            status TEXT NOT NULL DEFAULT 'requested',
            created_at TEXT NOT NULL,
            idempotency_key TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS write_calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            method TEXT NOT NULL,
            path TEXT NOT NULL,
            body TEXT NOT NULL,
            idempotency_key TEXT,
            timestamp TEXT NOT NULL
        );
        """)


def _normalize_order(value: dict[str, Any] | None) -> dict[str, Any] | None:
    """Present cancellation as the canonical order state, including legacy rows."""
    if value and value.get("cancelled"):
        value = dict(value)
        value["status"] = "cancelled"
    return value


def get(table: str, key_col: str, key: Any, path: str | None = None) -> dict[str, Any] | None:
    with connect(path) as db:
        row = db.execute(f"SELECT data FROM {table} WHERE {key_col} = ?", (key,)).fetchone()
    value = json.loads(row["data"]) if row else None
    if table == "orders" and value and value.get("deleted_at"):
        return None
    return _normalize_order(value) if table == "orders" else value


def all_rows(table: str, path: str | None = None) -> list[dict[str, Any]]:
    with connect(path) as db:
        rows = db.execute(f"SELECT data FROM {table}").fetchall()
    values = [json.loads(row["data"]) for row in rows]
    if table == "orders":
        values = [_normalize_order(value) for value in values if not value.get("deleted_at")]
    return values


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
