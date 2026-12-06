"""Shared synchronous HTTP transport for mock API tools."""

import time
from typing import Any

import httpx


class ApiError(RuntimeError):
    """Base class for failures calling a mock API."""


class ApiNotFound(ApiError):
    pass


class ApiTimeoutError(ApiError):
    pass


class ApiServerError(ApiError):
    pass


class ApiRequestError(ApiError):
    pass


class ApiClient:
    def __init__(
        self,
        base_url: str = "http://localhost:8000",
        *,
        timeout: float = 5.0,
        retries: int = 2,
        backoff_seconds: float = 0.1,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = retries
        self.backoff_seconds = backoff_seconds
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ApiClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def request_json(self, method: str, path: str, **kwargs: Any) -> Any:
        last_timeout: httpx.TimeoutException | None = None
        for attempt in range(self.retries + 1):
            try:
                response = self._client.request(method, path, **kwargs)
            except httpx.TimeoutException as error:
                last_timeout = error
                if attempt == self.retries:
                    raise ApiTimeoutError(f"Request timed out: {method} {path}") from error
            except httpx.TransportError as error:
                if attempt == self.retries:
                    raise ApiRequestError(f"Transport failed: {method} {path}") from error
            else:
                if response.status_code >= 500:
                    if attempt == self.retries:
                        raise ApiServerError(f"Server returned {response.status_code}: {method} {path}")
                else:
                    if response.status_code == 404:
                        raise ApiNotFound(f"Resource not found: {method} {path}")
                    if response.is_error:
                        raise ApiRequestError(f"Request returned {response.status_code}: {method} {path}")
                    if response.headers.get("content-type", "").startswith("text/"):
                        return response.text
                    return response.json()
            if attempt < self.retries:
                time.sleep(self.backoff_seconds * (2**attempt))
        if last_timeout is not None:
            raise ApiTimeoutError(f"Request timed out: {method} {path}") from last_timeout
        raise ApiServerError(f"Request failed after retries: {method} {path}")
