"""Single source for numeric and categorical policy thresholds."""

STUCK_SCAN_DAYS = 7
LOST_SCAN_DAYS = 14
AUTO_APPROVAL_CAP_CENTS = 10_000
RETURN_WINDOW_DAYS = 30
DAMAGE_REPORT_WINDOW_DAYS = 7
REPEAT_CONTACT_ESCALATION_COUNT = 2
FRAUD_REFUND_COUNT = 3
EXCHANGE_WINDOW_DAYS = 30
CUSTOMS_ESCALATION_DAYS = 14
DUPLICATE_CHARGE_COUNT = 2
HIGH_VALUE_CENTS = AUTO_APPROVAL_CAP_CENTS
FAQ_MIN_KEYWORD_OVERLAP = 1
SHIPMENT_INTENT_EXACT = frozenset({
    "where_is_order", "shipping_issue", "refund", "replace", "reship",
    "delivery_dispute", "porch_theft", "international_shipping",
})
SHIPMENT_INTENT_PREFIXES = ("shipment_", "shipping_")
TRACKING_IN_TRANSIT = "in_transit"
TRACKING_DELIVERED = "delivered"
TRACKING_STUCK = "stuck"
TRACKING_LOST = "lost"
TRACKING_DELIVERED_DISPUTED = "delivered_disputed"
TRACKING_RETURNED_TO_SENDER = "returned_to_sender"
TRACKING_CUSTOMS_DELAY = "customs_delay"
