# Final Engineering Handoff Changelog

## Original-based merge

The implementation is based on the original `picolo-agent` source tree.
`demo-v2` was used as a selective reference for its three seeded customer
stories and presentation workflow; its process-global LLM mutation and
process-local completion cache were not carried over.

## Changes

- Added deterministic, offline `LLM_MODE=demo` scripts restricted to tickets
  5901–5903.
- Seeded orders and tickets for automatic capped refund (5902) and explicit
  identity mismatch (5903), alongside approval-required cancel ticket 5901.
- Added durable SQLite ticket run status/response storage and per-ticket API
  locks. Existing graph checkpoints remain the source for resume and traces.
- Added a local shared-token gate and named approver for approval read/decide
  and demo reset routes.
- Added an authenticated reset path that restores mock seed data and clears
  only the three demo run/approval/checkpoint records; mock reset clears its
  write log as part of restoring the demo baseline.
- Made cancel and replacement mock writes idempotent and serialized with
  SQLite immediate transactions. Refund writes use the same transaction
  discipline.
- When a ticket email does not resolve to a customer, investigation retains
  the error as evidence and continues to fetch the associated order; the
  identity gate can then explicitly block and escalate mismatches.
- Updated UI panels for policy evidence, identity, approval and actual
  execution, plus approval credentials and visible run status.
- Updated setup, architecture, README, and customer demo runbook.

## Local presentation flow

- Added a product bag and simulated checkout. The mock Shopify service creates
  an idempotent synthetic order, and the storefront can open a verified Picolo
  conversation for that exact order. No payment data is requested or processed.
- The local launcher provides server-side demo operator and approver defaults;
  loopback browser pages no longer expose credential entry fields.
- Demo reset now clears all local conversations, run records, resolved
  approvals, graph threads, mock commerce state, and the mock write log. It
  refuses to reset while work or approvals are active.

## Scope and known limits

All integrations remain local mock services. The API's shared token protects
approval/reset routes only; other API routes are unauthenticated and must stay
on loopback or a trusted local network. The shared token is not role-based
authorization. Run status is durable, but processing is still in-process and
is not a queue/worker design. Browser automation and live-model quality are
not established by this handoff.

## Customer storefront and operator workspace

- Added a seeded six-product catalogue with order line items and a customer
  storefront at `/` with product browsing, a persistent chat, and account/order
  workspace. Checkout remains deliberately unavailable.
- Added persistent SQLite conversations/messages, client-message idempotency,
  and conversation-scoped random capability tokens stored as hashes. Verified
  guest access checks email plus order ID; workspace reads are customer scoped.
- Added operator-only APIs and a separate `/operator` console. A configured
  operator token is required for internal conversation, trace, approval,
  scorecard, and mock-call inspection. Approval actions continue to require
  the separate approval token and approver label.
- Connected customer messages to the real graph and mock Gorgias inbound
  message endpoint. Customer action cards report completion only after a
  successful mock write; pending, rejected, blocked, and escalated states are
  shown separately.
- Added API tests for 5901 approval, 5902 refund, 5903 identity escalation,
  verified guests, token rotation, persistent workspace, and cross-customer
  access, plus catalogue and UI safety tests.
- Replaced the demo runbook with storefront/operator walkthrough steps and
  documented local-only security and integration limits.

Verification for this increment: `200 passed, 1 skipped, 3 warnings` with the
`.venv_sprint` interpreter. No live-provider calls or Docker commands were run.

## Human escalation handoff

- Added a live-polling escalation table to `/operator` with ticket, customer,
  latest customer message, status/owner, and updated time.
- Added a durable `human_owned` state with atomic takeover and owner labeling.
  While escalated or human-owned, new customer messages are persisted and
  forwarded to mock Gorgias without another graph run.
- Added owner-scoped operator replies. Replies go through the idempotent mock
  Gorgias write path and appear in the customer transcript; duplicate request
  IDs do not issue a second write.
- The customer chat polls during escalation and human ownership so it displays
  operator replies without a refresh. The operator queue refreshes every five
  seconds.
- Added a real-graph free-text API test covering customer verification, safe
  escalation, queue preview, authorization, takeover, follow-up message
  queuing, owner checks, human reply, transcript delivery, idempotency, and
  absence of Shopify writes.
