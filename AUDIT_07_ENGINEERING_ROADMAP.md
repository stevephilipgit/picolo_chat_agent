# Audit 07 — Engineering roadmap (planning only)

No implementation was started. The following order minimizes risk while preserving the current graph and tool boundaries.

| Priority / change | Problem and proposed change | Components | Risk to existing behavior | Validation and measurable result |
|---|---|---|---|---|
| P0 — Production identity and access | Replace demo token/loopback auth with authenticated identities, scoped authorization, tenant context, and CSRF/origin protection | API, operator UI, deployment config | Changes route contracts and local workflow | AuthZ matrix tests; prove cross-user and cross-tenant access denied; no unauthenticated operator routes |
| P0 — Genuine sandbox adapters | Implement Shopify/helpdesk/carrier/payment/messaging adapters behind existing tool interfaces; explicit mode and fail-closed startup | `agent/tools`, config, deployment | Provider response/schema differences | Sandbox read/write evidence with redacted requests and external IDs; no mock fallback in live mode |
| P0 — Financial action ledger | Bind idempotency to tenant/customer/order/action/amount, support timeout recovery, re-read external state after writes | act node, write adapters, persistence | May block actions previously auto-approved | Duplicate/concurrent/timeout-after-success tests; every reported success reconciles to vendor state |
| P1 — Durable execution worker | Move graph execution to queued jobs with leases, cancellation, retries, and restart recovery | API, runs store, graph runtime, deployment | Async status and timing change | Crash/restart and multi-worker tests; no duplicate external action under retry |
| P1 — Investigation completeness | Explicit evidence plan and completion criteria; per-issue investigations; safe parallel reads where supported | investigate node, state schemas, policy | Tool call ordering and model context change | A–L and adversarial conversation suite; every decision cites sufficient evidence or escalates |
| P1 — Policy governance | Version, market/date applicability, conflict detection, approval and traceable policy citation | policy store, policy node, operator workflows | Existing markdown rule mapping | Boundary/market/version tests; every autonomous action references active policy version |
| P1 — Approval controls | Bind approvals to authenticated actor and action digest; expiry/revocation/role checks | approval store/API/UI | Approval API changes | Approve/reject/revoke/expire/revalidate tests; revoked approval can never write |
| P2 — Observability and audit | Export redacted node/tool/provider traces, cost, latency, failure classification and alerts | graph, API, telemetry config | Data volume/privacy | Trace completeness and redaction tests; dashboard for error/action/latency rates |
| P2 — Evaluation integrity | Repair signup/browser path; separate expected policy oracle from LLM scripts; score actual tool outcomes independently | QA, eval harness, fixtures | Scores may fall materially when circularity removed | Golden cases, failure injection, non-circular scorecard; no pass based only on fluent response |
| P3 — Tenant scaling | Add tenant-scoped credentials/catalogs/prompts/policies and database partition strategy | adapters/config/data model | Broad schema and operational changes | Isolation tests across multiple seeded brands before expansion |

## Dependencies and release gates

Do not route real customer data until P0 identity/access and genuine adapter work is complete. Do not enable autonomous financial writes until vendor-side idempotency, action ledger, verification reads, approval scopes, and failure-injection evidence are in place. Keep existing local mock services for deterministic regression work, labeled as mock in reports and UI.
