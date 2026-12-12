import json
from fastapi import APIRouter, Header, HTTPException

from mock_server import db as store

router = APIRouter(prefix="/shopify", tags=["Shopify mock"])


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
