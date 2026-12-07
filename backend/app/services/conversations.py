"""Conversation CRUD, reverse-paginated Turn history, and batch step-message queries."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from http import HTTPStatus
from typing import TYPE_CHECKING

from backend.app.agent import AgentStatus
from backend.app.common.errors import AppError
from backend.app.db import (
    AsyncSessionFactory,
    ConversationCursor,
    ConversationRecord,
    ConversationRepository,
    ConversationWithActiveTurn,
    FileKind,
    FileRecord,
    FileRepository,
    MessageRecord,
    MessageRepository,
    SandboxRecord,
    SandboxRepository,
    TurnRecord,
    TurnRepository,
    UserRepository,
    read_only_scope,
    session_scope,
)
from backend.app.schemas.common import (
    DEFAULT_PAGE_SIZE,
    DEFAULT_TURN_PAGE_SIZE,
    MAX_PAGE_SIZE,
    MAX_TURN_PAGE_SIZE,
)
from backend.app.services.errors import (
    conversation_busy,
    conversation_not_found,
    current_user_unavailable,
    turn_data_inconsistent,
    turn_not_found,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from backend.app.sandbox.service import SandboxService
    from backend.app.services.files import FileService


class ConversationPage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[ConversationRecord, ...]
    next_cursor: ConversationCursor | None


class TurnDetailRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    turn: TurnRecord
    user_message: MessageRecord
    final_message: MessageRecord | None = None
    attachments: tuple[FileRecord, ...] = ()
    artifacts: tuple[FileRecord, ...] = ()


class TurnDetailPage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[TurnDetailRecord, ...]
    next_before_turn_no: int | None = Field(default=None, gt=0)
    active_turn_id: int | None = Field(default=None, gt=0)


class ConversationService:
    """Business transactions for tenant-isolated Conversation and Turn HTTP APIs."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        *,
        sandbox_service: SandboxService | None = None,
        file_service: FileService | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._sandbox_service = sandbox_service
        self._file_service = file_service

    async def get_with_active_turn(
        self,
        *,
        user_id: int,
        conversation_id: int,
    ) -> ConversationWithActiveTurn:
        async with read_only_scope(self._session_factory) as session:
            detail = await ConversationRepository(session).get_normal_with_active_turn(
                user_id,
                conversation_id,
            )
            if detail is None:
                raise conversation_not_found()
            return detail

    async def list(
        self,
        *,
        user_id: int,
        cursor: ConversationCursor | None,
        limit: int = DEFAULT_PAGE_SIZE,
    ) -> ConversationPage:
        _validate_limit(limit, maximum=MAX_PAGE_SIZE)
        async with read_only_scope(self._session_factory) as session:
            records = await ConversationRepository(session).list_normal_for_user(
                user_id,
                cursor=cursor,
                limit=limit + 1,
            )
        items = records[:limit]
        next_cursor = (
            ConversationCursor(
                updated_at=items[-1].updated_at,
                id=items[-1].id,
            )
            if len(records) > limit
            else None
        )
        return ConversationPage(items=items, next_cursor=next_cursor)

    async def update_title(
        self,
        *,
        user_id: int,
        conversation_id: int,
        title: str,
    ) -> ConversationWithActiveTurn:
        async with session_scope(self._session_factory) as session:
            record = await ConversationRepository(session).update_title(
                user_id,
                conversation_id,
                title=title,
            )
            if record is None:
                raise conversation_not_found()
            active_turn_id = await TurnRepository(session).get_running_turn_id(
                user_id,
                conversation_id,
            )
            return ConversationWithActiveTurn(
                conversation=record,
                active_turn_id=active_turn_id,
            )

    async def delete(
        self,
        *,
        user_id: int,
        conversation_id: int,
    ) -> None:
        doomed_sandboxes: tuple[SandboxRecord, ...] = ()
        doomed_files: tuple[FileRecord, ...] = ()
        async with session_scope(self._session_factory) as session:
            users = UserRepository(session)
            conversations = ConversationRepository(session)
            user = await users.lock_normal_by_id(user_id)
            if user is None:
                raise current_user_unavailable()
            conversation = await conversations.lock_normal_for_user(
                user_id,
                conversation_id,
            )
            if conversation is None:
                raise conversation_not_found()
            if conversation.agent_status is AgentStatus.RUNNING:
                raise conversation_busy()
            deleted = await conversations.soft_delete_with_messages(
                user_id,
                conversation_id,
            )
            if deleted is None:
                raise conversation_busy()
            now = datetime.now(UTC)
            doomed_sandboxes = await SandboxRepository(session).mark_destroyed_for_conversation(
                user_id=user_id,
                conversation_id=conversation_id,
                now=now,
            )
            if self._file_service is not None:
                doomed_files = await FileRepository(session).soft_delete_for_conversation(
                    user_id=user_id,
                    conversation_id=conversation_id,
                    now=now,
                )
        if self._sandbox_service is not None:
            for row in doomed_sandboxes:
                if row.external_sandbox_id is not None:
                    self._sandbox_service.schedule_destroy(
                        external_sandbox_id=row.external_sandbox_id,
                    )
        if self._file_service is not None and doomed_files:
            self._file_service.schedule_object_deletions(doomed_files)

    async def list_active_turns_page(
        self,
        *,
        user_id: int,
        conversation_id: int,
        before_turn_no: int | None,
        limit: int = DEFAULT_TURN_PAGE_SIZE,
    ) -> TurnDetailPage:
        _validate_limit(limit, maximum=MAX_TURN_PAGE_SIZE)
        async with read_only_scope(self._session_factory, repeatable_read=True) as session:
            conversation = await ConversationRepository(session).get_normal_for_user(
                user_id,
                conversation_id,
            )
            if conversation is None:
                raise conversation_not_found()
            turns_repo = TurnRepository(session)
            raw_turns = await turns_repo.list_active_page_desc(
                user_id,
                conversation_id,
                before_turn_no=before_turn_no,
                limit=limit + 1,
            )
            active_turn_id = await turns_repo.get_running_turn_id(
                user_id,
                conversation_id,
            )
            has_more = len(raw_turns) > limit
            page_asc = tuple(reversed(raw_turns[:limit]))
            next_before_turn_no = page_asc[0].turn_no if has_more and page_asc else None
            if not page_asc:
                return TurnDetailPage(
                    items=(),
                    next_before_turn_no=None,
                    active_turn_id=active_turn_id,
                )
            items = await _hydrate_turn_details(
                session,
                user_id=user_id,
                conversation_id=conversation_id,
                turns=page_asc,
                include_files=self._file_service is not None,
            )
            return TurnDetailPage(
                items=items,
                next_before_turn_no=next_before_turn_no,
                active_turn_id=active_turn_id,
            )

    async def get_turn_detail(
        self,
        *,
        user_id: int,
        conversation_id: int,
        turn_id: int,
    ) -> TurnDetailRecord:
        async with read_only_scope(self._session_factory, repeatable_read=True) as session:
            conversation = await ConversationRepository(session).get_normal_for_user(
                user_id,
                conversation_id,
            )
            if conversation is None:
                raise conversation_not_found()
            turn = await TurnRepository(session).get_normal_for_user(
                user_id,
                conversation_id,
                turn_id,
            )
            if turn is None:
                raise turn_not_found()
            details = await _hydrate_turn_details(
                session,
                user_id=user_id,
                conversation_id=conversation_id,
                turns=(turn,),
                include_files=self._file_service is not None,
            )
            return details[0]

    async def list_step_messages_for_turns(
        self,
        *,
        user_id: int,
        conversation_id: int,
        turn_ids: Sequence[int],
    ) -> tuple[MessageRecord, ...]:
        unique_turn_ids = tuple(dict.fromkeys(turn_ids))
        if not unique_turn_ids or len(unique_turn_ids) > MAX_TURN_PAGE_SIZE:
            raise AppError(
                code="invalid_turn_ids",
                message=f"Between 1 and {MAX_TURN_PAGE_SIZE} turn IDs must be specified.",
                http_status=HTTPStatus.UNPROCESSABLE_ENTITY,
            )
        async with read_only_scope(self._session_factory, repeatable_read=True) as session:
            conversation = await ConversationRepository(session).get_normal_for_user(
                user_id,
                conversation_id,
            )
            if conversation is None:
                raise conversation_not_found()
            return await MessageRepository(session).list_step_messages_for_turns(
                user_id,
                conversation_id,
                unique_turn_ids,
            )


