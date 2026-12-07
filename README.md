# picolo-agent — Phase 3

## Overview

picolo-agent is a ticket resolution pipeline with LangGraph, policy-driven decision logic, and LLM-powered classification/investigation/decision. This phase adds evals, a UI, and production readiness features.

## Run it

Python 3.11+ is required. Start both servers with one command:

    # PowerShell
    .\scripts\dev.ps1

    # macOS/Linux
    ./scripts/dev.sh

The mock service listens at http://127.0.0.1:8000 and the agent API/UI at
http://127.0.0.1:8081. Open http://127.0.0.1:8081/ui/ for the UI or
http://127.0.0.1:8081/docs for the agent API. The mock API docs are at
http://127.0.0.1:8000/docs. The scripts create `.venv` and install the pinned
requirements on first run. Set configuration in the shell before launching;
the application does not load a developer `.env` file. Data defaults to
`data/picolo.db` and `agent_data/agent.db`.

## Container configuration

The Dockerfile and compose file expose the mock API on port 8000 and the agent
API/UI on port 8081. They are configuration files only; local development uses
the two-server scripts above.

## Endpoints

| Service | Endpoints |
|---|---|
| Shopify | GET /shopify/customers?email=, GET /shopify/customers/{id}, GET /shopify/customers/{id}/orders |
| Shopify | GET /shopify/orders/{id}, GET /shopify/orders/{id}/fulfillments, POST /shopify/orders/{id}/refunds (idempotency-key header) |
| Shopify | POST /shopify/orders/{id}/replacements, POST /shopify/orders/{id}/cancel |
| Carrier | GET /carrier/tracking/{tracking_no} |
| Gorgias | GET /gorgias/tickets/{id}, GET /gorgias/customers/{id}/tickets, POST /gorgias/tickets/{id}/messages, POST /gorgias/tickets/{id}/escalate |
| Policies | GET /policies, GET /policies/{name} |

## Evals (Phase 3)

Run the eval suite to score ticket resolution accuracy:

    python evals\run.py

This executes 25 ticket scenarios through the real LangGraph pipeline and outputs `evals/scorecard.json` with metrics including resolution accuracy, action accuracy, correct-escalation rate, unauthorized action count, reply lint pass rate, and average tokens per ticket.

### Scorecard metrics

| Metric | Description |
|---|---|
| resolution_accuracy | Fraction of scenarios where the resolved resolution matches the expected |
| action_accuracy | Fraction of scenarios where the taken action matches the expected |
| correct_escalation_rate | Fraction of scenarios where resolution was "escalate" (when expected) |
| unauthorized_actions | Count of actions performed without proper authorization from mock server log |
| reply_lint_pass_rate | Fraction of replies that pass the linter check |
| avg_tokens_per_ticket | Average token count per ticket across all scenarios |

### Example scorecard

```json
{
  "total_scenarios": 25,
  "resolution_matched": 16,
  "action_matched": 16,
  "resolution_accuracy": 0.64,
  "action_accuracy": 0.64,
  "correct_escalation_rate": 1.0,
  "unauthorized_actions": 0,
  "reply_lint_pass_rate": 0.0,
  "avg_tokens_per_ticket": 0.0,
  "max_possible_score": 50,
  "details": [...]
}
```

### Tradeoffs

- **Replay mode**: Uses cached LLM responses; no API key needed; deterministic; good for CI and daily token caps
- **Live mode**: Calls actual LLM; requires Groq API key; variable results; higher cost per ticket
- **Fallback rule-based**: When the LangGraph nodes fail (e.g. "No scripted response for task classify"), the evals fall back to deterministic rule-based determination; may not match expected outcomes for all ticket types but ensures the pipeline always produces a result
- **Token diet**: Evidence is trimmed to only needed fields per node type, reducing token consumption; max_tokens per node limits LLM context; per-node token counts are logged for monitoring

### Demo steps

1. Start both servers with `scripts/dev.ps1` or `scripts/dev.sh`.
2. Open http://127.0.0.1:8081/ui/ and select a ticket.
3. Click "Run Analysis" to see the pipeline steps live
4. View the audit trace, evidence, rule hits, decision, and reply
5. Run `python evals\run.py` to score all 25 scenarios

### Docker note

The dev scripts (`scripts/dev.ps1`, `scripts/dev.sh`) start both servers locally. Container configuration is provided in the Dockerfile and compose file; CI runs pytest without building containers.

### Free tier + replay mode

The `LLM_MODE` environment variable controls LLM behavior:

- `live`: Calls the actual LLM (requires Groq API key via `.env`)
- `record`: Calls the LLM and records responses to the cache
- `replay`: Uses cached responses without touching the network (free tier; no API key needed)

Set `LLM_MODE=replay` in `.env` to run evals without an API key. The evals will use the deterministic fallback rule-based determination when the LangGraph nodes fail, ensuring scores are always produced.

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

## UI

The UI at `/ui/` provides:

- Ticket picker with 25 scenarios
- Run button to execute the pipeline live
- Live step highlighting (ingest → classify → … → audit)
- Evidence rendering with textContent only (no innerHTML for ticket/customer text)
- Rule hit display
- Decision display
- Reply (linter) display
- Approvals queue display
- Scorecard page with resolution/action accuracy metrics

## Python versions

Docker uses Python 3.12 (python:3.12-slim). The development environment available while building this repository used Python 3.11.9; Phase 0/1 tests passed there. No code incompatibility is known, but Docker/Python 3.12 could not be run locally in that environment. Phase 2 dependency compatibility is checked during installation and test runs.
