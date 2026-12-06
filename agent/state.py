"""Serializable shared state contract for the future agent pipeline."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from agent.schemas import Decision, Resolution


class NormalizedTicket(BaseModel):
    subject: str
    body: str
    email: str
    channel: str


class TicketState(BaseModel):
    raw: dict[str, Any]
    normalized: NormalizedTicket


class Classification(BaseModel):
    intents: list[str] = Field(default_factory=list)
    order_id: int | None = None
    sentiment: str = "unknown"
    urgency: str = "normal"


class IdentityEvidence(BaseModel):
    verified: bool
    reason: str


class PolicyChunk(BaseModel):
    source: str
    rule_id: str
    text: str


class EvidenceBundle(BaseModel):
    customer: dict[str, Any] | None = None
    orders: list[dict[str, Any]] = Field(default_factory=list)
    fulfillment: dict[str, Any] | None = None
    tracking: dict[str, Any] | None = None
    past_tickets: list[dict[str, Any]] = Field(default_factory=list)
    policy_chunks: list[PolicyChunk] = Field(default_factory=list)


class PolicyResult(BaseModel):
    resolution: Resolution
    rule_ids: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    auto_approvable: bool
    risk_flags: list[str] = Field(default_factory=list)


class GuardrailResult(BaseModel):
    passed: bool
    blocked_reason: str | None = None
    needs_human: bool = False


class ActionResult(BaseModel):
    action_taken: str | None = None
    api_response: dict[str, Any] | None = None
    idempotency_key: str | None = None


class ReplyState(BaseModel):
    draft: str | None = None
    linter_passed: bool | None = None


class AuditEntry(BaseModel):
    node: str
    timestamp: datetime
    input_summary: str
    output_summary: str


class AgentState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    ticket: TicketState
    classification: Classification = Field(default_factory=Classification)
    identity: IdentityEvidence | None = None
    evidence: EvidenceBundle = Field(default_factory=EvidenceBundle)
    policy_result: PolicyResult | None = None
    decision: Decision | None = None
    guardrail: GuardrailResult | None = None
    action_result: ActionResult = Field(default_factory=ActionResult)
    reply: ReplyState = Field(default_factory=ReplyState)
    audit: list[AuditEntry] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
