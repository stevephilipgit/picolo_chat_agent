"""Load local configuration and supervise the mock and agent Uvicorn servers."""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
import time
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def _dotenv_value(raw: str) -> str:
    if raw.startswith("'") or raw.startswith('"'):
        quote = raw[0]
        end = raw.find(quote, 1)
        if end < 0:
            raise ValueError("Unclosed quoted value in .env")
        trailing = raw[end + 1:].strip()
        if trailing and not trailing.startswith("#"):
            raise ValueError("Unexpected text after quoted .env value")
        value = raw[1:end]
        if quote == '"':
            value = value.replace("\\n", "\n").replace("\\r", "\r").replace('\\"', '"').replace("\\\\", "\\")
        return value
    return re.sub(r"\s+#.*$", "", raw).strip()


def load_env_file(path: Path, environ: dict[str, str] | None = None) -> dict[str, str]:
    """Load KEY=VALUE lines without shell evaluation or printing secret values."""
    target = os.environ if environ is None else environ
    loaded: dict[str, str] = {}
    if not path.is_file():
        return loaded
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _ASSIGNMENT.match(line)
        if not match:
            continue
        key, raw_value = match.groups()
        try:
            value = _dotenv_value(raw_value)
        except ValueError as error:
            raise ValueError(f"Invalid .env assignment on line {line_number}: {error}") from None
        target.setdefault(key, value)
        loaded[key] = target[key]
    return loaded


def run_servers(*, read_dotenv: bool = True) -> int:
    os.chdir(ROOT)
    if read_dotenv:
        load_env_file(ROOT / ".env")
    # Live model use is the normal app path; explicit shell/.env values take priority.
    os.environ.setdefault("LLM_MODE", "live")
    os.environ.setdefault("OPERATOR_TOKEN", secrets.token_urlsafe(32))
    os.environ.setdefault("APPROVAL_TOKEN", secrets.token_urlsafe(32))
    os.environ.setdefault("OPERATOR_NAME", "Support Team")
    os.environ.setdefault("APPROVER_NAME", "Support Approver")
    os.environ.setdefault("AGENT_DATABASE_PATH", "agent_data/customer_sandbox.db")
    os.environ.setdefault("DATABASE_PATH", "data/customer_sandbox.db")
    commands = [
        [sys.executable, "-m", "uvicorn", "mock_server.main:app", "--host", "127.0.0.1", "--port", "8000"],
        [sys.executable, "-m", "uvicorn", "agent.api:app", "--host", "127.0.0.1", "--port", "8081"],
    ]
    processes: list[subprocess.Popen] = []
    try:
        for command in commands:
            processes.append(subprocess.Popen(command, cwd=ROOT, env=os.environ.copy()))
        print("Mock API: http://127.0.0.1:8000")
        print("Customer storefront: http://127.0.0.1:8081/")
        print("Support operator console: http://127.0.0.1:8081/operator")
        print("Engineering workbench: http://127.0.0.1:8081/ui/")
        print("Press Ctrl+C to stop both servers.")
        while True:
            for process in processes:
                status = process.poll()
                if status is not None:
                    return status or 0
            time.sleep(0.5)
    except KeyboardInterrupt:
        return 0
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            if process.poll() is None:
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-dotenv", action="store_true", help="do not read the local .env file")
    arguments = parser.parse_args()
    raise SystemExit(run_servers(read_dotenv=not arguments.no_dotenv))
