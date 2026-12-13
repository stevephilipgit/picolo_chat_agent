import httpx
import json
import os
import sqlite3
import socket
import threading
import time

from fastapi.testclient import TestClient
import pytest
import uvicorn

from agent.api import create_app
from agent.approvals import ApprovalStore
from agent.graph import GraphRuntime, initial_state
from agent.llm import FakeLLM, ReplayLLM
from agent.state import AuditEntry, Classification
from tests.scripted import ScriptedRuntime


@pytest.fixture(autouse=True)
def api_test_authorization(monkeypatch):
    monkeypatch.setenv("APPROVAL_TOKEN", "pytest-token")
    monkeypatch.setenv("OPERATOR_TOKEN", "operator-test-token")
    monkeypatch.setenv("SANDBOX_SCENARIOS", "1")


class RuntimeStub:
    def __init__(self, path, mock_url=None):
        self.approval_store = ApprovalStore(str(path))
        self.mock_url = mock_url
        self.llm = FakeLLM({"classify": [{"intents": [], "order_id": None,
                                           "sentiment": "neutral", "urgency": "normal"}]})
        self.calls = 0
        self.trace_entries = []
        self.processed = set()

    def process(self, ticket):
        self.calls += 1
        self.processed.add(ticket["id"])
        self.llm.generate_structured("classify", "test", {}, Classification, "fake-test")
        time.sleep(0.03)
        if self.mock_url:
            httpx.post(f"{self.mock_url}/gorgias/tickets/{ticket['id']}/messages",
                       json={"body": "Done"}, headers={"idempotency-key": f"api-test-{ticket['id']}"}).raise_for_status()
        state = initial_state(ticket)
        self.trace_entries = [AuditEntry(node="ingest", timestamp=__import__("datetime").datetime.now(
            __import__("datetime").timezone.utc), input_summary="ticket", output_summary="ingested",
            model="fake", tokens=3, latency_ms=12, branch_taken="classify", rule_fired=["SHIP-2"])]
        return state

    def trace(self, ticket_id):
        return self.trace_entries if ticket_id in self.processed else []

    def resume_approval(self, ticket_id, payload, *, thread_id=None):
        state = initial_state({"id": ticket_id})
        state.approval.status = "invalidated"
        return state


def api_client(runtime):
    app = create_app(runtime)
    async def missing_ticket(_ticket_id):
        return None
    app.state.fetch_ticket = missing_ticket
    client = TestClient(app)
    client.headers.update({"X-Operator-Token": "operator-test-token", "X-Approval-Token": "pytest-token",
                           "X-Approver": "Test Operator"})
    return client


