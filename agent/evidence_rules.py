"""Pure, I/O-free helpers that turn raw evidence into policy inputs.

These were previously inline in ``nodes/policy.py`` where they were untested and,
in three cases, wrong (see AUDIT_REPORT.md D-02, D-03, D-04).
"""
from __future__ import annotations

import re
from typing import Any

from agent import policy_config as config

_WORD = re.compile(r"[a-z0-9]+")
_KEYWORDS = re.compile(r"\[keywords:\s*([^\]]+)\]", re.IGNORECASE)
_FAQ_ID = re.compile(r"^FAQ-(\d+)$")

ACTIVE_TRACKING = {"in_transit", "stuck", "lost", "returned_to_sender", "customs_delay"}
UNFULFILLED = {"unfulfilled", "pending"}


def count_prior_contacts(ticket: dict[str, Any], past_tickets: list[dict[str, Any]],
                         order_id: int | None, current_intents: list[str] | None = None) -> int:
    """Count how many times the CUSTOMER already contacted us about this order.

    The old logic counted *support replies* in ``messages[:-1]``. That (a) ignored
    customers who wrote repeatedly and were never answered - the exact scenario in
    the brief ("contacted support twice and nobody has helped me") - and (b) was off
    by one whenever the newest message was not the customer's.
    """
    messages = ticket.get("messages") or []
    customer_messages = [m for m in messages if isinstance(m, dict) and m.get("from") in {"customer", "user"}]
    current_text = str(customer_messages[-1].get("body") or "") if customer_messages else str(ticket.get("body") or "")
    current_key = _issue_key(current_text, current_intents)
    ticket_order_id = ticket.get("order_id")
    try:
        same_order_context = order_id is None or ticket_order_id is None or int(order_id) == int(ticket_order_id)
    except (TypeError, ValueError):
        same_order_context = False
    subject = str(ticket.get("subject") or "").casefold()
    subject_key = _issue_key(subject)
    subject_supports_shipping = subject_key == "shipping" or any(
        term in subject for term in ("package", "parcel", "shipment", "stuck", "not moved", "late delivery")
    )
    prior = 0
    for message in customer_messages[:-1]:
        previous_text = str(message.get("body") or "")
        if not same_order_context:
            # The user selected a different order in this conversation. Only
            # count an earlier message if it explicitly named that same order.
            mentioned_ids = re.findall(r"\b(?:order\s*)?#?\s*(\d{4,})\b", previous_text, re.I)
            if not any(int(mentioned) == int(order_id) for mentioned in mentioned_ids):
                continue
        previous_key = _issue_key(previous_text)
        # Short follow-ups (“any news?”, “still waiting”) inherit the current
        # issue; distinct requests in the same thread do not count against it.
        related_shipping_refund = current_key == "refund" and previous_key == "shipping" and subject_supports_shipping
        if previous_key == current_key or related_shipping_refund or (
            previous_key is None and current_key in {"shipping", "refund"} and _is_follow_up(previous_text)
        ):
            prior += 1
    for past in past_tickets:
        if not isinstance(past, dict) or past.get("id") == ticket.get("id"):
            continue
        if order_id is not None and past.get("order_id") != order_id:
            continue
        past_messages = [m for m in (past.get("messages") or [])
                         if isinstance(m, dict) and m.get("from") in {"customer", "user"}]
        past_text = " ".join(str(message.get("body") or "") for message in past_messages)
        past_key = _issue_key(past_text)
        if current_key is None or past_key != current_key:
            continue
        prior += max(1, len(past_messages))
    return prior


def _is_follow_up(text: str) -> bool:
    normalized = text.casefold().strip()
    return any(phrase in normalized for phrase in (
        "any news", "any update", "still waiting", "third time", "again", "no one replied", "nobody replied",
    ))


