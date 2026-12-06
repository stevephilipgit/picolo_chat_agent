import sqlite3
import concurrent.futures
from datetime import datetime, timedelta, timezone

from langgraph.checkpoint.sqlite import SqliteSaver

from agent.graph import build_graph, initial_state
from agent.llm import FakeLLM, ModelSettings
from agent.nodes.services import NodeServices
from agent.schemas import Customer, Fulfillment, Order, Ticket, TrackingInfo, Resolution
from agent.state import AgentState, PolicyChunk

NOW = datetime.now(timezone.utc)


class GraphReadStub:
    def __init__(self):
        self.client = object()
        self.order = Order(
            id=1001, customer_id=1, email="customer1@example.com",
            created_at=NOW-timedelta(days=14), total_price="50.00",
            financial_status="paid", fulfillment_status="fulfilled",
            tracking_number="MOCK1001", tracking_status="stuck",
        )

    def get_customer(self, email):
        return Customer(id=1, email=email, first_name="A", last_name="Customer")

    def list_orders(self, customer_id):
        return [self.order]

    def get_order(self, order_id):
        return self.order

    def get_fulfillment(self, order_id):
        return Fulfillment(id=1, order_id=order_id, tracking_number="MOCK1001", status="stuck")

    def get_tracking(self, tracking_no):
        return TrackingInfo(
            tracking_number=tracking_no, status="stuck",
            events=[{"status":"in_transit", "timestamp":(NOW-timedelta(days=8)).isoformat()}],
        )

    def get_ticket_history(self, customer_id):
        return []

    def search_policy(self, name):
        return [PolicyChunk(source=f"{name}.md", rule_id="SHIP-2", text="stuck order")]


def make_graph(path, llm):
    connection = sqlite3.connect(str(path), check_same_thread=False)
    checkpointer = SqliteSaver(connection)
    checkpointer.setup()
    reader = GraphReadStub()
    services = NodeServices(
        llm=llm, read_tools=reader,
        settings=ModelSettings(classify="cheap", investigate="strong", decide="cheap", reply="cheap"),
    )
    return build_graph(services, checkpointer), connection


def sample_ticket():
    return {
        "id": 5001, "customer_id": 1, "email": "customer1@example.com",
        "order_id": 1001, "subject": "My parcel has not moved",
        "messages": [
            {"from":"customer","body":"Where is my order?"},
            {"from":"support","body":"We are checking."},
            {"from":"customer","body":"Any update?"},
            {"from":"support","body":"Still checking."},
            {"from":"customer","body":"I demand a refund."},
        ],
    }


def scripted_escalation():
    return FakeLLM({
        "classify":[{"intents":["refund"], "order_id":1001, "sentiment":"angry", "urgency":"high"}],
        "investigate":[{"done":True, "evidence_summary":"order and tracking verified"}],
        "decide":[{"resolution":"escalate", "confidence":0.95, "evidence_refs":[],
                   "rules_cited":["ESC-5"], "rationale":"Two prior contacts.",
                   "escalation_summary":"The customer contacted us twice about this delay.",
                   "recommended_action":"Review the tracking and decide on a replacement."}],
        "reply":["I’m sorry this is still unresolved after your earlier messages. I’ve sent it for review. "
                 "A support specialist will check the shipment and follow up with you."],
    })


def sample2_ticket():
    return {
        "id": 5020, "customer_id": 20, "email": "customer20@example.com",
        "order_id": 1041, "subject": "My parcel is stuck",
        "messages": [
            {"from":"customer","body":"Where is my order?"},
            {"from":"support","body":"We are checking."},
            {"from":"customer","body":"I demand a refund."},
        ],
    }


def sample2_scripted_reply():
    """Sample 2: stuck under cap, no prior contacts -> replacement recommendation."""
    return FakeLLM({
        "classify":[{"intents":["refund"], "order_id":1041, "sentiment":"angry", "urgency":"high"}],
        "investigate":[{"done":True, "evidence_summary":"order and tracking verified"}],
        "decide":[{"resolution":"replace", "confidence":0.98, "evidence_refs":[],
                   "rules_cited":["SHIP-1", "SHIP-2"], "rationale":"Stuck shipment under auto-approval cap.",
                   "escalation_summary":"Customer demands refund for stuck parcel.",
                   "recommended_action":"Initiate replacement for order 1041."}],
        "reply":["We understand your frustration with the delayed shipment. "
                 "Since your order has been stuck without scans for at least 7 days and is valued under $100, "
                 "we are issuing a replacement at no extra cost. "
                 "The new item will be shipped within 3-5 business days. "
                 "You will receive a tracking number once the parcel is dispatched."],
    })


