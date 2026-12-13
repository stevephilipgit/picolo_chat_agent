# Agent Baseline and Reproduced Failures

Baseline date: 2026-12-13. Repository branch: `master`, starting commit `601a8ef94f312727d5eb5ee4ac434d1f47d5cc54`. The worktree was already heavily modified and contained numerous user changes; they were preserved.

## Reproduction method

`qa/handover_customer_journey.cjs` drives the actual Edge storefront against the agent API, graph, mock HTTP services, and isolated persistent SQLite snapshots. The baseline artifact is `qa_report/handover_implementation/baseline_1103/handover_customer_journey_2026-12-13T11-14-57-725Z.md` with a JSON companion. The final artifact is under `qa_report/handover_implementation/final_1103/`.

## Findings

| Failure | Reproduced evidence | Cause |
|---|---|---|
| Cancellation was answered generically | Order #1103 returned CAN-2, `reply_only`; no commerce write. The customer saw “What else can I help with?” | `reply.py` had no deterministic CAN-2 response and the configured provider failed; generic offline fallback erased the policy reason. |
| Plain replacement request was vague | Provider fallback classified it as `other`; policy selected CONV-2 and reply asked “tell me a little more” | Deterministic classifier did not recognize replacement language or name the missing decision. |
| Order list/detail looked inconsistent | Order list preferred order-level `processing`, detail preferred carrier `shipped` | One status field was selected from several lifecycle layers with no labels. |
| Startup could erase mock persistence | Mock app lifespan called `seed_database`; seeding deletes commerce, session, idempotency and write-log rows | Destructive reset was coupled to every server startup. |
| Provider availability | UI traces showed `fallback=provider_unavailable` for classifier and policy-only deterministic decisions | Local configured Groq endpoint/key combination did not yield a usable provider response during the execution window. Secret values were not logged. |

The previous status/ETA journey was also reproduced: the service reported no confirmed carrier estimate and did not invent a number. The latest #1103 journey verifies greetings, status, ETA, cancellation, and replacement clarification through the UI, with order readback and write-call audit.

## Existing behavior preserved

Verified account/order lookup, read-only tracking, delivery estimate honesty, policy enforcement, no-write clarification, idempotent helpdesk message delivery, high-risk escalation, and the bounded allowlisted read-tool investigation path remain in place. A preexisting broader UI run is recorded at `qa_report/handover_implementation/baseline_live_ui/`.

## Investigation loop configuration

The optional LLM investigation planner exists in `agent/nodes/investigate.py`. Deterministic read planning always runs first. If enabled, the planner is constrained to an allowlist of read tools, a maximum of eight calls, and a 30-second service timeout. `INVESTIGATE_LLM_LOOP=0` in the local environment intentionally disables the optional planner; it does not disable classification, decision, or reply model calls. The final UI trace still showed it disabled. Since the provider was unavailable, enabling it would not have produced a reliable live planner run.

## Baseline validation

Before fixes, the full suite reported 284 passed, 1 skipped. A first UI harness attempt failed while waiting for the guest greeting before the guest had submitted a message; the harness was corrected to wait for the visible chat form, not treated as an application failure. The subsequent baseline UI transcript is the evidence cited above.
