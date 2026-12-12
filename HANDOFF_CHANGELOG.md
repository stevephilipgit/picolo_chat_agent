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

## Scope and known limits

All integrations remain local mock services. The API's shared token protects
approval/reset routes only; other API routes are unauthenticated and must stay
on loopback or a trusted local network. The shared token is not role-based
authorization. Run status is durable, but processing is still in-process and
is not a queue/worker design. Browser automation and live-model quality are
not established by this handoff.
