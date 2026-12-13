from datetime import datetime
from decimal import Decimal
import re
from typing import Any

from agent.nodes.common import audited
from agent.evidence_rules import count_prior_contacts, detect_conflicts, match_faq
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


_ADDRESS_CONFIRMATION_ASK = re.compile(
    r"(?:confirm|verify).{0,60}(?:shipping )?address|address.{0,60}(?:correct|confirm|verify)", re.I,
)
_ADDRESS_CONFIRMATION_NO = re.compile(
    r"\b(?:not|isn't|isnt|wrong|incorrect|change|new|different|update)\b", re.I,
)
_ADDRESS_CONFIRMATION_YES = re.compile(
    r"^\s*(?:yes|yeah|yep|correct|confirmed|same address|that's correct|that is correct|looks right)\b",
    re.I,
)


def _shipping_address_confirmed(ticket: dict[str, Any]) -> bool:
    """Accept only a clear customer affirmation after support asked about the address."""
    messages = ticket.get("messages", [])
    if not isinstance(messages, list):
        return False
    last_customer = next((index for index in range(len(messages) - 1, -1, -1)
                          if isinstance(messages[index], dict)
                          and messages[index].get("from") == "customer"), None)
    if last_customer is None:
        return False
    response = str(messages[last_customer].get("body") or "").strip()
    if not _ADDRESS_CONFIRMATION_YES.search(response) or _ADDRESS_CONFIRMATION_NO.search(response):
        return False
    previous_support = next((messages[index] for index in range(last_customer - 1, -1, -1)
                             if isinstance(messages[index], dict)
                             and messages[index].get("from") == "support"), None)
    prompt = str((previous_support or {}).get("body") or "")
    return bool(_ADDRESS_CONFIRMATION_ASK.search(prompt))


def _exchange_condition_confirmed(ticket: dict[str, Any], condition: str) -> bool | None:
    messages = ticket.get("messages", [])
    if not isinstance(messages, list):
        return None
    last_customer = next((index for index in range(len(messages) - 1, -1, -1)
                          if isinstance(messages[index], dict)
                          and messages[index].get("from") == "customer"), None)
    if last_customer is None:
        return None
    response = str(messages[last_customer].get("body") or "").casefold()
    previous_support = next((str(messages[index].get("body") or "").casefold()
                             for index in range(last_customer - 1, -1, -1)
                             if isinstance(messages[index], dict)
                             and messages[index].get("from") == "support"), "")
    if condition not in previous_support and "exchange" not in previous_support:
        return None
    if condition == "unused":
        if re.search(r"\b(?:not unused|used|worn)\b", response):
            return False
        if re.search(r"\b(?:unused|unworn|yes|correct|that's right|that is right)\b", response):
            return True
    else:
        if re.search(r"\b(?:no|without|not in|don't have|do not have|missing)\b.{0,35}\b(?:original )?packaging\b", response):
            return False
        if re.search(r"\b(?:original packaging|in its original box|yes|correct|that's right|that is right)\b", response):
            return True
    return None


def _requested_exchange_product_id(state: AgentState) -> int | None:
    # Earlier turns may mention unrelated products. Match the replacement to
    # the current request only, while the full thread remains available for policy evidence.
    body = state.ticket.normalized.body.casefold()
    for fact in state.evidence.products:
        product = _fact_value(fact) or {}
        product_id = product.get("id")
        name = str(product.get("name") or "").casefold()
        if name and name in body:
            return int(product_id)
        if product_id is not None and re.search(rf"\b(?:product\s*)?#?{int(product_id)}\b", body):
            return int(product_id)
    return None


