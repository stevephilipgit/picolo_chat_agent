"""Run a small set of real-model customer conversations against the mock-backed API."""
from __future__ import annotations

import json
import os
import sqlite3
import argparse
from pathlib import Path
from typing import Any

import httpx


BASE = os.getenv("PICOLO_BASE_URL", "http://127.0.0.1:18085").rstrip("/")
MOCK_DB = Path(os.getenv("DATABASE_PATH", "./data/picolo.db")).resolve()
OUT = Path(os.getenv("PICOLO_CONVERSATION_REPORT_DIR", "qa_report/live_agent_conversations"))

SCENARIOS = [
    {
        "file": "01_greeting_then_order_lookup.md", "tag": "conversation, greeting, order-lookup",
        "title": "Greeting followed by an order lookup", "email": "customer1@example.com", "order": 1001,
        "turns": ["hii", "Where is order #1001?"],
    },
    {
        "file": "02_delayed_shipment_followup.md", "tag": "shipping, tracking, follow-up",
        "title": "Stuck shipment with a status follow-up", "email": "customer20@example.com", "order": 1041,
        "turns": ["My order #1041 has not moved for days. Can you check it?",
                  "Please tell me the latest carrier status."],
    },
    {
        "file": "03_product_question_followup.md", "tag": "product-question, faq, follow-up",
        "title": "Product question followed by an acknowledgement", "email": "customer3@example.com", "order": 1003,
        "turns": ["What is the Weekend Market Tote made from?", "Thanks, that answers it."],
    },
    {
        "file": "04_damaged_item_request.md", "tag": "damaged-item, replacement, policy",
        "title": "Damaged item and replacement request", "email": "customer3@example.com", "order": 1052,
        "turns": ["The item in order #1052 arrived damaged. Please help.",
                  "I would prefer a replacement if policy allows it."],
    },
    {
        "file": "05_return_refund_followup.md", "tag": "return, refund, action-verification",
        "title": "Refund request after a received return", "email": "customer2@example.com", "order": 1100,
        "turns": ["The return for order #1100 arrived. Please refund me.",
                  "Can you confirm whether the refund has been processed?"],
    },
    {
        "file": "06_porch_theft_and_safe_followup.md", "tag": "porch-theft, SHIP-8, escalation-continuity",
        "title": "Porch theft handoff followed by an order lookup", "email": "customer10@example.com", "order": 1059,
        "turns": ["Order #1059 says delivered, but it was stolen from my porch. Please help.",
                  "Where is order #1059 now?"],
    },
    {
        "file": "07_human_request_and_order_lookup.md", "tag": "human-request, escalation, follow-up",
        "title": "Explicit human request followed by a status check", "email": "customer11@example.com", "order": 1060,
        "turns": ["Please connect me with a human support representative.",
                  "Before they reply, can you tell me the status of order #1060?"],
    },
]


def read_order(order_id: int) -> dict[str, Any] | None:
    if not MOCK_DB.exists():
        return None
    uri = f"file:{MOCK_DB.as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        row = db.execute("SELECT data FROM orders WHERE id = ?", (order_id,)).fetchone()
    return json.loads(row[0]) if row else None


