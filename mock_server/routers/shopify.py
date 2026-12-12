import json
import re
from datetime import datetime, timezone
from pydantic import BaseModel, ConfigDict, Field, field_validator
from fastapi import APIRouter, Header, HTTPException

from mock_server import db as store

router = APIRouter(prefix="/shopify", tags=["Shopify mock"])


class CheckoutItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: int = Field(gt=0)
    quantity: int = Field(ge=1, le=5)


class CheckoutPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    items: list[CheckoutItem] = Field(min_length=1, max_length=10)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        normalized = value.strip().casefold()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized):
            raise ValueError("Enter a valid email address.")
        return normalized

    @field_validator("customer_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Enter your name.")
        return normalized


@router.post("/orders")
def create_demo_order(payload: CheckoutPayload, idempotency_key: str = Header(alias="idempotency-key")):
    if not 8 <= len(idempotency_key) <= 128:
        raise HTTPException(400, "A valid checkout request ID is required.")
    key = f"checkout:{idempotency_key}"
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT response FROM idempotency WHERE key=?", (key,)).fetchone()
        if prior:
            return json.loads(prior["response"])
        products = {int(row["id"]): json.loads(row["data"])
                    for row in db.execute("SELECT id, data FROM products").fetchall()}
        items = []
        for requested in payload.items:
            product = products.get(requested.product_id)
            if product is None:
                raise HTTPException(404, "A selected product is no longer available.")
            items.append({"product_id": product["id"], "name": product["name"],
                          "quantity": requested.quantity, "price_cents": product["price_cents"],
                          "image": product["image"]})
        total = sum(item["quantity"] * item["price_cents"] for item in items)
        if total > 200_000:
            raise HTTPException(400, "Demo orders are limited to $2,000.")

        customer_row = next((row for row in db.execute("SELECT id, data FROM customers").fetchall()
                             if json.loads(row["data"])["email"].casefold() == payload.email), None)
        if customer_row:
            customer_id = int(customer_row["id"])
            customer = json.loads(customer_row["data"])
        else:
            customer_id = int(db.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM customers").fetchone()[0])
            parts = payload.customer_name.split(maxsplit=1)
            customer = {"id": customer_id, "email": payload.email,
                        "first_name": parts[0], "last_name": parts[1] if len(parts) > 1 else ""}
            db.execute("INSERT INTO customers(id, data) VALUES (?, ?)",
                       (customer_id, json.dumps(customer)))
        order_id = int(db.execute("SELECT COALESCE(MAX(id), 1000) + 1 FROM orders").fetchone()[0])
        created_at = datetime.now(timezone.utc).isoformat()
        order = {"id": order_id, "customer_id": customer_id, "email": payload.email,
                 "created_at": created_at, "total_price_cents": total, "currency": "USD",
                 "financial_status": "paid", "payment_status": "simulated",
                 "fulfillment_status": "unfulfilled", "tracking_number": f"DEMO{order_id}",
                 "tracking_status": "processing", "line_items": items}
        db.execute("INSERT INTO orders(id, customer_id, data) VALUES (?, ?, ?)",
                   (order_id, customer_id, json.dumps(order)))
        db.execute("INSERT INTO tracking(tracking_number, data) VALUES (?, ?)",
                   (order["tracking_number"], json.dumps({"tracking_number": order["tracking_number"],
                    "status": "processing", "events": [{"status": "order_placed",
                    "message": "Your demo order was placed.", "timestamp": created_at}]})))
        result = {"customer": customer, "order": order, "payment": "simulated; no payment was collected"}
        db.execute("INSERT INTO idempotency(key, response) VALUES (?, ?)", (key, json.dumps(result)))
        return result


@router.get("/customers")
def customers(email: str):
    return [c for c in store.all_rows("customers") if c["email"].lower() == email.lower()]


@router.get("/products")
def products():
    return store.all_rows("products")


@router.get("/customers/{customer_id}")
def customer(customer_id: int):
    result = store.get("customers", "id", customer_id)
    if not result:
        raise HTTPException(404, "Customer not found")
    return result


@router.get("/orders/{order_id}")
def order(order_id: int):
    result = store.get("orders", "id", order_id)
    if not result:
        raise HTTPException(404, "Order not found")
    cents = result["total_price_cents"]
    return {**result, "name": f"#{result['id']}", "total_price": _format_money(cents),
            "fulfillments": [_fulfillment(result)]}


def _format_money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def _fulfillment(order: dict) -> dict:
    return {"id": order["id"] + 50000, "order_id": order["id"], "tracking_number": order["tracking_number"],
            "tracking_company": "Mock Carrier", "status": order["tracking_status"]}


@router.get("/customers/{customer_id}/orders")
def customer_orders(customer_id: int):
    return [o for o in store.all_rows("orders") if o["customer_id"] == customer_id]


@router.get("/orders/{order_id}/fulfillments")
def fulfillments(order_id: int):
    result = store.get("orders", "id", order_id)
    if not result:
        raise HTTPException(404, "Order not found")
    return [_fulfillment(result)]


@router.post("/orders/{order_id}/refunds")
def refund(order_id: int, idempotency_key: str = Header(alias="idempotency-key")):
    with store.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute("SELECT response FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
        if existing:
            return json.loads(existing["response"])
        row = connection.execute("SELECT data FROM orders WHERE id = ?", (order_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Order not found")
        result = json.loads(row["data"])
        if result["financial_status"] == "refunded":
            raise HTTPException(409, "Order is already refunded")
        response = {"id": 900000 + order_id, "order_id": order_id, "status": "success",
                    "amount": _format_money(result["total_price_cents"])}
        connection.execute("INSERT INTO idempotency VALUES (?, ?)", (idempotency_key, json.dumps(response)))
        result["financial_status"] = "refunded"
        connection.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(result), order_id))
    return response


@router.post("/orders/{order_id}/replacements")
def replacement(order_id: int, idempotency_key: str = Header(alias="idempotency-key")):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT response FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
        if existing:
            return json.loads(existing["response"])
        order = db.execute("SELECT 1 FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            raise HTTPException(404, "Order not found")
        response = {"id": 700000 + order_id, "order_id": order_id, "status": "created"}
        db.execute("INSERT INTO idempotency(key, response) VALUES (?, ?)",
                   (idempotency_key, json.dumps(response)))
    return response


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: int, idempotency_key: str = Header(alias="idempotency-key")):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT response FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
        if existing:
            return json.loads(existing["response"])
        row = db.execute("SELECT data FROM orders WHERE id = ?", (order_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Order not found")
        result = json.loads(row["data"])
        if result["fulfillment_status"] == "fulfilled":
            raise HTTPException(409, "Fulfilled orders cannot be cancelled")
        result["cancelled_at"] = "now"
        result["cancelled"] = True
        db.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(result), order_id))
        db.execute("INSERT INTO idempotency(key, response) VALUES (?, ?)",
                   (idempotency_key, json.dumps(result)))
    return result


@router.post("/orders/{order_id}/address")
def update_address(order_id: int, body: dict, idempotency_key: str = Header(alias="idempotency-key")):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        cached = db.execute("SELECT response FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
        if cached:
            return json.loads(cached["response"])
        row = db.execute("SELECT data FROM orders WHERE id = ?", (order_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Order not found")
        order_data = json.loads(row["data"])
        address = body.get("address")
        if not isinstance(address, dict) or not address:
            raise HTTPException(422, "A non-empty address object is required")
        order_data["shipping_address"] = address
        response = {"order_id": order_id, "shipping_address": address, "status": "updated"}
        db.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(order_data), order_id))
        db.execute("INSERT INTO idempotency(key, response) VALUES (?, ?)",
                   (idempotency_key, json.dumps(response)))
    return response
