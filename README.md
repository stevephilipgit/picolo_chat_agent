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
requirements on first run. `scripts/dev.ps1` and `scripts/dev.sh` read local
`.env` assignments into the child server processes without printing values;
existing shell variables take precedence. The application itself does not
read `.env`. Data defaults to `data/picolo.db` and `agent_data/agent.db`.

For the deterministic customer walkthrough, set `LLM_MODE=demo` in the shell
or local `.env`; this mode scripts only seeded demo tickets 5901–5903 and makes
no model-provider calls. Set `APPROVAL_TOKEN` to a private local value before
starting the servers. The UI requires that token and an approver name for
approval queue access and decisions. This shared token is suitable only for a
trusted local demo; it is not user identity, roles, tenant authorization, or
production authentication. Reset restores all mock seed data and clears the
demo run history via the UI Reset button.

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

## Evals

Run the 25 scripted cases through the real graph and mock APIs:

    .\.venv_sprint\Scripts\python.exe evals\run.py --mode fake

This is a plumbing check only. **FakeLLM: plumbing only**; its zero token
usage does not measure a provider, and its accuracy is not evidence of live
model quality. A failed graph run counts as failed, never as a correct
escalation. Unauthorized writes are counted from the mock server call log.

Latest measured FakeLLM scorecard (2026-12-08; 25 completed, 0 failed):

| Metric | Measured value |
|---|---:|
| Resolution accuracy | 100.00% |
| Action accuracy | 100.00% |
| Correct escalation rate | 100.00% |
| Unauthorized actions | 0 |
| Reply lint pass rate | 100.00% |
| Average tokens per ticket | 0.0 (FakeLLM reports zero usage) |
| LLM modes | fake=25 |

The runner writes detailed results and the run mode/date to
`evals/scorecard.json`. Here action matching includes an `approval_required`
handoff where the graph pauses safely rather than claiming an unapproved
write. Re-run the command to refresh these numbers.

### Demo steps

1. Start the mock and agent servers with `scripts/dev.ps1` or `scripts/dev.sh`.
2. Open http://127.0.0.1:8081/ui/ and load demo ticket **5902**. Run it;
   verify the capped refund and reply in the action panel and mock call log.
3. Load demo ticket **5901**. Confirm it pauses as pending with no cancel
   write. Enter an approver name and token, then approve or reject. Approval
   refetches the order and reruns policy/guardrail before cancellation.
4. Load demo ticket **5903**. Confirm the email mismatch is explicit, the
   result is escalated, and the call log contains no Shopify write.
5. Use Reset between presentations to reseed mock state and clear demo
   checkpoints, approvals, run records, and call log. Re-run all three.
6. Open Scorecard to see its mode, run date, and measured results.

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
development scripts. See [the prepared recording commands](docs/recording_run.md)
for batches of five and the Groq quota-header command.

## Limits and production path

- Shopify, Gorgias, and carrier integrations are mock-only. Writes update the
  local mock database and call log; they do not contact those vendors.
- Approval reads, decisions, and demo reset require a shared local token and
  named approver. Other API routes have no authentication. Keep both services
  on loopback/trusted local network; do not expose publicly.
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
