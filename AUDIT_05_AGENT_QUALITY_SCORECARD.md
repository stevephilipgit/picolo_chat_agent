# Audit 05 — Agent quality scorecard

## Scoring status

The requested 0–100 scenario scores are **not assigned**. No scenario was run as part of this read-only review, and existing FakeLLM scores are circular/plumbing-oriented per the project's own `AUDIT_FINDINGS.md` and README caveat. A numeric score would imply observed behavior that is not available.

| Scenario set | Understanding | Investigation | Decision | Action | Communication | Reliability | Overall |
|---|---:|---:|---:|---:|---:|---:|---|
| A–L and adversarial cases | N/E | N/E | N/E | N/E | N/E | N/E | N/E |

`N/E` = not evaluated from an actual conversation. Historical fake evaluation scorecard values are not substituted here.

## Evidence-based capability review

- **Understanding:** classification uses a closed intent vocabulary and normalizer in current source. Live behavior on adversarial/ambiguous messages remains unverified.
- **Investigation:** code-selected read calls retrieve synthetic evidence, with a bounded call budget. Live records, completeness in multi-issue requests, and recovery under real provider failures remain unverified.
- **Decision:** deterministic policy engine and guardrail are present. Current policy node wires contact count, conflict detection, and FAQ matching. Correctness against a real brand policy and messy customer records is unverified.
- **Actions:** writes are idempotent against the local mock and generally use returned API payloads. No external write has been verified; no claim of actual refund/replacement/customer delivery is supportable.
- **Communication:** reply context linting and holding replies exist. Naturalness, factual accuracy, linter coverage, and delivery to a real customer remain unverified.
- **Reliability:** durable SQLite run/approval state and approval revalidation are present. Multi-process queueing, crash recovery, vendor timeout-after-success, and distributed concurrency are unverified.

## Critical failures and production blockers

No unauthorized external operation or customer data disclosure was observed because no external execution occurred. This absence is not a pass. Production blockers include mock-only integrations, demo-level authentication/authorization, lack of an independently successful end-to-end customer journey, and lack of valid scenario quality evidence. The recorded latest browser run fails before conversation creation.
