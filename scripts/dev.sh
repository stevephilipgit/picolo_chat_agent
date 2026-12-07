#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
VENV="$ROOT/.venv"
if [[ ! -x "$VENV/bin/python" ]]; then
  python3 -m venv "$VENV"
fi
source "$VENV/bin/activate"
python -m pip install -r requirements.txt

uvicorn mock_server.main:app --host 127.0.0.1 --port 8000 &
MOCK_PID=$!
uvicorn agent.api:app --host 127.0.0.1 --port 8081 &
AGENT_PID=$!
cleanup() {
  kill "$AGENT_PID" "$MOCK_PID" 2>/dev/null || true
  wait "$AGENT_PID" "$MOCK_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM
echo "Mock API: http://127.0.0.1:8000"
echo "Agent UI: http://127.0.0.1:8081/ui/"
wait -n "$MOCK_PID" "$AGENT_PID"
