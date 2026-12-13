import json

import pytest
from fastapi.testclient import TestClient
from mock_server.main import app
from mock_server.seed import SCENARIOS, seed_database
from mock_server import db as store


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
    orders = client.get("/shopify/customers/1/orders").json()
    assert len(orders) == 4
    assert any(order["id"] == 1099 for order in orders)
    assert client.get("/shopify/orders/1001/fulfillments").status_code == 200
    assert client.post("/shopify/orders/1002/replacements", headers={"idempotency-key": "replace-1"}).status_code == 200
    assert client.post("/shopify/orders/1001/cancel", headers={"idempotency-key": "cancel-fulfilled"}).status_code == 409
    assert client.post("/shopify/orders/1040/cancel", headers={"idempotency-key": "cancel-1040"}).status_code == 200


def test_mock_lists_tickets(client):
    tickets = client.get("/tickets").json()
    assert any(ticket["id"] == 5001 for ticket in tickets)
    assert any(ticket["id"] == 5020 for ticket in tickets)


def test_product_catalog_and_seeded_order_line_items(client):
    catalog = client.get("/shopify/products").json()
    assert len(catalog) >= 6
    assert {"name", "category", "price_cents", "image", "description"} <= set(catalog[0])
    order = client.get("/shopify/orders/1100").json()
    assert order["line_items"]
    assert order["line_items"][0]["product_id"] in {item["id"] for item in catalog}
    exchange_order = client.get("/shopify/orders/1051").json()
    assert exchange_order["line_items"][0]["name"] == "Cloud Knit Hoodie"


def test_demo_checkout_creates_order_from_catalog_and_is_idempotent(client):
    payload = {"customer_name": "Demo Customer", "email": "demo-checkout@example.com",
               "items": [{"product_id": 2, "quantity": 2}]}
    headers = {"idempotency-key": "checkout-demo-0001"}
    first = client.post("/shopify/orders", json=payload, headers=headers)
    again = client.post("/shopify/orders", json=payload, headers=headers)
    assert first.status_code == again.status_code == 200
    assert first.json() == again.json()
    order = first.json()["order"]
    assert order["total_price_cents"] == 4800
    assert order["line_items"][0]["name"] == "Everyday Ceramic Mug"
    assert order["payment_status"] == "simulated"
    assert client.get(f"/shopify/orders/{order['id']}").json()["email"] == "demo-checkout@example.com"
    calls = client.get("/_calls").json()
    assert sum(call["path"] == "/shopify/orders" and
               call["idempotency_key"] == "checkout-demo-0001" for call in calls) == 2


def test_demo_account_authentication_and_customer_scoped_orders(client):
    registered = client.post("/shopify/accounts/register", json={"name": "New Customer",
        "email": "new-account@example.com", "password": "correct-horse-7"})
    assert registered.status_code == 200
    token = registered.json()["access_token"]
    assert len(token) > 30
    assert client.post("/shopify/accounts/register", json={"name": "Duplicate",
        "email": "new-account@example.com", "password": "correct-horse-7"}).status_code == 409
    assert client.post("/shopify/accounts/login", json={"email": "new-account@example.com",
        "password": "wrong-password"}).status_code == 401
    logged_in = client.post("/shopify/accounts/login", json={"email": "new-account@example.com",
        "password": "correct-horse-7"})
    assert logged_in.status_code == 200
    orders = client.get("/shopify/accounts/me/orders",
                        headers={"Authorization": f"Bearer {logged_in.json()['access_token']}"})
    assert orders.status_code == 200 and orders.json() == []
    assert client.get("/shopify/accounts/me/orders").status_code == 401


def test_account_recent_orders_are_newest_first_and_limited_to_ten(client):
    registered = client.post("/shopify/accounts/register", json={
        "email": "customer2@example.com", "password": "correct-horse-7",
    })
    assert registered.status_code == 200
    token = registered.json()["access_token"]
    orders = client.get("/shopify/accounts/me/orders",
                        headers={"Authorization": f"Bearer {token}"}).json()
    assert 1051 in [order["id"] for order in orders]
    assert len(orders) <= 10
    assert [order.get("created_at", "") for order in orders] == sorted(
        [order.get("created_at", "") for order in orders], reverse=True,
    )


def test_operator_status_updates_are_persisted_and_transition_checked(client):
    changed = client.patch("/shopify/operator/orders/1041/status", json={"status": "out_for_delivery"},
                           headers={"x-operator-name": "Demo Agent"})
    assert changed.status_code == 200
    assert changed.json()["status"] == "out_for_delivery"
    assert client.get("/shopify/orders/1041").json()["tracking_status"] == "out_for_delivery"
    assert client.get("/carrier/tracking/MOCK1041").json()["status"] == "out_for_delivery"
    history = client.get("/shopify/operator/orders/1041/history").json()
    assert history[-1]["actor"] == "Demo Agent"
    assert history[-1]["new_status"] == "out_for_delivery"
    assert client.patch("/shopify/operator/orders/1041/status", json={"status": "processing"}).status_code == 409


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


