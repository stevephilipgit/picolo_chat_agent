from agent.llm import FakeLLM, LLMDecisionOutput
from agent.state import Classification
from evals.fake_scripts import SCENARIO_CLASSIFICATIONS, scripts_for
from evals import run as eval_run
from mock_server import db as mock_db


def test_fake_script_is_registered_for_every_scenario():
    scenarios = eval_run.load_scenarios()
    assert set(SCENARIO_CLASSIFICATIONS) == {scenario["id"] for scenario in scenarios}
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
