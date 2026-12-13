"""Read-only wrappers. This module never imports write tools."""

import re

from agent.schemas import Customer, Fulfillment, Order, Ticket, TrackingInfo
from agent.state import PolicyChunk
from agent.tools.client import ApiClient


class ReadTools:
    def __init__(self, client: ApiClient) -> None:
        self.client = client

    def get_customer(self, email: str) -> Customer:
        records = self.client.request_json("GET", "/shopify/customers", params={"email": email})
        if not records:
            from agent.tools.client import ApiNotFound
            raise ApiNotFound(f"Customer not found: {email}")
        if len(records) > 1:
            raise ValueError(f"Customer email is ambiguous: {email}")
        return Customer.model_validate(records[0])

    def get_order(self, order_id: int) -> Order:
        return self._order(self.client.request_json("GET", f"/shopify/orders/{order_id}"))

    def list_orders(self, customer_id: int) -> list[Order]:
        records = self.client.request_json("GET", f"/shopify/customers/{customer_id}/orders")
        return [self._order(record) for record in records]

    def list_products(self) -> list[dict]:
        return self.client.request_json("GET", "/shopify/products")

    @staticmethod
    def _order(record: dict) -> Order:
        normalized = dict(record)
        if "total_price" not in normalized and "total_price_cents" in normalized:
            cents = normalized["total_price_cents"]
            normalized["total_price"] = f"{cents // 100}.{cents % 100:02d}"
        return Order.model_validate(normalized)

    def get_fulfillment(self, order_id: int) -> Fulfillment:
        records = self.client.request_json("GET", f"/shopify/orders/{order_id}/fulfillments")
        if not records:
            from agent.tools.client import ApiNotFound
            raise ApiNotFound(f"No fulfillment for order {order_id}")
        return Fulfillment.model_validate(records[0])

    def get_tracking(self, tracking_no: str) -> TrackingInfo:
        return TrackingInfo.model_validate(
            self.client.request_json("GET", f"/carrier/tracking/{tracking_no}")
        )

    def get_ticket_history(self, customer_id: int) -> list[Ticket]:
        records = self.client.request_json("GET", f"/gorgias/customers/{customer_id}/tickets")
        return [Ticket.model_validate(record) for record in records]

    def search_policy(self, name: str) -> list[PolicyChunk]:
        text = self.client.request_json("GET", f"/policies/{name}")
        source = f"{name}.md"
        chunks: list[PolicyChunk] = []
        current_rule: str | None = None
        current_lines: list[str] = []
        for line in text.splitlines():
            match = re.match(r"\s*-\s*\*\*([A-Z]+-\d+)\*\*:\s*(.*)", line)
            if match:
                if current_rule:
                    chunks.append(PolicyChunk(source=source, rule_id=current_rule, text=" ".join(current_lines)))
                current_rule, current_lines = match.group(1), [match.group(2).strip()]
            elif current_rule and line.strip():
                current_lines.append(line.strip())
        if current_rule:
            chunks.append(PolicyChunk(source=source, rule_id=current_rule, text=" ".join(current_lines)))
        return chunks
