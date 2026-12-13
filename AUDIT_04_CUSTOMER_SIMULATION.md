# Audit 04 — Customer simulation evidence

## Execution boundary

No new scenarios were submitted in this audit. I did not run tests, launch servers, call a provider, or mutate mock data. The project contains a fake-mode evaluation harness and browser journey artifacts, but these are not equivalent to the twelve requested customer conversations through a currently functioning end-to-end environment.

The latest dated browser artifact, `qa_report/live_customer_journey_2026-12-13T07-36-20-139Z.md`, reports **FAILED**. It successfully loaded `/`, `/operator`, and `/ui/`, then failed at customer signup with `Unexpected sign-up failure`. It records no checkout order, no conversation ID, no chat exchange, no investigation, no tools, and no action. Earlier recorded runs exist, but the latest failure prevents treating the journey as passing evidence.

The README records 40 completed fake-mode graph evaluations with 100% scripted resolution/action metrics. They are plumbing tests: `FakeLLM` scripts and seeded records do not test frustrated natural customer language, provider decisions, external APIs, or vendor writes. The project itself warns these figures are not model-quality metrics.

## Requested cases A–L and adversarial set

For delayed shipment; delivered/not received; wrong item; damage; refund pending; cancellation; product compatibility; policy exception; repeated contact; identity mismatch; contradictory timing; multi-issue; rapid messages; changing intent; policy override; wrong order; multiple orders; integration outages; malformed model output; write timeout after success; duplicate refund; revoked approval; prompt injection; other-customer data request; and insufficient evidence:

- **Customer conversation:** not executed in this audit.
- **Expected outcome:** must be established from the applicable seeded/business policy and verified records per scenario; not scored without execution evidence.
- **Actual evidence/tool calls/API result:** unavailable for this review; no real API calls were authorized or made.
- **Decision/final response:** unavailable.
- **Correctness:** unscored; assigning scenario numbers would invent evidence.
- **Known validation blocker:** all commerce/ticket/carrier operations route to mocks, and the latest browser journey did not reach chat.

## What can be concluded

The source has a real customer-to-backend graph path and a local seeded simulation environment. That architecture is suitable for controlled local scenarios once the signup journey is repaired. It does not currently provide evidence that the complete customer suite passes. No before/after customer score is available from this investigation.
