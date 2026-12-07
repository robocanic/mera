"""Repository for PostgreSQL files metadata, binding, hydration, and Reaper cleanup."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from backend.app.db.base import RecordStatus
from backend.app.db.entities import (
    CreateArtifactFile,
    CreateUploadingFile,
    FileCursor,
    FileRecord,
)
from backend.app.db.models.file import File, FileBindingStatus, FileKind
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession


def _to_file_record(row: File) -> FileRecord:
    return FileRecord(
        id=row.id,
        user_id=row.user_id,
        conversation_id=row.conversation_id,
        turn_id=row.turn_id,
        message_id=row.message_id,
        tool_call_id=row.tool_call_id,
        kind=row.kind,
        binding_status=row.binding_status,
        filename=row.filename,
        source_path=row.source_path,
        mime_type=row.mime_type,
        size_bytes=row.size_bytes,
        etag=row.etag,
        sha256=row.sha256,
        multipart_upload_id=row.multipart_upload_id,
        storage_provider=row.storage_provider,
        storage_bucket=row.storage_bucket,
        object_key=row.object_key,
        public_url=row.public_url,
        uploading_expires_at=row.uploading_expires_at,
        staging_expires_at=row.staging_expires_at,
        object_deleted_at=row.object_deleted_at,
        status=row.status,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class FileRepository:
    """Tenant-isolated data access for files table."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def count_active_pending_for_user(self, user_id: int) -> int:
        stmt = select(func.count(File.id)).where(
            File.user_id == user_id,
            File.status == RecordStatus.NORMAL,
            File.binding_status.in_((FileBindingStatus.UPLOADING, FileBindingStatus.STAGING)),
        )
        return int((await self._session.execute(stmt)).scalar_one())

    async def count_active_for_conversation(self, user_id: int, conversation_id: int) -> int:
        stmt = select(func.count(File.id)).where(
            File.user_id == user_id,
            File.conversation_id == conversation_id,
            File.status == RecordStatus.NORMAL,
            File.binding_status == FileBindingStatus.BOUND,
        )
        return int((await self._session.execute(stmt)).scalar_one())

    async def create_uploading(
        self,
        *,
        user_id: int,
        data: CreateUploadingFile,
    ) -> FileRecord:
        row = File(
            user_id=user_id,
            kind=FileKind.UPLOAD,
            binding_status=FileBindingStatus.UPLOADING,
            filename=data.filename,
            mime_type=data.mime_type,
            size_bytes=data.size_bytes,
            multipart_upload_id=data.multipart_upload_id,
            storage_provider=data.storage_provider,
            storage_bucket=data.storage_bucket,
            object_key=data.object_key,
            public_url=data.public_url,
            uploading_expires_at=data.uploading_expires_at,
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return _to_file_record(row)

    async def mark_upload_staging(
        self,
        *,
        user_id: int,
        file_id: int,
        size_bytes: int,
        etag: str,
        mime_type: str,
        staging_expires_at: datetime,
        now: datetime,
    ) -> FileRecord | None:
        stmt = (
            update(File)
            .where(
                File.id == file_id,
                File.user_id == user_id,
                File.status == RecordStatus.NORMAL,
                File.kind == FileKind.UPLOAD,
                File.binding_status == FileBindingStatus.UPLOADING,
            )
            .values(
                binding_status=FileBindingStatus.STAGING,
                size_bytes=size_bytes,
                etag=etag,
                mime_type=mime_type,
                multipart_upload_id=None,
                uploading_expires_at=None,
                staging_expires_at=staging_expires_at,
                updated_at=now,
            )
            .returning(File)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_file_record(row) if row is not None else None

    async def create_artifact(
        self,
        *,
        user_id: int,
        data: CreateArtifactFile,
    ) -> FileRecord:
        row = File(
            user_id=user_id,
            conversation_id=data.conversation_id,
            turn_id=data.turn_id,
            message_id=data.message_id,
            tool_call_id=data.tool_call_id,
            kind=FileKind.ARTIFACT,
            binding_status=FileBindingStatus.BOUND,
            filename=data.filename,
            source_path=data.source_path,
            mime_type=data.mime_type,
            size_bytes=data.size_bytes,
            etag=data.etag,
            sha256=data.sha256,
            storage_provider=data.storage_provider,
            storage_bucket=data.storage_bucket,
            object_key=data.object_key,
            public_url=data.public_url,
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return _to_file_record(row)

    async def attach_message_id_to_artifacts(
        self,
        *,
        user_id: int,
        conversation_id: int,
        turn_id: int,
        file_ids: Sequence[int],
        message_id: int,
        now: datetime,
    ) -> tuple[FileRecord, ...]:
        if not file_ids:
            return ()
        stmt = (
            update(File)
            .where(
                File.id.in_(tuple(file_ids)),
                File.user_id == user_id,
                File.conversation_id == conversation_id,
                File.turn_id == turn_id,
                File.kind == FileKind.ARTIFACT,
                File.status == RecordStatus.NORMAL,
            )
            .values(message_id=message_id, updated_at=now)
            .returning(File)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        by_id = {row.id: _to_file_record(row) for row in rows}
        return tuple(by_id[fid] for fid in file_ids if fid in by_id)

    async def lock_staging_uploads_for_user(
        self,
        *,
        user_id: int,
        file_ids: Sequence[int],
    ) -> tuple[FileRecord, ...]:
        if not file_ids:
            return ()
        unique_sorted = sorted(set(file_ids))
        stmt = (
            select(File)
            .where(
                File.id.in_(unique_sorted),
                File.user_id == user_id,
                File.status == RecordStatus.NORMAL,
                File.kind == FileKind.UPLOAD,
                File.binding_status == FileBindingStatus.STAGING,
            )
            .order_by(File.id.asc())
            .with_for_update()
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return tuple(_to_file_record(row) for row in rows)

    async def bind_staging_to_turn(
        self,
        *,
        user_id: int,
        file_ids: Sequence[int],
        conversation_id: int,
        turn_id: int,
        message_id: int,
        now: datetime,
    ) -> tuple[FileRecord, ...]:
        if not file_ids:
            return ()
        stmt = (
            update(File)
            .where(
                File.id.in_(tuple(file_ids)),
                File.user_id == user_id,
                File.status == RecordStatus.NORMAL,
                File.kind == FileKind.UPLOAD,
                File.binding_status == FileBindingStatus.STAGING,
            )
            .values(
                binding_status=FileBindingStatus.BOUND,
                conversation_id=conversation_id,
                turn_id=turn_id,
                message_id=message_id,
                staging_expires_at=None,
                updated_at=now,
            )
            .returning(File)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        by_id = {row.id: _to_file_record(row) for row in rows}
        return tuple(by_id[fid] for fid in file_ids if fid in by_id)

    async def get_normal_for_user(self, user_id: int, file_id: int) -> FileRecord | None:
        stmt = select(File).where(
            File.id == file_id,
            File.user_id == user_id,
            File.status == RecordStatus.NORMAL,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_file_record(row) if row is not None else None

    async def lock_normal_for_user(self, user_id: int, file_id: int) -> FileRecord | None:
        stmt = (
            select(File)
            .where(
                File.id == file_id,
                File.user_id == user_id,
                File.status == RecordStatus.NORMAL,
            )
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_file_record(row) if row is not None else None

    async def list_for_conversation(
        self,
        *,
        user_id: int,
        conversation_id: int,
        kind: FileKind | None,
        cursor: FileCursor | None,
        limit: int,
    ) -> tuple[FileRecord, ...]:
        stmt = select(File).where(
            File.user_id == user_id,
            File.conversation_id == conversation_id,
            File.status == RecordStatus.NORMAL,
            File.binding_status == FileBindingStatus.BOUND,
        )
        if kind is not None:
            stmt = stmt.where(File.kind == kind)
        if cursor is not None:
            stmt = stmt.where(File.id < cursor.id)
        stmt = stmt.order_by(File.id.desc()).limit(limit)
        rows = (await self._session.execute(stmt)).scalars().all()
        return tuple(_to_file_record(row) for row in rows)

    async def list_active_for_turns(
        self,
        *,
        user_id: int,
        conversation_id: int,
        turn_ids: Sequence[int],
    ) -> tuple[FileRecord, ...]:
        if not turn_ids:
            return ()
        stmt = (
            select(File)
            .where(
                File.user_id == user_id,
                File.conversation_id == conversation_id,
                File.turn_id.in_(tuple(turn_ids)),
                File.status == RecordStatus.NORMAL,
                File.binding_status == FileBindingStatus.BOUND,
            )
            .order_by(File.id.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return tuple(_to_file_record(row) for row in rows)

    async def list_active_uploads_for_messages(
        self,
        *,
        user_id: int,
        conversation_id: int,
        message_ids: Sequence[int],
    ) -> tuple[FileRecord, ...]:
        if not message_ids:
            return ()
        stmt = (
            select(File)
            .where(
                File.user_id == user_id,
                File.conversation_id == conversation_id,
                File.message_id.in_(tuple(message_ids)),
                File.kind == FileKind.UPLOAD,
                File.binding_status == FileBindingStatus.BOUND,
                File.status == RecordStatus.NORMAL,
            )
            .order_by(File.id.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return tuple(_to_file_record(row) for row in rows)

    async def list_all_bound_upload_ids_for_message(
        self,
        *,
        user_id: int,
        message_id: int,
    ) -> tuple[int, ...]:
        """Return ALL upload IDs originally bound to a user message, including soft-deleted rows."""
        stmt = (
            select(File.id)
            .where(
                File.user_id == user_id,
                File.message_id == message_id,
                File.kind == FileKind.UPLOAD,
                File.binding_status == FileBindingStatus.BOUND,
            )
            .order_by(File.id.asc())
        )
        return tuple((await self._session.execute(stmt)).scalars().all())

    async def list_messages_with_any_bound_upload(
        self,
        *,
        user_id: int,
        conversation_id: int,
        message_ids: Sequence[int],
    ) -> frozenset[int]:
        """Return subset of message_ids that ever had a bound upload (including deleted ones)."""
        if not message_ids:
            return frozenset()
        stmt = (
            select(File.message_id)
            .where(
                File.user_id == user_id,
                File.conversation_id == conversation_id,
                File.message_id.in_(tuple(message_ids)),
                File.kind == FileKind.UPLOAD,
                File.binding_status == FileBindingStatus.BOUND,
            )
            .distinct()
        )
        values = (await self._session.execute(stmt)).scalars().all()
        return frozenset(v for v in values if v is not None)

    async def soft_delete_by_id(
        self,
        *,
        user_id: int,
        file_id: int,
        now: datetime,
        object_deleted_at: datetime | None = None,
    ) -> FileRecord | None:
        stmt = (
            update(File)
            .where(
                File.id == file_id,
                File.user_id == user_id,
                File.status == RecordStatus.NORMAL,
            )
            .values(
                status=RecordStatus.DELETED,
                updated_at=now,
                object_deleted_at=object_deleted_at,
            )
            .returning(File)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_file_record(row) if row is not None else None

    async def soft_delete_for_conversation(
        self,
        *,
        user_id: int,
        conversation_id: int,
        now: datetime,
    ) -> tuple[FileRecord, ...]:
        stmt = (
            update(File)
            .where(
                File.user_id == user_id,
                File.conversation_id == conversation_id,
                File.status == RecordStatus.NORMAL,
            )
            .values(status=RecordStatus.DELETED, updated_at=now)
            .returning(File)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return tuple(_to_file_record(row) for row in rows)

    async def expire_uploading_batch(
        self,
        *,
        now: datetime,
        limit: int,
    ) -> tuple[FileRecord, ...]:
        ids_stmt = (
            select(File.id)
            .where(
                File.status == RecordStatus.NORMAL,
                File.binding_status == FileBindingStatus.UPLOADING,
                File.uploading_expires_at <= now,
            )
            .order_by(File.uploading_expires_at.asc(), File.id.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        target_ids = tuple((await self._session.execute(ids_stmt)).scalars().all())
        if not target_ids:
            return ()
        upd = (
            update(File)
            .where(File.id.in_(target_ids))
            .values(status=RecordStatus.DELETED, updated_at=now)
            .returning(File)
        )
        rows = (await self._session.execute(upd)).scalars().all()
        return tuple(_to_file_record(row) for row in rows)

    async def expire_staging_batch(
        self,
        *,
        now: datetime,
        limit: int,
    ) -> tuple[FileRecord, ...]:
        ids_stmt = (
            select(File.id)
            .where(
                File.status == RecordStatus.NORMAL,
                File.binding_status == FileBindingStatus.STAGING,
                File.staging_expires_at <= now,
            )
            .order_by(File.staging_expires_at.asc(), File.id.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        target_ids = tuple((await self._session.execute(ids_stmt)).scalars().all())
        if not target_ids:
            return ()
        upd = (
            update(File)
            .where(File.id.in_(target_ids))
            .values(status=RecordStatus.DELETED, updated_at=now)
            .returning(File)
        )
        rows = (await self._session.execute(upd)).scalars().all()
        return tuple(_to_file_record(row) for row in rows)

    async def list_pending_object_deletions(self, *, limit: int) -> tuple[FileRecord, ...]:
        stmt = (
            select(File)
            .where(
                File.status == RecordStatus.DELETED,
                File.object_deleted_at.is_(None),
            )
            .order_by(File.updated_at.asc(), File.id.asc())
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return tuple(_to_file_record(row) for row in rows)

    async def mark_objects_deleted(
        self,
        *,
        file_ids: Sequence[int],
        deleted_at: datetime,
    ) -> int:
        if not file_ids:
            return 0
        stmt = (
            update(File)
            .where(
                File.id.in_(tuple(file_ids)),
                File.status == RecordStatus.DELETED,
                File.object_deleted_at.is_(None),
            )
            .values(object_deleted_at=deleted_at, updated_at=deleted_at)
            .returning(File.id)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return len(rows)
