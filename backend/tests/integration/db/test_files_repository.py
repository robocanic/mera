"""Real PostgreSQL tests for files table constraints, indexes, and FileRepository."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from backend.app.db import (
    AsyncSessionFactory,
    ConversationRepository,
    CreateArtifactFile,
    CreateConversation,
    CreateTurn,
    CreateUploadingFile,
    CreateUserMessage,
    FileBindingStatus,
    FileCursor,
    FileKind,
    FileRepository,
    MessageRepository,
    TurnRepository,
    session_scope,
)
from backend.tests.support.users import ensure_test_user
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.asyncio


async def _seed_user_conversation_turn(
    session_factory: AsyncSessionFactory,
    *,
    user_id: int = 1,
) -> tuple[int, int, int, int]:
    async with session_scope(session_factory) as session:
        user = await ensure_test_user(session, user_id=user_id, display_name=f"User {user_id}")
        conv = await ConversationRepository(session).create_for_user(
            user.id, CreateConversation(title="Files Test")
        )
        user_msg = await MessageRepository(session).create_user(
            user.id,
            conv.id,
            CreateUserMessage(sequence_no=1, content="analyze this", client_message_id=uuid4()),
        )
        turn = await TurnRepository(session).create_running(
            user.id,
            conv.id,
            CreateTurn(
                turn_no=1,
                request_message_id=user_msg.id,
                provider="openai_chat_completions",
                model="test-model",
            ),
        )
        return user.id, conv.id, turn.id, user_msg.id


async def test_files_schema_has_zero_physical_fks_and_expected_indexes(
    session_factory: AsyncSessionFactory,
) -> None:
    async with session_scope(session_factory) as session:
        fk_count = (
            await session.execute(
                text(
                    """
                    SELECT count(*)
                    FROM pg_constraint c
                    JOIN pg_namespace n ON n.oid = c.connamespace
                    WHERE n.nspname = current_schema() AND c.contype = 'f'
                    """
                )
            )
        ).scalar_one()
        assert fk_count == 0

        idx_rows = (
            await session.execute(
                text(
                    """
                    SELECT indexname FROM pg_indexes
                    WHERE schemaname = current_schema() AND tablename = 'files'
                    """
                )
            )
        ).scalars().all()
        idx_set = set(idx_rows)
        expected = {
            "uq_files_object_key",
            "ix_files_user_conversation_active",
            "ix_files_conversation_turn_active",
            "ix_files_message_uploads",
            "ix_files_user_pending_active",
            "ix_files_uploading_expires",
            "ix_files_staging_expires",
            "ix_files_pending_object_delete",
        }
        assert expected.issubset(idx_set)


async def test_files_check_constraints_reject_invalid_shapes(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_id, turn_id, msg_id = await _seed_user_conversation_turn(session_factory)
    now = datetime.now(UTC)

    # 1) uploading with non-null etag violates ck_files_binding_shape
    with pytest.raises(IntegrityError):
        async with session_scope(session_factory) as session:
            await session.execute(
                text(
                    """
                    INSERT INTO files (
                        user_id, kind, binding_status, filename, mime_type, size_bytes,
                        etag, storage_provider, storage_bucket, object_key, public_url,
                        uploading_expires_at
                    ) VALUES (
                        :u, 'upload', 'uploading', 'a.txt', 'text/plain', 10,
                        '"bad"', 's3', 'b', 'k1', 'https://cdn/k1', :exp
                    )
                    """
                ),
                {"u": user_id, "exp": now + timedelta(hours=1)},
            )

    # 2) bound artifact without sha256 violates ck_files_binding_shape
    with pytest.raises(IntegrityError):
        async with session_scope(session_factory) as session:
            await session.execute(
                text(
                    """
                    INSERT INTO files (
                        user_id, conversation_id, turn_id, tool_call_id, kind, binding_status,
                        filename, mime_type, size_bytes, etag, sha256,
                        storage_provider, storage_bucket, object_key, public_url
                    ) VALUES (
                        :u, :c, :t, 'call_1', 'artifact', 'bound',
                        'out.md', 'text/markdown', 10, '"e1"', NULL,
                        's3', 'b', 'k2', 'https://cdn/k2'
                    )
                    """
                ),
                {"u": user_id, "c": conv_id, "t": turn_id},
            )

    # 3) negative size_bytes violates ck_files_size_non_negative
    with pytest.raises(IntegrityError):
        async with session_scope(session_factory) as session:
            await session.execute(
                text(
                    """
                    INSERT INTO files (
                        user_id, conversation_id, turn_id, message_id, kind, binding_status,
                        filename, mime_type, size_bytes, etag,
                        storage_provider, storage_bucket, object_key, public_url
                    ) VALUES (
                        :u, :c, :t, :m, 'upload', 'bound',
                        'a.txt', 'text/plain', -1, '"e1"',
                        's3', 'b', 'k3', 'https://cdn/k3'
                    )
                    """
                ),
                {"u": user_id, "c": conv_id, "t": turn_id, "m": msg_id},
            )


async def test_file_repository_full_lifecycle_pagination_idempotency_and_reaper(
    session_factory: AsyncSessionFactory,
) -> None:
    user_id, conv_id, turn_id, msg_id = await _seed_user_conversation_turn(
        session_factory, user_id=1
    )
    other_user_id, _, _, _ = await _seed_user_conversation_turn(session_factory, user_id=2)
    now = datetime.now(UTC)

    async with session_scope(session_factory) as session:
        repo = FileRepository(session)

        # Create uploading (multipart video) + single upload
        vid = await repo.create_uploading(
            user_id=user_id,
            data=CreateUploadingFile(
                filename="demo.mp4",
                mime_type="video/mp4",
                size_bytes=25_000_000,
                multipart_upload_id="mp-1",
                storage_provider="s3",
                storage_bucket="mera-files",
                object_key="files/2026/12/aaa/demo.mp4",
                public_url="https://cdn.example.com/files/2026/12/aaa/demo.mp4",
                uploading_expires_at=now + timedelta(hours=1),
            ),
        )
        assert vid.binding_status is FileBindingStatus.UPLOADING
        assert vid.multipart_upload_id == "mp-1"
        assert await repo.count_active_pending_for_user(user_id) == 1

        # Cross-user cannot access
        assert await repo.get_normal_for_user(other_user_id, vid.id) is None

        # Complete -> staging
        staged = await repo.mark_upload_staging(
            user_id=user_id,
            file_id=vid.id,
            size_bytes=25_123_456,
            etag='"etag-mp-1"',
            mime_type="video/mp4",
            staging_expires_at=now + timedelta(hours=24),
            now=now,
        )
        assert staged is not None
        assert staged.binding_status is FileBindingStatus.STAGING
        assert staged.multipart_upload_id is None
        assert staged.etag == '"etag-mp-1"'
        assert staged.size_bytes == 25_123_456

        # Bind staging -> turn/message
        locked = await repo.lock_staging_uploads_for_user(user_id=user_id, file_ids=[vid.id])
        assert [row.id for row in locked] == [vid.id]
        bound = await repo.bind_staging_to_turn(
            user_id=user_id,
            file_ids=[vid.id],
            conversation_id=conv_id,
            turn_id=turn_id,
            message_id=msg_id,
            now=now,
        )
        assert len(bound) == 1
        assert bound[0].binding_status is FileBindingStatus.BOUND
        assert bound[0].message_id == msg_id

        # Create artifact and backfill message_id
        art = await repo.create_artifact(
            user_id=user_id,
            data=CreateArtifactFile(
                conversation_id=conv_id,
                turn_id=turn_id,
                tool_call_id="call_persist_1",
                filename="report.html",
                source_path="outputs/report.html",
                mime_type="text/html",
                size_bytes=1234,
                etag='"etag-art-1"',
                sha256="a" * 64,
                storage_provider="s3",
                storage_bucket="mera-files",
                object_key="files/2026/12/bbb/report.html",
                public_url="https://cdn.example.com/files/2026/12/bbb/report.html",
            ),
        )
        assert art.kind is FileKind.ARTIFACT
        assert art.message_id is None
        updated_arts = await repo.attach_message_id_to_artifacts(
            user_id=user_id,
            conversation_id=conv_id,
            turn_id=turn_id,
            file_ids=[art.id],
            message_id=msg_id + 1,
            now=now,
        )
        assert updated_arts[0].message_id == msg_id + 1

        # List with kind filter & cursor pagination
        page1 = await repo.list_for_conversation(
            user_id=user_id,
            conversation_id=conv_id,
            kind=None,
            cursor=None,
            limit=1,
        )
        assert [row.id for row in page1] == [art.id]
        page2 = await repo.list_for_conversation(
            user_id=user_id,
            conversation_id=conv_id,
            kind=None,
            cursor=FileCursor(id=art.id),
            limit=5,
        )
        assert [row.id for row in page2] == [vid.id]

        only_art = await repo.list_for_conversation(
            user_id=user_id,
            conversation_id=conv_id,
            kind=FileKind.ARTIFACT,
            cursor=None,
            limit=10,
        )
        assert [row.id for row in only_art] == [art.id]

        # Batch turn hydration
        turn_files = await repo.list_active_for_turns(
            user_id=user_id, conversation_id=conv_id, turn_ids=[turn_id]
        )
        assert {row.id for row in turn_files} == {vid.id, art.id}

        # Soft-delete bound upload: active query hides it, idempotency query keeps it
        deleted = await repo.soft_delete_by_id(user_id=user_id, file_id=vid.id, now=now)
        assert deleted is not None
        assert (
            await repo.list_active_uploads_for_messages(
                user_id=user_id, conversation_id=conv_id, message_ids=[msg_id]
            )
            == ()
        )
        assert await repo.list_all_bound_upload_ids_for_message(
            user_id=user_id, message_id=msg_id
        ) == (vid.id,)

        # Expired uploading row -> Reaper picks it up + marks object deleted
        expired_up = await repo.create_uploading(
            user_id=user_id,
            data=CreateUploadingFile(
                filename="abandoned.mp4",
                mime_type="video/mp4",
                size_bytes=50_000_000,
                multipart_upload_id="mp-abandoned",
                storage_provider="s3",
                storage_bucket="mera-files",
                object_key="files/2026/12/ccc/abandoned.mp4",
                public_url="https://cdn.example.com/files/2026/12/ccc/abandoned.mp4",
                uploading_expires_at=now - timedelta(minutes=5),
            ),
        )
        reaped_up = await repo.expire_uploading_batch(now=now, limit=10)
        assert [row.id for row in reaped_up] == [expired_up.id]
        assert reaped_up[0].multipart_upload_id == "mp-abandoned"

        pending_del = await repo.list_pending_object_deletions(limit=10)
        assert {row.id for row in pending_del} >= {vid.id, expired_up.id}
        marked = await repo.mark_objects_deleted(
            file_ids=[vid.id, expired_up.id], deleted_at=now
        )
        assert marked == 2
