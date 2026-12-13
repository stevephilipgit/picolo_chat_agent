# Picolo Agent Architecture

## Top-down request and action flow

```mermaid
flowchart TD
    Browser[Browser] --> Storefront[Vanilla JS storefront + chat at /]
    Browser --> OperatorUI[Protected support console at /operator]
    Browser --> Workbench[Engineering workbench at /ui]
    Storefront -->|catalog, conversation, workspace APIs| AgentAPI[Agent FastAPI :8081]
    Storefront -->|mock checkout with idempotency key| AgentAPI
    OperatorUI -->|operator-token protected inbox, trace, approvals| AgentAPI
    AgentAPI -->|bounded request in threadpool| Runtime[GraphRuntime]
    AgentAPI --> CustomerStore[(agent_data/agent.db conversations + messages)]
    AgentAPI -->|create synthetic order| Mock

    Runtime --> Ingest[ingest: normalize and validate ticket]
    Ingest --> Classify[classify: LLM intent and order]
    Classify --> Identity0[identity check before reads]
    Identity0 --> Investigate[investigate: code-driven read tools and policy docs]
    Investigate --> Identity1[identity check with fetched order]
    Identity1 --> Policy[deterministic policy engine]
    Policy --> Decide[decide: constrained to policy outcome or escalation]
    Decide --> Guardrail[guardrail: identity, amount, policy risk, approval]

    Guardrail -->|safe automatic action| Act[act through write tools]
    Guardrail -->|escalate| Escalate[escalate ticket with summary and recommendation]
    Escalate --> HumanQueue[operator escalation queue polled every 5 seconds]
    HumanQueue --> Takeover[operator takes conversation ownership]
    Takeover --> HumanOwned[human_owned: queue customer messages]
    HumanOwned --> HumanReply[operator writes reply in transcript]
    HumanReply -->|idempotent mock Gorgias write| Mock
    Guardrail -->|approval required| Pause[pause graph and save checkpoint]
    Pause --> ApprovalAPI[approve or reject through Agent API]
    ApprovalAPI -->|approve| Revalidate[refetch evidence and rerun policy + guardrail]
    ApprovalAPI -->|reject| Rejected[record rejection]
    Revalidate -->|still permitted| Act
    Revalidate -->|evidence changed or no longer permitted| Invalidated[stop write and record invalidation]

    Act --> Reply[reply draft]
    Escalate --> Reply
    Rejected --> Reply
    Invalidated --> Reply
    Reply --> Lint[lint reply]
    Lint -->|fails once| Regenerate[regenerate once]
    Regenerate --> Lint
    Lint -->|still fails| Template[safe holding template]
    Lint -->|passes| Deliver[send reply to mock Gorgias]
    Template --> Deliver
    Deliver --> Audit

    Investigate -->|read-only HTTP| Mock[Mock integrations :8000]
    Act -->|write HTTP + idempotency key| Mock
    Escalate -->|write HTTP + idempotency key| Mock
    Deliver -->|write HTTP + idempotency key| Mock
    Mock --> MockDB[(data/picolo.db)]
    MockDB --> Catalog[Seeded product catalogue + order line items]
    Mock --> CallLog[GET /_calls and reset]
    Runtime --> Checkpoint[(Agent checkpoint SQLite)]
    Pause --> ApprovalDB[(agent_data/agent.db ApprovalStore)]
    AgentAPI --> RunStore[(agent_data/agent.db durable ticket run status)]
    CustomerStore --> SessionToken[Hashed conversation capability tokens]

    LLMRouter[LLM mode router: demo / fake / replay / record / live] -.-> Classify
    LLMRouter -.-> Decide
    LLMRouter -.-> Reply
    LLMRouter -.-> Regenerate
    LLMRouter --> DailyBudget[Daily request budget and rate headers]
    DailyBudget --> Cache[(raw role + request-hash JSON fixtures)]
    LLMRouter --> Groq[Groq OpenAI-compatible API in live or record mode]
```

The storefront, support console, and engineering workbench are route-specific
pages served from the single `ui/` source tree by the agent API on port 8081:
`/` for customers, `/operator` for conversation operations, and `/ui/` for
direct ticket runs and graph diagnostics. Shared page navigation connects all
three modules inside one local application and API process.
The operator page polls the conversation inbox every five seconds. Escalated
conversations can be claimed as `human_owned`; further customer messages stay
in the same transcript and do not restart the agent graph. The named owner can
send an idempotent reply through mock Gorgias. The storefront polls the
transcript while a conversation is pending, escalated, or human-owned.
The storefront can read the seeded catalogue and create a conversation after
verifying a demo scenario or an email/order pair. Its cart can create a
synthetic mock order using catalog prices and an idempotency key; payment is
simulated and no card data is collected. The post-checkout support link starts
a verified conversation for that new order. A random conversation
capability is returned once and only its SHA-256 hash is stored. Messages,
conversation status, linked mock ticket, and latest safe action summary are
durable in the agent's SQLite database. Customer routes return only their
conversation and verified workspace; internal trace and call-log routes
require the operator token. Approval mutations additionally require the
approval token and a named approver.