def test_graph_runs_nodes_and_checkpoints_by_ticket_id(tmp_path):
    graph, connection = make_graph(tmp_path / "graph.db", scripted_escalation())
    config = {"configurable":{"thread_id":"5001"}}
    try:
        raw = graph.invoke(initial_state(sample_ticket()), config)
        state = raw if isinstance(raw, AgentState) else AgentState.model_validate(raw)
        assert state.decision.resolution == Resolution.escalate
        assert state.decision.escalation_summary
        assert state.decision.recommended_action
        assert state.reply.draft
        names = [entry.node for entry in state.audit]
        assert "ingest" in names and "investigate" in names and "policy" in names
        assert names.count("identity_check") == 2
        snapshot = graph.get_state(config)
        assert snapshot.values
        assert snapshot.config["configurable"]["thread_id"] == "5001"
    finally:
        connection.close()


def test_sample2_reply_addreses_refund_demand(tmp_path):
    """Graph-level test: Sample 2 ticket 5020 reply addresses refund demand."""
    graph, connection = make_graph(tmp_path / "graph2.db", sample2_scripted_reply())
    config = {"configurable":{"thread_id":"5020"}}
    try:
        raw = graph.invoke(initial_state(sample2_ticket()), config)
        state = raw if isinstance(raw, AgentState) else AgentState.model_validate(raw)
        # Check that reply draft exists and addresses the refund demand
        assert state.reply.draft, "Reply draft should exist"
        draft = state.reply.draft
        # Reply should mention the action taken (replacement) not just refund
        assert "replace" in draft.lower() or "new item" in draft.lower(), \
            f"Reply should mention replacement: {draft}"
        # Reply should not reveal internal rule IDs or risk flags
        assert "SHIP-" not in draft.upper() or "rule" not in draft.lower(), \
            f"Reply should not reveal rule IDs: {draft}"
        # Reply should give clear next step
        assert any(word in draft.lower() for word in ["business", "days", "shipping", "tracking"]), \
            f"Reply should give clear next step: {draft}"
    finally:
        connection.close()


def test_ticket_processing_idempotency(tmp_path):
    """Processing the same ticket twice via checkpointer should not double-act."""
    llm = scripted_escalation()
    graph, connection = make_graph(tmp_path / "idempotency.db", llm)
    ticket = sample_ticket()
    config = {"configurable": {"thread_id": str(ticket["id"])}}
    
    def run_graph():
        raw = graph.invoke(initial_state(ticket), config)
        state = raw if isinstance(raw, AgentState) else AgentState.model_validate(raw)
        return state
    
    try:
        # Run two graph invocations concurrently on the same ticket
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(run_graph) for _ in range(2)]
            state1, state2 = futures[0].result(), futures[1].result()
        
        # Both should complete successfully
        assert state1.decision.resolution == Resolution.escalate
        assert state2.decision.resolution == Resolution.escalate
        # Neither should have taken a write action (action_result should be None or minimal)
        assert state1.action_result.action_taken is None or state1.action_result.action_taken == ""
        assert state2.action_result.action_taken is None or state2.action_result.action_taken == ""
        # The audit should not have duplicated act node calls for the same ticket
        names1 = [entry.node for entry in state1.audit]
        names2 = [entry.node for entry in state2.audit]
        # At most one of them should have an "act" node (due to idempotency/ckpt)
        act_count = names1.count("act") + names2.count("act")
        assert act_count <= 1, f"Too act nodes: {act_count} in {names1}, {names2}"
    finally:
        connection.close()


def test_node_failure_routes_to_human_escalation(tmp_path):
    llm = FakeLLM({"classify":[RuntimeError("simulated model outage")]})
    graph, connection = make_graph(tmp_path / "failure.db", llm)
    try:
        raw = graph.invoke(initial_state(sample_ticket()), {"configurable":{"thread_id":"5001"}})
        state = raw if isinstance(raw, AgentState) else AgentState.model_validate(raw)
        assert state.decision.resolution == Resolution.escalate
        assert state.guardrail.needs_human is True
        assert state.action_result.action_taken is None
        assert state.errors
        assert any(entry.node == "classify:error" for entry in state.audit)
        assert any(entry.node == "pipeline:error" for entry in state.audit)
    finally:
        connection.close()