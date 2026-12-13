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
        # A recent-order list has no single order to compare. The investigator
        # fetches the customer by the ticket email and lists only that
        # customer's orders; accept this read-only scope only when the customer
        # record and every returned order independently match the ticket email.
        if "list_orders" in state.classification.intents:
            customer = state.evidence.customer.value if state.evidence.customer else None
            ticket_email = state.ticket.normalized.email
            customer_email = customer.get("email") if isinstance(customer, dict) else None
            orders_match = all(
                isinstance(fact.value, dict)
                and str(fact.value.get("email", "")).casefold() == ticket_email.casefold()
                for fact in state.evidence.orders
            )
            if (ticket_email and customer_email
                    and str(customer_email).casefold() == ticket_email.casefold()
                    and orders_match):
                result = IdentityEvidence(
                    verified=True,
                    reason="Ticket email matches the customer record and all listed orders.",
                )
    else:
        order_email = str(order_fact.value.get("email", ""))
        ticket_email = state.ticket.normalized.email
        verified = bool(ticket_email) and ticket_email.casefold() == order_email.casefold()
        result = IdentityEvidence(
            verified=verified,
            reason="Ticket email matches order email." if verified else "Ticket email does not match order email.",
        )
    if order_fact is None and state.ticket.raw.get("account_authenticated") is True:
        result = IdentityEvidence(verified=True, reason="The signed-in customer session was verified.")
    return audited(state, "identity_check", {"identity": result}, result.reason)
