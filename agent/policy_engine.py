"""Deterministic policy evaluation with no I/O."""

from datetime import datetime

from pydantic import BaseModel, Field

from agent import policy_config as config
from agent.schemas import Resolution
from agent.state import Classification, PolicyResult


class PolicyEvidence(BaseModel):
    ticket_email: str | None = None
    order_email: str | None = None
    identity_verified: bool | None = None
    tracking_status: str | None = None
    days_since_scan: int | None = None
    days_since_delivery: int | None = None
    fulfillment_status: str | None = None
    financial_status: str | None = None
    order_total_cents: int | None = None
    refunded_amount_cents: int | None = None
    item_unused: bool | None = None
    original_packaging: bool | None = None
    shipping_address_confirmed: bool | None = None
    return_received: bool | None = None
    past_refund_count: int = 0
    prior_same_issue_contacts: int = 0
    requested_refund_cents: int | None = None
    inventory_available: bool | None = None
    exchange_item_unused: bool | None = None
    exchange_original_packaging: bool | None = None
    gift_order: bool = False
    promotion_eligible: bool | None = None
    promotion_applied: bool | None = None
    duplicate_charge_count: int = 0
    chargeback_open: bool = False
    legal_threat: bool = False
    subscription_active: bool | None = None
    vip_tier: str | None = None
    product_faq_supported: bool = False
    product_faq_answer: str | None = None
    required_unknowns: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)


def _result(resolution: Resolution, rule: str | list[str], reason: str, auto: bool = False,
            risks: list[str] | None = None) -> PolicyResult:
    return PolicyResult(resolution=resolution, rule_ids=rule if isinstance(rule, list) else [rule], reasons=[reason],
                        auto_approvable=auto, risk_flags=risks or [])


def _identity(e: PolicyEvidence) -> PolicyResult | None:
    mismatch = e.ticket_email is not None and e.order_email is not None and e.ticket_email.casefold() != e.order_email.casefold()
    if mismatch or e.identity_verified is False:
        return _result(Resolution.escalate, "ESC-3", "Ticket and order identity do not match.", risks=["identity_mismatch"])
    if e.identity_verified is not True:
        return _result(Resolution.escalate, "REF-1", "Customer identity could not be verified.", risks=["identity_unverified"])
    return None


def _fraud(e: PolicyEvidence) -> PolicyResult | None:
    if e.past_refund_count >= config.FRAUD_REFUND_COUNT:
        return _result(Resolution.escalate, ["ESC-2", "REF-4"],
                       f"{config.FRAUD_REFUND_COUNT} or more prior refunds require human review.",
                       risks=["repeat_refund_history"])
    return None


def _already_refunded(e: PolicyEvidence) -> PolicyResult | None:
    if e.financial_status != "refunded":
        return None
    mismatch = e.order_total_cents is not None and e.refunded_amount_cents is not None and e.order_total_cents != e.refunded_amount_cents
    if e.prior_same_issue_contacts >= config.REPEAT_CONTACT_ESCALATION_COUNT or mismatch:
        return _result(Resolution.escalate, "REF-3", "Already-refunded order has repeat contact or a refund amount discrepancy.",
                       risks=["already_refunded"])
    return _result(Resolution.reply_only, "REF-3", "The order is already refunded; do not issue another refund.",
                   risks=["already_refunded"])


def _repeat_contact(e: PolicyEvidence) -> PolicyResult | None:
    if e.prior_same_issue_contacts >= config.REPEAT_CONTACT_ESCALATION_COUNT:
        return _result(Resolution.escalate, "ESC-5",
                       f"The customer contacted support at least {config.REPEAT_CONTACT_ESCALATION_COUNT} times about this issue.",
                       risks=["repeat_contact"])
    return None


