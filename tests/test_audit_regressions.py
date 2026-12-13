from datetime import datetime, timezone

from agent.intents import normalize_intents
from agent.evidence_rules import count_prior_contacts
from agent.llm import FakeLLM, ModelSettings
from agent.nodes.classify import classify
from agent.nodes.services import NodeServices
from agent.nodes.linter import LintContext, lint_reply
from agent.nodes.policy import policy
from agent.policy_engine import PolicyEvidence, evaluate_policy
from agent.schemas import Resolution
from agent.state import (
    AgentState, Classification, EvidenceBundle, EvidenceFact, IdentityEvidence,
    NormalizedTicket, PolicyChunk, TicketState,
)

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


def policy_state(*, intents, body, ticket_order_id=1001, classified_order_id=1001,
                 messages=None, order=None, tracking=None, chunks=None):
    order = order or {
        "id": 1001, "email": "customer@example.com", "total_price_cents": 5000,
        "financial_status": "paid", "fulfillment_status": "fulfilled",
        "tracking_status": "delivered", "return_received": True,
    }
    return AgentState(
        ticket=TicketState(
            raw={"id": 9001, "customer_id": 7, "email": "customer@example.com",
                 "order_id": ticket_order_id,
                 "messages": messages or [{"from": "customer", "body": body}]},
            normalized=NormalizedTicket(subject="Question", body=body,
                                        email="customer@example.com", channel="email"),
        ),
        classification=Classification(intents=intents, order_id=classified_order_id),
        identity=IdentityEvidence(verified=True, reason="matched customer and order"),
        evidence=EvidenceBundle(
            orders=[EvidenceFact(source_ref="shopify:/orders/1001", value=order)],
            tracking=EvidenceFact(source_ref="carrier:/tracking/MOCK1001", value=tracking)
            if tracking is not None else None,
            past_tickets=[], policy_chunks=chunks or [], resolved_order_id=1001,
        ),
    )


def test_policy_counts_prior_customer_messages_not_support_replies():
    messages = [
        {"from": "customer", "body": "Still waiting."},
        {"from": "customer", "body": "Any news?"},
        {"from": "customer", "body": "Third time asking."},
    ]
    state = policy_state(
        intents=["shipping_issue"], body="Third time asking.", messages=messages,
        order={"id": 1001, "email": "customer@example.com", "total_price_cents": 5000,
               "financial_status": "paid", "fulfillment_status": "fulfilled"},
        tracking={"status": "stuck", "events": []},
    )
    result = policy(state, NOW)["policy_result"]
    assert result.resolution == Resolution.escalate
    assert result.rule_ids == ["ESC-5"]


def test_unrelated_chat_turns_do_not_count_as_repeat_contacts_for_exchange():
    ticket = {"id": 9020, "order_id": 1102, "messages": [
        {"from": "customer", "body": "Show my recent orders."},
        {"from": "customer", "body": "Where is my order now?"},
        {"from": "customer", "body": "What material is the mug made from?"},
        {"from": "customer", "body": "Where is order #1001?"},
        {"from": "customer", "body": "I want to exchange order #1051 for Trail Daypack."},
    ]}
    assert count_prior_contacts(ticket, [], 1051, ["exchange"]) == 0


def test_policy_detects_tracking_fulfillment_conflict_and_names_it():
    state = policy_state(
        intents=["where_is_order"], body="Where is my order?",
        order={"id": 1001, "email": "customer@example.com", "total_price_cents": 5000,
               "financial_status": "paid", "fulfillment_status": "unfulfilled"},
        tracking={"status": "delivered", "events": []},
    )
    result = policy(state, NOW)["policy_result"]
    assert result.resolution == Resolution.escalate
    assert any("tracking says delivered but the order is unfulfilled" in reason
               for reason in result.reasons)


