# Picolo AI — Final Agent Reliability Report

## Final targeted validation addendum — 2026-12-13

This addendum records the last targeted fixes and supersedes older counts and transcript summaries below where they differ.

### Verified

- The complete repository suite passed after the reliability changes: **293 passed, 1 skipped, 3 dependency deprecation warnings** (`.venv\Scripts\python.exe -m pytest tests -q`). After the order-list display formatting edit, final focused node/policy/mock tests passed **166 passed, 1 warning**. `git diff --check` passed.
- Eleven requested critical customer checks plus product FAQ relevance passed through Edge, the customer storefront UI, agent backend, and local mock services. Actual messages, policy rules, write deltas, privacy result, and persisted replacement readback: [`targeted_reliability_2026-12-13T12-46-15-472Z.md`](qa_report/targeted_reliability/targeted_reliability_2026-12-13T12-46-15-472Z.md).
- Customer-scoped order listing now verifies the customer record and every returned order against the ticket email before allowing the read-only list. This fixed the reproduced multiple-orders escalation.
- Replacement follow-up recognizes “request has been recorded.” A second request for the same order returns the existing persisted request, even with a different idempotency key. The response distinguishes requested/persisted from processing/fulfillment. The browser journey created one request; readback reports `status=requested`, `processing_started=false`, and `fulfilled=false`.
- The Everyday Ceramic Mug FAQ answer is “stoneware” and excludes hoodie/tote facts. Order-list quantities and status separators render as readable text.
- All three UI routes loaded dynamic content with no browser errors: storefront rendered six catalog items; operator rendered orders/conversations; agent workspace reached API online and populated tickets. Evidence: [`page_regression_2026-12-13T12-46-43-813Z.md`](qa_report/targeted_reliability/page_connectivity_final/page_regression_2026-12-13T12-46-43-813Z.md).
- The operator status dropdown changed order #1003 from `shipped` to `out_for_delivery`; the backend status/history reflected the change and the UI retained it after reload. Evidence: [`operator_status_2026-12-13T12-46-27-899Z.md`](qa_report/targeted_reliability/operator_status_2026-12-13T12-46-27-899Z.md).

### Partially verified

- `LLM_MODE=live` and `LLM_PROVIDER=groq` are configured; both primary and fallback key variables are present and model names were inspected without exposing credentials. The persistent app daily counter was already at **80/80** on 2026-12-13. Separate one-call probes using a temporary counter attempted both configured Groq keys; both failed before an HTTP response with `APIConnectionError: Connection error` (no HTTP status). Live Groq success/model quality is not verified; the journeys exercised deterministic fallback.
- Operator status was verified after saving and reloading the page. Restart persistence for that specific field was not separately tested.
- After the full suite passed, a combined focused selection had one transient approval-test failure (199 passed, 1 failed); the approval test passed alone (2 parametrized cases) and passed in the full-suite run. The final change after that full-suite run only changed order-list display separators/quantity text, and its browser E2E passed. See the transparent note in `REGRESSION_TEST_RESULTS.md`.

### Not verified

- Successful live Groq completion, provider recovery quality, and the full 25-case handover matrix; the optional LLM investigation planner was not successfully run.

### Known limitations

- Replacement lifecycle ends at `requested`; this mock has no worker to start processing or fulfill it. No fulfilment is claimed.
- The broader canonical order-state resolver and generalized multi-issue task manager remain outside this targeted pass.
- No real payment, carrier, Shopify, helpdesk, or customer-impacting operation was performed; all writes were synthetic local mock operations.

### Files changed or added for the targeted reliability work

- Agent/runtime: `agent/api.py`, `agent/nodes/classify.py`, `agent/nodes/identity.py`, `agent/nodes/reply.py`, `agent/policy_engine.py`.
- Mock services/policies: `mock_server/db.py`, `mock_server/seed.py`, `mock_server/routers/shopify.py`, `mock_server/data/policies/product_faq.md`.
- Tests: `tests/test_api.py`, `tests/test_audit_regressions.py`, `tests/test_mock_server.py`, `tests/test_nodes.py`, `tests/test_tools.py`.
- UI: `ui/favicon.svg`, `ui/index.html`, `ui/storefront.css`, `ui/operator.css`.
- QA: `qa/targeted_reliability_regression.cjs`, `qa/operator_order_status_regression.cjs`, `qa/page_regression_check.cjs`, plus evidence under `qa_report/targeted_reliability/`.
- Reports: `FINAL_AGENT_RELIABILITY_REPORT.md`, `CUSTOMER_JOURNEY_TEST_RESULTS.md`, `KNOWN_LIMITATIONS.md`, `IMPLEMENTATION_CHANGELOG.md`, and `REGRESSION_TEST_RESULTS.md`.