def test_account_checkout_and_operator_status_flow_share_commerce_data(tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("MOCK_API_BASE_URL", live_mock)
    runtime = RuntimeStub(tmp_path / "account-flow.db", live_mock)
    client = api_client(runtime)
    guest_checkout = client.post("/checkout", headers={"Idempotency-Key": "guest-checkout-001"}, json={
        "customer_name": "Guest Buyer", "email": "guest@example.com",
        "items": [{"product_id": 2, "quantity": 1}],
    })
    assert guest_checkout.status_code == 401
    assert "log in or create an account" in guest_checkout.json()["detail"].casefold()
    registered = client.post("/account/register", json={"name": "Account Buyer",
        "email": "account-buyer@example.com", "password": "safe-password-8"})
    assert registered.status_code == 200
    token = registered.json()["access_token"]
    order = client.post("/checkout", headers={"Authorization": f"Bearer {token}",
        "Idempotency-Key": "account-checkout-001"}, json={"customer_name": "ignored",
        "email": "wrong@example.com", "items": [{"product_id": 2, "quantity": 2}]})
    assert order.status_code == 200
    assert order.json()["order"]["email"] == "account-buyer@example.com"
    listed = client.get("/account/orders", headers={"Authorization": f"Bearer {token}"})
    assert [item["id"] for item in listed.json()] == [order.json()["order"]["id"]]
    chat = client.post("/conversations", headers={"Authorization": f"Bearer {token}"}, json={})
    assert chat.status_code == 200
    assert chat.json()["customer"]["email"] == "account-buyer@example.com"
    assert chat.json()["conversation"]["order_id"] is None
    assert "how can i help" in chat.json()["conversation"]["messages"][0]["body"].casefold()
    order_chat = client.post("/conversations", headers={"Authorization": f"Bearer {token}"},
                             json={"order_id": order.json()["order"]["id"]})
    assert order_chat.status_code == 200, order_chat.text
    assert order_chat.json()["conversation"]["order_id"] == order.json()["order"]["id"]
    replacement = httpx.post(
        f"{live_mock}/shopify/orders/{order.json()['order']['id']}/replacements",
        headers={"idempotency-key": "api-replacement-readback"},
    )
    assert replacement.status_code == 200
    replacement_id = order_chat.json()["conversation"]["id"]
    readback = client.get(
        f"/conversations/{replacement_id}/orders/{order.json()['order']['id']}/replacement-requests",
        headers={"X-Conversation-Token": order_chat.json()["access_token"]},
    )
    assert readback.status_code == 200
    assert readback.json()["requests"][0]["status"] == "requested"
    assert readback.json()["requests"][0]["processing_started"] is False
    assert readback.json()["requests"][0]["fulfilled"] is False
    unauthorized = client.get(
        f"/conversations/{replacement_id}/orders/1001/replacement-requests",
        headers={"X-Conversation-Token": order_chat.json()["access_token"]},
    )
    assert unauthorized.status_code == 404
    assert client.post("/conversations", json={"order_id": order.json()["order"]["id"]}).status_code == 422
    updated = client.patch(f"/operator/orders/{order.json()['order']['id']}/status",
                           json={"status": "processing"})
    assert updated.status_code == 200
    assert client.get("/account/orders", headers={"Authorization": f"Bearer {token}"}).json()[0]["status"] == "processing"
    order_id = order.json()["order"]["id"]
    cancelled = httpx.post(f"{live_mock}/shopify/orders/{order_id}/cancel",
                           headers={"idempotency-key": "account-flow-cancel"})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    account_readback = client.get("/account/orders", headers={"Authorization": f"Bearer {token}"})
    assert account_readback.json()[0]["status"] == "cancelled"
    cannot_reship = client.patch(f"/operator/orders/{order_id}/status", json={"status": "shipped"})
    assert cannot_reship.status_code == 409
    order_id = order.json()["order"]["id"]
    deleted = client.delete(f"/operator/orders/{order_id}")
    assert deleted.status_code == 200 and deleted.json() == {"order_id": order_id, "deleted": True}
    assert all(item["id"] != order_id for item in client.get("/operator/orders").json())
    assert client.get("/account/orders", headers={"Authorization": f"Bearer {token}"}).json() == []
    assert client.delete(f"/operator/orders/{order_id}").status_code == 404
    client.close()


def test_app_lifespan_closes_owned_runtime_but_not_injected_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_DATABASE_PATH", str(tmp_path / "owned-agent.db"))
    monkeypatch.setenv("LLM_MODE", "fake")
    owned_app = create_app()
    owned_runtime = owned_app.state.runtime
    with TestClient(owned_app) as client:
        assert client.get("/health").status_code == 200
    with pytest.raises(sqlite3.ProgrammingError):
        owned_runtime._connection.execute("SELECT 1")

    injected_runtime = GraphRuntime(str(tmp_path / "injected-agent.db"), llm=FakeLLM())
    injected_app = create_app(injected_runtime)
    with TestClient(injected_app) as client:
        assert client.get("/health").status_code == 200
    assert injected_runtime._connection.execute("SELECT 1").fetchone() == (1,)
    injected_runtime.close()


def test_conversation_store_migrates_existing_sessions_for_takeover(tmp_path):
    database = tmp_path / "pre-takeover.db"
    with sqlite3.connect(database) as db:
        db.execute("""CREATE TABLE conversations (
            conversation_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL,
            customer_id INTEGER, email TEXT NOT NULL, order_id INTEGER,
            ticket_id INTEGER NOT NULL, scenario_ticket_id INTEGER,
            status TEXT NOT NULL, latest_run_json TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE conversation_messages (
            message_id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
            role TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL,
            action_json TEXT, client_message_id TEXT
        )""")
    from agent.conversations import ConversationStore
    store = ConversationStore(str(database))
    conversation, _token = store.create(customer_id=None, email="guest@example.com", order_id=None,
                                        ticket_id=700001)
    assert conversation["human_owner"] is None
    assert conversation["human_owned_at"] is None
    with sqlite3.connect(database) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(conversations)")}
    assert {"human_owner", "human_owned_at"} <= columns


@pytest.fixture(scope="module")
def live_mock(tmp_path_factory):
    database = tmp_path_factory.mktemp("agent-api-mock") / "mock.db"
    previous = os.environ.get("DATABASE_PATH")
    os.environ["DATABASE_PATH"] = str(database)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config("mock_server.main:app", host="127.0.0.1", port=port,
                                           log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 8
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    if not server.started:
        raise RuntimeError("Mock server did not start for API tests")
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)
    if previous is None:
        os.environ.pop("DATABASE_PATH", None)
    else:
        os.environ["DATABASE_PATH"] = previous

def test_process_trace_and_concurrent_duplicate_is_idempotent(tmp_path, live_mock):
    runtime = RuntimeStub(tmp_path / "agent.db", live_mock)
    client = api_client(runtime)
    payload = {"id": 5001, "subject": "stuck", "body": "<script>alert(1)</script>"}
    with concurrent_requests(client, payload) as responses:
        assert all(response.status_code == 200 for response in responses)
    assert runtime.calls == 1
    calls = httpx.get(f"{live_mock}/_calls").json()
    assert len([call for call in calls if call["path"].endswith("/gorgias/tickets/5001/messages")]) == 1
    node = client.get("/tickets/5001/trace").json()["nodes"][0]
    assert node["node"] == "ingest"
    assert (node["model"], node["tokens"], node["latency_ms"], node["branch_taken"]) == ("fake", 3, 12, "classify")
    assert node["rule_fired"] == ["SHIP-2"]
    assert client.get("/tickets/9999/trace").status_code == 404


def test_durable_ticket_response_survives_api_recreation(tmp_path):
    runtime = RuntimeStub(tmp_path / "restart.db")
    first = api_client(runtime)
    assert first.post("/tickets/process", json={"id": 8101}).status_code == 200
    second = api_client(runtime)
    repeated = second.post("/tickets/process", json={"id": 8101})
    assert repeated.status_code == 200
    assert repeated.json()["ticket"]["raw"]["id"] == 8101
    assert runtime.calls == 1


def test_real_graph_concurrent_duplicate_has_one_mock_write(tmp_path, live_mock):
    httpx.post(f"{live_mock}/_calls/reset").raise_for_status()
    llm = FakeLLM({
        "classify": [{"intents": ["cancel"], "order_id": 1005, "sentiment": "neutral", "urgency": "normal"}],
        "decide": [{"resolution": "cancel", "confidence": 0.95, "evidence_refs": [],
                    "rules_cited": [], "rationale": "Scripted cancellation request."}],
        "reply": ["The order has shipped, so we will share return guidance instead."],
    })
    runtime = GraphRuntime(str(tmp_path / "real-graph.db"), llm=llm, api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    async def fetch_seeded(ticket_id):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket_id}")
    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
    client.headers.update({"X-Operator-Token": "operator-test-token"})
    with concurrent_requests(client, {"id": 5005}) as responses:
        assert all(response.status_code == 200 for response in responses)
    writes = httpx.get(f"{live_mock}/_calls").json()
    assert len(writes) == 1
    assert writes[0]["path"] == "/gorgias/tickets/5005/messages"
    # CAN-2 is now a deterministic policy reply and does not call the model.
    assert len(llm.calls) == 2
    runtime.close()


def test_api_replay_cache_miss_escalates_with_holding_reply(tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path / "empty-llm-cache"))
    httpx.post(f"{live_mock}/_calls/reset").raise_for_status()
    runtime = GraphRuntime(str(tmp_path / "replay-miss.db"), llm=ReplayLLM(), api_base_url=live_mock)
    app = create_app(runtime)

    async def fetch_seeded(ticket_id):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket_id}")

    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
    client.headers.update({"X-Operator-Token": "operator-test-token"})
    response = client.post("/tickets/process", json={"id": 5001})
    assert response.status_code == 200
    state = response.json()
    assert any("CacheMissError" in error for error in state["errors"])
    assert state["decision"]["resolution"] == "escalate"
    assert "third time" in state["reply"]["draft"].lower()
    calls = httpx.get(f"{live_mock}/_calls").json()
    assert any(call["path"] == "/gorgias/tickets/5001/escalate" for call in calls)
    assert any(call["path"] == "/gorgias/tickets/5001/messages" for call in calls)
    runtime.close()


