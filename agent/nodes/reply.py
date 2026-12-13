from decimal import Decimal, InvalidOperation

from agent.nodes.common import audited
from agent.evidence_rules import count_prior_contacts
from agent.nodes.holding_reply import build_holding_reply
from agent.nodes.linter import LintContext, lint_reply
from agent.nodes.services import NodeServices
from agent.idempotency import make_idempotency_key
from agent.schemas import Resolution
from agent.state import ActionResult, AgentState, ReplyState

SAFE_REPLY_TEMPLATE = "We are reviewing your request and will follow up with you shortly."


def reply(state: AgentState, services: NodeServices) -> dict:
    order_id = state.classification.order_id or state.evidence.resolved_order_id
    order = next((fact.value for fact in state.evidence.orders
                  if isinstance(fact.value, dict) and fact.value.get("id") == order_id), {})
    total_cents = order.get("total_price_cents")
    if total_cents is None and order.get("total_price") is not None:
        try:
            total_cents = int(Decimal(str(order["total_price"])) * 100)
        except (InvalidOperation, ValueError, TypeError):
            total_cents = None
    customer_email = state.ticket.normalized.email
    lint_context = LintContext(
        order_total_cents=total_cents,
        action_taken=state.action_result.action_taken,
        customer_email=customer_email,
    )
    past_tickets = [fact.value for fact in state.evidence.past_tickets
                    if isinstance(fact.value, dict)]
    prior_contacts = count_prior_contacts(state.ticket.raw, past_tickets, order_id)

    def lint(draft: str):
        return lint_reply(draft, lint_context)

    if state.reply.draft and state.action_result.reply_api_response:
        draft = state.reply.draft
        passed, issues, _ = lint(draft)
    elif state.policy_result and "address_confirmation_required" in state.policy_result.risk_flags:
        draft = "Before we can send a replacement, please confirm that the shipping address on your order is correct."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "reship_and_address_confirmation_required" in state.policy_result.risk_flags:
        draft = "The carrier returned the parcel. Would you like us to reship it? If so, please confirm that the shipping address on your order is correct."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "return_not_received" in state.policy_result.risk_flags:
        draft = "Our records do not show that the returned item has arrived yet. We can review the refund after the return is received."
        passed, issues, _ = lint(draft)
    elif state.decision is None or state.decision.resolution == Resolution.escalate:
        customer = state.evidence.customer.value if state.evidence.customer else {}
        name = customer.get("first_name") if isinstance(customer, dict) else None
        draft = build_holding_reply(prior_contacts=prior_contacts, name=name)
        passed, issues, _ = lint(draft)
    else:
        payload = {
            "ticket": state.ticket.normalized.model_dump(),
            "confirmed_evidence": state.evidence.model_dump(mode="json"),
            "policy_result": state.policy_result.model_dump(mode="json") if state.policy_result else None,
            "decision": state.decision.model_dump(mode="json"),
            "action_result": state.action_result.model_dump(mode="json"),
            "prior_contacts": prior_contacts,
        }
        system_prompt = (
            "Write a concise, empathetic customer reply. Acknowledge previous contacts when present, "
            "use confirmed_evidence for factual status answers, and state only confirmed actions. "
            "Never invent a carrier scan, ship date, or delivery estimate; say when the evidence has no estimate. "
            "Give a clear next step. Do not reveal internal policy, risk, or fraud data."
        )
        draft = state.reply.draft or services.llm.generate_text(
            "reply", system_prompt, payload, services.settings.reply,
        )
        passed, issues, _ = lint(draft)
        if not passed:
            retry_payload = {**payload, "lint_feedback": issues}
            draft = services.llm.generate_text("reply", system_prompt, retry_payload, services.settings.reply)
            passed, issues, _ = lint(draft)
            if not passed:
                draft = SAFE_REPLY_TEMPLATE
                passed, issues, _ = lint(draft)
    if state.decision is None:
        passed, issues, _ = lint(draft)
    result = ReplyState(draft=draft, linter_passed=passed, linter_issues=issues)
    action_result = state.action_result
    if passed and services.reply_delivery is not None and action_result.reply_api_response is None:
        ticket_id = int(state.ticket.raw["id"])
        key = make_idempotency_key(ticket_id, "reply")
        response = services.reply_delivery(ticket_id, key, draft)
        action_result = action_result.model_copy(update={"reply_api_response": response})
    return audited(
        state,
        "reply",
        {"reply": result, "action_result": action_result},
        f"drafted {len(draft)} characters; linter={'passed' if passed else 'failed'}"
        f"; delivery={'sent' if action_result.reply_api_response else 'disabled'}",
    )
