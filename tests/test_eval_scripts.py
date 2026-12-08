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


def test_eval_fixture_aligns_normal_order_identity_but_keeps_mismatch_case(tmp_path, monkeypatch):
    database = tmp_path / "mock.db"
    monkeypatch.setattr(eval_run, "MOCK_DB_PATH", str(database))
    scenarios = {item["id"]: item for item in eval_run.load_scenarios()}

    for scenario_id in ("damaged_1", "address_change_2"):
        scenario = scenarios[scenario_id]
        eval_run.reset_mock_database(scenario)
        order = mock_db.get("orders", "id", scenario["ticket"]["order_id"], str(database))
        assert order["email"] == scenario["ticket"]["email"]

    mismatch = scenarios["identity_mismatch_1"]
    eval_run.reset_mock_database(mismatch)
    order = mock_db.get("orders", "id", mismatch["ticket"]["order_id"], str(database))
    assert order["email"] != mismatch["ticket"]["email"]


def test_eval_fixture_aligns_tracking_and_fulfillment_to_scenario(tmp_path, monkeypatch):
    database = tmp_path / "mock.db"
    monkeypatch.setattr(eval_run, "MOCK_DB_PATH", str(database))
    scenarios = {item["id"]: item for item in eval_run.load_scenarios()}
    for scenario_id in ("damaged_1", "cancel_before_fulfillment_1", "wismo_lost_2"):
        scenario = scenarios[scenario_id]
        eval_run.reset_mock_database(scenario)
        order = mock_db.get("orders", "id", scenario["ticket"]["order_id"], str(database))
        tracking = mock_db.get("tracking", "tracking_number", order["tracking_number"], str(database))
        if scenario_id == "damaged_1":
            assert tracking["status"] == "delivered"
        elif scenario_id == "cancel_before_fulfillment_1":
            assert order["fulfillment_status"] == "unfulfilled"
        else:
            assert tracking["status"] == "lost"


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
