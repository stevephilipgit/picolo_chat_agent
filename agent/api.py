"""HTTP API for running and inspecting the local Picolo agent."""
import asyncio
import hmac
import json
import os
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from agent.approvals import ApprovalConflict, ApprovalNotFound
from agent.graph import GraphRuntime
from agent.llm import FakeLLM
from agent.runs import RunStore

ROOT = Path(__file__).resolve().parents[1]
MAX_BODY = 64 * 1024
DEMO_IDS = (5901, 5902, 5903)


class ProcessRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: int


class DemoScenario(BaseModel):
    id: int
    ticket: dict[str, Any]
    expected_resolution: str


def _demo_llm(ticket_id: int) -> FakeLLM:
    from evals.fake_scripts import SAFE_REPLY
    intents = {5901: ["cancel"], 5902: ["refund"], 5903: ["refund"]}[ticket_id]
    resolution = {5901: "cancel", 5902: "refund", 5903: "escalate"}[ticket_id]
    return FakeLLM({
        "classify": [{"intents": intents, "order_id": {5901: 1099, 5902: 1100, 5903: 1101}[ticket_id],
                      "sentiment": "concerned", "urgency": "normal"}],
        "decide": [{"resolution": resolution, "confidence": 0.99, "evidence_refs": [],
                    "rules_cited": [], "rationale": f"Prepared demonstration scenario {ticket_id}.",
                    "escalation_summary": "Identity details do not match the order." if ticket_id == 5903 else None,
                    "recommended_action": "Support review required." if ticket_id == 5903 else None}],
        "reply": [SAFE_REPLY],
    })


