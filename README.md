# picolo-agent — Phase 0

Seeded Shopify, carrier, and Gorgias mock APIs, policy documents, and shared Pydantic schemas. No agent or LLM calls are included.

## Local setup (Python 3.12)

    cd picolo-agent
    py -3.12 -m venv .venv
    .venv\Scripts\Activate.ps1
    Copy-Item .env.example .env
    python -m pip install --upgrade pip
    pip install -r requirements.txt
    uvicorn mock_server.main:app --reload

API: http://localhost:8000; docs: http://localhost:8000/docs. SQLite defaults to ./data/picolo.db.

## Docker

    docker compose up --build

## Endpoints

| Service | Endpoints |
|---|---|
| Shopify | GET /shopify/customers?email=, GET /shopify/customers/{id}, GET /shopify/customers/{id}/orders |
| Shopify | GET /shopify/orders/{id}, GET /shopify/orders/{id}/fulfillments, POST /shopify/orders/{id}/refunds (idempotency-key header) |
| Shopify | POST /shopify/orders/{id}/replacements, POST /shopify/orders/{id}/cancel |
| Carrier | GET /carrier/tracking/{tracking_no} |
| Gorgias | GET /gorgias/tickets/{id}, GET /gorgias/customers/{id}/tickets, POST /gorgias/tickets/{id}/messages, POST /gorgias/tickets/{id}/escalate |
| Policies | GET /policies, GET /policies/{name} |

## Seed scenarios

| Scenario | Count | Example |
|---|---:|---|
| in_transit | 8 | MOCK1001 |
| stuck | 8 | MOCK1002 |
| lost | 8 | MOCK1003 |
| delivered_disputed | 8 | MOCK1004 |
| returned_to_sender | 8 | MOCK1005 |
| Sample | Ticket 5001 | 14-day-old stuck order 1001, two prior support replies, refund demand |
| Edge fixtures | Tickets 5011/5012, orders 1037/1038 | Email mismatch, missing order ID, high-value and refunded order; customer 4 has 3 prior refunds |

Run tests with pytest.