The worktree was already extensively modified and contained untracked reports/artifacts at the start of this execution. Those changes were preserved. The final worktree is not clean; branch remains `master` at starting commit `601a8ef94f312727d5eb5ee4ac434d1f47d5cc54`.
The exact final `git status --short` snapshot is [`final_repository_status.txt`](qa_report/targeted_reliability/final_repository_status.txt). The refreshed artifact bundle is `Picolo_AI_Reliability_Iteration_Artifacts.zip`.

Date: 2026-12-13
Branch at start: `master`
Starting commit: `601a8ef94f312727d5eb5ee4ac434d1f47d5cc54`

## Executive summary

Implemented and validated the critical customer-facing fixes from the handover. The reproduced #1103 cancellation now explains CAN-2 and makes no commerce write. A plain replacement request asks for its missing reason. A damage/wrong-item report now asks for one remedy; an explicit selection executes once, and a repeated preference cannot create a duplicate. Mock startup no longer reseeds and deletes populated data. The final repository test suite passed: **290 passed, 1 skipped**.

Execution is **partially complete against the full handover**. This is not a claim that every architectural phase or every one of the 25 requested scenarios is complete. Groq was unavailable during the live-configured run, and the optional investigation planner stayed disabled. Details follow.

## Reproduced defects and root causes

| Defect | Evidence and root cause | Fix |
|---|---|---|
| Generic cancellation response | Baseline UI trace selected CAN-2 / `reply_only`; `reply.py` lacked a CAN-2 response and fell through to generic offline text during provider outage. No cancellation write occurred. | Deterministic explanation of fulfilled/carrier handoff, cancellation restriction, return next step after delivery, and no-change confirmation. |
| Vague replacement clarification | Provider fallback classified “replace Softline Throw” as `other`; generic CONV-2 did not specify what fact was missing. | Deterministic replacement classification and targeted CONV-3 clarification. |
| Silent remedy choice and duplicate replacement | The first damage/preference simulation submitted replacement twice across turns. `_item_issue` chose a remedy without customer selection, and each turn used a new idempotency key. | DAM-7 requires one explicit remedy choice. DAM-8 recognizes repeat preference in persisted ticket history and returns read-only confirmation. Final three-turn run produced zero, one, then zero replacement calls. |
| Order list appeared inconsistent | Display logic conflated order, fulfillment and carrier statuses; some orders lack an order-level state. | Display each available state with its own label and omit absent fields. |
| Mock data loss on restart | Lifespan called destructive `seed_database()` on every start. | Initialize schema and seed only when customer/order tables are empty; test verifies records survive server restart. |

## Architecture and policy changes

- Deterministic fallback recognizes replacement language and carries a prior damage/wrong-item reason from persisted ticket messages.
- Added CONV-3, DAM-7 and DAM-8 rules and deterministic response paths.
- Existing structured `PolicyResult`, deterministic policy engine, and guardrails remain the action authority.
- Existing investigation loop remains allowlisted and bounded (eight read calls, 30-second timeout); optional LLM planner remains off by configuration.
- Mock services are synthetic local HTTP APIs with SQLite persistence. No external payment, order, carrier, or helpdesk system was used.

## Phase status and checklist

| Phase | Status | Checklist / evidence |
|---|---|---|
| 0 Baseline and reproduction | **Complete** | Branch/worktree and architecture inspected; #1103 UI failures reproduced and traced; baseline reports saved in `qa_report/handover_implementation/baseline_1103/` and `baseline_live_ui/`. |
| 1 Conversation/task lifecycle | **Partial** | Greeting, replacement intent, persisted issue/preference continuity handled. No dedicated typed multi-task store, generalized pronoun/reference resolver, or full multi-issue manager. |
| 2 Bounded investigation loop | **Partial** | Deterministic reads and optional bounded planner inspected. Planner disabled with `INVESTIGATE_LLM_LOOP=0`; provider outage prevented a successful planner run. |
| 3 Evidence/canonical business state | **Partial** | Order/fulfillment/carrier fields displayed separately. Full canonical resolver and all contradiction classes were not implemented. |
| 4 Policy outcomes/controller | **Partial** | Structured policy outcomes plus deterministic CAN-2/CONV-3/DAM-7/DAM-8 behavior verified. Full supervisor/controller redesign was not done. |
| 5 Clarification/action safety/verification | **Partial** | Remedy choice and duplicate guard validated. Mock idempotent response was read back; mock replacement does not update order lifecycle, so downstream fulfillment verification is unavailable. |
| 6 Escalation/handoff | **Existing behavior validated** | Existing escalation/operator flow preserved and broader UI journey/regression passed. Handoff payload architecture not redesigned. |
| 7 Response quality/continuity | **Partial** | Critical deterministic CAN-2, CONV-3, DAM-7, DAM-8 replies validated. Provider unavailable; all response classes were not separately simulated. |
| 8 Live E2E | **Partial** | Real Edge UI journeys: six-turn #1103, three-turn damage/preference/repeat, nine-turn storefront/operator. Full 25-scenario matrix not separately completed. |
| 9 Regression/adversarial/recovery | **Complete for repository suite; partial for matrix** | Full suite 290 passed / 1 skipped. Failures found during implementation were corrected and rerun. Not every handover adversarial case was exercised through UI. |
| 10 Final handover | **Complete** | This report and supporting architecture, changelog, journey results, baseline, and limitations documents saved. |