def make_scripted_graph_client(tmp_path, live_mock):
    from mock_server.seed import seed_database
    seed_database()
    ticket = httpx.get(f"{live_mock}/gorgias/tickets/5901").json()
    runtime = ScriptedRuntime(str(tmp_path / "scripted-graph.db"), api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    async def fetch_seeded(ticket_id):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket_id}")
    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
    client.headers.update({"X-Operator-Token": "operator-test-token", "X-Approval-Token": "pytest-token",
                           "X-Approver": "Support Operator"})
    return client, runtime

def test_demo_approval_ticket_is_listed_separately(tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("MOCK_API_BASE_URL", live_mock)
    client = api_client(RuntimeStub(tmp_path / "agent.db"))
    response = client.get("/tickets")
    assert response.status_code == 200
    assert any(ticket["id"] == 5901 for ticket in response.json()["scenario_tickets"])


@pytest.mark.parametrize("ticket_id,expected_path,forbidden_prefix", [
    (5902, "/shopify/orders/1100/refunds", "/shopify/orders/"),
    (5903, "/gorgias/tickets/5903/escalate", "/shopify/orders/1101/"),
])
def test_demo_auto_refund_and_identity_mismatch_are_real_graph_runs(
        tmp_path, live_mock, monkeypatch, ticket_id, expected_path, forbidden_prefix):
    monkeypatch.setenv("LLM_MODE", "fake")
    httpx.post(f"{live_mock}/_reset").raise_for_status()
    httpx.post(f"{live_mock}/_calls/reset").raise_for_status()
    from mock_server.seed import seed_database
    seed_database()
    runtime = ScriptedRuntime(str(tmp_path / f"graph-{ticket_id}.db"), api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    async def fetch_seeded(ticket):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket}")
    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
    client.headers.update({"X-Operator-Token": "operator-test-token"})
    response = client.post("/tickets/process", json={"id": ticket_id})
    assert response.status_code == 200, response.text
    state = response.json()
    assert state["run_status"] == ("completed" if ticket_id == 5902 else "escalated")
    assert state["identity"]["verified"] is (ticket_id == 5902)
    calls = httpx.get(f"{live_mock}/_calls").json()
    assert any(call["path"] == expected_path for call in calls)
    if ticket_id == 5903:
        assert not any(call["path"].startswith(forbidden_prefix) for call in calls)
    else:
        assert any(call["path"] == "/gorgias/tickets/5902/messages" for call in calls)
    runtime.close()


def test_demo_reset_makes_all_three_scenarios_repeatable(tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "fake")
    monkeypatch.setenv("APPROVAL_TOKEN", "pytest-token")
    from mock_server.seed import seed_database
    seed_database()
    runtime = ScriptedRuntime(str(tmp_path / "reset-scenarios.db"), api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    async def fetch_seeded(ticket_id):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket_id}")
    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
    client.headers.update({"X-Operator-Token": "operator-test-token", "X-Approval-Token": "pytest-token",
                           "X-Approver": "Support Operator"})
    for ticket_id in (5902, 5901, 5903):
        response = client.post("/tickets/process", json={"id": ticket_id})
        assert response.status_code == 200, response.text
        if ticket_id == 5901:
            approval = runtime.approval_store.list_pending()[0]
            assert client.post(f"/approvals/{approval.approval_id}/reject").status_code == 200
    calls = httpx.get(f"{live_mock}/_calls").json()
    paths = {call["path"] for call in calls}
    assert "/shopify/orders/1100/refunds" in paths
    assert "/gorgias/tickets/5903/escalate" in paths
    assert "/shopify/orders/1099/cancel" not in paths
    fresh_conversation = client.post("/conversations", json={"email": "customer2@example.com", "order_id": 1100})
    assert fresh_conversation.status_code == 200
    stale_id = fresh_conversation.json()["conversation"]["id"]
    stale_token = fresh_conversation.json()["access_token"]
    monkeypatch.setenv("LLM_MODE", "live")
    assert client.post("/sandbox/reset").status_code == 200
    assert client.get("/tickets/5902/run").status_code == 404
    assert client.get(f"/conversations/{stale_id}", headers={"X-Conversation-Token": stale_token}).status_code == 404
    assert httpx.get(f"{live_mock}/_calls").json() == []
    monkeypatch.setenv("LLM_MODE", "fake")
    rerun = client.post("/tickets/process", json={"id": 5902})
    assert rerun.status_code == 200, rerun.text
    assert any(call["path"] == "/shopify/orders/1100/refunds"
               for call in httpx.get(f"{live_mock}/_calls").json())
    runtime.close()


def test_sandbox_reset_refuses_nonlocal_mock_service(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "live")
    client = api_client(RuntimeStub(tmp_path / "remote-mock-reset.db"))
    client.app.state.mock_url = "https://example.invalid"
    response = client.post("/sandbox/reset")
    assert response.status_code == 403
    assert response.json()["detail"] == "Sandbox reset is limited to a local mock service."


def test_approval_requires_configured_token_and_named_actor(tmp_path, monkeypatch):
    runtime = RuntimeStub(tmp_path / "secure-approval.db")
    record = runtime.approval_store.ensure_pending(7001, "cancel", "summary", "review", "key")
    monkeypatch.setenv("APPROVAL_TOKEN", "secret-for-test")
    client = TestClient(create_app(runtime))
    client.headers.update({"X-Operator-Token": "operator-test-token"})
    assert client.get("/approvals").status_code == 401
    assert client.post(f"/approvals/{record.approval_id}/approve").status_code == 401
    client.headers.update({"X-Operator-Token": "operator-test-token", "X-Approval-Token": "secret-for-test"})
    assert client.post(f"/approvals/{record.approval_id}/approve").status_code == 400
    assert runtime.approval_store.get(record.approval_id).status == "pending"


def test_internal_operator_apis_are_not_customer_routes(tmp_path):
    client = TestClient(create_app(RuntimeStub(tmp_path / "operator-auth.db")))
    assert client.get("/tickets").status_code == 401
    assert client.get("/mock/calls").status_code == 401
    assert client.post("/tickets/process", json={"id": 5902}).status_code == 401


def test_sandbox_orders_page_is_served_from_the_existing_ui_router(tmp_path):
    client = TestClient(create_app(RuntimeStub(tmp_path / "sandbox-page.db")))
    response = client.get("/sandbox")
    assert response.status_code == 200
    assert "Sandbox orders" in response.text
    assert "id=\"orderRows\"" in response.text


def test_prepared_scenarios_are_hidden_when_sandbox_flag_is_off(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDBOX_SCENARIOS", "0")
    runtime = RuntimeStub(tmp_path / "scenario-gate.db")
    client = api_client(runtime)
    client.app.state.mock_url = "http://127.0.0.1:8000"

    async def prepared_ticket(_ticket_id):
        return {"id": 5902, "is_scenario": True, "messages": []}

    client.app.state.fetch_ticket = prepared_ticket
    response = client.post("/tickets/process", json={"id": 5902})
    assert response.status_code == 404
    assert runtime.calls == 0


def test_loopback_demo_ui_uses_server_side_operator_and_approval_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("OPERATOR_TOKEN", "local-operator")
    monkeypatch.setenv("APPROVAL_TOKEN", "local-approval")
    monkeypatch.setenv("OPERATOR_NAME", "Local Support")
    monkeypatch.setenv("APPROVER_NAME", "Local Approver")
    app = create_app(RuntimeStub(tmp_path / "loopback-operator.db"))
    client = TestClient(app, client=("127.0.0.1", 8080))
    session = client.get("/operator/session")
    assert session.status_code == 200
    assert session.json() == {"operator_name": "Local Support", "approver_name": "Local Approver"}
    assert client.get("/approvals").status_code == 200
    assert client.get("/operator/conversations").status_code == 200


def test_customer_conversation_refund_is_private_persistent_and_idempotent(tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "fake")
    monkeypatch.setenv("OPERATOR_TOKEN", "operator-test-token")
    monkeypatch.setenv("SANDBOX_SCENARIOS", "1")
    httpx.post(f"{live_mock}/_reset").raise_for_status()
    httpx.post(f"{live_mock}/_calls/reset").raise_for_status()
    from mock_server.seed import seed_database
    seed_database()
    runtime = ScriptedRuntime(str(tmp_path / "customer-api.db"), api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    async def fetch_seeded(ticket_id):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket_id}")
    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
    created = client.post("/conversations", json={"scenario_ticket_id": 5902})
    assert created.status_code == 200, created.text
    conversation_id = created.json()["conversation"]["id"]
    token = created.json()["access_token"]
    assert client.get(f"/conversations/{conversation_id}").status_code == 404
    headers = {"X-Conversation-Token": token}
    message = {"body": "Please refund my delivered order.", "client_message_id": "customer-turn-5902-a"}
    response = client.post(f"/conversations/{conversation_id}/messages", json=message, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["conversation"]["status"] == "completed", response.json()
    assert response.json()["assistant"]["action"]["status"] == "completed"
    repeated = client.post(f"/conversations/{conversation_id}/messages", json=message, headers=headers)
    assert repeated.status_code == 200
    transcript = client.get(f"/conversations/{conversation_id}", headers=headers).json()
    assert len(transcript["messages"]) == 2
    calls = httpx.get(f"{live_mock}/_calls").json()
    assert sum(call["path"] == "/shopify/orders/1100/refunds" for call in calls) == 1
    assert any(call["path"] == "/gorgias/tickets/5902/customer-messages" for call in calls)
    assert any(call["path"] == "/gorgias/tickets/5902/messages" for call in calls)
    workspace = client.get(f"/customers/2/workspace?conversation_id={conversation_id}", headers=headers)
    assert workspace.status_code == 200
    assert workspace.json()["orders"][0]["line_items"]
    assert client.get(f"/customers/3/workspace?conversation_id={conversation_id}", headers=headers).status_code == 404
    # A new TestClient over the same runtime/database can resume the saved customer history.
    restored = TestClient(create_app(runtime))
    assert len(restored.get(f"/conversations/{conversation_id}", headers=headers).json()["messages"]) == 2
    runtime.close()


def test_customer_conversation_approval_updates_the_same_transcript(tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "fake")
    monkeypatch.setenv("APPROVAL_TOKEN", "pytest-token")
    monkeypatch.setenv("OPERATOR_TOKEN", "operator-test-token")
    monkeypatch.setenv("SANDBOX_SCENARIOS", "1")
    httpx.post(f"{live_mock}/_reset").raise_for_status()
    httpx.post(f"{live_mock}/_calls/reset").raise_for_status()
    from mock_server.seed import seed_database
    seed_database()
    runtime = ScriptedRuntime(str(tmp_path / "customer-approval.db"), api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    async def fetch_seeded(ticket_id):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket_id}")
    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
    created = client.post("/conversations", json={"scenario_ticket_id": 5901}).json()
    cid, token = created["conversation"]["id"], created["access_token"]
    customer_headers = {"X-Conversation-Token": token}
    result = client.post(f"/conversations/{cid}/messages", headers=customer_headers,
                         json={"body": "Please cancel my order.", "client_message_id": "cancel-customer-turn"})
    assert result.status_code == 200, result.text
    assert result.json()["conversation"]["status"] == "pending"
    before = httpx.get(f"{live_mock}/_calls").json()
    assert not any(call["path"] == "/shopify/orders/1099/cancel" for call in before)
    operator_headers = {"X-Operator-Token": "operator-test-token", "X-Approval-Token": "pytest-token",
                        "X-Approver": "Support Operator"}
    approvals = client.get("/approvals", headers=operator_headers).json()
    decided = client.post(f"/approvals/{approvals[0]['approval_id']}/approve", headers=operator_headers)
    assert decided.status_code == 200, decided.text
    customer_view = client.get(f"/conversations/{cid}", headers=customer_headers).json()
    assert customer_view["status"] == "completed"
    assert customer_view["messages"][-1]["role"] == "assistant"
    assert "cancellation request has been completed" in customer_view["messages"][-1]["body"].lower()
    after = httpx.get(f"{live_mock}/_calls").json()
    assert any(call["path"] == "/shopify/orders/1099/cancel" for call in after)
    cancelled_order = httpx.get(f"{live_mock}/shopify/orders/1099").json()
    assert cancelled_order["status"] == "cancelled"
    assert cancelled_order["cancelled"] is True
    customer_orders = httpx.get(f"{live_mock}/shopify/customers/1/orders").json()
    assert next(order for order in customer_orders if order["id"] == 1099)["status"] == "cancelled"
    runtime.close()


def test_demo_checkout_to_customer_chat_answers_status_with_read_only_tools(
        tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "fake")
    httpx.post(f"{live_mock}/_reset").raise_for_status()
    httpx.post(f"{live_mock}/_calls/reset").raise_for_status()
    runtime = ScriptedRuntime(str(tmp_path / "checkout-chat.db"), api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    client = TestClient(app)
    registered = client.post("/account/register", json={"name": "Demo Buyer",
        "email": "demo-buyer@example.com", "password": "demo-password-8"})
    assert registered.status_code == 200, registered.text
    checkout = client.post("/checkout", headers={"Authorization": f"Bearer {registered.json()['access_token']}",
        "Idempotency-Key": "checkout-chat-turn-0001"}, json={
        "customer_name": "Demo Buyer", "email": "demo-buyer@example.com",
        "items": [{"product_id": 2, "quantity": 1}],
    })
    assert checkout.status_code == 200, checkout.text
    order = checkout.json()["order"]
    assert order["payment_status"] == "simulated"
    conversation = client.post("/conversations", json={"email": order["email"], "order_id": order["id"]})
    assert conversation.status_code == 200, conversation.text
    cid, token = conversation.json()["conversation"]["id"], conversation.json()["access_token"]
    response = client.post(f"/conversations/{cid}/messages", headers={"X-Conversation-Token": token}, json={
        "body": "I just placed this order. When will it ship?", "client_message_id": "checkout-chat-msg-001",
    })
    assert response.status_code == 200, response.text
    client.headers.update({"X-Operator-Token": "operator-test-token"})
    debug_detail = client.get(f"/operator/conversations/{cid}").json()
    assert response.json()["conversation"]["status"] == "completed", {
        "response": response.json(), "agent_state": debug_detail.get("agent_state"),
    }
    assert response.json()["assistant"]["body"] == (
        "I checked your order. It is still being prepared, and the carrier has not provided a delivery estimate yet. "
        "I will share tracking details here when they are available."
    )
    detail = client.get(f"/operator/conversations/{cid}")
    assert detail.status_code == 200, detail.text
    investigate = next(node for node in detail.json()["trace"] if node["node"] == "investigate")
    assert "get_tracking" in investigate["output_summary"]
    assert "get_fulfillment" in investigate["output_summary"]
    assert "get_ticket_history" not in investigate["output_summary"]
    calls = httpx.get(f"{live_mock}/_calls").json()
    paths = [call["path"] for call in calls]
    assert "/shopify/orders" in paths
    assert "/gorgias/tickets" in paths
    assert any(path.startswith("/gorgias/tickets/") and path.endswith("/customer-messages")
               for path in paths)
    assert any(path.endswith("/customer-messages") for path in paths)
    assert not any(path.endswith("/escalate") for path in paths)
    assert not any("/refunds" in path or path.endswith("/cancel") or path.endswith("/replacement")
                   for path in paths)
    runtime.close()


def test_customer_conversation_identity_mismatch_escalates_without_shopify_write(tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "fake")
    httpx.post(f"{live_mock}/_reset").raise_for_status()
    httpx.post(f"{live_mock}/_calls/reset").raise_for_status()
    from mock_server.seed import seed_database
    seed_database()
    runtime = ScriptedRuntime(str(tmp_path / "customer-identity.db"), api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    async def fetch_seeded(ticket_id):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket_id}")
    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
    created = client.post("/conversations", json={"scenario_ticket_id": 5903}).json()
    cid, token = created["conversation"]["id"], created["access_token"]
    result = client.post(f"/conversations/{cid}/messages", headers={"X-Conversation-Token": token},
                         json={"body": "Please refund this order.", "client_message_id": "identity-customer-turn"})
    assert result.status_code == 200, result.text
    assert result.json()["conversation"]["status"] == "escalated"
    assert result.json()["assistant"]["action"]["status"] == "escalated"
    calls = httpx.get(f"{live_mock}/_calls").json()
    assert any(call["path"] == "/gorgias/tickets/5903/escalate" for call in calls)
    assert not any(call["path"].startswith("/shopify/orders/1101/") for call in calls)
    runtime.close()


def test_free_text_handoff_live_queue_takeover_and_human_reply(tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "fake")
    monkeypatch.setenv("OPERATOR_TOKEN", "operator-test-token")
    monkeypatch.setenv("SANDBOX_SCENARIOS", "1")
    httpx.post(f"{live_mock}/_reset").raise_for_status()
    httpx.post(f"{live_mock}/_calls/reset").raise_for_status()
    from mock_server.seed import seed_database
    seed_database()
    runtime = ScriptedRuntime(str(tmp_path / "human-handoff.db"), api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock

    async def fetch_seeded(ticket_id):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket_id}")

    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
    client.headers.update({"X-Operator-Token": "operator-test-token"})
    created = client.post("/conversations", json={"email": "customer2@example.com", "order_id": 1100})
    assert created.status_code == 200, created.text
    conversation_id = created.json()["conversation"]["id"]
    customer_headers = {"X-Conversation-Token": created.json()["access_token"]}
    customer_message = {
        "body": "My parcel says delivered but I cannot find it. Please investigate.",
        "client_message_id": "free-text-handoff-1",
    }
    first = client.post(f"/conversations/{conversation_id}/messages", headers=customer_headers,
                        json=customer_message)
    assert first.status_code == 200, first.text
    assert first.json()["conversation"]["status"] == "escalated"
    assert first.json()["assistant"]["action"]["status"] == "escalated"

    operator_headers = {"X-Operator-Token": "operator-test-token", "X-Operator-Name": "Avery Support"}
    queue = client.get("/operator/conversations", headers=operator_headers)
    assert queue.status_code == 200
    queue_row = next(row for row in queue.json() if row["id"] == conversation_id)
    ticket_id = queue_row["ticket_id"]
    assert queue_row["status"] == "escalated"
    assert queue_row["latest_customer_message"] == customer_message["body"]
    assert TestClient(app).post(f"/operator/conversations/{conversation_id}/takeover").status_code == 401

    safe_follow_up = client.post(
        f"/conversations/{conversation_id}/messages", headers=customer_headers,
        json={"body": "Where is order 1100?", "client_message_id": "free-text-handoff-orders"},
    )
    assert safe_follow_up.status_code == 200
    assert safe_follow_up.json()["assistant"]["body"]
    followup_state = runtime.inspect_state(ticket_id, thread_id=f"conversation:{conversation_id}:2")
    assert followup_state.classification.intents == ["where_is_order"]
    assert followup_state.decision.resolution == "reply_only"
    assert followup_state.evidence.tracking is not None
    investigation = next(item for item in followup_state.audit if item.node == "investigate")
    assert "get_tracking" in investigation.output_summary
    assert safe_follow_up.json()["conversation"]["status"] == "escalated"
    operator_detail = client.get(f"/operator/conversations/{conversation_id}").json()
    assert operator_detail["open_escalation_state"]["decision"]["resolution"] == "escalate"
    assert operator_detail["open_escalation_trace"]

    taken = client.post(f"/operator/conversations/{conversation_id}/takeover", headers=operator_headers)
    assert taken.status_code == 200, taken.text
    assert taken.json()["conversation"]["id"] == conversation_id
    assert taken.json()["conversation"]["status"] == "human_owned"
    assert taken.json()["conversation"]["human_owner"] == "Avery Support"
    assert taken.json()["conversation"]["human_owned_at"]
    assert client.post(f"/operator/conversations/{conversation_id}/takeover",
                       headers={**operator_headers, "X-Operator-Name": "Another Operator"}).status_code == 409

    follow_up = client.post(f"/conversations/{conversation_id}/messages", headers=customer_headers,
                            json={"body": "I checked the front desk too.",
                                  "client_message_id": "free-text-handoff-2"})
    assert follow_up.status_code == 200, follow_up.text
    assert follow_up.json()["assistant"] is None
    assert follow_up.json()["conversation"]["status"] == "human_owned"
    assert follow_up.json()["handoff"]["status"] == "human_owned"
    assert client.post(f"/operator/conversations/{conversation_id}/messages",
                       headers={**operator_headers, "X-Operator-Name": "Another Operator"},
                       json={"body": "Not the owner.", "client_message_id": "wrong-owner-reply"}).status_code == 403

    reply = {"body": "Thanks for checking. I am reviewing the carrier details and will follow up here.",
             "client_message_id": "human-reply-handoff-1"}
    sent = client.post(f"/operator/conversations/{conversation_id}/messages", headers=operator_headers, json=reply)
    assert sent.status_code == 200, sent.text
    assert sent.json()["message"]["role"] == "operator"
    assert sent.json()["conversation"]["status"] == "human_owned"
    repeated = client.post(f"/operator/conversations/{conversation_id}/messages", headers=operator_headers, json=reply)
    assert repeated.status_code == 200
    transcript = client.get(f"/conversations/{conversation_id}", headers=customer_headers).json()
    assert transcript["messages"][-1]["body"] == reply["body"]
    assert transcript["messages"][-1]["role"] == "operator"
    calls = httpx.get(f"{live_mock}/_calls").json()
    assert sum(call["path"] == f"/gorgias/tickets/{ticket_id}/messages" and
               call["idempotency_key"] == f"human-{conversation_id}-{reply['client_message_id']}"
               for call in calls) == 1
    assert any(call["path"] == f"/gorgias/tickets/{ticket_id}/escalate" for call in calls)
    assert not any(call["path"].startswith("/shopify/orders/") for call in calls)
    runtime.close()


def test_guest_email_order_verification_reopens_account_conversations(tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "fake")
    httpx.post(f"{live_mock}/_reset").raise_for_status()
    from mock_server.seed import seed_database
    seed_database()
    runtime = ScriptedRuntime(str(tmp_path / "guest-workspace.db"), api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    async def fetch_seeded(ticket_id):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket_id}")
    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
    assert client.post("/conversations", json={"email": "customer2@example.com"}).status_code == 422
    first = client.post("/conversations", json={"email": "customer2@example.com", "order_id": 1100})
    assert first.status_code == 200, first.text
    first_data = first.json()
    first_id = first_data["conversation"]["id"]
    first_token = first_data["access_token"]
    # This new verified account interaction issues fresh capabilities for the
    # account's prior conversations, allowing a customer to reopen their history.
    second = client.post("/conversations", json={"email": "customer2@example.com", "order_id": 1002})
    assert second.status_code == 200, second.text
    second_data = second.json()
    assert first_data["customer"]["id"] == second_data["customer"]["id"] == 2
    refreshed_token = second_data["access_tokens"][first_id]
    assert refreshed_token != first_token
    reopened = client.get(f"/conversations/{first_id}", headers={"X-Conversation-Token": refreshed_token})
    assert reopened.status_code == 200
    workspace = client.get(f"/customers/2/workspace?conversation_id={second_data['conversation']['id']}",
                           headers={"X-Conversation-Token": second_data["access_token"]})
    assert workspace.status_code == 200
    assert len(workspace.json()["conversations"]) == 2
    assert client.get(f"/customers/1/workspace?conversation_id={second_data['conversation']['id']}",
                      headers={"X-Conversation-Token": second_data["access_token"]}).status_code == 404
    runtime.close()


@pytest.mark.parametrize("action,expected_status", [("approve", "approved"), ("reject", "rejected")])
def test_demo_approval_decision_end_to_end(tmp_path, live_mock, action, expected_status, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "fake")
    monkeypatch.setenv("APPROVAL_TOKEN", "pytest-token")
    client, runtime = make_scripted_graph_client(tmp_path, live_mock)
    processed = client.post("/tickets/process", json={"id": 5901})
    assert processed.status_code == 200
    assert runtime.approval_store.list_pending()[0].ticket_id == 5901
    approval_id = runtime.approval_store.list_pending()[0].approval_id
    client.headers.update({"X-Approval-Token": "pytest-token", "X-Approver": "Support Operator"})
    response = client.post(f"/approvals/{approval_id}/{action}")
    assert response.status_code == 200
    assert runtime.approval_store.get(approval_id).status == expected_status
    calls = httpx.get(f"{live_mock}/_calls").json()
    if action == "approve":
        assert any(call["path"] == "/shopify/orders/1099/cancel" for call in calls)
        assert any(call["path"] == "/gorgias/tickets/5901/messages" for call in calls)
    else:
        assert not any("/shopify/orders/" in call["path"] for call in calls)
        assert any(call["path"] == "/gorgias/tickets/5901/messages" for call in calls)
    runtime.close()


def test_demo_approval_is_aborted_when_revalidation_changes_order(tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "fake")
    monkeypatch.setenv("APPROVAL_TOKEN", "pytest-token")
    client, runtime = make_scripted_graph_client(tmp_path, live_mock)
    assert client.post("/tickets/process", json={"id": 5901}).status_code == 200
    record = runtime.approval_store.list_pending()[0]
    from mock_server.db import database_path
    with sqlite3.connect(database_path()) as db:
        raw = db.execute("SELECT data FROM orders WHERE id = 1099").fetchone()[0]
        order = json.loads(raw)
        order["fulfillment_status"] = "fulfilled"
        db.execute("UPDATE orders SET data = ? WHERE id = 1099", (json.dumps(order),))
    client.headers.update({"X-Approval-Token": "pytest-token", "X-Approver": "Support Operator"})
    response = client.post(f"/approvals/{record.approval_id}/approve")
    assert response.status_code == 409
    assert runtime.approval_store.get(record.approval_id).status == "invalidated"
    calls = httpx.get(f"{live_mock}/_calls").json()
    assert not any("/shopify/orders/" in call["path"] for call in calls)
    assert any(call["path"] == "/gorgias/tickets/5901/messages" for call in calls)
    runtime.close()


class concurrent_requests:
    def __init__(self, client, payload):
        self.client, self.payload = client, payload

    def __enter__(self):
        barrier = threading.Barrier(2)
        results = []
        def run():
            barrier.wait()
            results.append(self.client.post("/tickets/process", json=self.payload))
        workers = [threading.Thread(target=run) for _ in range(2)]
        for worker in workers: worker.start()
        for worker in workers: worker.join(timeout=5)
        self.results = results
        return results

    def __exit__(self, *_):
        return False


def test_approval_reject_unknown_double_and_revalidation_abort(tmp_path):
    runtime = RuntimeStub(tmp_path / "agent.db")
    record = runtime.approval_store.ensure_pending(5001, "refund", "summary", "review", "key")
    client = api_client(runtime)
    assert client.post(f"/approvals/{record.approval_id}/approve").status_code == 409
    assert runtime.approval_store.get(record.approval_id).status == "invalidated"
    assert client.post(f"/approvals/{record.approval_id}/reject").status_code == 409
    assert client.post("/approvals/missing/approve").status_code == 404
    assert client.post("/approvals/missing/reject").status_code == 404

    rejected = runtime.approval_store.ensure_pending(5002, "cancel", "summary", "review", "key-2")
    assert client.post(f"/approvals/{rejected.approval_id}/reject").status_code == 200
    assert runtime.approval_store.get(rejected.approval_id).status == "rejected"
    assert client.post(f"/approvals/{rejected.approval_id}/reject").status_code == 409
    assert client.post(f"/approvals/{rejected.approval_id}/approve").status_code == 409


def test_api_payload_errors_and_size_limit(tmp_path):
    client = api_client(RuntimeStub(tmp_path / "agent.db"))
    assert client.post("/tickets/process", json={"subject": "missing id"}).status_code == 422
    assert client.post("/tickets/process", content=b"{" + b" " * (64 * 1024 + 1)).status_code == 413

