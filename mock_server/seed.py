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
        for table in ("account_sessions", "account_credentials", "order_status_history", "customers", "orders", "tickets", "tracking", "products", "idempotency", "replacement_requests", "write_calls"):
            db.execute(f"DELETE FROM {table}")
        products = [
            {"id": 1, "name": "Cloud Knit Hoodie", "category": "Apparel", "price_cents": 6800,
             "description": "A soft organic cotton layer for cool mornings.", "image": "/ui/images/cloud-hoodie.svg", "color": "Sage"},
            {"id": 2, "name": "Everyday Ceramic Mug", "category": "Home", "price_cents": 2400,
             "description": "Hand-glazed stoneware, made for the daily pour.", "image": "/ui/images/ceramic-mug.svg", "color": "Oat"},
            {"id": 3, "name": "Weekend Market Tote", "category": "Accessories", "price_cents": 3200,
             "description": "A sturdy recycled-canvas carryall with room to spare.", "image": "/ui/images/market-tote.svg", "color": "Clay"},
            {"id": 4, "name": "Ridge Glass Bottle", "category": "Accessories", "price_cents": 2800,
             "description": "Double-wall glass with a protective silicone sleeve.", "image": "/ui/images/glass-bottle.svg", "color": "Moss"},
            {"id": 5, "name": "Softline Throw", "category": "Home", "price_cents": 7400,
             "description": "A breathable woven throw for slower evenings.", "image": "/ui/images/softline-throw.svg", "color": "Sand"},
            {"id": 6, "name": "Trail Daypack", "category": "Accessories", "price_cents": 8900,
             "description": "A light, weather-ready pack for everyday exploring.", "image": "/ui/images/trail-daypack.svg", "color": "Forest"},
        ]
        for product in products:
            product.setdefault("inventory_quantity", 10)
            db.execute("INSERT INTO products VALUES (?, ?)", (product["id"], json.dumps(product)))
        customers = []
        for i in range(1, 22):
            customer = {"id": i, "email": f"customer{i}@example.com", "first_name": f"Customer{i}", "last_name": "Example"}
            if i == 21:
                customer["vip_tier"] = "gold"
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
        # Prepared scenario for an unfulfilled high-value cancellation.
        scenario_order = {
            "id": 1099, "customer_id": 1, "email": customers[0]["email"],
            "created_at": now.isoformat(), "total_price_cents": 14500,
            "currency": "USD", "financial_status": "paid",
            "fulfillment_status": "unfulfilled", "tracking_number": "MOCK1099",
            "tracking_status": "label_created",
        }
        db.execute("INSERT INTO orders VALUES (?, ?, ?)", (1099, 1, json.dumps(scenario_order)))
        scenario_tracking = {"tracking_number": "MOCK1099", "status": "label_created", "events": [
            {"status": "label_created", "timestamp": now.isoformat()},
        ]}
        db.execute("INSERT INTO tracking VALUES (?, ?)", ("MOCK1099", json.dumps(scenario_tracking)))
        scenario_ticket = {
            "id": 5901, "customer_id": 1, "email": customers[0]["email"], "order_id": 1099,
            "subject": "Prepared scenario: cancel high-value unfulfilled order",
            "status": "open", "is_scenario": True,
            "messages": [{"from": "customer", "body": "Please cancel this unfulfilled order."}],
        }
        db.execute("INSERT INTO tickets VALUES (?, ?, ?)", (5901, 1, json.dumps(scenario_ticket)))

        # Prepared customer scenarios: capped refund and identity mismatch.
        for order_id, customer_id, age_days, amount in ((1100, 2, 3, 5000), (1101, 3, 2, 4500)):
            order = {"id": order_id, "customer_id": customer_id,
                     "email": customers[customer_id - 1]["email"],
                     "created_at": (now - timedelta(days=age_days)).isoformat(),
                     "total_price_cents": amount, "currency": "USD", "financial_status": "paid",
                     "fulfillment_status": "fulfilled", "tracking_number": f"MOCK{order_id}",
                     "return_received": order_id == 1100,
                     "tracking_status": "delivered"}
            db.execute("INSERT INTO orders VALUES (?, ?, ?)", (order_id, customer_id, json.dumps(order)))
            db.execute("INSERT INTO tracking VALUES (?, ?)", (f"MOCK{order_id}", json.dumps({
                "tracking_number": f"MOCK{order_id}", "status": "delivered", "events": [{
                    "status": "delivered", "message": "Delivered",
                    "timestamp": (now - timedelta(days=1)).isoformat()}]})))
        for ticket_id, customer_id, order_id, email, subject, body in [
            (5902, 2, 1100, customers[1]["email"], "Prepared capped refund after returned item",
             "The return for my delivered order arrived two days ago. I would like a refund."),
            (5903, 3, 1101, "unverified-scenario@example.com", "Prepared identity mismatch escalation",
             "I want a refund for this order."),
        ]:
            ticket = {"id": ticket_id, "customer_id": customer_id, "email": email,
                      "order_id": order_id, "subject": subject, "status": "open", "is_scenario": True,
                      "messages": [{"from": "customer", "body": body}]}
            db.execute("INSERT INTO tickets VALUES (?, ?, ?)", (ticket_id, customer_id, json.dumps(ticket)))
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

        # Storefront catalogue is the source for order history line items too.
        for row in db.execute("SELECT id, data FROM orders").fetchall():
            order = json.loads(row["data"])
            product = products[(int(row["id"]) - 1) % len(products)]
            order.setdefault("line_items", [{"product_id": product["id"], "name": product["name"],
                                              "quantity": 1, "price_cents": product["price_cents"],
                                              "image": product["image"]}])
            db.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(order), row["id"]))

        # Coherent mock records for the 15 extended policy evaluation cases.
        extended = [
            (1050, 1, "delivered", 2, {"total_price_cents": 6000}, {"requested_refund_cents": 2500}, "Partial refund request", "I paid $60 and request a partial $25 refund.", "partial_refund"),
            (1051, 2, "delivered", 3, {"total_price_cents": 5000, "inventory_available": True, "exchange_item_unused": True, "exchange_original_packaging": True}, {}, "Exchange request", "I would like to exchange this unused item.", "exchange"),
            (1052, 3, "delivered", 1, {"total_price_cents": 4500, "inventory_available": False}, {}, "Replacement unavailable", "My item arrived damaged; please replace it.", "damaged_item"),
            (1053, 4, "delivered", 45, {"total_price_cents": 7000, "item_unused": True, "original_packaging": True}, {}, "Expired return", "I want to return this item.", "return"),
            (1054, 5, "label_created", 0, {"total_price_cents": 3000, "subscription_active": True}, {}, "Subscription request", "Please cancel or pause my subscription.", "subscription_cancel"),
            (1055, 6, "delivered", 2, {"total_price_cents": 8000, "promotion_eligible": True, "promotion_applied": False}, {}, "Promotion missing", "My eligible promo code was not applied.", "promotion"),
            (1056, 7, "delivered", 2, {"total_price_cents": 5000, "duplicate_charge_count": 2}, {}, "Double charge", "I was charged twice for this order.", "duplicate_charge"),
            (1057, 8, "delivered", 3, {"total_price_cents": 5000, "gift_order": True, "inventory_available": True, "exchange_item_unused": True, "exchange_original_packaging": True}, {}, "Gift exchange", "This was a gift; I would like to exchange it.", "gift_order"),
            (1058, 9, "customs_delay", 8, {"total_price_cents": 7500}, {}, "Customs delay", "My international parcel is delayed in customs.", "international_shipping"),
            (1059, 10, "porch_theft_reported", 1, {"total_price_cents": 5000}, {}, "Porch theft", "The carrier says delivered, but my parcel was stolen from the porch.", "porch_theft"),
            (1060, 11, "delivered", 2, {"total_price_cents": 9000}, {"legal_threat": True}, "Legal threat and payment dispute", "I am disputing this and will take legal action.", "legal_threat"),
            (1061, 12, "delivered", 2, {"total_price_cents": 4000}, {}, "Product question", "What material is this product made from?", "product_question"),
            (1062, 13, "label_created", 0, {"total_price_cents": 4000, "fulfillment_status": "unfulfilled"}, {}, "Conflicting request", "Cancel the order and refund me now.", "multi_intent"),
            (1063, 14, "delivered", 1, {"total_price_cents": 3000}, {}, "Pregunta en otro idioma", "Necesito ayuda con mi pedido.", "non_english"),
            (1064, 21, "delivered", 2, {"total_price_cents": 6000}, {}, "VIP priority request", "I am a Gold member and need an update.", "vip_request"),
        ]
        for offset, (order_id, customer_id, tracking_status, age_days, fields, ticket_fields,
                     subject, body, scenario_tag) in enumerate(extended):
            email = customers[customer_id - 1]["email"]
            product = products[(order_id - 1) % len(products)]
            order = {
                "id": order_id, "customer_id": customer_id, "email": email,
                "created_at": (now - timedelta(days=max(age_days, 1))).isoformat(),
                "total_price_cents": fields.pop("total_price_cents"), "currency": "USD",
                "financial_status": "paid",
                "fulfillment_status": fields.pop("fulfillment_status", "fulfilled"),
                "tracking_number": f"MOCK{order_id}", "tracking_status": tracking_status,
                "line_items": [{"product_id": product["id"], "name": product["name"], "quantity": 1,
                                "price_cents": product["price_cents"], "image": product["image"]}],
                **fields,
            }
            db.execute("INSERT INTO orders VALUES (?, ?, ?)", (order_id, customer_id, json.dumps(order)))
            tracking_event = {
                "status": tracking_status,
                "message": scenario_tag.replace("_", " ").title(),
                "timestamp": (now - timedelta(days=age_days)).isoformat(),
            }
            tracking = {"tracking_number": order["tracking_number"], "status": tracking_status,
                        "events": [tracking_event]}
            db.execute("INSERT INTO tracking VALUES (?, ?)", (order["tracking_number"], json.dumps(tracking)))
            ticket = {
                "id": 5030 + offset, "customer_id": customer_id, "email": email,
                "order_id": order_id, "subject": subject, "status": "open",
                "scenario_tag": scenario_tag, **ticket_fields,
                "messages": [{"from": "customer", "body": body}],
            }
            db.execute("INSERT INTO tickets VALUES (?, ?, ?)",
                       (ticket["id"], customer_id, json.dumps(ticket)))
