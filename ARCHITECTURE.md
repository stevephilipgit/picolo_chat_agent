# Picolo Agent Architecture

This document is updated with Phase 2 in progress. Current implementation includes the Phase 0 mock APIs, Phase 1 state/policy/tool contracts, the Phase 2 Anthropic/FakeLLM layer, individually tested pipeline nodes, and a compiled LangGraph with SQLite checkpointing. Approval and API routes are the next milestones.

## System overview

```mermaid
flowchart LR
    subgraph Runtime["Current runtime"]
        Caller["HTTP client / API consumer"]
        API["FastAPI mock server"]
        DB[("SQLite seed database")]
        Policies["Markdown policy files"]
        Caller --> API
        API <--> DB
        API --> Policies
    end

    subgraph Tools["Phase 1 tool layer"]
        ApiClient["HTTPX ApiClient"]
        ReadTools["ReadTools"]
        WriteTools["WriteTools"]
        ApiClient --> ReadTools
        ApiClient --> WriteTools
    end

    subgraph ModelLayer["Phase 2 model layer"]
        LLM["LLM interface"]
        Anthropic["Anthropic SDK"]
        Fake["FakeLLM for offline tests"]
        LLM --> Anthropic
        LLM --> Fake
    end

    ReadTools -->|"GET"| API
    WriteTools -->|"POST + idempotency key"| API

    subgraph Pipeline["LangGraph pipeline"]
        Ticket["Ticket raw + normalized"] --> Classification["Classification"]
        Classification --> Identity["Identity verification"]
        Identity --> Evidence["Read-only investigation"]
        Evidence --> Identity2["Identity recheck"]
        Identity2 --> Policy["Deterministic policy engine"]
        Policy --> Decision["Decision + guardrail"]
        Decision --> Gate["Action gate"]
        Gate --> Action["Write action"]
        Gate --> Reply["Reply"]
        Identity --> Evidence["Read-only investigation"]
        Evidence --> Identity2["Identity recheck"]
        Identity2 --> Policy
        Ticket -.-> Audit["Audit entries + errors"]
        Classification -.-> Audit
        Evidence -.-> Audit
        Policy -.-> Audit
        Gate -.-> Audit
    end

    Checkpoint[("SQLite LangGraph checkpoint")]
    Pipeline -. "thread_id = ticket_id" .-> Checkpoint

    ReadTools -. "read calls" .-> Evidence
    LLM -. "classify" .-> Classification
    LLM -. "decide and draft" .-> Decision
    LLM -. "tool selection" .-> Evidence
    Policy -->|"PolicyResult"| Decision
    Action -->|"ActionResult"| Gate
```

The graph is compiled and invoked with thread_id equal to ticket_id. Each node failure routes to failure_escalate, records an error and audit entry, and ends without writing. Identity is checked once before investigation and rechecked against fetched order evidence afterward.

## Components

| Component | Responsibility | Main files |
|---|---|---|
| Mock API | Shopify-like, carrier-like, and Gorgias-like endpoints; seeds SQLite at startup | mock_server/main.py, mock_server/routers/, mock_server/db.py, mock_server/seed.py |
| Policy documents | Human-readable numbered rules served by the mock API and parsed by read tools | mock_server/data/policies/*.md |
| State contract | JSON-serializable Pydantic state for the future pipeline | agent/state.py |
| Policy engine | Pure deterministic evidence evaluation; safety checks precede request resolution | agent/policy_engine.py, agent/policy_config.py |
| Read tools | Typed read-only HTTP access to customers, orders, tracking, tickets, and policy rules | agent/tools/read.py |
| Write tools | Typed HTTP operations for refunds, replacements, cancellation, escalation, and replies | agent/tools/write.py |
| HTTP transport | Shared HTTPX client, timeout, retry/backoff behavior, and typed API errors | agent/tools/client.py |
| LLM adapter | Anthropic structured tool outputs, model configuration, usage/latency records, and scripted FakeLLM | agent/llm.py, .env.example |
| Pipeline nodes | Ticket normalization, classification, identity checks, read-only investigation, policy evaluation, decision, guardrail, write, reply, and audit nodes | agent/nodes/ |
| Graph runtime | Compiles the node graph and persists per-ticket execution state using SqliteSaver | agent/graph.py |

## AgentState field ownership

Future pipeline nodes should mutate only their assigned fields. Audit entries and errors may be appended by any node.

| State fields | Owning future node |
|---|---|
| ticket | Ticket normalization |
| classification | Classification |
| identity | Identity verification |
| evidence | Evidence collection |
| policy_result | Policy evaluation |
| decision, guardrail | Decision / action gate |
| action_result | Action execution |
| reply | Reply generation |
| audit, errors | Append-only records from any node |

AgentState includes schema_version. Nested models serialize through Pydantic JSON serialization and are suitable for checkpoint storage.

## Policy evaluation order

The engine receives PolicyEvidence, Classification, and an explicit now value. It evaluates in this order:

1. Identity mismatch or missing verification.
2. Fraud signal: at least 3 prior refunds.
3. Already-refunded order: reply only unless 2 or more prior same-issue contacts or a known refunded-amount mismatch requires escalation.
4. Repeat contact: at least 2 prior contacts on the same issue.
5. Missing or conflicting required evidence.
6. Shipment, fulfillment, item issue, return, and refund rules.
7. Escalate if no rule safely resolves the request.

The policy thresholds are centralized in agent/policy_config.py. Money is stored/evaluated in integer cents; the Shopify-like API uses decimal strings and Pydantic schemas use Decimal.

## Tool and safety boundaries

- ReadTools imports only the HTTP client, state/read schemas, and never imports agent.tools.write.
- WriteTools is kept in a separate module. Future investigation modules must not import it; only an action gate should call write methods.
- Every write method requires a nonblank idempotency key. The mock refund endpoint persists idempotency responses; other mock write endpoints currently accept the key through the wrapper but do not implement server-side deduplication.
- ApiClient retries timeouts, transport errors, and HTTP 5xx responses with exponential backoff. HTTP 4xx responses become typed request errors, with 404 mapped to ApiNotFound.
- The policy engine has no network, LLM, or persistence dependencies and is safe to call repeatedly with the same inputs.

## Architecture document maintenance

When a change adds or removes a component, changes a dependency, changes state ownership, or alters request/action flow, update this file and its Mermaid diagram in the same change.
