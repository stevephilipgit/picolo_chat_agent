# Audit 03 — Integration validation

**No external API calls were made.** This repository is configured around local mock services; no credentials or dedicated vendor sandbox configuration were validated. Statuses below describe source implementation, not vendor verification.

| Capability | Source path | Classification | Evidence / limit |
|---|---|---|---|
| Customer profile | `agent/tools/read.py`; mock Shopify routes | Mocked | Reads synthetic customer rows; no Shopify Admin API adapter |
| Customer history | `ReadTools.get_ticket_history`; mock Gorgias routes | Mocked | Reads synthetic tickets; investigation fetches history for selected intents only |
| Shopify orders | `ReadTools.get_order/list_orders`; mock Shopify routes | Mocked | Local order records only |
| Fulfilment | `ReadTools.get_fulfillment`; mock Shopify routes | Mocked | Synthetic fulfillment payloads |
| Tracking | `ReadTools.get_tracking`; mock carrier route | Mocked | Seeded tracking, no carrier provider |
| Policies | `ReadTools.search_policy`; local mock policy endpoint/files | Implemented locally, not externally verified | Parses policy markdown chunks; no versioned remote KB or policy governance |
| Refund | `WriteTools.issue_refund`; mock Shopify route | Mocked | Alters local order/payment-status fields; no payment provider or Shopify refund |
| Replacement | `WriteTools.create_replacement`; mock Shopify route | Mocked | Local replacement response and optional inventory mutation; no fulfillment order |
| Tickets/escalation | `WriteTools.escalate_ticket`; mock Gorgias route | Mocked | Changes local ticket status |
| Messaging | `WriteTools.send_reply`; mock Gorgias route | Mocked | Appends local support message; no customer delivery channel |
| Cancellation/address update | `WriteTools` and mock Shopify routes | Mocked | Local mutation only |

The tool client has bounded timeouts/retries and write methods require idempotency keys. The local mock maintains an idempotency table and call log. That does not establish the idempotency guarantees, retry safety, or persisted state of a future vendor API.

## Required real validation still unavailable

There is no evidence of a connected Shopify development store, ticketing sandbox, carrier test API, remote policy source, payment sandbox, or messaging sandbox. The live journey's `live_agent_health` artifact itself reports `integrations: mock-only`. Accordingly, no external resource IDs, HTTP vendor statuses, redacted vendor requests, or independently queried vendor state can be reported. All requested vendor capabilities remain **mocked**, and all vendor write operations remain **unverified**.
