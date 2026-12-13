import ast
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agent.llm import FakeLLM, ModelSettings
from agent.nodes.classify import classify
from agent.nodes.decide import decide
from agent.nodes.identity import identity_check
from agent.nodes.ingest import ingest
from agent.nodes.investigate import InvestigationLimitError, investigate
from agent.nodes.guardrail import guardrail
from agent.nodes.policy import policy
from agent.nodes.policy import _shipping_address_confirmed
from agent.nodes.reply import SAFE_REPLY_TEMPLATE, reply
from agent.nodes.services import NodeServices
from agent.schemas import Customer, Decision, Fulfillment, Order, Ticket, TrackingInfo, Resolution
from agent.state import (
    AgentState, EvidenceBundle, EvidenceFact, IdentityEvidence, NormalizedTicket, PolicyResult,
    PolicyChunk, TicketState,
)

NOW = datetime.now(timezone.utc)
SETTINGS = ModelSettings(classify="cheap", investigate="strong", decide="cheap", reply="cheap")


def state(ticket_id=5020, order_id=1041, email="customer20@example.com", body="I want a refund."):
    return AgentState(
        ticket=TicketState(
            raw={"id": ticket_id, "customer_id": 20, "email": email, "order_id": order_id,
                 "subject": "My parcel is stuck", "messages":[{"from":"customer","body":body}]},
            normalized=NormalizedTicket(subject="My parcel is stuck", body=body, email=email, channel="email"),
        ),
        classification={"intents":["refund"], "order_id":order_id},
    )


class StubReadTools:
    def __init__(self, *, orders=None, email="customer20@example.com", tracking_status="stuck"):
        self.orders = orders or [Order(
            id=1041, customer_id=20, email=email, created_at=NOW-timedelta(days=8),
            total_price="75.00", financial_status="paid", fulfillment_status="fulfilled",
            tracking_number="MOCK1041", tracking_status=tracking_status,
        )]
        self.tracking_status = tracking_status
        self.calls = []
        self.client = object()

    def get_customer(self, email):
        self.calls.append(("get_customer", email))
        return Customer(id=20, email=email, first_name="Customer20", last_name="Example")

    def list_orders(self, customer_id):
        self.calls.append(("list_orders", customer_id))
        return self.orders

    def get_order(self, order_id):
        self.calls.append(("get_order", order_id))
        return next(order for order in self.orders if order.id == order_id)

    def get_fulfillment(self, order_id):
        self.calls.append(("get_fulfillment", order_id))
        return Fulfillment(id=1, order_id=order_id, tracking_number=f"MOCK{order_id}", status=self.tracking_status)

    def get_tracking(self, tracking_no):
        self.calls.append(("get_tracking", tracking_no))
        return TrackingInfo(
            tracking_number=tracking_no, status=self.tracking_status,
            events=[{"status":"in_transit", "timestamp":(NOW-timedelta(days=8)).isoformat()}],
        )

    def get_ticket_history(self, customer_id):
        self.calls.append(("get_ticket_history", customer_id))
        return []

    def search_policy(self, name):
        self.calls.append(("search_policy", name))
        return [PolicyChunk(source=f"{name}.md", rule_id="SHIP-2", text="stuck shipment")]


def services(llm, read=None, **kwargs):
    kwargs.setdefault("investigation_llm_loop", True)
    return NodeServices(llm=llm, read_tools=read or StubReadTools(), settings=SETTINGS, **kwargs)


def test_ingest_normalizes_ticket_and_audits():
    initial = state(body="")
    initial.ticket.raw["messages"] = [
        {"from":"customer", "body":"First issue."}, {"from":"support", "body":"We are checking."},
        {"from":"customer", "body":"Still stuck; refund me."},
    ]
    update = ingest(initial)
    assert "First issue." in update["ticket"].normalized.body
    assert "Still stuck" in update["ticket"].normalized.body
    assert update["audit"][-1].node == "ingest"


def test_policy_node_uses_delivery_timestamp_for_delivered_tracking():
    current = state(body="Item arrived damaged")
    current.classification = current.classification.model_copy(update={"intents": ["damaged_item"]})
    current.identity = IdentityEvidence(verified=True, reason="verified")
    delivered_at = (NOW - timedelta(days=1)).isoformat()
    current.evidence = EvidenceBundle(
        orders=[EvidenceFact(source_ref="order", value={
            "id": 1041, "email": "customer20@example.com", "total_price_cents": 5000,
            "financial_status": "paid", "fulfillment_status": "fulfilled",
        })],
        tracking=EvidenceFact(source_ref="tracking", value={
            "status": "delivered", "events": [{"status": "delivered", "timestamp": delivered_at}],
        }),
    )

    update = policy(current, NOW)

    assert update["policy_result"].resolution == Resolution.replace
    assert update["policy_result"].rule_ids == ["DAM-2"]


