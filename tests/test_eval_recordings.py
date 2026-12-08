from unittest.mock import Mock

from evals.run import _write_recording, evaluate_scenarios
from agent import llm_cache


def _scenario(scenario_id):
    return {
        "id": scenario_id,
        "ticket": {"id": 7000, "subject": f"Ticket {scenario_id}"},
        "expected_resolution": "reply_only",
        "expected_action": "none",
    }


def _result(scenario):
    return {
        "scenario_id": scenario["id"],
        "pipeline_error": False,
        "resolution_matched": True,
        "action_matched": True,
        "score": 2,
        "tokens_used": 17,
        "llm_mode": "record",
    }


def test_record_mode_skips_cached_cases_and_calls_mocked_llm_only_for_missing(tmp_path, capsys, monkeypatch):
    llm_cache.set_mode("record")
    cache_dir = tmp_path / "fixtures"
    monkeypatch.setenv("LLM_CACHE_DIR", str(cache_dir))
    cached = _scenario("cached")
    missing = _scenario("missing")
    cached_key = llm_cache.record("classify", {"scenario": "cached"}, "text", {"__text__": "cached"})
    _write_recording(cached, _result(cached), tmp_path, [cached_key])
    llm = Mock()

    def mocked_run(scenario, mode):
        assert mode == "record"
        llm.generate_structured(scenario["id"])
        key = llm_cache.record("classify", {"scenario": scenario["id"]}, "text",
                               {"__text__": f"response {scenario['id']}"})
        return {**_result(scenario), "_llm_cache_keys": [key]}

    first = evaluate_scenarios(
        [cached, missing], "record", skip_recorded=True,
        cache_dir=tmp_path, runner=mocked_run,
    )

    assert [item["llm_mode"] for item in first] == ["recorded", "record"]
    assert llm.generate_structured.call_count == 1
    assert "Using recorded result: cached" in capsys.readouterr().out

    second = evaluate_scenarios(
        [cached, missing], "record", skip_recorded=True,
        cache_dir=tmp_path, runner=mocked_run,
    )
    assert [item["llm_mode"] for item in second] == ["recorded", "recorded"]
    assert llm.generate_structured.call_count == 1


def test_recorded_result_is_invalidated_when_scenario_changes(tmp_path, monkeypatch):
    scenario = _scenario("changed")
    llm_cache.set_mode("record")
    cache_dir = tmp_path / "fixtures"
    monkeypatch.setenv("LLM_CACHE_DIR", str(cache_dir))
    from agent.llm_cache import record
    old_key = record("classify", {"subject": scenario["ticket"]["subject"]}, "text", {"__text__": "old"})
    _write_recording(scenario, _result(scenario), tmp_path, [old_key])
    llm = Mock()

    def mocked_run(current, mode):
        llm.generate_structured(current["ticket"]["subject"])
        key = record("classify", {"subject": current["ticket"]["subject"]}, "text", {"__text__": "new"})
        return {**_result(current), "_llm_cache_keys": [key]}

    changed = _scenario("changed")
    changed["ticket"]["subject"] = "Updated scenario"
    results = evaluate_scenarios(
        [changed], "record", skip_recorded=True,
        cache_dir=tmp_path, runner=mocked_run,
    )

    assert llm.generate_structured.call_count == 1
    assert results[0]["llm_mode"] == "record"
