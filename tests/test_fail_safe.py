from evals.run import _apply_scenario_matches, _pipeline_has_errors, output_scorecard
from agent.state import AgentState, AuditEntry, NormalizedTicket, TicketState
from datetime import datetime, timezone


def test_failed_escalation_never_matches_or_scores():
    result = _apply_scenario_matches({
        "pipeline_error": True,
        "expected_resolution": "escalate",
        "expected_action": "none",
        "resolution": "escalate",
        "action": None,
        "resolution_matched": True,
        "action_matched": True,
        "score": 2,
    })
    assert result["resolution_matched"] is False
    assert result["action_matched"] is False
    assert result["score"] == 0


def test_correct_escalation_requires_expected_resolution_and_complete_run(capsys):
    output_scorecard([
        {"expected_resolution": "escalate", "resolution": "escalate", "pipeline_error": True,
         "resolution_matched": False, "action_matched": False, "score": 0, "tokens_used": 0},
        {"expected_resolution": "refund", "resolution": "escalate", "pipeline_error": False,
         "resolution_matched": False, "action_matched": False, "score": 0, "tokens_used": 0},
        {"expected_resolution": "escalate", "resolution": "escalate", "pipeline_error": False,
         "resolution_matched": True, "action_matched": True, "score": 2, "tokens_used": 0},
    ])
    import json
    card = json.loads(capsys.readouterr().out)
    assert card["correct_escalation_rate"] == 0.5


def test_error_detection_uses_state_errors_not_prose_substrings():
    state = AgentState(ticket=TicketState(
        raw={"id": 1}, normalized=NormalizedTicket(subject="", body="", email="", channel="email"),
    ), audit=[
        AuditEntry(node="policy", timestamp=datetime.now(timezone.utc), input_summary="", output_summary="request failed policy condition"),
        AuditEntry(node="audit", timestamp=datetime.now(timezone.utc), input_summary="", output_summary="pipeline reached audit"),
    ])
    assert _pipeline_has_errors(state) is False
    state.errors.append("CacheMissError: classify")
    assert _pipeline_has_errors(state) is True