def value_block(value: Any) -> str:
    if value is None:
        return "None"
    return "```json\n" + json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n```"


def audit_value(state: dict[str, Any] | None, node: str) -> str:
    if not state:
        return "No agent state was returned."
    entry = next((item for item in state.get("audit", []) if item.get("node") == node), None)
    return str((entry or {}).get("output_summary") or "No audit entry.")


def model_telemetry(state: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not state:
        return []
    return [
        {"node": item.get("node"), "provider": item.get("provider"), "model": item.get("model"), "tokens": item.get("tokens"),
         "latency_ms": item.get("latency_ms"), "fallback_or_error": item.get("error")}
        for item in state.get("audit", []) if item.get("model") or item.get("error")
    ]


def run() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    parser = argparse.ArgumentParser(description="Run independent real-LLM Picolo conversations.")
    parser.add_argument("--only", action="append", choices=[item["file"] for item in SCENARIOS],
                        help="Only run the named conversation file; may be supplied more than once.")
    args = parser.parse_args()
    scenarios = [item for item in SCENARIOS if not args.only or item["file"] in args.only]
    with httpx.Client(timeout=120) as client:
        health = client.get(f"{BASE}/health")
        health.raise_for_status()
        mode = health.json().get("llm_mode")
        if mode != "live":
            raise RuntimeError(f"Expected live LLM mode, got {mode!r}.")

        index_rows = [
            "# Real LLM Customer Conversation Runs",
            "",
            f"- Agent: `{BASE}`",
            f"- LLM mode reported by agent: `{mode}`",
            "- Integrations: persistent local mock services",
            "- Each scenario below is an independent customer conversation; its turns share one conversation.",
        "- Individual conversation files include the actual model/provider, fallback indicators, and read/action evidence.",
            "",
            "| Scenario | File | Final queue status |",
            "|---|---|---|",
        ]

        for scenario in scenarios:
            created_response = client.post(f"{BASE}/conversations", json={
                "email": scenario["email"], "order_id": scenario["order"],
            })
            created_response.raise_for_status()
            created = created_response.json()
            conversation_id = created["conversation"]["id"]
            token = created["access_token"]
            headers = {"X-Conversation-Token": token}
            turn_rows: list[dict[str, Any]] = []
            for turn_number, body in enumerate(scenario["turns"], start=1):
                response = client.post(
                    f"{BASE}/conversations/{conversation_id}/messages",
                    headers=headers,
                    json={"body": body, "client_message_id": f"live-{conversation_id}-{turn_number}"},
                )
                response.raise_for_status()
                result = response.json()
                detail_response = client.get(f"{BASE}/operator/conversations/{conversation_id}")
                detail_response.raise_for_status()
                detail = detail_response.json()
                state = detail.get("agent_state") or detail.get("open_escalation_state")
                action_card = (result.get("assistant") or {}).get("action")
                status = (result.get("conversation") or {}).get("status")
                assistant_body = (result.get("assistant") or {}).get("body")
                turn_rows.append({
                    "number": turn_number,
                    "customer": body,
                    "assistant": assistant_body,
                    "handler": "Picolo AI" if assistant_body else "Human support representative",
                    "queue_owner": "Human support" if status in {"escalated", "human_owned", "pending"}
                    or (action_card or {}).get("status") in {"escalated", "pending"} else "None",
                    "conversation_status": status,
                    "action_card": action_card,
                    "intents": (state or {}).get("classification", {}).get("intents"),
                    "decision": (state or {}).get("decision", {}).get("resolution"),
                    "policy_rules": (state or {}).get("policy_result", {}).get("rule_ids"),
                    "policy_reasons": (state or {}).get("policy_result", {}).get("reasons"),
                    "rationale": (state or {}).get("decision", {}).get("rationale"),
                    "executed_action": (state or {}).get("action_result", {}).get("action_taken"),
                    "action_result": (state or {}).get("action_result", {}).get("api_response"),
                    "classification_audit": audit_value(state, "classify"),
                    "decision_audit": audit_value(state, "decide"),
                    "investigation_audit": audit_value(state, "investigate"),
                    "errors": (state or {}).get("errors", []),
                    "model_telemetry": model_telemetry(state),
                    "order_after_turn": read_order(scenario["order"]),
                })

            final_detail_response = client.get(f"{BASE}/operator/conversations/{conversation_id}")
            final_detail_response.raise_for_status()
            final_detail = final_detail_response.json()
            latest_state = final_detail.get("agent_state") or {}
            all_calls_response = client.get(f"{BASE}/operator/calls")
            all_calls_response.raise_for_status()
            ticket_id = (final_detail.get("conversation", {}).get("latest_run") or {}).get("ticket_id")
            related_calls = [call for call in all_calls_response.json()
                             if ticket_id is not None and f"/tickets/{ticket_id}" in call.get("path", "")]
            headings = [
                f"# {scenario['title']}", "",
                f"**Tag:** `{scenario['tag']}`  ",
                f"**Conversation ID:** `{conversation_id}`  ",
                f"**Customer:** `{scenario['email']}`  ",
                f"**Order context:** `#{scenario['order']}`  ",
                f"**LLM mode:** `{mode}`  ",
                f"**Ticket ID:** `{ticket_id}`", "",
                "## Conversation", "",
            ]
            for item in turn_rows:
                headings.extend([
                    f"### Turn {item['number']}", "",
                    f"**Customer:** {item['customer']}", "",
                    f"**Picolo AI:** {item['assistant'] or '[No customer-facing reply returned.]'}", "",
                    f"**Handler:** {item['handler']}  ",
                    f"**Queue owner:** {item['queue_owner']}  ",
                    f"**Conversation status:** `{item['conversation_status']}`  ",
                    f"**Intent(s):** `{', '.join(item['intents'] or [])}`  ",
                    f"**Decision:** `{item['decision']}`; rules `{', '.join(item['policy_rules'] or [])}`  ",
                    f"**Policy reason:** {'; '.join(item['policy_reasons'] or []) or 'Not returned'}  ",
                    f"**Executed action:** `{item['executed_action']}`  ",
                    f"**Action card:** {value_block(item['action_card'])}", "",
                    "**Agent decision rationale**", "", item["rationale"] or "Not returned.", "",
                    "**Investigation trace**", "",
                    f"- Classifier: `{item['classification_audit']}`",
                    f"- Investigator: `{item['investigation_audit']}`",
                    f"- Decision node: `{item['decision_audit']}`",
                    f"- Model calls and latency: {value_block(item['model_telemetry'])}",
                    f"- Errors: `{json.dumps(item['errors'])}`", "",
                    "**Verified order state after the turn (read-only database snapshot)**", "",
                    value_block(item["order_after_turn"]), "",
                ])
            if latest_state:
                headings.extend([
                    "## Final run summary", "",
                    f"- Final resolution: `{(latest_state.get('decision') or {}).get('resolution')}`",
                    f"- Final policy rules: `{', '.join((latest_state.get('policy_result') or {}).get('rule_ids', []))}`",
                    f"- Final conversation status: `{(final_detail.get('conversation') or {}).get('status')}`",
                    f"- Final action result: {value_block((latest_state.get('action_result') or {}).get('api_response'))}",
                    "",
                ])
            headings.extend(["## Related helpdesk mock calls", "", value_block(related_calls), ""])
            (OUT / scenario["file"]).write_text("\n".join(headings), encoding="utf-8")
            final_outcome = turn_rows[-1]["conversation_status"] if turn_rows else "unknown"
            index_rows.append(f"| {scenario['title']} | [{scenario['file']}]({scenario['file']}) | {final_outcome} |")
            print(f"Wrote {scenario['file']} ({len(turn_rows)} turns; final status {final_detail['conversation']['status']})")

        if not args.only:
            (OUT / "README.md").write_text("\n".join(index_rows) + "\n", encoding="utf-8")
            print(f"Index: {OUT / 'README.md'}")


if __name__ == "__main__":
    run()
