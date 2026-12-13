# Agent Architecture Proposal

## Operating model

Retain the current LangGraph pipeline, deterministic policy engine, typed evidence bundle, read/write tool separation, guardrail and idempotent action verification. Add explicit conversational handling and allow a conversation with an open human handoff to continue processing safe customer turns.

```text
ingest latest customer turn
        |
classify current task and conversational mode
        |                         |
greeting / thanks                actionable request
        |                         |
reply-only policy          identity + bounded investigation
                                  |
                           deterministic policy
                                  |
                     reply / approved action / clarify / handoff
```

The customer-facing conversation status and the current turn outcome are separate concepts. An unresolved escalation remains in the human queue while a later read-only request may be answered. Human takeover remains the terminal state for autonomous replies; pending approvals remain non-executable from the customer channel.

## Component decisions

| Component | Decision | Reason |
|---|---|---|
| LangGraph orchestration | Retain | The existing graph provides auditable, checkpointed node execution and fresh per-turn threads. |
| Intent vocabulary | Extend | Add greeting, acknowledgement and explicit human request; preserve normalization and multi-intent cap. |
| Ingest | Retain | It already selects the latest customer message rather than replaying prior intent. |
| Investigation planner | Extend | Keep deterministic reads and add fulfillment/history reads for delivery disputes and porch theft. |
| Optional investigation LLM loop | Retain as bounded opt-in | It can request only allowlisted read tools and has call/time limits; enabling it globally would add latency and provider dependence without being necessary for the observed theft evidence. |
| Policy engine | Extend | Add conversational reply-only handling, explicit human escalation and clarification for low-risk unknowns. Keep commerce decisions deterministic. |
| Guardrail / action adapter | Retain | The LLM cannot authorize restricted writes; existing preconditions, idempotency and result verification remain authoritative. |
| Groq provider setup | Extend | `GROQ_API_KEY_FALLBACK` creates a separate secondary client; the chain tries it after the primary fails. Per-node telemetry labels the successful provider without exposing credentials. |
| Conversation API | Modify | Permit new turns after escalation while preserving the unresolved queue and prior handoff context. Human-owned and pending behavior remains restricted. |
| Reply generator | Extend | Give greetings/acknowledgements and clarification short, direct replies; handoff responses remain evidence-bound. |
| Schemas | Extend | Model refund count to prevent silent evidence loss. |

## State and evidence lifecycle

Each customer turn is classified independently. Only explicit, bounded status rechecks may inherit the immediately preceding status intent. Other prior tasks are not replayed. Investigation produces structured evidence and audited tool names. Policy consumes that evidence and remains the sole authority for autonomous actions. Action outcomes are read from actual adapter responses, not inferred from generated text.

Read-only refund-status inquiries use the verified financial state and cannot trigger a new refund. A tracking lookup during an open theft handoff may return confirmed status while the original SHIP-8 case remains in the specialist queue.

When a turn follows an unresolved escalation, its run summary records the follow-up outcome and retains the previous escalation summary under `open_escalation`. The conversation status stays `escalated` unless an operator takes ownership. This preserves both safe customer continuity and the human queue.

## Trade-offs and next improvements

- Deterministic planning is predictable and cheaper, but may miss evidence for a novel intent. The optional bounded read-only loop is the extension point; before turning it on by default, measure added tool calls, latency, provider outage behavior and evidence quality.
- A clarification response avoids needless escalation but must not mask high-risk signals. Explicit human requests and existing mandatory policy cases remain escalations.
- Add an explicit evidence-completeness object in a later increment if operators need machine-readable proof-of-delivery gaps, stale timestamps and conflicting source provenance across more integrations.
- Add targeted fault-injection tests for read timeouts, model outages, write timeouts after successful persistence, and duplicate retries. Do not allow retries to repeat irreversible writes without the same idempotency key.
