from datetime import datetime, timezone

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
        "refunded_amount_cents": 5000,
    }
    data.update(changes)
    return PolicyEvidence(**data)


def classify(*intents, order_id=1001):
    return Classification(intents=list(intents), order_id=order_id)


def run(evidence, classification):
    return evaluate_policy(evidence, classification, now=NOW)


@pytest.mark.parametrize(("changes", "intents", "resolution", "rule"), [
    ({"tracking_status": "in_transit", "days_since_scan": 1}, ["refund"], Resolution.reply_only, "SHIP-5"),
    ({"tracking_status": "stuck", "days_since_scan": 8}, ["refund"], Resolution.replace, "SHIP-2"),
    ({"tracking_status": "lost", "days_since_scan": 14}, ["refund"], Resolution.refund, "SHIP-3"),
    ({"tracking_status": "delivered_disputed"}, ["refund"], Resolution.escalate, "SHIP-6"),
    ({"tracking_status": "returned_to_sender"}, ["refund"], Resolution.reship, "SHIP-7"),
    ({"days_since_delivery": 10}, ["refund"], Resolution.refund, "REF-5"),
    ({"days_since_delivery": 31}, ["refund"], Resolution.reply_only, "REF-6"),
    ({"days_since_delivery": 2}, ["damaged_item"], Resolution.replace, "DAM-2"),
    ({"days_since_delivery": 2}, ["wrong_item"], Resolution.replace, "DAM-4"),
    ({"fulfillment_status": "unfulfilled"}, ["cancel"], Resolution.cancel, "CAN-1"),
    ({"fulfillment_status": "fulfilled"}, ["cancel"], Resolution.reply_only, "CAN-2"),
    ({"fulfillment_status": "unfulfilled"}, ["address_change"], Resolution.update_address, "CAN-4"),
    ({"fulfillment_status": "fulfilled"}, ["address_change"], Resolution.escalate, "CAN-5"),
    ({"financial_status": "refunded"}, ["refund"], Resolution.reply_only, "REF-3"),
    ({"financial_status": "refunded", "refunded_amount_cents": 4000}, ["refund"], Resolution.escalate, "REF-3"),
    ({"prior_same_issue_contacts": 2}, ["refund"], Resolution.escalate, "ESC-5"),
    ({"past_refund_count": 3}, ["refund"], Resolution.escalate, "ESC-2"),
    ({"tracking_status": "stuck", "days_since_scan": 8, "order_total_cents": 10001},
     ["refund"], Resolution.escalate, "SHIP-4"),
    ({"ticket_email": "x@example.com"}, ["refund"], Resolution.escalate, "ESC-3"),
])
def test_policy_scenarios(changes, intents, resolution, rule):
    result = run(ev(**changes), classify(*intents))
    assert result.resolution == resolution
    assert rule in result.rule_ids


def test_sample_ticket_expected_resolution_is_explicit():
    # SHIP-2 would recommend a replacement; ESC-5 takes priority after two prior contacts.
    result = run(ev(tracking_status="stuck", days_since_scan=8, prior_same_issue_contacts=2),
                 classify("refund"))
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
    ({"tracking_status": "in_transit", "days_since_scan": 7}, ["refund"], Resolution.replace, "SHIP-2"),
    ({"tracking_status": "in_transit", "days_since_scan": 13}, ["refund"], Resolution.replace, "SHIP-2"),
    ({"tracking_status": "in_transit", "days_since_scan": 14}, ["refund"], Resolution.refund, "SHIP-3"),
    ({"days_since_delivery": 30}, ["refund"], Resolution.refund, "REF-5"),
    ({"days_since_delivery": 31}, ["refund"], Resolution.reply_only, "REF-6"),
    ({"order_total_cents": 10000}, ["refund"], Resolution.refund, "REF-5"),
    ({"order_total_cents": 10001}, ["refund"], Resolution.escalate, "ESC-1"),
    ({"days_since_delivery": 7}, ["damaged_item"], Resolution.replace, "DAM-2"),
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
