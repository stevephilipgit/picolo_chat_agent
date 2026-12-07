import sqlite3

from agent.graph import GraphRuntime
from mock_server.db import init_db


def test_approval_store_is_agent_only_and_mock_schema_has_no_approvals(tmp_path, monkeypatch):
    mock_database = tmp_path / "mock.db"
    agent_database = tmp_path / "agent_data" / "agent.db"
    checkpoint_database = tmp_path / "checkpoints.db"
    monkeypatch.setenv("AGENT_DATABASE_PATH", str(agent_database))
    init_db(str(mock_database))
    runtime = GraphRuntime(str(checkpoint_database), api_base_url="http://localhost:8000")
    approvals = runtime.approval_store
    assert approvals.database_path == str(agent_database)
    record = approvals.ensure_pending(
        ticket_id=5001,
        resolution="refund",
        summary="Review the refund request.",
        recommended_action="Approve the refund after verification.",
        idempotency_key="approval-test-5001",
    )

    with sqlite3.connect(mock_database) as db:
        mock_tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    with sqlite3.connect(agent_database) as db:
        agent_tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert db.execute("SELECT approval_id FROM approvals").fetchone()[0] == record.approval_id

    assert "approvals" not in mock_tables
    assert "approvals" in agent_tables
    runtime.close()