def _issue_key(text: str, intents: list[str] | None = None) -> str | None:
    body = text.casefold()
    requested = set(intents or [])
    if requested.intersection({"exchange"}):
        return "exchange"
    if requested.intersection({"refund", "partial_refund"}):
        return "refund"
    if requested.intersection({"return"}):
        return "return"
    if requested.intersection({"damaged_item", "wrong_item"}):
        return "item_issue"
    if requested.intersection({"where_is_order", "shipping_issue", "delivery_dispute", "porch_theft", "international_shipping", "replace", "reship"}):
        return "shipping"
    if requested.intersection({"cancel"}):
        return "cancel"
    if requested.intersection({"product_question"}):
        return "product_question"
    if requested.intersection({"list_orders"}):
        return "account_orders"
    if any(word in body for word in ("exchange", "swap", "different size", "different color")):
        return "exchange"
    if any(word in body for word in ("refund", "money back", "charged back")):
        return "refund"
    if "return" in body:
        return "return"
    if any(word in body for word in ("damaged", "broken", "defective", "wrong item")):
        return "item_issue"
    if any(word in body for word in ("cancel my order", "cancel order")):
        return "cancel"
    if any(word in body for word in ("material", "fabric", "size", "care instructions", "warranty")):
        return "product_question"
    if any(word in body for word in ("recent orders", "order history", "show my orders", "list my orders")):
        return "account_orders"
    if any(word in body for word in ("stolen", "porch theft", "not received", "did not arrive", "where is", "tracking", "shipment", "parcel", "delivery", "delivered", "shipped", "late", "lost package")):
        return "shipping"
    return None


def detect_conflicts(order: dict[str, Any], tracking: dict[str, Any] | None,
                     raw_ticket_order_id: Any = None,
                     classified_order_id: int | None = None) -> list[str]:
    """Return human-readable conflicts between independent data sources."""
    conflicts: list[str] = []
    fulfillment = order.get("fulfillment_status")
    status = (tracking or {}).get("status", order.get("tracking_status"))
    if status == "delivered" and fulfillment in UNFULFILLED:
        conflicts.append("tracking says delivered but the order is unfulfilled")
    if status in ACTIVE_TRACKING and fulfillment in UNFULFILLED:
        conflicts.append(f"tracking says {status} but the order is unfulfilled")
    refunded, total = order.get("refunded_amount_cents"), order.get("total_price_cents")
    if order.get("financial_status") == "refunded" and not refunded:
        conflicts.append("order is marked refunded but has no refunded amount")
    if refunded and total is not None and refunded > total:
        conflicts.append("refunded amount exceeds the order total")
    try:
        if raw_ticket_order_id is not None and classified_order_id is not None \
                and int(raw_ticket_order_id) != int(classified_order_id):
            conflicts.append("order ID extracted from the text differs from the ticket's order")
    except (TypeError, ValueError):
        conflicts.append("ticket order ID is not a valid number")
    return conflicts


def _tokens(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def match_faq(chunks: list[Any], question: str) -> tuple[bool, str | None, str | None]:
    """Return (supported, rule_id, fact) only if an approved FAQ *fact* answers it.

    FAQ-1/FAQ-2 are meta-rules; the old code treated their mere presence as
    "the FAQ supports this answer", so every product question was auto-answered.
    """
    question_tokens = _tokens(question)
    best: tuple[int, str, str] | None = None
    for chunk in chunks:
        match = _FAQ_ID.match(getattr(chunk, "rule_id", "") or "")
        if not match or int(match.group(1)) < 10:
            continue
        keywords = _KEYWORDS.search(chunk.text)
        if not keywords:
            continue
        wanted = _tokens(keywords.group(1))
        overlap = len(wanted & question_tokens)
        if overlap >= config.FAQ_MIN_KEYWORD_OVERLAP and (best is None or overlap > best[0]):
            fact = _KEYWORDS.sub("", chunk.text).strip()
            best = (overlap, chunk.rule_id, fact)
    if best is None:
        return False, None, None
    return True, best[1], best[2]
