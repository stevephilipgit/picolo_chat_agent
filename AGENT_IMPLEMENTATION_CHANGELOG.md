# Agent Implementation Changelog

## Reliability redesign increment

- Added deterministic greeting and acknowledgement intents. Exact short greetings return without identity checks or read-tool calls.
- Added explicit human-request detection and policy rule `ESC-HUMAN-1`.
- Added `CONV-1` for conversational replies and `CONV-2` for concise clarification of low-risk unknown requests. Added these rule references to the escalation policy document.
- Added a delivery-dispute correction for messages that say the shipment is delivered but cannot be found.
- Added a read-only `refund_status` intent so “has my refund processed?” reports verified financial state without issuing another refund.
- Kept SHIP-8 open while allowing a separate `where_is_order` follow-up to report the confirmed carrier status.
- Extended the investigator plan to read fulfillment and prior ticket history for porch theft and delivered-not-received cases. Tracking reads and mandatory SHIP-8 escalation remain.
- Changed customer conversation handling so an escalated thread can process a new customer turn. Human-owned threads remain operator-controlled; pending approval requests remain non-executable.
- Preserved the previous unresolved handoff in the latest run summary as `open_escalation` when a safe follow-up is completed. The public conversation remains `escalated`.
- Extended operator detail API/UI to load and display the original escalation state and trace beside the latest follow-up.
- Added `refund_count` to the customer schema, preventing silent loss of repeat-refund evidence.
- Wired `GROQ_API_KEY_FALLBACK` as a separate Groq secondary client using `GROQ_MODEL_BACKUP`; added provider labels to per-node audit telemetry and documented the variable in `.env.example` and README.
- Fixed the eval runner's stale `NodeServices` argument and corrected scenario fixtures so expected outcomes have the evidence they require.
- Corrected the customer journey script's signup wait and extended it to exercise greeting and post-escalation continuity plus evidence trace assertions.

## Tests added or updated

- Deterministic greeting classification under provider unavailability, without read-tool calls.
- Porch-theft investigation requests fulfillment, tracking, and prior-contact history.
- API regression for safe order-status follow-up after escalation, including the unchanged queue status and read-only evidence.
- Customer schema regression for `refund_count`.
- Eval runner signature and scenario evidence regressions.
- Fallback-key routing regression simulates a primary timeout, asserts the backup client is selected, and verifies the primary/fallback credentials are assigned to separate clients.
- Updated the unrelated-ticket policy test to assert that it never triggers a commerce remedy; missing identity may still independently require escalation.

## Unchanged safety boundaries

- The deterministic policy remains authoritative for refunds, cancellations, replacements, reshipments and address changes.
- Read tools and write tools remain distinct. Investigation cannot issue writes.
- Existing guardrails, approvals, idempotency keys and action-result verification remain in place.
- SHIP-8 remains a human escalation for a reported porch theft after permitted investigation.
