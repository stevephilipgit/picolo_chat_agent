from agent.nodes.common import audited
from agent.nodes.services import NodeServices
from agent.state import AgentState, ReplyState


def reply(state: AgentState, services: NodeServices) -> dict:
    if state.decision is None:
        draft = "We’re reviewing your request and will follow up with you as soon as possible."
    else:
        prior_contacts = sum(1 for message in state.ticket.raw.get("messages", [])
                             if message.get("from") == "support")
        draft = services.llm.generate_text(
            "reply",
            "Write a concise, empathetic customer reply. Acknowledge previous contacts when present, "
            "state only confirmed actions, and give a clear next step. Do not reveal internal policy, risk, or fraud data.",
            {"ticket": state.ticket.normalized.model_dump(),
             "decision": state.decision.model_dump(mode="json"),
             "action_result": state.action_result.model_dump(mode="json"),
             "prior_contacts": prior_contacts},
            services.settings.reply,
        )
    result = ReplyState(draft=draft, linter_passed=None)
    return audited(state, "reply", {"reply": result}, f"drafted {len(draft)} characters")