def policy(state: AgentState, now: datetime) -> dict:
    order_id = state.classification.order_id or state.evidence.resolved_order_id
    order = next((fact.value for fact in state.evidence.orders
                  if isinstance(fact.value, dict) and fact.value.get("id") == order_id), None)
    customer = _fact_value(state.evidence.customer)
    tracking = _fact_value(state.evidence.tracking)
    tickets = [_fact_value(fact) or {} for fact in state.evidence.past_tickets]
    faq_supported, _, faq_answer = match_faq(
        state.evidence.policy_chunks, state.ticket.normalized.body,
    )
    candidate_order_ids = [int(fact.value["id"]) for fact in state.evidence.orders
                           if isinstance(fact.value, dict) and fact.value.get("id") is not None]
    account_authenticated = state.ticket.raw.get("account_authenticated") is True
    exchange_product_id = _requested_exchange_product_id(state)
    exchange_product = next((_fact_value(fact) for fact in state.evidence.products
                             if isinstance(_fact_value(fact), dict)
                             and _fact_value(fact).get("id") == exchange_product_id), None)
    conflicts = detect_conflicts(
        order or {},
        tracking,
        # A signed-in customer may select any order from their own account.
        # The conversation's original order is only a default context; it is
        # not a conflict once the requested order's ownership is verified.
        raw_ticket_order_id=(None if account_authenticated and state.evidence.requested_order_owned is True
                             else state.ticket.raw.get("order_id")),
        classified_order_id=state.classification.order_id,
    )
    if order is None:
        evidence = PolicyEvidence(
            ticket_email=state.ticket.normalized.email,
            identity_verified=state.identity.verified if state.identity else None,
            past_refund_count=int((customer or {}).get("refund_count", 0)),
            prior_same_issue_contacts=0,
            requested_refund_cents=state.ticket.raw.get("requested_refund_cents"),
            legal_threat=bool(state.ticket.raw.get("legal_threat")),
            product_faq_supported=faq_supported,
            product_faq_answer=faq_answer,
            account_authenticated=account_authenticated,
            requested_order_owned=state.evidence.requested_order_owned,
            candidate_order_ids=candidate_order_ids,
            requested_exchange_product_id=exchange_product_id,
            exchange_inventory_available=(
                bool(exchange_product and int(exchange_product.get("inventory_quantity", 0)) > 0)
                if exchange_product_id is not None else None
            ),
            required_unknowns=[] if set(state.classification.intents).intersection({"list_orders", "product_question"}) else ["order"],
            conflicts=conflicts,
        )
    else:
        try:
            cents = order.get("total_price_cents")
            if cents is None:
                cents = int(Decimal(str(order["total_price"])) * 100)
        except (KeyError, ValueError, TypeError):
            cents = None
        prior_contacts = count_prior_contacts(
            state.ticket.raw, tickets, order_id, state.classification.intents,
        )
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
            order_status=order.get("status"),
            cancelled=bool(order.get("cancelled")) or order.get("status") == "cancelled",
            financial_status=order.get("financial_status"),
            order_total_cents=cents,
            refunded_amount_cents=order.get("refunded_amount_cents"),
            past_refund_count=int((customer or {}).get("refund_count", 0)),
            prior_same_issue_contacts=prior_contacts,
            requested_refund_cents=state.ticket.raw.get("requested_refund_cents"),
            inventory_available=order.get("inventory_available"),
            exchange_item_unused=(order.get("exchange_item_unused")
                                  if order.get("exchange_item_unused") is not None
                                  else _exchange_condition_confirmed(state.ticket.raw, "unused")),
            exchange_original_packaging=(order.get("exchange_original_packaging")
                                         if order.get("exchange_original_packaging") is not None
                                         else _exchange_condition_confirmed(state.ticket.raw, "packaging")),
            item_unused=order.get("item_unused"),
            original_packaging=order.get("original_packaging"),
            shipping_address_confirmed=_shipping_address_confirmed(state.ticket.raw),
            return_received=order.get("return_received"),
            conflicts=conflicts,
            gift_order=bool(order.get("gift_order", False)),
            promotion_eligible=order.get("promotion_eligible"),
            promotion_applied=order.get("promotion_applied"),
            duplicate_charge_count=int(order.get("duplicate_charge_count", 0)),
            chargeback_open=bool(order.get("chargeback_open", False)),
            legal_threat=bool(state.ticket.raw.get("legal_threat")),
            subscription_active=order.get("subscription_active"),
            vip_tier=(customer or {}).get("vip_tier"),
            product_faq_supported=faq_supported,
            product_faq_answer=faq_answer,
            account_authenticated=account_authenticated,
            requested_order_owned=state.evidence.requested_order_owned,
            candidate_order_ids=candidate_order_ids,
            requested_exchange_product_id=exchange_product_id,
            exchange_inventory_available=(
                bool(exchange_product and int(exchange_product.get("inventory_quantity", 0)) > 0)
                if exchange_product_id is not None else None
            ),
        )
    classification = state.classification.model_copy(update={"order_id": order_id})
    result = evaluate_policy(evidence, classification, now=now)
    return audited(state, "policy", {"policy_result": result},
                   f"resolution={result.resolution.value} rules={','.join(result.rule_ids)}")
