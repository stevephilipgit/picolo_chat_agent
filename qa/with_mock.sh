#!/usr/bin/env bash
# Start a throwaway mock server, run the given command, always clean up.
set -u
cd "$(dirname "$0")/.."
. /home/claude/work/picolo-agent/.venv/bin/activate
export DATABASE_PATH=${DATABASE_PATH:-/tmp/run/mock.db} AGENT_DATABASE_PATH=${AGENT_DATABASE_PATH:-/tmp/run/agent.db} MOCK_API_BASE_URL=http://127.0.0.1:8000
mkdir -p /tmp/run
python -m uvicorn mock_server.main:app --host 127.0.0.1 --port 8000 > /tmp/run/mock.log 2>&1 &
MOCK=$!
trap 'kill $MOCK 2>/dev/null' EXIT
for i in $(seq 1 30); do curl -s -m 1 localhost:8000/policies >/dev/null && break; sleep 0.5; done
"$@"
