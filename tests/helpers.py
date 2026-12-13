"""Test-only model double; the actual graph and policy engine still run."""
from __future__ import annotations

from typing import Any

from agent.graph import GraphRuntime
from agent.llm import FakeLLM


def keyword_intents(ticket: dict[str, Any]) -> list[str]:
    text = " ".join(str(m.get("body", "")) for m in ticket.get("messages", [])
                    if m.get("from") in {"customer", "user"}).casefold()
    if "cancel" in text:
        return ["cancel"]
    if "refund" in text:
        return ["refund"]
    if any(word in text for word in ("where is", "where's", "tracking", "order status", "shipped", "ship")):
        return ["where_is_order"]
    if "address" in text:
        return ["address_change"]
    return ["other"]


class _PolicyFollowingFakeLLM(FakeLLM):
    def generate_structured(self, task, system_prompt, payload, schema, model):
        if task == "decide":
            policy = payload["policy_result"]
            response = {
                "resolution": policy["resolution"], "confidence": 0.0,
                "evidence_refs": [], "rules_cited": policy.get("rule_ids", []),
                "rationale": "Test double follows the policy engine result.",
            }
            self.calls.append({"task": task, "system_prompt": system_prompt, "payload": payload, "model": model})
            return schema.model_validate(response)
        return super().generate_structured(task, system_prompt, payload, schema, model)

    def generate_text(self, task, system_prompt, payload, model):
        self.calls.append({"task": task, "system_prompt": system_prompt, "payload": payload, "model": model})
        policy = payload.get("policy_result") or {}
        action = payload.get("action_result") or {}
        body = str((payload.get("ticket") or {}).get("body", "")).casefold()
        if "ship" in body and "when" in body:
            return ("I checked your order. It is still being prepared, and the carrier has not provided a delivery estimate yet. "
                    "I will share tracking details here when they are available.")
        if (action.get("action_taken") == "cancel" and action.get("api_response")
                or policy.get("resolution") == "cancel"):
            return "Your cancellation request has been completed."
        return "Thanks for contacting us. We reviewed the available information and will follow up with the next steps."


def scripted_llm(ticket: dict[str, Any]) -> FakeLLM:
    return _PolicyFollowingFakeLLM({
        "classify": [{"intents": keyword_intents(ticket), "order_id": ticket.get("order_id"),
                      "sentiment": "concerned", "urgency": "normal"}],
        "reply": ["Thanks for contacting us. We reviewed the available information and will follow up with the next steps."] * 4,
    })


class ScriptedRuntime(GraphRuntime):
    """Run the real agent graph with predictable test model outputs."""
    def process(self, ticket, **kwargs):
        kwargs.setdefault("llm", scripted_llm(ticket))
        return super().process(ticket, **kwargs)

    def resume_approval(self, ticket_id, payload, **kwargs):
        state = self.inspect_state(ticket_id, thread_id=kwargs.get("thread_id"))
        kwargs.setdefault("llm", scripted_llm(state.ticket.raw if state else {"id": ticket_id}))
        return super().resume_approval(ticket_id, payload, **kwargs)
