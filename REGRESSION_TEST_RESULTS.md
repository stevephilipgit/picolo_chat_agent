# Regression Test Results — Current Iteration

## Final targeted validation update — 2026-12-13

- `.venv\Scripts\python.exe -m pytest tests -q` — **293 passed, 1 skipped, 3 dependency deprecation warnings**.
- After the final order-list display formatting edit, `.venv\Scripts\python.exe -m pytest tests\test_nodes.py tests\test_policy_engine.py tests\test_mock_server.py -q` — **166 passed, 1 deprecation warning**.
- `.venv\Scripts\python.exe -m pytest tests\test_api.py::test_demo_approval_decision_end_to_end -q` — **2 passed** after a combined subset run showed a transient order-dependent failure. The full suite passed; the isolated test passed.
- `node qa\targeted_reliability_regression.cjs` — **PASS**, 11 critical customer checks plus FAQ relevance, using actual Edge storefront UI and local agent/mock APIs. Transcript and JSON: `qa_report/targeted_reliability/targeted_reliability_2026-12-13T12-46-15-472Z.{md,json}`.
- `node qa\operator_order_status_regression.cjs` — **PASS**. UI changed #1003 from `shipped` to `out_for_delivery`; API, SQLite-backed history, and reload all retained the changed status. Evidence: `qa_report/targeted_reliability/operator_status_2026-12-13T12-46-27-899Z.{md,json}`.
- `node qa\page_regression_check.cjs` with `PICOLO_PAGE_BASE_URL=http://127.0.0.1:8081` — **PASS**, all three routes loaded dynamic data and had zero browser errors. Evidence: `qa_report/targeted_reliability/page_connectivity_final/page_regression_2026-12-13T12-46-43-813Z.{md,json}`.
- `.venv\Scripts\python.exe -m pytest` with no test directory was not used for the final run because repository `test_check.txt` is UTF-16 and pytest attempts to collect it as text; the configured Python test files under `tests/` are the supported suite.
- `git diff --check` — passed (Git printed existing CRLF-to-LF normalization warnings).

The detailed Groq configuration, daily request cap and connectivity probe outcomes are in `FINAL_AGENT_RELIABILITY_REPORT.md`. No live provider success is claimed.

## UI routes in Edge

Executed `node qa\page_regression_check.cjs` against the running local agent at `http://127.0.0.1:8081`.

| Route | HTTP | Expected page controls | Browser errors |
|---|---:|---|---|
| `/` | 200 | `#chatLauncher`, `#catalog` | None |
| `/operator` | 200 | `#escalationRows`, `#orderRows`, `#conversationList` | None |
| `/ui/` | 200 | Agent workspace rendered | None |

Before the UI change, all three pages requested Google Fonts and failed with `ERR_NETWORK_ACCESS_DENIED`; the storefront/operator selectors in the first diagnostic script were also incorrect. The selectors were corrected, remote font imports removed, and the check rerun successfully against port 8081. Final browser report: `qa_report/handover_implementation/page_regression_8081/page_regression_2026-12-13T11-59-23-806Z.md`.

## Automated tests

- `.venv\Scripts\python.exe -m pytest -q tests/test_ui.py` — 9 passed.
- `.venv\Scripts\python.exe -m pytest -q tests/test_ui.py tests/test_api.py` — 36 passed, 3 dependency deprecation warnings.
- `.venv\Scripts\python.exe -m pytest -q tests` — 290 passed, 1 skipped, 3 dependency deprecation warnings.

## Functional customer flows

The latest available complete end-to-end results are in `CUSTOMER_JOURNEY_TEST_RESULTS.md` and `qa_report/handover_implementation/`. They use the customer UI, agent backend, mock HTTP services and persistent SQLite. The provider was unavailable, so these runs validate deterministic fallback behavior, not live model quality.

## Latest cancellation state regression � 2026-12-13

- Full suite: **298 passed, 1 skipped, 3 warnings**; the updated account/operator status flow passed separately (**1 passed**).
- Synthetic customer run against persisted mock services verified cancelled status readback, blocked reship (409), CAN-3/ESC-1 refund review and no refund write: `qa_report/cancelled_order_reconciliation/cancelled_order_2026-12-13T14-23-20-000Z.md`.
- Browser regression passed all three routes on port 8081 (HTTP 200, zero browser errors): `qa_report/cancelled_order_reconciliation/page_check/page_regression_2026-12-13T14-29-10-693Z.md`.
- Operator selectors were updated to match the current inbox/approval-queue UI; the previous timeout was an obsolete test expectation for an order table that no longer exists on that page.
