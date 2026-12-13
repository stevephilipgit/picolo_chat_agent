from datetime import datetime, timezone
from typing import Any

from langgraph.types import interrupt

from agent.nodes.common import audited
from agent.nodes.investigate import investigate
from agent.nodes.policy import policy, _shipping_address_confirmed
from agent.nodes.identity import identity_check
from agent.nodes.guardrail import guardrail
from agent.nodes.services import NodeServices
from agent.schemas import Decision, Resolution
from agent.state import (
    ActionResult, AgentState, ApprovalState, GuardrailResult, ReplyState,
)


def await_approval(state: AgentState, services: NodeServices) -> dict[str, Any]:
    if services.approval_store is None:
        raise RuntimeError("Approval storage is not configured.")
    if state.decision is None or state.guardrail is None:
        raise ValueError("Decision and guardrail result are required for approval.")
    ticket_id = int(state.ticket.raw["id"])
    record = services.approval_store.ensure_pending(
        ticket_id=ticket_id,
        resolution=state.decision.resolution.value,
        summary=state.decision.escalation_summary or state.decision.rationale,
        recommended_action=state.decision.recommended_action or "Review and approve the proposed action.",
        idempotency_key=state.guardrail.idempotency_key or "",
        thread_id=str(state.ticket.raw.get("_graph_thread_id") or ticket_id),
    )
    response = interrupt({
        "approval_id": record.approval_id,
        "ticket_id": ticket_id,
        "summary": record.summary,
        "recommended_action": record.recommended_action,
        "resolution": record.resolution,
    })
    if not isinstance(response, dict) or response.get("status") not in {"approved", "rejected"}:
        raise ValueError("Approval resume payload must contain approved or rejected status.")
    timestamp = response.get("timestamp") or datetime.now(timezone.utc).isoformat()
    approval = ApprovalState(
        approval_id=record.approval_id,
        status=response["status"],
        approver=str(response.get("approver", "unknown")),
        timestamp=timestamp,
    )
    return audited(state, "await_approval", {"approval": approval},
                   f"{approval.status} by {approval.approver} at {approval.timestamp.isoformat()}")


def revalidate_approval(state: AgentState, services: NodeServices, now: datetime) -> dict[str, Any]:
    """Refresh evidence, then rerun policy and guardrail before an approved write."""
    old_fingerprint = _state_fingerprint(state)
    evidence_update = investigate(state, services)
    refreshed = state.model_copy(update={
        "evidence": evidence_update["evidence"],
        "audit": evidence_update["audit"],
    })
    identity_update = identity_check(refreshed)
    refreshed = refreshed.model_copy(update={
        "identity": identity_update["identity"],
        "audit": identity_update["audit"],
    })
    policy_update = policy(refreshed, now)
    refreshed = refreshed.model_copy(update={
        "policy_result": policy_update["policy_result"],
        "audit": policy_update["audit"],
    })
    changed = old_fingerprint != _state_fingerprint(refreshed)
    expected_resolution = state.decision.resolution if state.decision else Resolution.escalate
    current_resolution = refreshed.policy_result.resolution
    decision = state.decision
    if changed or current_resolution != expected_resolution:
        summary = "Order evidence changed while approval was pending; the approved action was stopped."
        decision = Decision(
            resolution=Resolution.escalate,
            confidence=decision.confidence if decision else 0,
            evidence_refs=decision.evidence_refs if decision else [],
            policy_rules=refreshed.policy_result.rule_ids,
            rationale=summary,
            escalation_summary=summary,
            recommended_action="Review the refreshed order and tracking evidence before taking action.",
        )
    refreshed = refreshed.model_copy(update={"decision": decision})
    guardrail_update = guardrail(refreshed)
    final_guardrail = guardrail_update["guardrail"]
    if changed or current_resolution != expected_resolution:
        final_guardrail = GuardrailResult(
            passed=False,
            blocked_reason="Approval invalidated because order evidence changed.",
            needs_human=True,
            approval_required=False,
            idempotency_key=state.guardrail.idempotency_key if state.guardrail else None,
        )
        if services.approval_store is not None and state.approval.approval_id:
            services.approval_store.invalidate(state.approval.approval_id, final_guardrail.blocked_reason)
    elif final_guardrail.approval_required:
        # A human has approved this exact proposal after fresh evidence checks;
        # remove the auto-approval requirement before routing to the action node.
        final_guardrail = final_guardrail.model_copy(update={
            "passed": True, "approval_required": False, "needs_human": False,
            "blocked_reason": None,
        })
    return audited(
        refreshed,
        "approval_revalidate",
        {"decision": decision, "guardrail": final_guardrail,
         "action_result": ActionResult(), "reply": ReplyState()},
        "evidence changed; escalated" if changed or current_resolution != expected_resolution
        else "policy and guardrail passed again",
    )


def reject_approval(state: AgentState) -> dict[str, Any]:
    result = ReplyState(
        draft="We will not make the proposed change at this time. If you still need help, reply to this message and our support team can review your request.",
        linter_passed=None,
    )
    return audited(state, "approval_rejected", {"reply": result}, "human approver rejected the proposed action")


def invalidate_approval(state: AgentState, services: NodeServices) -> dict[str, Any]:
    if services.approval_store is not None and state.approval.approval_id:
        services.approval_store.invalidate(
            state.approval.approval_id,
            state.guardrail.blocked_reason if state.guardrail else "Revalidation did not pass.",
        )
    reply = ReplyState(
        draft="We found a change in your order while your request was awaiting review. A support specialist will check the latest details and follow up.",
        linter_passed=None,
    )
    return audited(state, "approval_invalidated", {"reply": reply},
                   state.guardrail.blocked_reason if state.guardrail else "Approval invalidated.")


def _state_fingerprint(state: AgentState) -> tuple[Any, ...]:
    order_id = state.classification.order_id or state.evidence.resolved_order_id
    order = next((fact.value for fact in state.evidence.orders
                  if isinstance(fact.value, dict) and fact.value.get("id") == order_id), {})
    tracking = state.evidence.tracking.value if state.evidence.tracking else {}
    latest_event = None
    if isinstance(tracking, dict):
        timestamps = [event.get("timestamp") for event in tracking.get("events", []) if event.get("timestamp")]
        latest_event = max(timestamps) if timestamps else None
    customer = state.evidence.customer.value if state.evidence.customer else {}
    return (
        order_id,
        order.get("financial_status"),
        order.get("total_price_cents", order.get("total_price")),
        order.get("return_received"),
        order.get("fulfillment_status"),
        _shipping_address_confirmed(state.ticket.raw),
        state.identity.verified if state.identity else None,
        tracking.get("status") if isinstance(tracking, dict) else None,
        latest_event,
        customer.get("refund_count") if isinstance(customer, dict) else None,
    )
