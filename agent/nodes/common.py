from datetime import datetime, timezone
from typing import Any

from agent.state import AgentState, AuditEntry


def audited(state: AgentState, node: str, output: dict[str, Any], summary: str) -> dict[str, Any]:
    entry = AuditEntry(
        node=node,
        timestamp=datetime.now(timezone.utc),
        input_summary=f"schema={state.schema_version}",
        output_summary=summary,
    )
    return {**output, "audit": [*state.audit, entry]}
