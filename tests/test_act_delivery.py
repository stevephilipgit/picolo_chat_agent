from fastapi.testclient import TestClient
import pytest

from agent.llm import FakeLLM, ModelSettings
from agent.nodes.act import act, deliver_reply
from agent.nodes.reply import reply
from agent.nodes.services import NodeServices
from agent.schemas import Decision, Resolution
from agent.state import (
    AgentState, EvidenceBundle, EvidenceFact, GuardrailResult, IdentityEvidence,
    NormalizedTicket, PolicyResult, TicketState,
)
from agent.tools.read import ReadTools
from mock_server.main import app
from mock_server.seed import seed_database


class ClientBridge:
    def __init__(self, client):
        self.client = client

    def request_json(self, method, path, **kwargs):
        response = self.client.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json()


@pytest.fixture
def mock_client(tmp_path, monkeypatch):
    database = tmp_path / "mock.db"
    monkeypatch.setenv("DATABASE_PATH", str(database))
    seed_database(str(database))
    with TestClient(app) as client:
        client.post("/_calls/reset")
        yield client


def make_state(resolution: Resolution, *, ticket_id=5001, order_id=1002):
    escalate = resolution == Resolution.escalate
    return AgentState(
        ticket=TicketState(
            raw={"id": ticket_id, "customer_id": 1, "order_id": order_id,
                 "email": "customer1@example.com", "subject": "Please help",
                 "new_address": {"city": "London", "postal_code": "N1"}, "messages": []},
            normalized=NormalizedTicket(subject="Please help", body="Please help.",
                                        email="customer1@example.com", channel="email"),
        ),
        classification={"intents": ["refund"], "order_id": order_id},
        identity=IdentityEvidence(verified=True, reason="verified"),
        evidence=EvidenceBundle(orders=[EvidenceFact(
            source_ref=f"shopify:/orders/{order_id}",
            value={"id": order_id, "total_price_cents": 5000},
        )]),
        policy_result=PolicyResult(
            resolution=resolution, auto_approvable=not escalate,
            rule_ids=["ESC-5"] if escalate else ["SHIP-2"],
        ),
        decision=Decision(
            resolution=resolution, confidence=0.99, rationale="Policy reviewed.",
            escalation_summary="Customer has repeated contacts." if escalate else None,
            recommended_action="Review the shipment and contact the customer." if escalate else None,
        ),
        guardrail=GuardrailResult(
            passed=not escalate, needs_human=escalate,
            idempotency_key=f"action-{ticket_id}-{resolution.value}",
        ),
    )


@pytest.mark.parametrize(
    ("resolution", "order_id", "expected_action_path"),
    [
        (Resolution.refund, 1002, "/shopify/orders/1002/refunds"),
        (Resolution.replace, 1002, "/shopify/orders/1002/replacements"),
        (Resolution.cancel, 1040, "/shopify/orders/1040/cancel"),
        (Resolution.update_address, 1002, "/shopify/orders/1002/address"),
        (Resolution.escalate, 1002, "/gorgias/tickets/5001/escalate"),
        (Resolution.reply_only, 1002, None),
    ],
)
def test_act_paths_are_delivered_and_logged(mock_client, resolution, order_id, expected_action_path):
    bridge = ClientBridge(mock_client)
    services = NodeServices(
        llm=FakeLLM({"reply": ["Thanks for reaching out. We will follow up shortly."]}),
        read_tools=ReadTools(bridge),
        settings=ModelSettings(classify="fake", investigate="fake", decide="fake", reply="fake"),
        writes_enabled=True,
    )
    services.reply_delivery = lambda ticket_id, key, body: deliver_reply(services, ticket_id, key, body)
    current = make_state(resolution, order_id=order_id)
    action_update = act(current, services)
    result = reply(current.model_copy(update=action_update), services)
    assert result["action_result"].reply_api_response

    calls = mock_client.get("/_calls").json()
    paths = [call["path"] for call in calls]
    if expected_action_path:
        assert paths == [expected_action_path, "/gorgias/tickets/5001/messages"]
    else:
        assert paths == ["/gorgias/tickets/5001/messages"]
    assert all(call["idempotency_key"] for call in calls)
    assert all(call["timestamp"] for call in calls)
    if resolution == Resolution.update_address:
        assert calls[0]["body"] == {"address": {"city": "London", "postal_code": "N1"}}
        assert mock_client.get("/shopify/orders/1002").json()["shipping_address"]["city"] == "London"
    if resolution == Resolution.escalate:
        assert calls[0]["body"]["summary"] == "Customer has repeated contacts."
        assert calls[0]["body"]["recommended_action"] == "Review the shipment and contact the customer."


def test_reply_delivery_uses_a_stable_idempotency_key_per_customer_turn(mock_client):
    services = NodeServices(
        llm=FakeLLM({"reply": ["I checked your order status."] * 3}),
        read_tools=ReadTools(ClientBridge(mock_client)),
        settings=ModelSettings(classify="fake", investigate="fake", decide="fake", reply="fake"),
        writes_enabled=True,
    )
    keys = []
    services.reply_delivery = lambda ticket_id, key, body: (keys.append(key) or {"body": body})
    first_turn = make_state(Resolution.reply_only)
    first_turn.ticket.raw["messages"] = [{"from": "customer", "body": "What is my order status?"}]
    reply(first_turn, services)

    second_turn = first_turn.model_copy(deep=True)
    second_turn.ticket.raw["messages"].extend([
        {"from": "support", "body": "Order #1002 is shipped."},
        {"from": "customer", "body": "Can you check now?"},
    ])
    reply(second_turn, services)
    reply(second_turn, services)

    assert keys[0] != keys[1]
    assert keys[1] == keys[2], "Retrying a customer turn must reuse its reply idempotency key."
