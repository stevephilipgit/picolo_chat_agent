# Picolo Final Audit and Change Report

## Source choice and review method

The original source of truth was the `picolo-agent` working tree at the
workspace root. The handoff materials and `demo-v2` project were inspected as
reference material. No original-project ZIP was present in the supplied
workspace, so implementation was made in the original source tree and the
clean package was generated from that tree's committed Git revision.

| Area | Original baseline | v2 reference review | Merged result |
|---|---|---|---|
| Orchestration | FastAPI + LangGraph + SQLite | Three prepared demo stories | Preserved runtime and graph; added per-call FakeLLM injection and durable run status |
| Provider design | Existing LLM abstraction/modes | Demo path mutated shared runtime LLM and stored LLMs in process memory | Kept LLM abstraction; demo mode constructs an isolated scripted instance per invocation |
| Mock integrations | Separate mock API/database and call log | Seeded 5901–5903 examples | Added missing 5902/5903 records; retained call log and made cancel/replacement idempotent |
| Approvals | SQLite approval store, hard-coded `api` actor | UI approval flow | Named approver + shared local token gate; revalidate before write; reject/invalidate deliver a linter-checked response |
| API run state | Process-local completion dictionary | Demo-only process-local mapping | SQLite response/status persistence and per-ticket duplicate protection |
| UI | Vanilla JS safe text rendering | Demo banner and outcome summary | Kept vanilla JS; presents policy, identity, proposed action, approval, actual action result, reply, trace, calls, and outcome state |
| Docs/package | Existing architecture and README | Demo narrative | Added updated runbook, changelog, audit report, verification report, and clean Git archive |

## Defects found and fixed

1. When a ticket email was not found in the mock customer table, investigation
   stopped before fetching its known order. The identity result stayed
   unknown. Investigation now treats only `ApiNotFound` as identity evidence,
   continues using the ticket's associated customer/order, and records the
   mismatch. Other integration errors still propagate to safe failure.
2. The rejected and invalidated approval graph branches reached audit without
   delivering the customer response. Both now pass through the normal reply
   node, linter, and idempotent Gorgias mock delivery.
3. Mock cancel/replacement actions were not idempotent. They now require an
   idempotency key and use a serialized SQLite transaction; refund uses the
   same transaction discipline.
4. Demo API state was in memory and approval routes used a hard-coded actor.
   Run responses/status now persist in the agent database, duplicate starts
   are reserved once, and approval/reset routes require a configured shared
   local token plus a named approver.
5. The old running process was in `fake` mode and contained a stale 5901 run.
   It was stopped and replaced with the current code, isolated demo databases,
   and `LLM_MODE=demo` without reading `.env`.

## Acceptance evidence

The three real-graph runs were executed through the running FastAPI API against
the running mock server:

| Ticket | Observed result | Mock writes observed |
|---|---|---|
| 5902 | `completed`, identity `true`, resolution/action `refund`, reply delivered | `POST /shopify/orders/1100/refunds`; `POST /gorgias/tickets/5902/messages` |
| 5901 approve | `pending` before decision; no cancel call before approval; then approval `approved`, run `completed`, action `cancel` | `POST /shopify/orders/1099/cancel`; `POST /gorgias/tickets/5901/messages` |
| 5901 reject | `pending` then approval/run `rejected`; rejection reply delivered | `POST /gorgias/tickets/5901/messages`; no commerce write |
| 5903 | `escalated`, identity `false`, reason `Ticket email does not match order.` | Gorgias escalation and reply; no Shopify write for order 1101 |

All recorded business writes included deterministic idempotency keys. API tests
also mutate order evidence between approval and resume and assert a 409
invalidation with no commerce write. The demo reset endpoint was exercised and
restored seed data, run state, approvals, graph checkpoints, and call log.

The UI route returned HTTP 200 and the API health route returned HTTP 200.
Static checks confirmed `node --check ui/app.js` passes and grep found no
`innerHTML`, `outerHTML`, or `insertAdjacentHTML` usage. No browser automation
package was available, so visual cross-browser behavior was not verified.

## Change matrix / files

- Runtime/API: `agent/api.py`, `agent/graph.py`, `agent/runs.py`,
  `agent/approvals.py`, `agent/nodes/investigate.py`.
- Mock sandbox: `mock_server/seed.py`, `mock_server/routers/diagnostics.py`,
  `mock_server/routers/shopify.py`, `mock_server/call_log.py`.
- UI: `ui/index.html`, `ui/app.js`.
- Tests: `tests/test_api.py`, `tests/test_mock_server.py`, `tests/test_ui.py`.
- Documentation/config: `.env.example`, `README.md`, `ARCHITECTURE.md`,
  `CUSTOMER_DEMO_RUNBOOK.md`, `HANDOFF_CHANGELOG.md`,
  `VERIFICATION_NOTES.md`.

## Security and production gaps

- Integrations are local mocks only. The project must not process real
  customer data or make real commerce changes.
- Only approvals and demo reset have the shared-token gate. Other API routes
  remain unauthenticated. The approver string is not a verified identity,
  role, or tenant boundary. Both servers bind loopback in the supplied dev
  scripts; keep them private.
- Processing is in-process, not a durable queue with worker leases. SQLite
  run reservation protects duplicate starts, but timeout recovery and
  multi-host operation require a worker/job design.
- No browser automation was available. UI inspection was limited to the
  served route, static DOM safety checks, and API-driven scenario tests.
- No live provider calls were made as part of this handoff. Demo FakeLLM is a
  deterministic wiring demonstration, not a measure of model quality.
- The clean ZIP excludes `.env`, databases, virtual environments, and local
  artifacts. Rotate any credential previously shared in an earlier project
  archive before using a live provider.

## Customer storefront increment

The original-based project now includes a customer storefront and a separate
operator console. The storefront reads a six-item mock catalogue and supports
persistent customer conversations, seeded orders with line items, a verified
guest workspace, and the three repeatable demo stories. Customer conversation
capabilities are high entropy and stored as hashes; verified guest email and
order ID are checked against mock records. Operator-facing conversation,
trace, approval, and call-log endpoints require an operator token. Approval
and reset actions retain their additional approval token requirement.

The three chat scenarios are exercised through TestClient, the actual graph,
and the mock APIs. The full available suite result for this increment is
`200 passed, 1 skipped, 3 warnings`. JavaScript syntax, Python compilation,
and unsafe HTML sink checks passed. The skipped test is live-provider-only.
No provider calls or Docker execution took place. Cross-browser visual
testing is still outstanding because browser automation is not installed.

The service remains a local/mock demonstration. The shared operator token is
not production authentication or role separation, and there is no CSRF
defense. Checkout is disabled. Do not enter real customer data. A production
path still needs authenticated identities and authorization, a worker queue,
monitoring, and real commerce/helpdesk adapters.
