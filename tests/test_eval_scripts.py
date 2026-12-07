from agent.llm import FakeLLM, LLMDecisionOutput
from agent.state import Classification
from evals.fake_scripts import SCENARIO_CLASSIFICATIONS, scripts_for
from evals.run import load_scenarios


def test_fake_script_is_registered_for_every_scenario():
    scenarios = load_scenarios()
    assert set(SCENARIO_CLASSIFICATIONS) == {scenario["id"] for scenario in scenarios}
    for scenario in scenarios:
        llm = FakeLLM(scripts_for(scenario))
        assert llm.generate_structured("classify", "", {}, Classification, "fake")
        assert llm.generate_structured("decide", "", {}, LLMDecisionOutput, "fake")
        assert llm.generate_text("reply", "", {}, "fake")
