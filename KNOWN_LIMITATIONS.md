# Known Limitations

## Final targeted validation update — 2026-12-13

- The requested 11 critical customer checks, FAQ relevance check, dynamic page check, and operator order-status dropdown save/reload check passed. Detailed evidence is under `qa_report/targeted_reliability/` and linked from `FINAL_AGENT_RELIABILITY_REPORT.md`.
- Groq live success remains unverified: the app limiter was already at 80/80 and isolated primary/fallback probes failed with `APIConnectionError` before receiving an HTTP status. The tested journeys therefore used deterministic fallback.
- A replacement request persists as `requested`; this mock has no processing or fulfillment worker. The implementation explicitly reports `processing_started=false` and `fulfilled=false`.
- Full suite: 293 passed, 1 skipped, 3 dependency deprecation warnings. One mixed focused selection had an approval test-order failure; the same approval test passed alone (2 parametrized cases), and the full suite passed.

- Groq provider calls failed with `provider_unavailable` during the observed execution. The final critical journey therefore validates deterministic fallback, not successful live-model behavior. Provider recovery and model-quality E2E remain unverified.
- The optional autonomous investigation planner is available but disabled by `INVESTIGATE_LLM_LOOP=0`; deterministic read planning is active. No LLM-planner run was claimed.
- Task context is recovered from persisted ticket messages rather than a dedicated typed multi-task lifecycle model. The implemented damaged/wrong-item carry-forward is narrow; unrelated multi-issue task management and pronoun resolution need broader coverage.
- The full E2E matrix in the handover lists 25 scenarios. This execution ran the corrected six-turn #1103 journey plus the existing broader scripted journey; it did not complete all 25 separately isolated scenarios.
- Mock integrations and SQLite state are synthetic local services. No external Shopify, carrier, helpdesk, or payment provider was used.
- UI typography now falls back to system fonts so pages render without Google Fonts network access.