def test_classify_uses_untrusted_ticket_context_and_audits():
    llm = FakeLLM({"classify":[{"intents":["refund"], "order_id":None,
                                 "sentiment":"upset", "urgency":"high"}]})
    result = classify(state(), services(llm))
    assert result["classification"].order_id == 1041
    assert result["audit"][-1].node == "classify"
    assert "<UNTRUSTED_TICKET_CONTENT>" in llm.calls[0]["payload"]["ticket_text_untrusted_start"]


def test_identity_defers_then_checks_evidence_without_network():
    initial = state()
    deferred = identity_check(initial)["identity"]
    assert deferred.verified is None
    order = Order(id=1041, customer_id=20, email="other@example.com",
                  created_at=NOW, total_price="75.00", financial_status="paid",
                  fulfillment_status="fulfilled")
    with_evidence = initial.model_copy(update={
        "evidence": EvidenceBundle(orders=[EvidenceFact(source_ref="shopify:/orders/1041",
                                                        value=order.model_dump(mode="json"))]),
    })
    checked = identity_check(with_evidence)
    assert checked["identity"].verified is False
    assert checked["audit"][-1].node == "identity_check"


def test_investigator_uses_read_tools_and_attaches_source_refs():
    llm = FakeLLM({"investigate":[{"done":True, "evidence_summary":"order verified"}]})
    reader = StubReadTools()
    result = investigate(state(), services(llm, reader))
    evidence = result["evidence"]
    assert len(reader.calls) <= 8
    assert evidence.customer.source_ref == "shopify:/customers/20"
    assert evidence.orders[0].source_ref == "shopify:/orders/1041"
    assert evidence.fulfillment.source_ref == "shopify:/orders/1041/fulfillments"
    assert evidence.tracking.source_ref == "carrier:/tracking/MOCK1041"
    assert all(fact.source_ref for fact in evidence.past_tickets)
    assert all(chunk.source and chunk.rule_id for chunk in evidence.policy_chunks)
    assert result["audit"][-1].node == "investigate"


def test_status_inquiry_selects_and_traces_only_relevant_read_tools():
    current = state(body="Where is my order?")
    current.classification = current.classification.model_copy(update={"intents": ["where_is_order"]})
    reader = StubReadTools()
    result = investigate(current, services(FakeLLM(), reader, investigation_llm_loop=False))

    used = [name for name, _argument in reader.calls]
    assert "get_customer" in used
    assert "get_order" in used
    assert "get_fulfillment" in used
    assert "get_tracking" in used
    assert "get_ticket_history" not in used
    assert all(name not in {"send_reply", "refund_order", "cancel_order", "escalate_ticket"} for name in used)
    assert "read_only_tools=" + ",".join(used) in result["audit"][-1].output_summary


def test_investigator_llm_loop_disabled_by_default_setting_keeps_code_fetching():
    llm = FakeLLM()
    reader = StubReadTools()
    result = investigate(state(), services(llm, reader, investigation_llm_loop=False))
    assert reader.calls
    assert llm.calls == []
    assert "LLM loop disabled" in result["audit"][-1].output_summary


def test_investigator_llm_loop_enabled_uses_model_after_code_fetching():
    llm = FakeLLM({"investigate": [{"done": True}]})
    reader = StubReadTools()
    investigate(state(), services(llm, reader, investigation_llm_loop=True))
    assert reader.calls
    assert [call["task"] for call in llm.calls] == ["investigate"]


def test_investigator_looks_up_missing_order_by_email():
    order = Order(id=9001, customer_id=20, email="customer20@example.com",
                  created_at=NOW, total_price="40.00", financial_status="paid",
                  fulfillment_status="fulfilled")
    reader = StubReadTools(orders=[order])
    llm = FakeLLM({"investigate":[{"done":True}]})
    result = investigate(state(order_id=None), services(llm, reader))
    assert ("get_customer", "customer20@example.com") in reader.calls
    assert ("list_orders", 20) in reader.calls
    assert result["evidence"].resolved_order_id == 9001


def test_investigator_stops_at_eight_tool_calls():
    llm = FakeLLM({"investigate":[{"done":False, "tool_name":"get_order", "arguments":{"order_id":1041}}]})
    with pytest.raises(InvestigationLimitError):
        investigate(state(), services(llm, StubReadTools(), investigation_max_tool_calls=2))


