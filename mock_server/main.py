from pathlib import Path
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse

from mock_server.db import database_path
from mock_server.seed import seed_database
from mock_server.call_log import WriteCallLogMiddleware
from mock_server.routers import carrier, diagnostics, gorgias, shopify, tickets, approvals

POLICY_DIR = Path(__file__).parent / "data" / "policies"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    seed_database(database_path())
    yield


app = FastAPI(title="Picolo Agent Mock APIs", version="0.2.0", lifespan=lifespan)
app.add_middleware(WriteCallLogMiddleware)
app.include_router(diagnostics.router)
app.include_router(shopify.router)
app.include_router(tickets.router)
app.include_router(approvals.router)
app.include_router(carrier.router)
app.include_router(gorgias.router)


@app.get("/policies", tags=["Policies"])
def policies():
    return [{"name": p.stem} for p in sorted(POLICY_DIR.glob("*.md"))]


@app.get("/policies/{name}", response_class=PlainTextResponse, tags=["Policies"])
def policy(name: str):
    safe_name = Path(name).name
    if safe_name != name or not safe_name.endswith(".md"):
        safe_name += ".md"
    path = POLICY_DIR / safe_name
    if not path.is_file():
        raise HTTPException(404, "Policy not found")
    return path.read_text(encoding="utf-8")
