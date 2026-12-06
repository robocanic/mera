"""Repository for PostgreSQL-backed conversation sandbox slots and lifecycle state."""

from __future__ import annotations

from datetime import datetime

from backend.app.agent import AgentStatus
from backend.app.db.base import RecordStatus
from backend.app.db.entities import CreateSandboxSlot, SandboxRecord
from backend.app.db.models import Conversation, Sandbox
from backend.app.db.repositories.mappers import to_sandbox_record
from backend.app.db.repositories.users import extract_constraint_name
from backend.app.sandbox.contracts import SandboxStatus
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

_ACTIVE_SLOT_STATUSES = (SandboxStatus.CREATING, SandboxStatus.ACTIVE)
_CONVERSATION_SLOT_INDEX = "uq_sandboxes_conversation_slot"


class SandboxRepository:
    """Tenant-scoped persistence and lifecycle queries for sandboxes."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, sandbox_id: int) -> SandboxRecord | None:
        stmt = select(Sandbox).where(
            Sandbox.id == sandbox_id,
            Sandbox.status == RecordStatus.NORMAL,
        )
        row = await self._session.scalar(stmt)
        return to_sandbox_record(row) if row is not None else None

    async def get_current_slot(
        self,
        *,
        user_id: int,
        conversation_id: int,
    ) -> SandboxRecord | None:
        stmt = (
            select(Sandbox)
            .where(
                Sandbox.user_id == user_id,
                Sandbox.conversation_id == conversation_id,
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status.in_(_ACTIVE_SLOT_STATUSES),
            )
            .order_by(Sandbox.id.desc())
            .limit(1)
        )
        row = await self._session.scalar(stmt)
        return to_sandbox_record(row) if row is not None else None

    async def try_create_slot(
        self,
        *,
        user_id: int,
        conversation_id: int,
        data: CreateSandboxSlot,
    ) -> SandboxRecord | None:
        """Reserve the unique creating slot for a conversation; return None on conflict."""
        model = Sandbox(
            user_id=user_id,
            conversation_id=conversation_id,
            provider=data.provider,
            external_sandbox_id=None,
            image=data.image,
            workspace_root=data.workspace_root,
            sandbox_status=SandboxStatus.CREATING,
            lease_owner=data.lease_owner,
            creating_expires_at=data.creating_expires_at,
            expires_at=None,
            last_used_at=None,
            destroyed_at=None,
            error_code=None,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(model)
                await self._session.flush()
        except IntegrityError as exc:
            if extract_constraint_name(exc) == _CONVERSATION_SLOT_INDEX:
                return None
            raise
        await self._session.refresh(model)
        return to_sandbox_record(model)

    async def activate_slot(
        self,
        sandbox_id: int,
        *,
        external_sandbox_id: str,
        expires_at: datetime,
        now: datetime,
    ) -> SandboxRecord | None:
        stmt = (
            update(Sandbox)
            .where(
                Sandbox.id == sandbox_id,
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status == SandboxStatus.CREATING,
            )
            .values(
                external_sandbox_id=external_sandbox_id,
                sandbox_status=SandboxStatus.ACTIVE,
                lease_owner=None,
                creating_expires_at=None,
                expires_at=expires_at,
                last_used_at=now,
                destroyed_at=None,
                error_code=None,
                updated_at=now,
            )
            .returning(Sandbox)
        )
        row = await self._session.scalar(stmt)
        return to_sandbox_record(row) if row is not None else None

    async def mark_failed(
        self,
        sandbox_id: int,
        *,
        error_code: str,
        now: datetime,
    ) -> SandboxRecord | None:
        stmt = (
            update(Sandbox)
            .where(
                Sandbox.id == sandbox_id,
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status.in_(
                    (SandboxStatus.CREATING, SandboxStatus.ACTIVE, SandboxStatus.DESTROYING)
                ),
            )
            .values(
                sandbox_status=SandboxStatus.FAILED,
                lease_owner=None,
                creating_expires_at=None,
                destroyed_at=now,
                error_code=error_code,
                updated_at=now,
            )
            .returning(Sandbox)
        )
        row = await self._session.scalar(stmt)
        return to_sandbox_record(row) if row is not None else None

    async def mark_destroying(
        self,
        sandbox_id: int,
        *,
        now: datetime,
    ) -> SandboxRecord | None:
        stmt = (
            update(Sandbox)
            .where(
                Sandbox.id == sandbox_id,
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status.in_(_ACTIVE_SLOT_STATUSES),
            )
            .values(
                sandbox_status=SandboxStatus.DESTROYING,
                lease_owner=None,
                creating_expires_at=None,
                destroyed_at=None,
                error_code=None,
                updated_at=now,
            )
            .returning(Sandbox)
        )
        row = await self._session.scalar(stmt)
        return to_sandbox_record(row) if row is not None else None

    async def mark_destroying_for_conversation(
        self,
        *,
        user_id: int,
        conversation_id: int,
        now: datetime,
    ) -> tuple[SandboxRecord, ...]:
        stmt = (
            update(Sandbox)
            .where(
                Sandbox.user_id == user_id,
                Sandbox.conversation_id == conversation_id,
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status.in_(_ACTIVE_SLOT_STATUSES),
            )
            .values(
                sandbox_status=SandboxStatus.DESTROYING,
                lease_owner=None,
                creating_expires_at=None,
                destroyed_at=None,
                error_code=None,
                updated_at=now,
            )
            .returning(Sandbox)
        )
        rows = (await self._session.scalars(stmt)).all()
        return tuple(to_sandbox_record(row) for row in rows)

    async def mark_destroyed(
        self,
        sandbox_id: int,
        *,
        now: datetime,
    ) -> SandboxRecord | None:
        stmt = (
            update(Sandbox)
            .where(
                Sandbox.id == sandbox_id,
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status.in_(
                    (SandboxStatus.ACTIVE, SandboxStatus.DESTROYING)
                ),
            )
            .values(
                sandbox_status=SandboxStatus.DESTROYED,
                lease_owner=None,
                creating_expires_at=None,
                destroyed_at=now,
                error_code=None,
                updated_at=now,
            )
            .returning(Sandbox)
        )
        row = await self._session.scalar(stmt)
        return to_sandbox_record(row) if row is not None else None

    async def mark_expired(
        self,
        sandbox_id: int,
        *,
        now: datetime,
    ) -> SandboxRecord | None:
        stmt = (
            update(Sandbox)
            .where(
                Sandbox.id == sandbox_id,
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status.in_(
                    (SandboxStatus.ACTIVE, SandboxStatus.DESTROYING)
                ),
            )
            .values(
                sandbox_status=SandboxStatus.EXPIRED,
                lease_owner=None,
                creating_expires_at=None,
                destroyed_at=now,
                error_code=None,
                updated_at=now,
            )
            .returning(Sandbox)
        )
        row = await self._session.scalar(stmt)
        return to_sandbox_record(row) if row is not None else None

    async def touch_and_renew(
        self,
        sandbox_id: int,
        *,
        expires_at: datetime,
        last_used_at: datetime,
    ) -> SandboxRecord | None:
        stmt = (
            update(Sandbox)
            .where(
                Sandbox.id == sandbox_id,
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status == SandboxStatus.ACTIVE,
            )
            .values(
                expires_at=expires_at,
                last_used_at=last_used_at,
                updated_at=last_used_at,
            )
            .returning(Sandbox)
        )
        row = await self._session.scalar(stmt)
        return to_sandbox_record(row) if row is not None else None

    async def touch_last_used(
        self,
        sandbox_id: int,
        *,
        last_used_at: datetime,
    ) -> SandboxRecord | None:
        stmt = (
            update(Sandbox)
            .where(
                Sandbox.id == sandbox_id,
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status == SandboxStatus.ACTIVE,
            )
            .values(
                last_used_at=last_used_at,
                updated_at=last_used_at,
            )
            .returning(Sandbox)
        )
        row = await self._session.scalar(stmt)
        return to_sandbox_record(row) if row is not None else None

    async def count_user_slots(self, user_id: int) -> int:
        stmt = select(func.count(Sandbox.id)).where(
            Sandbox.user_id == user_id,
            Sandbox.status == RecordStatus.NORMAL,
            Sandbox.sandbox_status.in_(_ACTIVE_SLOT_STATUSES),
        )
        count = await self._session.scalar(stmt)
        return int(count or 0)

    async def find_evictable_idle_for_user(
        self,
        user_id: int,
        *,
        exclude_conversation_id: int,
    ) -> SandboxRecord | None:
        """Select the least-recently-used active sandbox whose conversation is not running."""
        stmt = (
            select(Sandbox)
            .join(
                Conversation,
                (Conversation.id == Sandbox.conversation_id)
                & (Conversation.user_id == Sandbox.user_id),
            )
            .where(
                Sandbox.user_id == user_id,
                Sandbox.conversation_id != exclude_conversation_id,
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status == SandboxStatus.ACTIVE,
                Conversation.agent_status != AgentStatus.RUNNING,
            )
            .order_by(Sandbox.last_used_at.asc(), Sandbox.id.asc())
            .limit(1)
            .with_for_update(of=Sandbox, skip_locked=True)
        )
        row = await self._session.scalar(stmt)
        return to_sandbox_record(row) if row is not None else None

    async def list_expired_active(
        self,
        *,
        now: datetime,
        limit: int = 50,
    ) -> tuple[SandboxRecord, ...]:
        stmt = (
            select(Sandbox)
            .where(
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status == SandboxStatus.ACTIVE,
                Sandbox.expires_at <= now,
            )
            .order_by(Sandbox.expires_at.asc(), Sandbox.id.asc())
            .limit(limit)
        )
        rows = (await self._session.scalars(stmt)).all()
        return tuple(to_sandbox_record(row) for row in rows)

    async def list_stale_creating(
        self,
        *,
        now: datetime,
        limit: int = 50,
    ) -> tuple[SandboxRecord, ...]:
        stmt = (
            select(Sandbox)
            .where(
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status == SandboxStatus.CREATING,
                Sandbox.creating_expires_at <= now,
            )
            .order_by(Sandbox.creating_expires_at.asc(), Sandbox.id.asc())
            .limit(limit)
        )
        rows = (await self._session.scalars(stmt)).all()
        return tuple(to_sandbox_record(row) for row in rows)

    async def list_pending_destroying(
        self,
        *,
        limit: int = 50,
    ) -> tuple[SandboxRecord, ...]:
        stmt = (
            select(Sandbox)
            .where(
                Sandbox.status == RecordStatus.NORMAL,
                Sandbox.sandbox_status == SandboxStatus.DESTROYING,
            )
            .order_by(Sandbox.updated_at.asc(), Sandbox.id.asc())
            .limit(limit)
        )
        rows = (await self._session.scalars(stmt)).all()
        return tuple(to_sandbox_record(row) for row in rows)
