from agent.nodes.common import audited
from agent.nodes.linter import lint_reply_draft
from agent.nodes.services import NodeServices
from agent.state import AgentState, ReplyState

SAFE_REPLY_TEMPLATE = "We are reviewing your request and will follow up with you shortly."


def reply(state: AgentState, services: NodeServices) -> dict:
    if state.decision is None:
        draft = SAFE_REPLY_TEMPLATE
    else:
        prior_contacts = sum(1 for message in state.ticket.raw.get("messages", [])
                             if message.get("from") == "support")
        payload = {
            "ticket": state.ticket.normalized.model_dump(),
            "decision": state.decision.model_dump(mode="json"),
            "action_result": state.action_result.model_dump(mode="json"),
            "prior_contacts": prior_contacts,
        }
        system_prompt = (
            "Write a concise, empathetic customer reply. Acknowledge previous contacts when present, "
            "state only confirmed actions, and give a clear next step. Do not reveal internal policy, risk, or fraud data."
        )
        draft = services.llm.generate_text("reply", system_prompt, payload, services.settings.reply)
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
    return audited(
        state,
        "reply",
        {"reply": result},
        f"drafted {len(draft)} characters; linter={'passed' if passed else 'failed'}",
    )
