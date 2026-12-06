import json
from fastapi import APIRouter, HTTPException
from mock_server import db as store

router = APIRouter(prefix="/approvals", tags=["Approvals mock"])


@router.get("")
def list_approvals():
    """List all pending approvals."""
    with store.connect() as db:
        rows = db.execute("SELECT * FROM approvals").fetchall()
    return [dict(row) for row in rows]


@router.post("/{approval_id}/approve")
def approve_approval(approval_id: int, body: dict):
    """Approve an approval."""
    with store.connect() as db:
        row = db.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Approval not found")
    # Update the approval status
    with store.connect() as db:
        db.execute("UPDATE approvals SET status = 'approved', approved_at = datetime('now') WHERE id = ?",
                   (approval_id,))
    return {"approval_id": approval_id, "status": "approved"}


@router.post("/{approval_id}/reject")
def reject_approval(approval_id: int, body: dict):
    """Reject an approval."""
    with store.connect() as db:
        row = db.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Approval not found")
    # Update the approval status
    with store.connect() as db:
        db.execute("UPDATE approvals SET status = 'rejected', rejected_at = datetime('now') WHERE id = ?",
                   (approval_id,))
    return {"approval_id": approval_id, "status": "rejected"}