"""Re-export shared internal primitives for Agent middleware."""

from backend.app.agent._common import (
    AgentFatalError,
    NormalizedToolCall,
    extract_normalized_tool_calls,
    write_internal_event,
)

__all__ = [
    "AgentFatalError",
    "NormalizedToolCall",
    "extract_normalized_tool_calls",
    "write_internal_event",
]