async def _hydrate_turn_details(
    session: AsyncSession,
    *,
    user_id: int,
    conversation_id: int,
    turns: Sequence[TurnRecord],
    include_files: bool = False,
) -> tuple[TurnDetailRecord, ...]:
    message_ids: list[int] = [turn.request_message_id for turn in turns]
    for turn in turns:
        if turn.final_message_id is not None:
            message_ids.append(turn.final_message_id)
    loaded_messages = await MessageRepository(session).list_by_ids(
        user_id,
        conversation_id,
        message_ids,
    )
    messages_by_id = {msg.id: msg for msg in loaded_messages}

    attachments_by_turn: dict[int, list[FileRecord]] = {}
    artifacts_by_turn: dict[int, list[FileRecord]] = {}
    if include_files and turns:
        loaded_files = await FileRepository(session).list_active_for_turns(
            user_id=user_id,
            conversation_id=conversation_id,
            turn_ids=[turn.id for turn in turns],
        )
        for file_row in loaded_files:
            if file_row.turn_id is None:
                continue
            if file_row.kind is FileKind.UPLOAD:
                attachments_by_turn.setdefault(file_row.turn_id, []).append(file_row)
            else:
                artifacts_by_turn.setdefault(file_row.turn_id, []).append(file_row)

    items: list[TurnDetailRecord] = []
    for turn in turns:
        user_message = messages_by_id.get(turn.request_message_id)
        if user_message is None:
            raise turn_data_inconsistent()
        final_message = (
            messages_by_id.get(turn.final_message_id)
            if turn.final_message_id is not None
            else None
        )
        items.append(
            TurnDetailRecord(
                turn=turn,
                user_message=user_message,
                final_message=final_message,
                attachments=tuple(attachments_by_turn.get(turn.id, ())),
                artifacts=tuple(artifacts_by_turn.get(turn.id, ())),
            )
        )
    return tuple(items)


def _validate_limit(limit: int, *, maximum: int) -> None:
    if limit < 1 or limit > maximum:
        raise AppError(
            code="invalid_page_size",
            message=f"Page size must be between 1 and {maximum}.",
            http_status=HTTPStatus.UNPROCESSABLE_ENTITY,
        )
