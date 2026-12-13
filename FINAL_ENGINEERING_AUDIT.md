# Picolo AI — Engineering audit summary

**Review date:** 2026-12-13
**Scope:** Phases 0–6, read-only investigation and roadmap. No implementation changes, test runs, live provider calls, or customer-impacting writes were made.

## Assessment

Picolo is a useful local customer-support demonstration with a real API-to-agent graph path, deterministic policy layer, approval flow, durable local run/conversation records, and an isolated mock service. It is **not production-ready for real D2C support**. Every commerce, ticket, tracking, and messaging integration in the current tree is mock-backed. Local SQLite persistence and idempotency confirm only mock-side effects, not vendor-side changes.

The storefront calls the backend agent, but existing end-to-end evidence is incomplete. The latest recorded browser journey failed at account signup before creating a support conversation. Fake-mode evaluation results measure graph plumbing and scripted outcomes, not the quality of live model decisions. The twelve requested customer cases and adversarial cases remain unscored.

## Already working in source

- FastAPI storefront/operator API and LangGraph execution pipeline.
- Code-driven evidence gathering, deterministic policy evaluation, guardrails, approval revalidation, and safe escalation paths.
- SQLite-backed local runs, approvals, conversations, mock business records, and idempotency responses.
- Mock read/write tool separation, call log, and synthetic test fixtures.
- Current source wires helpers for intent normalization, conflict detection, prior-contact counting, FAQ matching, contextual reply linting, and holding replies. Some existing audit notes incorrectly report these as unwired.

## Fake or simulated

Shopify-like orders/refunds/replacements/cancellations, carrier tracking, Gorgias-like tickets/escalations/messages, customer/order data, policies, checkout/payment, and prepared scenarios all use local synthetic data/services. Fake/replay LLM modes are also simulation/fixture modes. There is no verified vendor-side effect.

## Main blockers

1. No real vendor adapters or dedicated sandbox validation evidence.
2. Demo-grade shared-token/loopback access controls; no production authentication, authorization scopes, or tenant isolation.
3. In-process graph execution and local locks are not a distributed durable queue.
4. Scenario quality is unproven; latest browser journey fails before chat and scripted fake scores are not independent quality evidence.
5. Policy governance/versioning, multi-issue completeness, observability, and production failure recovery need defined controls before scale.

## Recommendation

Do not route real customer data or enable real financial actions. Complete the P0 identity/access and sandbox-adapter work first, then vendor-side idempotency and independent action verification. Repair the customer browser path and run an independently scored conversation/failure suite against dedicated sandboxes before any pilot. The prioritized roadmap is in `AUDIT_07_ENGINEERING_ROADMAP.md`.

## Evidence and limits

This audit inspected source and existing reports only. It did not execute code or validate credentials. Existing historical test/evaluation claims are quoted as project artifacts, not independently reproduced. Detailed reports: `AUDIT_01_EXISTING_SYSTEM.md` through `AUDIT_07_ENGINEERING_ROADMAP.md`.
