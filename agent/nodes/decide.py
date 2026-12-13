from agent.llm import LLMCallError, LLMDecisionOutput
from agent.nodes.common import audited
from agent.nodes.services import NodeServices
from agent.schemas import Decision, Resolution
from agent.state import AgentState


def decide(state: AgentState, services: NodeServices) -> dict:
    if state.policy_result is None:
        raise ValueError("Policy result is required before deciding.")
    try:
        output = services.llm.generate_structured(
            "decide",
            "You may confirm the policy resolution or escalate. Never choose a different action. "
            "For escalation, provide a concise summary and recommended action.",
            {"ticket": state.ticket.normalized.model_dump(),
             "evidence": state.evidence.model_dump(mode="json"),
             "policy_result": state.policy_result.model_dump(mode="json")},
            LLMDecisionOutput,
            services.settings.decide,
        )
        model_fallback = False
    except LLMCallError:
        output = LLMDecisionOutput(
            resolution=state.policy_result.resolution,
            confidence=0.0,
            evidence_refs=[],
            rules_cited=list(state.policy_result.rule_ids),
            rationale="The decision follows the deterministic business policy while the model is unavailable.",
        )
        model_fallback = True
    resolution = output.resolution
    # The deterministic policy is authoritative for both routine answers and
    # commerce actions. The model supplies an explanation, but cannot convert
    # an eligible action or a read-only answer into an unnecessary handoff.
    resolution = state.policy_result.resolution
    allowed_refs = {fact.source_ref for fact in [
        *state.evidence.orders, *state.evidence.past_tickets,
        *([state.evidence.customer] if state.evidence.customer else []),
        *([state.evidence.fulfillment] if state.evidence.fulfillment else []),
        *([state.evidence.tracking] if state.evidence.tracking else []),
    ]}
    refs = [ref for ref in output.evidence_refs if ref in allowed_refs]
    allowed_rules = set(state.policy_result.rule_ids)
    rules = [rule for rule in output.rules_cited if rule in allowed_rules]
    if not rules:
        rules = list(state.policy_result.rule_ids)
    summary = output.escalation_summary
    recommendation = output.recommended_action
    if resolution == Resolution.escalate:
        summary = summary or "; ".join(state.policy_result.reasons)
        recommendation = recommendation or "Have a support specialist review the evidence and contact the customer."
    result = Decision(
        resolution=resolution,
        confidence=max(0.0, min(1.0, output.confidence)),
        evidence_refs=refs,
        policy_rules=rules,
        rationale=output.rationale or "; ".join(state.policy_result.reasons),
        escalation_summary=summary,
        recommended_action=recommendation,
    )
    return audited(state, "decide", {"decision": result},
                   f"resolution={result.resolution.value} confidence={result.confidence:.2f}"
                   f" fallback={'policy_only' if model_fallback else 'none'}")
