import json
from fastapi import APIRouter, HTTPException
from mock_server import db as store

router = APIRouter(prefix="/tickets", tags=["Tickets mock"])


@router.get("")
def list_tickets():
    return store.all_rows("tickets")


@router.post("/process")
def process_ticket(body: dict):
    """Process a ticket through the policy pipeline."""
    ticket_id = body.get("ticket_id")
    if not ticket_id:
        raise HTTPException(400, "Missing ticket_id")
    ticket = store.get("tickets", "id", ticket_id)
    if not ticket:
        raise HTTPException(404, "Ticket not found")
    # Insert approval entry
    with store.connect() as db:
        db.execute("INSERT INTO approvals (ticket_id, status) VALUES (?, 'pending')", (ticket_id,))
    return ticket


@router.get("/{ticket_id}/trace")
def ticket_trace(ticket_id: int):
    """Get the audit trace for a processed ticket."""
    from mock_server.db import connect
    path = store.database_path() if hasattr(store, 'database_path') else None
    with connect(path) as db:
        row = db.execute("SELECT data FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Ticket not found")
    ticket_data = json.loads(row["data"])
    # Return the ticket with its current state
    return {"ticket_id": ticket_id, "data": ticket_data}