def _special_requests(e: PolicyEvidence, c: Classification) -> PolicyResult | None:
    intents = set(c.intents)
    exclusive = intents.intersection({"cancel", "refund", "partial_refund", "exchange", "address_change"})
    if len(exclusive) > 1:
        return _result(Resolution.escalate, "ESC-6", "The ticket requests conflicting actions that need clarification.",
                       risks=["conflicting_requested_actions"])
    if "non_english" in intents:
        return _result(Resolution.escalate, "INTL-3", "The request needs review by a language-capable support specialist.")
    if "legal_threat" in intents or e.legal_threat:
        return _result(Resolution.escalate, "CBK-3", "Legal threats must be handled by a human specialist.")
    if "chargeback" in intents or e.chargeback_open:
        return _result(Resolution.escalate, "CBK-2", "An open chargeback blocks automatic commerce actions.")
    if "partial_refund" in intents:
        return _result(Resolution.escalate, "REF-7", "The mock write adapter supports full refunds only; review the requested partial amount.")
    if "duplicate_charge" in intents or e.duplicate_charge_count >= config.DUPLICATE_CHARGE_COUNT:
        return _result(Resolution.escalate, "CBK-1", "Duplicate charges require payment reconciliation.")
    if intents.intersection({"subscription_cancel", "subscription_pause"}):
        if e.subscription_active is False:
            return _result(Resolution.reply_only, "SUB-1", "The subscription is already inactive.")
        return _result(Resolution.escalate, "SUB-3", "The mock has no subscription write integration; support must complete the request.")
    if "promotion" in intents:
        if e.promotion_eligible is True and e.promotion_applied is False:
            return _result(Resolution.reply_only, "PROM-2", "The verified promotion was not applied; explain the documented next step.")
        return _result(Resolution.escalate, "PROM-3", "Promotion eligibility or charge status is not verified.")
    if "product_question" in intents:
        if e.product_faq_supported and e.product_faq_answer:
            return _result(Resolution.reply_only, "FAQ-1", e.product_faq_answer)
        return _result(Resolution.escalate, "FAQ-2", "The approved product FAQ does not support an answer.")
    if "vip_request" in intents:
        if (e.vip_tier or "").lower() not in {"vip", "gold", "platinum"}:
            return _result(Resolution.escalate, "VIP-1", "VIP status is not verified.")
        return _result(Resolution.reply_only, "VIP-1", "Acknowledge the verified VIP request with priority routing; normal safeguards remain in force.")
    return None


def _exchange(e: PolicyEvidence, c: Classification) -> PolicyResult | None:
    if "exchange" not in c.intents:
        return None
    if e.days_since_delivery is None or e.exchange_item_unused is None or e.exchange_original_packaging is None:
        return _result(Resolution.escalate, "EXC-1", "Exchange eligibility evidence is incomplete.")
    if e.days_since_delivery > config.EXCHANGE_WINDOW_DAYS:
        return _result(Resolution.reply_only, "EXC-4", "The exchange request is outside the standard exchange window.")
    if not e.exchange_item_unused or not e.exchange_original_packaging:
        return _result(Resolution.reply_only, "EXC-1", "The item does not meet exchange condition requirements.")
    if e.inventory_available is False:
        return _result(Resolution.escalate, "EXC-2", "The requested exchange item is out of stock.")
    if e.inventory_available is not True:
        return _result(Resolution.escalate, "EXC-1", "Replacement inventory is not confirmed.")
    rule = "EXC-3" if e.gift_order else "EXC-1"
    return _result(Resolution.replace, rule, "Verified exchange is within policy and replacement stock is available.", auto=True)


def _unknown(e: PolicyEvidence, c: Classification) -> PolicyResult | None:
    if c.order_id is None:
        return _result(Resolution.escalate, "ESC-4", "No order ID is available to verify the request.", risks=["missing_order_id"])
    if e.required_unknowns or e.conflicts:
        details = e.conflicts + e.required_unknowns
        return _result(Resolution.escalate, "ESC-4", "Required evidence is unknown or conflicting: " + ", ".join(details),
                       risks=["incomplete_or_conflicting_evidence"])
    if e.order_total_cents is None or e.financial_status is None:
        return _result(Resolution.escalate, "ESC-4", "Order value or payment status is unknown.",
                       risks=["incomplete_order_evidence"])
    return None


def has_shipment_intent(classification: Classification) -> bool:
    """Require an explicit shipping-related request before applying shipment remedies."""
    return any(
        intent in config.SHIPMENT_INTENT_EXACT
        or any(intent.startswith(prefix) for prefix in config.SHIPMENT_INTENT_PREFIXES)
        for intent in classification.intents
    )


