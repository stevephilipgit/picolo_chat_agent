# Audit findings (Dec 13) - what was wrong, what is fixed in this zip

| ID | Sev | Finding | Status |
|---|---|---|---|
| D-01 | CRITICAL | Any ticket on an order with stuck tracking auto-approved a replacement, whatever the customer asked (a compliment, an opening-hours question). `_shipment()` ignored intents. | FIXED: shipment rules need a shipment intent (`policy_config.SHIPMENT_INTENT_*`, `has_shipment_intent`). |
| D-02 | HIGH | "Repeat contact" counted *support replies* in `messages[:-1]`. A customer who wrote 3 times and was never answered (the brief's exact case) counted as 0 contacts; also off by one when the last message was not the customer's. | FIXED: `evidence_rules.count_prior_contacts` counts customer contacts (+ earlier tickets on the same order). |
| D-03 | HIGH | `PolicyEvidence.conflicts` was never populated, so the "conflicting evidence" rule was dead code. | FIXED: `evidence_rules.detect_conflicts` (tracking vs fulfillment, refund amount vs total, order-id mismatch). |
| D-04 | HIGH | `product_faq_supported` was true whenever the FAQ file loaded, so every product question was "answered from the FAQ" with no facts behind it (invites invented product claims). | FIXED: FAQ facts FAQ-10..13 with keywords + `match_faq`; unknown facts escalate (FAQ-2). |
| D-05 | MED | Escalations used one generic sentence. The brief's sample ticket needs an empathetic reply acknowledging earlier contacts. | FIXED: `nodes/holding_reply.build_holding_reply` (no promises, no timelines). |
| D-06 | HIGH | FakeLLM eval scorecard was circular: the scripted `decide` returned the scenario's *expected* resolution, so a wrong engine still scored 100%. 8/40 scenarios disagreed with the pure engine. `must_not_do` checks were vacuous (searched audit text for strings like `do_not_issue_refund`). Harness silently mutated seed data to fit answers. | OPEN: see handoff/ and task 3 in HANDOFF_PROMPT.md |
| D-07 | HIGH | The classifier prompt never listed the intent labels the engine/investigation understand. A real model invents labels ("order_status_inquiry") and almost everything falls through to ESC-4. Scripts had hidden this. | FIXED: `agent/intents.py` closed vocabulary + synonym normalizer + prompt. |
| F-05 | HIGH | Reply linter only blocked leaked internals. It passed invented amounts, timeline promises, links, other people's e-mails, and claims of actions that never ran. | FIXED: `nodes/linter.lint_reply` with `LintContext` (v1 API kept). |
| F-08 | HIGH | Demo mode: scripted `_demo_llm`/`_generic_demo_llm` produced canned replies and special-cased tickets 5901-5903. | FIXED: removed. Prepared scenarios remain only behind `SANDBOX_SCENARIOS=1` (local mock only) and are processed by the real agent. |
| F-09 | MED | `LLM_MODE` default differed between api (`replay`) and graph (`live`). | FIXED: both default to `live`. |
| S-01 | HIGH | The uploaded zip contained `.env` with a Groq key. | ACTION: rotate the key; never zip `.env`. |

Known design risks left as-is (decide with the business owner): SHIP-2 replaces without confirming the address; REF rules refund a delivered order without return; LLM `confidence` is self-reported and weakly meaningful.

## Dec 13 design-risk follow-up

In `picolov3`, SHIP-2 now requires an explicit replacement request and a clear customer affirmation after a support address-confirmation prompt; address confirmation is included in approval revalidation. REF-8 blocks delivered-order refunds until Shopify evidence says the return was received; unknown receipt escalates. LLM confidence is retained for diagnostics only and no longer gates writes. The automatic demo refund seed now records return receipt. Regression suite: 227 passed, 1 skipped.
