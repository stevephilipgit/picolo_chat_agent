"""Demo customer accounts and order-status controls for the local POC."""
import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from mock_server import db as store

router = APIRouter(prefix="/shopify", tags=["Demo accounts and orders"])
STATUSES = ("placed", "processing", "shipped", "out_for_delivery", "delivered", "cancelled", "returned")
FORWARD = {"placed": {"processing", "cancelled"}, "processing": {"shipped", "cancelled"},
           "shipped": {"out_for_delivery", "delivered", "returned"},
           "out_for_delivery": {"delivered", "returned"}, "delivered": {"returned"},
           "cancelled": set(), "returned": set()}


class AccountPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=100)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().casefold()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address.")
        return value


def _profile(customer_id: int) -> dict:
    return store.get("customers", "id", customer_id) or {}


def _session(token: str | None) -> dict:
    if not token:
        raise HTTPException(401, "Please log in to view your account.")
    digest = hashlib.sha256(token.encode()).hexdigest()
    with store.connect() as db:
        row = db.execute("SELECT customer_id, expires_at FROM account_sessions WHERE token_hash=?", (digest,)).fetchone()
        if not row or datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
            if row:
                db.execute("DELETE FROM account_sessions WHERE token_hash=?", (digest,))
            raise HTTPException(401, "Your session has expired. Please log in again.")
    return _profile(int(row["customer_id"]))


