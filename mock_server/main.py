from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse

from mock_server.db import database_path
from mock_server.seed import seed_database
from mock_server.routers import carrier, gorgias, shopify

POLICY_DIR = Path(__file__).parent / "data" / "policies"
app = FastAPI(title="Picolo Agent Phase 0 Mock APIs", version="0.1.0")
app.include_router(shopify.router)
app.include_router(carrier.router)
app.include_router(gorgias.router)


@app.on_event("startup")
def startup() -> None:
    seed_database(database_path())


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
