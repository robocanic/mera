"""Application-level SandboxService managing conversation-bound sandboxes safely."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from backend.app.common.config import SandboxSettings
from backend.app.db import (
    AsyncSessionFactory,
    ConversationRepository,
    CreateSandboxSlot,
    SandboxRecord,
    SandboxRepository,
    UserRepository,
    session_scope,
)
from backend.app.sandbox.contracts import (
    SandboxCreateSpec,
    SandboxError,
    SandboxErrorCode,
    SandboxExecRequest,
    SandboxExecResult,
    SandboxGlobRequest,
    SandboxGlobResult,
    SandboxGoneError,
    SandboxGrepRequest,
    SandboxGrepResult,
    SandboxHandle,
    SandboxModel,
    SandboxNetworkPolicy,
    SandboxProvider,
    SandboxReadSliceRequest,
    SandboxReadSliceResult,
    SandboxStatus,
)
from backend.app.sandbox.path_guard import resolve_workspace_path, to_workspace_relative

_LOGGER = logging.getLogger(__name__)
_RENEW_THROTTLE_SECONDS = 60
_CREATE_POLL_INTERVAL_SECONDS = 0.05
_CLEANUP_SHUTDOWN_TIMEOUT_SECONDS = 5.0
_DEFAULT_SANDBOX_ENV: dict[str, str] = {
    "PYTHONUNBUFFERED": "1",
    "TERM": "dumb",
    "CI": "true",
}


class ExecOutcome(SandboxModel):
    result: SandboxExecResult
    sandbox_reset: bool


class ReadFileOutcome(SandboxModel):
    result: SandboxReadSliceResult
    sandbox_reset: bool


class ReadBytesOutcome(SandboxModel):
    path: str
    data: bytes
    sandbox_reset: bool


class WriteFileOutcome(SandboxModel):
    path: str
    bytes_written: int
    sandbox_reset: bool


class EditFileOutcome(SandboxModel):
    path: str
    replacements: int
    sandbox_reset: bool


class GlobOutcome(SandboxModel):
    result: SandboxGlobResult
    sandbox_reset: bool


class GrepOutcome(SandboxModel):
    result: SandboxGrepResult
    sandbox_reset: bool


class _AcquiredSandbox(SandboxModel):
    record: SandboxRecord
    handle: SandboxHandle
    sandbox_reset: bool


class SandboxService:
    """Coordinate conversation-isolated sandboxes without holding DB locks over network I/O."""

    def __init__(
        self,
        *,
        session_factory: AsyncSessionFactory,
        provider: SandboxProvider,
        settings: SandboxSettings,
        worker_id: str,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._provider = provider
        self._settings = settings
        self._worker_id = worker_id
        self._now = now_fn or (lambda: datetime.now(UTC))
        self._cleanup_tasks: set[asyncio.Task[None]] = set()
        self._closed = False

    @property
    def settings(self) -> SandboxSettings:
        return self._settings

    async def exec_command(
        self,
        *,
        user_id: int,
        conversation_id: int,
        command: str,
        cwd: str | None = None,
        timeout_seconds: int | None = None,
    ) -> ExecOutcome:
        resolved_cwd = resolve_workspace_path(cwd, workspace_root=self._settings.workspace_root)
        effective_timeout = (
            self._settings.limits.exec_default_timeout_seconds
            if timeout_seconds is None
            else min(max(1, timeout_seconds), self._settings.limits.exec_max_timeout_seconds)
        )
        request = SandboxExecRequest(
            command=command,
            cwd=resolved_cwd,
            timeout_seconds=effective_timeout,
            max_output_bytes=self._settings.limits.exec_max_output_bytes,
        )
        result, sandbox_reset = await self._execute_in_sandbox(
            user_id=user_id,
            conversation_id=conversation_id,
            operation=lambda handle: self._provider.exec_command(handle, request),
        )
        return ExecOutcome(result=result, sandbox_reset=sandbox_reset)

    async def read_file(
        self,
        *,
        user_id: int,
        conversation_id: int,
        path: str,
        offset: int = 1,
        limit: int = 200,
    ) -> ReadFileOutcome:
        resolved_path = resolve_workspace_path(path, workspace_root=self._settings.workspace_root)
        clamped_limit = min(max(1, limit), self._settings.limits.read_max_lines)
        request = SandboxReadSliceRequest(
            path=resolved_path,
            workspace_root=self._settings.workspace_root,
            offset=max(1, offset),
            limit=clamped_limit,
            max_bytes=self._settings.limits.read_max_bytes,
        )
        result, sandbox_reset = await self._execute_in_sandbox(
            user_id=user_id,
            conversation_id=conversation_id,
            operation=lambda handle: self._provider.read_text_slice(handle, request),
        )
        return ReadFileOutcome(result=result, sandbox_reset=sandbox_reset)

    async def write_file(
        self,
        *,
        user_id: int,
        conversation_id: int,
        path: str,
        content: str,
    ) -> WriteFileOutcome:
        resolved_path = resolve_workspace_path(path, workspace_root=self._settings.workspace_root)
        encoded = content.encode("utf-8")
        if len(encoded) > self._settings.limits.write_max_bytes:
            raise SandboxError(SandboxErrorCode.FILE_TOO_LARGE)
        _, sandbox_reset = await self._execute_in_sandbox(
            user_id=user_id,
            conversation_id=conversation_id,
            operation=lambda handle: self._provider.write_file_bytes(handle, resolved_path, encoded),
        )
        return WriteFileOutcome(
            path=to_workspace_relative(
                resolved_path, workspace_root=self._settings.workspace_root
            ),
            bytes_written=len(encoded),
            sandbox_reset=sandbox_reset,
        )

    async def read_file_bytes(
        self,
        *,
        user_id: int,
        conversation_id: int,
        path: str,
        max_bytes: int,
    ) -> ReadBytesOutcome:
        resolved_path = resolve_workspace_path(path, workspace_root=self._settings.workspace_root)
        raw, sandbox_reset = await self._execute_in_sandbox(
            user_id=user_id,
            conversation_id=conversation_id,
            operation=lambda handle: self._provider.read_file_bytes(
                handle,
                resolved_path,
                max_bytes=max_bytes,
            ),
        )
        return ReadBytesOutcome(
            path=to_workspace_relative(
                resolved_path, workspace_root=self._settings.workspace_root
            ),
            data=raw,
            sandbox_reset=sandbox_reset,
        )

    async def edit_file(
        self,
        *,
        user_id: int,
        conversation_id: int,
        path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> EditFileOutcome:
        if old_string == new_string:
            raise SandboxError(SandboxErrorCode.EDIT_NO_CHANGE)
        resolved_path = resolve_workspace_path(path, workspace_root=self._settings.workspace_root)

        async def _apply_edit(handle: SandboxHandle) -> int:
            raw = await self._provider.read_file_bytes(
                handle,
                resolved_path,
                max_bytes=self._settings.limits.write_max_bytes,
            )
            if b"\x00" in raw:
                raise SandboxError(SandboxErrorCode.BINARY_FILE_NOT_SUPPORTED)
            try:
                original = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise SandboxError(SandboxErrorCode.BINARY_FILE_NOT_SUPPORTED) from exc

            occurrences = original.count(old_string)
            if occurrences == 0:
                raise SandboxError(SandboxErrorCode.EDIT_TARGET_NOT_FOUND)
            if occurrences > 1 and not replace_all:
                raise SandboxError(
                    SandboxErrorCode.EDIT_TARGET_AMBIGUOUS,
                    f"old_string matched {occurrences} locations in the file. "
                    "Provide more surrounding context or set replace_all=true.",
                )

            updated = (
                original.replace(old_string, new_string)
                if replace_all
                else original.replace(old_string, new_string, 1)
            )
            encoded = updated.encode("utf-8")
            if len(encoded) > self._settings.limits.write_max_bytes:
                raise SandboxError(SandboxErrorCode.FILE_TOO_LARGE)
            await self._provider.write_file_bytes(handle, resolved_path, encoded)
            return occurrences if replace_all else 1

        replacements, sandbox_reset = await self._execute_in_sandbox(
            user_id=user_id,
            conversation_id=conversation_id,
            operation=_apply_edit,
        )
        return EditFileOutcome(
            path=to_workspace_relative(
                resolved_path, workspace_root=self._settings.workspace_root
            ),
            replacements=replacements,
            sandbox_reset=sandbox_reset,
        )

    async def glob(
        self,
        *,
        user_id: int,
        conversation_id: int,
        pattern: str,
        path: str | None = None,
    ) -> GlobOutcome:
        if "\x00" in pattern or not pattern.strip():
            raise SandboxError(SandboxErrorCode.INVALID_PATTERN)
        base_path = resolve_workspace_path(path, workspace_root=self._settings.workspace_root)
        request = SandboxGlobRequest(
            pattern=pattern,
            base_path=base_path,
            workspace_root=self._settings.workspace_root,
            max_results=self._settings.limits.glob_max_results,
        )
        result, sandbox_reset = await self._execute_in_sandbox(
            user_id=user_id,
            conversation_id=conversation_id,
            operation=lambda handle: self._provider.glob_files(handle, request),
        )
        return GlobOutcome(result=result, sandbox_reset=sandbox_reset)

    async def grep(
        self,
        *,
        user_id: int,
        conversation_id: int,
        pattern: str,
        path: str | None = None,
        glob: str | None = None,
        case_sensitive: bool = True,
        max_results: int = 50,
    ) -> GrepOutcome:
        if "\x00" in pattern or not pattern:
            raise SandboxError(SandboxErrorCode.INVALID_PATTERN)
        if glob is not None and "\x00" in glob:
            raise SandboxError(SandboxErrorCode.INVALID_PATTERN)
        target_path = resolve_workspace_path(path, workspace_root=self._settings.workspace_root)
        clamped_max = min(max(1, max_results), self._settings.limits.grep_max_results)
        request = SandboxGrepRequest(
            pattern=pattern,
            target_path=target_path,
            workspace_root=self._settings.workspace_root,
            glob=glob,
            case_sensitive=case_sensitive,
            max_results=clamped_max,
        )
        result, sandbox_reset = await self._execute_in_sandbox(
            user_id=user_id,
            conversation_id=conversation_id,
            operation=lambda handle: self._provider.grep_files(handle, request),
        )
        return GrepOutcome(result=result, sandbox_reset=sandbox_reset)

    def schedule_destroy(
        self,
        *,
        external_sandbox_id: str,
    ) -> None:
        """Schedule a strongly-referenced background task to destroy one remote sandbox."""
        if self._closed:
            return
        task = asyncio.create_task(
            self._destroy_remote_best_effort(external_sandbox_id),
            name=f"sandbox-destroy-{external_sandbox_id[:32]}",
        )
        self._cleanup_tasks.add(task)
        task.add_done_callback(self._on_cleanup_done)

    async def reap_once(self, *, batch_size: int = 50) -> int:
        """Run one bounded pass reclaiming stale creating and expired active rows."""
        now = self._now()
        processed = 0

        # 1. Reap stale creating rows whose owner crashed or timed out (SKIP LOCKED batch).
        async with session_scope(self._session_factory) as session:
            stale_failed = await SandboxRepository(session).fail_stale_creating_batch(
                error_code="sandbox_create_timeout",
                now=now,
                limit=batch_size,
            )
            processed += len(stale_failed)

        # 2. Mark expired active rows destroyed in DB, then destroy remote containers outside tx.
        async with session_scope(self._session_factory) as session:
            expired_targets = await SandboxRepository(session).destroy_expired_active_batch(
                now=now,
                limit=batch_size,
            )

        for row in expired_targets:
            if row.external_sandbox_id is not None:
                await self._destroy_remote_best_effort(row.external_sandbox_id)
            processed += 1

        return processed

    async def aclose(self) -> None:
        """Drain background cleanup tasks and close local provider resources."""
        self._closed = True
        if self._cleanup_tasks:
            tasks = set(self._cleanup_tasks)
            done, pending = await asyncio.wait(
                tasks, timeout=_CLEANUP_SHUTDOWN_TIMEOUT_SECONDS
            )
            for task in done:
                if not task.cancelled():
                    _ = task.exception()
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            self._cleanup_tasks.clear()
        await self._provider.aclose()

    async def _acquire_sandbox(
        self,
        *,
        user_id: int,
        conversation_id: int,
    ) -> _AcquiredSandbox:
        reset_observed = False
        deadline = asyncio.get_running_loop().time() + self._settings.creating_timeout_seconds

        while True:
            now = self._now()
            slot_to_create: SandboxRecord | None = None
            active_record: SandboxRecord | None = None
            evicted_to_destroy: list[SandboxRecord] = []
            waiting_on_creating = False

            async with session_scope(self._session_factory) as session:
                repo = SandboxRepository(session)
                current = await repo.get_current_slot(
                    user_id=user_id, conversation_id=conversation_id
                )
                needs_write_path = False
                if current is None:
                    needs_write_path = True
                elif current.sandbox_status is SandboxStatus.ACTIVE:
                    if current.expires_at is not None and current.expires_at <= now:
                        needs_write_path = True
                    else:
                        active_record = current
                elif current.sandbox_status is SandboxStatus.CREATING:
                    if (
                        current.creating_expires_at is not None
                        and current.creating_expires_at <= now
                    ):
                        needs_write_path = True
                    else:
                        waiting_on_creating = True

                if needs_write_path:
                    # Strictly enforce User -> Sandbox lock order to prevent AB-BA deadlocks
                    # against ConversationService.delete (User -> Conversation -> Sandbox).
                    user = await UserRepository(session).lock_normal_by_id(user_id)
                    if user is None:
                        raise SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)
                    conversation = await ConversationRepository(session).get_normal_for_user(
                        user_id, conversation_id
                    )
                    if conversation is None:
                        raise SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)
                    recheck = await repo.get_current_slot(
                        user_id=user_id, conversation_id=conversation_id
                    )
                    if recheck is not None:
                        if recheck.sandbox_status is SandboxStatus.ACTIVE:
                            if recheck.expires_at is not None and recheck.expires_at <= now:
                                marked = await repo.mark_destroyed(recheck.id, now=now)
                                if marked is not None:
                                    evicted_to_destroy.append(marked)
                                reset_observed = True
                                recheck = None
                            else:
                                active_record = recheck
                        elif recheck.sandbox_status is SandboxStatus.CREATING:
                            if (
                                recheck.creating_expires_at is not None
                                and recheck.creating_expires_at <= now
                            ):
                                await repo.mark_failed(
                                    recheck.id,
                                    error_code="sandbox_create_timeout",
                                    now=now,
                                )
                                recheck = None
                            else:
                                waiting_on_creating = True

                    if recheck is None:
                        active_count = await repo.count_user_slots(user_id)
                        if active_count >= self._settings.max_active_sandboxes_per_user:
                            candidate = await repo.find_evictable_idle_for_user(
                                user_id, exclude_conversation_id=conversation_id
                            )
                            if candidate is None:
                                raise SandboxError(SandboxErrorCode.SANDBOX_QUOTA_EXCEEDED)
                            marked = await repo.mark_destroyed(candidate.id, now=now)
                            if marked is not None:
                                evicted_to_destroy.append(marked)

                        slot_to_create = await repo.try_create_slot(
                            user_id=user_id,
                            conversation_id=conversation_id,
                            data=CreateSandboxSlot(
                                provider=self._provider.provider_name,
                                image=self._settings.default_image,
                                workspace_root=self._settings.workspace_root,
                                lease_owner=self._worker_id,
                                creating_expires_at=now
                                + timedelta(seconds=self._settings.creating_timeout_seconds),
                            ),
                        )
                        if slot_to_create is None:
                            waiting_on_creating = True

            # Trigger post-commit async destroys for any expired or evicted sandboxes.
            for doomed in evicted_to_destroy:
                if doomed.external_sandbox_id is not None:
                    self.schedule_destroy(
                        external_sandbox_id=doomed.external_sandbox_id,
                    )

            if active_record is not None and active_record.external_sandbox_id is not None:
                handle = await self._provider.connect(
                    active_record.external_sandbox_id,
                    workspace_root=active_record.workspace_root,
                )
                if handle is not None:
                    return _AcquiredSandbox(
                        record=active_record,
                        handle=handle,
                        sandbox_reset=reset_observed,
                    )
                # Remote sandbox vanished; mark destroyed and loop to recreate.
                async with session_scope(self._session_factory) as session:
                    await SandboxRepository(session).mark_destroyed(
                        active_record.id, now=self._now()
                    )
                reset_observed = True
                continue

            if slot_to_create is not None:
                return await self._provision_slot(
                    slot=slot_to_create,
                    sandbox_reset=reset_observed,
                )

            if waiting_on_creating:
                if asyncio.get_running_loop().time() >= deadline:
                    raise SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)
                await asyncio.sleep(_CREATE_POLL_INTERVAL_SECONDS)
                continue

            raise SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)

    async def _provision_slot(
        self,
        *,
        slot: SandboxRecord,
        sandbox_reset: bool,
    ) -> _AcquiredSandbox:
        spec = SandboxCreateSpec(
            image=slot.image,
            workspace_root=slot.workspace_root,
            ttl_seconds=self._settings.idle_ttl_seconds,
            ready_timeout_seconds=self._settings.creating_timeout_seconds,
            cpu=self._settings.resources.cpu,
            memory=self._settings.resources.memory,
            network_policy=SandboxNetworkPolicy(
                egress_mode=self._settings.network.egress_mode.value,
                allowed_domains=tuple(sorted(self._settings.network.allowed_domains)),
            ),
            env={
                "HOME": slot.workspace_root,
                **_DEFAULT_SANDBOX_ENV,
            },
            metadata={
                "mera_user_id": str(slot.user_id),
                "mera_conversation_id": str(slot.conversation_id),
                "mera_sandbox_row_id": str(slot.id),
            },
        )
        created_handle: SandboxHandle | None = None
        try:
            created_handle = await self._provider.create(spec)
        except asyncio.CancelledError:
            await self._fail_slot_best_effort(slot.id, error_code="sandbox_create_cancelled")
            raise
        except SandboxError as exc:
            await self._fail_slot_best_effort(slot.id, error_code=exc.code.value)
            raise
        except Exception as exc:
            _LOGGER.warning(
                "Unexpected provider.create failure (exception_type=%s)",
                type(exc).__name__,
            )
            await self._fail_slot_best_effort(
                slot.id, error_code=SandboxErrorCode.SANDBOX_UNAVAILABLE.value
            )
            raise SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE) from exc

        now = self._now()
        expires_at = now + timedelta(seconds=self._settings.idle_ttl_seconds)
        try:
            async with session_scope(self._session_factory) as session:
                activated = await SandboxRepository(session).activate_slot(
                    slot.id,
                    external_sandbox_id=created_handle.external_sandbox_id,
                    expires_at=expires_at,
                    now=now,
                )
        except BaseException:
            self.schedule_destroy(
                external_sandbox_id=created_handle.external_sandbox_id,
            )
            await self._fail_slot_best_effort(
                slot.id, error_code=SandboxErrorCode.SANDBOX_UNAVAILABLE.value
            )
            raise

        if activated is None:
            # Slot was marked destroyed (e.g. conversation deleted) while create was in flight.
            self.schedule_destroy(
                external_sandbox_id=created_handle.external_sandbox_id,
            )
            raise SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)

        return _AcquiredSandbox(
            record=activated,
            handle=created_handle,
            sandbox_reset=sandbox_reset,
        )

    async def _execute_in_sandbox[T](
        self,
        *,
        user_id: int,
        conversation_id: int,
        operation: Callable[[SandboxHandle], Awaitable[T]],
    ) -> tuple[T, bool]:
        reset_observed = False
        for attempt in range(2):
            acquired = await self._acquire_sandbox(
                user_id=user_id,
                conversation_id=conversation_id,
            )
            if acquired.sandbox_reset:
                reset_observed = True
            try:
                result = await operation(acquired.handle)
            except SandboxGoneError:
                if attempt > 0:
                    raise
                # Cached remote handle vanished between acquire and execution; recreate once.
                async with session_scope(self._session_factory) as session:
                    await SandboxRepository(session).mark_destroyed(
                        acquired.record.id, now=self._now()
                    )
                reset_observed = True
                continue
            await self._maybe_renew_and_touch(acquired)
            return result, reset_observed
        raise SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)

    async def _maybe_renew_and_touch(self, acquired: _AcquiredSandbox) -> None:
        now = self._now()
        record = acquired.record
        should_renew = False
        if record.last_used_at is None or (
            (now - record.last_used_at).total_seconds() >= _RENEW_THROTTLE_SECONDS
        ):
            should_renew = True
        elif record.expires_at is not None and (
            (record.expires_at - now).total_seconds() <= self._settings.idle_ttl_seconds / 2
        ):
            should_renew = True

        if not should_renew:
            # Within the 60s throttle window: skip both remote renew and DB write.
            return

        new_expires_at: datetime | None = None
        try:
            new_expires_at = await self._provider.renew(
                acquired.handle, self._settings.idle_ttl_seconds
            )
        except Exception as exc:
            _LOGGER.warning(
                "Sandbox TTL renew failed (sandbox_row_id=%s, exception_type=%s)",
                record.id,
                type(exc).__name__,
            )

        try:
            async with session_scope(self._session_factory) as session:
                repo = SandboxRepository(session)
                if new_expires_at is not None:
                    await repo.touch_and_renew(
                        record.id,
                        expires_at=new_expires_at,
                        last_used_at=now,
                    )
                else:
                    await repo.touch_last_used(record.id, last_used_at=now)
        except Exception as exc:
            _LOGGER.warning(
                "Sandbox DB touch/renew failed after operation (sandbox_row_id=%s, exception_type=%s)",
                record.id,
                type(exc).__name__,
            )

    async def _fail_slot_best_effort(self, sandbox_id: int, *, error_code: str) -> None:
        with contextlib.suppress(Exception):
            async with asyncio.timeout(5.0):
                async with session_scope(self._session_factory) as session:
                    await SandboxRepository(session).mark_failed(
                        sandbox_id,
                        error_code=error_code,
                        now=self._now(),
                    )

    async def _destroy_remote_best_effort(self, external_sandbox_id: str) -> None:
        try:
            await self._provider.destroy(external_sandbox_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _LOGGER.warning(
                "Remote sandbox destroy failed; OpenSandbox TTL will reclaim it "
                "(exception_type=%s)",
                type(exc).__name__,
            )

    def _on_cleanup_done(self, task: asyncio.Task[None]) -> None:
        self._cleanup_tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            _LOGGER.warning(
                "Sandbox cleanup task failed (exception_type=%s)",
                type(exc).__name__,
            )
