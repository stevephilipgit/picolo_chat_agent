# Picolo — Customer Support Demo

## Overview

Picolo is a local customer-support product demonstration built on FastAPI,
LangGraph, SQLite, deterministic policy rules, the existing LLM abstraction,
and local mock commerce/helpdesk services. It has a customer storefront/chat
and a separate support-operations console.

## Repository structure

| Path | Responsibility |
|---|---|
| `agent/api.py` | The single agent API app, customer sessions, operator routes, direct ticket processing, approvals, and static UI routing |
| `agent/graph.py`, `agent/nodes/` | The single LangGraph ticket execution pipeline |
| `agent/policy_engine.py`, `agent/nodes/guardrail.py` | Deterministic policy outcome and separate write-safety checks |
| `agent/approvals.py`, `agent/conversations.py`, `agent/runs.py` | Agent-owned SQLite tables for approval, customer session, and run state |
| `agent/tools/` | HTTP clients for mock read and write integrations |
| `mock_server/main.py`, `mock_server/routers/` | One mock-service app composed from domain routers |
| `mock_server/db.py`, `mock_server/seed.py`, `mock_server/data/policies/` | Mock SQLite schema, canonical seed records, and policy source documents |
| `ui/` | The vanilla JavaScript storefront, operator console, and engineering workbench; no frontend build step |
| `tests/`, `evals/` | One pytest suite and the scripted evaluation runner/fixtures |
| `scripts/dev_servers.py` | Shared two-server startup supervisor used by both development launchers |

## Run it

Python 3.11+ is required. Start both servers with one command:

    # PowerShell
    .\scripts\dev.ps1

    # macOS/Linux
    ./scripts/dev.sh

The mock service listens at http://127.0.0.1:8000 and the agent at
http://127.0.0.1:8081. Open http://127.0.0.1:8081/ for the customer
storefront/chat and http://127.0.0.1:8081/operator for the support console.
The engineering workbench is at http://127.0.0.1:8081/ui/; it runs direct
ticket cases and exposes node-level graph diagnostics. These three pages are
route-specific views in the same `ui/` source tree and API process, not
separate backend or frontend projects.
Agent API docs are at http://127.0.0.1:8081/docs; mock API docs are at
http://127.0.0.1:8000/docs. The scripts create `.venv` and install the pinned
requirements on first run. `scripts/dev.ps1` and `scripts/dev.sh` read local
`.env` assignments into the child server processes without printing values;
existing shell variables take precedence. The application itself does not
read `.env`. Environment variable names and safe defaults are listed in
`.env.example`. Data defaults to `data/picolo.db` and `agent_data/agent.db`.

The storefront supports demo customer accounts with scrypt-hashed passwords,
opaque expiring sessions, account-scoped order listing, and checkout linked to
the signed-in customer. Guest checkout and verified guest support remain
available. The support console's order simulator writes status and status
history to the commerce mock database and synchronizes its tracking record, so
the storefront and agent order lookup see the same latest status. These demo
credentials and session controls are not production identity or account
security. Cancellation is a canonical terminal order state: customer views
prioritize it over stale fulfillment/carrier fields, and operator status
changes cannot put a cancelled order back into fulfillment.

The storefront uses the configured provider for customer conversations; the
normal launcher defaults to `LLM_MODE=live`. FakeLLM scripts are used only by
tests and plumbing evaluations. The local launcher supplies loopback-only
demo defaults for `OPERATOR_TOKEN`, `APPROVAL_TOKEN`, `OPERATOR_NAME`, and
`APPROVER_NAME` when they are unset. Set unique values in ignored `.env`
before exposing either API beyond loopback. The browser does not ask for or
store these values; the API applies them only to loopback requests. This is
not production authentication.
Verified guests start with email and order number; the browser receives
conversation-scoped access tokens and stores the transcript server-side. These
are local controls, not production identity, RBAC, or tenant auth.

## Container configuration

The Dockerfile and compose file expose the mock API on port 8000 and the agent
API/UI on port 8081. They are configuration files only; local development uses
the two-server scripts above.

## Endpoints

| Service | Endpoints |
|---|---|
| Agent customer API | GET `/catalog`; POST `/account/register`, `/account/login`, `/checkout`, `/conversations`; GET `/account/profile`, `/account/orders`, `/conversations/{id}` and `/status`; POST `/conversations/{id}/messages`; GET `/customers/{id}/workspace` |
| Agent operator API | GET `/operator/conversations`, `/operator/conversations/{id}`, `/operator/orders`, `/operator/calls`; PATCH `/operator/orders/{id}/status`; POST `/operator/conversations/{id}/takeover` and `/messages`; POST `/tickets/process`; GET `/tickets`, `/tickets/{id}/trace`, `/approvals`, `/evals/scorecard` |
| Agent UI | `/` storefront/chat; `/operator` support inbox; `/ui/` engineering workbench |
| Shopify mock | GET `/shopify/products`, customers, orders, and fulfillments; idempotent POST order creation, refund, replacement, cancel, and address writes |
| Carrier mock | GET `/carrier/tracking/{tracking_no}` |
| Gorgias mock | GET ticket/customer history; POST ticket/customer messages and escalation |
| Policies/mock diagnostics | GET `/policies`, `/policies/{name}`, `/_calls`; local reset routes for demos/evals |

