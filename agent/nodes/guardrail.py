from agent.nodes.common import audited
from agent.state import AgentState, GuardrailResult


def guardrail(state: AgentState) -> dict:
    if state.policy_result is None or state.decision is None:
        result = GuardrailResult(passed=False, blocked_reason="Missing policy result or decision.", needs_human=True)
    elif state.decision.resolution.value != state.policy_result.resolution.value:
        result = GuardrailResult(passed=False, blocked_reason="Decision differs from policy.", needs_human=True)
    elif state.decision.resolution.value == "escalate" or not state.policy_result.auto_approvable:
        result = GuardrailResult(passed=False, blocked_reason="Human approval is required.", needs_human=True)
    else:
        result = GuardrailResult(passed=True)
    return audited(state, "guardrail", {"guardrail": result},
                   "passed" if result.passed else f"blocked: {result.blocked_reason}")
