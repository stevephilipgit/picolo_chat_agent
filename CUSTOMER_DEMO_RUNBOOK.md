# Customer Demo Runbook

## Start

From the repository root, run `scripts/dev.ps1` on Windows or
`./scripts/dev.sh` on macOS/Linux. The scripts create a virtual environment,
install requirements, and start the mock integrations on port 8000 and the
agent/storefront on port 8081. They load local `.env` assignments into the
server child processes without printing their values; existing shell values
take precedence. For the prepared offline stories, configure `LLM_MODE=demo`,
`OPERATOR_TOKEN`, and `APPROVAL_TOKEN` in the shell or local `.env` before
starting.

Open the customer storefront at `http://127.0.0.1:8081/`. Open the separate
support console at `http://127.0.0.1:8081/operator`. The storefront supports
product browsing and a persistent support chat. Checkout is intentionally
disabled; all catalogue and customer records are synthetic.

## Repeatable customer journeys

Use the prepared story links in the storefront chat. Each run follows the real
LangGraph pipeline and the mock APIs. The customer sees only the reply and
safe action status; the operator console exposes evidence, policy, trace, and
the mock write log.

| Ticket | Expected journey | Verify |
|---|---|---|
| 5902 | Capped refund completes automatically | Customer message says refund only after mock refund succeeds; operator call log contains the refund and reply writes. |
| 5901 | Cancellation pauses for approval | Before approval, no cancellation write exists. Approve to re-fetch evidence and cancel, or reject to send a rejection response without a commerce write. |
| 5903 | Identity mismatch escalates | Customer receives a safe escalation response; mock log contains escalation/reply but no Shopify write. The operator queue lists the customer message for review and takeover. |

For 5901, enter the configured operator token and approval token in the
console, plus an approver display name. The API revalidates order evidence
before approving a write. If evidence changes, approval is invalidated and no
commerce write occurs. Approval and rejection are terminal; a conversation
cannot be approved twice or rejected after approval.

For a handoff such as 5903, open the escalation queue in `/operator` and select
the ticket row. Review the customer message, identity result, evidence, policy,
and mock call log. Enter an operator name and choose **Take over conversation**.
The status changes to `human_owned`; new customer messages stay in the same
transcript and are not sent back through the agent graph. Reply in the takeover
panel. The response is written to mock Gorgias with an idempotency key and
appears in the customer transcript. The operator queue refreshes every five
seconds; the customer chat checks for replies every four seconds during
handoff. The operator name is a local owner label, not production
authentication or role authorization.

## Customer session behavior

The demo stories can be started directly. To open a normal customer workspace,
provide the seeded account email and order number in chat. The API checks both
against mock data and returns a high-entropy conversation capability. The
browser retains the capability for the conversation; the database stores
only its hash. Reopening the same verified customer rotates capabilities for
their prior conversations and allows the customer workspace to show the
synthetic orders and saved conversations.

## Reset and evidence

The support console's reset control restores seeded mock data and clears demo
conversation, approval, run, checkpoint, and mock call-log state. Reset
requires both local tokens and is refused while a run or approval is active.
Use the console's call log to verify which mock operations actually happened.
An action is labeled completed only after the corresponding mock write
succeeds; blocked, escalated, pending, rejected, and invalidated outcomes are
shown separately.

## Limits

This is a loopback-only proof of concept. Shopify, Gorgias, and carrier access
is mock-only; there is no checkout, production authentication, RBAC, CSRF
protection, durable worker queue, or real vendor adapter. Do not enter real
customer information. Fake/demo mode proves plumbing only and says nothing
about live model quality. Browser automation is not included in this project.
