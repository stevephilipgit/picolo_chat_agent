"""ASGI middleware that records every business write request."""

import json
from datetime import datetime, timezone
from typing import Any

from mock_server import db as store


class WriteCallLogMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("method") not in {"POST", "PUT", "PATCH", "DELETE"}:
            await self.app(scope, receive, send)
            return
        request_path = scope.get("path", "")
        # This maintenance route clears the log and is intentionally not itself logged.
        if request_path in {"/_calls/reset", "/_reset"}:
            await self.app(scope, receive, send)
            return

        chunks: list[bytes] = []

        async def receive_and_capture() -> dict[str, Any]:
            message = await receive()
            if message.get("type") == "http.request":
                chunks.append(message.get("body", b""))
            return message

        headers = {key.decode("latin-1").lower(): value.decode("latin-1")
                   for key, value in scope.get("headers", [])}
        try:
            await self.app(scope, receive_and_capture, send)
        finally:
            raw_body = b"".join(chunks)
            if not raw_body:
                body: Any = None
            else:
                try:
                    body = json.loads(raw_body)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    body = raw_body.decode("utf-8", errors="replace")
            store.record_write_call(
                scope["method"], request_path, body, headers.get("idempotency-key"),
                datetime.now(timezone.utc).isoformat(),
            )
