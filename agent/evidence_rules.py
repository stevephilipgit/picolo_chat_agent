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
                         order_id: int | None) -> int:
    """Count how many times the CUSTOMER already contacted us about this order.

    The old logic counted *support replies* in ``messages[:-1]``. That (a) ignored
    customers who wrote repeatedly and were never answered - the exact scenario in
    the brief ("contacted support twice and nobody has helped me") - and (b) was off
    by one whenever the newest message was not the customer's.
    """
    messages = ticket.get("messages") or []
    customer_messages = sum(1 for m in messages if m.get("from") == "customer")
    prior = max(0, customer_messages - 1)  # the newest customer message is "now"
    for past in past_tickets:
        if not isinstance(past, dict) or past.get("id") == ticket.get("id"):
            continue
        if order_id is not None and past.get("order_id") != order_id:
            continue
        past_customer = sum(1 for m in (past.get("messages") or []) if m.get("from") == "customer")
        prior += max(1, past_customer)  # an earlier ticket is at least one contact
    return prior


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
