# Customer Journey Test Results

## Final targeted pass (2026-12-13)

The final Edge run used local persistent mock HTTP services and passed **11 critical customer checks plus a FAQ relevance check**. Full turn transcripts and request/policy/action/write evidence: [`targeted_reliability_2026-12-13T12-46-15-472Z.md`](qa_report/targeted_reliability/targeted_reliability_2026-12-13T12-46-15-472Z.md).

| Check | Result |
|---|---|
| Greeting | CONV-1, no handoff |
| Show orders | Customer email matched profile and all returned orders; ACC-ORD-1, read-only |
| Order status | #1055 recorded delivered; no fabricated ETA |
| Cancellation | CAN-2 explanation; no order mutation |
| Product FAQ | Mug answered “stoneware”; no hoodie/tote facts |
| Ambiguous replacement | CONV-3 asks for reason; no write |
| Damaged item | DAM-7 asks customer to choose a remedy |
| Replacement selection/follow-up | One persisted request; repeated preference caused no second call (DAM-8) |
| Refund/repeat refund | Lost #1002 refund issued once; repeat reports already refunded and makes no second refund |
| Cross-account access | Verification rejected; no conversation created |
| Porch theft | SHIP-8 specialist escalation; no commerce write |

Replacement readback confirms `requested`, persisted, processing not started, and not fulfilled. The operator status dropdown was separately changed on #1003, verified in backend and status history, and retained after UI reload: [`operator_status_2026-12-13T12-46-27-899Z.md`](qa_report/targeted_reliability/operator_status_2026-12-13T12-46-27-899Z.md).

Final dynamic page evidence: [`page_regression_2026-12-13T12-46-43-813Z.md`](qa_report/targeted_reliability/page_connectivity_final/page_regression_2026-12-13T12-46-43-813Z.md). The full suite passed **293 passed, 1 skipped**. A later display-format-only edit was followed by the isolated approval test (**2 passed**); one combined subset run had an order-dependent approval failure that did not reproduce alone or in the full suite.

All journeys used isolated local persistent SQLite mock services and the actual customer UI/API path. Report artifacts contain complete turn-level traces and write-call evidence.

| Journey | Result | Key evidence |
|---|---|---|
| Baseline order #1103, before fix | Reproduced failures | `qa_report/handover_implementation/baseline_1103/handover_customer_journey_2026-12-13T11-14-57-725Z.md` |
| Order #1103, after fix | Completed, six turns | `qa_report/handover_implementation/final_1103_validated/handover_customer_journey_2026-12-13T11-38-56-158Z.md` |
| Broader storefront/operator journey, prior baseline | Completed but provider unavailable | `qa_report/handover_implementation/baseline_live_ui/live_customer_journey_2026-12-13T10-52-36-170Z.md` |
| Broader storefront/operator journey, post-fix | Passed, nine turns | `qa_report/handover_implementation/final_live_ui_validated/live_customer_journey_2026-12-13T11-39-30-247Z.md` |
| Damage → preference → repeated preference | Passed, three turns; zero/one/zero replacement calls | `qa_report/handover_implementation/damage_replacement_followup_final/handover_customer_journey_2026-12-13T11-38-25-629Z.md` |

The post-fix #1103 run completed through Edge UI with no browser errors. Turns covered greeting, shipped status, delivery-time question, cancellation, numbered cancellation, and Softline Throw replacement. CAN-2 and CONV-3 were selected as expected. Order #1103 was unchanged in business fields before and after. New writes were helpdesk ticket/customer-message/support-message records only; no commerce action was called.

The DAM-7/DAM-8 journey first asked the customer to choose, then made one replacement call after selection, then confirmed the existing request on the repeated preference without another call. Mock idempotency key `ticket-700013-6b7c28a13ac56de0b08c` was read back with response `{"id":701051,"order_id":1051,"status":"created"}`. The mock replacement endpoint records this idempotent result without changing order lifecycle fields.

Provider status in traces: `provider_unavailable`. Investigation loop: disabled by configuration. Critical fallback journey responses were deterministic. The broader journey's UI assertions passed, but the health endpoint's `live` label does not mean the model provider returned successfully.

## Page regression check

Routes `/`, `/operator`, and `/ui/` returned HTTP 200, showed expected page selectors, and had no browser console or failed-request errors after removing remote Google Fonts imports. The browser evidence is `qa_report/handover_implementation/page_regression_final/page_regression_2026-12-13T11-54-37-508Z.md`; `tests/test_ui.py` passed 9/9.

## Cancellation state reconciliation addendum � 2026-12-13

Latest validation also covers the approved cancellation/customer account mismatch for #1102. The canonical cancelled status is now shown in storefront/account and agent context, stale carrier status cannot override it, and operator reship attempts are rejected. CAN-3/ESC-1 routes the high-value refund for review without submitting a refund. Live mock transcript: `qa_report/cancelled_order_reconciliation/cancelled_order_2026-12-13T14-23-20-000Z.md`. Final page regression (storefront, operator and agent UI): `qa_report/cancelled_order_reconciliation/page_check/page_regression_2026-12-13T14-29-10-693Z.md`.
