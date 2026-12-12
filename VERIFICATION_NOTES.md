# Verification Notes — 12 December 2026

## Commands executed

| Command | Result |
|---|---|
| `python -m compileall -q agent mock_server evals tests` using `.venv_sprint` | Passed (no output) |
| `node --check ui/app.js` | Passed (no output) |
| `python -m pytest -q` using `.venv_sprint` | **193 passed, 1 skipped, 3 warnings in 25.33s** |
| `git diff --check` | Passed (no whitespace errors) |
| `curl.exe ... http://127.0.0.1:8081/ui/` | HTTP 200, `text/html; charset=utf-8` |
| `curl.exe ... http://127.0.0.1:8081/health` | HTTP 200 |
| `rg -n "innerHTML|outerHTML|insertAdjacentHTML" ui/app.js` | No matches |

Pytest tail:

```text
........................................................................ [ 37%]
...........s............................................................ [ 74%]
..................................................                       [100%]
============================== warnings summary ==============================
... Starlette anyio BlockingPortal deprecation ...
... websockets legacy deprecation ...
... Uvicorn WebSocketServerProtocol deprecation ...
193 passed, 1 skipped, 3 warnings in 25.33s
```

The one skip is a conditional live-provider test; this handoff made no live
provider call. The three warnings are dependency deprecations, not test
failures.

## API/mock demo execution

Executed the API and mock servers locally with `LLM_MODE=demo` and isolated
databases. Observed:

```text
5902: status=completed identity=true resolution=refund action=refund replySent=true
5903: status=escalated identity=false reason="Ticket email does not match order." action=escalate
5901: pending before decision; cancellation absent before approval
5901 approved: approval=approved run=completed action=cancel approver="Demo Operator"
5901 rejected: approval=rejected run=rejected customerReplyDelivered=true
```

Mock call log evidence included the refund on order 1100, cancellation on
order 1099 only after approval, Gorgias escalation/replies, and no Shopify
write to order 1101. Rejection emitted only the customer response. Every
business call carried an idempotency key.

API coverage includes real graph execution, concurrent duplicate submissions,
durable response reuse after API recreation, approval/rejection, changed
evidence invalidation, token/approver checks, demo reset and mock call-log
assertions. Mock tests cover refund/cancel/replacement idempotency and failed
fulfilled-order cancellation. Browser automation is not installed, so
cross-browser visual/interaction checks remain outstanding.

## Customer storefront increment — 12 December 2026

Commands executed from the original-based `picolo-agent` tree:

```text
.venv_sprint\Scripts\python.exe -m compileall -q agent mock_server evals tests
node --check ui/storefront.js
node --check ui/operator.js
node --check ui/app.js
.venv_sprint\Scripts\python.exe -m pytest -q tests/test_api.py tests/test_mock_server.py tests/test_ui.py
.venv_sprint\Scripts\python.exe -m pytest -q
git diff --check
```

Results:

```text
37 passed, 3 warnings in 37.15s
200 passed, 1 skipped, 3 warnings in 40.81s
```

Compile and JavaScript syntax commands exited successfully with no output.
Searching all `ui/` files for `innerHTML`, `outerHTML`, or
`insertAdjacentHTML` found no matches. `git diff --check` exited successfully;
Git printed only Windows line-ending normalization notices. The skipped case
is conditional live-provider coverage. No live model or Docker command was
run. API-level demo journey tests cover the three scripted tickets; browser
visual automation remains unavailable and is not claimed as verified.

The 40-scenario FakeLLM eval was also executed against an isolated mock
database (`data/customer_eval.db`, mock API port 8002):

```text
| Metric | Value |
|---|---:|
| Mode | fake |
| Scenarios | 40 completed / 0 failed / 40 total |
| Resolution accuracy | 100.00% |
| Action accuracy | 100.00% |
| Correct escalation rate | 100.00% |
| Unauthorized actions | 0 |
| Reply lint pass rate | 100.00% |
| Average tokens per ticket | 0.0 |
| LLM modes | fake=40 |
```

This is explicitly a plumbing-only scorecard. FakeLLM reports zero provider
tokens and does not measure model quality. The updated measurements are
stored in `evals/scorecard.json` and reflected in the README.
