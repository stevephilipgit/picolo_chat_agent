from agent.nodes.common import audited
from agent.nodes.linter import lint_reply_draft
from agent.nodes.services import NodeServices
from agent.idempotency import make_idempotency_key
from agent.schemas import Resolution
from agent.state import ActionResult, AgentState, ReplyState

SAFE_REPLY_TEMPLATE = "We are reviewing your request and will follow up with you shortly."


def reply(state: AgentState, services: NodeServices) -> dict:
    if state.reply.draft and state.action_result.reply_api_response:
        draft = state.reply.draft
        passed, issues, _ = lint_reply_draft(draft)
    elif state.decision is None or state.decision.resolution == Resolution.escalate:
        draft = SAFE_REPLY_TEMPLATE
        passed, issues, _ = lint_reply_draft(draft)
    else:
        prior_contacts = sum(1 for message in state.ticket.raw.get("messages", [])
                             if message.get("from") == "support")
        payload = {
            "ticket": state.ticket.normalized.model_dump(),
            "confirmed_evidence": state.evidence.model_dump(mode="json"),
            "policy_result": state.policy_result.model_dump(mode="json") if state.policy_result else None,
            "decision": state.decision.model_dump(mode="json"),
            "action_result": state.action_result.model_dump(mode="json"),
            "prior_contacts": prior_contacts,
        }
        system_prompt = (
            "Write a concise, empathetic customer reply. Acknowledge previous contacts when present, "
            "use confirmed_evidence for factual status answers, and state only confirmed actions. "
            "Never invent a carrier scan, ship date, or delivery estimate; say when the evidence has no estimate. "
            "Give a clear next step. Do not reveal internal policy, risk, or fraud data."
        )
        draft = state.reply.draft or services.llm.generate_text(
            "reply", system_prompt, payload, services.settings.reply,
        )
        passed, issues, _ = lint_reply_draft(draft)
        if not passed:
            retry_payload = {**payload, "lint_feedback": issues}
            draft = services.llm.generate_text("reply", system_prompt, retry_payload, services.settings.reply)
            passed, issues, _ = lint_reply_draft(draft)
            if not passed:
                draft = SAFE_REPLY_TEMPLATE
                passed, issues, _ = lint_reply_draft(draft)
    if state.decision is None:
        passed, issues, _ = lint_reply_draft(draft)
    result = ReplyState(draft=draft, linter_passed=passed, linter_issues=issues)
    action_result = state.action_result
    if passed and services.reply_delivery is not None and action_result.reply_api_response is None:
        ticket_id = int(state.ticket.raw["id"])
        key = make_idempotency_key(ticket_id, "reply")
        response = services.reply_delivery(ticket_id, key, draft)
        action_result = action_result.model_copy(update={"reply_api_response": response})
    return audited(
        state,
        "reply",
        {"reply": result, "action_result": action_result},
        f"drafted {len(draft)} characters; linter={'passed' if passed else 'failed'}"
        f"; delivery={'sent' if action_result.reply_api_response else 'disabled'}",
    )
