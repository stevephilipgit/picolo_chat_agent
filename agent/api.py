"""HTTP API for running and inspecting the local Picolo agent."""
import asyncio
from contextlib import asynccontextmanager
import hmac
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool

from agent.approvals import ApprovalConflict, ApprovalNotFound
from agent.conversations import ConversationConflict, ConversationNotFound, ConversationStore
from agent.graph import GraphRuntime
from agent.runs import RunStore

ROOT = Path(__file__).resolve().parents[1]
MAX_BODY = 64 * 1024
class ProcessRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: int


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str | None = Field(default=None, max_length=254)
    order_id: int | None = None
    scenario_ticket_id: int | None = None

    @model_validator(mode="after")
    def require_guest_identity_or_scenario(self):
        # An order_id without email is valid for an authenticated account; the
        # route checks the bearer session and verifies order ownership. Guest
        # identity requirements are enforced after the Authorization header is
        # available in the route.
        if self.scenario_ticket_id is None and self.email is not None and self.order_id is None:
            raise ValueError("Provide an email and order number to start a guest conversation.")
        if self.email and "@" not in self.email:
            raise ValueError("Enter a valid email address.")
        return self


class CustomerMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=2000)
    client_message_id: str = Field(min_length=8, max_length=100)


class OperatorMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=2000)
    client_message_id: str = Field(min_length=8, max_length=100)


class CheckoutItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: int = Field(gt=0)
    quantity: int = Field(ge=1, le=5)


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    items: list[CheckoutItemRequest] = Field(min_length=1, max_length=10)


