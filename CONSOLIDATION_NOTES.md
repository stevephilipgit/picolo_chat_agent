# Consolidation notes

## Source and precedence

`picolov3` is based on the newest `picolo-agent` source tree. It includes that tree's tracked changes, untracked audit fixes, QA/eval sources, mock server, storefront, operator UI, and current runbook. The v2 and downloaded audit-fix copies were content-identical for the source files they shared; the older v1-only documentation is preserved under `docs/history/legacy-v1/` and the complete earlier trees are in `../cleanup/`.

## Safety and runtime files

- `.env` is excluded from this project copy. Configure local secrets from `.env.example`; never package `.env`.
- Generated databases, logs, caches, and previous virtual environments were excluded from the source copy. A local `.venv` was then copied in so the consolidated app could run immediately; keep it out of project archives. The old complete local source snapshot remains in `../cleanup/picolov3-source-before-archive/` for rollback.
- No runtime feature was taken from an older copy over the newest implementation. Older versions remain available in `../cleanup/` if a missed behavior needs to be recovered.

## Verification

- Existing suite: `217 passed, 1 skipped`.
- Startup from `picolov3/scripts/dev.ps1`: mock service on port 8000 and app on port 8081.
- Storefront `/` and operator console `/operator` each returned HTTP 200.

## Outstanding audit item

The supplied AUDIT_FINDINGS.md marks D-06 (honest evaluation scoring) as OPEN. Consolidation preserves its handoff work, but does not claim that work is complete. The 217-test suite passed; dedicated additional D-06 acceptance work remains in the handoff prompt.


## Dec 13 design-risk follow-up

In `picolov3`, SHIP-2 now requires an explicit replacement request and a clear customer affirmation after a support address-confirmation prompt; address confirmation is included in approval revalidation. REF-8 blocks delivered-order refunds until Shopify evidence says the return was received; unknown receipt escalates. LLM confidence is retained for diagnostics only and no longer gates writes. The automatic demo refund seed now records return receipt. Regression suite: 227 passed, 1 skipped.

## Audit-status discrepancy found during follow-up

The source still does not wire several fixes claimed by the audit table: D-02 contact counting in `agent/nodes/policy.py` still counts support messages; D-03 conflict detection, D-04 FAQ matching, D-05 holding replies, and D-07 intent normalization exist as separate helpers but are not called by the runtime; F-05 still uses the older reply linter; F-08 demo-mode handlers remain in `agent/api.py`; and F-09 has inconsistent API/graph defaults. These are separate unfinished audit items and should not be represented as verified fixes yet. D-06 remains OPEN as marked above.
