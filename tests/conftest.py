import os
import tempfile

import pytest


def pytest_configure():
    # Import-time defaults must be deterministic and must never come from a developer .env.
    os.environ["LLM_MODE"] = "replay"
    os.environ["LLM_PROVIDER"] = "groq"
    os.environ["DATABASE_PATH"] = os.path.join(tempfile.gettempdir(), "picolo-agent-pytest-mock.db")
    for key in ("ANTHROPIC_API_KEY",):
        os.environ.pop(key, None)
    if os.environ.get("RUN_LIVE") != "1":
        os.environ.pop("GROQ_API_KEY", None)


@pytest.fixture(autouse=True)
def isolate_application_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_DATABASE_PATH", str(tmp_path / "agent.db"))
    monkeypatch.setenv("LLM_MODE", "replay")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_DAILY_REQUEST_BUDGET", "80")
    monkeypatch.setenv("INVESTIGATE_LLM_LOOP", "0")
    monkeypatch.setenv("AGENT_API_TIMEOUT_SECONDS", "0.1")
    monkeypatch.setenv("AGENT_API_RETRIES", "0")
    for key in ("ANTHROPIC_API_KEY",):
        monkeypatch.delenv(key, raising=False)
    if os.getenv("RUN_LIVE") != "1":
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
