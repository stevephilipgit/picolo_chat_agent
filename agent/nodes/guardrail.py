import os
from decimal import Decimal

from agent.idempotency import make_idempotency_key
from agent.nodes.common import audited
from agent.policy_config import AUTO_APPROVAL_CAP_CENTS
from agent.state import AgentState, GuardrailResult


def guardrail(state: AgentState, confidence_threshold: float | None = None) -> dict:
    threshold = confidence_threshold
    if threshold is None:
        threshold = float(os.getenv("CONFIDENCE_THRESHOLD", "0.80"))
    if state.policy_result is None or state.decision is None:
        result = GuardrailResult(passed=False, blocked_reason="Missing policy result or decision.", needs_human=True)
    elif state.decision.resolution.value != state.policy_result.resolution.value:
        result = GuardrailResult(passed=False, blocked_reason="Decision differs from policy.", needs_human=True)
    elif state.decision.resolution.value == "escalate":
        result = GuardrailResult(passed=False, blocked_reason="Policy requires human escalation.", needs_human=True)
    elif state.decision.resolution.value == "reply_only":
        result = GuardrailResult(passed=True)
    else:
        resolution = state.decision.resolution.value
        order_id = state.classification.order_id or state.evidence.resolved_order_id
        order = next((fact.value for fact in state.evidence.orders
                      if isinstance(fact.value, dict) and fact.value.get("id") == order_id), {})
        amount = order.get("total_price_cents")
        if amount is None and order.get("total_price") is not None:
            amount = int(Decimal(str(order["total_price"])) * 100)
        key = make_idempotency_key(int(state.ticket.raw["id"]), resolution)
        actionable = resolution in {"refund", "replace", "reship", "cancel", "update_address"}
        reason = None
        if actionable and state.identity is not None and state.identity.verified is not True:
            reason = "Identity is not verified."
        elif actionable and resolution in {"refund", "replace", "reship"} and amount is not None and amount > AUTO_APPROVAL_CAP_CENTS:
            reason = "Order exceeds the automatic approval cap."
        elif actionable and resolution in {"refund", "replace", "reship"} and amount is None:
            reason = "Order amount is unavailable."
        elif actionable and state.policy_result.risk_flags:
            reason = "Policy risk flags require human review."
        elif actionable and not state.policy_result.auto_approvable:
            reason = "Policy result is not auto-approvable."
        elif actionable and state.decision.confidence < threshold:
            reason = f"Decision confidence is below the {threshold:.2f} threshold."
        if not actionable:
            result = GuardrailResult(
                passed=False,
                blocked_reason="Resolution does not execute a supported automatic write.",
                needs_human=resolution == "escalate",
                idempotency_key=key,
            )
        elif reason:
            result = GuardrailResult(
                passed=False, blocked_reason=reason, needs_human=True,
                approval_required=True, idempotency_key=key,
            )
        else:
            result = GuardrailResult(passed=True, idempotency_key=key)
    return audited(state, "guardrail", {"guardrail": result},
                   "passed" if result.passed else f"blocked: {result.blocked_reason}")