def create_app(runtime: GraphRuntime | None = None) -> FastAPI:
    owns_runtime = runtime is None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            if owns_runtime:
                app.state.runtime.close()

    app = FastAPI(title="Picolo Agent API", version="1.1", lifespan=lifespan)
    db_path = Path(os.getenv("AGENT_DATABASE_PATH", str(ROOT / "agent_data" / "agent.db")))
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    app.state.runtime = runtime or GraphRuntime(
        str(db_path), api_base_url=os.getenv("MOCK_API_BASE_URL", "http://127.0.0.1:8000"),
    )
    app.state.run_store = RunStore(app.state.runtime.approval_store.database_path)
    app.state.conversations = ConversationStore(app.state.runtime.approval_store.database_path)
    app.state.locks: dict[int, asyncio.Lock] = {}
    app.state.locks_guard = asyncio.Lock()
    app.state.conversation_locks: dict[str, asyncio.Lock] = {}
    app.state.conversation_locks_guard = asyncio.Lock()
    app.state.mock_url = os.getenv("MOCK_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")

    async def ticket_lock(ticket_id: int) -> asyncio.Lock:
        async with app.state.locks_guard:
            return app.state.locks.setdefault(ticket_id, asyncio.Lock())

    async def conversation_lock(conversation_id: str) -> asyncio.Lock:
        async with app.state.conversation_locks_guard:
            return app.state.conversation_locks.setdefault(conversation_id, asyncio.Lock())

    def valid_operator(token: str | None) -> bool:
        expected = os.getenv("OPERATOR_TOKEN", "")
        return bool(expected and token and hmac.compare_digest(expected, token))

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
        path = request.url.path
        peer = request.client.host if request.client else ""
        local_browser = peer in {"127.0.0.1", "::1", "localhost"}
        if local_browser:
            local_headers = {
                "x-operator-token": os.getenv("OPERATOR_TOKEN", ""),
                "x-operator-name": os.getenv("OPERATOR_NAME", "Support Team"),
                "x-approval-token": os.getenv("APPROVAL_TOKEN", ""),
                "x-approver": os.getenv("APPROVER_NAME", "Support Approver"),
            }
            headers = list(request.scope["headers"])
            present = {key.lower() for key, _ in headers}
            for key, value in local_headers.items():
                encoded_key = key.encode("ascii")
                if key.encode("ascii") not in present and value:
                    headers.append((encoded_key, value.encode("utf-8")))
            request.scope["headers"] = headers
        operator_only = (
            path in {"/tickets/process", "/tickets", "/mock/calls", "/approvals", "/evals/scorecard", "/sandbox/reset"}
            or path.startswith("/tickets/")
            or path.startswith("/approvals/")
            or path.startswith("/operator/")
        )
        if operator_only:
            if not os.getenv("OPERATOR_TOKEN"):
                return JSONResponse({"detail": "Operator access is not configured."}, status_code=503)
            if not valid_operator(request.headers.get("x-operator-token")):
                return JSONResponse({"detail": "Operator authorization failed."}, status_code=401)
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
        return os.getenv("LLM_MODE", "live").strip().lower()

    def scenarios_enabled() -> bool:
        host = urlparse(app.state.mock_url).hostname
        return os.getenv("SANDBOX_SCENARIOS", "0").strip() == "1" and host in {
            "127.0.0.1", "localhost", "::1",
        }

    def run_response(ticket_id: int, result: Any, status: str) -> dict[str, Any]:
        body = result.model_dump(mode="json")
        body["run_status"] = status
        return body

    @app.get("/health")
    def health():
        return {"status": "ok", "llm_mode": current_mode(), "integrations": "mock-only"}

    async def mock_json(method: str, path: str, **kwargs: Any) -> Any:
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                response = await client.request(method, f"{app.state.mock_url}{path}", **kwargs)
            if response.is_error:
                if response.status_code in {400, 401, 403, 404, 409, 422}:
                    detail = response.json().get("detail", "The requested record could not be verified.")
                    raise HTTPException(response.status_code, detail)
                raise HTTPException(502, "Mock commerce service is unavailable.")
            return response.json()
        except httpx.HTTPError:
            raise HTTPException(502, "Mock commerce service is unavailable.") from None

    def public_action(state: Any, run_status: str) -> dict[str, Any] | None:
        status = "blocked"
        action = state.action_result.action_taken
        api_result = state.action_result.api_response or {}
        if run_status == "pending":
            return {"status": "pending", "label": "Waiting for support approval",
                    "detail": "Your request has not been executed."}
        if run_status == "rejected":
            return {"status": "rejected", "label": "Request declined by support",
                    "detail": "No order change was made."}
        if run_status == "invalidated":
            return {"status": "blocked", "label": "Request stopped after re-check",
                    "detail": "Order details changed while the request was awaiting review. No order change was made."}
        if action == "escalate" and api_result.get("status") == "escalated":
            return {"status": "escalated", "label": "Sent to a support specialist",
                    "detail": "A support specialist will review your request."}
        if action and api_result:
            status = "completed"
            label = {"refund": "Refund issued", "cancel": "Order cancelled",
                     "replace": "Replacement requested", "reship": "Reshipment requested",
                     "update_address": "Address updated"}.get(action, "Request completed")
            detail = f"Refund amount: ${api_result['amount']}" if action == "refund" and api_result.get("amount") else None
            return {"status": status, "label": label, "detail": detail}
        if state.guardrail and not state.guardrail.passed:
            return {"status": "blocked", "label": "Action blocked for verification",
                    "detail": "No order change was made. A support specialist will review your request."}
        return None

    def customer_reply(state: Any, action_card: dict[str, Any] | None) -> str:
        if action_card and action_card["status"] == "pending":
            return "Thanks for reaching out. Your request is waiting for a support specialist's approval; we will update this conversation after review."
        if action_card and action_card["status"] == "blocked":
            return "I could not safely verify the details needed for that request. No order change was made, and a support specialist will review it."
        return (state.reply.draft or "Thanks for contacting us. Our support team will follow up here shortly.").strip()

    def public_conversation(record: dict[str, Any]) -> dict[str, Any]:
        latest = record.get("latest_run") or {}
        return {"id": record["conversation_id"], "status": record["status"],
                "customer_id": record["customer_id"],
                "created_at": record["created_at"], "updated_at": record["updated_at"],
                "order_id": record["order_id"], "action": latest.get("action"),
                "messages": app.state.conversations.messages(record["conversation_id"])}

    def customer_order_view(order: dict[str, Any] | None) -> dict[str, Any] | None:
        if order is None:
            return None
        return {key: order.get(key) for key in ("id", "name", "total_price", "currency", "created_at",
                                                 "fulfillment_status", "tracking_status", "financial_status",
                                                 "status", "line_items")}

    @app.get("/catalog")
    async def catalog():
        return await mock_json("GET", "/shopify/products")

    @app.post("/account/register")
    async def account_register(payload: dict[str, Any]):
        return await mock_json("POST", "/shopify/accounts/register", json=payload)

    @app.post("/account/login")
    async def account_login(payload: dict[str, Any]):
        return await mock_json("POST", "/shopify/accounts/login", json=payload)

    @app.get("/account/orders")
    async def account_orders(authorization: str | None = Header(default=None)):
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Please log in to view your orders.")
        return await mock_json("GET", "/shopify/accounts/me/orders", headers={"Authorization": authorization})

    @app.get("/account/profile")
    async def account_profile(authorization: str | None = Header(default=None)):
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Please log in to view your account.")
        return await mock_json("GET", "/shopify/accounts/me", headers={"Authorization": authorization})

    @app.post("/checkout")
    async def checkout(payload: CheckoutRequest,
                       idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                       authorization: str | None = Header(default=None)):
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Log in or create an account before placing an order.")
        if not idempotency_key or not 8 <= len(idempotency_key) <= 128:
            raise HTTPException(400, "A valid checkout request ID is required.")
        checkout_payload = payload.model_dump(mode="json")
        profile = await mock_json("GET", "/shopify/accounts/me", headers={"Authorization": authorization})
        checkout_payload["email"] = profile["email"]
        checkout_payload["customer_name"] = " ".join(filter(None, [profile.get("first_name"), profile.get("last_name")])) or profile["email"]
        result = await mock_json("POST", "/shopify/orders", headers={"idempotency-key": idempotency_key},
                                 json=checkout_payload)
        return result

    @app.post("/conversations")
    async def create_conversation(payload: ConversationCreate,
                                  authorization: str | None = Header(default=None)):
        profile: dict[str, Any] | None = None
        account_authenticated = False
        if payload.scenario_ticket_id is not None:
            if not scenarios_enabled():
                raise HTTPException(403, "Prepared scenarios require SANDBOX_SCENARIOS=1 and a local mock service.")
            ticket = await fetch_ticket(payload.scenario_ticket_id)
            if ticket is None or not ticket.get("is_scenario"):
                raise HTTPException(404, "Prepared scenario was not found.")
            email = str(ticket.get("email", ""))
            order_id = ticket.get("order_id")
            customer_id = None if payload.scenario_ticket_id == 5903 else ticket.get("customer_id")
            if customer_id is not None and payload.scenario_ticket_id != 5903:
                profile = await mock_json("GET", f"/shopify/customers/{customer_id}")
                email = profile["email"]
            ticket_id = payload.scenario_ticket_id
        elif authorization:
            profile = await mock_json("GET", "/shopify/accounts/me", headers={"Authorization": authorization})
            customer_id = int(profile["id"])
            email = profile["email"].casefold()
            order_id = payload.order_id
            if order_id is not None:
                order = await mock_json("GET", f"/shopify/orders/{order_id}")
                if int(order.get("customer_id", -1)) != customer_id:
                    raise HTTPException(404, "Order not found in this account.")
            ticket = await mock_json("POST", "/gorgias/tickets", json={
                "customer_id": customer_id, "email": email, "order_id": order_id,
                "subject": (f"Customer support request for order #{order_id}" if order_id
                            else "Customer support request"),
                "account_authenticated": True,
            })
            ticket_id = int(ticket["id"])
            account_authenticated = True
        else:
            if not payload.email or payload.order_id is None:
                raise HTTPException(422, "Log in or provide your email and order number to start a conversation.")
            normalized_email = (payload.email or "").strip().casefold()
            customers = await mock_json("GET", "/shopify/customers", params={"email": normalized_email})
            if not customers:
                raise HTTPException(403, "We could not verify that email and order combination.")
            profile = customers[0]
            order = await mock_json("GET", f"/shopify/orders/{payload.order_id}")
            if int(order.get("customer_id", -1)) != int(profile["id"]) or order.get("email", "").casefold() != normalized_email:
                raise HTTPException(403, "We could not verify that email and order combination.")
            customer_id, email, order_id = int(profile["id"]), normalized_email, int(payload.order_id)
            ticket = await mock_json("POST", "/gorgias/tickets", json={
                "customer_id": customer_id, "email": email, "order_id": order_id,
                "subject": f"Customer support request for order #{order_id}",
            })
            ticket_id = int(ticket["id"])
        record, access_token = app.state.conversations.create(
            customer_id=customer_id, email=email, order_id=order_id, ticket_id=int(ticket_id),
            scenario_ticket_id=payload.scenario_ticket_id,
        )
        if account_authenticated:
            greeting_name = profile.get("first_name") or "there"
            app.state.conversations.append_message(
                record["conversation_id"], "assistant",
                f"Hi {greeting_name}, how can I help you today? I can look up your recent orders, check a specific order, or help with a return or exchange.",
            )
        customer_view = ({"id": customer_id, "email": email,
                          "first_name": profile.get("first_name"), "last_name": profile.get("last_name")}
                         if customer_id is not None and profile else None)
        order_view = customer_order_view(await mock_json("GET", f"/shopify/orders/{order_id}")) if (
            order_id is not None and customer_id is not None) else None
        access_tokens = app.state.conversations.issue_customer_tokens(customer_id) if (
            customer_id is not None and payload.scenario_ticket_id is None) else {record["conversation_id"]: access_token}
        return {"conversation": public_conversation(record), "access_token": access_tokens[record["conversation_id"]],
                "access_tokens": access_tokens, "customer": customer_view, "order_context": order_view}

    @app.get("/conversations/{conversation_id}")
    async def get_conversation(conversation_id: str, x_conversation_token: str | None = Header(default=None)):
        try:
            record = app.state.conversations.require_access(conversation_id, x_conversation_token)
        except ConversationNotFound:
            raise HTTPException(404, "Conversation not found.") from None
        return public_conversation(record)

    @app.get("/conversations/{conversation_id}/orders/{order_id}/replacement-requests")
    async def customer_replacement_requests(
        conversation_id: str, order_id: int,
        x_conversation_token: str | None = Header(default=None),
    ):
        """Read replacement request state only through a verified conversation capability."""
        try:
            record = app.state.conversations.require_access(conversation_id, x_conversation_token)
        except ConversationNotFound:
            raise HTTPException(404, "Replacement requests not found.") from None
        if record.get("order_id") != order_id:
            raise HTTPException(404, "Replacement requests not found.")
        order = await mock_json("GET", f"/shopify/orders/{order_id}")
        if str(order.get("email", "")).casefold() != str(record.get("email", "")).casefold():
            raise HTTPException(404, "Replacement requests not found.")
        result = await mock_json("GET", f"/shopify/orders/{order_id}/replacements")
        return {"order_id": order_id, "requests": [
            {key: item.get(key) for key in (
                "id", "replacement_product_id", "status", "created_at", "persisted",
                "processing_started", "fulfilled",
            )}
            for item in result.get("requests", [])
        ]}

    @app.get("/conversations/{conversation_id}/status")
    async def conversation_status(conversation_id: str, x_conversation_token: str | None = Header(default=None)):
        try:
            record = app.state.conversations.require_access(conversation_id, x_conversation_token)
        except ConversationNotFound:
            raise HTTPException(404, "Conversation not found.") from None
        return {"status": record["status"], "action": (record.get("latest_run") or {}).get("action"),
                "updated_at": record["updated_at"]}

    @app.post("/conversations/{conversation_id}/messages")
    async def send_conversation_message(conversation_id: str, payload: CustomerMessageRequest,
                                        x_conversation_token: str | None = Header(default=None)):
        try:
            record = app.state.conversations.require_access(conversation_id, x_conversation_token)
        except ConversationNotFound:
            raise HTTPException(404, "Conversation not found.") from None
        lock = await conversation_lock(conversation_id)
        async with lock:
            try:
                record = app.state.conversations.require_access(conversation_id, x_conversation_token)
            except ConversationNotFound:
                raise HTTPException(404, "Conversation not found.") from None
            existing_messages = app.state.conversations.messages(conversation_id)
            duplicate_index = next((i for i, item in enumerate(existing_messages)
                                    if item.get("client_message_id") == payload.client_message_id), None)
            # Message IDs are idempotency keys so the UI can retry a timed-out
            # request without duplicating customer messages or agent actions.
            if duplicate_index is not None and duplicate_index + 1 < len(existing_messages):
                existing_assistant = existing_messages[duplicate_index + 1]
                if existing_assistant["role"] == "assistant":
                    return {"message": existing_messages[duplicate_index], "assistant": existing_assistant,
                            "conversation": public_conversation(app.state.conversations.get(conversation_id))}
            if duplicate_index is None:
                turn = sum(1 for item in existing_messages if item["role"] == "user") + 1
                user_message = app.state.conversations.append_message(
                    conversation_id, "user", payload.body.strip(), client_message_id=payload.client_message_id)
            else:
                turn = sum(1 for item in existing_messages[:duplicate_index + 1] if item["role"] == "user")
                user_message = existing_messages[duplicate_index]
            await mock_json("POST", f"/gorgias/tickets/{record['ticket_id']}/customer-messages",
                            headers={"idempotency-key": f"customer-{conversation_id}-{turn}"},
                            json={"body": payload.body.strip()})
            if record["status"] == "pending":
                action_card = {"status": "pending", "label": "Waiting for support approval",
                               "detail": "Your request has not been executed."}
                reply_text = customer_reply(None, action_card)
                assistant = app.state.conversations.append_message(conversation_id, "assistant", reply_text, action_card)
                latest_record = app.state.conversations.get(conversation_id)
                return {"message": user_message, "assistant": assistant,
                        "conversation": public_conversation(latest_record)}
            if record["status"] == "human_owned":
                latest_record = app.state.conversations.get(conversation_id)
                return {"message": user_message, "assistant": None,
                        "conversation": public_conversation(latest_record),
                        "handoff": {"status": record["status"],
                                    "message": "Your message is in the support queue."}}
            ticket = await fetch_ticket(record["ticket_id"])
            if ticket is None:
                raise HTTPException(502, "The support ticket could not be loaded.")
            thread_id = f"conversation:{conversation_id}:{turn}"
            try:
                result = await asyncio.wait_for(
                    run_in_threadpool(app.state.runtime.process, ticket, thread_id=thread_id),
                    timeout=float(os.getenv("AGENT_PROCESS_TIMEOUT_SECONDS", "60")),
                )
            except (asyncio.TimeoutError, Exception):
                handoff = {"status": "escalated", "label": "Sent to a support specialist",
                           "detail": "I couldn't complete the check just now. No order change was made, and your signed-in account is still linked to this conversation."}
                reply_text = ("I’m sorry, I couldn’t finish checking that just now. I haven’t made any order changes, "
                              "and I’ve sent your request to a support specialist to review. You won’t need to repeat "
                              "your account details.")
                assistant = app.state.conversations.append_message(conversation_id, "assistant", reply_text, handoff)
                summary = {"status": "escalated", "ticket_id": record["ticket_id"], "thread_id": thread_id,
                           "action": handoff, "error": "workflow_unavailable"}
                app.state.conversations.save_run(conversation_id, "escalated", summary, handoff)
                try:
                    await mock_json("POST", f"/gorgias/tickets/{record['ticket_id']}/escalate",
                                    headers={"idempotency-key": f"workflow-fallback-{conversation_id}-{turn}"},
                                    json={"reason": "Support workflow unavailable; human review required."})
                except Exception:
                    pass
                latest = app.state.conversations.get(conversation_id)
                return {"message": user_message, "assistant": assistant,
                        "conversation": public_conversation(latest)}
            pending = any(item.thread_id == thread_id for item in app.state.runtime.approval_store.list_pending())
            status = "pending" if pending else (
                "escalated" if result.action_result.action_taken == "escalate" else
                "blocked" if result.guardrail and not result.guardrail.passed else "completed")
            action_card = public_action(result, status)
            reply_text = customer_reply(result, action_card)
            assistant = app.state.conversations.append_message(conversation_id, "assistant", reply_text, action_card)
            summary = {"status": status, "ticket_id": record["ticket_id"], "thread_id": thread_id,
                       "action": action_card, "identity_verified": result.identity.verified if result.identity else None}
            # An unresolved escalation stays in the human queue while the agent
            # may still complete safe read-only follow-up requests.
            saved_status = "escalated" if record["status"] == "escalated" and status != "escalated" else status
            if record["status"] == "escalated" and record.get("latest_run"):
                summary["queue_status"] = "escalated"
                summary["open_escalation"] = record.get("latest_run")
                if status != "escalated":
                    summary["followup_status"] = status
            app.state.conversations.save_run(conversation_id, saved_status, summary, action_card)
            latest = app.state.conversations.get(conversation_id)
            user_message = next(item for item in app.state.conversations.messages(conversation_id)
                                if item["id"] == user_message["id"])
            return {"message": user_message, "assistant": assistant,
                    "conversation": public_conversation(latest)}

    @app.get("/customers/{customer_id}/workspace")
    async def customer_workspace(customer_id: int, conversation_id: str,
                                 x_conversation_token: str | None = Header(default=None)):
        try:
            record = app.state.conversations.require_access(conversation_id, x_conversation_token)
        except ConversationNotFound:
            raise HTTPException(404, "Workspace not found.") from None
        if record["customer_id"] != customer_id:
            raise HTTPException(404, "Workspace not found.")
        profile = await mock_json("GET", f"/shopify/customers/{customer_id}")
        orders = await mock_json("GET", f"/shopify/customers/{customer_id}/orders")
        conversations = app.state.conversations.list_customer(customer_id)
        safe_profile = {key: profile.get(key) for key in ("id", "email", "first_name", "last_name", "vip_tier")}
        return {"customer": safe_profile, "orders": [customer_order_view(order) for order in orders],
                "conversations": [{"id": item["conversation_id"], "status": item["status"],
                                    "order_id": item["order_id"], "updated_at": item["updated_at"]}
                                   for item in conversations]}

    @app.get("/operator/conversations")
    def operator_conversations():
        rows = app.state.conversations.list_all()
        return [{"id": item["conversation_id"], "email": item["email"], "customer_id": item["customer_id"],
                 "order_id": item["order_id"], "ticket_id": item["ticket_id"],
                 "status": item["status"], "updated_at": item["updated_at"],
                 "last_message": item["last_message"],
                 "latest_customer_message": item["latest_customer_message"],
                 "human_owner": item["human_owner"],
                 "human_owned_at": item["human_owned_at"]}
                for item in rows]

    @app.get("/operator/session")
    def operator_session():
        return {"operator_name": os.getenv("OPERATOR_NAME", "Support Team"),
                "approver_name": os.getenv("APPROVER_NAME", "Support Approver")}

    @app.get("/operator/orders")
    async def operator_orders():
        return await mock_json("GET", "/shopify/operator/orders")

    @app.delete("/operator/orders/{order_id}")
    async def delete_operator_order(order_id: int):
        return await mock_json("DELETE", f"/shopify/operator/orders/{order_id}")

    @app.patch("/operator/orders/{order_id}/status")
    async def update_operator_order_status(order_id: int, payload: dict[str, str],
                                           x_operator_name: str | None = Header(default=None)):
        status = payload.get("status", "").strip().casefold()
        if status not in {"placed", "processing", "shipped", "out_for_delivery", "delivered", "cancelled", "returned"}:
            raise HTTPException(422, "Choose a supported order status.")
        return await mock_json("PATCH", f"/shopify/operator/orders/{order_id}/status",
                               headers={"x-operator-name": (x_operator_name or "Support Team")},
                               json={"status": status})

    @app.post("/operator/conversations/{conversation_id}/takeover")
    async def take_over_conversation(conversation_id: str,
                                     x_operator_name: str | None = Header(default=None)):
        operator_name = (x_operator_name or "").strip()
        if not operator_name or len(operator_name) > 100:
            raise HTTPException(400, "A valid operator name is required.")
        lock = await conversation_lock(conversation_id)
        async with lock:
            try:
                record = app.state.conversations.take_over(conversation_id, operator_name)
            except ConversationNotFound:
                raise HTTPException(404, "Conversation not found.") from None
            except ConversationConflict as error:
                raise HTTPException(409, str(error)) from None
        return {"conversation": {"id": record["conversation_id"], "status": record["status"],
                                 "human_owner": record["human_owner"],
                                 "human_owned_at": record["human_owned_at"]}}

    @app.post("/operator/conversations/{conversation_id}/messages")
    async def operator_reply(conversation_id: str, payload: OperatorMessageRequest,
                             x_operator_name: str | None = Header(default=None)):
        operator_name = (x_operator_name or "").strip()
        if not operator_name or len(operator_name) > 100:
            raise HTTPException(400, "A valid operator name is required.")
        lock = await conversation_lock(conversation_id)
        async with lock:
            record = app.state.conversations.get(conversation_id)
            if record is None:
                raise HTTPException(404, "Conversation not found.")
            prior = app.state.conversations.message_by_client_id(conversation_id, payload.client_message_id)
            if prior is not None:
                if prior["role"] != "operator" or prior["body"] != payload.body:
                    raise HTTPException(409, "Message ID was already used for another message.")
                return {"message": prior, "conversation": {"id": conversation_id,
                        "status": record["status"], "human_owner": record["human_owner"]}}
            if record["status"] != "human_owned":
                raise HTTPException(409, "Take over the escalated conversation before replying.")
            if (record["human_owner"] or "").casefold() != operator_name.casefold():
                raise HTTPException(403, "This conversation is owned by another operator.")
            await mock_json("POST", f"/gorgias/tickets/{record['ticket_id']}/messages",
                            headers={"idempotency-key": f"human-{conversation_id}-{payload.client_message_id}"},
                            json={"body": payload.body, "sender": operator_name})
            message = app.state.conversations.append_message(
                conversation_id, "operator", payload.body,
                action={"status": "human_reply", "label": "Reply from support", "detail": operator_name},
                client_message_id=payload.client_message_id,
            )
            updated = app.state.conversations.get(conversation_id)
        return {"message": message, "conversation": {"id": conversation_id,
                "status": updated["status"], "human_owner": updated["human_owner"]}}

    @app.get("/operator/conversations/{conversation_id}")
    async def operator_conversation(conversation_id: str):
        record = app.state.conversations.get(conversation_id)
        if record is None:
            raise HTTPException(404, "Conversation not found.")
        latest = record.get("latest_run") or {}
        thread_id = latest.get("thread_id")
        trace = await run_in_threadpool(app.state.runtime.trace, record["ticket_id"], thread_id=thread_id) if thread_id else []
        agent_state = await run_in_threadpool(app.state.runtime.inspect_state, record["ticket_id"], thread_id=thread_id) if thread_id else None
        open_escalation = latest.get("open_escalation") or {}
        escalation_thread_id = open_escalation.get("thread_id")
        escalation_trace = (await run_in_threadpool(app.state.runtime.trace, record["ticket_id"],
                                                     thread_id=escalation_thread_id)
                            if escalation_thread_id else [])
        escalation_state = (await run_in_threadpool(app.state.runtime.inspect_state, record["ticket_id"],
                                                     thread_id=escalation_thread_id)
                            if escalation_thread_id else None)
        ticket = await fetch_ticket(record["ticket_id"])
        order = None
        if record.get("order_id"):
            try:
                order = await mock_json("GET", f"/shopify/orders/{record['order_id']}")
            except HTTPException as error:
                if error.status_code != 404:
                    raise
        return {"conversation": {"id": conversation_id, "email": record["email"],
                                 "customer_id": record["customer_id"], "order_id": record["order_id"],
                                 "status": record["status"], "latest_run": latest,
                                 "human_owner": record["human_owner"],
                                 "human_owned_at": record["human_owned_at"]},
                "messages": app.state.conversations.messages(conversation_id), "ticket": ticket,
                "order": order, "agent_state": agent_state.model_dump(mode="json") if agent_state else None,
                "trace": [item.model_dump(mode="json") for item in trace],
                "open_escalation": open_escalation,
                "open_escalation_state": escalation_state.model_dump(mode="json") if escalation_state else None,
                "open_escalation_trace": [item.model_dump(mode="json") for item in escalation_trace]}

    @app.get("/operator/calls")
    async def operator_calls():
        return await mock_json("GET", "/_calls")

    @app.get("/", include_in_schema=False)
    @app.get("/shop", include_in_schema=False)
    def storefront():
        return FileResponse(ROOT / "ui" / "storefront.html")

    @app.get("/operator", include_in_schema=False)
    def operator_ui():
        return FileResponse(ROOT / "ui" / "operator.html")

    @app.get("/sandbox", include_in_schema=False)
    def sandbox_ui():
        return FileResponse(ROOT / "ui" / "sandbox.html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(ROOT / "ui" / "favicon.svg", media_type="image/svg+xml")

    @app.post("/tickets/process")
    async def process_ticket(payload: ProcessRequest):
        ticket_id = payload.id
        lock = await ticket_lock(ticket_id)
        async with lock:
            ticket = await app.state.fetch_ticket(ticket_id)
            if isinstance(ticket, httpx.Response):
                if ticket.status_code == 404:
                    ticket = None
                elif ticket.status_code != 200:
                    raise HTTPException(502, "Mock ticket service unavailable.")
                else:
                    ticket = ticket.json()
            if ticket is not None and ticket.get("is_scenario") and not scenarios_enabled():
                raise HTTPException(404, "Prepared scenario was not found.")
            saved = app.state.run_store.get(ticket_id)
            if saved and saved["status"] != "running" and saved["response"]:
                return saved["response"]
            if saved and saved["status"] == "running":
                raise HTTPException(409, "A run for this ticket is already in progress.")
            mode = current_mode()
            if ticket is None:
                ticket = payload.model_dump()
            if not app.state.run_store.begin(ticket_id, mode):
                raise HTTPException(409, "A run for this ticket already exists; reset the sandbox before retrying.")
            try:
                result = await asyncio.wait_for(
                    run_in_threadpool(app.state.runtime.process, ticket),
                    timeout=float(os.getenv("AGENT_PROCESS_TIMEOUT_SECONDS", "60")),
                )
                pending = app.state.runtime.approval_store.list_pending()
                is_pending = any(item.ticket_id == ticket_id for item in pending)
                status = "pending" if is_pending else (
                    "escalated" if result.decision and result.decision.resolution == "escalate" else
                    "blocked" if result.guardrail and not result.guardrail.passed else
                    "completed" if result.action_result.action_taken else "completed")
                body = run_response(ticket_id, result, status)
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
            scenarios = [item for item in tickets_data if item.get("is_scenario")]
            normal = [item for item in tickets_data if not item.get("is_scenario")]
            response_body = {"tickets": normal}
            if scenarios_enabled():
                response_body["scenario_tickets"] = scenarios
            return response_body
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
                resumed = await run_in_threadpool(app.state.runtime.resume_approval, record.ticket_id, {
                    "status": "approved" if approved else "rejected", "approver": approver,
                    "timestamp": decided.updated_at.isoformat(),
                }, thread_id=record.thread_id)
                current = store.get(approval_id)
                if approved and resumed.approval.status == "invalidated" and current.status == "approved":
                    store.invalidate(approval_id, "Approval invalidated after evidence re-validation.")
                    current = store.get(approval_id)
                if current.status == "invalidated":
                    body = run_response(record.ticket_id, resumed, "invalidated")
                    app.state.run_store.save(record.ticket_id, "invalidated", current_mode(), body)
                    if record.thread_id.startswith("conversation:"):
                        _, conversation_id, _turn = record.thread_id.split(":", 2)
                        conversation = app.state.conversations.get(conversation_id)
                        if conversation is not None:
                            action_card = public_action(resumed, "invalidated")
                            app.state.conversations.append_message(
                                conversation_id, "assistant", customer_reply(resumed, action_card), action_card)
                            summary = {"status": "blocked", "ticket_id": record.ticket_id,
                                       "thread_id": record.thread_id, "action": action_card,
                                       "identity_verified": resumed.identity.verified if resumed.identity else None}
                            app.state.conversations.save_run(conversation_id, "blocked", summary, action_card)
                    raise HTTPException(409, "Approval invalidated after re-validation.")
                status = "approved" if approved else "rejected"
                if approved and resumed.action_result.action_taken:
                    status = "completed"
                body = run_response(record.ticket_id, resumed, status)
                app.state.run_store.save(record.ticket_id, status, current_mode(), body)
                if record.thread_id.startswith("conversation:"):
                    _, conversation_id, turn = record.thread_id.split(":", 2)
                    conversation = app.state.conversations.get(conversation_id)
                    if conversation is not None:
                        action_card = public_action(resumed, status)
                        reply_text = customer_reply(resumed, action_card)
                        app.state.conversations.append_message(conversation_id, "assistant", reply_text, action_card)
                        summary = {"status": status, "ticket_id": record.ticket_id,
                                   "thread_id": record.thread_id, "action": action_card,
                                   "identity_verified": resumed.identity.verified if resumed.identity else None}
                        app.state.conversations.save_run(conversation_id, status, summary, action_card)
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

    @app.post("/sandbox/reset")
    async def reset_sandbox(x_approval_token: str | None = Header(default=None),
                            x_approver: str | None = Header(default=None)):
        require_approval(x_approval_token, x_approver)
        mock_host = urlparse(app.state.mock_url).hostname
        if mock_host not in {"127.0.0.1", "localhost", "::1"}:
            raise HTTPException(403, "Sandbox reset is limited to a local mock service.")
        if any(lock.locked() for lock in app.state.locks.values()) or app.state.run_store.running_ticket_ids():
            raise HTTPException(409, "Cannot reset while a ticket run is active.")
        if any(lock.locked() for lock in app.state.conversation_locks.values()):
            raise HTTPException(409, "Cannot reset while a customer conversation is being processed.")
        if app.state.runtime.approval_store.list_pending():
            raise HTTPException(409, "Resolve pending approvals before resetting the sandbox.")
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(f"{app.state.mock_url}/_reset")
                response.raise_for_status()
            conversation_threads = app.state.conversations.all_thread_ids()
            ticket_rows = await mock_json("GET", "/tickets")
            app.state.runtime.reset_threads([item["id"] for item in ticket_rows] + conversation_threads)
            app.state.runtime.approval_store.reset_all()
            app.state.run_store.reset_all()
            app.state.conversations.reset_all()
            return {"status": "reset", "conversations_cleared": True}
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
