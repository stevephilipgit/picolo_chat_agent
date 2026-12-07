from fastapi import APIRouter
from mock_server import db as store

router = APIRouter(prefix="/tickets", tags=["Tickets mock"])


@router.get("")
def list_tickets():
    return store.all_rows("tickets")