def create_app(runtime: GraphRuntime | None = None) -> FastAPI:
    app = FastAPI(title="Picolo Agent API", version="1.1")
    db_path = Path(os.getenv("AGENT_DATABASE_PATH", str(ROOT / "agent_data" / "agent.db")))
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    app.state.runtime = runtime or GraphRuntime(
        str(db_path), api_base_url=os.getenv("MOCK_API_BASE_URL", "http://127.0.0.1:8000"),
    )
    app.state.run_store = RunStore(app.state.runtime.approval_store.database_path)
    app.state.locks: dict[int, asyncio.Lock] = {}
    app.state.locks_guard = asyncio.Lock()
    app.state.mock_url = os.getenv("MOCK_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")

    async def ticket_lock(ticket_id: int) -> asyncio.Lock:
        async with app.state.locks_guard:
            return app.state.locks.setdefault(ticket_id, asyncio.Lock())

    async def fetch_ticket(ticket_id: int) -> dict[str, Any] | None:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(f"{app.state.mock_url}/gorgias/tickets/{ticket_id}")
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise HTTPException(502, "Mock ticket service unavailable.")
        return response.json()

    app.state.fetch_ticket = fetch_ticket

    @app.middleware("http")
    async def body_limit(request: Request, call_next):
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BODY:
            return JSONResponse({"detail": "Request body too large."}, status_code=413)
        if request.method == "POST" and len(await request.body()) > MAX_BODY:
            return JSONResponse({"detail": "Request body too large."}, status_code=413)
        return await call_next(request)

    @app.exception_handler(Exception)
    async def clean_error(_: Request, error: Exception):
        return JSONResponse({"detail": "Agent request failed."}, status_code=500)

    def require_approval(token: str | None, approver: str | None = None) -> str:
        expected = os.getenv("APPROVAL_TOKEN", "")
        if not expected:
            raise HTTPException(503, "Approval authorization is not configured.")
        if not token or not hmac.compare_digest(token, expected):
            raise HTTPException(401, "Approval authorization failed.")
        name = (approver or "").strip()
        if not name or len(name) > 100:
            raise HTTPException(400, "A valid approver name is required.")
        return name

    def current_mode() -> str:
        return os.getenv("LLM_MODE", "replay").strip().lower()

    def demo_response(ticket_id: int, result: Any, status: str) -> dict[str, Any]:
        body = result.model_dump(mode="json")
        body["run_status"] = status
        return body

    @app.get("/health")
    def health():
        return {"status": "ok", "llm_mode": current_mode(), "integrations": "mock-only"}

    @app.post("/tickets/process")
    async def process_ticket(payload: ProcessRequest):
        ticket_id = payload.id
        lock = await ticket_lock(ticket_id)
        async with lock:
            saved = app.state.run_store.get(ticket_id)
            if saved and saved["status"] != "running" and saved["response"]:
                return saved["response"]
            if saved and saved["status"] == "running":
                raise HTTPException(409, "A run for this ticket is already in progress.")
            mode = current_mode()
            if mode == "demo" and ticket_id not in DEMO_IDS:
                raise HTTPException(400, "Demo mode accepts only the three prepared demo tickets.")
            ticket = await app.state.fetch_ticket(ticket_id)
            if isinstance(ticket, httpx.Response):
                if ticket.status_code == 404:
                    ticket = None
                elif ticket.status_code != 200:
                    raise HTTPException(502, "Mock ticket service unavailable.")
                else:
                    ticket = ticket.json()
            if ticket is None:
                ticket = payload.model_dump()
            if mode == "demo" and not ticket.get("is_demo"):
                raise HTTPException(400, "This ticket is not a prepared demo ticket.")
            if not app.state.run_store.begin(ticket_id, mode):
                raise HTTPException(409, "A run for this ticket already exists; reset the demo to rerun it.")
            try:
                result = await asyncio.wait_for(
                    run_in_threadpool(app.state.runtime.process, ticket,
                                      **({"llm": _demo_llm(ticket_id)} if mode == "demo" else {})),
                    timeout=float(os.getenv("AGENT_PROCESS_TIMEOUT_SECONDS", "60")),
                )
                pending = app.state.runtime.approval_store.list_pending()
                is_pending = any(item.ticket_id == ticket_id for item in pending)
                status = "pending" if is_pending else (
                    "escalated" if result.decision and result.decision.resolution == "escalate" else
                    "blocked" if result.guardrail and not result.guardrail.passed else
                    "completed" if result.action_result.action_taken else "completed")
                body = demo_response(ticket_id, result, status)
                app.state.run_store.save(ticket_id, status, mode, body)
                return body
            except asyncio.TimeoutError:
                app.state.run_store.save(ticket_id, "failed", mode, error="Processing timed out")
                raise HTTPException(504, "Ticket processing timed out.") from None
            except HTTPException:
                app.state.run_store.delete_if_running(ticket_id)
                raise
            except (ValueError, TypeError) as error:
                app.state.run_store.save(ticket_id, "failed", mode, error=type(error).__name__)
                raise HTTPException(422, "Invalid ticket payload or graph state.") from None
            except Exception as error:
                app.state.run_store.save(ticket_id, "failed", mode, error=type(error).__name__)
                raise HTTPException(502, "Ticket processing failed safely.") from None

    @app.get("/tickets")
    async def tickets():
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                response = await client.get(f"{app.state.mock_url}/tickets")
                response.raise_for_status()
            tickets_data = response.json()
            demo = [item for item in tickets_data if item.get("is_demo")]
            normal = [item for item in tickets_data if not item.get("is_demo")]
            return {"tickets": normal, "demo_tickets": demo}
        except httpx.HTTPError:
            raise HTTPException(502, "Mock ticket service unavailable.") from None

    @app.get("/tickets/{ticket_id}/run")
    def run_status(ticket_id: int):
        record = app.state.run_store.get(ticket_id)
        if record is None:
            raise HTTPException(404, "No run found for ticket.")
        return record

    @app.get("/mock/calls")
    async def mock_calls():
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                response = await client.get(f"{app.state.mock_url}/_calls")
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
             "branch_taken": entry.branch_taken, "rule_fired": entry.rule_fired,
             "error": entry.error} for entry in entries
        ]}

    @app.get("/approvals")
    def approvals(x_approval_token: str | None = Header(default=None), x_approver: str | None = Header(default=None)):
        require_approval(x_approval_token, x_approver)
        return [item.model_dump(mode="json") for item in app.state.runtime.approval_store.list_pending()]

    async def decide_approval(approval_id: str, approved: bool, token: str | None, approver_header: str | None):
        approver = require_approval(token, approver_header)
        store = app.state.runtime.approval_store
        try:
            record = store.get(approval_id)
            lock = await ticket_lock(record.ticket_id)
            async with lock:
                record = store.get(approval_id)
                if record.status != "pending":
                    raise ApprovalConflict(f"Approval is already {record.status}.")
                decided = store.decide(approval_id, "approved" if approved else "rejected", approver)
                llm_kwargs = {"llm": _demo_llm(record.ticket_id)} if record.ticket_id in DEMO_IDS and current_mode() == "demo" else {}
                resumed = await run_in_threadpool(app.state.runtime.resume_approval, record.ticket_id, {
                    "status": "approved" if approved else "rejected", "approver": approver,
                    "timestamp": decided.updated_at.isoformat(),
                }, **llm_kwargs)
                current = store.get(approval_id)
                if approved and resumed.approval.status == "invalidated" and current.status == "approved":
                    store.invalidate(approval_id, "Approval invalidated after evidence re-validation.")
                    current = store.get(approval_id)
                if current.status == "invalidated":
                    body = demo_response(record.ticket_id, resumed, "invalidated")
                    app.state.run_store.save(record.ticket_id, "invalidated", current_mode(), body)
                    raise HTTPException(409, "Approval invalidated after re-validation.")
                status = "approved" if approved else "rejected"
                if approved and resumed.action_result.action_taken:
                    status = "completed"
                body = demo_response(record.ticket_id, resumed, status)
                app.state.run_store.save(record.ticket_id, status, current_mode(), body)
                return {"approval": current.model_dump(mode="json"), "run": body}
        except ApprovalNotFound:
            raise HTTPException(404, "Approval not found.") from None
        except ApprovalConflict as error:
            raise HTTPException(409, str(error)) from None

    @app.post("/approvals/{approval_id}/approve")
    async def approve(approval_id: str, x_approval_token: str | None = Header(default=None),
                      x_approver: str | None = Header(default=None)):
        return await decide_approval(approval_id, True, x_approval_token, x_approver)

    @app.post("/approvals/{approval_id}/reject")
    async def reject(approval_id: str, x_approval_token: str | None = Header(default=None),
                     x_approver: str | None = Header(default=None)):
        return await decide_approval(approval_id, False, x_approval_token, x_approver)

    @app.post("/demo/reset")
    async def reset_demo(x_approval_token: str | None = Header(default=None),
                         x_approver: str | None = Header(default=None)):
        require_approval(x_approval_token, x_approver)
        if current_mode() != "demo":
            raise HTTPException(400, "Demo reset is available only in demo mode.")
        for lock in [await ticket_lock(ticket_id) for ticket_id in DEMO_IDS]:
            if lock.locked():
                raise HTTPException(409, "Cannot reset while a demo ticket is running.")
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(f"{app.state.mock_url}/_reset")
                response.raise_for_status()
            app.state.runtime.reset_threads(list(DEMO_IDS))
            app.state.runtime.approval_store.reset_tickets(list(DEMO_IDS))
            app.state.run_store.reset(list(DEMO_IDS))
            return {"status": "reset", "ticket_ids": list(DEMO_IDS)}
        except httpx.HTTPError:
            raise HTTPException(502, "Mock sandbox reset failed.") from None

    @app.get("/evals/scorecard")
    def scorecard():
        path = ROOT / "evals" / "scorecard.json"
        if not path.exists():
            raise HTTPException(404, "Scorecard has not been generated.")
        return json.loads(path.read_text(encoding="utf-8"))

    ui = ROOT / "ui"
    if ui.is_dir():
        app.mount("/ui", StaticFiles(directory=ui, html=True), name="ui")
    return app


app = create_app()
