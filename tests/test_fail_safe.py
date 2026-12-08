from evals.run import (
    _apply_scenario_matches, _pipeline_has_errors, _raise_on_replay_cache_miss,
    exit_code_for, output_scorecard,
)
from agent.llm import CacheMissError
from agent.state import AgentState, ApprovalState, AuditEntry, NormalizedTicket, TicketState
from datetime import datetime, timezone
import pytest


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
    card = output_scorecard([
        {"expected_resolution": "escalate", "resolution": "escalate", "pipeline_error": True,
         "resolution_matched": False, "action_matched": False, "score": 0, "tokens_used": 0},
        {"expected_resolution": "refund", "resolution": "escalate", "pipeline_error": False,
         "resolution_matched": False, "action_matched": False, "score": 0, "tokens_used": 0},
        {"expected_resolution": "escalate", "resolution": "escalate", "pipeline_error": False,
         "resolution_matched": True, "action_matched": True, "score": 2, "tokens_used": 0},
    ])
    assert card["correct_escalation_rate"] == 0.5
    assert "| Metric | Value |" in capsys.readouterr().out


def test_scorecard_reports_observed_mode_date_and_fake_label(capsys, tmp_path):
    card = output_scorecard([
        {"expected_resolution": "reply_only", "resolution": "reply_only", "pipeline_error": False,
         "resolution_matched": True, "action_matched": True, "score": 2, "tokens_used": 0,
         "reply_lint_pass": True, "llm_mode": "fake", "unauthorized_actions": 0},
    ], str(tmp_path / "scorecard.json"))
    assert card["mode"] == "fake"
    assert card["run_date"]
    assert card["llm_modes"] == {"fake": 1}
    assert exit_code_for(card) == 0
    assert "FakeLLM" not in capsys.readouterr().out  # The CLI table labels mode; UI adds the plumbing-only note.


def test_lint_rate_uses_only_scenarios_that_reached_reply_linter(capsys):
    card = output_scorecard([
        {"expected_resolution": "reply_only", "resolution": "reply_only", "resolution_matched": True,
         "action_matched": True, "score": 2, "tokens_used": 0, "reply_lint_pass": True,
         "llm_mode": "fake", "pipeline_error": False},
        {"expected_resolution": "reply_only", "resolution": "reply_only", "resolution_matched": True,
         "action_matched": True, "score": 2, "tokens_used": 0, "reply_lint_pass": True,
         "llm_mode": "fake", "pipeline_error": False},
        {"expected_resolution": "escalate", "resolution": "escalate", "resolution_matched": True,
         "action_matched": True, "score": 2, "tokens_used": 0, "reply_lint_pass": None,
         "llm_mode": "fake", "pipeline_error": False},
    ])
    assert card["reply_lint_pass_rate"] == 1.0


def test_eval_exit_code_fails_when_mock_log_reports_unauthorized_write():
    assert exit_code_for({"unauthorized_actions": 1}) == 1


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


def test_pending_approval_is_a_valid_pipeline_handoff():
    state = AgentState(ticket=TicketState(
        raw={"id": 1}, normalized=NormalizedTicket(subject="", body="", email="", channel="email"),
    ), approval=ApprovalState(status="pending"))
    assert _pipeline_has_errors(state) is False
    state.errors.append("act: failed")
    assert _pipeline_has_errors(state) is True


def test_eval_replay_cache_miss_raises_loudly():
    state = AgentState(ticket=TicketState(
        raw={"id": 1}, normalized=NormalizedTicket(subject="", body="", email="", channel="email"),
    ), errors=["classify: CacheMissError: No recorded response for task classify"])
    with pytest.raises(CacheMissError, match="No recorded response"):
        _raise_on_replay_cache_miss(state)
