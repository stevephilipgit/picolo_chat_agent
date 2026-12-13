# Audit 02 — Demo and live paths

## Current execution modes

`agent/llm.py` exposes fake, demo, replay, record, and live model construction. These describe model-response sourcing; they do not select vendor integrations. The app's commerce/helpdesk/carrier URLs point at the local mock API (`MOCK_API_BASE_URL`, default loopback), and `/health` labels integrations `mock-only`.

The customer storefront calls the agent API for catalog, checkout, account, conversation, message, status, and workspace operations. It does not fabricate an agent response directly in browser code. The agent API then invokes the graph. Prepared customer scenarios are explicitly gated by `SANDBOX_SCENARIOS=1` and a local mock hostname. Synthetic checkout, seeded scenarios, local order simulator, and mock persistence are intentional demo fixtures.

## Identified demo behavior and impact

| Location | Behavior | Impact / classification |
|---|---|---|
| `mock_server/seed.py`, `mock_server/data/` | Synthetic customers, tickets, orders, tracking, products, and policy documents | Test/demo business records; no production customer truth |
| `mock_server/routers/shopify.py` | Checkout, refund, replacement, cancellation, address updates mutate local SQLite | Successful writes are real within mock DB only; cannot be represented as Shopify/payment effects |
| `mock_server/routers/carrier.py` | Returns seeded tracking | No carrier lookup |
| `mock_server/routers/gorgias.py` | Stores tickets, escalation, and messages locally | No actual ticket status change or customer message delivery |
| `agent/api.py` `/checkout` | Creates synthetic mock order behind local account session | Demo checkout; no payment captured |
| `agent/api.py` prepared scenario routes | Seeded journey selection with sandbox guard | Demo convenience guarded to local mock |
| `agent/llm.py` fake/replay | Scripted or fixture model answers | Evaluation/plumbing, not live model-quality evidence |
| `scripts/live_smoke.py` | Script name says live, but it reads mock ticket data and prints mock write log | Live provider smoke only; business integrations remain mock |
| `qa/live_customer_journey.cjs` | Browser automation against local storefront/operator/workbench | Uses demo services; not a live-vendor test |

No current evidence was found that the customer-facing chat directly returns canned browser-side answers. The latest browser report dated 2026-12-13 fails during signup (`Unexpected sign-up failure`) and records no customer conversation, so it cannot establish an end-to-end agent journey.

## Safety assessment

The application clearly distinguishes local mock integration state in health/docs. The mock may return successful action results after writing its own database; that is valid mock behavior but is not external integration confirmation. Any operational report/UI copy that calls such an operation “refund issued” or “message sent” must be understood as mock-only while this adapter is configured.

Configuration risk: the API and graph read environment settings through separate paths, and development launchers supply local defaults. Before any future vendor adapter is connected, mode selection and integration selection should be explicit, validated at startup, and displayed together. Missing live integration configuration should fail closed rather than route to mock success.

## Conclusion

Demo paths are present and generally identifiable. They are useful for repeatable local evaluation. No actual live business integration path exists in the reviewed tree, so the requirement that live execution cannot silently report mock success is met only by the current explicit mock-only product boundary—not by a live/mock routing architecture. No code changes were made.
