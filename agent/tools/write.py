"""Write wrappers. Import this module only from the action gate."""

from typing import Any

from pydantic import BaseModel

from agent.tools.client import ApiClient


class WriteResult(BaseModel):
    response: dict[str, Any]


class WriteTools:
    def __init__(self, client: ApiClient) -> None:
        self.client = client

    @staticmethod
    def _headers(idempotency_key: str) -> dict[str, str]:
        if not idempotency_key.strip():
            raise ValueError("idempotency_key must not be blank")
        return {"idempotency-key": idempotency_key}

    def issue_refund(self, order_id: int, idempotency_key: str) -> WriteResult:
        response = self.client.request_json(
            "POST", f"/shopify/orders/{order_id}/refunds",
            headers=self._headers(idempotency_key),
        )
        return WriteResult(response=response)

    def create_replacement(self, order_id: int, idempotency_key: str,
                           replacement_product_id: int | None = None) -> WriteResult:
        payload = ({"replacement_product_id": replacement_product_id}
                   if replacement_product_id is not None else None)
        response = self.client.request_json(
            "POST", f"/shopify/orders/{order_id}/replacements",
            headers=self._headers(idempotency_key), json=payload,
        )
        return WriteResult(response=response)

    def cancel_order(self, order_id: int, idempotency_key: str) -> WriteResult:
        response = self.client.request_json(
            "POST", f"/shopify/orders/{order_id}/cancel",
            headers=self._headers(idempotency_key),
        )
        return WriteResult(response=response)

    def update_address(self, order_id: int, idempotency_key: str, address: dict[str, Any]) -> WriteResult:
        response = self.client.request_json(
            "POST", f"/shopify/orders/{order_id}/address",
            headers=self._headers(idempotency_key), json={"address": address},
        )
        return WriteResult(response=response)

    def escalate_ticket(self, ticket_id: int, idempotency_key: str, reason: str,
                        recommended_action: str | None = None) -> WriteResult:
        response = self.client.request_json(
            "POST", f"/gorgias/tickets/{ticket_id}/escalate",
            headers=self._headers(idempotency_key),
            json={"reason": reason, "summary": reason, "recommended_action": recommended_action},
        )
        return WriteResult(response=response)

    def send_reply(self, ticket_id: int, idempotency_key: str, body: str) -> WriteResult:
        response = self.client.request_json(
            "POST", f"/gorgias/tickets/{ticket_id}/messages",
            headers=self._headers(idempotency_key), json={"body": body},
        )
        return WriteResult(response=response)