def _shipment(e: PolicyEvidence, c: Classification) -> PolicyResult | None:
    status, days = e.tracking_status, e.days_since_scan
    intents = set(c.intents)
    if status is None or not has_shipment_intent(c):
        return None
    if status == config.TRACKING_DELIVERED_DISPUTED:
        return _result(Resolution.escalate, "SHIP-6", "Delivery is disputed and needs review.", risks=["delivery_dispute"])
    if status == "porch_theft_reported":
        return _result(Resolution.escalate, "SHIP-8", "A reported porch theft requires delivery evidence review.", risks=["delivery_dispute"])
    if status == "customs_delay":
        if days is None or days >= config.CUSTOMS_ESCALATION_DAYS:
            return _result(Resolution.escalate, "INTL-2", "The customs delay requires carrier review.")
        return _result(Resolution.reply_only, "INTL-1", "Provide the latest customs tracking update without promising a delivery date.")
    if status == config.TRACKING_DELIVERED:
        # The delivery timestamp is not a carrier-scan outage. Continue to
        # return/refund/item-issue rules using days_since_delivery instead.
        return None
    if status == config.TRACKING_RETURNED_TO_SENDER:
        if "reship" not in intents:
            return _result(Resolution.reply_only, "SHIP-7", "The parcel was returned. Ask whether the customer wants it reshipped and confirm the shipping address first.",
                           risks=["reship_and_address_confirmation_required"])
        if e.shipping_address_confirmed is not True:
            return _result(Resolution.reply_only, "SHIP-7", "Confirm the shipping address with the customer before reshipping.",
                           risks=["address_confirmation_required"])
        if e.order_total_cents is not None and e.order_total_cents > config.AUTO_APPROVAL_CAP_CENTS:
            return _result(Resolution.escalate, "SHIP-4", "Returned shipment exceeds the automatic approval cap.", risks=["high_value"])
        return _result(Resolution.reship, "SHIP-7", "The customer confirmed the shipping address for reshipment.", auto=True)
    lost = status == config.TRACKING_LOST or (days is not None and days >= config.LOST_SCAN_DAYS)
    stuck = status == config.TRACKING_STUCK or (days is not None and days >= config.STUCK_SCAN_DAYS)
    if lost or stuck:
        if "replace" in intents:
            if e.shipping_address_confirmed is not True:
                return _result(Resolution.reply_only, "SHIP-2", "Confirm the shipping address with the customer before creating a replacement.",
                               risks=["address_confirmation_required"])
            if e.order_total_cents is not None and e.order_total_cents > config.AUTO_APPROVAL_CAP_CENTS:
                return _result(Resolution.escalate, "SHIP-4", "Shipment replacement exceeds the automatic approval cap.", risks=["high_value"])
            return _result(Resolution.replace, ["SHIP-1", "SHIP-2"],
                           "The customer requested a replacement and confirmed the shipping address.", auto=True)
        if lost and "refund" in intents:
            if e.order_total_cents is not None and e.order_total_cents > config.AUTO_APPROVAL_CAP_CENTS:
                return _result(Resolution.escalate, "SHIP-4", "Lost shipment refund exceeds the automatic approval cap.", risks=["high_value"])
            return _result(Resolution.refund, "SHIP-3",
                           f"The customer requested a refund for a parcel with no carrier scan for at least {config.LOST_SCAN_DAYS} days.", auto=True)
        return _result(Resolution.reply_only, "SHIP-5",
                       "Share the verified shipment status and ask the customer which remedy they want; no commerce action was requested.")
    if status == config.TRACKING_IN_TRANSIT and days is not None:
        return _result(Resolution.reply_only, "SHIP-5", "The parcel has a recent carrier scan and remains in transit.")
    return None


def _shipment_status_inquiry(e: PolicyEvidence, c: Classification) -> PolicyResult | None:
    """Answer a read-only shipping status question from confirmed order state."""
    intents = set(c.intents)
    if "where_is_order" not in intents:
        return None
    if intents.intersection({"refund", "partial_refund", "replace", "reship", "cancel", "address_change"}):
        return None
    if e.tracking_status in {"delivered_disputed", "porch_theft_reported", "customs_delay"}:
        return None
    if e.tracking_status is None:
        return None
    if e.tracking_status in {"processing", "label_created"} and e.fulfillment_status in {"unfulfilled", "pending"}:
        return _result(
            Resolution.reply_only,
            "SHIP-9",
            "The verified order is still being prepared and has no carrier movement to estimate.",
        )
    return _result(
        Resolution.reply_only,
        "SHIP-10",
        "Answer the status inquiry from the latest carrier evidence; do not initiate a remedy unless the customer requests one.",
    )


