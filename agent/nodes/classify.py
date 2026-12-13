from agent.llm import classify_ticket
from agent.intents import normalize_intents
from agent.nodes.common import audited
from agent.nodes.services import NodeServices
from agent.state import AgentState


def classify(state: AgentState, services: NodeServices) -> dict:
    result = classify_ticket(services.llm, state.ticket.normalized, services.settings)
    result = result.model_copy(update={"intents": normalize_intents(result.intents)})
    if result.order_id is None and state.ticket.raw.get("order_id") is not None:
        result = result.model_copy(update={"order_id": int(state.ticket.raw["order_id"])})
    return audited(state, "classify", {"classification": result},
                   f"intents={','.join(result.intents)} order_id={result.order_id}")