## E2E evidence and state effects

- **Order #1103, final:** `qa_report/handover_implementation/final_1103_validated/handover_customer_journey_2026-12-13T11-38-56-158Z.md`. Greeting, status, ETA, both cancellation phrasings, and replacement clarification. CAN-2 and CONV-3 selected. Order business fields unchanged; writes were helpdesk messages only; no browser errors.
- **Remedy choice and duplicate guard:** `qa_report/handover_implementation/damage_replacement_followup_final/handover_customer_journey_2026-12-13T11-38-25-629Z.md`. First turn made no replacement call; second made one `/shopify/orders/1051/replacements` call; third made none. SQLite idempotency key `ticket-700013-6b7c28a13ac56de0b08c` read back as `{"id":701051,"order_id":1051,"status":"created"}`. Mock replacement does not alter order lifecycle data.
- **Broader storefront/operator flow:** `qa_report/handover_implementation/final_live_ui_validated/live_customer_journey_2026-12-13T11-39-30-247Z.md`. Nine-turn scripted flow covered account sign-in, simulated checkout, tracking/status follow-up, product FAQ, order privacy, exchange, operator audit, and new chat.
- Baseline transcripts and complete per-turn tool/policy/state traces are under `qa_report/handover_implementation/baseline_1103/` and `baseline_live_ui/`.

## Validation

- `.venv\Scripts\python.exe -m pytest -q tests/test_policy_engine.py tests/test_nodes.py tests/test_mock_server.py` — **163 passed** on final focused run.
- `.venv\Scripts\python.exe -m pytest -q tests` — **290 passed, 1 skipped, 3 dependency deprecation warnings**.
- `git diff --check` — passed. Git emitted CRLF-to-LF normalization warnings for existing files.
- UI scripts used Edge and isolated mock/agent ports 18200/18201. The process was configured for live Groq mode, but traces reported `provider_unavailable`; no secret values were recorded.
- For the user's current `127.0.0.1:8081` issue, started `scripts/dev_servers.py`; current storefront, `/operator`, and `/ui/` routes return HTTP 200, render expected controls, and pass the browser console/request check. See `qa_report/handover_implementation/page_regression_8081/`.

## Known limitations and readiness

The worktree began with extensive pre-existing user modifications and untracked artifacts; these were preserved. Full 25-scenario UI matrix, a successful live-provider run, enabled planner run, a comprehensive canonical order-state resolver, dedicated typed task-state persistence, and a broad post-action verification interface remain incomplete. Therefore the critical fixes are validated, but the handover as a whole is **partially complete and not full-matrix production sign-off**.

Supporting documents: `AGENT_BASELINE_AND_FAILURES.md`, `AGENT_ARCHITECTURE.md`, `IMPLEMENTATION_CHANGELOG.md`, `CUSTOMER_JOURNEY_TEST_RESULTS.md`, and `KNOWN_LIMITATIONS.md`.

## Cancellation state reconciliation update � 2026-12-13

- Cancellation writes now set the canonical order status to `cancelled`, record a status-history event and timestamp, and reject later operator attempts to move a cancelled order back into fulfillment. Legacy rows with `cancelled=true` are projected as cancelled even if stale fulfillment/carrier fields remain.
- The live synthetic #1102 customer run showed cancelled status in storefront/account context and agent order context. Its refund request followed CAN-3/ESC-1 because the order is above the auto-approval cap; the reply explicitly says no refund was submitted. Recorded mock calls contain no refund write.
- Full suite after implementation: **298 passed, 1 skipped, 3 warnings**. The amended account/status test also passed separately (**1 passed**). Final UI regression against `http://127.0.0.1:8081` passed storefront, operator inbox and agent workspace (HTTP 200, no browser errors): [`page_regression_2026-12-13T14-29-10-693Z.md`](qa_report/cancelled_order_reconciliation/page_check/page_regression_2026-12-13T14-29-10-693Z.md).
- Live conversation and API evidence: [`cancelled_order_2026-12-13T14-23-20-000Z.md`](qa_report/cancelled_order_reconciliation/cancelled_order_2026-12-13T14-23-20-000Z.md).
