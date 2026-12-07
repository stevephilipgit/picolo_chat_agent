#!/usr/bin/env python3
"""Run the two seeded example tickets through the real live agent graph.

The mock server must already be running. This script reads only shell environment
variables and deliberately does not load a dotenv file.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SAMPLES = (
    (5001, "stuck shipment with two prior contacts"),
    (5020, "stuck shipment with no prior contacts"),
)
RATE_HEADERS = (
    "x-ratelimit-remaining-requests",
    "x-ratelimit-remaining-tokens",
    "x-ratelimit-reset-requests",
    "x-ratelimit-reset-tokens",
)


def mask_secrets(value: Any) -> str:
    text = str(value)
    text = re.sub(r"gsk_[A-Za-z0-9_-]+", "gsk_[REDACTED]", text)
    return text


def call_log_rows(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        rows = value.get("calls", value.get("items", []))
        if isinstance(rows, list):
            return rows
    return []


def branch_for(node: str, state: Any) -> str:
    if node == "decide" and state.decision:
        return state.decision.resolution.value
    if node == "guardrail" and state.guardrail:
        if state.guardrail.passed:
            return "action"
        if state.guardrail.approval_required:
            return "approval"
        return "escalate-or-reply"
    if node == "act":
        return state.action_result.action_taken or "write-skipped"
    if node == "reply":
        return "reply-drafted"
    if node == "audit":
        return "complete"
    return "continue"


def rate_limit_headers(llm: Any) -> dict[str, str]:
    providers = getattr(llm, "_providers", [llm])
    result: dict[str, str] = {}
    for provider in providers:
        result.update(getattr(provider, "last_rate_limit_headers", {}) or {})
    return result


def main() -> int:
    if os.getenv("RUN_LIVE") != "1":
        print("Set RUN_LIVE=1 in the shell to enable live smoke checks.")
        return 2
    if os.getenv("LLM_MODE", "").lower() != "live":
        print("Set LLM_MODE=live in the shell to enable live smoke checks.")
        return 2
    if not os.getenv("GROQ_API_KEY"):
        print("GROQ_API_KEY must be exported in the shell; its value is never printed.")
        return 2

    from agent.graph import GraphRuntime
    from agent.tools.client import ApiClient

    mock_url = os.getenv("MOCK_API_BASE_URL", "http://localhost:8000")
    agent_db = os.getenv("AGENT_DATABASE_PATH", "agent_data/agent.db")
    api = ApiClient(mock_url)
    runtime = GraphRuntime(database_path=agent_db, api_base_url=mock_url)
    try:
        before_calls = call_log_rows(api.request_json("GET", "/_calls"))
        print("Picolo live graph smoke run")
        for ticket_id, label in SAMPLES:
            ticket = api.request_json("GET", f"/gorgias/tickets/{ticket_id}")
            state = runtime.process(ticket)
            print(f"\n=== Ticket {ticket_id}: {label} ===")
            usages: dict[str, list[Any]] = {}
            for usage in runtime.services.llm.usage:
                usages.setdefault(usage.task, []).append(usage)
            for entry in runtime.trace(ticket_id):
                task = entry.node.removesuffix(":error")
                task_usages = usages.get(task, [])
                usage = task_usages.pop(0) if task_usages else None
                model = usage.model if usage else "code/no model call"
                tokens = (usage.input_tokens + usage.output_tokens) if usage else 0
                latency = f"{usage.latency_ms}ms" if usage else "n/a"
                rules = ",".join(state.policy_result.rule_ids) if state.policy_result else "none"
                print(
                    f"node={entry.node} model={model} tokens={tokens} latency={latency} "
                    f"branch={branch_for(task, state)} rule_fired={rules}"
                )
            print(f"Decision: {state.decision.model_dump_json() if state.decision else 'unavailable'}")
            print(f"Final reply: {state.reply.draft or 'unavailable'}")

        after_calls = call_log_rows(api.request_json("GET", "/_calls"))
        print("\n=== Mock write call log (this run) ===")
        print(json.dumps(after_calls[len(before_calls):], indent=2, default=str))
        headers = rate_limit_headers(runtime.services.llm)
        print("\n=== Remaining Groq rate-limit headers ===")
        for header in RATE_HEADERS:
            print(f"{header}: {headers.get(header, 'unavailable')}")
        return 0
    except Exception as error:
        print(f"Live smoke failed: {mask_secrets(type(error).__name__ + ': ' + str(error))}")
        return 1
    finally:
        runtime.close()
        api.close()


if __name__ == "__main__":
    sys.exit(main())
