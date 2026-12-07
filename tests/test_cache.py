import pytest
import os


def test_cache_mode_is_string():
    """Test that LLM_MODE is a string value."""
    from agent.llm_cache import LLM_MODE, set_mode, get_mode
    assert isinstance(LLM_MODE, str)
    assert get_mode() in ("live", "record", "replay")


def test_cache_modes_are_valid():
    """Test that all three LLM modes are valid."""
    from agent.llm_cache import set_mode, get_mode
    for mode in ("live", "record", "replay"):
        set_mode(mode)
        assert get_mode() == mode
    # Reset to default
    set_mode("live")


def test_replay_cache_functionality():
    """Test that replay mode can cache and retrieve responses."""
    from agent.llm_cache import set_mode, get_mode, cache_key, replay, record, get

    set_mode("replay")

    # Test cache_key function
    messages = [{"from": "customer", "body": "Where is my order?"}]
    schema = {"type": "object"}
    key = cache_key("classify", messages, schema)
    assert isinstance(key, str)
    assert len(key) == 64  # SHA256 hex digest

    # Test record function
    key = record("classify", messages, schema, {"resolution": "escalate"})
    assert isinstance(key, str)

    # Test replay function
    recorded = replay({"resolution": "escalate"})
    assert recorded == {"resolution": "escalate"}

    # Test get function in replay mode - should return cached response
    result = get("classify", messages, schema)
    assert result is not None


def test_token_usage_tracking():
    """Test token usage per ticket tracking."""
    from agent.llm_cache import set_mode, get_token_usage, record_token_usage, reset_token_usage

    set_mode("live")
    ticket_id = "test_ticket_001"

    # Test reset_token_usage
    reset_token_usage(ticket_id)
    usage = get_token_usage(ticket_id)
    assert usage == {"main": 0, "fast": 0, "replay": 0}

    # Test record_token_usage
    record_token_usage(ticket_id, "main", 150)
    record_token_usage(ticket_id, "fast", 75)
    usage = get_token_usage(ticket_id)
    assert usage["main"] == 150
    assert usage["fast"] == 75


def test_fallback_chain_models(monkeypatch):
    """MAIN/FAST routing is driven by env, never by the local .env file."""
    from agent.llm import GroqLLM

    monkeypatch.setenv("GROQ_MODEL_MAIN", "openai/gpt-oss-120b")
    monkeypatch.setenv("GROQ_MODEL_FAST", "openai/gpt-oss-20b")
    llm = GroqLLM(api_key="test-key")
    assert "gpt-oss-120b" in llm._select_model("decide")
    assert "gpt-oss-20b" in llm._select_model("classify")


def test_api_routes_exist():
    """Test that all agent API routes exist and are functional."""
    from fastapi.testclient import TestClient
    from mock_server.main import app
    from mock_server.seed import seed_database
    from mock_server.db import database_path

    db_path = database_path()
    seed_database(db_path)

    with TestClient(app) as client:
        # Test POST /tickets/process
        response = client.post("/tickets/process", json={"ticket_id": 5001})
        assert response.status_code == 200, f"POST /tickets/process: {response.status_code}"

        # Test GET /tickets/{id}/trace
        trace = client.get("/tickets/5001/trace")
        assert trace.status_code == 200, f"GET /tickets/5001/trace: {trace.status_code}"
        data = trace.json()
        assert "ticket_id" in data
        assert "data" in data

        # Test GET /approvals
        approvals = client.get("/approvals")
        assert approvals.status_code == 200, f"GET /approvals: {approvals.status_code}"
        assert isinstance(approvals.json(), list)

        # Test POST /approvals/{id}/approve
        approve = client.post("/approvals/1/approve", json={})
        assert approve.status_code == 200, f"POST /approvals/1/approve: {approve.status_code}"
        assert approve.json()["status"] == "approved"

        # Test POST /approvals/{id}/reject
        reject = client.post("/approvals/1/reject", json={})
        assert reject.status_code == 200, f"POST /approvals/1/reject: {reject.status_code}"
        assert reject.json()["status"] == "rejected"