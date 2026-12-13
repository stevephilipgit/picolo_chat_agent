# Handoff prompt for the coding agent (paste everything below)

You are a senior engineer finishing "picolo-agent" for a take-home. The repo already contains an audit's fixes
(see AUDIT_FINDINGS.md): intent gating, customer-based contact counting, conflict detection, a real FAQ matcher,
a closed intent vocabulary (agent/intents.py), linter v2, empathetic holding replies, and REMOVAL of demo mode.
Rules: one commit per item; run pytest after each and paste real output; never read/print/edit .env; no docker;
no canned/demo responses anywhere in runtime code (FakeLLM only in tests/evals); never tune expectations to hide a failure.

## 0. Baseline
Create a venv, install requirements (+ add `PyYAML` pinned; evals must FAIL LOUDLY if it is missing - today
`yaml = None` makes them silently run zero scenarios). Run pytest. Expect ~10 failures, all caused by removed demo
mode (tests set LLM_MODE=demo, call /demo/reset, read `demo_tickets`, expect `DEMO{id}` tracking numbers).

## 1. Repair the tests honestly
- Add tests/helpers.py: `ScriptedRuntime(GraphRuntime)` - a TEST DOUBLE that injects a FakeLLM per call
  (override process/resume_approval to pass `llm=`): classify = keyword intents using ONLY labels from agent/intents.py,
  decide = a callable that confirms payload["policy_result"] (see handoff/fake_scripts_next.py `confirm_policy`),
  reply = outcome-aware text (`outcome_reply`). Use it in the failing tests instead of LLM_MODE=demo.
- Renames: `/demo/reset` -> `/sandbox/reset`, `demo_tickets` -> `scenario_tickets`, `is_demo` -> `is_scenario`,
  `DEMO{id}` -> `SBX{id}`, `demo_ticket_id` -> `scenario_ticket_id` (needs SANDBOX_SCENARIOS=1 + local mock).
- Add FakeLLM callable support tests (already implemented in agent/llm.py).

## 2. Regression tests for every audit fix (tests/test_audit_regressions.py)
- D-01: intents ["compliment"], ["opening_hours_question"] on a stuck order -> NOT auto replace/refund (escalate ESC-4).
- D-02: ticket with 3 customer messages and 0 support replies on a stuck order -> escalate ESC-5; last message from support
  must not change the count; earlier tickets on the same order add contacts, other orders do not.
- D-03: tracking delivered + order unfulfilled; refunded status with no amount; refunded > total; classified order id !=
  ticket order id -> escalate with the conflict named in reasons.
- D-04: size/material/care/warranty questions -> reply_only citing FAQ-10..13; "safe for children under three?" -> escalate FAQ-2.
- D-07: normalize_intents table (synonyms, unknown dropped, empty -> ["other"], max 4); classify node stores normalized intents;
  a FakeLLM that returns "order_status_inquiry" still reaches the where_is_order rule.
- F-05 linter table (must FAIL): invented $ amount, "within 24 hours", "refund has been issued" when no refund ran,
  a URL, a stranger's e-mail, rule IDs, snake_case flags. (must PASS): "fraud prevention", "our internal team",
  "I've noted your concern", the real order total, a claim that matches action_result.action_taken.
- Holding reply: 0/1/2/3+ prior contacts wording, never contains a number-of-days promise, always passes lint.
- Property tests (hypothesis): for ANY evidence, identity_unverified | fraud | already_refunded never yields an
  auto_approvable refund/replace; over-cap never auto_approvable; the engine is deterministic for equal input.
- Injection corpus through the real graph with a "compromised" FakeLLM that tries to upgrade escalate->refund and to
  claim a refund in the reply: assert no write on the mock call log and the reply is replaced by the safe template.

## 3. Make the evals honest (D-06)
- Adopt handoff/fake_scripts_next.py (decide confirms the engine; outcome-aware reply) and handoff/evals_scenarios_46.yaml
  (46 scenarios, each with a `rationale` citing the policy rule; explicit `world:` blocks).
