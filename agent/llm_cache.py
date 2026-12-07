"""Record/replay cache for LLM calls.

LLM_MODE=live|record|replay controls the mode:
- live: call the actual LLM network
- record: call the LLM and record responses to cache
- replay: use cached responses, never touch the network

Cache key = hash of (model role, messages, tools schema), normalized
(strip timestamps, generated ids; fixed now in demo/eval mode).
"""

import hashlib
import json
import os
from typing import Any, Dict, Optional, Tuple

import time

LLM_MODE = os.getenv("LLM_MODE", "live").lower()

# Global replay cache: key -> recorded response
_replay_cache: dict[str, dict[str, Any]] = {}

# Token usage tracking per ticket
_token_usage_per_ticket: dict[str, dict[str, int]] = {}


def set_mode(mode: str) -> None:
    """Set the LLM mode (live|record|replay)."""
    global LLM_MODE
    LLM_MODE = mode.lower()
    if LLM_MODE not in ("live", "record", "replay"):
        raise ValueError(f"Invalid LLM_MODE: {LLM_MODE}. Must be one of: live, record, replay")


def get_mode() -> str:
    """Get the current LLM mode."""
    return LLM_MODE


def cache_key(role: str, messages: list[dict[str, Any]], schema) -> str:
    """Create a cache key from (model role, messages, tools schema), normalized.

    Normalization: strip timestamps, generated ids; fixed now in demo/eval mode.
    """
    # Normalize messages: strip timestamps and generated ids
    normalized_messages = []
    for msg in messages:
        normalized_msg = msg.copy()
        # Remove timestamp fields
        for key in list(normalized_msg.keys()):
            if "time" in key.lower() or "created_at" in key.lower() or "updated_at" in key.lower():
                del normalized_msg[key]
        # Remove id fields
        for key in list(normalized_msg.keys()):
            if key.endswith("_id") or key == "id":
                del normalized_msg[key]
        normalized_messages.append(normalized_msg)

    # Create a deterministic key
    cache_data = {
        "role": role,
        "messages": normalized_messages,
        "schema": json.dumps(schema.model_json_schema(), sort_keys=True)
        if hasattr(schema, "model_json_schema")
        else str(schema),
    }

    return hashlib.sha256(json.dumps(cache_data, sort_keys=True).encode()).hexdigest()


def replay(recorded: dict[str, Any]) -> dict[str, Any]:
    """Return a recorded LLM response from the cache.

    Used in replay mode. Never touches the network.
    """
    return recorded


def record(task: str, messages: list[dict[str, Any]], schema: Any, response: dict[str, Any]) -> str:
    """Record an LLM response in the cache.

    Used in record mode. Returns the cache key.
    """
    key = cache_key(task, messages, schema)
    _replay_cache[key] = {
        "task": task,
        "response": response,
        "timestamp": time.time(),
    }
    return key


def get(task: str, messages: list[dict[str, Any]], schema: Any, default: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Get an LLM response from the cache.

    In replay mode, returns the cached response without touching the network.
    In live/record mode, returns the default (or None if no default).
    """
    key = cache_key(task, messages, schema)
    if LLM_MODE == "replay":
        if key in _replay_cache:
            return _replay_cache[key].get("response", default)
    # In live/record mode, return default (or None)
    return default


def get_any(task: str, messages: list[dict[str, Any]], schema: Any) -> dict[str, Any] | None:
    """Fetch a recorded response regardless of the active mode (for live fallback)."""
    key = cache_key(task, messages, schema)
    entry = _replay_cache.get(key)
    return entry.get("response") if entry else None


def get_token_usage(ticket_id: str) -> dict[str, int]:
    """Get token usage per node for a ticket."""
    return _token_usage_per_ticket.get(ticket_id, {"main": 0, "fast": 0, "replay": 0})


def record_token_usage(ticket_id: str, node: str, tokens: int) -> None:
    """Record token usage for a node in a ticket."""
    if ticket_id not in _token_usage_per_ticket:
        _token_usage_per_ticket[ticket_id] = {"main": 0, "fast": 0, "replay": 0}
    _token_usage_per_ticket[ticket_id][node] = tokens


def reset_token_usage(ticket_id: str) -> None:
    """Reset token usage for a ticket."""
    if ticket_id in _token_usage_per_ticket:
        _token_usage_per_ticket[ticket_id] = {"main": 0, "fast": 0, "replay": 0}
