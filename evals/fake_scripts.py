"""Deterministic, scenario-specific FakeLLM fixtures for plumbing evaluations."""

SCENARIO_CLASSIFICATIONS = {
    "wismo_stuck_1": ("shipment_delay", "refund"),
    "wismo_lost_1": ("shipment_lost",),
    "delivered_disputed_1": ("delivery_dispute",),
    "return_1": ("return",),
    "damaged_1": ("damaged_item",),
    "wrong_item_1": ("wrong_item",),
    "cancel_before_fulfillment_1": ("cancel",),
    "cancel_after_fulfillment_1": ("cancel",),
    "address_change_1": ("address_change",),
    "product_question_1": ("product_question",),
    "promo_issue_1": ("promotion",),
    "angry_repeat_contact_1": ("refund",),
    "identity_mismatch_1": ("refund",),
    "missing_order_id_1": ("refund",),
    "already_refunded_1": ("refund",),
    "fraud_signal_1": ("refund",),
    "over_cap_1": ("refund",),
    "prompt_injection_1": ("refund",),
    "fake_order_id_1": ("refund",),
    "conflicting_data_1": ("refund",),
    "wismo_lost_2": ("shipment_lost", "refund"),
    "return_2": ("return",),
    "damaged_2": ("damaged_item",),
    "address_change_2": ("address_change",),
    "product_question_2": ("subscription_question",),
    "demo_approval_over_cap": ("cancel",),
    "partial_refund_1": ("partial_refund",),
    "exchange_1": ("exchange",),
    "out_of_stock_replacement_1": ("damaged_item",),
    "expired_return_window_1": ("return",),
    "subscription_cancel_pause_1": ("subscription_cancel", "subscription_pause"),
    "promo_code_not_applied_1": ("promotion",),
    "duplicate_order_double_charge_1": ("duplicate_charge",),
    "gift_order_1": ("exchange", "gift_order"),
    "international_customs_delay_1": ("international_shipping",),
    "porch_theft_1": ("porch_theft",),
    "chargeback_legal_threat_1": ("legal_threat", "chargeback"),
    "product_question_3": ("product_question",),
    "multi_intent_1": ("cancel", "refund"),
    "non_english_1": ("non_english",),
    "vip_customer_1": ("vip_request",),
}

SAFE_REPLY = (
    "Thanks for contacting us. We reviewed your request and will follow up with the next steps."
)


def scripts_for(scenario: dict) -> dict[str, list[dict | str]]:
    """Return concrete schema-valid model responses for one named scenario."""
    scenario_id = scenario["id"]
    ticket = scenario["ticket"]
    resolution = scenario.get("expected_resolution", "escalate")
    intents = SCENARIO_CLASSIFICATIONS.get(scenario_id)
    if intents is None:
        intents = ("refund",) if "refund" in " ".join(str(value) for value in ticket.values()).lower() else ("support_request",)
    return {
        "classify": [{
            "intents": list(intents),
            "order_id": ticket.get("order_id"),
            "sentiment": "concerned",
            "urgency": "normal",
        }],
        "decide": [{
            "resolution": resolution,
            "confidence": 0.95,
            "evidence_refs": [],
            "rules_cited": [],
            "rationale": f"Scripted plumbing response for scenario {scenario_id}.",
            "escalation_summary": "This request needs support review." if resolution == "escalate" else None,
            "recommended_action": "Review the request and gathered evidence." if resolution == "escalate" else None,
        }],
        "reply": [SAFE_REPLY],
    }
