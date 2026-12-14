"""Complete assistant persistence at LangChain model boundaries."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING, override

from backend.app.agent.contracts import BaseMessagePersistence
from backend.app.agent.middleware._common import (
    extract_normalized_tool_calls,
    write_internal_event,
)
from backend.app.agent.models import (
    AgentExecutionContext,
    InternalAgentEvent,
    InternalMessagePersisted,
    PersistedToolCall,
    ToolCallFunction,
    TurnUsage,
)
from backend.app.agent.persistence import (
    AgentPersistenceError,
    RepositoryMessagePersistence,
)
from langchain.agents import AgentState
from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolCall
from langgraph.runtime import Runtime

if TYPE_CHECKING:
    from backend.app.agent.middleware.tool_execution import ToolExecutionMiddleware

__all__ = [
    "AgentPersistenceError",
    "MessagePersistenceMiddleware",
    "ModelCompletionTracker",
    "RepositoryMessagePersistence",
    "extract_step_usage",
]


class ModelCompletionTracker:
    """Associate one public Completion ID with a complete LangChain message."""

    def __init__(self) -> None:
        self._active_completion_id: str | None = None
        self._last_observed_message_id: str | None = None
        self._by_message_id: dict[str, str] = {}

    @property
    def active_completion_id(self) -> str | None:
        return self._active_completion_id

    def start(self, completion_id: str) -> None:
        if self._active_completion_id is not None:
            raise AgentPersistenceError(
                "agent_completion_overlap",
                "The agent produced overlapping model calls.",
            )
        self._active_completion_id = completion_id
        self._last_observed_message_id = None

    def finish(self, message_id: str) -> str:
        completion_id = self._record(message_id)
        self._active_completion_id = None
        self._last_observed_message_id = None
        return completion_id

    def observe(self, message_id: str) -> None:
        """Associate a model-window chunk ID without closing that window."""
        if message_id == self._last_observed_message_id and self._active_completion_id is not None:
            return
        self._record(message_id)
        self._last_observed_message_id = message_id

    def _record(self, message_id: str) -> str:
        completion_id = self._active_completion_id
        if completion_id is None:
            raise AgentPersistenceError(
                "agent_completion_missing",
                "The agent model completion could not be identified.",
            )
        existing = self._by_message_id.get(message_id)
        if existing is not None and existing != completion_id:
            raise AgentPersistenceError(
                "agent_completion_duplicate",
                "The agent reused a model message identifier.",
            )
        self._by_message_id[message_id] = completion_id
        return completion_id

    def get(self, message_id: str | None) -> str:
        if message_id is None:
            raise AgentPersistenceError(
                "agent_model_message_id_missing",
                "The model response did not include a message identifier.",
            )
        try:
            return self._by_message_id[message_id]
        except KeyError as exc:
            raise AgentPersistenceError(
                "agent_completion_unmatched",
                "The complete model response could not be matched to its stream.",
            ) from exc


class MessagePersistenceMiddleware(AgentMiddleware[AgentState[None], None]):
    """Persist each complete AIMessage before the graph can continue."""

    def __init__(
        self,
        persistence: BaseMessagePersistence,
        context: AgentExecutionContext,
        completion_tracker: ModelCompletionTracker,
        tool_execution: ToolExecutionMiddleware,
        *,
        first_token_at_getter: Callable[[], datetime | None] | None = None,
    ) -> None:
        self._persistence = persistence
        self._context = context
        self._completion_tracker = completion_tracker
        self._tool_execution = tool_execution
        self._first_token_at_getter = first_token_at_getter
        self.final_message_id: int | None = None
        self.cumulative_usage: TurnUsage | None = None
        self.model_calls: int = 0

    def _get_first_token_at(self) -> datetime | None:
        if self._first_token_at_getter is None:
            return None
        return self._first_token_at_getter()

    @override
    async def aafter_model(
        self,
        state: AgentState[None],
        runtime: Runtime[None],
    ) -> dict[str, object] | None:
        del runtime
        message = state["messages"][-1]
        if not isinstance(message, AIMessage):
            raise AgentPersistenceError(
                "agent_invalid_model_response",
                "The model returned an invalid assistant message.",
            )
        normalized_calls = extract_normalized_tool_calls(
            message,
            error_factory=AgentPersistenceError,
        )
        recoverable_invalid = tuple(call for call in normalized_calls if call.is_invalid)
        completion_id = self._completion_tracker.get(message.id)
        if isinstance(self._persistence, RepositoryMessagePersistence):
            pre_normalized = tuple(
                PersistedToolCall(
                    id=call.tool_call_id,
                    function=ToolCallFunction(name=call.name, arguments=call.arguments),
                )
                for call in normalized_calls
            )
            persisted, usage = await self._persistence.persist_assistant(
                self._context,
                message,
                completion_id,
                first_token_at=self._get_first_token_at(),
                step_usage=extract_step_usage(message),
                pre_normalized_tool_calls=pre_normalized,
            )
        else:
            persisted, usage = await self._persistence.persist_assistant(
                self._context,
                message,
                completion_id,
                first_token_at=self._get_first_token_at(),
                step_usage=extract_step_usage(message),
            )
        self.cumulative_usage = usage
        self.model_calls += 1
        if normalized_calls:
            self._tool_execution.register_normalized_batch(normalized_calls)
        else:
            self.final_message_id = persisted.id
        write_internal_event(
            InternalAgentEvent(
                root=InternalMessagePersisted(
                    message=persisted,
                    completion_id=completion_id,
                    usage=usage,
                )
            )
        )
        if not recoverable_invalid:
            return None
        promoted_calls: list[ToolCall] = [
            *message.tool_calls,
            *(
                ToolCall(
                    id=call.tool_call_id,
                    name=call.name,
                    args={},
                    type="tool_call",
                )
                for call in recoverable_invalid
            ),
        ]
        normalized_message = message.model_copy(
            update={
                "tool_calls": promoted_calls,
                "invalid_tool_calls": [],
            }
        )
        return {"messages": [normalized_message]}


def extract_step_usage(message: AIMessage) -> TurnUsage | None:
    """Safely extract validated non-negative token usage from an AIMessage."""
    metadata: object = message.usage_metadata
    if not isinstance(metadata, Mapping):
        return None
    input_tokens = _non_negative_int(metadata.get("input_tokens"))
    output_tokens = _non_negative_int(metadata.get("output_tokens"))
    if input_tokens is None or output_tokens is None:
        return None
    raw_total: object = metadata.get("total_tokens")
    if raw_total is None:
        total_tokens = input_tokens + output_tokens
    else:
        parsed_total = _non_negative_int(raw_total)
        if parsed_total is None:
            return None
        total_tokens = parsed_total
    return TurnUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
    )


def _non_negative_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value
