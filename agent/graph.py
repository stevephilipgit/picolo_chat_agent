"""LangGraph wiring for the ticket resolution pipeline."""

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from agent.llm import AnthropicLLM, FakeLLM, LLM, ModelSettings
from agent.nodes import act as act_node
from agent.nodes import audit as audit_node
from agent.nodes import classify as classify_node
from agent.nodes import decide as decide_node
from agent.nodes import guardrail as guardrail_node
from agent.nodes import identity as identity_node
from agent.nodes import ingest as ingest_node
from agent.nodes import investigate as investigate_node
from agent.nodes import policy as policy_node
from agent.nodes import reply as reply_node
from agent.nodes.services import NodeServices
from agent.schemas import Decision, Resolution
from agent.state import (
    ActionResult, AgentState, AuditEntry, GuardrailResult, IdentityEvidence,
    NormalizedTicket, PolicyResult, ReplyState, TicketState,
)
from agent.tools.client import ApiClient
from agent.tools.read import ReadTools


def idempotency_key(ticket_id: int, action: str) -> str:
    digest = hashlib.sha256(f"{ticket_id}:{action}".encode("utf-8")).hexdigest()[:20]
    return f"ticket-{ticket_id}-{digest}"


def initial_state(ticket: dict[str, Any]) -> AgentState:
    return AgentState(
        ticket=TicketState(
            raw=ticket,
            normalized=NormalizedTicket(
                subject=str(ticket.get("subject", "")),
                body="",
                email=str(ticket.get("email", "")),
                channel=str(ticket.get("channel", "email")),
            ),
        ),
    )


def default_llm() -> LLM:
    import os

    if os.getenv("ANTHROPIC_API_KEY"):
        return AnthropicLLM()
    return FakeLLM()


class GraphRuntime:
    def __init__(
        self,
        database_path: str,
        *,
        services: NodeServices | None = None,
        llm: LLM | None = None,
        api_base_url: str = "http://localhost:8000",
    ) -> None:
        path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(str(path), check_same_thread=False)
        self.checkpointer = SqliteSaver(self._connection)
        self.checkpointer.setup()
        if services is None:
            client = ApiClient(api_base_url)
            services = NodeServices(
                llm=llm or default_llm(),
                read_tools=ReadTools(client),
                settings=ModelSettings.from_env(),
            )
        self.services = services
        self.graph = build_graph(services, self.checkpointer)

    def close(self) -> None:
        self.services.read_tools.client.close()
        self._connection.close()

    def process(self, ticket: dict[str, Any]) -> AgentState:
        ticket_id = int(ticket["id"])
        config = {"configurable": {"thread_id": str(ticket_id)}}
        result = self.graph.invoke(initial_state(ticket), config)
        return result if isinstance(result, AgentState) else AgentState.model_validate(result)

    def trace(self, ticket_id: int) -> list[AuditEntry]:
        config = {"configurable": {"thread_id": str(ticket_id)}}
        snapshot = self.graph.get_state(config)
        if not snapshot.values:
            return []
        value = snapshot.values
        state = value if isinstance(value, AgentState) else AgentState.model_validate(value)
        return state.audit


def build_graph(services: NodeServices, checkpointer: SqliteSaver):
    builder = StateGraph(AgentState)

    def safe(name: str, function: Callable[[], dict]) -> dict:
        try:
            return function()
        except Exception as error:
            return _escalation_update(name, error)

    builder.add_node("ingest", lambda state: safe("ingest", lambda: ingest_node.ingest(state)))
    builder.add_node("classify", lambda state: safe("classify", lambda: classify_node.classify(state, services)))
    builder.add_node("identity_check_initial",
                     lambda state: safe("identity_check", lambda: identity_node.identity_check(state)))
    builder.add_node("investigate", lambda state: safe("investigate", lambda: investigate_node.investigate(state, services)))
    builder.add_node("identity_check", lambda state: safe("identity_check", lambda: identity_node.identity_check(state)))
    builder.add_node("policy", lambda state: safe(
        "policy", lambda: policy_node.policy(state, datetime.now(timezone.utc)),
    ))
    builder.add_node("decide", lambda state: safe("decide", lambda: decide_node.decide(state, services)))
    builder.add_node("guardrail", lambda state: safe("guardrail", lambda: guardrail_node.guardrail(state)))
    builder.add_node("act", lambda state: safe(
        "act", lambda: act_node.act(state, services, _key_for(state)),
    ))
    builder.add_node("reply", lambda state: safe("reply", lambda: reply_node.reply(state, services)))
    builder.add_node("audit", lambda state: safe("audit", lambda: audit_node.audit(state)))
    builder.add_node("failure_escalate", lambda state: _failure_escalation_node(state))

    builder.add_edge(START, "ingest")
    _edge_or_escalate(builder, "ingest", "classify")
    _edge_or_escalate(builder, "classify", "identity_check_initial")
    _edge_or_escalate(builder, "identity_check_initial", "investigate")
    _edge_or_escalate(builder, "investigate", "identity_check")
    _edge_or_escalate(builder, "identity_check", "policy")
    _edge_or_escalate(builder, "policy", "decide")
    _edge_or_escalate(builder, "decide", "guardrail")
    builder.add_conditional_edges(
        "guardrail",
        lambda state: "failure" if state.errors else ("act" if state.guardrail and state.guardrail.passed else "reply"),
        {"failure": "failure_escalate", "act": "act", "reply": "reply"},
    )
    _edge_or_escalate(builder, "act", "reply")
    _edge_or_escalate(builder, "reply", "audit")
    builder.add_edge("audit", END)
    builder.add_edge("failure_escalate", END)
    return builder.compile(checkpointer=checkpointer)


def _edge_or_escalate(builder: StateGraph, node: str, next_node: str) -> None:
    builder.add_conditional_edges(
        node,
        lambda state: "failure" if state.errors else "continue",
        {"failure": "failure_escalate", "continue": next_node},
    )


def _key_for(state: AgentState) -> str:
    ticket_id = int(state.ticket.raw["id"])
    action = state.decision.resolution.value if state.decision else "none"
    return idempotency_key(ticket_id, action)


def _escalation_update(node: str, error: Exception) -> dict[str, Any]:
    summary = f"The {node} step failed and requires human review."
    failure = AuditEntry(
        node=f"{node}:error",
        timestamp=datetime.now(timezone.utc),
        input_summary="pipeline node input",
        output_summary=f"{type(error).__name__}: {error}",
    )
    return {
        "errors": [f"{node}: {type(error).__name__}: {error}"],
        "policy_result": PolicyResult(
            resolution=Resolution.escalate, rule_ids=["ESC-4"], reasons=[summary],
            auto_approvable=False, risk_flags=["node_failure"],
        ),
        "decision": Decision(
            resolution=Resolution.escalate, confidence=0, policy_rules=["ESC-4"],
            rationale=summary, escalation_summary=summary,
            recommended_action="Have a support specialist review the ticket and gathered evidence.",
        ),
        "guardrail": GuardrailResult(passed=False, blocked_reason=summary, needs_human=True),
        "identity": IdentityEvidence(verified=None, reason=summary),
        "action_result": ActionResult(),
        "reply": ReplyState(draft="We are reviewing your request and will follow up with you shortly.",
                           linter_passed=False),
        "audit": [failure],
    }


def _failure_escalation_node(state: AgentState) -> dict[str, Any]:
    update = _escalation_update("pipeline", RuntimeError("A prior node failed."))
    update["errors"] = state.errors
    update["audit"] = [*state.audit, *update["audit"]]
    return update
