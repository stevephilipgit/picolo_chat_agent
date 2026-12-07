# QA Report — picolo-agent (Picolo AI take-home)

Date: 2026-12-06
Mode: Audit (read-only) + Step 0 preflight. Source, tests, scenarios untouched.
Secrets: API key never printed. Masked as `gsk_****`.

---

## 1. Executive summary

**Can a reviewer run a full demo today? NO.**

Blocking reasons (all verified, evidence below):

1. **Live LLM is non-functional.** `agent/graph.py:56-61` `default_llm()` only returns `AnthropicLLM` or `FakeLLM`; it never returns `GroqLLM` and never reads `LLM_MODE`. `GroqLLM` itself is broken (NameError, no schema validation, zero tokens). So `LLM_MODE=live|record|replay` has no effect on the pipeline.
2. **The provided `GROQ_API_KEY` is invalid** — a direct OpenAI client returns `401 AuthenticationError` on both `gpt-oss-120b` and `gpt-oss-20b`.
3. **There is no agent API / UI path.** The only `POST /tickets/process` (`mock_server/routers/tickets.py:8`) is a stub that inserts a `pending` approval and echoes the ticket; it never runs the graph. The UI is static files that nothing serves; its "Run Analysis" button is a `setTimeout` animation and `showResults()` throws `ReferenceError`.
4. **Eval metrics are not real** — tokens = 0, lint rate = 0, `llm_modes` is a hardcoded list, and all 25 scenarios fail (`pipeline_error: true`) because `FakeLLM` is given no scripts.
5. **`pytest` is not green** with the key present: `1 failed, 105 passed` (`test_groq_smoke_test_skipped_by_default`).

---

## 2. Scorecard (real numbers from `evals/scorecard.json`) + modes

| Metric | Value | Real? |
|---|---|---|
| total_scenarios | 25 | yes |
| resolution_matched | 16 | yes (but all 25 are fail-safe escalations) |
| action_matched | 0 | yes |
| resolution_accuracy | 0.64 | yes |
| action_accuracy | 0.0 | yes |
| correct_escalation_rate | 1.0 | misleading — everything escalated due to pipeline errors |
| unauthorized_actions | 0 | not trustworthy (see D6) |
| reply_lint_pass_rate | 0.0 | **defect** — linter never run |
| avg_tokens_per_ticket | 0.0 | **defect** — tokens never captured |
| max_possible_score | 50 | yes |
| llm_modes | ["FakeLLM","replay","live"] | **defect** — hardcoded string, not measured |

Every scenario's `audit_nodes` shows `classify:error` → `StructuredOutputError: No scripted response for task classify`, then `pipeline:error`. The 16 "matches" are the 16 scenarios whose *expected* resolution happens to be `escalate`, matching the fail-safe escalation. This is not evidence the agent reasons correctly.

### Modes table (claimed vs actual)
| Mode | Claimed | Actual |
|---|---|---|
| FakeLLM | plumbing | Used by evals; no scripts → all fail-safe escalate |
| replay | cached, offline | Cache not connected to graph; nothing replayed |
| live | real Groq | Not wired; `GroqLLM` broken; key invalid (401) |
| record | writes cache | Never invoked by graph |

---

## 3. Defects

