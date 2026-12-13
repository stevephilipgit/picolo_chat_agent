import json
from datetime import datetime, timezone

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field
from mock_server import db as store

router = APIRouter(prefix="/gorgias", tags=["Gorgias mock"])


class NewTicket(BaseModel):
    customer_id: int | None = None
    email: str = Field(min_length=3, max_length=254)
    order_id: int | None = None
    account_authenticated: bool = False
    subject: str = Field(min_length=1, max_length=180)


class CustomerMessage(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


@router.get("/tickets/{ticket_id}")
def ticket(ticket_id: int):
    result = store.get("tickets", "id", ticket_id)
    if not result:
        raise HTTPException(404, "Ticket not found")
    return result


@router.get("/customers/{customer_id}/tickets")
def customer_tickets(customer_id: int):
    return [t for t in store.all_rows("tickets") if t["customer_id"] == customer_id]


@router.post("/tickets")
def create_ticket(body: NewTicket):
    """Create a synthetic helpdesk ticket for a customer conversation."""
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        ticket_id = max(700000, (db.execute("SELECT COALESCE(MAX(id), 0) FROM tickets").fetchone()[0] + 1))
        ticket = {"id": ticket_id, **body.model_dump(), "status": "open", "messages": [],
                  "created_at": datetime.now(timezone.utc).isoformat(), "is_customer_conversation": True}
        db.execute("INSERT INTO tickets(id, customer_id, data) VALUES (?, ?, ?)",
                   (ticket_id, body.customer_id or 0, json.dumps(ticket)))
    return ticket


@router.post("/tickets/{ticket_id}/customer-messages")
def customer_message(ticket_id: int, body: CustomerMessage,
                     idempotency_key: str = Header(alias="idempotency-key")):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        cached = db.execute("SELECT response FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
        if cached:
            return json.loads(cached["response"])
        row = db.execute("SELECT data FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Ticket not found")
        ticket = json.loads(row["data"])
        ticket.setdefault("messages", []).append({"from": "customer", "body": body.body,
                                                    "created_at": datetime.now(timezone.utc).isoformat()})
        db.execute("UPDATE tickets SET data = ? WHERE id = ?", (json.dumps(ticket), ticket_id))
        db.execute("INSERT INTO idempotency(key, response) VALUES (?, ?)",
                   (idempotency_key, json.dumps(ticket)))
    return ticket


@router.post("/tickets/{ticket_id}/messages")
def message(ticket_id: int, body: dict, idempotency_key: str | None = Header(default=None, alias="idempotency-key")):
    if idempotency_key:
        with store.connect() as db:
            cached = db.execute("SELECT response FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
        if cached:
            return json.loads(cached["response"])
    result = store.get("tickets", "id", ticket_id)
    if not result:
        raise HTTPException(404, "Ticket not found")
    result["messages"].append({"from": "support", **body})
    with store.connect() as db:
        db.execute("UPDATE tickets SET data = ? WHERE id = ?", (json.dumps(result), ticket_id))
        if idempotency_key:
            db.execute("INSERT OR REPLACE INTO idempotency(key, response) VALUES (?, ?)",
                       (idempotency_key, json.dumps(result)))
    return result


@router.post("/tickets/{ticket_id}/escalate")
def escalate(ticket_id: int, body: dict | None = None,
             idempotency_key: str | None = Header(default=None, alias="idempotency-key")):
    if idempotency_key:
        with store.connect() as db:
            cached = db.execute("SELECT response FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
        if cached:
            return json.loads(cached["response"])
    result = store.get("tickets", "id", ticket_id)
    if not result:
        raise HTTPException(404, "Ticket not found")
    result["status"] = "escalated"
    response = {"id": ticket_id, "status": "escalated", "reason": (body or {}).get("reason"),
                "summary": (body or {}).get("summary"),
                "recommended_action": (body or {}).get("recommended_action")}
    with store.connect() as db:
        db.execute("UPDATE tickets SET data = ? WHERE id = ?", (json.dumps(result), ticket_id))
        if idempotency_key:
            db.execute("INSERT OR REPLACE INTO idempotency(key, response) VALUES (?, ?)",
                       (idempotency_key, json.dumps(response)))
    return response
