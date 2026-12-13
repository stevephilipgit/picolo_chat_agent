"""Only this node imports the write tool module."""

from agent.nodes.common import audited
from agent.nodes.services import NodeServices
from agent.state import ActionResult, AgentState
from agent.idempotency import make_idempotency_key
from agent.tools.write import WriteTools


def deliver_reply(services: NodeServices, ticket_id: int, key: str, body: str) -> dict:
    return WriteTools(services.read_tools.client).send_reply(ticket_id, key, body).response


def act(state: AgentState, services: NodeServices, idempotency_key: str | None = None) -> dict:
    resolution = state.decision.resolution.value if state.decision else ""
    order_id = state.classification.order_id or state.evidence.resolved_order_id
    previous = state.action_result
    result = previous.model_copy()
    summary = "no commerce write required"

    if services.writes_enabled:
        key = idempotency_key or (state.guardrail.idempotency_key if state.guardrail else None)
        key = key or make_idempotency_key(int(state.ticket.raw["id"]), resolution or "escalate")
        tools = WriteTools(services.read_tools.client)
        if resolution == "escalate":
            decision = state.decision
            summary_text = (decision.escalation_summary or decision.rationale) if decision else "Pipeline requires human review."
            recommendation = decision.recommended_action if decision else "Review the ticket and contact the customer."
            response = tools.escalate_ticket(
                int(state.ticket.raw["id"]), key, summary_text, recommendation,
            ).response
            result = ActionResult(action_taken="escalate", api_response=response, idempotency_key=key)
            summary = "escalation delivered"
        elif state.guardrail is not None and state.guardrail.passed:
            response = None
            if resolution == "refund" and order_id is not None:
                response = tools.issue_refund(order_id, key).response
            elif resolution in {"replace", "reship"} and order_id is not None:
                product_id = state.policy_result.replacement_product_id if resolution == "replace" and state.policy_result else None
                response = tools.create_replacement(order_id, key, replacement_product_id=product_id).response
            elif resolution == "cancel" and order_id is not None:
                response = tools.cancel_order(order_id, key).response
            elif resolution == "update_address" and order_id is not None:
                address = state.ticket.raw.get("new_address") or state.ticket.raw.get("shipping_address")
                if not isinstance(address, dict) or not address:
                    raise ValueError("Ticket does not contain a new address to apply.")
                response = tools.update_address(order_id, key, address).response
            if response is not None:
                result = ActionResult(action_taken=resolution, api_response=response, idempotency_key=key)
                summary = f"executed {resolution}"

    return audited(state, "act", {"action_result": result}, summary)
