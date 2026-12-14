"""Application-level FileService coordinating direct S3 uploads, sandbox artifacts, streaming, and Reaper."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Literal

from backend.app.agent import AgentStatus, TurnStatus
from backend.app.common.config import StorageSettings
from backend.app.common.errors import AppError
from backend.app.db import (
    AsyncSessionFactory,
    ConversationRepository,
    CreateArtifactFile,
    CreateUploadingFile,
    FileBindingStatus,
    FileCursor,
    FileKind,
    FileRecord,
    FileRepository,
    TurnRepository,
    UserRepository,
    read_only_scope,
    session_scope,
)
from backend.app.services.errors import (
    conversation_busy,
    conversation_not_found,
    current_user_unavailable,
    file_not_found,
    file_quota_exceeded,
    file_too_large,
    file_upload_expired,
    file_upload_incomplete,
    invalid_file_range,
    storage_unavailable,
    turn_not_found,
)
from backend.app.storage import (
    CompletedUploadPart,
    ObjectStorageProvider,
    ObjectStream,
    StorageError,
    StorageErrorCode,
    build_content_disposition,
    build_object_key,
    build_public_url,
    compute_multipart_plan,
    content_security_policy_for_mime,
    detect_mime_type,
    sanitize_display_filename,
)
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from backend.app.sandbox.service import SandboxService

_LOGGER = logging.getLogger(__name__)
_MAX_INITIAL_PRESIGNED_PARTS = 100
_MAX_PRESIGN_PARTS_BATCH = 100
_REAP_BATCH_SIZE = 50
_CLEANUP_SHUTDOWN_TIMEOUT_SECONDS = 5.0
_HEAD_SNIFF_BYTES = 8_192
_SINGLE_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


class _FileServiceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PresignedPartItem(_FileServiceModel):
    part_number: int = Field(ge=1)
    upload_url: str = Field(min_length=1)


class UploadInitSingleResult(_FileServiceModel):
    file_id: int = Field(gt=0)
    mode: Literal["single"] = "single"
    upload_url: str = Field(min_length=1)
    headers: dict[str, str]
    expires_at: datetime


class UploadInitMultipartResult(_FileServiceModel):
    file_id: int = Field(gt=0)
    mode: Literal["multipart"] = "multipart"
    part_size: int = Field(gt=0)
    part_count: int = Field(gt=0)
    parts: tuple[PresignedPartItem, ...]
    expires_at: datetime


class UploadPartsResult(_FileServiceModel):
    file_id: int = Field(gt=0)
    parts: tuple[PresignedPartItem, ...]
    expires_at: datetime


class PersistSandboxFileOutcome(_FileServiceModel):
    file: FileRecord
    sandbox_reset: bool


class FilePage(_FileServiceModel):
    items: tuple[FileRecord, ...]
    next_cursor: FileCursor | None


class FileReapSummary(_FileServiceModel):
    expired_uploading: int = 0
    expired_staging: int = 0
    objects_cleaned: int = 0


@dataclass(slots=True)
class FileContentStream:
    file: FileRecord
    stream: ObjectStream
    status_code: int
    byte_range: tuple[int, int] | None
    content_disposition: str
    csp_header: str


def _parse_single_byte_range(
    range_header: str,
    *,
    total_size: int,
) -> tuple[int, int]:
    """Parse RFC 9110 single byte-range header against total_size."""
    cleaned = range_header.strip()
    match = _SINGLE_RANGE_RE.fullmatch(cleaned)
    if match is None or total_size <= 0:
        raise invalid_file_range(total_size)
    raw_start, raw_end = match.group(1), match.group(2)
    if not raw_start and not raw_end:
        raise invalid_file_range(total_size)
    if not raw_start:
        suffix_len = int(raw_end)
        if suffix_len <= 0:
            raise invalid_file_range(total_size)
        start = max(0, total_size - suffix_len)
        end = total_size - 1
        return start, end
    start = int(raw_start)
    if start >= total_size:
        raise invalid_file_range(total_size)
    if not raw_end:
        return start, total_size - 1
    end = int(raw_end)
    if end < start:
        raise invalid_file_range(total_size)
    return start, min(end, total_size - 1)


class FileService:
    """Coordinate direct S3 uploads, sandbox artifact persistence, streaming, and Reaper cleanup."""

    def __init__(
        self,
        *,
        session_factory: AsyncSessionFactory,
        storage: ObjectStorageProvider,
        settings: StorageSettings,
        sandbox_service: SandboxService | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._settings = settings
        self._sandbox_service = sandbox_service
        self._now = now_fn or (lambda: datetime.now(UTC))
        self._cleanup_tasks: set[asyncio.Task[int]] = set()
        self._closed = False

    @property
    def settings(self) -> StorageSettings:
        return self._settings

    @property
    def storage(self) -> ObjectStorageProvider:
        return self._storage

    async def init_upload(
        self,
        *,
        user_id: int,
        filename: str | None,
        size_bytes: int,
        content_type: str | None,
    ) -> UploadInitSingleResult | UploadInitMultipartResult:
        if size_bytes < 0 or size_bytes > self._settings.max_upload_bytes:
            raise file_too_large(self._settings.max_upload_bytes)

        clean_filename = sanitize_display_filename(filename)
        initial_mime = detect_mime_type(
            filename=clean_filename,
            head_bytes=b"",
            declared_content_type=content_type,
        )
        now = self._now()

        # Pre-check quota before creating any remote multipart upload.
        async with read_only_scope(self._session_factory) as session:
            if await UserRepository(session).get_normal_by_id(user_id) is None:
                raise current_user_unavailable()
            pending = await FileRepository(session).count_active_pending_for_user(user_id)
            if pending >= self._settings.max_staging_per_user:
                raise file_quota_exceeded()

        object_key = build_object_key(
            key_prefix=self._settings.key_prefix,
            filename=clean_filename,
            now=now,
        )
        public_url = build_public_url(
            public_base_url=str(self._settings.public_base_url),
            object_key=object_key,
        )
        is_multipart = size_bytes > self._settings.multipart_threshold_bytes
        multipart_upload_id: str | None = None
        part_size = 0
        part_count = 0

        if is_multipart:
            part_size, part_count = compute_multipart_plan(
                size_bytes=size_bytes,
                default_part_size=self._settings.multipart_part_size_bytes,
            )
            try:
                multipart_upload_id = await self._storage.create_multipart_upload(
                    object_key,
                    content_type=initial_mime,
                )
            except StorageError as exc:
                raise storage_unavailable() from exc

        uploading_expires_at = now + timedelta(seconds=self._settings.upload_ttl_seconds)
        try:
            async with session_scope(self._session_factory) as session:
                if await UserRepository(session).lock_normal_by_id(user_id) is None:
                    raise current_user_unavailable()
                repo = FileRepository(session)
                if await repo.count_active_pending_for_user(user_id) >= self._settings.max_staging_per_user:
                    raise file_quota_exceeded()
                record = await repo.create_uploading(
                    user_id=user_id,
                    data=CreateUploadingFile(
                        filename=clean_filename,
                        mime_type=initial_mime,
                        size_bytes=size_bytes,
                        multipart_upload_id=multipart_upload_id,
                        storage_provider=self._storage.provider_name,
                        storage_bucket=self._settings.bucket,
                        object_key=object_key,
                        public_url=public_url,
                        uploading_expires_at=uploading_expires_at,
                    ),
                )
        except Exception:
            if multipart_upload_id is not None:
                with contextlib.suppress(Exception):
                    await self._storage.abort_multipart_upload(
                        object_key,
                        upload_id=multipart_upload_id,
                    )
            raise

        expires_at = now + timedelta(seconds=self._settings.presign_ttl_seconds)
        if not is_multipart:
            try:
                target = await self._storage.presign_put_object(
                    object_key,
                    content_type=initial_mime,
                    expires_in=self._settings.presign_ttl_seconds,
                )
            except StorageError as exc:
                raise storage_unavailable() from exc
            return UploadInitSingleResult(
                file_id=record.id,
                upload_url=target.url,
                headers=target.headers,
                expires_at=expires_at,
            )

        assert multipart_upload_id is not None
        initial_count = min(part_count, _MAX_INITIAL_PRESIGNED_PARTS)
        parts: list[PresignedPartItem] = []
        try:
            for part_no in range(1, initial_count + 1):
                url = await self._storage.presign_upload_part(
                    object_key,
                    upload_id=multipart_upload_id,
                    part_number=part_no,
                    expires_in=self._settings.presign_ttl_seconds,
                )
                parts.append(PresignedPartItem(part_number=part_no, upload_url=url))
        except StorageError as exc:
            raise storage_unavailable() from exc
        return UploadInitMultipartResult(
            file_id=record.id,
            part_size=part_size,
            part_count=part_count,
            parts=tuple(parts),
            expires_at=expires_at,
        )

    async def presign_upload_parts(
        self,
        *,
        user_id: int,
        file_id: int,
        part_numbers: Sequence[int],
    ) -> UploadPartsResult:
        unique_parts = tuple(dict.fromkeys(part_numbers))
        if not unique_parts or len(unique_parts) > _MAX_PRESIGN_PARTS_BATCH:
            raise AppError(
                code="invalid_upload_parts",
                message=f"Between 1 and {_MAX_PRESIGN_PARTS_BATCH} part numbers must be requested.",
                http_status=HTTPStatus.UNPROCESSABLE_ENTITY,
            )
        now = self._now()
        async with read_only_scope(self._session_factory) as session:
            record = await FileRepository(session).get_normal_for_user(user_id, file_id)
        if (
            record is None
            or record.binding_status is not FileBindingStatus.UPLOADING
            or record.multipart_upload_id is None
        ):
            raise file_not_found()
        if record.uploading_expires_at is not None and record.uploading_expires_at <= now:
            raise file_upload_expired()

        _, max_parts = compute_multipart_plan(
            size_bytes=record.size_bytes,
            default_part_size=self._settings.multipart_part_size_bytes,
        )
        if any(p < 1 or p > max_parts for p in unique_parts):
            raise AppError(
                code="invalid_upload_parts",
                message=f"Part numbers must be between 1 and {max_parts}.",
                http_status=HTTPStatus.UNPROCESSABLE_ENTITY,
            )

        items: list[PresignedPartItem] = []
        try:
            for part_no in unique_parts:
                url = await self._storage.presign_upload_part(
                    record.object_key,
                    upload_id=record.multipart_upload_id,
                    part_number=part_no,
                    expires_in=self._settings.presign_ttl_seconds,
                )
                items.append(PresignedPartItem(part_number=part_no, upload_url=url))
        except StorageError as exc:
            if exc.code is StorageErrorCode.UPLOAD_NOT_FOUND:
                raise file_upload_expired() from exc
            raise storage_unavailable() from exc
        return UploadPartsResult(
            file_id=record.id,
            parts=tuple(items),
            expires_at=now + timedelta(seconds=self._settings.presign_ttl_seconds),
        )

    async def complete_upload(
        self,
        *,
        user_id: int,
        file_id: int,
        parts: Sequence[CompletedUploadPart] | None = None,
    ) -> FileRecord:
        now = self._now()
        async with read_only_scope(self._session_factory) as session:
            record = await FileRepository(session).get_normal_for_user(user_id, file_id)
        if record is None or record.kind is not FileKind.UPLOAD:
            raise file_not_found()
        if record.binding_status is FileBindingStatus.STAGING:
            return record
        if record.binding_status is not FileBindingStatus.UPLOADING:
            raise file_not_found()
        if record.uploading_expires_at is not None and record.uploading_expires_at <= now:
            raise file_upload_expired()

        if record.multipart_upload_id is not None:
            if not parts:
                raise file_upload_incomplete()
            _, expected_count = compute_multipart_plan(
                size_bytes=record.size_bytes,
                default_part_size=self._settings.multipart_part_size_bytes,
            )
            part_nums = sorted(p.part_number for p in parts)
            if len(part_nums) != len(set(part_nums)) or part_nums != list(
                range(1, expected_count + 1)
            ):
                raise file_upload_incomplete()
            try:
                head = await self._storage.complete_multipart_upload(
                    record.object_key,
                    upload_id=record.multipart_upload_id,
                    parts=parts,
                )
            except StorageError as exc:
                if exc.code is StorageErrorCode.UPLOAD_NOT_FOUND:
                    # Idempotent recovery: S3 may have completed the merge before a transient
                    # failure prevented our DB transition on an earlier attempt.
                    try:
                        existing_head = await self._storage.head_object(record.object_key)
                    except StorageError as head_exc:
                        raise storage_unavailable() from head_exc
                    if existing_head is None:
                        raise file_upload_incomplete() from exc
                    head = existing_head
                elif exc.code is StorageErrorCode.INVALID_MULTIPART:
                    raise file_upload_incomplete() from exc
                else:
                    raise storage_unavailable() from exc
        else:
            try:
                fetched_head = await self._storage.head_object(record.object_key)
            except StorageError as exc:
                raise storage_unavailable() from exc
            if fetched_head is None:
                raise file_upload_incomplete()
            head = fetched_head

        # Authoritative size check (defeats malicious client tampering on presigned PUT)
        if head.size_bytes > self._settings.max_upload_bytes:
            deleted_remote = False
            try:
                await self._storage.delete_object(record.object_key)
                deleted_remote = True
            except Exception as exc:
                _LOGGER.warning(
                    "Failed to delete oversized object for file_id=%s (%s)",
                    file_id,
                    type(exc).__name__,
                )
            async with session_scope(self._session_factory) as session:
                await FileRepository(session).soft_delete_by_id(
                    user_id=user_id,
                    file_id=file_id,
                    now=now,
                    object_deleted_at=now if deleted_remote else None,
                )
            raise file_too_large(self._settings.max_upload_bytes)

        # Read only first 8 KiB for authoritative magic-byte MIME sniffing (zero full-file RAM)
        try:
            head_bytes = (
                await self._storage.read_object_head(
                    record.object_key, max_bytes=_HEAD_SNIFF_BYTES
                )
                if head.size_bytes > 0
                else b""
            )
        except StorageError as exc:
            if exc.code is StorageErrorCode.OBJECT_NOT_FOUND:
                raise file_upload_incomplete() from exc
            raise storage_unavailable() from exc

        sniffed_mime = detect_mime_type(
            filename=record.filename,
            head_bytes=head_bytes,
            declared_content_type=record.mime_type,
        )
        staging_expires_at = now + timedelta(seconds=self._settings.staging_ttl_seconds)

        existing_after_miss: FileRecord | None = None
        async with session_scope(self._session_factory) as session:
            updated = await FileRepository(session).mark_upload_staging(
                user_id=user_id,
                file_id=file_id,
                size_bytes=head.size_bytes,
                etag=head.etag,
                mime_type=sniffed_mime,
                staging_expires_at=staging_expires_at,
                now=now,
            )
            if updated is None:
                existing_after_miss = await FileRepository(session).get_normal_for_user(
                    user_id, file_id
                )
                if existing_after_miss is not None and existing_after_miss.binding_status in {
                    FileBindingStatus.STAGING,
                    FileBindingStatus.BOUND,
                }:
                    return existing_after_miss
        if updated is None:
            if existing_after_miss is None:
                with contextlib.suppress(Exception):
                    await self._storage.delete_object(record.object_key)
            raise file_not_found()
        return updated

    async def persist_from_sandbox(
        self,
        *,
        user_id: int,
        conversation_id: int,
        turn_id: int,
        tool_call_id: str,
        path: str,
        filename: str | None = None,
    ) -> PersistSandboxFileOutcome:
        if self._sandbox_service is None:
            raise AppError(
                code="sandbox_unavailable",
                message="Sandbox service is not available.",
                http_status=HTTPStatus.SERVICE_UNAVAILABLE,
            )

        async with read_only_scope(self._session_factory) as session:
            count = await FileRepository(session).count_active_for_conversation(
                user_id, conversation_id
            )
            if count >= self._settings.max_files_per_conversation:
                raise file_quota_exceeded()

        read_outcome = await self._sandbox_service.read_file_bytes(
            user_id=user_id,
            conversation_id=conversation_id,
            path=path,
            max_bytes=self._settings.max_persist_bytes,
        )
        raw_bytes = read_outcome.data
        if len(raw_bytes) > self._settings.max_persist_bytes:
            raise file_too_large(self._settings.max_persist_bytes)

        raw_name = filename if filename and filename.strip() else PurePosixPath(read_outcome.path).name
        clean_filename = sanitize_display_filename(raw_name)
        mime_type = detect_mime_type(
            filename=clean_filename,
            head_bytes=raw_bytes[:_HEAD_SNIFF_BYTES],
        )
        sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
        now = self._now()
        object_key = build_object_key(
            key_prefix=self._settings.key_prefix,
            filename=clean_filename,
            now=now,
        )
        public_url = build_public_url(
            public_base_url=str(self._settings.public_base_url),
            object_key=object_key,
        )

        try:
            head = await self._storage.put_object(
                object_key,
                raw_bytes,
                content_type=mime_type,
            )
        except StorageError as exc:
            raise storage_unavailable() from exc

        try:
            async with session_scope(self._session_factory) as session:
                user = await UserRepository(session).lock_normal_by_id(user_id)
                if user is None:
                    raise current_user_unavailable()
                conversation = await ConversationRepository(session).lock_normal_for_user(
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
                if turn is None or turn.turn_status is not TurnStatus.RUNNING:
                    raise turn_not_found()
                repo = FileRepository(session)
                if (
                    await repo.count_active_for_conversation(user_id, conversation_id)
                    >= self._settings.max_files_per_conversation
                ):
                    raise file_quota_exceeded()
                created = await repo.create_artifact(
                    user_id=user_id,
                    data=CreateArtifactFile(
                        conversation_id=conversation_id,
                        turn_id=turn_id,
                        message_id=None,
                        tool_call_id=tool_call_id,
                        filename=clean_filename,
                        source_path=read_outcome.path,
                        mime_type=mime_type,
                        size_bytes=len(raw_bytes),
                        etag=head.etag,
                        sha256=sha256_hex,
                        storage_provider=self._storage.provider_name,
                        storage_bucket=self._settings.bucket,
                        object_key=object_key,
                        public_url=public_url,
                    ),
                )
        except Exception:
            with contextlib.suppress(Exception):
                await self._storage.delete_object(object_key)
            raise

        return PersistSandboxFileOutcome(
            file=created,
            sandbox_reset=read_outcome.sandbox_reset,
        )

    async def backfill_artifact_message_id(
        self,
        *,
        user_id: int,
        conversation_id: int,
        turn_id: int,
        file_ids: Sequence[int],
        message_id: int,
    ) -> tuple[FileRecord, ...]:
        if not file_ids:
            return ()
        async with session_scope(self._session_factory) as session:
            return await FileRepository(session).attach_message_id_to_artifacts(
                user_id=user_id,
                conversation_id=conversation_id,
                turn_id=turn_id,
                file_ids=file_ids,
                message_id=message_id,
                now=self._now(),
            )

    async def list_active_uploads_for_messages(
        self,
        *,
        user_id: int,
        conversation_id: int,
        message_ids: Sequence[int],
    ) -> dict[int, tuple[FileRecord, ...]]:
        if not message_ids:
            return {}
        async with read_only_scope(self._session_factory) as session:
            records = await FileRepository(session).list_active_uploads_for_messages(
                user_id=user_id,
                conversation_id=conversation_id,
                message_ids=message_ids,
            )
        grouped: dict[int, list[FileRecord]] = {}
        for record in records:
            if record.message_id is not None:
                grouped.setdefault(record.message_id, []).append(record)
        return {msg_id: tuple(items) for msg_id, items in grouped.items()}

    async def get_file(self, *, user_id: int, file_id: int) -> FileRecord:
        async with read_only_scope(self._session_factory) as session:
            record = await FileRepository(session).get_normal_for_user(user_id, file_id)
        if record is None or record.binding_status is FileBindingStatus.UPLOADING:
            raise file_not_found()
        return record

    async def list_conversation_files(
        self,
        *,
        user_id: int,
        conversation_id: int,
        kind: FileKind | None,
        cursor: FileCursor | None,
        limit: int = 50,
    ) -> FilePage:
        if limit < 1 or limit > 100:
            raise AppError(
                code="invalid_page_size",
                message="Page size must be between 1 and 100.",
                http_status=HTTPStatus.UNPROCESSABLE_ENTITY,
            )
        async with read_only_scope(self._session_factory, repeatable_read=True) as session:
            conv = await ConversationRepository(session).get_normal_for_user(
                user_id, conversation_id
            )
            if conv is None:
                raise conversation_not_found()
            rows = await FileRepository(session).list_for_conversation(
                user_id=user_id,
                conversation_id=conversation_id,
                kind=kind,
                cursor=cursor,
                limit=limit + 1,
            )
        has_more = len(rows) > limit
        items = rows[:limit]
        next_cursor = FileCursor(id=items[-1].id) if has_more and items else None
        return FilePage(items=items, next_cursor=next_cursor)

    async def open_content_stream(
        self,
        *,
        user_id: int,
        file_id: int,
        disposition: Literal["inline", "attachment"],
        range_header: str | None,
    ) -> FileContentStream:
        record = await self.get_file(user_id=user_id, file_id=file_id)
        parsed_range: tuple[int, int] | None = None
        status_code = HTTPStatus.OK.value
        if range_header is not None and range_header.strip():
            parsed_range = _parse_single_byte_range(
                range_header,
                total_size=record.size_bytes,
            )
            status_code = HTTPStatus.PARTIAL_CONTENT.value
        try:
            stream = await self._storage.open_object_stream(
                record.object_key,
                byte_range=parsed_range,
            )
        except StorageError as exc:
            if exc.code is StorageErrorCode.OBJECT_NOT_FOUND:
                raise file_not_found() from exc
            if exc.code is StorageErrorCode.INVALID_RANGE:
                raise invalid_file_range(record.size_bytes) from exc
            raise storage_unavailable() from exc

        return FileContentStream(
            file=record,
            stream=stream,
            status_code=status_code,
            byte_range=parsed_range,
            content_disposition=build_content_disposition(
                filename=record.filename,
                disposition=disposition,
            ),
            csp_header=content_security_policy_for_mime(record.mime_type),
        )

    async def delete_file(self, *, user_id: int, file_id: int) -> None:
        now = self._now()
        async with session_scope(self._session_factory) as session:
            if await UserRepository(session).lock_normal_by_id(user_id) is None:
                raise current_user_unavailable()
            repo = FileRepository(session)
            target = await repo.get_normal_for_user(user_id, file_id)
            if target is None:
                raise file_not_found()
            if (
                target.binding_status is FileBindingStatus.BOUND
                and target.conversation_id is not None
            ):
                conv = await ConversationRepository(session).lock_normal_for_user(
                    user_id,
                    target.conversation_id,
                )
                if conv is None:
                    raise file_not_found()
                if conv.agent_status is AgentStatus.RUNNING:
                    raise conversation_busy()
            locked = await repo.lock_normal_for_user(user_id, file_id)
            if locked is None:
                raise file_not_found()
            deleted = await repo.soft_delete_by_id(user_id=user_id, file_id=file_id, now=now)
            if deleted is None:
                raise file_not_found()

        self.schedule_object_deletions((deleted,))

    def schedule_object_deletions(self, records: Sequence[FileRecord]) -> None:
        if self._closed or not records:
            return
        task = asyncio.create_task(
            self._delete_remote_objects(tuple(records)),
            name=f"file-cleanup-{records[0].id}",
        )
        self._cleanup_tasks.add(task)
        task.add_done_callback(self._on_cleanup_done)

    def _on_cleanup_done(self, task: asyncio.Task[int]) -> None:
        self._cleanup_tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            _LOGGER.warning("Background file object cleanup failed (%s)", type(exc).__name__)

    async def _delete_remote_objects(self, records: Sequence[FileRecord]) -> int:
        cleaned_ids: list[int] = []
        failed_ids: list[int] = []
        for record in records:
            try:
                if record.multipart_upload_id is not None:
                    await self._storage.abort_multipart_upload(
                        record.object_key,
                        upload_id=record.multipart_upload_id,
                    )
                await self._storage.delete_object(record.object_key)
                cleaned_ids.append(record.id)
            except Exception as exc:
                failed_ids.append(record.id)
                _LOGGER.warning(
                    "Deferred file object deletion failed for file_id=%s (%s)",
                    record.id,
                    type(exc).__name__,
                )
        if not cleaned_ids and not failed_ids:
            return 0
        now = self._now()
        async with session_scope(self._session_factory) as session:
            repo = FileRepository(session)
            marked = (
                await repo.mark_objects_deleted(file_ids=cleaned_ids, deleted_at=now)
                if cleaned_ids
                else 0
            )
            if failed_ids:
                await repo.bump_pending_object_deletions(file_ids=failed_ids, bumped_at=now)
            return marked

    async def reap_once(self) -> FileReapSummary:
        now = self._now()
        async with session_scope(self._session_factory) as session:
            repo = FileRepository(session)
            expired_up = await repo.expire_uploading_batch(now=now, limit=_REAP_BATCH_SIZE)
            expired_st = await repo.expire_staging_batch(now=now, limit=_REAP_BATCH_SIZE)
        async with read_only_scope(self._session_factory) as session:
            pending = await FileRepository(session).list_pending_object_deletions(
                limit=_REAP_BATCH_SIZE
            )
        cleaned = await self._delete_remote_objects(pending) if pending else 0
        return FileReapSummary(
            expired_uploading=len(expired_up),
            expired_staging=len(expired_st),
            objects_cleaned=cleaned,
        )

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        pending = tuple(self._cleanup_tasks)
        if pending:
            try:
                async with asyncio.timeout(_CLEANUP_SHUTDOWN_TIMEOUT_SECONDS):
                    await asyncio.gather(*pending, return_exceptions=True)
            except TimeoutError:
                for task in pending:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
        await self._storage.aclose()
