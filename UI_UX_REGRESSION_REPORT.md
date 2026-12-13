# UI/UX regression report

## Scope

Support Inbox (`/operator`), Agent Workspace (`/ui/`), and Sandbox Orders (`/sandbox`), including the operator/mock commerce API paths used by these screens.

## Checks

The UI checks cover navigation, inbox filters and explicit refresh, no timed queue polling, sandbox search/pagination and order deletion, and the seven-stage workspace labels. API tests cover the sandbox route and shared commerce status/delete behavior. Final full suite: **294 passed, 1 skipped** (two upstream websockets deprecation warnings). JavaScript syntax, Python compilation, and `git diff --check` passed.

Manual screenshots are in `screenshots/`: desktop and mobile captures for all three pages. At a real 390px viewport, all three document widths remained 390px with no horizontal page overflow; the order table and execution stages scroll inside their own panels. The shared typography uses DM Sans with Arial fallback, 14px body copy, 16px section headings, and a 29–34px page heading scale.

## API wiring

The pages continue to use the operator and agent APIs for inbox load/detail, ownership, human replies, approvals, ticket analysis, scorecard, order listing/status changes, and delete. Read-only live smoke requests for `/health`, `/tickets`, `/catalog`, `/operator/session`, `/operator/conversations`, `/operator/calls`, and `/operator/orders` returned HTTP 200; `/operator`, `/ui/`, and `/sandbox` also returned HTTP 200. Test coverage exercises the customer chat and order-backed paths. Order deletion is confirmed in the UI and soft-deletes the mock order so existing identifiers are not reused. The mock commerce server must be running for order-backed support context and Sandbox Orders.
