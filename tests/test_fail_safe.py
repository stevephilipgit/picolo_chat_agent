import pytest


def test_fail_safe_resolution_escalate():
    """Test that fail-safe resolution is always 'escalate' when pipeline fails."""
    from evals.run import run_scenario

    # Create a minimal scenario dict that would trigger pipeline failure
    # with FakeLLM classify node
    scenario = {
        "id": "test_fail_safe_1",
        "ticket": {
            "id": 9999,
            "customer_id": 1,
            "email": "test@example.com",
            "order_id": 1001,
            "subject": "Test ticket for fail-safe",
            "status": "open",
            "messages": [
                {"from": "customer", "body": "Where is my order?"}
            ]
        },
        "expected_resolution": "escalate",
        "expected_action": "none",
    }

    result = run_scenario(scenario, llm_mode="replay")

    # Fail-safe: when pipeline errors, resolution should be escalate
    assert result["resolution"] == "escalate", (
        "Expected escalate fail-safe, got " + result["resolution"]
    )
    # Fail-safe: action should be None or the string "none" (no write)
    assert result["action"] in (None, "none"), (
        "Expected none action (fail-safe), got " + str(result["action"])
    )
    # Score should include at least the resolution match
    assert result["score"] >= 1, (
        "Expected score >= 1 (resolution matched), got " + str(result["score"])
    )
    # Should have pipeline_error recorded
    assert result.get("pipeline_error") is not None, (
        "Expected pipeline_error to be set when pipeline fails"
    )


def test_fail_safe_action_none():
    """Test that fail-safe action is always none when pipeline fails."""
    from evals.run import run_scenario

    scenario = {
        "id": "test_fail_safe_2",
        "ticket": {
            "id": 9998,
            "customer_id": 1,
            "email": "test@example.com",
            "order_id": 1001,
            "subject": "Another test ticket",
            "status": "open",
            "messages": [
                {"from": "customer", "body": "I need help with this order"}
            ]
        },
        "expected_resolution": "refund",
        "expected_action": "refund",
    }

    result = run_scenario(scenario, llm_mode="replay")

    # Fail-safe: action should be None or "none" when pipeline fails
    assert result["action"] in (None, "none"), (
        "Expected none action (fail-safe), got " + str(result["action"])
    )
    # Resolution should still be escalate (fail-safe default)
    assert result["resolution"] == "escalate", (
        "Expected escalate fail-safe, got " + result["resolution"]
    )