## Evals

Run all currently configured scripted cases through the real graph and mock APIs after starting
the two development servers with the command above. The runner and mock
service use the same default mock database path:

    python evals/run.py --mode fake

This is a plumbing check only. **FakeLLM: plumbing only**; its zero token
usage does not measure a provider, and its accuracy is not evidence of live
model quality. A failed graph run counts as failed, never as a correct
escalation. Unauthorized writes are counted from the mock server call log.

The repository includes a recorded FakeLLM plumbing scorecard (2026-12-12;
isolated mock database; 40 completed, 0 failed). Re-run the command to validate
current code and refresh the local scorecard; the historical result is not a
live-model quality claim:

| Metric | Measured value |
|---|---:|
| Resolution accuracy | 100.00% |
| Action accuracy | 100.00% |
| Correct escalation rate | 100.00% |
| Unauthorized actions | 0 |
| Reply lint pass rate | 100.00% |
| Average tokens per ticket | 0.0 (FakeLLM reports zero usage) |
| LLM modes | fake=40 |

The runner writes detailed results and the run mode/date to
`evals/scorecard.json`. Here action matching includes an `approval_required`
handoff where the graph pauses safely rather than claiming an unapproved
write. Re-run the command to refresh these numbers.

### Live customer journey

1. Start both servers and open `http://127.0.0.1:8081/`. Confirm the mode
   badge reports `live` before testing model responses.
2. Add a product, place a simulated mock order, then choose **Ask Picolo about
   this order**. Ask a natural question such as “When will this ship?” The
   agent reads the order, fulfillment, tracking, and shipping policy, then
   answers without a refund, replacement, or cancellation write.
3. Verify `customer2@example.com`, order `1100`, and ask about a refund. The
   order is delivered, paid, and under the automatic cap. Inspect the actual
   refund and reply writes in `/operator` after the run.
4. Ask about a stuck shipment using `customer20@example.com`, order `1041`.
   A status-only question must remain read-only. If asking for a remedy, check
   the decision against the shipping policy and inspect any write in the mock
   call log.
5. Use `/operator` to inspect the transcript, selected read-only tools,
   evidence, fired policy rule, decision, approval/handoff, and mock call log.
   Only an eligible requested remedy should create a commerce write.
6. Keep the mode at `live` for this walkthrough. `fake` is for tests and
   plumbing evaluations; it does not demonstrate model quality.

### Modes and tradeoffs

- **Fake** uses scripted responses to check graph wiring, API behavior, and
  safety gates. It is not a model quality test.
- **Replay** runs the real graph and serves each model call from
  `evals/fixtures/llm_cache/`. It makes no LLM network calls. A missing
  response raises `CacheMissError`; the API escalates with a holding reply,
  while evals fail loudly.
- **Record** calls the configured provider for uncached requests and writes
  one JSON fixture per role/request hash, including the response, reported
  usage, and model. The request itself is not stored. Record calls consume
  provider quota.
- `--skip-recorded` skips an eval scenario only when its recorded manifest
  exists and every referenced raw LLM response fixture is present.
- Cache keys normalize timestamps and generated IDs while retaining
  meaningful ticket/order/customer IDs.
- **Live** calls the configured provider with the main model, backup model,
  then replay fallback. If all fail, the graph escalates and sends a holding
  reply.
- Evidence is fetched by code. `INVESTIGATE_LLM_LOOP=0` keeps investigation
  code-driven by default; enabling the loop adds model requests and quota use.
- Per-node token caps limit requested completion size; usage metrics come
  from provider-reported tokens. FakeLLM reports zero tokens.

### Free tier and replay mode

Set `LLM_MODE=replay` in the shell before starting the servers to avoid live
provider calls. Replay only works for prompts with matching cached responses;
uncached tickets safely escalate. To use Groq, set `GROQ_API_KEY` in the
server's shell environment, or put it in local `.env` and start through the
development scripts. Optionally set `GROQ_API_KEY_FALLBACK` to a second Groq
account; the runtime tries it with `GROQ_MODEL_BACKUP` after primary provider
failure. See [the prepared recording commands](docs/recording_run.md) for batches
of five and the Groq quota-header command.

## Limits and production path

- Shopify, Gorgias, and carrier integrations are mock-only. Writes update the
  local mock database and call log; they do not contact those vendors.
- Internal trace, ticket, call-log, scorecard and approval routes require the
  operator token; approval decisions and reset additionally require the
  approval token and named approver. The local launcher supplies demo-only
  server-side defaults for loopback browser use. Customer conversation/workspace
  reads require an opaque per-conversation token. This is not production auth.
- The storefront supports a simulated checkout that creates a synthetic mock
  order and logs the write. Payment is not collected; no card fields exist.
