import pytest
from fastapi.testclient import TestClient
from mock_server.main import app
from mock_server.seed import SCENARIOS, seed_database


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_PATH", str(db))
    seed_database(str(db))
    with TestClient(app) as test_client:
        yield test_client


def test_shopify_endpoints(client):
    assert client.get("/shopify/customers?email=customer1@example.com").status_code == 200
    assert client.get("/shopify/customers/1").json()["id"] == 1
    assert client.get("/shopify/orders/1001").json()["id"] == 1001
    assert len(client.get("/shopify/customers/1/orders").json()) == 2
    assert client.get("/shopify/orders/1001/fulfillments").status_code == 200
    assert client.post("/shopify/orders/1002/replacements").status_code == 200
    assert client.post("/shopify/orders/1001/cancel").status_code == 409
    assert client.post("/shopify/orders/1040/cancel").status_code == 200


def test_mock_lists_tickets(client):
    tickets = client.get("/tickets").json()
    assert any(ticket["id"] == 5001 for ticket in tickets)
    assert any(ticket["id"] == 5020 for ticket in tickets)


def test_mock_write_log_records_every_business_write_and_can_reset(client):
    client.post("/_calls/reset")
    client.post("/shopify/orders/1001/refunds", headers={"idempotency-key": "refund-log"})
    client.post("/shopify/orders/1002/replacements", headers={"idempotency-key": "replace-log"})
    client.post("/shopify/orders/1040/cancel", headers={"idempotency-key": "cancel-log"})
    client.post("/shopify/orders/1003/address", headers={"idempotency-key": "address-log"},
                json={"address": {"city": "London"}})
    client.post("/gorgias/tickets/5001/escalate", headers={"idempotency-key": "escalate-log"},
                json={"summary": "Repeat contact", "recommended_action": "Review shipment"})
    client.post("/gorgias/tickets/5001/messages", headers={"idempotency-key": "reply-log"},
                json={"body": "We will follow up shortly."})

    calls = client.get("/_calls").json()
    assert [call["path"] for call in calls] == [
        "/shopify/orders/1001/refunds",
        "/shopify/orders/1002/replacements",
        "/shopify/orders/1040/cancel",
        "/shopify/orders/1003/address",
        "/gorgias/tickets/5001/escalate",
        "/gorgias/tickets/5001/messages",
    ]
    assert calls[0]["method"] == "POST"
    assert calls[3]["body"] == {"address": {"city": "London"}}
    assert calls[4]["body"]["recommended_action"] == "Review shipment"
    assert calls[5]["idempotency_key"] == "reply-log"
    assert all(call["timestamp"] for call in calls)

    assert client.post("/_calls/reset").json() == {"status": "reset"}
    assert client.get("/_calls").json() == []


def test_refund_idempotency(client):
    headers = {"idempotency-key": "key-1"}
    first = client.post("/shopify/orders/1001/refunds", headers=headers)
    second = client.post("/shopify/orders/1001/refunds", headers=headers)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()


def test_tracking_scenarios(client):
    found = {client.get(f"/carrier/tracking/MOCK{1001+i}").json()["status"] for i in range(10)}
    assert found == set(SCENARIOS)


def test_gorgias_endpoints_and_sample_case(client):
    ticket = client.get("/gorgias/tickets/5001").json()
    assert ticket["order_id"] == 1001
    order = client.get(f"/shopify/orders/{ticket['order_id']}").json()
    assert order["tracking_status"] == "stuck"
    assert client.get(f"/carrier/tracking/{order['tracking_number']}").json()["status"] == "stuck"
    from datetime import datetime, timezone
    assert 14 <= (datetime.now(timezone.utc) - datetime.fromisoformat(order["created_at"])).days <= 15
    assert len([m for m in ticket["messages"] if m["from"] == "support"]) == 2
    assert "refund" in ticket["messages"][-1]["body"]
    assert client.get("/gorgias/customers/1/tickets").status_code == 200
    assert client.post("/gorgias/tickets/5001/messages", json={"body": "Reviewing."}).status_code == 200
    assert client.post("/gorgias/tickets/5001/escalate", json={"reason": "test"}).json()["status"] == "escalated"


def test_second_sample_is_stuck_under_cap_without_prior_contacts(client):
    ticket = client.get("/gorgias/tickets/5020").json()
    order = client.get("/shopify/orders/1041").json()
    tracking = client.get("/carrier/tracking/MOCK1041").json()
    history = client.get("/gorgias/customers/20/tickets").json()
    assert ticket["order_id"] == 1041
    assert order["tracking_status"] == tracking["status"] == "stuck"
    assert int(order["total_price_cents"]) < 10_000
    assert history == [ticket]
    assert not [message for message in ticket["messages"][:-1] if message["from"] == "support"]


def test_policy_endpoints(client):
    names = {item["name"] for item in client.get("/policies").json()}
    assert names == {"shipping", "refunds", "returns", "damaged_items", "cancellation", "escalation"}
    assert "REF-2" in client.get("/policies/refunds").text


def test_edge_fixtures(client):
    assert client.get("/gorgias/tickets/5011").json()["email"] != client.get("/shopify/orders/1036").json()["email"]
    assert client.get("/gorgias/tickets/5012").json()["order_id"] is None
    assert client.get("/shopify/orders/1038").json()["financial_status"] == "refunded"
    from decimal import Decimal
    assert Decimal(client.get("/shopify/orders/1037").json()["total_price"]) > Decimal("100.00")
    assert client.post("/shopify/orders/1038/refunds", headers={"idempotency-key": "already-refunded"}).status_code == 409


def test_schemas_import():
    from agent.schemas import Decision, Resolution
    assert Decision(resolution=Resolution.refund, confidence=0.9).confidence == 0.9


def test_tickets_process_endpoint(client):
    """Test POST /tickets/process endpoint."""
    ticket = client.post("/tickets/process", json={"ticket_id": 5001})
    assert ticket.status_code == 200
    assert "id" in ticket.json()

def test_tickets_trace_endpoint(client):
    """Test GET /tickets/{id}/trace endpoint."""
    trace = client.get("/tickets/5001/trace")
    assert trace.status_code == 200
    data = trace.json()
    assert "ticket_id" in data
    assert "data" in data

def test_approvals_list_endpoint(client):
    """Test GET /approvals endpoint."""
    approvals = client.get("/approvals")
    assert approvals.status_code == 200
    assert isinstance(approvals.json(), list)

def test_approvals_approve_endpoint(client):
    """Test POST /approvals/{id}/approve endpoint."""
    # First create an approval by processing a ticket
    client.post("/tickets/process", json={"ticket_id": 5001})
    approve = client.post("/approvals/1/approve", json={})
    assert approve.status_code == 200
    assert approve.json()["status"] == "approved"

def test_approvals_reject_endpoint(client):
    """Test POST /approvals/{id}/reject endpoint."""
    # First create an approval by processing a ticket
    client.post("/tickets/process", json={"ticket_id": 5001})
    reject = client.post("/approvals/1/reject", json={})
    assert reject.status_code == 200
    assert reject.json()["status"] == "rejected"
