from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import tempfile

import pytest

from agent.policy_engine import PolicyEvidence, evaluate_policy
from agent.schemas import Resolution
from agent.state import Classification

NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


def ev(**changes):
    data = {
        "ticket_email": "a@example.com", "order_email": "a@example.com", "identity_verified": True,
        "order_total_cents": 5000, "financial_status": "paid", "fulfillment_status": "fulfilled",
        "tracking_status": None, "days_since_scan": None, "days_since_delivery": 5,
        "refunded_amount_cents": 5000, "return_received": True,
    }
    data.update(changes)
    return PolicyEvidence(**data)


def classify(*intents, order_id=1001):
    return Classification(intents=list(intents), order_id=order_id)


def run(evidence, classification):
    return evaluate_policy(evidence, classification, now=NOW)


@pytest.mark.parametrize(("changes", "intents", "resolution", "rule"), [
    ({"tracking_status": "in_transit", "days_since_scan": 1}, ["refund"], Resolution.reply_only, "SHIP-5"),
    ({"tracking_status": "stuck", "days_since_scan": 8}, ["refund"], Resolution.reply_only, "SHIP-5"),
    ({"tracking_status": "lost", "days_since_scan": 14}, ["refund"], Resolution.refund, "SHIP-3"),
    ({"tracking_status": "delivered_disputed"}, ["refund"], Resolution.escalate, "SHIP-6"),
    ({"tracking_status": "returned_to_sender"}, ["refund"], Resolution.reply_only, "SHIP-7"),
    ({"days_since_delivery": 10}, ["refund"], Resolution.refund, "REF-5"),
    ({"days_since_delivery": 31}, ["refund"], Resolution.reply_only, "REF-6"),
    ({"days_since_delivery": 2}, ["damaged_item"], Resolution.reply_only, "DAM-7"),
    ({"days_since_delivery": 2}, ["wrong_item"], Resolution.reply_only, "DAM-7"),
    ({"fulfillment_status": "unfulfilled"}, ["cancel"], Resolution.cancel, "CAN-1"),
    ({"fulfillment_status": "fulfilled"}, ["cancel"], Resolution.reply_only, "CAN-2"),
    ({"fulfillment_status": "unfulfilled"}, ["address_change"], Resolution.update_address, "CAN-4"),
    ({"fulfillment_status": "fulfilled"}, ["address_change"], Resolution.escalate, "CAN-5"),
    ({"financial_status": "refunded"}, ["refund"], Resolution.reply_only, "REF-3"),
    ({"financial_status": "refunded", "refunded_amount_cents": 4000}, ["refund"], Resolution.escalate, "REF-3"),
    ({"prior_same_issue_contacts": 2}, ["refund"], Resolution.escalate, "ESC-5"),
    ({"past_refund_count": 3}, ["refund"], Resolution.escalate, "ESC-2"),
    ({"tracking_status": "stuck", "days_since_scan": 8, "order_total_cents": 10001,
      "shipping_address_confirmed": True},
     ["replace"], Resolution.escalate, "SHIP-4"),
    ({"ticket_email": "x@example.com"}, ["refund"], Resolution.escalate, "ESC-3"),
])
def test_policy_scenarios(changes, intents, resolution, rule):
    result = run(ev(**changes), classify(*intents))
    assert result.resolution == resolution
    assert rule in result.rule_ids


@pytest.mark.parametrize("tracking_status", ["processing", "label_created"])
def test_unfulfilled_shipping_status_inquiry_is_answerable_without_eta(tracking_status):
    result = run(
        ev(fulfillment_status="unfulfilled", tracking_status=tracking_status,
           days_since_delivery=None, days_since_scan=None),
        classify("where_is_order"),
    )
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["SHIP-9"]
    assert "no carrier movement" in result.reasons[0]


def test_read_only_status_inquiry_does_not_require_payment_or_order_total():
    result = run(
        ev(fulfillment_status="unfulfilled", tracking_status="processing",
           financial_status=None, order_total_cents=None, days_since_delivery=None,
           days_since_scan=None),
        classify("where_is_order"),
    )
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["SHIP-9"]


def test_read_only_refund_status_inquiry_does_not_escalate_or_repeat_refund():
    result = run(ev(financial_status="refunded", prior_same_issue_contacts=3,
                    refunded_amount_cents=None, conflicts=["order is marked refunded but has no amount"],
                    required_unknowns=["refunded_amount"]), classify("refund_status"))
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["REF-9"]
    assert "refund_status_inquiry" in result.risk_flags


