# Audit 01 — Existing system

**Scope:** read-only review of the current `picolov3` source and existing QA artifacts. No implementation was changed and no tests or live APIs were run for this audit. The existing working tree was already modified when reviewed.

## Architecture and execution path

The repository is a local demo: a FastAPI customer/operator API (`agent/api.py`), a LangGraph runtime (`agent/graph.py`, `agent/nodes/`), a separate mock commerce/helpdesk service (`mock_server/`), SQLite persistence, and vanilla-JavaScript pages in `ui/`.

Customer storefront messages go through `/conversations` and `/conversations/{id}/messages`; the API stores the conversation and invokes the graph for eligible messages. The graph runs ingest → classify → initial identity check → investigate → identity check → deterministic policy → LLM-constrained decision → guardrail → action/approval/escalation → reply/lint/delivery → audit. The workbench's direct ticket flow is a separate operator-facing route. The storefront is not a static chatbot shortcut: its JS calls the agent API. Prepared scenario selection is gated by `SANDBOX_SCENARIOS=1` and a loopback mock host.

Read tools call the mock HTTP API for customer/order/product/fulfillment/tracking/ticket/policy data. Write tools call mock endpoints for refunds, replacements, cancellation, address updates, escalation, and replies. The mock persists synthetic records and idempotency responses in `data/picolo.db`; this is genuine persistence inside the mock, not a vendor-side business operation.

The agent uses SQLite for checkpoints, approvals, conversations, and durable run state. It has ticket/conversation locks in the API process and durable run reservations. Approval routes revalidate evidence and policy before writes. Node-level audit entries capture summaries, errors, branches, rules, latency, and model usage. LLM options include fake, replay, record, and provider-backed live modes; live model use does not make business integrations live.

Identity uses ticket/account context and retrieved customer/order evidence. Customer web sessions and conversation capabilities are opaque and stored hashed in the local mock/agent data stores. The operator controls are local shared-token gates, not production identity, RBAC, or tenant isolation.

## Verified strengths in source

- The storefront submits customer messages to the backend API.
- Investigation is code-driven by default and bounded by time and read-call limits.
- Policy decisions are deterministic; the model is constrained to policy outcome/escalation.
- Read and write adapters are separated; only the action path performs business writes.
- Mock writes require idempotency keys and update mock records transactionally.
- Approval, invalidation, rejection, audit, and run persistence exist.
- Current `nodes/policy.py` calls prior-contact counting, evidence-conflict detection, and FAQ matching; `nodes/classify.py` normalizes intents; `nodes/reply.py` uses the holding reply and contextual linter. Older reports saying these are unwired do not match current source.
- `api.py` health response explicitly reports `integrations: mock-only`; README and architecture docs likewise disclose the demo boundary.

## Gaps and technical debt

- No actual Shopify, carrier, Gorgias, payment, or messaging vendor adapter is present. No live write verification is possible from this code.
- Several authorization controls are demo-only shared secrets and loopback conveniences; they do not provide production user identity, authorization scopes, tenant isolation, or CSRF protection.
- Processing is in-process; SQLite plus locks is not a durable distributed work queue. Process-local locks do not coordinate independent workers.
- The seeded store, policies, customers, products, and ticket histories are synthetic. Customer profile/history retrieval is conditional on intents and available IDs.
- Investigation uses sequential HTTP calls, bounded by a call count; scenarios requiring more evidence may exhaust the budget.
- No proven multi-brand boundary, provider-side idempotency, real integration retry semantics, production tracing/metrics, or operator takeover workflow with enterprise authorization.
- Existing docs conflict in age/status: `AUDIT_FINDINGS.md` and `qa_report/QA_REPORT.md` contain claims contradicted by current source. `CONSOLIDATION_NOTES.md` records some stale discrepancy text too.

## Evidence limits

This is source inspection, not a fresh execution. Existing README records 40 fake-mode scenarios and earlier suite results; those are historical project claims, not independently rerun results. The latest dated browser journey artifact reports failure at account signup and never reaches support chat. No real customer scenario, vendor API operation, provider-backed run, or persisted external side effect was independently verified in this review.
