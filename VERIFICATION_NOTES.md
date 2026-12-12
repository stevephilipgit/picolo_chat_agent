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

## Repository cleanup verification — 12 December 2026

Commands executed after the cleanup changes:

```text
.venv_sprint\Scripts\python.exe -m pytest -q tests/test_api.py::test_app_lifespan_closes_owned_runtime_but_not_injected_runtime tests/test_dev_servers.py
4 passed, 1 warning in 2.06s

.venv_sprint\Scripts\python.exe -m pytest -q
201 passed, 1 skipped, 3 warnings in 37.80s

.venv_sprint\Scripts\python.exe -m compileall -q agent mock_server evals tests
node --check ui/storefront.js
node --check ui/operator.js
node --check ui/app.js
git diff --check
```

The install check `.venv_sprint\Scripts\python.exe -m pip install -r
requirements.txt` exited 0 with dependencies already satisfied; `pip check`
reported `No broken requirements found.` The `python-dotenv` dependency was
removed because the project has no dotenv package imports and the tested
stdlib loader owns local env loading.

Temporary-database app startup output:

```text
mock app startup: 200
agent app /health: HTTP 200
agent app /: HTTP 200
agent app /operator: HTTP 200
agent app /ui/: HTTP 200
catalogue: 6 products
app shutdown: completed; temporary databases released
```

There is no frontend package manifest or build tool, so a frontend bundle
build is not applicable; all three JavaScript entry points passed Node syntax
checks. Demo journey regression tests remain in pytest: automatic refund,
approval and revalidation, rejection, and identity-mismatch escalation.
