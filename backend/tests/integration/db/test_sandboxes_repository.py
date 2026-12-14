"""Real PostgreSQL tests for sandboxes table constraints and SandboxRepository."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from backend.app.agent import AgentStatus
from backend.app.db import (
    AsyncSessionFactory,
    ConversationRepository,
    CreateConversation,
    CreateSandboxSlot,
    SandboxRepository,
    session_scope,
)
from backend.app.sandbox.contracts import SandboxStatus
from backend.tests.support.users import ensure_test_user
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.asyncio


async def _seed_user_and_conversations(
    session_factory: AsyncSessionFactory,
    *,
    count: int = 2,
) -> tuple[int, list[int]]:
    async with session_scope(session_factory) as session:
        user = await ensure_test_user(session, user_id=1, display_name="Sandbox Owner")
        conversations = ConversationRepository(session)
        conv_ids: list[int] = []
        for idx in range(count):
            conv = await conversations.create_for_user(
                user.id, CreateConversation(title=f"Conversation {idx + 1}")
            )
            conv_ids.append(conv.id)
        return user.id, conv_ids


async def test_partial_unique_slot_and_state_transitions(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_ids = await _seed_user_and_conversations(session_factory, count=1)
    conv_id = conv_ids[0]
    now = datetime.now(UTC)

    async with session_scope(session_factory) as session:
        repo = SandboxRepository(session)
        slot = await repo.try_create_slot(
            user_id=user_id,
            conversation_id=conv_id,
            data=CreateSandboxSlot(
                provider="opensandbox",
                image="python:3.12-slim",
                workspace_root="/workspace",
                lease_owner="worker-1",
                creating_expires_at=now + timedelta(seconds=60),
            ),
        )
        assert slot is not None
        assert slot.sandbox_status is SandboxStatus.CREATING
        assert slot.external_sandbox_id is None

        # Second concurrent slot for the same conversation returns None (blocked by unique index).
        duplicate = await repo.try_create_slot(
            user_id=user_id,
            conversation_id=conv_id,
            data=CreateSandboxSlot(
                provider="opensandbox",
                image="python:3.12-slim",
                workspace_root="/workspace",
                lease_owner="worker-2",
                creating_expires_at=now + timedelta(seconds=60),
            ),
        )
        assert duplicate is None

        active = await repo.activate_slot(
            slot.id,
            external_sandbox_id="sbx-ext-1",
            expires_at=now + timedelta(minutes=30),
            now=now,
        )
        assert active is not None
        assert active.sandbox_status is SandboxStatus.ACTIVE
        assert active.external_sandbox_id == "sbx-ext-1"

        # Active slot also blocks creating a second slot.
        duplicate_after_active = await repo.try_create_slot(
            user_id=user_id,
            conversation_id=conv_id,
            data=CreateSandboxSlot(
                provider="opensandbox",
                image="python:3.12-slim",
                workspace_root="/workspace",
                lease_owner="worker-3",
                creating_expires_at=now + timedelta(seconds=60),
            ),
        )
        assert duplicate_after_active is None

        # Moving to destroyed releases the unique slot so a replacement can be created.
        destroyed = await repo.mark_destroyed(slot.id, now=now + timedelta(seconds=5))
        assert destroyed is not None
        assert destroyed.sandbox_status is SandboxStatus.DESTROYED

        replacement = await repo.try_create_slot(
            user_id=user_id,
            conversation_id=conv_id,
            data=CreateSandboxSlot(
                provider="opensandbox",
                image="python:3.12-slim",
                workspace_root="/workspace",
                lease_owner="worker-4",
                creating_expires_at=now + timedelta(seconds=65),
            ),
        )
        assert replacement is not None
        assert replacement.id != slot.id


async def test_state_shape_check_constraint_rejects_invalid_rows(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_ids = await _seed_user_and_conversations(session_factory, count=1)
    conv_id = conv_ids[0]

    # Active without external_sandbox_id violates ck_sandboxes_state_shape.
    with pytest.raises(IntegrityError):
        async with session_scope(session_factory) as session:
            await session.execute(
                text(
                    """
                    INSERT INTO sandboxes (
                        user_id, conversation_id, provider, image, workspace_root,
                        sandbox_status, expires_at, last_used_at
                    )
                    VALUES (
                        :user_id, :conv_id, 'opensandbox', 'python:3.12-slim', '/workspace',
                        'active', now() + interval '10 minutes', now()
                    )
                    """
                ),
                {"user_id": user_id, "conv_id": conv_id},
            )


async def test_lru_eviction_skips_running_conversations_and_reaper_queries(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_ids = await _seed_user_and_conversations(session_factory, count=3)
    c_running, c_old_idle, c_new_idle = conv_ids
    now = datetime.now(UTC)

    async with session_scope(session_factory) as session:
        # Mark c_running as running so it must never be evicted even if oldest.
        await session.execute(
            text("UPDATE conversations SET agent_status = :status WHERE id = :cid"),
            {"status": AgentStatus.RUNNING.value, "cid": c_running},
        )
        repo = SandboxRepository(session)
        s1 = await repo.try_create_slot(
            user_id=user_id,
            conversation_id=c_running,
            data=CreateSandboxSlot(
                provider="opensandbox",
                image="python:3.12-slim",
                workspace_root="/workspace",
                lease_owner="w1",
                creating_expires_at=now + timedelta(seconds=60),
            ),
        )
        s2 = await repo.try_create_slot(
            user_id=user_id,
            conversation_id=c_old_idle,
            data=CreateSandboxSlot(
                provider="opensandbox",
                image="python:3.12-slim",
                workspace_root="/workspace",
                lease_owner="w1",
                creating_expires_at=now + timedelta(seconds=60),
            ),
        )
        s3 = await repo.try_create_slot(
            user_id=user_id,
            conversation_id=c_new_idle,
            data=CreateSandboxSlot(
                provider="opensandbox",
                image="python:3.12-slim",
                workspace_root="/workspace",
                lease_owner="w1",
                creating_expires_at=now + timedelta(seconds=60),
            ),
        )
        assert s1 is not None and s2 is not None and s3 is not None
        await repo.activate_slot(
            s1.id,
            external_sandbox_id="sbx-running",
            expires_at=now + timedelta(minutes=30),
            now=now - timedelta(minutes=20),
        )
        await repo.activate_slot(
            s2.id,
            external_sandbox_id="sbx-old-idle",
            expires_at=now - timedelta(seconds=10),  # already expired
            now=now - timedelta(minutes=10),
        )
        await repo.activate_slot(
            s3.id,
            external_sandbox_id="sbx-new-idle",
            expires_at=now + timedelta(minutes=30),
            now=now - timedelta(minutes=1),
        )

        assert await repo.count_user_slots(user_id) == 3
        evictable = await repo.find_evictable_idle_for_user(
            user_id, exclude_conversation_id=c_new_idle
        )
        assert evictable is not None
        assert evictable.id == s2.id

        expired = await repo.destroy_expired_active_batch(now=now, limit=10)
        assert [row.id for row in expired] == [s2.id]
        assert expired[0].sandbox_status is SandboxStatus.DESTROYED

        marked = await repo.mark_destroyed_for_conversation(
            user_id=user_id, conversation_id=c_new_idle, now=now
        )
        assert [row.external_sandbox_id for row in marked] == ["sbx-new-idle"]
        assert await repo.get_current_slot(user_id=user_id, conversation_id=c_new_idle) is None
