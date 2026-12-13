from agent.nodes.common import audited
from agent.state import AgentState, NormalizedTicket


def ingest(state: AgentState) -> dict:
    raw = state.ticket.raw
    messages = raw.get("messages", [])
    customer_text = [str(message.get("body", "")) for message in messages
                     if message.get("from") in {"customer", "user"} and str(message.get("body", "")).strip()]
    # Classify the current turn, not the entire thread. Full history remains in
    # raw.messages for evidence such as a prior confirmation prompt.
    body = customer_text[-1] if customer_text else ""
    if not body:
        body = str(raw.get("body", raw.get("description", "")))
    normalized = NormalizedTicket(
        subject=str(raw.get("subject", "")),
        body=body,
        email=str(raw.get("email", "")),
        channel=str(raw.get("channel", "email")),
    )
    return audited(state, "ingest", {"ticket": state.ticket.model_copy(update={"normalized": normalized})},
                   f"ticket {raw.get('id', 'unknown')} normalized")
