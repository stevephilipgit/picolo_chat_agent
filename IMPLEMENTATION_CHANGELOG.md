# Implementation Changelog

## 2026-12-13 — Final targeted reliability validation

- Fixed verified read-only multi-order listing: identity now requires an exact customer-record email match and matching email on every listed order.
- Tightened replacement continuity to recognize the persisted “request has been recorded” response. Added a per-order persisted duplicate guard independent of idempotency-key changes.
- Corrected replacement replies to say request recorded/persisted, not exchange completed; explicitly state processing and fulfillment have not started/completed. Repeated refund now answers from the recorded refunded state.
- Separated customer-facing order-list quantities/status labels into readable text. FAQ relevance test excludes unrelated catalog facts.
- Added real Edge regression runners for 11 critical customer checks plus FAQ, UI status-dropdown change/readback/reload, and three-page dynamic connectivity.
- The operator dropdown changed #1003 from shipped to out_for_delivery; API and audit history matched and the UI retained the selection after reload.
- Full suite: 293 passed, 1 skipped. Page, customer journey, and status dropdown browser runs passed. A post-formatting isolated approval rerun passed 2/2 cases.

## 2026-12-13 — Reliability handover execution

- Added deterministic replacement-intent fallback and prior issue-reason carry-forward for damaged/wrong-item follow-ups.
- Added CONV-3 policy to clarify a plain replacement request before selecting an action.
- Added DAM-7 to require the customer to choose a remedy after damage/wrong-item reports, and DAM-8 to prevent duplicate replacements on repeated preference turns.
- Added a deterministic CAN-2 customer response explaining why a fulfilled order cannot be cancelled, the return next step, and that no change was made.
- Made order-list status output label order, fulfilment, and carrier state separately.
- Changed mock startup from destructive reseeding to seed-if-empty behavior.
- Added regression coverage for CAN-2 and replacement clarification, updated the model-call assertion for deterministic CAN-2, and added a persistence-across-restart test.
- Ran real storefront/backend journeys against isolated persistent local mock services and captured transcript, trace, database readback, and write-call artifacts.
- Full regression passed: 290 passed, 1 skipped. `git diff --check` passed; Git reported CRLF normalization warnings for existing working files.
- Removed remote Google Fonts imports after browser regression checks found all three UI pages attempting blocked external font requests; pages now use CSS system-font fallbacks.

No real external refund, cancellation, customer message, or other customer-impacting operation was performed.
