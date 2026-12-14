"""PostgreSQL repository-backed Agent Loop message and turn persistence adapter."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import override

from backend.app.agent._common import (
    AgentFatalError,
    extract_normalized_tool_calls,
)
from backend.app.agent.contracts import BaseChatModelAdapter, BaseMessagePersistence
from backend.app.agent.models import (
    AgentExecutionContext,
    PersistedMessage,
    PersistedToolCall,
    ProviderState,
    ToolCallFunction,
    ToolExecutionResult,
    ToolInvocation,
    TurnTerminalSummary,
    TurnUsage,
)
from backend.app.agent.tools.base import format_tool_error_content
from backend.app.db import (
    AsyncSessionFactory,
    ConversationRepository,
    CreateAssistantMessage,
    CreateToolMessage,
    MessageRecord,
    MessageRepository,
    TurnRecord,
    TurnRepository,
    UserRepository,
    read_only_scope,
    session_scope,
)
from langchain_core.messages import AIMessage
from sqlalchemy.ext.asyncio import AsyncSession


class AgentPersistenceError(AgentFatalError):
    """Stable fatal error for invalid state or unavailable persistence."""


class RepositoryMessagePersistence(BaseMessagePersistence):
    """Implement the frozen persistence boundary with real PostgreSQL repositories."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        adapter: BaseChatModelAdapter,
        *,
        context_message_limit: int = 200,
    ) -> None:
        if context_message_limit < 1:
            raise ValueError("context_message_limit must be positive")
        self._session_factory = session_factory
        self._adapter = adapter
        self._context_message_limit = context_message_limit

    @override
    async def load_context(
        self,
        context: AgentExecutionContext,
    ) -> Sequence[PersistedMessage]:
        async with read_only_scope(self._session_factory, repeatable_read=True) as session:
            messages = MessageRepository(session)
            request = await messages.get_request_user_message(
                context.user_id,
                context.conversation_id,
                context.request_message_id,
            )
            if request is None:
                raise AgentPersistenceError(
                    "agent_request_message_missing",
                    "The Agent Loop request message no longer exists.",
                )
            records = await messages.list_active_context_window(
                context.user_id,
                context.conversation_id,
                max_sequence_no=request.sequence_no,
                message_limit=self._context_message_limit,
            )
            return tuple(_to_persisted(record) for record in records)

    @override
    async def persist_assistant(
        self,
        context: AgentExecutionContext,
        message: AIMessage,
        completion_id: str,
        *,
        first_token_at: datetime | None = None,
        step_usage: TurnUsage | None = None,
        pre_normalized_tool_calls: Sequence[PersistedToolCall] | None = None,
    ) -> tuple[PersistedMessage, TurnUsage | None]:
        command = self._assistant_command(
            context,
            message,
            completion_id,
            pre_normalized_tool_calls=pre_normalized_tool_calls,
        )
        async with session_scope(self._session_factory) as session:
            _, messages, turns = await _lock_loop(session, context)
            record = await messages.create_assistant(
                context.user_id,
                context.conversation_id,
                command.model_copy(
                    update={
                        "sequence_no": await messages.next_sequence_no_while_conversation_locked(
                            context.user_id,
                            context.conversation_id,
                        )
                    }
                ),
            )
            updated_turn = await turns.record_model_step(
                context.user_id,
                context.conversation_id,
                context.turn_id,
                first_token_at=first_token_at,
                step_usage=step_usage,
            )
            if updated_turn is None:
                raise AgentPersistenceError(
                    "agent_turn_missing",
                    "The Agent Loop turn no longer exists or is not running.",
                )
            return _to_persisted(record), updated_turn.usage

    @override
    async def persist_tool_result(
        self,
        invocation: ToolInvocation,
        result: ToolExecutionResult,
    ) -> PersistedMessage:
        context = invocation.context
        async with session_scope(self._session_factory) as session:
            _, messages, turns = await _lock_loop(session, context)
            sequence_no = await messages.next_sequence_no_while_conversation_locked(
                context.user_id,
                context.conversation_id,
            )
            record = await messages.create_tool(
                context.user_id,
                context.conversation_id,
                CreateToolMessage(
                    sequence_no=sequence_no,
                    request_message_id=context.request_message_id,
                    turn_id=context.turn_id,
                    tool_call_id=invocation.tool_call_id,
                    content=result.content,
                    metadata=(
                        {"tool_error_code": result.error_code}
                        if result.error_code is not None
                        else {}
                    ),
                ),
            )
            updated_turn = await turns.increment_tool_calls(
                context.user_id,
                context.conversation_id,
                context.turn_id,
                delta=1,
            )
            if updated_turn is None:
                raise AgentPersistenceError(
                    "agent_turn_missing",
                    "The Agent Loop turn no longer exists or is not running.",
                )
            return _to_persisted(record)

    @override
    async def complete_turn(
        self,
        context: AgentExecutionContext,
        *,
        final_message_id: int,
        first_token_at: datetime | None = None,
        finished_at: datetime | None = None,
    ) -> TurnTerminalSummary:
        async with session_scope(self._session_factory) as session:
            conversations, _, turns = await _lock_loop(session, context)
            updated_turn = await turns.mark_completed(
                context.user_id,
                context.conversation_id,
                context.turn_id,
                final_message_id=final_message_id,
                first_token_at=first_token_at,
                finished_at=finished_at,
            )
            if updated_turn is None:
                raise AgentPersistenceError(
                    "agent_turn_missing",
                    "The Agent Loop turn no longer exists or is not running.",
                )
            updated_conversation = await conversations.mark_idle(
                context.user_id,
                context.conversation_id,
            )
            if updated_conversation is None:
                raise AgentPersistenceError(
                    "agent_conversation_missing",
                    "The Agent Loop conversation no longer exists.",
                )
            return _to_terminal_summary(updated_turn)

    @override
    async def fail_and_repair(
        self,
        context: AgentExecutionContext,
        code: str,
        message: str,
        *,
        first_token_at: datetime | None = None,
        require_expired_lease: bool = False,
    ) -> TurnTerminalSummary | None:
        async with session_scope(self._session_factory) as session:
            conversations, messages, turns = await _lock_loop(session, context)
            updated_turn = await turns.mark_failed(
                context.user_id,
                context.conversation_id,
                context.turn_id,
                error_code=code,
                error_message=message,
                first_token_at=first_token_at,
                require_expired_lease=require_expired_lease,
            )
            if updated_turn is None:
                return None
            unmatched = await messages.find_unmatched_tool_calls(
                context.user_id,
                context.conversation_id,
                turn_id=context.turn_id,
            )
            if unmatched:
                next_sequence = await messages.next_sequence_no_while_conversation_locked(
                    context.user_id,
                    context.conversation_id,
                )
                repair_error_code = (
                    "server_restarted"
                    if code == "server_restarted"
                    else "tool_not_executed"
                )
                repair_error_message = (
                    "The server restarted before the tool completed."
                    if code == "server_restarted"
                    else "The Agent Loop ended before the tool completed."
                )
                repair_content = format_tool_error_content(
                    repair_error_code,
                    repair_error_message,
                )
                for call in unmatched:
                    await messages.create_tool(
                        context.user_id,
                        context.conversation_id,
                        CreateToolMessage(
                            sequence_no=next_sequence,
                            request_message_id=call.request_message_id,
                            turn_id=call.turn_id,
                            tool_call_id=call.tool_call.id,
                            content=repair_content,
                        ),
                    )
                    next_sequence += 1
            updated_conversation = await conversations.mark_failed(
                context.user_id,
                context.conversation_id,
                error_code=code,
                error_message=message,
            )
            if updated_conversation is None:
                raise AgentPersistenceError(
                    "agent_conversation_missing",
                    "The Agent Loop conversation no longer exists.",
                )
            return _to_terminal_summary(updated_turn)

    @override
    async def renew_lease(
        self,
        context: AgentExecutionContext,
        *,
        lease_owner: str,
        lease_ttl_seconds: float,
    ) -> bool:
        async with session_scope(self._session_factory) as session:
            return await TurnRepository(session).renew_lease(
                context.user_id,
                context.conversation_id,
                context.turn_id,
                lease_owner=lease_owner,
                lease_ttl_seconds=lease_ttl_seconds,
            )

    def _assistant_command(
        self,
        context: AgentExecutionContext,
        message: AIMessage,
        completion_id: str,
        *,
        pre_normalized_tool_calls: Sequence[PersistedToolCall] | None = None,
    ) -> CreateAssistantMessage:
        content = _assistant_content(message)
        tool_calls = (
            tuple(pre_normalized_tool_calls)
            if pre_normalized_tool_calls is not None
            else _persisted_tool_calls(message)
        )
        provider_state: ProviderState | None = self._adapter.extract_provider_state(message)
        return CreateAssistantMessage(
            sequence_no=1,
            request_message_id=context.request_message_id,
            turn_id=context.turn_id,
            content=content,
            tool_calls=tool_calls or None,
            provider_state=provider_state,
            metadata={"completion_id": completion_id},
        )


