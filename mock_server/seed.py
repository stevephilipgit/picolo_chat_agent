import json
import random
from datetime import datetime, timedelta, timezone

from mock_server.db import connect, init_db

SCENARIOS = ["in_transit", "stuck", "lost", "delivered_disputed", "returned_to_sender"]


def seed_database(path: str | None = None) -> None:
    rng = random.Random(72419)
    now = datetime.now(timezone.utc)
    init_db(path)
    with connect(path) as db:
        for table in ("customers", "orders", "tickets", "tracking", "idempotency", "write_calls"):
            db.execute(f"DELETE FROM {table}")
        customers = []
        for i in range(1, 21):
            customer = {"id": i, "email": f"customer{i}@example.com", "first_name": f"Customer{i}", "last_name": "Example"}
            customers.append(customer)
            db.execute("INSERT INTO customers VALUES (?, ?)", (i, json.dumps(customer)))
        for i in range(40):
            customer_id = i % 20 + 1
            scenario = "stuck" if i == 0 else SCENARIOS[(i + 1) % len(SCENARIOS)]
            order_id = 1001 + i
            age = 14 if i == 0 else rng.randint(1, 70)
            email = customers[customer_id - 1]["email"]
            if i == 35:
                email = "different@example.com"
            order = {"id": order_id, "customer_id": customer_id, "email": email,
                     "created_at": (now - timedelta(days=age)).isoformat(),
                     "total_price_cents": 14500 if i == 36 else rng.randint(1800, 9500),
                     "currency": "USD", "financial_status": "refunded" if i == 37 else "paid",
                     "fulfillment_status": "unfulfilled" if i == 39 else "fulfilled",
                     "tracking_number": f"MOCK{order_id}", "tracking_status": scenario}
            db.execute("INSERT INTO orders VALUES (?, ?, ?)", (order_id, customer_id, json.dumps(order)))
            events = [{"status": "label_created", "message": "Shipment information received",
                       "timestamp": (now - timedelta(days=max(age - 1, 0))).isoformat()}]
            if scenario == "stuck":
                events.append({"status": "in_transit", "message": "Departed regional facility",
                               "timestamp": (now - timedelta(days=8)).isoformat()})
            elif scenario != "lost":
                events.append({"status": scenario, "message": scenario.replace("_", " ").title(),
                               "timestamp": (now - timedelta(days=1)).isoformat()})
            tracking = {"tracking_number": f"MOCK{order_id}", "status": scenario, "events": events}
            db.execute("INSERT INTO tracking VALUES (?, ?)", (tracking["tracking_number"], json.dumps(tracking)))
        messages = [
            {"from": "customer", "body": "Where is my order?", "created_at": (now-timedelta(days=8)).isoformat()},
            {"from": "support", "body": "We are checking with the carrier.", "created_at": (now-timedelta(days=7)).isoformat()},
            {"from": "customer", "body": "Any update?", "created_at": (now-timedelta(days=3)).isoformat()},
            {"from": "support", "body": "It is still in transit; please allow more time.", "created_at": (now-timedelta(days=2)).isoformat()},
            {"from": "customer", "body": "I demand a refund.", "created_at": now.isoformat()},
        ]
        sample = {"id": 5001, "customer_id": 1, "email": customers[0]["email"], "order_id": 1001,
                  "subject": "My package has not moved and I want a refund", "status": "open", "messages": messages}
        db.execute("INSERT INTO tickets VALUES (?, ?, ?)", (5001, 1, json.dumps(sample)))
        sample_two_order_id = 1041
        sample_two_order = {
            "id": sample_two_order_id, "customer_id": 20, "email": customers[19]["email"],
            "created_at": (now - timedelta(days=8)).isoformat(), "total_price_cents": 7500,
            "currency": "USD", "financial_status": "paid", "fulfillment_status": "fulfilled",
            "tracking_number": f"MOCK{sample_two_order_id}", "tracking_status": "stuck",
        }
        db.execute("INSERT INTO orders VALUES (?, ?, ?)",
                   (sample_two_order_id, 20, json.dumps(sample_two_order)))
        sample_two_tracking = {
            "tracking_number": f"MOCK{sample_two_order_id}", "status": "stuck",
            "events": [
                {"status": "label_created", "message": "Shipment information received",
                 "timestamp": (now - timedelta(days=8)).isoformat()},
                {"status": "in_transit", "message": "Departed regional facility",
                 "timestamp": (now - timedelta(days=8)).isoformat()},
            ],
        }
        db.execute("INSERT INTO tracking VALUES (?, ?)",
                   (sample_two_tracking["tracking_number"], json.dumps(sample_two_tracking)))
        sample_two = {
            "id": 5020, "customer_id": 20, "email": customers[19]["email"],
            "order_id": sample_two_order_id, "subject": "My order is stuck; I want a refund",
            "status": "open",
            "messages": [{"from": "customer", "body": "My tracking has not moved. I want a refund.",
                          "created_at": now.isoformat()}],
        }
        db.execute("INSERT INTO tickets VALUES (?, ?, ?)", (5020, 20, json.dumps(sample_two)))
        # A deterministic over-cap demo request. The scripted FakeLLM selects
        # cancel; CAN-1 is not auto-approvable, so the graph pauses for a person.
        demo_order = {
            "id": 1099, "customer_id": 1, "email": customers[0]["email"],
            "created_at": now.isoformat(), "total_price_cents": 14500,
            "currency": "USD", "financial_status": "paid",
            "fulfillment_status": "unfulfilled", "tracking_number": "MOCK1099",
            "tracking_status": "label_created",
        }
        db.execute("INSERT INTO orders VALUES (?, ?, ?)", (1099, 1, json.dumps(demo_order)))
        demo_tracking = {"tracking_number": "MOCK1099", "status": "label_created", "events": [
            {"status": "label_created", "timestamp": now.isoformat()},
        ]}
        db.execute("INSERT INTO tracking VALUES (?, ?)", ("MOCK1099", json.dumps(demo_tracking)))
        demo_ticket = {
            "id": 5901, "customer_id": 1, "email": customers[0]["email"], "order_id": 1099,
            "subject": "Demo approval: cancel high-value unfulfilled order",
            "status": "open", "is_demo": True,
            "messages": [{"from": "customer", "body": "Please cancel this unfulfilled order."}],
        }
        db.execute("INSERT INTO tickets VALUES (?, ?, ?)", (5901, 1, json.dumps(demo_ticket)))
        for ticket_id, customer_id, order_id, email, subject in [
            (5011, 2, 1036, "mismatch@example.com", "Order email mismatch"),
            (5012, 3, None, customers[2]["email"], "Missing order id"),
        ]:
            ticket = {"id": ticket_id, "customer_id": customer_id, "email": email, "order_id": order_id,
                      "subject": subject, "status": "open", "messages": []}
            db.execute("INSERT INTO tickets VALUES (?, ?, ?)", (ticket_id, customer_id, json.dumps(ticket)))
        for n in range(2, 11):
            customer_id = (n - 1) % 20 + 1
            ticket = {"id": 5000+n, "customer_id": customer_id, "email": customers[customer_id-1]["email"],
                      "order_id": 1000+n, "subject": "Order support request", "status": "open", "messages": []}
            db.execute("INSERT INTO tickets VALUES (?, ?, ?)", (ticket["id"], customer_id, json.dumps(ticket)))
        customers[3]["refund_count"] = 3
        db.execute("UPDATE customers SET data = ? WHERE id = 4", (json.dumps(customers[3]),))
