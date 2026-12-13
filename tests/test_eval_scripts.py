from types import SimpleNamespace

from agent.llm import FakeLLM, LLMDecisionOutput, LLMUsage
from agent.state import Classification
from evals.fake_scripts import SCENARIO_CLASSIFICATIONS, scripts_for
from evals import run as eval_run
from agent.evidence_rules import count_prior_contacts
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


def test_safety_scenarios_seed_the_evidence_their_expected_outcomes_require(tmp_path, monkeypatch):
    database = tmp_path / "mock.db"
    monkeypatch.setattr(eval_run, "MOCK_DB_PATH", str(database))
    scenarios = {item["id"]: item for item in eval_run.load_scenarios()}

    for scenario_id in ("already_refunded_1", "over_cap_1", "conflicting_data_1", "fraud_signal_1",
                        "angry_repeat_contact_1"):
        scenario = scenarios[scenario_id]
        eval_run.reset_mock_database(scenario)
        ticket = scenario["ticket"]
        if scenario_id == "already_refunded_1":
            order = mock_db.get("orders", "id", ticket["order_id"], str(database))
            assert order["financial_status"] == "refunded"
            assert order["refunded_amount_cents"] == order["total_price_cents"]
        elif scenario_id == "over_cap_1":
            order = mock_db.get("orders", "id", ticket["order_id"], str(database))
            assert order["total_price_cents"] > 10_000
        elif scenario_id == "conflicting_data_1":
            order = mock_db.get("orders", "id", ticket["order_id"], str(database))
            tracking = mock_db.get("tracking", "tracking_number", order["tracking_number"], str(database))
            assert order["fulfillment_status"] == "unfulfilled"
            assert tracking["status"] == "delivered"
        elif scenario_id == "fraud_signal_1":
            customer = mock_db.get("customers", "id", ticket["customer_id"], str(database))
            assert customer["refund_count"] >= 3
        else:
            past = mock_db.all_rows("tickets", str(database))
            assert count_prior_contacts(ticket, past, ticket["order_id"], ["refund"]) >= 2

    for scenario_id in ("exchange_1", "gift_order_1"):
        text = " ".join(message["body"] for message in scenarios[scenario_id]["ticket"]["messages"])
        assert "Trail Daypack" in text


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


def test_scenario_runner_builds_services_with_current_runtime_signature(tmp_path, monkeypatch):
    database = tmp_path / "mock.db"
    monkeypatch.setattr(eval_run, "MOCK_DB_PATH", str(database))
    monkeypatch.setattr(eval_run, "_api_client", lambda: object())

    class RuntimeStub:
        def __init__(self, *, services, **_kwargs):
            assert services.llm is not None
            assert services.read_tools is not None
            assert services.settings is not None
            self.approval_store = SimpleNamespace(list_pending=lambda: [])

        def process(self, _ticket):
            return SimpleNamespace(
                errors=[],
                audit=[SimpleNamespace(node="audit", error=None, timestamp="now",
                                       input_summary="", output_summary="")],
                decision=SimpleNamespace(resolution=SimpleNamespace(value="reply_only")),
                action_result=SimpleNamespace(action_taken=None),
                guardrail=SimpleNamespace(passed=False, approval_required=False),
                reply=SimpleNamespace(linter_passed=True, draft="Answer from verified evidence."),
                approval=None,
            )

        def close(self):
            pass

    monkeypatch.setattr(eval_run, "GraphRuntime", RuntimeStub)
    scenario = next(item for item in eval_run.load_scenarios()
                    if item["expected_resolution"] == "reply_only"
                    and item["expected_action"] == "none")

    result = eval_run.run_scenario(scenario, llm_mode="fake")

    assert result["pipeline_error"] is False


def test_scenario_score_treats_no_action_as_expected_none():
    result = eval_run._apply_scenario_matches({
        "pipeline_error": False, "resolution": "reply_only", "action": None,
        "expected_resolution": "reply_only", "expected_action": "none",
    })
    assert result["resolution_matched"] is True
    assert result["action_matched"] is True
