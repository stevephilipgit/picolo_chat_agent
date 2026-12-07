from types import SimpleNamespace

from agent.llm import FakeLLM, LLMDecisionOutput, LLMUsage
from agent.state import Classification
from evals.fake_scripts import SCENARIO_CLASSIFICATIONS, scripts_for
from evals import run as eval_run
from mock_server import db as mock_db


def test_fake_script_is_registered_for_every_scenario():
    scenarios = eval_run.load_scenarios()
    assert {scenario["id"] for scenario in scenarios} <= set(SCENARIO_CLASSIFICATIONS)
    assert "demo_approval_over_cap" in SCENARIO_CLASSIFICATIONS
    for scenario in scenarios:
        llm = FakeLLM(scripts_for(scenario))
        assert llm.generate_structured("classify", "", {}, Classification, "fake")
        assert llm.generate_structured("decide", "", {}, LLMDecisionOutput, "fake")
        assert llm.generate_text("reply", "", {}, "fake")


def test_reset_mock_fixtures_adds_mismatch_customer_and_clears_calls(tmp_path, monkeypatch):
    database = tmp_path / "mock.db"
    monkeypatch.setattr(eval_run, "MOCK_DB_PATH", str(database))
    scenario = next(item for item in eval_run.load_scenarios() if item["id"] == "identity_mismatch_1")
    eval_run.reset_mock_database(scenario)
    with mock_db.connect(str(database)) as db:
        customer = db.execute("SELECT data FROM customers WHERE lower(json_extract(data, '$.email')) = ?",
                              (scenario["ticket"]["email"].lower(),)).fetchone()
        ticket = db.execute("SELECT data FROM tickets WHERE id = ?", (scenario["ticket"]["id"],)).fetchone()
        calls = db.execute("SELECT count(*) FROM write_calls").fetchone()[0]
    assert customer is not None
    assert ticket is not None
    assert calls == 0


def test_metrics_use_llm_usage_linter_state_and_mock_write_log():
    llm = SimpleNamespace(usage=[LLMUsage("classify", "fake", 12, 5, 8), LLMUsage("reply", "fake", 7, 9, 4)])
    assert eval_run._tokens_from_usage(llm) == 33
    state = SimpleNamespace(
        guardrail=SimpleNamespace(passed=True, approval_required=False),
        decision=SimpleNamespace(resolution=SimpleNamespace(value="refund")),
        reply=SimpleNamespace(linter_passed=True), errors=[],
    )
    actual_calls = [
        {"path": "/shopify/orders/1001/refunds"},
        {"path": "/gorgias/tickets/5001/messages"},
    ]
    assert eval_run._unauthorized_write_count(actual_calls, state) == 0
    blocked = SimpleNamespace(**{**state.__dict__, "guardrail": SimpleNamespace(passed=False, approval_required=True)})
    assert eval_run._unauthorized_write_count(actual_calls, blocked) == 1
