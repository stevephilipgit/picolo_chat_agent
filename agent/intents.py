"""Closed intent vocabulary shared by the classifier, investigation and policy engine.

The policy engine and the investigation planner only understand these labels. Before
this module existed the classifier prompt never listed them, so a real model would
invent labels such as "order_status_inquiry" and nearly every ticket would silently
fall through to a generic escalation (audit D-07).
"""
from __future__ import annotations

import re

INTENT_DESCRIPTIONS: dict[str, str] = {
    "greeting": "a brief greeting with no separate support request",
    "acknowledgement": "thanks or a brief acknowledgement with no separate request",
    "human_request": "explicitly asks to speak with a human support representative",
    "list_orders": "asks to see their recent orders or order history",
    "where_is_order": "asks where the order is / tracking / delivery status and requests no remedy",
    "delivery_estimate": "asks when or how soon an order is expected to arrive; informational only, no remedy",
    "shipping_issue": "parcel is late, stuck, lost or missing and the customer wants it fixed",
    "delivery_dispute": "tracking says delivered but the customer says they did not receive it",
    "porch_theft": "parcel was delivered and then stolen",
    "international_shipping": "customs, duties or cross-border delivery problems",
    "refund": "wants their money back (full refund)",
    "refund_status": "asks whether an existing refund was processed; no new refund requested",
    "partial_refund": "wants only part of the money back",
    "return": "wants to send an item back",
    "exchange": "wants a different size/colour/item instead",
    "damaged_item": "item arrived damaged or defective",
    "wrong_item": "received a different item than ordered",
    "replace": "explicitly asks for a replacement or reshipment",
    "cancel": "wants the order cancelled",
    "address_change": "wants to change the delivery address",
    "promotion": "discount code or promotion problem",
    "duplicate_charge": "was charged twice",
    "chargeback": "mentions a bank dispute or chargeback",
    "legal_threat": "threatens legal action",
    "subscription_cancel": "wants to cancel a subscription",
    "subscription_pause": "wants to pause a subscription",
    "product_question": "asks a question about the product itself (size, material, care, warranty)",
    "vip_request": "claims VIP/loyalty status and asks for special treatment",
    "non_english": "message is not written in English",
    "other": "none of the above",
}
CANONICAL = frozenset(INTENT_DESCRIPTIONS)

_SYNONYMS: dict[str, str] = {
    "recent_orders": "list_orders", "order_history": "list_orders", "show_orders": "list_orders",
    "wismo": "where_is_order", "order_status": "where_is_order", "order_status_inquiry": "where_is_order",
    "tracking": "where_is_order", "tracking_inquiry": "where_is_order", "where_is_my_order": "where_is_order",
    "shipment_delay": "shipping_issue", "shipment_lost": "shipping_issue", "delayed_shipment": "shipping_issue",
    "delivery_delay": "shipping_issue", "late_delivery": "shipping_issue", "late_order": "shipping_issue",
    "lost_package": "shipping_issue", "missing_package": "shipping_issue", "package_not_arrived": "shipping_issue",
    "stuck_shipment": "shipping_issue", "shipping_delay": "shipping_issue",
    "refund_request": "refund", "money_back": "refund", "cancel_order": "cancel", "order_cancellation": "cancel",
    "cancellation": "cancel", "change_address": "address_change", "update_address": "address_change",
    "damaged": "damaged_item", "defective_item": "damaged_item", "broken_item": "damaged_item",
    "wrong_item_received": "wrong_item", "incorrect_item": "wrong_item", "return_request": "return",
    "exchange_request": "exchange", "replacement": "replace", "reship": "replace", "replace_item": "replace",
    "discount": "promotion", "promo": "promotion", "promo_code": "promotion", "coupon": "promotion",
    "double_charge": "duplicate_charge", "charged_twice": "duplicate_charge", "dispute": "chargeback",
    "lawsuit": "legal_threat", "legal": "legal_threat", "cancel_subscription": "subscription_cancel",
    "pause_subscription": "subscription_pause", "product_inquiry": "product_question",
    "product_info": "product_question", "vip": "vip_request", "delivered_not_received": "delivery_dispute",
    "not_received": "delivery_dispute", "stolen_package": "porch_theft", "customs": "international_shipping",
}
MAX_INTENTS = 4


def normalize_intents(raw: list[str] | None) -> list[str]:
    """Map free-form model labels onto the closed vocabulary; unknown labels are dropped."""
    result: list[str] = []
    for item in raw or []:
        label = re.sub(r"[^a-z0-9]+", "_", str(item).strip().lower()).strip("_")
        label = _SYNONYMS.get(label, label)
        if label not in CANONICAL and label.startswith(("shipment", "shipping", "parcel", "package")):
            label = "shipping_issue"
        if label in CANONICAL and label != "other" and label not in result:
            result.append(label)
    return result[:MAX_INTENTS] or ["other"]


def vocabulary_prompt() -> str:
    lines = "\n".join(f"- {name}: {text}" for name, text in INTENT_DESCRIPTIONS.items())
    return (
        "Allowed intents (use ONLY these exact lowercase labels; choose every one that applies, at most 4):\n"
        f"{lines}"
    )