def test_policy_matches_only_the_requested_products_material_faq_fact():
    state = policy_state(
        intents=["product_question"], body="What material is the Everyday Ceramic Mug made from?",
        chunks=[
            PolicyChunk(source="product_faq.md", rule_id="FAQ-1", text="Approved FAQ only."),
            PolicyChunk(source="product_faq.md", rule_id="FAQ-11",
                        text="[keywords: cloud knit hoodie material materials fabric made cotton] "
                             "The Cloud Knit Hoodie is made from organic cotton."),
            PolicyChunk(source="product_faq.md", rule_id="FAQ-14",
                        text="[keywords: everyday ceramic mug material materials made stoneware] "
                             "The Everyday Ceramic Mug is stoneware."),
            PolicyChunk(source="product_faq.md", rule_id="FAQ-15",
                        text="[keywords: weekend market tote material materials made recycled canvas] "
                             "The Weekend Market Tote is made from recycled canvas."),
        ],
    )
    result = policy(state, NOW)["policy_result"]
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["FAQ-1"]
    assert result.reasons == ["The Everyday Ceramic Mug is stoneware."]
    assert "Cloud Knit Hoodie" not in result.reasons[0]
    assert "organic cotton" not in result.reasons[0]
    assert "Weekend Market Tote" not in result.reasons[0]


def test_unknown_product_safety_fact_escalates():
    state = policy_state(
        intents=["product_question"], body="Is this safe for under-3s?",
        chunks=[PolicyChunk(source="product_faq.md", rule_id="FAQ-1", text="Approved FAQ only.")],
    )
    result = policy(state, NOW)["policy_result"]
    assert result.resolution == Resolution.escalate
    assert result.rule_ids == ["FAQ-2"]


def test_policy_detects_classified_order_id_mismatch():
    state = policy_state(intents=["refund"], body="Refund order 1002", classified_order_id=1002)
    result = policy(state, NOW)["policy_result"]
    assert result.resolution == Resolution.escalate
    assert any("order ID extracted from the text differs" in reason for reason in result.reasons)


def test_classifier_normalizes_order_status_synonym_before_policy():
    state = policy_state(intents=["other"], body="Where is my order?")
    llm = FakeLLM({"classify": [{
        "intents": ["order_status_inquiry"], "order_id": 1001,
        "sentiment": "neutral", "urgency": "normal",
    }]})
    services = NodeServices(
        llm=llm, read_tools=None,
        settings=ModelSettings(classify="test", investigate="test", decide="test", reply="test"),
    )
    classified = classify(state, services)["classification"]
    assert classified.intents == ["where_is_order"]
    inquiry_state = state.model_copy(update={"classification": classified})
    inquiry_state.evidence.tracking = EvidenceFact(
        source_ref="carrier:/tracking/MOCK1001", value={"status": "in_transit", "events": []},
    )
    result = policy(inquiry_state, NOW)["policy_result"]
    assert result.resolution == Resolution.reply_only
    assert result.rule_ids == ["SHIP-10"]


def test_normalize_intents_drops_unknown_labels_and_limits_results():
    assert normalize_intents(["unknown_label"]) == ["other"]
    assert normalize_intents(["refund", "cancel", "replace", "return", "exchange"]) == [
        "refund", "cancel", "replace", "return",
    ]


def test_reply_linter_rejects_refund_claim_without_completed_action():
    passed, issues, _ = lint_reply(
        "Your refund has been issued.",
        LintContext(order_total_cents=5000, customer_email="customer@example.com", action_taken=None),
    )
    assert passed is False
    assert "Reply claims an action that was not completed" in issues


def test_reply_linter_checks_amounts_timelines_links_and_other_emails():
    context = LintContext(order_total_cents=5000, customer_email="customer@example.com")
    for text in (
        "Your refund is $40.00.",
        "We will refund you within 24 hours.",
        "Visit https://example.com for details.",
        "Email someone@elsewhere.example for help.",
    ):
        passed, _, _ = lint_reply(text, context)
        assert passed is False, text
    passed, issues, _ = lint_reply("Your order total was $50.00.", context)
    assert passed is True, issues
