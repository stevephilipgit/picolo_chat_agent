from dataclasses import dataclass
from collections.abc import Callable
from typing import Any

from agent.llm import LLM, ModelSettings
from agent.tools.read import ReadTools


@dataclass
class NodeServices:
    llm: LLM
    read_tools: ReadTools
    settings: ModelSettings
    investigation_timeout_seconds: float = 30.0
    investigation_max_tool_calls: int = 8
    investigation_llm_loop: bool = False
    confidence_threshold: float = 0.8
    approval_store: Any | None = None
    writes_enabled: bool = False
    reply_delivery: Callable[[int, str, str], dict[str, Any]] | None = None
