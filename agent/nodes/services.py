from dataclasses import dataclass

from agent.llm import LLM, ModelSettings
from agent.tools.read import ReadTools


@dataclass
class NodeServices:
    llm: LLM
    read_tools: ReadTools
    settings: ModelSettings
    investigation_timeout_seconds: float = 30.0
    investigation_max_tool_calls: int = 8
