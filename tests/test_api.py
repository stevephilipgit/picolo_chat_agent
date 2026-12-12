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
from evals.fake_scripts import scripts_for


@pytest.fixture(autouse=True)
def api_test_authorization(monkeypatch):
    monkeypatch.setenv("APPROVAL_TOKEN", "pytest-token")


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

    def resume_approval(self, ticket_id, payload):
        state = initial_state({"id": ticket_id})
        state.approval.status = "invalidated"
        return state


def api_client(runtime):
    app = create_app(runtime)
    async def missing_ticket(_ticket_id):
        return None
    app.state.fetch_ticket = missing_ticket
    client = TestClient(app)
    client.headers.update({"X-Approval-Token": "pytest-token", "X-Approver": "Test Operator"})
    return client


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
    with concurrent_requests(client, {"id": 5005}) as responses:
        assert all(response.status_code == 200 for response in responses)
    writes = httpx.get(f"{live_mock}/_calls").json()
    assert len(writes) == 1
    assert writes[0]["path"] == "/gorgias/tickets/5005/messages"
    assert len(llm.calls) == 3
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
    response = client.post("/tickets/process", json={"id": 5001})
    assert response.status_code == 200
    state = response.json()
    assert any("CacheMissError" in error for error in state["errors"])
    assert state["decision"]["resolution"] == "escalate"
    assert state["reply"]["draft"] == "We are reviewing your request and will follow up with you shortly."
    calls = httpx.get(f"{live_mock}/_calls").json()
    assert any(call["path"] == "/gorgias/tickets/5001/escalate" for call in calls)
    assert any(call["path"] == "/gorgias/tickets/5001/messages" for call in calls)
    runtime.close()


def make_demo_graph_client(tmp_path, live_mock):
    from mock_server.seed import seed_database
    seed_database()
    ticket = httpx.get(f"{live_mock}/gorgias/tickets/5901").json()
    scenario = {"id": "demo_approval_over_cap", "ticket": ticket, "expected_resolution": "cancel"}
    llm = FakeLLM(scripts_for(scenario))
    runtime = GraphRuntime(str(tmp_path / "demo-graph.db"), llm=llm, api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    async def fetch_seeded(ticket_id):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket_id}")
    app.state.fetch_ticket = fetch_seeded
    return TestClient(app), runtime


def test_demo_approval_ticket_is_listed_separately(tmp_path, live_mock, monkeypatch):
    monkeypatch.setenv("MOCK_API_BASE_URL", live_mock)
    client = api_client(RuntimeStub(tmp_path / "agent.db"))
    response = client.get("/tickets")
    assert response.status_code == 200
    assert any(ticket["id"] == 5901 for ticket in response.json()["demo_tickets"])


@pytest.mark.parametrize("ticket_id,expected_path,forbidden_prefix", [
    (5902, "/shopify/orders/1100/refunds", "/shopify/orders/"),
    (5903, "/gorgias/tickets/5903/escalate", "/shopify/orders/1101/"),
])
def test_demo_auto_refund_and_identity_mismatch_are_real_graph_runs(
        tmp_path, live_mock, monkeypatch, ticket_id, expected_path, forbidden_prefix):
    monkeypatch.setenv("LLM_MODE", "demo")
    httpx.post(f"{live_mock}/_reset").raise_for_status()
    httpx.post(f"{live_mock}/_calls/reset").raise_for_status()
    from mock_server.seed import seed_database
    seed_database()
    runtime = GraphRuntime(str(tmp_path / f"graph-{ticket_id}.db"), llm=FakeLLM(), api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    async def fetch_seeded(ticket):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket}")
    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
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
    monkeypatch.setenv("LLM_MODE", "demo")
    monkeypatch.setenv("APPROVAL_TOKEN", "pytest-token")
    from mock_server.seed import seed_database
    seed_database()
    runtime = GraphRuntime(str(tmp_path / "reset-demo.db"), llm=FakeLLM(), api_base_url=live_mock)
    app = create_app(runtime)
    app.state.mock_url = live_mock
    async def fetch_seeded(ticket_id):
        async with httpx.AsyncClient() as client:
            return await client.get(f"{live_mock}/gorgias/tickets/{ticket_id}")
    app.state.fetch_ticket = fetch_seeded
    client = TestClient(app)
    client.headers.update({"X-Approval-Token": "pytest-token", "X-Approver": "Demo Operator"})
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
    assert client.post("/demo/reset").status_code == 200
    assert client.get("/tickets/5902/run").status_code == 404
    assert httpx.get(f"{live_mock}/_calls").json() == []
    rerun = client.post("/tickets/process", json={"id": 5902})
    assert rerun.status_code == 200, rerun.text
    assert any(call["path"] == "/shopify/orders/1100/refunds"
               for call in httpx.get(f"{live_mock}/_calls").json())
    runtime.close()


def test_approval_requires_configured_token_and_named_actor(tmp_path, monkeypatch):
    runtime = RuntimeStub(tmp_path / "secure-approval.db")
    record = runtime.approval_store.ensure_pending(7001, "cancel", "summary", "review", "key")
    monkeypatch.setenv("APPROVAL_TOKEN", "secret-for-test")
    client = TestClient(create_app(runtime))
    assert client.get("/approvals").status_code == 401
    assert client.post(f"/approvals/{record.approval_id}/approve").status_code == 401
    client.headers.update({"X-Approval-Token": "secret-for-test"})
    assert client.post(f"/approvals/{record.approval_id}/approve").status_code == 400
    assert runtime.approval_store.get(record.approval_id).status == "pending"


@pytest.mark.parametrize("action,expected_status", [("approve", "approved"), ("reject", "rejected")])
def test_demo_approval_decision_end_to_end(tmp_path, live_mock, action, expected_status, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "demo")
    monkeypatch.setenv("APPROVAL_TOKEN", "pytest-token")
    client, runtime = make_demo_graph_client(tmp_path, live_mock)
    processed = client.post("/tickets/process", json={"id": 5901})
    assert processed.status_code == 200
    assert runtime.approval_store.list_pending()[0].ticket_id == 5901
    approval_id = runtime.approval_store.list_pending()[0].approval_id
    client.headers.update({"X-Approval-Token": "pytest-token", "X-Approver": "Demo Operator"})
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
    monkeypatch.setenv("LLM_MODE", "demo")
    monkeypatch.setenv("APPROVAL_TOKEN", "pytest-token")
    client, runtime = make_demo_graph_client(tmp_path, live_mock)
    assert client.post("/tickets/process", json={"id": 5901}).status_code == 200
    record = runtime.approval_store.list_pending()[0]
    from mock_server.db import database_path
    with sqlite3.connect(database_path()) as db:
        raw = db.execute("SELECT data FROM orders WHERE id = 1099").fetchone()[0]
        order = json.loads(raw)
        order["fulfillment_status"] = "fulfilled"
        db.execute("UPDATE orders SET data = ? WHERE id = 1099", (json.dumps(order),))
    client.headers.update({"X-Approval-Token": "pytest-token", "X-Approver": "Demo Operator"})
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
