from decimal import Decimal, InvalidOperation

from agent.nodes.common import audited
from agent.evidence_rules import count_prior_contacts
from agent.nodes.holding_reply import build_holding_reply
from agent.nodes.linter import LintContext, lint_reply
from agent.nodes.services import NodeServices
from agent.idempotency import make_idempotency_key
from agent.llm import LLMCallError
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
    prior_contacts = count_prior_contacts(
        state.ticket.raw, past_tickets, order_id, state.classification.intents,
    )

    def lint(draft: str):
        return lint_reply(draft, lint_context)

    def handoff_reply() -> str:
        tracking = state.evidence.tracking.value if state.evidence.tracking else {}
        order_cancelled = bool(order.get("cancelled")) or order.get("status") == "cancelled"
        current_status = ("cancelled" if order_cancelled else
                          str((tracking or {}).get("status") or order.get("tracking_status") or
                              order.get("fulfillment_status") or "unavailable").replace("_", " "))
        if state.policy_result and "cancelled_refund_approval_required" in state.policy_result.risk_flags:
            name = state.evidence.customer.value.get("first_name") if state.evidence.customer else None
            return (f"Hi {name or 'there'}, order #{order_id} is cancelled. The payment record does not show a completed refund. "
                    "A support specialist will review the refund to the original payment method under the five-business-day cancellation window. "
                    "I haven't submitted a refund.")
        if state.policy_result and "cancelled_refund_verification_required" in state.policy_result.risk_flags:
            name = state.evidence.customer.value.get("first_name") if state.evidence.customer else None
            return (f"Hi {name or 'there'}, order #{order_id} is cancelled, but I can't verify the refund from the payment record. "
                    "A support specialist will check the original-method refund. I haven't submitted another payment.")
        customer = state.evidence.customer.value if state.evidence.customer else {}
        name = customer.get("first_name") if isinstance(customer, dict) else None
        payload = {
            "customer_name": name,
            "ticket": state.ticket.normalized.model_dump(),
            "order": {"id": order_id, "status": current_status},
            "policy_result": state.policy_result.model_dump(mode="json") if state.policy_result else None,
        }
        prompt = (
            "Reply to the customer with confirmed order facts, then explain that a support specialist will review "
            "the request. State that no order change has been made unless confirmed by action_result. Do not ask "
            "the customer to repeat information already in the ticket. Do not reveal internal policy or risk flags. "
            "Never invent a delivery estimate."
        )
        try:
            generated = services.llm.generate_text("reply", prompt, payload, services.settings.reply).strip()
            if generated:
                return generated
        except Exception:
            pass
        return (f"Hi {name or 'there'}, I checked order #{order_id}; its latest recorded status is {current_status}. "
                "A support specialist will review your request. I haven't made any changes, and you don't need "
                "to repeat your account details.")

    def offline_reply() -> str:
        rules = set(state.policy_result.rule_ids if state.policy_result else [])
        if "FAQ-1" in rules and state.policy_result and state.policy_result.reasons:
            return state.policy_result.reasons[0]
        if rules.intersection({"SHIP-9", "SHIP-10"}) and order:
            status = str((state.evidence.tracking.value if state.evidence.tracking else {}).get("status")
                         or order.get("tracking_status") or order.get("fulfillment_status") or "unavailable").replace("_", " ")
            product_names = ", ".join(item.get("name", "item") for item in order.get("line_items", []))
            item_text = f" for {product_names}" if product_names else ""
            return (f"I checked order #{order_id}{item_text}. Its latest recorded status is {status}. "
                    "I don't have a confirmed delivery estimate yet.")
        action = state.action_result
        if action.action_taken == "replace" and action.api_response:
            return (f"Your replacement request has been recorded for order #{order_id}. "
                    "It has not started processing yet, and it has not been fulfilled.")
        if action.action_taken == "refund" and action.api_response:
            return f"The refund for order #{order_id} has been issued to the original payment method."
        if action.action_taken == "cancel" and action.api_response:
            return f"Your cancellation request for order #{order_id} has been completed."
        if state.policy_result and state.policy_result.resolution == Resolution.reply_only:
            if "CAN-2" in rules:
                return (f"I checked order #{order_id}. It has already been handed off for fulfilment, so I can't cancel it now. "
                        "Once it is delivered, I can help you check the return options. No order changes have been made.")
            return "I checked the information available on your account. What else can I help you withx"
        return SAFE_REPLY_TEMPLATE

    if "greeting" in state.classification.intents:
        draft = "Hi! What can I help you with todayx"
        passed, issues, _ = lint(draft)
    elif "acknowledgement" in state.classification.intents:
        draft = "You’re welcome! Let me know if you need anything else."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "refund_status_inquiry" in state.policy_result.risk_flags:
        financial_status = str(order.get("financial_status") or "unknown").casefold()
        if financial_status == "refunded":
            draft = f"I checked order #{order_id}. Our records show the refund has been processed."
        else:
            draft = (f"I checked order #{order_id}. Our records do not show a processed refund yet. "
                     "I haven't submitted a new refund; would you like me to review the available optionsx")
        passed, issues, _ = lint(draft)
    elif state.policy_result and "delivery_review_pending" in state.policy_result.risk_flags:
        tracking = state.evidence.tracking.value if state.evidence.tracking else {}
        status = str((tracking or {}).get("status") or order.get("tracking_status") or "unavailable").replace("_", " ")
        draft = (f"I checked order #{order_id}. The latest carrier record says {status}. "
                 "Your existing delivery review with a support specialist remains open; I haven't made any order changes.")
        passed, issues, _ = lint(draft)
    elif state.policy_result and "SHIP-11" in state.policy_result.rule_ids:
        tracking = state.evidence.tracking.value if state.evidence.tracking else {}
        status = str((tracking or {}).get("status") or order.get("tracking_status")
                     or order.get("fulfillment_status") or "unavailable").replace("_", " ")
        estimate = (str((tracking or {}).get("confirmed_delivery_estimate"))
                    if (tracking or {}).get("confirmed_delivery_estimate") else None)
        if estimate:
            draft = f"I checked order #{order_id}. The latest carrier status is {status}; the confirmed delivery estimate is {estimate}."
        else:
            draft = (f"I checked order #{order_id}. Its latest recorded status is {status}. "
                     "The carrier has not provided a confirmed delivery estimate, so I can't give a reliable number of days yet.")
        passed, issues, _ = lint(draft)
    elif state.policy_result and "CAN-2" in state.policy_result.rule_ids:
        draft = (f"I checked order #{order_id}. It has already been handed off for fulfilment, so I can't cancel it now. "
                 "Once it is delivered, I can help you check the return options. No order changes have been made.")
        passed, issues, _ = lint(draft)
    elif state.policy_result and "replacement_already_submitted" in state.policy_result.risk_flags:
        draft = f"A replacement request has already been submitted for order #{order_id}, so I haven't created another one."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "already_refunded" in state.policy_result.risk_flags:
        draft = f"I checked order #{order_id}. Our records show it has already been refunded, so I haven't submitted another refund."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "clarification_required" in state.policy_result.risk_flags:
        draft = "I can help with that. Could you tell me a little more about what you needx"
        passed, issues, _ = lint(draft)
    elif state.policy_result and "replacement_reason_required" in state.policy_result.risk_flags:
        product = next((item.get("name") for item in order.get("line_items", [])
                        if item.get("name") and item.get("name", "").casefold() in state.ticket.normalized.body.casefold()), None)
        product_text = f"the {product}" if product else "the item"
        draft = (f"I can help with {product_text}. Is it damaged, the wrong item, missing, or are you looking to exchange it for a different productx "
                 "I haven't made any changes yet.")
        passed, issues, _ = lint(draft)
    elif state.policy_result and "remedy_choice_required" in state.policy_result.risk_flags:
        labels = {
            "refund": "a refund", "partial_refund": "a partial refund", "return": "a return",
            "exchange": "an exchange",
            "replace": "a replacement", "reship": "a reshipment",
        }
        choices = [labels[intent] for intent in state.classification.intents if intent in labels]
        if not choices and set(state.classification.intents).intersection({"damaged_item", "wrong_item"}):
            choices = ["a one-time replacement", "a refund"]
        options = " or ".join(choices)
        draft = (f"I can review {options}, but I can only proceed with one option for this order. "
                 "I haven't made any changes. Which option would you likex")
        passed, issues, _ = lint(draft)
    elif state.reply.draft and state.action_result.reply_api_response:
        draft = state.reply.draft
        passed, issues, _ = lint(draft)
    elif state.policy_result and "ACC-ORD-1" in state.policy_result.rule_ids:
        orders = [fact.value for fact in state.evidence.orders if isinstance(fact.value, dict)]
        orders.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
        if not orders:
            draft = "I couldn't find any orders on your account yet. If you recently placed one, tell me its order number and I’ll check it."
        else:
            lines = []
            for order in orders[:10]:
                products = ", ".join(
                    f"{item.get('name', 'Item')} × {item.get('quantity', 1)}"
                    for item in order.get("line_items", [])
                ) or "Order details unavailable"
                lifecycle = order.get("status")
                fulfillment = order.get("fulfillment_status")
                tracking = order.get("tracking_status")
                states = []
                if lifecycle == "cancelled" or order.get("cancelled"):
                    states.append("cancelled")
                elif lifecycle:
                    states.append(f"order {str(lifecycle).replace('_', ' ')}")
                if not (lifecycle == "cancelled" or order.get("cancelled")) and fulfillment:
                    states.append(f"fulfilment {str(fulfillment).replace('_', ' ')}")
                if not (lifecycle == "cancelled" or order.get("cancelled")) and tracking:
                    states.append(f"carrier {str(tracking).replace('_', ' ')}")
                status_text = f" ({'; '.join(states)})" if states else ""
                lines.append(f"- Order #{order.get('id')}: {products}{status_text}.")
            draft = "Here are your recent orders:\n" + "\n".join(lines) + "\n\nTell me an order number if you want help with a specific one."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "order_selection_required" in state.policy_result.risk_flags:
        orders = [fact.value for fact in state.evidence.orders if isinstance(fact.value, dict)]
        choices = "; ".join(
            f"#{order.get('id')} ({', '.join(item.get('name', 'Item') for item in order.get('line_items', [])) or 'order'})"
            for order in orders[:10]
        )
        draft = f"Which order should I checkx Your recent orders are {choices}."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "order_number_required" in state.policy_result.risk_flags:
        draft = "I couldn’t find an order on your account. Could you share the order number so I can look it upx"
        passed, issues, _ = lint(draft)
    elif state.policy_result and "order_not_owned" in state.policy_result.risk_flags:
        draft = "I can only access orders linked to your signed-in account. Please choose one of your recent order numbers and I’ll help with that order."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "exchange_wait_for_delivery" in state.policy_result.risk_flags:
        draft = "I can help with an exchange once the order is delivered. I’ve checked the latest order status; please message me again after delivery and I’ll check the exchange options."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "exchange_details_required" in state.policy_result.risk_flags:
        draft = "I can help with an exchange. Is the item unused and in its original packagingx Also, which product would you like insteadx I’ll check availability before making any change."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "exchange_product_required" in state.policy_result.risk_flags:
        options = [str(fact.value.get("name")) for fact in state.evidence.products
                   if isinstance(fact.value, dict) and int(fact.value.get("inventory_quantity", 0)) > 0]
        option_text = ", ".join(options[:10])
        draft = (f"Which available product would you like insteadx Current options: {option_text}."
                 if option_text else "Which product would you like insteadx I’ll check its availability.")
        passed, issues, _ = lint(draft)
    elif state.policy_result and "exchange_item_condition_not_met" in state.policy_result.risk_flags:
        draft = "I’m sorry, but this order does not meet the exchange condition requirements. I haven’t changed the order. Would you like help with another optionx"
        passed, issues, _ = lint(draft)
    elif state.policy_result and "address_confirmation_required" in state.policy_result.risk_flags:
        draft = "Before we can send a replacement, please confirm that the shipping address on your order is correct."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "reship_and_address_confirmation_required" in state.policy_result.risk_flags:
        draft = "The carrier returned the parcel. Would you like us to reship itx If so, please confirm that the shipping address on your order is correct."
        passed, issues, _ = lint(draft)
    elif state.policy_result and "return_not_received" in state.policy_result.risk_flags:
        draft = "Our records do not show that the returned item has arrived yet. We can review the refund after the return is received."
        passed, issues, _ = lint(draft)
    elif (state.decision and state.decision.resolution == Resolution.escalate
          and state.identity and state.identity.verified is True and order):
        draft = handoff_reply()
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
        try:
            draft = state.reply.draft or services.llm.generate_text(
                "reply", system_prompt, payload, services.settings.reply,
            )
            passed, issues, _ = lint(draft)
            if not passed:
                retry_payload = {**payload, "lint_feedback": issues}
                draft = services.llm.generate_text("reply", system_prompt, retry_payload, services.settings.reply)
                passed, issues, _ = lint(draft)
                if not passed:
                    draft = offline_reply()
                    passed, issues, _ = lint(draft)
        except LLMCallError:
            draft = offline_reply()
            passed, issues, _ = lint(draft)
    if state.decision is None:
        passed, issues, _ = lint(draft)
    result = ReplyState(draft=draft, linter_passed=passed, linter_issues=issues)
    action_result = state.action_result
    if passed and services.reply_delivery is not None and action_result.reply_api_response is None:
        ticket_id = int(state.ticket.raw["id"])
        messages = state.ticket.raw.get("messages", [])
        customer_turn = sum(
            1 for message in messages
            if isinstance(message, dict) and message.get("from") in {"customer", "user"}
        )
        # Every customer turn needs its own persisted helpdesk reply; retries
        # of the same turn keep the same key and remain idempotent.
        key = make_idempotency_key(ticket_id, f"reply:turn:{max(1, customer_turn)}")
        response = services.reply_delivery(ticket_id, key, draft)
        action_result = action_result.model_copy(update={"reply_api_response": response})
    return audited(
        state,
        "reply",
        {"reply": result, "action_result": action_result},
        f"drafted {len(draft)} characters; linter={'passed' if passed else 'failed'}"
        f"; delivery={'sent' if action_result.reply_api_response else 'disabled'}",
    )
