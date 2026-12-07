import json

from fastapi import APIRouter, Header, HTTPException
from mock_server import db as store

router = APIRouter(prefix="/gorgias", tags=["Gorgias mock"])


@router.get("/tickets/{ticket_id}")
def ticket(ticket_id: int):
    result = store.get("tickets", "id", ticket_id)
    if not result:
        raise HTTPException(404, "Ticket not found")
    return result


@router.get("/customers/{customer_id}/tickets")
def customer_tickets(customer_id: int):
    return [t for t in store.all_rows("tickets") if t["customer_id"] == customer_id]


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