Graph read/write tools still call the separate mock service on port 8000. The
mock owns `data/picolo.db`, including seeded customers, products, orders,
tickets, line items, idempotency responses, and the write-call log.

Cancellation writes set a canonical `cancelled` state and append an order
status-history event. Reads normalize legacy records with `cancelled=true`
even when old fulfillment or carrier fields still say `shipped`; storefront
and agent customer views prioritize cancellation. The operator status API
rejects attempts to move a cancelled order back into fulfillment. Refunds for
cancelled orders are separately evaluated against payment state and policy;
escalation never implies that a refund was submitted.

The API also persists per-ticket run status and responses in the agent SQLite
database. A per-ticket async lock prevents concurrent duplicate runs in one
API process, and a SQLite primary-key reservation arbitrates duplicate starts
across processes. These demo controls are not a distributed job queue. The
prepared `demo` LLM mode is restricted to ticket IDs 5901, 5902, and 5903 and
uses deterministic scripts without network calls. The protected operator
console exposes the demo reset route, which restores mock seed data and clears
demo conversation, graph, approval, run, and call-log state. Reset is rejected
while conversation processing or demo approvals are active.

## Pipeline and policy order

The graph normalizes the ticket, classifies it, checks identity, gathers
read-only order/customer/tracking/ticket/policy evidence, and checks identity
again. Code selects which read tools and policy documents to fetch;
`INVESTIGATE_LLM_LOOP=0` is the default. The deterministic policy engine
applies identity and fraud checks, prior refund/contact checks, missing or
conflicting evidence checks, and then shipment, fulfillment, exchange,
subscription, promotion, payment, product FAQ, loyalty, return, and refund
rules. Rule thresholds live in `agent/policy_config.py`; numbered IDs are
cross-checked against the Markdown policy files.

The decision model can keep the policy result or escalate. The guardrail
checks identity, policy risk, amount caps, and whether the policy permits
an automatic action. Approval resumes re-fetch evidence and revalidate policy
before any write. Every graph node adds an audit record with summaries,
latency, model/usage where applicable, branch, rule IDs, and errors.

## Model modes

- `fake`: deterministic scripts for tests and the 40-scenario plumbing eval.
- `demo`: scripted responses for the three prepared storefront journeys; no
  provider calls.
- `replay`: run the real graph using stored raw responses; cache misses fail
  loudly in evals/tests and fail safely in the API.
- `record`: call the configured provider and persist raw response, usage, and
  model under a normalized role/request hash. It consumes provider quota.
- `live`: provider calls use MAIN, then BACKUP, then replay; if all fail the
  graph escalates with a holding reply. Rate-limit headers and the daily
  request budget constrain calls.

Groq model defaults are configured in `.env.example`. Raw fixtures store no
request body or API key. Per-node token limits and provider-reported usage are
recorded in the trace. FakeLLM reports zero provider tokens and is plumbing
only, not a quality measure.

## Components and persistence

| Component | Responsibility | Main files |
|---|---|---|
| Agent API and UI | Request validation, graph execution, traces, approvals, scorecard, static UI | `agent/api.py`, `ui/` |
| Mock integrations | Shopify-like, carrier-like, Gorgias-like APIs and policy retrieval | `mock_server/routers/`, `mock_server/data/policies/` |
| Mock data and call log | Seed records, idempotency, every mock write | `mock_server/db.py`, `mock_server/seed.py` |
| LLM layer | Fake, replay, record, live providers, routing, budgets, usage | `agent/llm.py`, `agent/llm_cache.py` |
| Policy engine | Pure deterministic resolution and safety rules | `agent/policy_engine.py`, `agent/policy_config.py` |
| Read/write tools | Typed HTTP clients; only the action node imports write tools | `agent/tools/read.py`, `agent/tools/write.py` |
| Graph runtime | LangGraph orchestration and per-ticket checkpointing | `agent/graph.py` |
| Approval store | Pending decisions and terminal approval status in agent-owned SQLite | `agent/approvals.py` |
| Evaluation harness | FakeLLM scenarios, isolated mock resets, measured call-log metrics | `evals/run.py`, `evals/scenarios.yaml` |

## Boundaries and production limitations

- Shopify, Gorgias, and carrier adapters are mock-only. No real vendor system
  is contacted by this graph.
- Operator inspection routes use a shared local operator token; approvals and
  reset require an additional approval token and actor label. Customer
  conversation access uses opaque per-conversation capabilities. These
  controls are not production identity, RBAC, tenant authorization, or CSRF
  protections; keep the app loopback-only.
- Checkout is simulated; catalogue, accounts, and orders are synthetic. Demo
  account passwords are scrypt-hashed and session tokens are opaque, hashed
  at rest, and expiring. This is not production identity or account security.
- Agent order-status simulation writes the commerce order, tracking snapshot,
  and status history together. It does not connect to a real warehouse or
  carrier.
- Reply lint runs before delivery, regenerates once, then falls back to a
  safe template. The mock call log supports audit and unauthorized-write evals.
- Production use requires authenticated API access, a durable queue and worker
  service, monitoring, and real vendor adapters with provider-side idempotency
  and retry handling.
