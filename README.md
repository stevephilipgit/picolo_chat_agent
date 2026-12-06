# picolo-agent — Phase 1

Phase 0 mock APIs plus Phase 1's serializable pipeline state contract, deterministic policy engine, and typed HTTP tool wrappers. No LLM calls or LangGraph graph are included.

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
| in_transit | 8 | MOCK1005 |
| stuck | 9 | MOCK1001 (sample 1), MOCK1041 (sample 2) |
| lost | 8 | MOCK1002 |
| delivered_disputed | 8 | MOCK1003 |
| returned_to_sender | 8 | MOCK1004 |
| Sample | Ticket 5001 | 14-day-old stuck order 1001, two prior support replies, refund demand |
| Sample 2 | Ticket 5020 | 8-day-old stuck order 1041, no prior contacts, $75 total, refund demand |
| Edge fixtures | Tickets 5011/5012, orders 1037/1038 | Email mismatch, missing order ID, high-value and refunded order; customer 4 has 3 prior refunds |

Run tests with pytest.

## Python versions

Docker uses Python 3.12 (python:3.12-slim). The development environment available while building this repository used Python 3.11.9; Phase 0/1 tests passed there. No code incompatibility is known, but Docker/Python 3.12 could not be run locally in that environment. Phase 2 dependency compatibility is checked during installation and test runs.

## LLM vs Code behavior

| Aspect | LLM-generated | Code-generated |
|---|---|---|
| Risk flag disclosure | May inadvertently include internal flags (e.g. `high_value`, `fraud`) | Controlled via linter to block rule IDs and risk flags |
| Rule ID exposure | May cite policy rule IDs (e.g. `SHIP-2`) | Blocked by linter regex `\b[A-Z]{2,4}-\d+\b` |
| Internal notes | May include `internal`, `confidential` markers | Blocked by pattern matching |
| Empathy/style | LLM-drafted, variable quality | Deterministic template replies |
| Decision confidence | LLM-provided confidence score | Not applicable (deterministic policy) |

See ARCHITECTURE.md for the system architecture and Mermaid diagrams. Keep its component descriptions and diagrams synchronized with future architectural changes.

## Phase 1 state flow

```mermaid
flowchart LR
  T[Ticket raw + normalized] --> C[Classification]
  C --> I[Identity]
  I --> E[Evidence collection]
  E --> P[Deterministic policy]
  P --> D[Decision + guardrail]
  D --> G[Action gate]
  G --> A[Write tools]
  G --> R[Reply draft]
  T -. audit .-> U[Audit entries + errors]
  C -. audit .-> U
  E -. audit .-> U
  P -. audit .-> U
  G -. audit .-> U
```

Each future node owns only its corresponding state field: ticket normalization writes ticket, classification writes classification, identity writes identity, evidence collection writes evidence, policy writes policy_result, the decision gate writes decision and guardrail, actions write action_result, and response generation writes reply. Any node may append audit entries or errors. AgentState carries schema_version and serializes with Pydantic JSON methods.

## Deterministic policy rules

Money is stored and evaluated as integer cents. Thresholds live in agent/policy_config.py. Rules run in this order: identity mismatch or unverifiable identity, repeat-refund fraud signal, already-refunded order, repeat contacts, incomplete/conflicting evidence, then request-specific resolution. The evaluator accepts now explicitly; time-based facts are passed as elapsed-day evidence.

| Rule ID | Condition | Outcome |
|---|---|---|
| SHIP-1 | No carrier scan for 7 or more days | Treat shipment as stuck |
| SHIP-2 | Stuck shipment at or below the $100 cap | Recommend replacement |
| SHIP-3 | No scan for 14 or more days and order at or below cap | Recommend refund |
| SHIP-4 | Stuck/lost order above $100 | Escalate |
| SHIP-5 | In-transit scan within 7 days | Reply with tracking update |
| SHIP-6 | Customer disputes delivered status | Escalate |
| SHIP-7 | Returned to sender | Confirm address, then reship |
| REF-1 | Customer identity is unverified | Escalate |
| REF-2 | Automatic refund cap is $100 | Refunds above cap are not auto-approvable |
| REF-3 | Order is already refunded | Reply only; escalate for repeated contacts or amount mismatch |
| REF-4 | Customer has 3 or more past refunds | Escalate |
| REF-5 | Delivered refund request within 30 days and under cap | Recommend refund |
| REF-6 | Refund request is more than 30 days after delivery | Decline with explanation |
| RET-1 | Return is requested outside 30 days | Decline standard return |
| RET-2 | Item is used or missing original packaging | Decline standard return |
| RET-3 | Return otherwise qualifies | Customer pays shipping unless defective/wrong |
| DAM-1 | Damage/item issue reported after 7 days | Escalate for review |
| DAM-2 | Verified damage within 7 days and under cap | Recommend replacement |
| DAM-3 | Damage claim above $100 | Escalate |
| DAM-4 | Wrong item within 7 days and under cap | Recommend replacement |
| CAN-1 | Order is not fulfilled | Recommend cancellation |
| CAN-2 | Order is fulfilled | Do not cancel; reply with return guidance |
| CAN-3 | Cancellation refund is approved | Refund original payment within 5 business days |
| CAN-4 | Address update before fulfillment | Recommend address update |
| CAN-5 | Address update after fulfillment | Contact carrier or escalate |
| ESC-1 | Refund/replacement exceeds $100 auto cap | Escalate |
| ESC-2 | At least 3 prior refunds | Escalate |
| ESC-3 | Ticket and order emails differ | Escalate |
| ESC-4 | Order ID or required evidence is missing | Escalate |
| ESC-5 | At least 2 prior contacts about the issue | Escalate |

## Tool wrappers

ReadTools and WriteTools use the shared synchronous ApiClient in agent/tools/client.py. The client uses HTTPX, a 5-second default timeout, and exponential backoff for timeouts, transport errors, and server errors. Write methods require a nonblank idempotency_key; the read module has no imports from the write module. Tool tests start the mock API with Uvicorn and use real HTTP.
