from agent.nodes.common import audited
from agent.state import AgentState, EvidenceFact, IdentityEvidence


def identity_check(state: AgentState) -> dict:
    order_id = state.classification.order_id or state.evidence.resolved_order_id
    order_fact: EvidenceFact | None = next(
        (fact for fact in state.evidence.orders
         if isinstance(fact.value, dict) and fact.value.get("id") == order_id),
        None,
    )
    if order_fact is None:
        result = IdentityEvidence(verified=None, reason="Deferred until order evidence is available.")
    else:
        order_email = str(order_fact.value.get("email", ""))
        ticket_email = state.ticket.normalized.email
        verified = bool(ticket_email) and ticket_email.casefold() == order_email.casefold()
        result = IdentityEvidence(
            verified=verified,
            reason="Ticket email matches order email." if verified else "Ticket email does not match order email.",
        )
    return audited(state, "identity_check", {"identity": result}, result.reason)