def _refund(e: PolicyEvidence) -> PolicyResult | None:
    if e.days_since_delivery is None:
        return None
    if e.days_since_delivery > config.RETURN_WINDOW_DAYS:
        return _result(Resolution.reply_only, ["REF-6", "RET-1"],
                       f"The request is outside the {config.RETURN_WINDOW_DAYS}-day refund window.")
    if e.return_received is not True:
        if e.return_received is False:
            return _result(Resolution.reply_only, "REF-8", "The item has not been received as a return; explain that a refund can be reviewed after the return arrives.",
                           risks=["return_not_received"])
        return _result(Resolution.escalate, "REF-8", "Return receipt is unverified; a specialist must verify the return before any refund.",
                       risks=["return_receipt_unverified"])
    if e.order_total_cents > config.AUTO_APPROVAL_CAP_CENTS:
        return _result(Resolution.escalate, ["ESC-1", "REF-2"], "Refund value exceeds the automatic approval cap.",
                       risks=["high_value"])
    return _result(Resolution.refund, ["REF-2", "REF-5"],
                   f"Delivered order is within {config.RETURN_WINDOW_DAYS} days and under the automatic cap.", auto=True)


def _return(e: PolicyEvidence, c: Classification) -> PolicyResult | None:
    if "return" not in c.intents:
        return None
    if e.days_since_delivery is None or e.item_unused is None or e.original_packaging is None:
        return _result(Resolution.escalate, "ESC-4", "Return eligibility evidence is incomplete.",
                       risks=["incomplete_return_evidence"])
    if e.days_since_delivery > config.RETURN_WINDOW_DAYS:
        return _result(Resolution.reply_only, ["RET-1", "REF-6"],
                       f"Return request is outside the {config.RETURN_WINDOW_DAYS}-day window.")
    if not e.item_unused or not e.original_packaging:
        return _result(Resolution.reply_only, "RET-2", "The item does not meet standard return condition requirements.")
    return _result(Resolution.reply_only, ["RET-1", "RET-2", "RET-3"],
                   "The return meets the time and condition requirements; customer pays return shipping.")


def _item_issue(e: PolicyEvidence, c: Classification) -> PolicyResult | None:
    intents = set(c.intents)
    wrong = "wrong_item" in intents
    if not (wrong or "damaged_item" in intents) or e.days_since_delivery is None:
        return None
    if e.days_since_delivery > config.DAMAGE_REPORT_WINDOW_DAYS:
        return _result(Resolution.escalate, "DAM-1", "Item issue was reported outside the 7-day window.")
    if e.order_total_cents > config.AUTO_APPROVAL_CAP_CENTS:
        return _result(Resolution.escalate, "DAM-3", "Item issue exceeds the automatic approval cap.", risks=["high_value"])
    if e.inventory_available is False:
        return _result(Resolution.escalate, "DAM-5", "No replacement stock is available; review an alternative with the customer.")
    rule = "DAM-4" if wrong else "DAM-2"
    reason = "Wrong item qualifies for one replacement." if wrong else "Verified damage qualifies for replacement."
    return _result(Resolution.replace, rule, reason, auto=True)


def _fulfillment(e: PolicyEvidence, c: Classification) -> PolicyResult | None:
    status = e.fulfillment_status
    if "cancel" in c.intents:
        if status is None:
            return None
        if status in {"unfulfilled", "pending"}:
            return _result(Resolution.cancel, "CAN-1", "Unfulfilled order may be cancelled.")
        return _result(Resolution.reply_only, "CAN-2", "Fulfilled order cannot be cancelled.")
    if "address_change" in c.intents:
        if status is None:
            return None
        if status in {"unfulfilled", "pending"}:
            return _result(Resolution.update_address, "CAN-4", "Unfulfilled order may receive an address update.")
        return _result(Resolution.escalate, "CAN-5", "Order is fulfilled; carrier contact or human review is needed.")
    return None


def evaluate_policy(evidence: PolicyEvidence, classification: Classification, *, now: datetime) -> PolicyResult:
    """Evaluate policy in safety-first order using caller-supplied time context."""
    _ = now
    for rule in (_identity, _fraud, _already_refunded, _repeat_contact):
        outcome = rule(evidence)
        if outcome is not None:
            return outcome
    unknown = _unknown(evidence, classification)
    if unknown is not None:
        return unknown
    special = _special_requests(evidence, classification)
    if special is not None:
        return special
    for outcome in (_shipment_status_inquiry(evidence, classification), _shipment(evidence, classification),
                    _fulfillment(evidence, classification),
                    _exchange(evidence, classification),
                    _item_issue(evidence, classification),
                    _return(evidence, classification),
                    _refund(evidence) if "refund" in classification.intents else None):
        if outcome is not None:
            return outcome
    return _result(Resolution.escalate, "ESC-4", "No policy rule safely resolves this request.",
                   risks=["unclassified_request"])
