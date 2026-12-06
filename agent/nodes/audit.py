from agent.nodes.common import audited
from agent.state import AgentState


def audit(state: AgentState) -> dict:
    return audited(state, "audit", {}, "pipeline reached audit")
