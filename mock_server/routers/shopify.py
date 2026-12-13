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


class ReplacementPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    replacement_product_id: int = Field(gt=0)


@router.post("/orders")
def create_order(payload: CheckoutPayload, idempotency_key: str = Header(alias="idempotency-key")):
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
            raise HTTPException(400, "Orders are limited to $2,000.")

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
                 "fulfillment_status": "unfulfilled", "tracking_number": f"MOCK{order_id}",
                 "tracking_status": "processing", "line_items": items}
        db.execute("INSERT INTO orders(id, customer_id, data) VALUES (?, ?, ?)",
                   (order_id, customer_id, json.dumps(order)))
        db.execute("INSERT INTO tracking(tracking_number, data) VALUES (?, ?)",
                   (order["tracking_number"], json.dumps({"tracking_number": order["tracking_number"],
                    "status": "processing", "events": [{"status": "order_placed",
                    "message": "Your order was placed.", "timestamp": created_at}]})))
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
        if result.get("deleted_at"):
            raise HTTPException(404, "Order not found")
        if result["financial_status"] == "refunded":
            raise HTTPException(409, "Order is already refunded")
        response = {"id": 900000 + order_id, "order_id": order_id, "status": "success",
                    "amount": _format_money(result["total_price_cents"])}
        connection.execute("INSERT INTO idempotency VALUES (?, ?)", (idempotency_key, json.dumps(response)))
        result["financial_status"] = "refunded"
        connection.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(result), order_id))
    return response


@router.post("/orders/{order_id}/replacements")
def replacement(order_id: int, payload: ReplacementPayload | None = None,
                idempotency_key: str = Header(alias="idempotency-key")):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT response FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
        if existing:
            return json.loads(existing["response"])
        order = db.execute("SELECT data FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order is None or json.loads(order["data"]).get("deleted_at"):
            raise HTTPException(404, "Order not found")
        prior = db.execute(
            "SELECT id,replacement_product_id,status,created_at FROM replacement_requests "
            "WHERE order_id=? ORDER BY id LIMIT 1", (order_id,),
        ).fetchone()
        if prior is not None:
            response = {"id": prior["id"], "replacement_request_id": prior["id"], "order_id": order_id,
                        "status": prior["status"], "persisted": True,
                        "processing_started": prior["status"] in {"processing", "fulfilled"},
                        "fulfilled": prior["status"] == "fulfilled", "created_at": prior["created_at"],
                        "duplicate_request": True}
            db.execute("INSERT INTO idempotency(key, response) VALUES (?, ?)",
                       (idempotency_key, json.dumps(response)))
            return response
        replacement_product_id = payload.replacement_product_id if payload is not None else None
        replacement_product = None
        if payload is not None:
            row = db.execute("SELECT data FROM products WHERE id=?", (payload.replacement_product_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "Replacement product not found")
            product = json.loads(row["data"])
            quantity = int(product.get("inventory_quantity", 0))
            if quantity <= 0:
                raise HTTPException(409, "Replacement product is out of stock")
            product["inventory_quantity"] = quantity - 1
            db.execute("UPDATE products SET data=? WHERE id=?", (json.dumps(product), payload.replacement_product_id))
            replacement_product = {"id": product["id"], "name": product["name"]}
        created_at = datetime.now(timezone.utc).isoformat()
        cursor = db.execute(
            "INSERT INTO replacement_requests(order_id,replacement_product_id,status,created_at,idempotency_key) "
            "VALUES(?,?, 'requested', ?, ?)",
            (order_id, replacement_product_id, created_at, idempotency_key),
        )
        request_id = int(cursor.lastrowid)
        response = {"id": request_id, "replacement_request_id": request_id, "order_id": order_id,
                    "status": "requested", "persisted": True, "processing_started": False,
                    "fulfilled": False, "created_at": created_at}
        if replacement_product is not None:
            response["replacement_product"] = replacement_product
        db.execute("INSERT INTO idempotency(key, response) VALUES (?, ?)",
                   (idempotency_key, json.dumps(response)))
    return response


@router.get("/orders/{order_id}/replacements")
def replacement_requests(order_id: int):
    """Read persisted replacement requests; request creation is not fulfillment."""
    if store.get("orders", "id", order_id) is None:
        raise HTTPException(404, "Order not found")
    with store.connect() as db:
        rows = db.execute(
            "SELECT id,order_id,replacement_product_id,status,created_at,idempotency_key "
            "FROM replacement_requests WHERE order_id=? ORDER BY id",
            (order_id,),
        ).fetchall()
    requests = [{**dict(row), "persisted": True,
                 "processing_started": row["status"] in {"processing", "fulfilled"},
                 "fulfilled": row["status"] == "fulfilled"} for row in rows]
    return {"order_id": order_id, "requests": requests, "count": len(requests)}


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: int, idempotency_key: str = Header(alias="idempotency-key")):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT response FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
        if existing:
            response = json.loads(existing["response"])
            if response.get("cancelled"):
                response["status"] = "cancelled"
            return response
        row = db.execute("SELECT data FROM orders WHERE id = ?", (order_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Order not found")
        result = json.loads(row["data"])
        if result.get("deleted_at"):
            raise HTTPException(404, "Order not found")
        now = datetime.now(timezone.utc).isoformat()
        old = result.get("status") or (
            "delivered" if result.get("tracking_status") == "delivered" else
            "shipped" if result.get("fulfillment_status") == "fulfilled" else "processing"
        )
        if result.get("cancelled") or old == "cancelled":
            was_normalized = result.get("status") != "cancelled"
            result["status"] = "cancelled"
            result["cancelled"] = True
            result.setdefault("cancelled_at", now)
            result.setdefault("status_updated_at", now)
            db.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(result), order_id))
            if was_normalized:
                db.execute(
                    "INSERT INTO order_status_history(order_id, old_status, new_status, actor, changed_at) "
                    "VALUES (?, ?, 'cancelled', 'Picolo Support', ?)", (order_id, old, now),
                )
            response = result
            db.execute("INSERT INTO idempotency(key, response) VALUES (?, ?)",
                       (idempotency_key, json.dumps(response)))
            return response
        if (result.get("fulfillment_status") == "fulfilled"
                or old in {"shipped", "out_for_delivery", "delivered", "returned"}):
            raise HTTPException(409, "Fulfilled orders cannot be cancelled")
        result["status"] = "cancelled"
        result["status_updated_at"] = now
        result["cancelled_at"] = now
        result["cancelled"] = True
        db.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(result), order_id))
        db.execute(
            "INSERT INTO order_status_history(order_id, old_status, new_status, actor, changed_at) "
            "VALUES (?, ?, 'cancelled', 'Picolo Support', ?)",
            (order_id, old, now),
        )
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
        if order_data.get("deleted_at"):
            raise HTTPException(404, "Order not found")
        address = body.get("address")
        if not isinstance(address, dict) or not address:
            raise HTTPException(422, "A non-empty address object is required")
        order_data["shipping_address"] = address
        response = {"order_id": order_id, "shipping_address": address, "status": "updated"}
        db.execute("UPDATE orders SET data = ? WHERE id = ?", (json.dumps(order_data), order_id))
        db.execute("INSERT INTO idempotency(key, response) VALUES (?, ?)",
                   (idempotency_key, json.dumps(response)))
    return response
