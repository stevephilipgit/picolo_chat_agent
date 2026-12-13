# Picolo AI Agent Reliability Audit

## Scope

This audit covers the agent pipeline, customer conversation API, deterministic policy engine, read-only investigation tools, mock integrations, customer interface and operator handoff. It does not claim production validation against real commerce or helpdesk vendors; all external service effects in this review use the persistent local mock services.

## Findings

### Confirmed failures

1. **Greeting escalated as an unknown request.** The classifier had no greeting/acknowledgement intents. When provider classification failed, `hii` became `other`, and the policy engine's final fallback escalated it.
2. **Escalation blocked later customer requests.** The conversation API returned an empty handoff response for every turn after status became `escalated`. It never let the graph classify the new turn, despite `ingest` already selecting the latest customer message and each turn using a fresh graph thread.
3. **Porch-theft handoff lacked useful investigation.** SHIP-8 correctly required a specialist, but the deterministic investigation planner did not request fulfillment or prior-contact history for theft claims. This made the handoff less evidence-based than necessary.
4. **Customer refund history could be lost.** The Pydantic customer model omitted `refund_count`, so an otherwise valid customer record silently discarded the field used by fraud policy. The field and regression test are now present.
5. **Scenario runner drifted from the runtime interface.** The eval runner supplied an obsolete constructor argument. The runner and its test now match the current `NodeServices` signature.
6. **A browser signup wait was too short for the asynchronous UI.** The journey script timed out before auth state finished rendering. Its wait now checks for a token or explicit error before asserting UI readiness.
7. **The configured secondary Groq credential was unused.** Runtime fallback retried a backup model with the primary key. It now builds a secondary client with `GROQ_API_KEY_FALLBACK` and records the selected provider without logging either key.
8. **Follow-up questions could replay a remedy.** A refund-status question was interpreted as a second refund request, and a tracking question after theft repeated the SHIP-8 handoff. Both are now read-only outcomes that preserve the existing human queue.

## Root causes

- Intent vocabulary and policy fallback were closed around transactional categories, without first-class conversational modes or a low-risk clarification outcome.
- Conversation status was treated as a terminal control flag. It represented an unresolved human queue, but was also used to suppress safe autonomous work on later turns.
- Investigation planning was a deterministic intent map with an optional bounded LLM loop. The map omitted evidence categories for porch theft; an escalation decision did not itself stop deterministic reads, but the missing plan entries did.
- Schema validation discarded unmodeled provider data without an error, which concealed a policy evidence loss.
- The test runner, its scenario fixtures and real customer flows had drifted from current production code paths.

## Risk assessment

| Area | Before | After current scoped changes |
|---|---|---|
| Greeting/thanks | Could escalate through `other` fallback | Deterministic conversational intent and reply-only path |
| Ambiguous low-risk request | Generic escalation | Short clarification prompt |
| Explicit human request | Not a distinct policy intent | Explicit escalation rule |
| Safe follow-up after escalation | Suppressed | New turn runs; unresolved queue remains escalated |
| Porch theft | SHIP-8 handoff with incomplete planned reads | SHIP-8 retained after fulfillment, tracking and history reads |
| Refund/status follow-up | Could re-enter refund/review path | Explicit refund-status intent reports verified state without another write |
| Repeat refund signal | Customer field could be dropped | `refund_count` modeled and regression-tested |
| Groq outage failover | Backup model could share primary credential | Separate fallback API key wired and live failover verified |
| Financial/irreversible decisions | Deterministic policy + guardrail | Retained as authoritative |

## Residual limitations

- Real browser validation is a focused journey, not every request listed in the redesign brief. The 40-case fake evaluation runs the real graph and persistent mock HTTP integrations, but does not replace live-model UI testing of every scenario.
- Provider outages, timeouts and post-write timeout recovery need dedicated customer-flow scenarios beyond existing unit/regression coverage.
- Evidence from the mock carrier contains tracking status/events but no independent proof-of-delivery payload. The agent must not imply that such proof was checked.
- The LLM-selected read-only investigation loop remains opt-in. Deterministic intent-specific reads run in the normal path; the loop remains bounded by tool-call and time limits when enabled.
