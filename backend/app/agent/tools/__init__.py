"""Public Tool-system surface for Agent assembly and middleware."""

from backend.app.agent.tools.base import (
    ToolBatchAbortedError,
    ToolBatchError,
    ToolBatchErrorCode,
    ToolBatchRegistrationError,
    ToolDefinition,
    ToolErrorCode,
    ToolErrorPayload,
    ToolOutput,
    ToolOutputRedaction,
    ToolRegistrationError,
)
from backend.app.agent.tools.executor import ToolExecutor
from backend.app.agent.tools.files import PersistAndShowFileArguments, build_file_tools
from backend.app.agent.tools.ordered import OrderedToolBatch, OrderedToolCoordinator
from backend.app.agent.tools.parallel import ParallelToolBatch, ParallelToolCoordinator
from backend.app.agent.tools.registry import ToolRegistry
from backend.app.agent.tools.sandbox import create_sandbox_tools
from backend.app.agent.tools.web_fetch import (
    WebFetchArguments,
    create_web_fetch_tool,
    resolve_host_addresses,
)

__all__ = [
    "OrderedToolBatch",
    "OrderedToolCoordinator",
    "ParallelToolBatch",
    "ParallelToolCoordinator",
    "PersistAndShowFileArguments",
    "ToolBatchAbortedError",
    "ToolBatchError",
    "ToolBatchErrorCode",
    "ToolBatchRegistrationError",
    "ToolDefinition",
    "ToolErrorCode",
    "ToolErrorPayload",
    "ToolExecutor",
    "ToolOutput",
    "ToolOutputRedaction",
    "ToolRegistrationError",
    "ToolRegistry",
    "WebFetchArguments",
    "build_file_tools",
    "create_sandbox_tools",
    "create_web_fetch_tool",
    "resolve_host_addresses",
]
