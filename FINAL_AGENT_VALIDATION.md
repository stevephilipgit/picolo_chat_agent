# Final Agent Validation

## Status

Implementation and focused validation are complete for the observed greeting, post-escalation continuity, refund-history evidence-loss, read-only refund-status follow-up and porch-theft investigation/status follow-up gaps. This is not a blanket claim that all listed customer scenarios or production vendor integrations have been validated.

## Automated verification

- Python suite: **270 passed, 1 skipped**.
- Fake scenario scorecard: **40/40 expected resolutions and actions matched**, 100% correct escalation, 0 unauthorized actions, 100% reply-lint pass; 0 tokens because the fake model was used.
- Live browser journey: **passed**, 9 customer turns, live configured model, isolated persistent mock services, no browser errors.
- Read-only persistent-state inspection confirmed replacement `701051` for order `1051` / Trail Daypack and inventory `10 → 9`.
- `node --check qa/live_customer_journey.cjs`: passed.
- Seven separate live-Groq conversations: **14 customer turns, 37 successful model calls**, provider/model/token/latency telemetry stored in seven Markdown files.
- Live failover probe: **passed**; with a deliberately invalid primary key, the fallback Groq key returned a classification on `openai/gpt-oss-20b` (278 tokens). The check used a temporary budget database and made no commerce or customer writes.

## Browser verification

The live-model browser journey covered signup/login, checkout, account orders, operator status update, greeting, order list/status, contextual recheck, FAQ, privacy denial, exchange write and porch-theft escalation. It verified the porch-theft read trace, customer order-list follow-up after escalation, continued escalated status and operator visibility of the original SHIP-8 evidence. A separate seven-conversation run also verified refund-status and porch-theft tracking follow-ups.

## Scope limits

- External Shopify, carrier and helpdesk effects were not tested; all integrations were isolated persistent local mocks.
- The 40-scenario evaluation uses the fake model, not live model output, although it runs the actual graph, deterministic policy and mock HTTP adapter.
- Tool/provider timeout and successful-write/timeout-retry browser scenarios are not yet demonstrated by the current customer journey.
- The bounded LLM investigation extension remains opt-in. The tested porch-theft investigation is the deterministic bounded plan.
- The full `pytest` command at the repository root can still be affected by the pre-existing `test_check.txt` decoding artifact; validation ran with `pytest -q tests`.

## Final artifacts

- `AGENT_RELIABILITY_AUDIT.md`
- `AGENT_ARCHITECTURE_PROPOSAL.md`
- `AGENT_IMPLEMENTATION_CHANGELOG.md`
- `CUSTOMER_CONVERSATION_TEST_RESULTS.md`
- `AGENT_FAILURE_ANALYSIS.md`
- `FINAL_AGENT_VALIDATION.md`
- Seven individual live conversation transcripts and an index in `qa_report/live_agent_conversations/`.
