from datetime import datetime
from decimal import Decimal
from typing import Any

from agent.nodes.common import audited
from agent.policy_engine import PolicyEvidence, evaluate_policy
from agent.state import AgentState


def _fact_value(fact: Any) -> dict[str, Any] | None:
    return fact.value if fact is not None and isinstance(fact.value, dict) else None


def _days_since(events: list[dict[str, Any]], now: datetime) -> int | None:
    timestamps = []
    for event in events:
        value = event.get("timestamp")
        if value:
            try:
                timestamps.append(datetime.fromisoformat(value))
            except (TypeError, ValueError):
                continue
    if not timestamps:
        return None
    latest = max(timestamps)
    if latest.tzinfo is None:
        latest = latest.replace(tzinfo=now.tzinfo)
    return max(0, (now - latest).days)


def policy(state: AgentState, now: datetime) -> dict:
    order_id = state.classification.order_id or state.evidence.resolved_order_id
    order = next((fact.value for fact in state.evidence.orders
                  if isinstance(fact.value, dict) and fact.value.get("id") == order_id), None)
    customer = _fact_value(state.evidence.customer)
    tracking = _fact_value(state.evidence.tracking)
    tickets = [_fact_value(fact) or {} for fact in state.evidence.past_tickets]
    if order is None:
        evidence = PolicyEvidence(
            ticket_email=state.ticket.normalized.email,
            identity_verified=state.identity.verified if state.identity else None,
            past_refund_count=int((customer or {}).get("refund_count", 0)),
            prior_same_issue_contacts=0,
            requested_refund_cents=state.ticket.raw.get("requested_refund_cents"),
            legal_threat=bool(state.ticket.raw.get("legal_threat")),
            required_unknowns=["order"],
        )
    else:
        try:
            cents = order.get("total_price_cents")
            if cents is None:
                cents = int(Decimal(str(order["total_price"])) * 100)
        except (KeyError, ValueError, TypeError):
            cents = None
        messages = state.ticket.raw.get("messages", [])
        prior_contacts = sum(1 for item in messages[:-1] if item.get("from") == "support")
        for past in tickets:
            if past.get("id") != state.ticket.raw.get("id") and past.get("order_id") == order_id:
                prior_contacts += sum(1 for item in past.get("messages", []) if item.get("from") == "support")
        events = (tracking or {}).get("events", [])
        evidence = PolicyEvidence(
            ticket_email=state.ticket.normalized.email,
            order_email=order.get("email"),
            identity_verified=state.identity.verified if state.identity else None,
            tracking_status=(tracking or {}).get("status", order.get("tracking_status")),
            days_since_scan=_days_since(events, now),
            days_since_delivery=_days_since(events, now)
            if (tracking or {}).get("status") in {"delivered", "delivered_disputed"} else None,
            fulfillment_status=order.get("fulfillment_status"),
            financial_status=order.get("financial_status"),
            order_total_cents=cents,
            refunded_amount_cents=order.get("refunded_amount_cents"),
            past_refund_count=int((customer or {}).get("refund_count", 0)),
            prior_same_issue_contacts=prior_contacts,
            requested_refund_cents=state.ticket.raw.get("requested_refund_cents"),
            inventory_available=order.get("inventory_available"),
            exchange_item_unused=order.get("exchange_item_unused"),
            exchange_original_packaging=order.get("exchange_original_packaging"),
            item_unused=order.get("item_unused"),
            original_packaging=order.get("original_packaging"),
            gift_order=bool(order.get("gift_order", False)),
            promotion_eligible=order.get("promotion_eligible"),
            promotion_applied=order.get("promotion_applied"),
            duplicate_charge_count=int(order.get("duplicate_charge_count", 0)),
            chargeback_open=bool(order.get("chargeback_open", False)),
            legal_threat=bool(state.ticket.raw.get("legal_threat")),
            subscription_active=order.get("subscription_active"),
            vip_tier=(customer or {}).get("vip_tier"),
            product_faq_supported=any(chunk.rule_id == "FAQ-1" for chunk in state.evidence.policy_chunks),
        )
    classification = state.classification.model_copy(update={"order_id": order_id})
    result = evaluate_policy(evidence, classification, now=now)
    return audited(state, "policy", {"policy_result": result},
                   f"resolution={result.resolution.value} rules={','.join(result.rule_ids)}")
