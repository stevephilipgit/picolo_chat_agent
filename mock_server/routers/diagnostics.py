from fastapi import APIRouter

from mock_server import db as store
from mock_server.seed import seed_database

router = APIRouter(tags=["Mock diagnostics"])


@router.get("/_calls")
def write_calls():
    return store.list_write_calls()


@router.post("/_calls/reset")
def reset_write_calls():
    store.reset_write_calls()
    return {"status": "reset"}


@router.post("/_reset")
def reset_seeded_mock_data():
    """Restore the local mock sandbox to its deterministic seed state."""
    seed_database()
    return {"status": "reset"}