async def _lock_loop(
    session: AsyncSession,
    context: AgentExecutionContext,
) -> tuple[ConversationRepository, MessageRepository, TurnRepository]:
    users = UserRepository(session)
    conversations = ConversationRepository(session)
    messages = MessageRepository(session)
    turns = TurnRepository(session)
    if await users.lock_normal_by_id_shared(context.user_id) is None:
        raise AgentPersistenceError(
            "agent_user_missing",
            "The Agent Loop user no longer exists.",
        )
    conversation = await conversations.lock_normal_for_user(
        context.user_id,
        context.conversation_id,
    )
    if conversation is None:
        raise AgentPersistenceError(
            "agent_conversation_missing",
            "The Agent Loop conversation no longer exists.",
        )
    request = await messages.get_request_user_message(
        context.user_id,
        context.conversation_id,
        context.request_message_id,
    )
    if request is None:
        raise AgentPersistenceError(
            "agent_request_message_missing",
            "The Agent Loop request message no longer exists.",
        )
    return conversations, messages, turns


def _assistant_content(message: AIMessage) -> str | None:
    if isinstance(message.content, str):
        return message.content or None
    raise AgentPersistenceError(
        "agent_unsupported_message_content",
        "The model returned unsupported assistant content.",
    )


def _persisted_tool_calls(message: AIMessage) -> tuple[PersistedToolCall, ...]:
    normalized = extract_normalized_tool_calls(
        message,
        error_factory=AgentPersistenceError,
    )
    return tuple(
        PersistedToolCall(
            id=call.tool_call_id,
            function=ToolCallFunction(
                name=call.name,
                arguments=call.arguments,
            ),
        )
        for call in normalized
    )


def _to_terminal_summary(turn: TurnRecord) -> TurnTerminalSummary:
    if turn.finished_at is None:
        raise AgentPersistenceError(
            "agent_turn_finished_at_missing",
            "The terminal turn did not record a completion timestamp.",
        )
    return TurnTerminalSummary(
        turn_status=turn.turn_status,
        final_message_id=turn.final_message_id,
        model_calls=turn.model_calls,
        tool_calls=turn.tool_calls,
        usage=turn.usage,
        first_token_at=turn.first_token_at,
        finished_at=turn.finished_at,
        error_code=turn.error_code,
        error_message=turn.error_message,
    )


def _to_persisted(record: MessageRecord) -> PersistedMessage:
    return PersistedMessage(
        id=record.id,
        user_id=record.user_id,
        conversation_id=record.conversation_id,
        sequence_no=record.sequence_no,
        role=record.role,
        content=record.content,
        tool_calls=record.tool_calls,
        tool_call_id=record.tool_call_id,
        request_message_id=record.request_message_id,
        turn_id=record.turn_id,
        provider_state=record.provider_state,
        created_at=record.created_at,
    )
