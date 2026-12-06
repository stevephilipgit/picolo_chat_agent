"""Only this node imports the write tool module."""

from agent.nodes.common import audited
from agent.nodes.services import NodeServices
from agent.state import ActionResult, AgentState
from agent.tools.write import WriteTools


def act(state: AgentState, services: NodeServices, idempotency_key: str) -> dict:
    if state.guardrail is None or not state.guardrail.passed:
        return audited(state, "act", {"action_result": ActionResult()},
                       "write skipped because guardrail did not pass")
    tools = WriteTools(services.read_tools.client)
    resolution = state.decision.resolution.value if state.decision else ""
    order_id = state.classification.order_id or state.evidence.resolved_order_id
    if resolution == "refund" and order_id is not None:
        response = tools.issue_refund(order_id, idempotency_key).response
    elif resolution in {"replace", "reship"} and order_id is not None:
        response = tools.create_replacement(order_id, idempotency_key).response
    elif resolution == "cancel" and order_id is not None:
        response = tools.cancel_order(order_id, idempotency_key).response
    else:
        return audited(state, "act", {"action_result": ActionResult()},
                       f"no supported write action for {resolution}")
    result = ActionResult(action_taken=resolution, api_response=response, idempotency_key=idempotency_key)
    return audited(state, "act", {"action_result": result}, f"executed {resolution}")