def test_investigator_timeout_is_a_failure():
    reader = StubReadTools()
    original = reader.get_customer
    def slow_lookup(email):
        time.sleep(0.1)
        return original(email)
    reader.get_customer = slow_lookup
    llm = FakeLLM({"investigate":[{"done":True}]})
    with pytest.raises(TimeoutError):
        investigate(state(), services(llm, reader, investigation_timeout_seconds=0.001))


def test_policy_node_uses_current_evidence_and_audits():
    order = Order(id=1041, customer_id=20, email="customer20@example.com",
                  created_at=NOW-timedelta(days=8), total_price="75.00", financial_status="paid",
                  fulfillment_status="fulfilled")
    evidence = EvidenceBundle(
        customer=EvidenceFact(source_ref="shopify:/customers/20", value={"id":20,"email":"customer20@example.com"}),
        orders=[EvidenceFact(source_ref="shopify:/orders/1041", value=order.model_dump(mode="json"))],
        tracking=EvidenceFact(source_ref="carrier:/tracking/MOCK1041", value={
            "status":"stuck", "events":[{"timestamp":(NOW-timedelta(days=8)).isoformat()}],
        }),
    )
    current = state().model_copy(update={"evidence":evidence, "identity":IdentityEvidence(verified=True, reason="matched")})
    result = policy(current, NOW)
    assert result["policy_result"].resolution == Resolution.reply_only
    assert result["policy_result"].rule_ids == ["SHIP-5"]
    assert result["audit"][-1].node == "policy"


def test_policy_node_requires_customer_confirmation_after_address_prompt():
    order = Order(id=1041, customer_id=20, email="customer20@example.com",
                  created_at=NOW-timedelta(days=8), total_price="75.00", financial_status="paid",
                  fulfillment_status="fulfilled")
    evidence = EvidenceBundle(
        orders=[EvidenceFact(source_ref="shopify:/orders/1041", value={
            **order.model_dump(mode="json"), "total_price_cents": 7500,
        })],
        tracking=EvidenceFact(source_ref="carrier:/tracking/MOCK1041", value={
            "status": "stuck", "events": [{"timestamp": (NOW-timedelta(days=8)).isoformat()}],
        }),
    )
    current = state().model_copy(update={
        "classification": state().classification.model_copy(update={"intents": ["replace"], "order_id": 1041}),
        "identity": IdentityEvidence(verified=True, reason="matched"),
        "evidence": evidence,
        "ticket": state().ticket.model_copy(update={"raw": {
            "id": 5020, "customer_id": 20, "email": "customer20@example.com", "order_id": 1041,
            "messages": [
                {"from": "support", "body": "Please confirm the shipping address on file."},
                {"from": "customer", "body": "Yes, that address is correct."},
            ],
        }}),
    })
    result = policy(current, NOW)["policy_result"]
    assert result.resolution == Resolution.replace
    assert result.auto_approvable is True


@pytest.mark.parametrize("answer", [
    "No, that address is wrong.",
    "Yes, but I need to change my address.",
    "I am not sure.",
])
def test_address_confirmation_rejects_negative_or_ambiguous_answers(answer):
    ticket = {"messages": [
        {"from": "support", "body": "Please confirm the shipping address on file."},
        {"from": "customer", "body": answer},
    ]}
    assert _shipping_address_confirmed(ticket) is False


def test_address_confirmation_requires_prior_support_question():
    ticket = {"messages": [{"from": "customer", "body": "Yes, that address is correct."}]}
    assert _shipping_address_confirmed(ticket) is False


def test_decider_cannot_upgrade_policy_to_refund():
    current = state().model_copy(update={
        "policy_result":PolicyResult(resolution=Resolution.escalate, rule_ids=["ESC-5"],
                                     reasons=["repeat contact"], auto_approvable=False),
    })
    llm = FakeLLM({"decide":[{
        "resolution":"refund", "confidence":0.99, "evidence_refs":[],
        "rules_cited":["ESC-5"], "rationale":"Refund immediately.",
    }]})
    result = decide(current, services(llm))
    decision = result["decision"]
    assert decision.resolution == Resolution.escalate
    assert decision.escalation_summary == "repeat contact"
    assert decision.recommended_action


