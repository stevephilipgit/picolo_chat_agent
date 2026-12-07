"""HTTP API for running and inspecting the ticket agent."""
import asyncio
import os
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from agent.approvals import ApprovalConflict, ApprovalNotFound
from agent.graph import GraphRuntime

ROOT = Path(__file__).resolve().parents[1]
MAX_BODY = 64 * 1024


class ProcessRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: int


def create_app(runtime: GraphRuntime | None = None) -> FastAPI:
    app = FastAPI(title="Picolo Agent API", version="1.0")
    db_path = Path(os.getenv("AGENT_DATABASE_PATH", str(ROOT / "agent_data" / "agent.db")))
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    app.state.runtime = runtime or GraphRuntime(
        str(db_path), api_base_url=os.getenv("MOCK_API_BASE_URL", "http://127.0.0.1:8000"),
    )
    app.state.ticket_lock = asyncio.Lock()
    app.state.completed = {}
    async def fetch_ticket(ticket_id: int):
        async with httpx.AsyncClient(timeout=5) as client:
            return await client.get(
                f"{os.getenv('MOCK_API_BASE_URL', 'http://127.0.0.1:8000')}/gorgias/tickets/{ticket_id}"
            )
    app.state.fetch_ticket = fetch_ticket

    @app.middleware("http")
    async def body_limit(request: Request, call_next):
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BODY:
            return JSONResponse({"detail": "Request body too large."}, status_code=413)
        if request.method == "POST":
            body = await request.body()
            if len(body) > MAX_BODY:
                return JSONResponse({"detail": "Request body too large."}, status_code=413)
        return await call_next(request)

    @app.exception_handler(Exception)
    async def clean_error(_: Request, error: Exception):
        return JSONResponse({"detail": "Agent request failed."}, status_code=500)

    @app.get("/health")
    def health():
        return {"status": "ok", "llm_mode": os.getenv("LLM_MODE", "replay")}

    @app.post("/tickets/process")
    async def process_ticket(payload: ProcessRequest):
        ticket = payload.model_dump()
        ticket_id = payload.id
        async with app.state.ticket_lock:
            if ticket_id in app.state.completed:
                return app.state.completed[ticket_id]
            try:
                response = await app.state.fetch_ticket(ticket_id)
                if response.status_code == 200:
                    ticket = response.json()
                    ticket.update(payload.model_dump(exclude={"id"}))
                elif response.status_code != 404:
                    raise HTTPException(502, "Mock ticket service unavailable.")
                result = await asyncio.wait_for(
                    run_in_threadpool(app.state.runtime.process, ticket),
                    timeout=float(os.getenv("AGENT_PROCESS_TIMEOUT_SECONDS", "60")),
                )
            except asyncio.TimeoutError:
                raise HTTPException(504, "Ticket processing timed out.") from None
            except HTTPException:
                raise
            except (ValueError, TypeError):
                raise HTTPException(422, "Invalid ticket payload.") from None
            response_body = result.model_dump(mode="json")
            app.state.completed[ticket_id] = response_body
            return response_body

    @app.get("/tickets")
    async def tickets():
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                response = await client.get(f"{os.getenv('MOCK_API_BASE_URL', 'http://127.0.0.1:8000')}/tickets")
                response.raise_for_status()
                tickets = response.json()
                demos = [ticket for ticket in tickets if ticket.get("is_demo")]
                normal = [ticket for ticket in tickets if not ticket.get("is_demo")]
                return {"tickets": normal, "demo_tickets": demos}
        except httpx.HTTPError:
            raise HTTPException(502, "Mock ticket service unavailable.") from None

    @app.get("/mock/calls")
    async def mock_calls():
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                response = await client.get(f"{os.getenv('MOCK_API_BASE_URL', 'http://127.0.0.1:8000')}/_calls")
                response.raise_for_status()
                return response.json()
        except httpx.HTTPError:
            raise HTTPException(502, "Mock call log is unavailable.") from None

    @app.get("/tickets/{ticket_id}/trace")
    async def trace(ticket_id: int):
        entries = await run_in_threadpool(app.state.runtime.trace, ticket_id)
        if not entries:
            raise HTTPException(404, "Ticket trace not found.")
        return {"ticket_id": ticket_id, "nodes": [
            {"node": entry.node, "input_summary": entry.input_summary,
             "output_summary": entry.output_summary, "model": entry.model,
             "tokens": entry.tokens, "latency_ms": entry.latency_ms,
             "branch_taken": entry.branch_taken,
             "rule_fired": entry.rule_fired,
             "error": entry.error}
            for entry in entries
        ]}

    @app.get("/approvals")
    def approvals():
        return [item.model_dump(mode="json") for item in app.state.runtime.approval_store.list_pending()]

    async def decide_approval(approval_id: str, approved: bool):
        store = app.state.runtime.approval_store
        try:
            record = store.get(approval_id)
            if record.status != "pending":
                raise ApprovalConflict(f"Approval is already {record.status}.")
            decided = store.decide(approval_id, "approved" if approved else "rejected", "api")
            if approved:
                result = await run_in_threadpool(app.state.runtime.resume_approval, record.ticket_id, {
                    "status": "approved", "approver": "api", "timestamp": decided.updated_at.isoformat(),
                })
                current_record = store.get(approval_id)
                if result.approval.status == "invalidated" and current_record.status == "approved":
                    store.invalidate(approval_id, "Approval invalidated after re-validation.")
                    current_record = store.get(approval_id)
                if current_record.status == "invalidated":
                    return JSONResponse({"detail": "Approval invalidated after re-validation."}, status_code=409)
            else:
                await run_in_threadpool(app.state.runtime.resume_approval, record.ticket_id, {
                    "status": "rejected", "approver": "api", "timestamp": decided.updated_at.isoformat(),
                })
            return store.get(approval_id).model_dump(mode="json")
        except ApprovalNotFound:
            raise HTTPException(404, "Approval not found.") from None
        except ApprovalConflict as error:
            raise HTTPException(409, str(error)) from None

    @app.post("/approvals/{approval_id}/approve")
    async def approve(approval_id: str):
        return await decide_approval(approval_id, True)

    @app.post("/approvals/{approval_id}/reject")
    async def reject(approval_id: str):
        return await decide_approval(approval_id, False)

    @app.get("/evals/scorecard")
    def scorecard():
        path = ROOT / "evals" / "scorecard.json"
        if not path.exists():
            raise HTTPException(404, "Scorecard has not been generated.")
        import json
        return json.loads(path.read_text(encoding="utf-8"))

    ui = ROOT / "ui"
    if ui.is_dir():
        app.mount("/ui", StaticFiles(directory=ui, html=True), name="ui")
    return app


app = create_app()
