"""Real PostgreSQL + FakeSandboxProvider tests for SandboxService lifecycle and concurrency."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from backend.app.agent import AgentStatus
from backend.app.common.config import SandboxSettings
from backend.app.db import (
    AsyncSessionFactory,
    ConversationRepository,
    CreateConversation,
    SandboxRepository,
    session_scope,
)
from backend.app.sandbox.contracts import (
    SandboxError,
    SandboxErrorCode,
    SandboxGoneError,
    SandboxHandle,
    SandboxStatus,
)
from backend.app.sandbox.service import SandboxService
from backend.tests.support.fake_sandbox import FakeSandboxProvider
from backend.tests.support.users import ensure_test_user
from sqlalchemy import text

pytestmark = pytest.mark.asyncio


class _MutableClock:
    def __init__(self, initial: datetime) -> None:
        self.current = initial

    def now(self) -> datetime:
        return self.current

    def advance(self, delta: timedelta) -> None:
        self.current += delta


async def _seed_user_convs(
    session_factory: AsyncSessionFactory,
    *,
    count: int = 2,
) -> tuple[int, list[int]]:
    async with session_scope(session_factory) as session:
        user = await ensure_test_user(session, user_id=1, display_name="Service Tester")
        repo = ConversationRepository(session)
        ids: list[int] = []
        for idx in range(count):
            conv = await repo.create_for_user(
                user.id, CreateConversation(title=f"Conv {idx + 1}")
            )
            ids.append(conv.id)
        return user.id, ids


async def test_lazy_create_concurrent_barrier_and_reuse(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_ids = await _seed_user_convs(session_factory, count=1)
    conv_id = conv_ids[0]
    clock = _MutableClock(datetime(2026, 12, 6, 10, 0, tzinfo=UTC))
    provider = FakeSandboxProvider(clock=clock.now)
    provider.create_started_event = asyncio.Event()
    provider.create_release_event = asyncio.Event()

    settings = SandboxSettings(enabled=True)
    service = SandboxService(
        session_factory=session_factory,
        provider=provider,
        settings=settings,
        worker_id="worker-test-1",
        now_fn=clock.now,
    )

    try:
        t1 = asyncio.create_task(
            service.write_file(
                user_id=user_id,
                conversation_id=conv_id,
                path="hello.txt",
                content="hello world",
            )
        )
        await provider.create_started_event.wait()

        # Launch second concurrent call while first is still provisioning.
        t2 = asyncio.create_task(
            service.write_file(
                user_id=user_id,
                conversation_id=conv_id,
                path="second.txt",
                content="second",
            )
        )
        await asyncio.sleep(0.05)
        provider.create_release_event.set()

        r1, r2 = await asyncio.gather(t1, t2)
        assert len(provider.created_specs) == 1
        assert r1.sandbox_reset is False
        assert r2.sandbox_reset is False

        # Verify zero secrets passed in env
        assert set(provider.created_specs[0].env.keys()) <= {
            "HOME",
            "PYTHONUNBUFFERED",
            "TERM",
            "CI",
        }

        # Reuse without re-creating; renew is throttled initially, then fires after interval.
        read_res = await service.read_file(
            user_id=user_id,
            conversation_id=conv_id,
            path="hello.txt",
            offset=1,
            limit=20,
        )
        assert read_res.result.content == "1|hello world"
        assert len(provider.created_specs) == 1

        clock.advance(timedelta(seconds=90))
        await service.read_file(
            user_id=user_id,
            conversation_id=conv_id,
            path="second.txt",
            offset=1,
            limit=20,
        )
        assert len(provider.renewed_ids) == 1
    finally:
        await service.aclose()


async def test_remote_disconnect_and_ttl_expiry_trigger_auto_reset(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_ids = await _seed_user_convs(session_factory, count=1)
    conv_id = conv_ids[0]
    clock = _MutableClock(datetime(2026, 12, 6, 10, 0, tzinfo=UTC))
    provider = FakeSandboxProvider(clock=clock.now)
    service = SandboxService(
        session_factory=session_factory,
        provider=provider,
        settings=SandboxSettings(enabled=True, idle_ttl_seconds=120),
        worker_id="worker-test-2",
        now_fn=clock.now,
    )

    try:
        first = await service.write_file(
            user_id=user_id, conversation_id=conv_id, path="a.txt", content="v1"
        )
        assert first.sandbox_reset is False
        first_id = next(iter(provider.live_sandboxes.keys()))

        # Simulate remote container vanishing unexpectedly.
        provider.live_sandboxes.clear()
        second = await service.write_file(
            user_id=user_id, conversation_id=conv_id, path="b.txt", content="v2"
        )
        assert second.sandbox_reset is True
        second_id = next(iter(provider.live_sandboxes.keys()))
        assert second_id != first_id

        # Simulate local TTL expiry.
        clock.advance(timedelta(seconds=180))
        third = await service.write_file(
            user_id=user_id, conversation_id=conv_id, path="c.txt", content="v3"
        )
        assert third.sandbox_reset is True
        assert second_id in provider.destroyed_ids
    finally:
        await service.aclose()


async def test_per_user_quota_evicts_idle_lru_and_protects_running(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_ids = await _seed_user_convs(session_factory, count=3)
    c1, c2, c3 = conv_ids
    clock = _MutableClock(datetime(2026, 12, 6, 10, 0, tzinfo=UTC))
    provider = FakeSandboxProvider(clock=clock.now)
    service = SandboxService(
        session_factory=session_factory,
        provider=provider,
        settings=SandboxSettings(enabled=True, max_active_sandboxes_per_user=1),
        worker_id="worker-quota",
        now_fn=clock.now,
    )

    try:
        # c1 acquires the sole slot while idle.
        await service.write_file(
            user_id=user_id, conversation_id=c1, path="f1.txt", content="1"
        )
        c1_id = next(iter(provider.live_sandboxes.keys()))
        clock.advance(timedelta(seconds=10))

        # c2 should evict idle c1 and succeed.
        await service.write_file(
            user_id=user_id, conversation_id=c2, path="f2.txt", content="2"
        )
        if service._cleanup_tasks:
            await asyncio.wait(tuple(service._cleanup_tasks), timeout=5.0)
        assert c1_id in provider.destroyed_ids

        # Mark c2 as RUNNING; c3 must fail with sandbox_quota_exceeded.
        async with session_scope(session_factory) as session:
            await session.execute(
                text("UPDATE conversations SET agent_status = :s WHERE id = :cid"),
                {"s": AgentStatus.RUNNING.value, "cid": c2},
            )
        with pytest.raises(SandboxError) as exc_info:
            await service.write_file(
                user_id=user_id, conversation_id=c3, path="f3.txt", content="3"
            )
        assert exc_info.value.code is SandboxErrorCode.SANDBOX_QUOTA_EXCEEDED
    finally:
        await service.aclose()


async def test_in_flight_delete_destroys_newly_created_sandbox(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_ids = await _seed_user_convs(session_factory, count=1)
    conv_id = conv_ids[0]
    clock = _MutableClock(datetime(2026, 12, 6, 10, 0, tzinfo=UTC))
    provider = FakeSandboxProvider(clock=clock.now)
    provider.create_started_event = asyncio.Event()
    provider.create_release_event = asyncio.Event()
    service = SandboxService(
        session_factory=session_factory,
        provider=provider,
        settings=SandboxSettings(enabled=True),
        worker_id="worker-del",
        now_fn=clock.now,
    )

    try:
        task = asyncio.create_task(
            service.write_file(
                user_id=user_id, conversation_id=conv_id, path="x.txt", content="hi"
            )
        )
        await provider.create_started_event.wait()

        # Simulate conversation soft delete while provider.create is in flight.
        async with session_scope(session_factory) as session:
            await SandboxRepository(session).mark_destroyed_for_conversation(
                user_id=user_id, conversation_id=conv_id, now=clock.now()
            )

        provider.create_release_event.set()
        with pytest.raises(SandboxError) as exc_info:
            await task
        assert exc_info.value.code is SandboxErrorCode.SANDBOX_UNAVAILABLE
        if service._cleanup_tasks:
            await asyncio.wait(tuple(service._cleanup_tasks), timeout=5.0)
        assert provider.live_sandboxes == {}
        assert len(provider.destroyed_ids) == 1
    finally:
        await service.aclose()


async def test_edit_file_semantics_and_reaper_cleanup(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_ids = await _seed_user_convs(session_factory, count=1)
    conv_id = conv_ids[0]
    clock = _MutableClock(datetime(2026, 12, 6, 10, 0, tzinfo=UTC))
    provider = FakeSandboxProvider(clock=clock.now)
    service = SandboxService(
        session_factory=session_factory,
        provider=provider,
        settings=SandboxSettings(enabled=True, idle_ttl_seconds=120),
        worker_id="worker-edit",
        now_fn=clock.now,
    )

    try:
        await service.write_file(
            user_id=user_id,
            conversation_id=conv_id,
            path="app.py",
            content="a = 1\na = 1\nb = 2\n",
        )
        with pytest.raises(SandboxError) as no_change:
            await service.edit_file(
                user_id=user_id,
                conversation_id=conv_id,
                path="app.py",
                old_string="b = 2",
                new_string="b = 2",
                replace_all=False,
            )
        assert no_change.value.code is SandboxErrorCode.EDIT_NO_CHANGE

        with pytest.raises(SandboxError) as missing:
            await service.edit_file(
                user_id=user_id,
                conversation_id=conv_id,
                path="app.py",
                old_string="not_here",
                new_string="x",
                replace_all=False,
            )
        assert missing.value.code is SandboxErrorCode.EDIT_TARGET_NOT_FOUND

        with pytest.raises(SandboxError) as ambig:
            await service.edit_file(
                user_id=user_id,
                conversation_id=conv_id,
                path="app.py",
                old_string="a = 1",
                new_string="a = 2",
                replace_all=False,
            )
        assert ambig.value.code is SandboxErrorCode.EDIT_TARGET_AMBIGUOUS

        replaced = await service.edit_file(
            user_id=user_id,
            conversation_id=conv_id,
            path="app.py",
            old_string="a = 1",
            new_string="a = 9",
            replace_all=True,
        )
        assert replaced.replacements == 2

        # Expire sandbox and verify reaper marks it destroyed and destroys remote container.
        clock.advance(timedelta(seconds=200))
        cleaned = await service.reap_once()
        assert cleaned >= 1
        assert provider.live_sandboxes == {}

        async with session_scope(session_factory) as session:
            slot = await SandboxRepository(session).get_current_slot(
                user_id=user_id, conversation_id=conv_id
            )
            assert slot is None
            rows = (
                await session.execute(
                    text("SELECT sandbox_status FROM sandboxes WHERE conversation_id = :cid"),
                    {"cid": conv_id},
                )
            ).scalars().all()
            assert rows == [SandboxStatus.DESTROYED.value]
    finally:
        await service.aclose()


async def test_throttle_skips_db_write_within_window_and_renews_on_continuous_calls(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_ids = await _seed_user_convs(session_factory, count=1)
    conv_id = conv_ids[0]
    t0 = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
    clock = _MutableClock(t0)
    provider = FakeSandboxProvider(clock=clock.now)
    service = SandboxService(
        session_factory=session_factory,
        provider=provider,
        settings=SandboxSettings(enabled=True, idle_ttl_seconds=1800),
        worker_id="worker-throttle",
        now_fn=clock.now,
    )

    try:
        await service.write_file(
            user_id=user_id, conversation_id=conv_id, path="notes.txt", content="hello"
        )
        # Continuous calls every 15s inside the 60s window must neither renew nor rewrite DB.
        for _ in range(3):
            clock.advance(timedelta(seconds=15))
            await service.read_file(
                user_id=user_id, conversation_id=conv_id, path="notes.txt", offset=1, limit=10
            )

        assert provider.renewed_ids == []
        async with session_scope(session_factory) as session:
            slot = await SandboxRepository(session).get_current_slot(
                user_id=user_id, conversation_id=conv_id
            )
            assert slot is not None
            assert slot.last_used_at == t0
            assert slot.expires_at == t0 + timedelta(seconds=1800)

        # At t0 + 60s, renew + DB touch fires once despite continuous calls.
        clock.advance(timedelta(seconds=15))
        await service.read_file(
            user_id=user_id, conversation_id=conv_id, path="notes.txt", offset=1, limit=10
        )
        assert len(provider.renewed_ids) == 1
        async with session_scope(session_factory) as session:
            slot = await SandboxRepository(session).get_current_slot(
                user_id=user_id, conversation_id=conv_id
            )
            assert slot is not None
            assert slot.last_used_at == t0 + timedelta(seconds=60)
            assert slot.expires_at == t0 + timedelta(seconds=1860)
    finally:
        await service.aclose()


async def test_cached_handle_gone_mid_operation_triggers_auto_reset(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_ids = await _seed_user_convs(session_factory, count=1)
    conv_id = conv_ids[0]
    clock = _MutableClock(datetime(2026, 12, 6, 10, 0, tzinfo=UTC))

    class _StaleOnceProvider(FakeSandboxProvider):
        def __init__(self) -> None:
            super().__init__(clock=clock.now)
            self.fail_next_write_as_gone = False

        async def write_file_bytes(
            self, handle: SandboxHandle, path: str, content: bytes
        ) -> None:
            if self.fail_next_write_as_gone:
                self.fail_next_write_as_gone = False
                self.live_sandboxes.pop(handle.external_sandbox_id, None)
                raise SandboxGoneError()
            await super().write_file_bytes(handle, path, content)

    provider = _StaleOnceProvider()
    service = SandboxService(
        session_factory=session_factory,
        provider=provider,
        settings=SandboxSettings(enabled=True),
        worker_id="worker-gone",
        now_fn=clock.now,
    )

    try:
        first = await service.write_file(
            user_id=user_id, conversation_id=conv_id, path="a.txt", content="v1"
        )
        assert first.sandbox_reset is False
        first_id = next(iter(provider.live_sandboxes.keys()))

        # Simulate connect() returning a cached handle whose remote container died.
        provider.fail_next_write_as_gone = True
        second = await service.write_file(
            user_id=user_id, conversation_id=conv_id, path="b.txt", content="v2"
        )
        assert second.sandbox_reset is True
        second_id = next(iter(provider.live_sandboxes.keys()))
        assert second_id != first_id

        async with session_scope(session_factory) as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT sandbox_status FROM sandboxes "
                        "WHERE conversation_id = :cid ORDER BY id ASC"
                    ),
                    {"cid": conv_id},
                )
            ).scalars().all()
            assert rows == [SandboxStatus.DESTROYED.value, SandboxStatus.ACTIVE.value]
    finally:
        await service.aclose()