def test_status_recheck_is_answerable_while_porch_theft_handoff_stays_open():
    status = run(ev(tracking_status="porch_theft_reported"), classify("where_is_order"))
    theft = run(ev(tracking_status="porch_theft_reported"), classify("porch_theft"))
    assert status.resolution == Resolution.reply_only
    assert "delivery_review_pending" in status.risk_flags
    assert theft.resolution == Resolution.escalate
    assert theft.rule_ids == ["SHIP-8"]


@pytest.mark.parametrize("tracking_status", ["stuck", "lost", "returned_to_sender"])
def test_status_only_question_never_initiates_a_shipping_remedy(tracking_status):
    result = run(ev(fulfillment_status="fulfilled", tracking_status=tracking_status,
                    days_since_delivery=None, days_since_scan=20), classify("where_is_order"))
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["SHIP-10"]


@pytest.mark.parametrize("tracking_status", ["in_transit", "shipped", None])
def test_delivery_estimate_is_read_only_even_when_eta_or_tracking_status_is_missing(tracking_status):
    result = run(ev(tracking_status=tracking_status, financial_status=None, order_total_cents=None,
                    required_unknowns=[]), classify("delivery_estimate"))
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["SHIP-11"]


def test_delivery_estimate_without_order_context_asks_for_order_instead_of_handing_off():
    result = run(ev(required_unknowns=[], account_authenticated=True, candidate_order_ids=[1001]),
                 classify("delivery_estimate", order_id=None))
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["ACC-ORD-2"]
    assert "order_selection_required" in result.risk_flags


def test_delivery_estimate_preserves_identity_gate():
    result = run(ev(identity_verified=False), classify("delivery_estimate"))
    assert result.resolution == Resolution.escalate
    assert result.rule_ids == ["ESC-3"]


def test_customer_must_choose_between_refund_and_replacement_before_any_action():
    result = run(ev(order_total_cents=None, financial_status=None, required_unknowns=["order_total"]),
                 classify("refund", "replace"))
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["COM-1"]
    assert result.risk_flags == ["remedy_choice_required"]


def test_repeated_replacement_preference_is_read_only():
    result = run(ev(), classify("replacement_followup"))
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["DAM-8"]
    assert result.risk_flags == ["replacement_already_submitted"]




def test_sample_ticket_expected_resolution_is_explicit():
    # SHIP-2 would recommend a replacement; ESC-5 takes priority after two prior contacts.
    result = run(ev(tracking_status="stuck", days_since_scan=8, prior_same_issue_contacts=2),
                 classify("refund"))
    assert result.resolution == Resolution.escalate
    assert result.rule_ids == ["ESC-5"]


def test_seeded_sample_ticket_expected_resolution():
    from fastapi.testclient import TestClient
    from mock_server.main import app
    from mock_server.seed import seed_database

    with tempfile.TemporaryDirectory() as temp_dir:
        database = Path(temp_dir) / "seed.db"
        seed_database(str(database))
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("DATABASE_PATH", str(database))
            with TestClient(app) as client:
                ticket = client.get("/gorgias/tickets/5001").json()
                order = client.get(f"/shopify/orders/{ticket['order_id']}").json()
                tracking = client.get(f"/carrier/tracking/{order['tracking_number']}").json()
        contacts = sum(message["from"] == "support" for message in ticket["messages"])
        cents = int(Decimal(order["total_price"]) * 100)
        result = run(ev(ticket_email=ticket["email"], order_email=order["email"],
                        identity_verified=True, tracking_status=tracking["status"],
                        days_since_scan=8, order_total_cents=cents,
                        prior_same_issue_contacts=contacts),
                     classify("refund", order_id=order["id"]))
    # Two past support contacts hit ESC-5, as stated in the written policy.
    assert result.resolution == Resolution.escalate
    assert result.rule_ids == ["ESC-5"]


def test_safety_priority_identity_then_fraud_then_refund_history():
    result = run(ev(ticket_email="wrong@example.com", past_refund_count=4, financial_status="refunded"),
                 classify("refund"))
    assert result.resolution == Resolution.escalate
    assert result.rule_ids == ["ESC-3"]
    result = run(ev(past_refund_count=4, financial_status="refunded"), classify("refund"))
    assert result.rule_ids == ["ESC-2", "REF-4"]


