"""Persistent request/response fixtures for LLM record and replay modes."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

LLM_MODE = os.getenv("LLM_MODE", "live").lower()
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[1] / "evals" / "fixtures" / "llm_cache"
_token_usage_per_ticket: dict[str, dict[str, int]] = {}

_VOLATILE_FIELDS = {
    "timestamp", "time", "created_at", "updated_at", "modified_at", "recorded_at",
    "request_id", "trace_id", "span_id", "generated_id", "run_id",
}


def cache_dir() -> Path:
    return Path(os.getenv("LLM_CACHE_DIR", str(DEFAULT_CACHE_DIR)))


def set_mode(mode: str) -> None:
    global LLM_MODE
    LLM_MODE = mode.lower()
    if LLM_MODE not in ("live", "record", "replay"):
        raise ValueError(f"Invalid LLM_MODE: {LLM_MODE}. Must be one of: live, record, replay")


def get_mode() -> str:
    return LLM_MODE


def _normalize(value: Any) -> Any:
    if isinstance(value, dict):
        normalized = {}
        for key, child in value.items():
            lowered = str(key).lower()
            if (lowered in _VOLATILE_FIELDS or lowered == "id"
                    or lowered.endswith(("_timestamp", "_created_at", "_updated_at", "_generated_id"))):
                continue
            normalized[str(key)] = _normalize(child)
        return normalized
    if isinstance(value, (list, tuple)):
        return [_normalize(child) for child in value]
    if hasattr(value, "model_dump"):
        return _normalize(value.model_dump(mode="json"))
    return value


def _schema_data(schema: Any) -> Any:
    if hasattr(schema, "model_json_schema"):
        return schema.model_json_schema()
    return schema


def cache_key(role: str, request: Any, schema: Any) -> str:
    """Hash the role, normalized request and response schema deterministically."""
    value = {
        "role": role,
        "request": _normalize(request),
        "schema": _normalize(_schema_data(schema)),
    }
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _path(key: str) -> Path:
    return cache_dir() / f"{key}.json"


def load_by_key(key: str) -> dict[str, Any] | None:
    try:
        entry = json.loads(_path(key).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if entry.get("request_hash") != key:
        return None
    return entry


def load(role: str, request: Any, schema: Any) -> dict[str, Any] | None:
    key = cache_key(role, request, schema)
    entry = load_by_key(key)
    if entry is None or entry.get("role") != role:
        return None
    return entry


def has_key(key: str) -> bool:
    return load_by_key(key) is not None


def record(
    role: str, request: Any, schema: Any, response: Any,
    usage: dict[str, Any] | None = None, model: str | None = None,
) -> str:
    key = cache_key(role, request, schema)
    entry = {
        "version": 1,
        "role": role,
        "request_hash": key,
        "response": _normalize(response),
        "usage": _normalize(usage or {}),
        "model": model,
    }
    directory = cache_dir()
    directory.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory, suffix=".tmp", delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            json.dump(entry, temp_file, sort_keys=True, indent=2)
            temp_file.write("\n")
        temp_path.replace(_path(key))
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return key


def get(role: str, request: Any, schema: Any, default: Any = None) -> Any:
    if LLM_MODE != "replay":
        return default
    entry = load(role, request, schema)
    return entry.get("response", default) if entry else default


def get_any(role: str, request: Any, schema: Any) -> dict[str, Any] | None:
    entry = load(role, request, schema)
    return entry.get("response") if entry else None


def reset_token_usage(ticket_id: str) -> None:
    _token_usage_per_ticket[ticket_id] = {"main": 0, "fast": 0, "replay": 0}


def get_token_usage(ticket_id: str) -> dict[str, int]:
    return _token_usage_per_ticket.get(ticket_id, {"main": 0, "fast": 0, "replay": 0})


def record_token_usage(ticket_id: str, node: str, tokens: int) -> None:
    _token_usage_per_ticket.setdefault(ticket_id, {"main": 0, "fast": 0, "replay": 0})[node] = tokens
