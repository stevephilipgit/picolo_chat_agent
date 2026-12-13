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
    verified: bool | None
    reason: str


class PolicyChunk(BaseModel):
    source: str
    rule_id: str
    text: str


class EvidenceFact(BaseModel):
    source_ref: str
    value: Any


class EvidenceBundle(BaseModel):
    customer: EvidenceFact | None = None
    orders: list[EvidenceFact] = Field(default_factory=list)
    products: list[EvidenceFact] = Field(default_factory=list)
    fulfillment: EvidenceFact | None = None
    tracking: EvidenceFact | None = None
    past_tickets: list[EvidenceFact] = Field(default_factory=list)
    policy_chunks: list[PolicyChunk] = Field(default_factory=list)
    resolved_order_id: int | None = None
    requested_order_owned: bool | None = None


class PolicyResult(BaseModel):
    resolution: Resolution
    rule_ids: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    auto_approvable: bool
    risk_flags: list[str] = Field(default_factory=list)
    replacement_product_id: int | None = None


class GuardrailResult(BaseModel):
    passed: bool
    blocked_reason: str | None = None
    needs_human: bool = False
    approval_required: bool = False
    idempotency_key: str | None = None


class ActionResult(BaseModel):
    action_taken: str | None = None
    api_response: dict[str, Any] | None = None
    idempotency_key: str | None = None
    reply_api_response: dict[str, Any] | None = None


class ReplyState(BaseModel):
    draft: str | None = None
    linter_passed: bool | None = None
    linter_issues: list[str] = Field(default_factory=list)


class ApprovalState(BaseModel):
    approval_id: str | None = None
    status: str | None = None
    approver: str | None = None
    timestamp: datetime | None = None


class AuditEntry(BaseModel):
    node: str
    timestamp: datetime
    input_summary: str
    output_summary: str
    model: str | None = None
    provider: str | None = None
    tokens: int = 0
    latency_ms: int | None = None
    branch_taken: str | None = None
    rule_fired: list[str] = Field(default_factory=list)
    error: str | None = None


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
    approval: ApprovalState = Field(default_factory=ApprovalState)
    audit: list[AuditEntry] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