@pytest.mark.parametrize(("evidence", "classification"), [
    (ev(), classify("refund", order_id=None)),
    (ev(conflicts=["email"]), classify("refund")),
    (ev(required_unknowns=["tracking"]), classify("refund")),
    (ev(identity_verified=None), classify("refund")),
])
def test_unknown_or_missing_evidence_escalates(evidence, classification):
    assert run(evidence, classification).resolution == Resolution.escalate


def test_already_refunded_escalates_on_repeat_contacts():
    result = run(ev(financial_status="refunded", prior_same_issue_contacts=2), classify("refund"))
    assert result.resolution == Resolution.escalate
    assert "already_refunded" in result.risk_flags


def test_high_value_is_not_auto_approvable():
    result = run(ev(days_since_delivery=2, order_total_cents=10001), classify("refund"))
    assert result.resolution == Resolution.escalate
    assert result.auto_approvable is False
    assert "high_value" in result.risk_flags


@pytest.mark.parametrize(("changes", "intents", "expected", "rule"), [
    ({"tracking_status": "in_transit", "days_since_scan": 6}, ["refund"], Resolution.reply_only, "SHIP-5"),
    ({"tracking_status": "in_transit", "days_since_scan": 7}, ["refund"], Resolution.reply_only, "SHIP-5"),
    ({"tracking_status": "in_transit", "days_since_scan": 13}, ["refund"], Resolution.reply_only, "SHIP-5"),
    ({"tracking_status": "in_transit", "days_since_scan": 14}, ["refund"], Resolution.refund, "SHIP-3"),
    ({"days_since_delivery": 30}, ["refund"], Resolution.refund, "REF-5"),
    ({"days_since_delivery": 31}, ["refund"], Resolution.reply_only, "REF-6"),
    ({"order_total_cents": 10000}, ["refund"], Resolution.refund, "REF-5"),
    ({"order_total_cents": 10001}, ["refund"], Resolution.escalate, "ESC-1"),
    ({"days_since_delivery": 7}, ["damaged_item"], Resolution.reply_only, "DAM-7"),
    ({"days_since_delivery": 8}, ["damaged_item"], Resolution.escalate, "DAM-1"),
    ({"prior_same_issue_contacts": 1}, ["refund"], Resolution.refund, "REF-5"),
    ({"prior_same_issue_contacts": 2}, ["refund"], Resolution.escalate, "ESC-5"),
    ({"past_refund_count": 2}, ["refund"], Resolution.refund, "REF-5"),
    ({"past_refund_count": 3}, ["refund"], Resolution.escalate, "ESC-2"),
])
def test_policy_threshold_boundaries(changes, intents, expected, rule):
    outcome = run(ev(**changes), classify(*intents))
    assert outcome.resolution == expected
    assert rule in outcome.rule_ids


def test_return_condition_evidence():
    eligible = ev(item_unused=True, original_packaging=True, days_since_delivery=10)
    outcome = run(eligible, classify("return"))
    assert outcome.resolution == Resolution.reply_only
    assert outcome.rule_ids == ["RET-1", "RET-2", "RET-3"]
    not_eligible = run(ev(item_unused=False, original_packaging=True), classify("return"))
    assert not_eligible.rule_ids == ["RET-2"]


def test_old_delivery_is_not_misclassified_as_a_lost_shipment():
    result = run(ev(tracking_status="delivered", days_since_scan=45, days_since_delivery=45,
                    item_unused=True, original_packaging=True), classify("return"))
    assert result.resolution == Resolution.reply_only
    assert "RET-1" in result.rule_ids


