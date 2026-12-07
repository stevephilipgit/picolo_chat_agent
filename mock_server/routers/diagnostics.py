from fastapi import APIRouter

from mock_server import db as store

router = APIRouter(tags=["Mock diagnostics"])


@router.get("/_calls")
def write_calls():
    return store.list_write_calls()


@router.post("/_calls/reset")
def reset_write_calls():
    store.reset_write_calls()
    return {"status": "reset"}
