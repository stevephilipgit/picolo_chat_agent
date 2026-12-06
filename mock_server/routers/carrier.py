from fastapi import APIRouter, HTTPException
from mock_server import db as store

router = APIRouter(prefix="/carrier", tags=["Carrier mock"])


@router.get("/tracking/{tracking_no}")
def tracking(tracking_no: str):
    result = store.get("tracking", "tracking_number", tracking_no)
    if not result:
        raise HTTPException(404, "Tracking number not found")
    return result
