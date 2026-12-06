from datetime import datetime, timezone

from agent.state import AgentState, AuditEntry, NormalizedTicket


def test_agent_state_json_round_trip():
    state = AgentState(
        ticket={
            "raw": {"id": 5001, "custom": ["preserved", 3]},
            "normalized": {
                "subject": "Where is my order?",
                "body": "Please help",
                "email": "customer1@example.com",
                "channel": "email",
            },
        },
        audit=[AuditEntry(
            node="classify",
            timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
            input_summary="ticket 5001",
            output_summary="shipping delay",
        )],
    )
    restored = AgentState.model_validate_json(state.model_dump_json())
    assert restored == state
    assert restored.ticket.raw["custom"] == ["preserved", 3]
