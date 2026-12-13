"""LangGraph wiring for the ticket resolution pipeline."""

import os
import sqlite3
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from agent.approvals import ApprovalStore
from agent.idempotency import make_idempotency_key
from agent.llm import build_llm, LLM, ModelSettings
from agent.nodes import act as act_node
from agent.nodes import audit as audit_node
from agent.nodes import approval as approval_node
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
    return make_idempotency_key(ticket_id, action)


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
    """Build the configured live, record, replay, or fake runtime."""
    return build_llm()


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
        approval_path = Path(os.getenv("AGENT_DATABASE_PATH", str(path)))
        approval_path.parent.mkdir(parents=True, exist_ok=True)
        self.approval_store = ApprovalStore(str(approval_path))
        if services is None:
            client = ApiClient(
                api_base_url,
                timeout=float(os.getenv("AGENT_API_TIMEOUT_SECONDS", "5")),
                retries=int(os.getenv("AGENT_API_RETRIES", "2")),
            )
            services = NodeServices(
                llm=llm or default_llm(),
                read_tools=ReadTools(client),
                settings=ModelSettings.from_env(),
                investigation_llm_loop=os.getenv("INVESTIGATE_LLM_LOOP", "0").strip().lower()
                in {"1", "true", "yes", "on"},
            )
        services.approval_store = self.approval_store
        services.writes_enabled = True
        services.reply_delivery = lambda ticket_id, key, body: act_node.deliver_reply(
            services, ticket_id, key, body,
        )
        self.services = services
        self.graph = build_graph(services, self.checkpointer, self.approval_store)

    def close(self) -> None:
        self.services.read_tools.client.close()
        self._connection.close()

    def _graph_for_llm(self, llm: LLM | None):
        if llm is None:
            return self.graph
        services = replace(self.services, llm=llm)
        return build_graph(services, self.checkpointer, self.approval_store)

    def process(self, ticket: dict[str, Any], *, llm: LLM | None = None,
                thread_id: str | None = None) -> AgentState:
        ticket_id = int(ticket["id"])
        checkpoint_id = thread_id or str(ticket_id)
        config = {"configurable": {"thread_id": checkpoint_id}}
        graph = self._graph_for_llm(llm)
        snapshot = graph.get_state(config)
        if snapshot.next:
            value = snapshot.values
            return value if isinstance(value, AgentState) else AgentState.model_validate(value)
        if snapshot.values:
            value = snapshot.values
            return value if isinstance(value, AgentState) else AgentState.model_validate(value)
        graph_ticket = {**ticket, "_graph_thread_id": checkpoint_id}
        result = graph.invoke(initial_state(graph_ticket), config)
        if isinstance(result, AgentState):
            return result
        state_values = {key: value for key, value in result.items() if key in AgentState.model_fields}
        return AgentState.model_validate(state_values)

    def resume_approval(self, ticket_id: int, payload: dict[str, Any], *, llm: LLM | None = None,
                        thread_id: str | None = None) -> AgentState:
        config = {"configurable": {"thread_id": thread_id or str(ticket_id)}}
        result = self._graph_for_llm(llm).invoke(Command(resume=payload), config)
        if isinstance(result, AgentState):
            return result
        state_values = {key: value for key, value in result.items() if key in AgentState.model_fields}
        return AgentState.model_validate(state_values)

    def trace(self, ticket_id: int, *, thread_id: str | None = None) -> list[AuditEntry]:
        config = {"configurable": {"thread_id": thread_id or str(ticket_id)}}
        snapshot = self.graph.get_state(config)
        if not snapshot.values:
            return []
        value = snapshot.values
        state = value if isinstance(value, AgentState) else AgentState.model_validate(value)
        return state.audit

    def inspect_state(self, ticket_id: int, *, thread_id: str | None = None) -> AgentState | None:
        config = {"configurable": {"thread_id": thread_id or str(ticket_id)}}
        snapshot = self.graph.get_state(config)
        if not snapshot.values:
            return None
        value = snapshot.values
        return value if isinstance(value, AgentState) else AgentState.model_validate(value)

    def reset_threads(self, ticket_ids: list[int]) -> None:
        """Clear checkpoint rows for an explicit set of local mock tickets."""
        if not ticket_ids:
            return
        marks = ",".join("?" for _ in ticket_ids)
        tables = {row[0] for row in self._connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        for table in ("checkpoint_writes", "checkpoints", "checkpoint_blobs"):
            if table in tables:
                self._connection.execute(
                    f'DELETE FROM "{table}" WHERE thread_id IN ({marks})',
                    [str(ticket_id) for ticket_id in ticket_ids],
                )
        self._connection.commit()


def build_graph(services: NodeServices, checkpointer: SqliteSaver,
                approval_store: ApprovalStore | None = None):
    if approval_store is not None:
        services.approval_store = approval_store
    builder = StateGraph(AgentState)

    def safe(name: str, function: Callable[[], dict]) -> dict:
        started = time.perf_counter()
        usage = getattr(services.llm, "usage", [])
        usage_start = len(usage)
        try:
            update = function()
        except GraphBubbleUp:
            raise
        except Exception as error:
            update = _escalation_update(name, error)
        entries = update.get("audit", [])
        if entries:
            entry = entries[-1]
            new_usage = usage[usage_start:]
            models = list(dict.fromkeys(item.model for item in new_usage))
            providers = list(dict.fromkeys(item.provider for item in new_usage if item.provider != "unknown"))
            rules = list((update.get("policy_result") or {}).rule_ids) if update.get("policy_result") else []
            branch = None
            if name == "guardrail":
                guard = update.get("guardrail")
                branch = "failure" if update.get("errors") else ("approval" if guard and guard.approval_required else "act")
            elif name == "decide":
                decision = update.get("decision")
                branch = decision.resolution.value if decision else None
            elif name in {"act", "reply"}:
                branch = "reply" if name == "act" else "audit"
            entries[-1] = entry.model_copy(update={
                "model": ",".join(models) or None,
                "provider": ",".join(providers) or None,
                "tokens": sum(item.input_tokens + item.output_tokens for item in new_usage),
                "latency_ms": round((time.perf_counter() - started) * 1000),
                "branch_taken": branch,
                "rule_fired": rules,
                "error": update.get("errors", [None])[0] if update.get("errors") else None,
            })
        return update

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
    builder.add_node("failure_escalate", lambda state: _failure_escalation_node(state, services))
    builder.add_node("await_approval", lambda state: safe(
        "await_approval", lambda: approval_node.await_approval(state, services),
    ))
    builder.add_node("approval_revalidate", lambda state: safe(
        "approval_revalidate",
        lambda: approval_node.revalidate_approval(state, services, datetime.now(timezone.utc)),
    ))
    builder.add_node("approval_rejected", lambda state: safe(
        "approval_rejected", lambda: approval_node.reject_approval(state),
    ))
    builder.add_node("approval_invalidated", lambda state: safe(
        "approval_invalidated", lambda: approval_node.invalidate_approval(state, services),
    ))

    builder.add_edge(START, "ingest")
    _edge_or_escalate(builder, "ingest", "classify")
    builder.add_conditional_edges(
        "classify",
        lambda state: "failure" if state.errors else (
            "conversation" if state.classification and set(state.classification.intents).issubset(
                {"greeting", "acknowledgement"}) else "investigate"),
        {"failure": "failure_escalate", "conversation": "policy", "investigate": "identity_check_initial"},
    )
    _edge_or_escalate(builder, "identity_check_initial", "investigate")
    _edge_or_escalate(builder, "investigate", "identity_check")
    _edge_or_escalate(builder, "identity_check", "policy")
    _edge_or_escalate(builder, "policy", "decide")
    _edge_or_escalate(builder, "decide", "guardrail")
    builder.add_conditional_edges(
        "guardrail",
        lambda state: (
            "failure" if state.errors else
            "approval" if state.guardrail and state.guardrail.approval_required else
            "act"
        ),
        {"failure": "failure_escalate", "act": "act", "approval": "await_approval", "reply": "reply"},
    )
    builder.add_conditional_edges(
        "await_approval",
        lambda state: "failure" if state.errors else state.approval.status,
        {"failure": "failure_escalate", "approved": "approval_revalidate", "rejected": "approval_rejected"},
    )
    builder.add_conditional_edges(
        "approval_revalidate",
        lambda state: "failure" if state.errors else ("act" if state.guardrail and state.guardrail.passed else "invalidated"),
        {"failure": "failure_escalate", "act": "act", "invalidated": "approval_invalidated"},
    )
    # Rejections and invalidations must deliver the customer-facing holding
    # response through the same linter + idempotent mock delivery path.
    _edge_or_escalate(builder, "approval_rejected", "reply")
    _edge_or_escalate(builder, "approval_invalidated", "reply")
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
    if state.guardrail and state.guardrail.idempotency_key:
        return state.guardrail.idempotency_key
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


def _failure_escalation_node(state: AgentState, services: NodeServices) -> dict[str, Any]:
    update = _escalation_update("pipeline", RuntimeError("A prior node failed."))
    update["errors"] = state.errors
    update["audit"] = [*state.audit, *update["audit"]]
    escalated = state.model_copy(update=update)
    try:
        action_update = act_node.act(escalated, services, _key_for(escalated))
        escalated = escalated.model_copy(update=action_update)
        reply_update = reply_node.reply(escalated, services)
        return {**update, **action_update, **reply_update, "errors": state.errors}
    except Exception as error:
        return {
            **update,
            "errors": [*state.errors, f"failure_delivery: {type(error).__name__}: {error}"],
        }
    return update