- Demo reset clears all local customer chats, run traces, approvals, and mock
  records. Refresh the storefront after reset to discard its stale chat token.
- Groq free-tier request and token quotas can change and may be exhausted.
  The daily local request budget is a separate guardrail, not a provider quota
  guarantee. Replay avoids model requests only for requests already recorded.
- FakeLLM is a plumbing check only. Its zero token usage and perfect scripted
  scorecard do not measure model quality or production accuracy.
- A production deployment needs authenticated API access, a durable queue and
  background workers, operational monitoring, and real Shopify/Gorgias/carrier
  adapters with vendor-side idempotency and retry handling. Add those behind
  the existing tool interfaces before routing customer traffic.

## LLM vs Code behavior

| Aspect | LLM-generated | Code-generated |
|---|---|---|
| Risk flag disclosure | May inadvertently include internal flags (e.g. `high_value`, `fraud`) | Controlled via linter to block rule IDs and risk flags |
| Rule ID exposure | May cite policy rule IDs (e.g. `SHIP-2`) | Blocked by linter regex `\b[A-Z]{2,4}-\d+\b` |
| Internal notes | May include `internal`, `confidential` markers | Blocked by pattern matching |
| Empathy/style | LLM-drafted, variable quality | Deterministic template replies |
| Decision confidence | LLM-provided confidence score | Diagnostic only; it is not calibrated and never gates an action |

See [ARCHITECTURE.md](ARCHITECTURE.md) for the current system architecture and Mermaid diagrams. In brief, the browser pages share the agent FastAPI process; a LangGraph runtime applies identity checks, read-only evidence gathering, deterministic policy, decision constraints and guardrails before any write. Approval resumes re-fetch evidence and rerun policy; human-owned conversations remain in the same transcript. Shopify/Gorgias/carrier are local mock services, and cancellation status/history are persisted in their shared commerce database. Keep the architecture document synchronized with future changes.

## Reliability and safety behavior

- Policy outcomes are deterministic and enforced by code-level guardrails. The model may explain or classify a request, but it cannot grant a write the policy disallows.
- Missing policy or insufficient evidence routes to a human. Customer replies distinguish a completed action from an approval request, handoff, or recorded request.
- Refunds, cancellations and replacements use idempotency keys in the mock integration. Refund claims are based on payment records; escalation does not submit a refund.
- Cancelled orders remain cancelled in account views even when legacy fulfillment or tracking fields are stale. A later operator attempt to re-ship a cancelled order is rejected.
- All commerce and helpdesk integrations in this repository are synthetic local mocks. No real customer or financial operation is performed.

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
| SHIP-2 | Stuck shipment; replacement explicitly requested and current address confirmed after a support prompt | Replace under cap; otherwise ask for confirmation or escalate |
| SHIP-3 | No scan for 14 or more days; customer explicitly requests refund; order at or below cap | Recommend refund |
| SHIP-4 | Stuck/lost order above $100 | Escalate |
| SHIP-5 | In-transit scan within 7 days | Reply with tracking update |
| SHIP-6 | Customer disputes delivered status | Escalate |
| SHIP-7 | Returned to sender; reship explicitly requested and current address confirmed after a support prompt | Reship under cap; otherwise ask for confirmation or escalate |
| REF-1 | Customer identity is unverified | Escalate |
| REF-2 | Automatic refund cap is $100 | Refunds above cap are not auto-approvable |
| REF-3 | Order is already refunded | Reply only; escalate for repeated contacts or amount mismatch |
| REF-4 | Customer has 3 or more past refunds | Escalate |
| REF-5 | Delivered refund request within 30 days, return received, and under cap | Recommend refund |
| REF-6 | Refund request is more than 30 days after delivery | Decline with explanation |
| REF-8 | Delivered order return not received or receipt not verified | No refund write; explain next step or escalate for verification |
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

## Route-specific UI pages

- `/` and `/shop` serve the customer storefront, catalogue, and chat.
- `/operator` serves the customer conversation inbox and support operations.
  Its escalation table refreshes every five seconds. Operators can take
  ownership and reply; while human-owned, new customer messages stay in the
  same transcript without another agent run.
- `/ui/` serves the engineering workbench for direct ticket runs and graph
  diagnostics. It shares the agent API and `ui/` source tree with the other
  pages; it is not a second agent application.

The engineering workbench provides:

- Ticket picker with seeded tickets and a separate demo list
- Run button to execute the pipeline live
- Live step highlighting (ingest → classify → … → audit)
- Evidence rendering with textContent only (no innerHTML for ticket/customer text)
- Rule hit display
- Decision, rationale, identity check, policy evidence, and approval status
- Reply (linter) display
- Approvals queue display
- Scorecard page with resolution/action accuracy metrics

## Python versions

Docker uses Python 3.12 (python:3.12-slim). The development environment available while building this repository used Python 3.11.9; Phase 0/1 tests passed there. No code incompatibility is known, but Docker/Python 3.12 could not be run locally in that environment. Phase 2 dependency compatibility is checked during installation and test runs.
