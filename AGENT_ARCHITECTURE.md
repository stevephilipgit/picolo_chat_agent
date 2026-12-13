# Agent Architecture and Reliability Changes

## Current execution path

Customer UI → conversation API → persistent helpdesk ticket/messages → graph nodes (ingest, classify, identity, investigate, policy, decide, guardrail, act, reply, audit) → actual HTTP read/write tools → isolated persistent mock services. The deterministic policy engine and guardrails remain authoritative over model suggestions.

## Reliability behavior added in this handover

- Deterministic classification recognizes replacement language when the model provider is unavailable and carries forward a prior damaged/wrong-item reason from the same ticket history.
- An otherwise plain replacement request receives CONV-3 and asks the smallest useful reason question before a write.
- A damage/wrong-item report without a selected remedy receives DAM-7; repeated replacement preference after submission is read-only under DAM-8.
- A fulfilled cancellation gets a deterministic CAN-2 explanation with a post-delivery return next step; it explicitly states no order change occurred.
- Order-list status labels distinguish order lifecycle, fulfilment, and carrier tracking instead of conflating them.
- Mock-server startup initializes and seeds only an empty store. Intentional reset remains available through the explicit reset endpoint.
- The existing investigation loop stays deterministic by default; its optional planner remains read-only, allowlisted, bounded to eight calls and 30 seconds.

## Context and policy ownership

Conversation messages and verified identity are persisted in the existing conversation/helpdesk stores. Each customer turn is classified and its order evidence is re-read before policy/action. Current implementation does not introduce a separate multi-task context table; prior damage/wrong-item preference continuity is derived from persisted ticket messages for deterministic provider-outage fallback. High-risk work must continue to revalidate evidence.

## State/action safety

CAN-2 and CONV-3 are `reply_only` outcomes. They create support messages only; no cancellation or replacement request is executed. The UI E2E report captures order before/after snapshots and mock write-call deltas. Mock services are synthetic and local, not Shopify/carrier/payment vendor integrations.

The DAM-7/DAM-8 UI transcript verifies no replacement call on the issue report, one call after the customer chooses, and no call on the repeated preference. The synthetic idempotency response was read back from SQLite.
