# Picolo Customer Demo Runbook

## Demo promise

Picolo demonstrates ticket classification, evidence gathering from seeded
mock systems, deterministic policy checks, safety gates, approval, and audit.
All commerce/helpdesk effects are local mock operations. No real refund,
cancellation, or customer message is sent.

## Setup

1. Use Python 3.11 or 3.12 and install `requirements.txt` in a virtualenv.
2. Set `LLM_MODE=demo` and `APPROVAL_TOKEN` in the server environment (or
   local `.env`; the startup scripts load it into the child processes without
   printing values). Do not distribute `.env`.
3. Start both services with `scripts/dev.ps1` or `scripts/dev.sh`.
4. Open `http://127.0.0.1:8081/ui/`. The mock service is on `:8000`.
5. Enter the shared local approval token and approver name before opening the
   Approvals page or approving/rejecting a request.

## Repeatable 6-minute walkthrough

### 5902 — automatic capped refund

Select demo ticket 5902 and run it. Show the ticket, delivered-order and
tracking evidence, refund policy, identity check, guardrail, decision, reply,
and the action result. In the call log verify `POST /shopify/orders/1100/refunds`
and `POST /gorgias/tickets/5902/messages`, each with an idempotency key.

### 5901 — human approval with fresh evidence validation

Select demo ticket 5901 and run it. It should pause as pending, with no
cancellation in the call log. In Approvals, enter the approver name and token,
then approve or reject. Approval refetches order/fulfillment/tracking evidence
and reruns identity, policy, and guardrail. A changed order invalidates the
approval and prevents the write. An approved unchanged request records the
mock cancellation and customer reply. Rejection records no commerce write.

### 5903 — identity mismatch and escalation

Select demo ticket 5903 and run it. Show the mismatch between ticket and
order email, escalation decision, and Gorgias escalation/reply calls. Verify
there is no Shopify write for order 1101.

## Reset and repeat

Click Reset. In demo mode the UI calls the authenticated demo reset endpoint,
which reseeds mock data and clears the three demo tickets' graph checkpoints,
approval rows, run records, and write-call log. Then repeat the stories in any
order. No manual database edits are needed.

## Expected status meanings

- **pending**: approval is waiting; the proposed commerce action has not run.
- **approved**: human approval was recorded; a separate actual action result
  is shown only after fresh validation and execution.
- **rejected**: a human rejected the proposal; no commerce write is claimed.
- **invalidated/blocked**: fresh validation prevented execution.
- **escalated**: mock helpdesk escalation was executed; no commerce action is
  implied.
- **completed**: graph completed; inspect the actual action result and mock
  call log to distinguish a write from a reply-only completion.
- **failed**: graph/API failed; no successful action should be inferred.

## Limitations

Demo mode uses scripted FakeLLM responses only for these three ticket IDs; it
does not measure model quality. The shared token is only a local demo gate,
not role-based identity or production authorization. All integrations are
mock-only; the app is not suitable for real customer data or public exposure.
Production requires authenticated/authorized API access, queue/workers,
monitoring, secret management, vendor adapters, and vendor-side idempotency.
