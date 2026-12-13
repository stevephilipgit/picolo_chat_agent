from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Resolution(str, Enum):
    refund = "refund"
    replace = "replace"
    reship = "reship"
    escalate = "escalate"
    reply_only = "reply_only"
    cancel = "cancel"
    update_address = "update_address"


class Ticket(BaseModel):
    id: int
    customer_id: int
    email: str
    order_id: int | None = None
    subject: str
    status: str = "open"
    messages: list[dict[str, Any]] = Field(default_factory=list)


class Customer(BaseModel):
    id: int
    email: str
    first_name: str
    last_name: str
    vip_tier: str | None = None
    refund_count: int = 0


class Fulfillment(BaseModel):
    id: int
    order_id: int
    tracking_number: str
    tracking_company: str = "Mock Carrier"
    status: str


class Order(BaseModel):
    id: int
    customer_id: int
    email: str
    created_at: datetime
    total_price: Decimal
    currency: str = "USD"
    financial_status: str
    fulfillment_status: str
    status: str | None = None
    cancelled: bool = False
    cancelled_at: str | None = None
    tracking_number: str | None = None
    tracking_status: str | None = None
    fulfillments: list[Fulfillment] = Field(default_factory=list)
    line_items: list[dict[str, Any]] = Field(default_factory=list)
    inventory_available: bool | None = None
    exchange_item_unused: bool | None = None
    exchange_original_packaging: bool | None = None
    item_unused: bool | None = None
    original_packaging: bool | None = None
    return_received: bool | None = None
    gift_order: bool = False
    promotion_eligible: bool | None = None
    promotion_applied: bool | None = None
    duplicate_charge_count: int = 0
    chargeback_open: bool = False
    subscription_active: bool | None = None


class TrackingInfo(BaseModel):
    tracking_number: str
    status: str
    events: list[dict[str, Any]]
    # Only a provider-supplied, explicitly confirmed estimate may be shown as a date.
    confirmed_delivery_estimate: str | None = None


class PolicyCitation(BaseModel):
    rule_id: str
    policy: str
    summary: str


class Evidence(BaseModel):
    ref: str
    description: str
    value: Any = None


class Decision(BaseModel):
    resolution: Resolution
    confidence: float = Field(
        ge=0, le=1,
        description="Model-reported diagnostic only; never used as a safety or authorization signal.",
    )
    evidence_refs: list[str] = Field(default_factory=list)
    policy_rules: list[str] = Field(default_factory=list)
    rationale: str = ""
    escalation_summary: str | None = None
    recommended_action: str | None = None


class Action(BaseModel):
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class AuditEntry(BaseModel):
    timestamp: datetime
    event: str
    details: dict[str, Any] = Field(default_factory=dict)