def _new_session(customer_id: int) -> str:
    token = secrets.token_urlsafe(32)
    with store.connect() as db:
        db.execute("INSERT INTO account_sessions VALUES (?, ?, ?)",
                   (hashlib.sha256(token.encode()).hexdigest(), customer_id,
                    (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()))
    return token


@router.post("/accounts/register")
def register(payload: AccountPayload):
    salt = secrets.token_bytes(16)
    password_hash = hashlib.scrypt(payload.password.encode(), salt=salt, n=2**14, r=8, p=1).hex()
    with store.connect() as db:
        customer_row = next((row for row in db.execute("SELECT id, data FROM customers")
                             if json.loads(row["data"])["email"].casefold() == payload.email), None)
        if customer_row:
            customer_id = int(customer_row["id"])
            customer = json.loads(customer_row["data"])
            if db.execute("SELECT 1 FROM account_credentials WHERE customer_id=?", (customer_id,)).fetchone():
                raise HTTPException(409, "An account already exists for this email. Please log in.")
        else:
            customer_id = int(db.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM customers").fetchone()[0])
            parts = (payload.name or payload.email.split("@", 1)[0]).strip().split(maxsplit=1)
            customer = {"id": customer_id, "email": payload.email,
                        "first_name": parts[0], "last_name": parts[1] if len(parts) > 1 else ""}
            db.execute("INSERT INTO customers(id, data) VALUES (?, ?)", (customer_id, json.dumps(customer)))
        db.execute("INSERT INTO account_credentials VALUES (?, ?, ?)",
                   (customer_id, salt.hex(), password_hash))
    return {"customer": customer, "access_token": _new_session(customer_id)}


@router.post("/accounts/login")
def login(payload: AccountPayload):
    with store.connect() as db:
        row = next((row for row in db.execute("SELECT c.id, c.data, a.salt, a.password_hash FROM customers c JOIN account_credentials a ON a.customer_id=c.id")
                    if json.loads(row["data"])["email"].casefold() == payload.email), None)
    if not row:
        raise HTTPException(401, "Email or password is incorrect.")
    candidate = hashlib.scrypt(payload.password.encode(), salt=bytes.fromhex(row["salt"]), n=2**14, r=8, p=1).hex()
    if not secrets.compare_digest(candidate, row["password_hash"]):
        raise HTTPException(401, "Email or password is incorrect.")
    return {"customer": json.loads(row["data"]), "access_token": _new_session(int(row["id"]))}


@router.get("/accounts/me")
def me(authorization: str | None = Header(default=None)):
    profile = _session(authorization.removeprefix("Bearer ") if authorization else None)
    return {key: profile.get(key) for key in ("id", "email", "first_name", "last_name")}


@router.get("/accounts/me/orders")
def my_orders(authorization: str | None = Header(default=None)):
    profile = _session(authorization.removeprefix("Bearer ") if authorization else None)
    orders = [order for order in store.all_rows("orders") if order.get("customer_id") == profile["id"]]
    orders.sort(key=lambda order: str(order.get("created_at") or ""), reverse=True)
    return orders[:10]


@router.get("/operator/orders")
def operator_orders():
    return store.all_rows("orders")


@router.delete("/operator/orders/{order_id}")
def delete_operator_order(order_id: int):
    now = datetime.now(timezone.utc).isoformat()
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT data FROM orders WHERE id=?", (order_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Order not found.")
        order = json.loads(row["data"])
        if order.get("deleted_at"):
            raise HTTPException(404, "Order not found.")
        order["deleted_at"] = now
        db.execute("UPDATE orders SET data=? WHERE id=?", (json.dumps(order), order_id))
        if order.get("tracking_number"):
            db.execute("DELETE FROM tracking WHERE tracking_number=?", (order["tracking_number"],))
        db.execute("DELETE FROM replacement_requests WHERE order_id=?", (order_id,))
    return {"order_id": order_id, "deleted": True}


class StatusPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str


@router.patch("/operator/orders/{order_id}/status")
def set_order_status(order_id: int, payload: StatusPayload, x_operator_name: str = Header(default="Support Team")):
    status = payload.status.strip().casefold()
    if status not in STATUSES:
        raise HTTPException(422, "Unknown order status.")
    actor = x_operator_name.strip()[:100] or "Support Team"
    now = datetime.now(timezone.utc).isoformat()
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT data FROM orders WHERE id=?", (order_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Order not found.")
        order = json.loads(row["data"])
        if order.get("deleted_at"):
            raise HTTPException(404, "Order not found.")
        old = ("cancelled" if order.get("cancelled") else order.get("status") or
               ("delivered" if order.get("tracking_status") == "delivered" else
                "shipped" if order.get("fulfillment_status") == "fulfilled" else "processing"))
        if order.get("cancelled") and status != "cancelled":
            raise HTTPException(409, "Cancelled orders cannot move back into fulfillment.")
        if order.get("cancelled") and status == "cancelled":
            previous = order.get("status")
            order["status"] = old
            order.setdefault("cancelled_at", now)
            order.setdefault("status_updated_at", now)
            db.execute("UPDATE orders SET data=? WHERE id=?", (json.dumps(order), order_id))
            if previous != "cancelled":
                db.execute(
                    "INSERT INTO order_status_history(order_id, old_status, new_status, actor, changed_at) "
                    "VALUES (?, ?, 'cancelled', ?, ?)", (order_id, previous or old, actor, now),
                )
            return order
        if status == old and order.get("status") == status:
            return order
        if status != old and status not in FORWARD.get(old, set()):
            raise HTTPException(409, f"Cannot change order status from {old} to {status}.")
        order["status"] = status
        order["status_updated_at"] = now
        if status in {"shipped", "out_for_delivery", "delivered", "returned"}:
            order["fulfillment_status"] = "fulfilled"
        elif status in {"placed", "processing"}:
            order["fulfillment_status"] = "unfulfilled"
        if status == "cancelled":
            order["cancelled"] = True
            order["cancelled_at"] = now
        order["tracking_status"] = status
        db.execute("UPDATE orders SET data=? WHERE id=?", (json.dumps(order), order_id))
        db.execute("INSERT INTO order_status_history(order_id, old_status, new_status, actor, changed_at) VALUES (?, ?, ?, ?, ?)",
                   (order_id, old, status, actor, now))
        tracking_number = order.get("tracking_number")
        tracking = db.execute("SELECT data FROM tracking WHERE tracking_number=?", (tracking_number,)).fetchone()
        if tracking:
            data = json.loads(tracking["data"])
            data["status"] = status
            data.setdefault("events", []).append({"status": status, "message": f"Order status updated to {status.replace('_', ' ')}.", "timestamp": now})
            db.execute("UPDATE tracking SET data=? WHERE tracking_number=?", (json.dumps(data), tracking_number))
    return order


@router.get("/operator/orders/{order_id}/history")
def order_status_history(order_id: int):
    with store.connect() as db:
        rows = db.execute("SELECT old_status, new_status, actor, changed_at FROM order_status_history WHERE order_id=? ORDER BY id", (order_id,)).fetchall()
    return [dict(row) for row in rows]