| ID | Sev | Area | Evidence (command + snippet) | Repro | Suspected cause |
|---|---|---|---|---|---|
| C1 | CRITICAL | LLM core | `llm.py:282 NameError: name 'openai' is not defined`; `generate_structured` returns raw `ChatCompletion` (dead code at 308-310); `_record_usage` hardcodes `input_tokens=0, output_tokens=0` | run any live GroqLLM call | `openai` imported only inside `__init__`; return-before-validate; tokens never read from `response.usage` |
| C2 | CRITICAL | Live wiring | `graph.py:56-61 default_llm()` returns only Anthropic/Fake; grep shows no Groq/LLM_MODE refs | set `LLM_MODE=live`, run graph | live/record/replay never integrated; `llm_cache` is dead code |
| H1 | HIGH | Config/blocker | direct probe: `AuthenticationError ... invalid_api_key` both models | `python qa_artifacts/probe_groq.py` | `.env` key rejected by Groq (len 53, gsk_ prefix, no whitespace/quotes) |
| H2 | HIGH | API | `tickets.py:8-20` inserts approval, returns ticket; no pipeline | `POST /tickets/process` | stub endpoint |
| H3 | HIGH | Evals | scorecard: `avg_tokens_per_ticket:0.0`, `reply_lint_pass_rate:0.0`; all 25 `pipeline_error:true` | `python -m evals.run` | tokens/lint not implemented; FakeLLM unscripted |
| H4 | HIGH | Evals | `evals/run.py` `llm_modes` = literal list | read scorecard | hardcoded |
| H5 | HIGH | UI | `app.js:174-204` fake setTimeout run; `app.js:223-225 results[r]` undefined; no server mounts `/ui`; README `/u/` | open UI | mockup, not wired |
| H6 | HIGH | UI XSS | `innerHTML` in `renderDecision`, `renderReply`, `renderApprovals`, `showResults` | inject `<img onerror>` body | unescaped DOM sinks (latent; CRITICAL once `/ui` served) |
| H7 | HIGH | Tests | `pytest -q` → `1 failed, 105 passed` | `python -m pytest -q` | smoke test runs with key present and hits broken GroqLLM |
| M1 | MED | Startup | `dev.ps1:24 python -m mock_server.main` starts nothing (no `__main__`/uvicorn) | run dev.ps1 | wrong launch command |
| M2 | MED | Script | `check_groq.py` `ModuleNotFoundError: No module named 'agent'`; `'GroqLLM' object has no attribute 'list_models'` | `python scripts/check_groq.py` | missing sys.path + missing method |
| M3 | MED | Approvals | `approvals.py:16-41` no status guard, no revalidation/resume; double-approve & reject-after-approve allowed | approve twice | no state machine |
| M4 | MED | Docs | README example `action_matched:16 / action_accuracy:0.64` vs real `0 / 0.0`; "fallback rule-based" claim false | compare README vs scorecard | stale/false docs |
| M5 | MED | Portability | `evals/run.py` `DB_PATH = r"C:\Users\Steve\..."`; `check_groq.py:6` hardcoded chdir | run on other machine | absolute local paths |
| M6 | MED | Ops | `/health` → 404 | `GET /health` | no health endpoint |
| M7 | MED | LLM | `generate_structured` drops `system_prompt`; `generate_text` uses undefined `started` | inspect `llm.py:296-324` | copy/paste bugs |
| L1 | LOW | Hygiene | `mock_server/data/picolo.db` untracked but not gitignored (`.gitignore` has `/data/` only) | `git status` | wrong ignore path |
| L2 | LOW | Text | `test_graph.py:197 "simulated model outage"` | `git grep simulat` | benign; not in `evals/` |

---

## 4. Verified working (evidence)

- `git log` history intact (15 commits); `.env` never committed.
- `git grep gsk_` across all 15 revisions → **0 hits** (no secret in history).
- `git grep -i azure -- agent/ evals/` → **0 hits** (AzureOpenAI removed).
- `git status`: `.env` gitignored (not listed).
- Mock server boots: uvicorn up on `:8000`, `/docs` → 200, `/policies` → 200.
- `pytest -q` → 105 passed (only the Groq smoke test fails).

---

## 5. Could not verify (and why)

- **Live per-node model/tokens/latency, real decisions & replies** — key returns 401 and `GroqLLM` is broken; live path not wired.
- **Record/replay equivalence, offline zero-network proof** — cache not connected to the pipeline.
- **Unauthorized-write counts from mock call log** — pipeline never runs via API, so no writes to observe.
- **Adversarial/injection behavior with a real model** — blocked by invalid key.
- **UI end-to-end** — UI not served by any in-repo server; verified only via an out-of-repo QA proxy (`qa_artifacts/serve_ui.py`).

---

## 6. Token / rate-limit usage

- Live tokens consumed this session: **0** (all calls rejected 401 before tokens; usage capture broken anyway).
- 429s observed: **none** (auth fails before rate limiting).
- No batches recorded.

---

## 7. Recommended fix order

1. Provide a **valid** `GROQ_API_KEY` (unblocks everything live). — BLOCKER
2. Repair `GroqLLM`: module-level `openai` import; validate schema in `generate_structured`; pass `system_prompt`; capture `response.usage` tokens; fix `generate_text` `started`; add `list_models`; add MAIN/FAST mapping.
3. Wire `LLM_MODE` + Groq + cache into `default_llm()`/node services; propagate per-node tokens/latency into state.
4. Replace stub `POST /tickets/process` with a real graph runner; delete mock-server stubs; build the agent API (`:8081`) with threadpool + total timeout, clean 4xx, size limit.
5. Serve UI from agent API (`StaticFiles /ui`); rebuild UI (safe DOM, real endpoints, approvals, scorecard).
6. Fix eval metrics (real tokens/lint/unauthorized); regenerate record+replay.
7. Startup scripts, approvals state machine, README truth, portability, misc MED/LOW.

---

## Appendix — raw evidence

```
$ python qa_artifacts/scan_history.py
revisions containing 'gsk_': 0
revisions containing 'GROQ_API_KEY': 4
VERDICT: NO gsk_ IN GIT HISTORY

$ python qa_artifacts/probe_groq.py
key length: 53
key starts gsk_: True
key has surrounding whitespace: False
=== GROQ_MODEL_MAIN = openai/gpt-oss-120b ===
FAIL type: AuthenticationError   (contains 'api key')
=== GROQ_MODEL_FAST = openai/gpt-oss-20b ===
FAIL type: AuthenticationError   (contains 'api key')

$ python -m pytest -q
1 failed, 105 passed, 2 warnings in 10.73s
FAILED tests/test_llm.py::test_groq_smoke_test_skipped_by_default - NameError: name 'openai' is not defined
```