def test_cancel_and_replacement_idempotency(client):
    replace_headers = {"idempotency-key": "same-replacement"}
    replacement_a = client.post("/shopify/orders/1002/replacements", headers=replace_headers)
    replacement_b = client.post("/shopify/orders/1002/replacements", headers=replace_headers)
    assert replacement_a.status_code == replacement_b.status_code == 200
    assert replacement_a.json() == replacement_b.json()
    request = replacement_a.json()
    assert request["status"] == "requested" and request["persisted"] is True
    assert request["processing_started"] is False and request["fulfilled"] is False
    stored = client.get("/shopify/orders/1002/replacements").json()
    assert stored["count"] == 1
    assert stored["requests"][0]["id"] == request["replacement_request_id"]
    distinct_key_duplicate = client.post(
        "/shopify/orders/1002/replacements", headers={"idempotency-key": "different-replacement-turn"},
    )
    assert distinct_key_duplicate.status_code == 200
    assert distinct_key_duplicate.json()["duplicate_request"] is True
    assert distinct_key_duplicate.json()["replacement_request_id"] == request["replacement_request_id"]
    assert client.get("/shopify/orders/1002/replacements").json()["count"] == 1
    cancel_headers = {"idempotency-key": "same-cancellation"}
    cancel_a = client.post("/shopify/orders/1040/cancel", headers=cancel_headers)
    cancel_b = client.post("/shopify/orders/1040/cancel", headers=cancel_headers)
    assert cancel_a.status_code == cancel_b.status_code == 200
    assert cancel_a.json() == cancel_b.json()
    assert cancel_b.json()["cancelled"] is True
    assert cancel_b.json()["status"] == "cancelled"
    assert client.get("/shopify/orders/1040").json()["status"] == "cancelled"
    assert client.get("/shopify/operator/orders/1040/history").json()[-1]["new_status"] == "cancelled"
    cannot_ship_cancelled = client.patch("/shopify/operator/orders/1040/status", json={"status": "shipped"})
    assert cannot_ship_cancelled.status_code == 409


def test_legacy_cancelled_flag_overrides_stale_order_status_on_reads(client):
    order = store.get("orders", "id", 1040)
    order.update({"cancelled": True, "status": "shipped", "fulfillment_status": "fulfilled"})
    with store.connect() as db:
        db.execute("UPDATE orders SET data=? WHERE id=?", (json.dumps(order), 1040))

    assert client.get("/shopify/orders/1040").json()["status"] == "cancelled"
    assert next(row for row in client.get("/shopify/operator/orders").json()
                if row["id"] == 1040)["status"] == "cancelled"


def test_replacement_request_is_persisted_and_readable_with_explicit_stage(client):
    response = client.post(
        "/shopify/orders/1002/replacements",
        headers={"idempotency-key": "replacement-readback", "content-type": "application/json"},
        json={"replacement_product_id": 6},
    )
    assert response.status_code == 200
    request = response.json()
    assert request["status"] == "requested"
    assert request["replacement_product"] == {"id": 6, "name": "Trail Daypack"}
    stored = client.get("/shopify/orders/1002/replacements").json()
    assert stored["requests"][0]["replacement_product_id"] == 6
    assert stored["requests"][0]["processing_started"] is False
    assert stored["requests"][0]["fulfilled"] is False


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
    assert names == {
        "shipping", "refunds", "returns", "damaged_items", "cancellation", "escalation",
        "exchanges", "subscriptions", "promotions", "international_shipping",
        "chargebacks_legal", "loyalty_vip", "product_faq", "accounts",
    }
    assert "REF-2" in client.get("/policies/refunds").text


def test_seed_includes_the_15_extended_policy_scenarios(tmp_path):
    import json
    import sqlite3
    from mock_server.seed import seed_database

    database = tmp_path / "extended-seed.db"
    seed_database(str(database))
    with sqlite3.connect(database) as db:
        ids = {row[0] for row in db.execute("SELECT id FROM tickets WHERE id BETWEEN 5030 AND 5044")}
        gift = json.loads(db.execute("SELECT data FROM orders WHERE id = 1057").fetchone()[0])
        vip = json.loads(db.execute("SELECT data FROM customers WHERE id = 21").fetchone()[0])
    assert ids == set(range(5030, 5045))
    assert gift["gift_order"] is True
    assert vip["vip_tier"] == "gold"


def test_service_startup_preserves_existing_mock_store(tmp_path, monkeypatch):
    import json
    import sqlite3

    database = tmp_path / "persistent.db"
    monkeypatch.setenv("DATABASE_PATH", str(database))
    seed_database(str(database))
    with sqlite3.connect(database) as db:
        row = db.execute("SELECT data FROM customers WHERE id=1").fetchone()
        customer = json.loads(row[0])
        customer["first_name"] = "PersistedCustomer"
        db.execute("UPDATE customers SET data=? WHERE id=1", (json.dumps(customer),))
        db.execute("INSERT INTO write_calls(method,path,body,idempotency_key,timestamp) VALUES('POST','/synthetic','{}','persist-test','now')")

    with TestClient(app) as test_client:
        assert test_client.get("/shopify/customers/1").json()["first_name"] == "PersistedCustomer"
        replacement = test_client.post(
            "/shopify/orders/1002/replacements",
            headers={"idempotency-key": "persisted-replacement-after-restart"},
        )
        assert replacement.status_code == 200
        replacement_id = replacement.json()["replacement_request_id"]
    with TestClient(app) as test_client:
        assert test_client.get("/shopify/customers/1").json()["first_name"] == "PersistedCustomer"
        assert any(call["path"] == "/synthetic" for call in test_client.get("/_calls").json())
        stored = test_client.get("/shopify/orders/1002/replacements").json()
        assert any(item["id"] == replacement_id for item in stored["requests"])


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