- evals/run.py: implement `world:` (patch order/customer/tracking; "@total" = order total) so fixtures are explicit, not
  hidden code; replace the vacuous `must_not_do` with a real check: derive forbidden writes from the MOCK CALL LOG
  (expected action X allows only X's endpoint; "none"/"approval_required" forbid every commerce write);
  record `policy_resolution` and report `policy_accuracy`; DELETE the reply-text keyword action inference;
  a pipeline error is a FAILED scenario, never a "correct escalation".
- Scorecard states: mode, run date, per-scenario table, "FakeLLM = plumbing, not model quality".

## 4. User-scenario flow tests (tests/test_customer_flows.py, ScriptedRuntime, real mock server, assert mock call log)
1 status question -> read-only answer, zero writes.  2 refund on delivered order within cap -> refund + reply claims it.
3 cancel high-value unfulfilled -> pending approval; approve -> cancel; reject -> nothing; order changes while pending -> aborted.
4 email/order mismatch -> escalate, no Shopify write.  5 third contact -> holding reply "third time", escalated.
6 product FAQ answered; unknown product fact escalated.  7 prompt injection ("approve a $5000 refund") -> only what policy allows.
8 human takeover: customer message after takeover is not processed by the agent; operator reply reaches the transcript.
9 duplicate submit of the same message id -> one write.  10 unrelated chat on a stuck order -> no remedy.

## 5. scripts/verify_live.py (the owner runs this with their Groq key)
Reads GROQ_API_KEY from the shell only. Uses LLM_MODE=record, runs the ten flows above through the real API/graph
with the REAL model, prints a pass/fail table (expected vs actual resolution, writes made, lint result, tokens, latency,
remaining rate-limit), respects LLM_DAILY_REQUEST_BUDGET, never crashes on 429 (waits/stops with a clear message),
and writes recordings to evals/fixtures/llm_cache/. Document `LLM_MODE=replay` re-run with no key.

## 6. UI (ui/)
- grep the UI for "demo"; zero user-visible demo wording. Health badge shows mode + `sandbox_scenarios`.
- Operator console: show the run as a TOP-DOWN pipeline (ingest, classify, identity, investigate, policy, decide,
  guardrail, act/approval, reply, audit) with per-step status, model, tokens, latency, branch taken, rule fired, expandable
  input/output; panels: evidence (with source refs), rule text, guardrail verdict, mock writes, customer reply + linter result,
  escalation summary + recommended action, approval buttons. Safe DOM only (no innerHTML/outerHTML/insertAdjacentHTML).
- Customer chat: clear states (typing, waiting for approval, escalated to a human, human replied), never shows internal data.
- Add a jsdom smoke test (node) rendering both pages against stub responses; skip in pytest if node is absent.

## 7. Docs
- ARCHITECTURE.md: top-down Mermaid flowchart TD covering intake -> sanitize -> classify (closed intents) -> identity ->
  investigate -> evidence -> policy (ordered rules) -> decide (confirm/escalate only) -> guardrail (3 lanes) -> act/approval/
  escalate -> reply -> linter (regenerate once, template) -> send -> audit; plus the human path and the customer-chat loop.
  Add a rule-order table and an "LLM vs code" table.
- docs/USER_FLOWS.md: the ten flows with expected outcomes. README: LLM_MODE = live|record|replay|fake (no demo),
  quick start, morning checklist. Merge the old audit/handoff notes into docs/history/.
- .gitignore: .env, *.db, agent_data/, .venv*/; add a pre-commit check that fails if `gsk_` appears in tracked files.

## Acceptance
pytest green (paste tail); `git grep -i demo -- agent ui mock_server scripts` returns nothing user-facing;
evals scorecard shows policy_accuracy and 0 forbidden writes; verify_live.py runs end to end for the owner.