def test_reply_only_resolution_passes_guardrail_without_a_commerce_write():
    current = state().model_copy(update={
        "policy_result": PolicyResult(resolution=Resolution.reply_only, rule_ids=["SHIP-9"],
                                       reasons=["Status answer only."], auto_approvable=False),
        "decision": Decision(resolution=Resolution.reply_only, confidence=0.95),
    })
    result = guardrail(current)
    assert result["guardrail"].passed is True
    assert result["guardrail"].needs_human is False
    assert result["guardrail"].idempotency_key is None


def test_reply_uses_address_confirmation_prompt_without_llm():
    current = state().model_copy(update={
        "policy_result": PolicyResult(
            resolution=Resolution.reply_only, rule_ids=["SHIP-2"],
            reasons=["Confirm the shipping address."], auto_approvable=False,
            risk_flags=["address_confirmation_required"],
        ),
        "decision": Decision(resolution=Resolution.reply_only, confidence=0.0),
    })
    result = reply(current, services(FakeLLM()))["reply"]
    assert "please confirm" in result.draft.lower()
    assert result.linter_passed is True


def test_reply_explains_return_receipt_requirement_without_claiming_refund():
    current = state().model_copy(update={
        "policy_result": PolicyResult(
            resolution=Resolution.reply_only, rule_ids=["REF-8"],
            reasons=["Return is not received."], auto_approvable=False,
            risk_flags=["return_not_received"],
        ),
        "decision": Decision(resolution=Resolution.reply_only, confidence=0.0),
    })
    result = reply(current, services(FakeLLM()))["reply"]
    assert "not show" in result.draft.lower()
    assert "after the return is received" in result.draft.lower()
    assert "refund has been issued" not in result.draft.lower()
    assert result.linter_passed is True


def test_model_confidence_never_gates_policy_approved_action():
    current = state().model_copy(update={
        "identity": IdentityEvidence(verified=True, reason="matched"),
        "evidence": EvidenceBundle(orders=[EvidenceFact(source_ref="shopify:/orders/1041", value={
            "id": 1041, "total_price_cents": 7500,
        })]),
        "policy_result": PolicyResult(resolution=Resolution.refund, rule_ids=["REF-5"],
                                       reasons=["Return received."], auto_approvable=True),
        "decision": Decision(resolution=Resolution.refund, confidence=0.0),
    })
    result = guardrail(current)["guardrail"]
    assert result.passed is True


def test_only_act_node_imports_write_tools():
    root = Path(__file__).parents[1] / "agent" / "nodes"
    importing = []
    for source in root.glob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        if any(isinstance(node, ast.ImportFrom) and node.module == "agent.tools.write"
               for node in ast.walk(tree)):
            importing.append(source.name)
    assert importing == ["act.py"]


def test_reply_linter_blocks_internal_info():
    from agent.nodes.linter import lint_reply_draft
    passed, issues, rule_ids = lint_reply_draft("Thanks for your patience, we'll look into ESC-3 and fraud signals.")
    assert passed is False
    assert any("Rule IDs" in i for i in issues)
    passed2, issues2, rule_ids2 = lint_reply_draft("We've processed your replacement request.")
    assert passed2 is True
    assert len(issues2) == 0


def test_reply_linter_passes_first_draft():
    llm = FakeLLM({"reply": ["Thanks for reaching out. We are checking your shipment and will update you shortly."]})
    current = state().model_copy(update={"decision": Decision(resolution=Resolution.reply_only, confidence=0.9)})
    result = reply(current, services(llm))
    assert result["reply"].linter_passed is True
    assert len(llm.calls) == 1
    assert "confirmed_evidence" in llm.calls[0]["payload"]
    assert "policy_result" in llm.calls[0]["payload"]


def test_reply_regenerates_once_after_lint_failure():
    llm = FakeLLM({"reply": [
        "Internal note: refund under ESC-1.",
        "Thanks for your patience. We are reviewing your request and will follow up soon.",
    ]})
    current = state().model_copy(update={"decision": Decision(resolution=Resolution.reply_only, confidence=0.9)})
    result = reply(current, services(llm))
    assert result["reply"].linter_passed is True
    assert "reviewing" in result["reply"].draft
    assert len(llm.calls) == 2
    assert "lint_feedback" in llm.calls[1]["payload"]


def test_reply_uses_safe_template_after_two_lint_failures():
    llm = FakeLLM({"reply": ["Internal note ESC-2.", "Fraud review; REF-3."]})
    current = state().model_copy(update={"decision": Decision(resolution=Resolution.reply_only, confidence=0.9)})
    result = reply(current, services(llm))
    assert result["reply"].draft == SAFE_REPLY_TEMPLATE
    assert result["reply"].linter_passed is True
    assert result["reply"].linter_issues == []
    assert len(llm.calls) == 2