@pytest.mark.parametrize(("changes", "intents", "resolution", "rule"), [
    ({"requested_refund_cents": 2500}, ["partial_refund"], Resolution.escalate, "REF-7"),
    ({"days_since_delivery": 4, "exchange_item_unused": True,
      "exchange_original_packaging": True, "inventory_available": True,
      "requested_exchange_product_id": 2, "exchange_inventory_available": True},
     ["exchange"], Resolution.replace, "EXC-1"),
    ({"days_since_delivery": 4, "exchange_item_unused": True,
      "exchange_original_packaging": True, "inventory_available": False,
      "requested_exchange_product_id": 2, "exchange_inventory_available": False},
     ["exchange"], Resolution.escalate, "EXC-2"),
    ({"days_since_delivery": 4, "exchange_item_unused": True,
      "exchange_original_packaging": True, "inventory_available": True, "gift_order": True,
      "requested_exchange_product_id": 2, "exchange_inventory_available": True},
     ["exchange"], Resolution.replace, "EXC-3"),
    ({"inventory_available": False, "days_since_delivery": 2},
     ["damaged_item"], Resolution.escalate, "DAM-5"),
    ({"subscription_active": True}, ["subscription_cancel"], Resolution.escalate, "SUB-3"),
    ({"promotion_eligible": True, "promotion_applied": False},
     ["promotion"], Resolution.reply_only, "PROM-2"),
    ({"duplicate_charge_count": 2}, ["refund"], Resolution.escalate, "CBK-1"),
    ({"gift_order": True, "days_since_delivery": 5, "exchange_item_unused": True,
      "exchange_original_packaging": True, "inventory_available": True,
      "requested_exchange_product_id": 2, "exchange_inventory_available": True},
     ["exchange"], Resolution.replace, "EXC-3"),
    ({"tracking_status": "customs_delay", "days_since_scan": 5},
     ["international_shipping"], Resolution.reply_only, "INTL-1"),
    ({"tracking_status": "porch_theft_reported"}, ["shipping_issue"], Resolution.escalate, "SHIP-8"),
    ({"legal_threat": True}, ["refund"], Resolution.escalate, "CBK-3"),
    ({"product_faq_supported": True, "product_faq_answer": "Approved material fact."},
     ["product_question"], Resolution.reply_only, "FAQ-1"),
    ({}, ["cancel", "refund"], Resolution.escalate, "ESC-6"),
    ({}, ["non_english"], Resolution.escalate, "INTL-3"),
    ({"vip_tier": "gold"}, ["vip_request"], Resolution.reply_only, "VIP-1"),
])
def test_extended_policy_cases(changes, intents, resolution, rule):
    result = run(ev(**changes), classify(*intents))
    assert result.resolution == resolution
    assert rule in result.rule_ids


@pytest.mark.parametrize(("changes", "intents", "expected", "rule"), [
    ({"days_since_delivery": 31, "item_unused": True, "original_packaging": True},
     ["return"], Resolution.reply_only, "RET-1"),
    ({"tracking_status": "customs_delay", "days_since_scan": 14},
     ["international_shipping"], Resolution.escalate, "INTL-2"),
    ({"promotion_eligible": None, "promotion_applied": None},
     ["promotion"], Resolution.escalate, "PROM-3"),
    ({"chargeback_open": True}, ["refund"], Resolution.escalate, "CBK-2"),
    ({"vip_tier": None}, ["vip_request"], Resolution.escalate, "VIP-1"),
    ({"subscription_active": False}, ["subscription_pause"], Resolution.reply_only, "SUB-1"),
])
def test_extended_policy_boundaries(changes, intents, expected, rule):
    result = run(ev(**changes), classify(*intents))
    assert result.resolution == expected
    assert rule in result.rule_ids


def test_engine_is_pure_and_idempotent():
    evidence = ev(tracking_status="stuck", days_since_scan=8)
    classification = classify("refund")
    original = evidence.model_dump()
    first = run(evidence, classification)
    second = run(evidence, classification)
    assert first == second
    assert evidence.model_dump() == original


def test_engine_has_no_network_or_llm_imports():
    from pathlib import Path
    import ast

    source = Path(__file__).parents[1] / "agent" / "policy_engine.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    imports = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imports |= {
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert not imports.intersection({"httpx", "requests", "openai", "langchain", "langgraph"})


def test_policy_rule_references_exist_in_markdown():
    import re

    project = Path(__file__).parents[1]
    source_ids = set()
    for source in (project / "agent").rglob("*.py"):
        source_ids.update(re.findall(r"\b[A-Z]{3,4}-\d+\b", source.read_text(encoding="utf-8")))
    policy_ids = set()
    for path in (project / "mock_server" / "data" / "policies").glob("*.md"):
        policy_ids.update(re.findall(r"\b[A-Z]{3,4}-\d+\b", path.read_text(encoding="utf-8")))
    assert source_ids <= policy_ids


def test_verified_account_order_list_and_read_only_questions_do_not_escalate_for_missing_order():
    listed = run(ev(account_authenticated=True, past_refund_count=4, prior_same_issue_contacts=3),
                 classify("list_orders", order_id=None))
    assert listed.resolution == Resolution.reply_only
    assert listed.rule_ids == ["ACC-ORD-1"]

    faq = run(ev(account_authenticated=True, past_refund_count=4, product_faq_supported=True,
                 product_faq_answer="Approved product fact."),
              classify("product_question", order_id=None))
    assert faq.resolution == Resolution.reply_only


