# Customer Conversation Test Results

## Test runs

| Run | Environment | Result |
|---|---|---|
| Python regression suite | Local tests with persistent mock HTTP service fixtures | 270 passed, 1 skipped |
| Scenario evaluation | `fake` model; real graph, deterministic policy and persistent mock service API | 40/40 matched, 0 unauthorized actions, 100% reply lint pass |
| Customer UI journey | Browser, live configured model, isolated persistent mock services | Passed; 9 customer turns, no browser errors |
| Separate live conversation set | Live Groq primary, isolated persistent mock services | 7 conversations / 14 turns; 37 successful model calls; per-turn transcripts below |
| Groq failover probe | Primary key deliberately invalid; separate temporary budget ledger | Actual completion returned by `groq-fallback` / `openai/gpt-oss-20b` |

## Covered behaviors

- Signed-in checkout and account order visibility.
- Operator status changes reflected in the customer account and a live order-status answer.
- Greeting `hii` followed by recent-order lookup.
- Contextual status recheck after operator changes the shipment status.
- Approved product FAQ response.
- Cross-customer order lookup denial.
- Exchange for the customer-requested replacement product, including the actual mock replacement write.
- Read-only persistent-state inspection confirmed replacement `701051` for order `1051`, product Trail Daypack, and inventory decrement from 10 to 9.
- Porch-theft report for order 1059 with SHIP-8 handoff.
- Read-only fulfillment, carrier tracking and prior-contact reads before porch-theft handoff.
- Safe new customer request after escalation while the original case remains in the human queue.
- Operator detail preserves and displays the original handoff policy/evidence trace alongside the latest follow-up.
- Human takeover and operator reply remain restricted to the assigned human-owned path.

## Scenario evaluation caveat

The 40-case fake evaluation exercises the real agent graph and mock service execution, but it does not exercise the browser UI or a live model for every case. A vague subscription-information question now expects a clarification (`reply_only`), not a human handoff. The stuck-shipment case expects escalation because its transcript contains repeated same-issue contacts, satisfying ESC-5. Provider outage, tool timeout and successful-write/timeout-retry customer flows still need dedicated end-to-end coverage.

## Evidence quality

The browser script checks customer-facing replies and the operator trace. The exchange scenario verifies a mock replacement call and inventory/persisted state. The porch-theft scenario asserts tool names in the investigation audit and confirms SHIP-8 in the operator view. Fluent text alone is not counted as success.

## Seven independent live conversations

Every conversation has two customer turns and records the response author separately from the human queue owner. All 37 successful calls in this set used `groq-primary`; the fallback was not needed during the conversations. A separate live check deliberately disabled the primary credential and confirmed a response from the fallback account.

The live rechecks confirmed the corrected follow-ups: the refund-status turn returned REF-9 and `reply_only` after the first turn issued the refund; the porch-theft status turn returned SHIP-10 while the top-level case remained `escalated` and visible to the human queue.

- [Greeting and order lookup](qa_report/live_agent_conversations/01_greeting_then_order_lookup.md)
- [Delayed shipment follow-up](qa_report/live_agent_conversations/02_delayed_shipment_followup.md)
- [Product FAQ follow-up](qa_report/live_agent_conversations/03_product_question_followup.md)
- [Damaged item and replacement request](qa_report/live_agent_conversations/04_damaged_item_request.md)
- [Return refund and status follow-up](qa_report/live_agent_conversations/05_return_refund_followup.md)
- [Porch theft and post-escalation lookup](qa_report/live_agent_conversations/06_porch_theft_and_safe_followup.md)
- [Explicit human request and order lookup](qa_report/live_agent_conversations/07_human_request_and_order_lookup.md)
