import httpx
import threading
import time

from fastapi.testclient import TestClient

from agent.api import create_app
from agent.approvals import ApprovalStore
from agent.graph import initial_state
from agent.state import AuditEntry


class RuntimeStub:
    def __init__(self, path):
        self.approval_store = ApprovalStore(str(path))
        self.calls = 0
        self.trace_entries = []
        self.processed = set()

    def process(self, ticket):
        self.calls += 1
        self.processed.add(ticket["id"])
        time.sleep(0.03)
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
        return httpx.Response(404)
    app.state.fetch_ticket = missing_ticket
    return TestClient(app)

def test_process_trace_and_concurrent_duplicate_is_idempotent(tmp_path):
    runtime = RuntimeStub(tmp_path / "agent.db")
    client = api_client(runtime)
    payload = {"id": 5001, "subject": "stuck", "body": "<script>alert(1)</script>"}
    with concurrent_requests(client, payload) as responses:
        assert all(response.status_code == 200 for response in responses)
    assert runtime.calls == 1
    node = client.get("/tickets/5001/trace").json()["nodes"][0]
    assert node["node"] == "ingest"
    assert (node["model"], node["tokens"], node["latency_ms"], node["branch_taken"]) == ("fake", 3, 12, "classify")
    assert node["rule_fired"] == ["SHIP-2"]
    assert client.get("/tickets/9999/trace").status_code == 404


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


def test_api_payload_errors_and_size_limit(tmp_path):
    client = api_client(RuntimeStub(tmp_path / "agent.db"))
    assert client.post("/tickets/process", json={"subject": "missing id"}).status_code == 422
    assert client.post("/tickets/process", content=b"{" + b" " * (64 * 1024 + 1)).status_code == 413