def test_cancelled_order_refund_obeys_can3_and_existing_cap():
    eligible = run(ev(cancelled=True, order_status="cancelled", order_total_cents=7500,
                      financial_status="paid", days_since_delivery=None, return_received=None),
                   classify("refund"))
    assert eligible.resolution == Resolution.refund
    assert eligible.rule_ids == ["CAN-3"]
    assert eligible.auto_approvable is True

    over_cap = run(ev(cancelled=True, order_status="cancelled", order_total_cents=18800,
                       financial_status="paid", days_since_delivery=None, return_received=None),
                   classify("refund"))
    assert over_cap.resolution == Resolution.escalate
    assert over_cap.rule_ids == ["CAN-3", "ESC-1"]
    assert "cancelled_refund_approval_required" in over_cap.risk_flags

    already_refunded = run(ev(cancelled=True, order_status="cancelled", financial_status="refunded",
                               order_total_cents=7500, refunded_amount_cents=7500), classify("refund"))
    assert already_refunded.resolution == Resolution.reply_only
    assert already_refunded.rule_ids == ["REF-3"]


def test_verified_account_asks_customer_to_select_one_of_multiple_orders():
    result = run(ev(account_authenticated=True, candidate_order_ids=[1001, 1002]),
                 classify("exchange", order_id=None))
    assert result.resolution == Resolution.reply_only
    assert result.risk_flags == ["order_selection_required"]


def test_signed_in_customer_cannot_read_an_order_owned_by_another_account():
    result = run(ev(account_authenticated=True, requested_order_owned=False,
                    candidate_order_ids=[1002, 1051]),
                 classify("where_is_order", order_id=1001))
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["ACC-ORD-6"]
    assert result.risk_flags == ["order_not_owned"]


def test_stuck_shipment_replacement_requires_request_and_address_confirmation():
    # SHIP-1/SHIP-2: stuck shipment under auto-approval cap recommends replacement
    evidence = PolicyEvidence(
        ticket_email="customer@example.com", order_email="customer@example.com",
        identity_verified=True, tracking_status="stuck", days_since_scan=8,
        order_total_cents=5000, fulfillment_status="fulfilled", financial_status="paid",
        past_refund_count=0, prior_same_issue_contacts=0,
    )
    refund_request = Classification(intents=["refund"], order_id=1001)
    result = evaluate_policy(evidence, refund_request, now=NOW)
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["SHIP-5"]

    replacement_request = Classification(intents=["replace"], order_id=1001)
    awaiting_confirmation = evaluate_policy(evidence, replacement_request, now=NOW)
    assert awaiting_confirmation.resolution == Resolution.reply_only
    assert awaiting_confirmation.rule_ids == ["SHIP-2"]
    assert "address_confirmation_required" in awaiting_confirmation.risk_flags

    confirmed = evidence.model_copy(update={"shipping_address_confirmed": True})
    approved = evaluate_policy(confirmed, replacement_request, now=NOW)
    assert approved.resolution == Resolution.replace
    assert approved.auto_approvable is True


def test_unrelated_ticket_on_stuck_order_never_triggers_a_remedy():
    for intent in ("other", "compliment", "opening_hours_question"):
        result = run(ev(tracking_status="stuck", days_since_scan=8), classify(intent))
        assert result.resolution in {Resolution.reply_only, Resolution.escalate}
        assert result.auto_approvable is False
        assert result.resolution not in {Resolution.replace, Resolution.reship, Resolution.refund}


def test_returned_parcel_reship_requires_confirmed_address():
    evidence = ev(tracking_status="returned_to_sender")
    request = classify("reship")
    waiting = run(evidence, request)
    assert waiting.resolution == Resolution.reply_only
    assert "address_confirmation_required" in waiting.risk_flags
    confirmed = run(evidence.model_copy(update={"shipping_address_confirmed": True}), request)
    assert confirmed.resolution == Resolution.reship
    assert confirmed.auto_approvable is True


@pytest.mark.parametrize("return_received", [None, False])
def test_delivered_refund_requires_verified_return_receipt(return_received):
    result = run(ev(return_received=return_received), classify("refund"))
    assert result.rule_ids == ["REF-8"]
    assert "return_not_received" in result.risk_flags or "return_receipt_unverified" in result.risk_flags
    assert result.resolution in {Resolution.reply_only, Resolution.escalate}


def test_returned_item_can_be_refunded_within_window_and_cap():
    result = run(ev(return_received=True), classify("refund"))
    assert result.resolution == Resolution.refund
    assert result.auto_approvable is True
    assert "REF-5" in result.rule_ids
