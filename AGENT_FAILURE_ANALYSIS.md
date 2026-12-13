# Agent Failure Analysis

## Failure 1: `hii` became a handoff

**Observed:** classifier produced `other` on provider failure, then the final policy fallback selected escalation with no safe rule.
**Cause:** no conversational vocabulary or conversational graph path; the fallback treated an unknown as a human case.
**Correction:** exact greeting/acknowledgement patterns are deterministic, route directly to the policy reply-only outcome, and bypass identity and investigation. Ambiguous low-risk requests receive a short clarification.
**Guard:** request matching is full-message for greetings, so `hi, refund my order` is not swallowed as a greeting.

## Failure 2: no useful action after escalation

**Observed:** every turn in an escalated conversation returned no agent response.
**Cause:** the API conflated an open human queue with a closed customer conversation.
**Correction:** new turns are ingested and evaluated on fresh graph threads, except in `human_owned` or `pending` states. A read-only follow-up can return an answer while `status=escalated` and the previous handoff summary remain available to operators.
**Guard:** status changes and writes still pass through deterministic policy, guardrails and idempotent adapters; the customer cannot bypass a pending approval.

## Failure 3: porch-theft handoff stopped before gathering all useful evidence

**Observed:** SHIP-8 correctly required a specialist, but the deterministic plan read carrier tracking without fulfillment or prior-contact history.
**Cause:** planner intent-to-tool mapping omitted those evidence classes; the policy result was treated as if it ended investigation.
**Correction:** theft and delivered-not-received intents now request fulfillment and customer ticket history in addition to tracking before policy selection. SHIP-8 is retained.
**Limit:** the mock carrier returns only status and events; it does not expose proof-of-delivery details. The reply and operator trace must not claim those details were verified.

## Failure 4: refund history disappeared during schema validation

**Observed:** mock customer data had three refunds but policy evidence saw the default zero.
**Cause:** `Customer` omitted the `refund_count` field and Pydantic discarded it.
**Correction:** model the field and assert it through `ReadTools.get_customer` and the fraud scenario.

## Failure 5: validation tooling drift

**Observed:** eval runner passed an obsolete service constructor argument; one scenario expected escalation with incomplete or irrelevant evidence; browser signup timed out before auth rendering completed.
**Correction:** align the runner signature, correct scenario data/expectations against deterministic policy, and wait for actual signup success or error.
**Caution:** the eval fixture changes are documented and not presented as production-path tests.

## Failure 6: read-only follow-ups reused the original remedy

**Observed:** after a successful refund, “Can you confirm whether the refund has been processed?” was classified as `refund` and escalated on REF-3. A status question after a porch-theft handoff repeated SHIP-8 instead of returning the latest carrier status.
**Cause:** status wording was not represented as its own information-retrieval intent, and shipment policy treated every later shipping question as a continuation of the theft remedy.
**Correction:** add `refund_status` / REF-9 and allow read-only delivery-status answers while preserving the unresolved SHIP-8 queue. No second refund is issued.

## Failure 7: configured fallback credential was ignored

**Observed:** model fallback reused the primary Groq credential for its backup model.
**Cause:** `build_llm` constructed both clients from `GROQ_API_KEY`.
**Correction:** wire `GROQ_API_KEY_FALLBACK` to a distinct secondary client and label its successful calls in audit telemetry. Unit coverage simulates a primary timeout; a live isolated check confirmed an actual response from the fallback account.

## Remaining failure risks

- LLM/provider failure after a multi-turn session needs browser-level coverage for all read-only and action intents.
- A timeout after an external write may leave the customer uncertain even if the idempotent request succeeded; test retry behavior against persisted mock state.
- Novel intents can still be mapped to `other` and need clarification. The optional bounded investigation loop is available but remains disabled by default.
- All vendor contracts and production credentials remain untested in this mock-only environment.
