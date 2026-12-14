"""Real PostgreSQL tests for FileService, MessageSubmissionService binding, and ConversationService linkage."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from backend.app.agent import AgentLoopLaunchRequest, BaseAgentLoopLauncher
from backend.app.common.config import SandboxSettings, StorageSettings
from backend.app.common.errors import AppError
from backend.app.db import (
    AsyncSessionFactory,
    ConversationRepository,
    FileBindingStatus,
    FileKind,
    FileRepository,
    session_scope,
)
from backend.app.sandbox.service import SandboxService
from backend.app.services.conversations import ConversationService
from backend.app.services.files import (
    FileService,
    UploadInitMultipartResult,
    UploadInitSingleResult,
)
from backend.app.services.message_submission import MessageSubmissionService
from backend.app.storage.contracts import CompletedUploadPart
from backend.app.storage.mime import SAFE_MEDIA_AND_PDF_CSP, UNTRUSTED_CSP
from backend.tests.support.fake_sandbox import FakeSandboxProvider
from backend.tests.support.fake_storage import FakeObjectStorage
from backend.tests.support.users import ensure_test_user

pytestmark = pytest.mark.asyncio


class _NoopLauncher(BaseAgentLoopLauncher):
    def __init__(self) -> None:
        self.started: list[AgentLoopLaunchRequest] = []

    def start(self, request: AgentLoopLaunchRequest) -> None:
        self.started.append(request)


def _storage_settings(**overrides: object) -> StorageSettings:
    defaults: dict[str, object] = {
        "enabled": True,
        "endpoint_url": "https://oss.example.com",
        "public_base_url": "https://cdn.example.com",
        "bucket": "mera-files",
        "max_upload_bytes": 50 * 1024 * 1024,
        "multipart_threshold_bytes": 10 * 1024 * 1024,
        "multipart_part_size_bytes": 5 * 1024 * 1024,
        "max_persist_bytes": 10 * 1024 * 1024,
        "max_attachments_per_message": 5,
        "max_files_per_conversation": 20,
        "max_staging_per_user": 10,
    }
    defaults.update(overrides)
    return StorageSettings(**defaults)  # type: ignore[arg-type]


async def test_single_and_multipart_direct_upload_head_sniff_and_tamper_guard(
    session_factory: AsyncSessionFactory,
) -> None:
    async with session_scope(session_factory) as session:
        user = await ensure_test_user(session, user_id=1, display_name="Uploader")
        user_id = user.id

    fake_storage = FakeObjectStorage()
    service = FileService(
        session_factory=session_factory,
        storage=fake_storage,
        settings=_storage_settings(),
    )
    try:
        # 1) Single-PUT flow with disguised HTML payload
        init_single = await service.init_upload(
            user_id=user_id,
            filename="fake.png",
            size_bytes=64,
            content_type="image/png",
        )
        assert isinstance(init_single, UploadInitSingleResult)
        assert init_single.mode == "single"

        # Content endpoint rejects incomplete uploading file
        with pytest.raises(AppError) as not_ready:
            await service.open_content_stream(
                user_id=user_id,
                file_id=init_single.file_id,
                disposition="inline",
                range_header=None,
            )
        assert not_ready.value.code == "file_not_found"

        async with session_scope(session_factory) as session:
            row = await FileRepository(session).get_normal_for_user(user_id, init_single.file_id)
            assert row is not None
            obj_key = row.object_key

        fake_storage.simulate_browser_put(
            obj_key,
            b"<!DOCTYPE html><html><script>alert(1)</script></html>",
            content_type="image/png",
        )
        completed = await service.complete_upload(user_id=user_id, file_id=init_single.file_id)
        assert completed.binding_status is FileBindingStatus.STAGING
        assert completed.mime_type == "text/html"
        assert completed.sha256 is None
        assert completed.etag is not None

        # Idempotent second complete returns same record
        completed_again = await service.complete_upload(
            user_id=user_id, file_id=init_single.file_id
        )
        assert completed_again.id == completed.id

        # Content stream enforces UNTRUSTED_CSP on sniffed text/html
        stream_res = await service.open_content_stream(
            user_id=user_id,
            file_id=completed.id,
            disposition="inline",
            range_header=None,
        )
        try:
            assert stream_res.csp_header == UNTRUSTED_CSP
            assert stream_res.status_code == 200
        finally:
            await stream_res.stream.aclose()

        # 2) Multipart big-video flow (> 10 MiB threshold)
        video_size = 12 * 1024 * 1024
        init_mp = await service.init_upload(
            user_id=user_id,
            filename="demo.mp4",
            size_bytes=video_size,
            content_type="video/mp4",
        )
        assert isinstance(init_mp, UploadInitMultipartResult)
        assert init_mp.mode == "multipart"
        assert init_mp.part_count == 3
        assert len(init_mp.parts) == 3

        refreshed = await service.presign_upload_parts(
            user_id=user_id,
            file_id=init_mp.file_id,
            part_numbers=[2, 3],
        )
        assert [p.part_number for p in refreshed.parts] == [2, 3]

        async with session_scope(session_factory) as session:
            mp_row = await FileRepository(session).get_normal_for_user(user_id, init_mp.file_id)
            assert mp_row is not None and mp_row.multipart_upload_id is not None
            mp_key, mp_uid = mp_row.object_key, mp_row.multipart_upload_id

        etag1 = fake_storage.simulate_browser_upload_part(
            mp_key, mp_uid, 1, b"\x00\x00\x00\x18ftypmp42" + b"A" * 100
        )
        etag2 = fake_storage.simulate_browser_upload_part(mp_key, mp_uid, 2, b"B" * 100)
        etag3 = fake_storage.simulate_browser_upload_part(mp_key, mp_uid, 3, b"C" * 100)
        mp_done = await service.complete_upload(
            user_id=user_id,
            file_id=init_mp.file_id,
            parts=[
                CompletedUploadPart(part_number=1, etag=etag1),
                CompletedUploadPart(part_number=2, etag=etag2),
                CompletedUploadPart(part_number=3, etag=etag3),
            ],
        )
        assert mp_done.mime_type == "video/mp4"
        assert mp_done.binding_status is FileBindingStatus.STAGING

        # Range 206 + safe media CSP on video
        vid_stream = await service.open_content_stream(
            user_id=user_id,
            file_id=mp_done.id,
            disposition="inline",
            range_header="bytes=0-15",
        )
        try:
            assert vid_stream.status_code == 206
            assert vid_stream.byte_range == (0, 15)
            assert vid_stream.csp_header == SAFE_MEDIA_AND_PDF_CSP
        finally:
            await vid_stream.stream.aclose()

        # 3) Tampered oversize object rejected & deleted at complete
        small_service = FileService(
            session_factory=session_factory,
            storage=fake_storage,
            settings=_storage_settings(max_upload_bytes=2048),
        )
        try:
            tamper_init = await small_service.init_upload(
                user_id=user_id, filename="lie.bin", size_bytes=100, content_type=None
            )
            async with session_scope(session_factory) as session:
                t_row = await FileRepository(session).get_normal_for_user(
                    user_id, tamper_init.file_id
                )
                assert t_row is not None
                t_key = t_row.object_key
            fake_storage.simulate_browser_put(t_key, b"X" * 4096)
            with pytest.raises(AppError) as oversized:
                await small_service.complete_upload(user_id=user_id, file_id=tamper_init.file_id)
            assert oversized.value.code == "file_too_large"
            assert t_key not in fake_storage.stored_keys
        finally:
            await small_service.aclose()
    finally:
        await service.aclose()


async def test_submission_binding_idempotency_sandbox_persist_and_reaper(
    session_factory: AsyncSessionFactory,
) -> None:
    async with session_scope(session_factory) as session:
        user = await ensure_test_user(session, user_id=1, display_name="Submitter")
        user_id = user.id

    now_box = [datetime.now(UTC)]
    fake_storage = FakeObjectStorage()
    fake_sandbox = FakeSandboxProvider()
    sandbox_service = SandboxService(
        session_factory=session_factory,
        provider=fake_sandbox,
        settings=SandboxSettings(enabled=True),
        worker_id="worker-1",
    )
    file_service = FileService(
        session_factory=session_factory,
        storage=fake_storage,
        settings=_storage_settings(),
        sandbox_service=sandbox_service,
        now_fn=lambda: now_box[0],
    )
    launcher = _NoopLauncher()
    submission = MessageSubmissionService(
        session_factory,
        launcher,
        max_active_loops_per_user=4,
        max_message_length=4000,
        provider_name="openai_chat_completions",
        model_name="test-model",
        file_service=file_service,
    )
    conversations = ConversationService(
        session_factory,
        sandbox_service=sandbox_service,
        file_service=file_service,
    )
    try:
        # Prepare a staged upload
        init = await file_service.init_upload(
            user_id=user_id, filename="sales.csv", size_bytes=20, content_type="text/csv"
        )
        # Cannot submit while still uploading
        with pytest.raises(AppError) as not_staged:
            await submission.submit(
                user_id=user_id,
                conversation_id=None,
                content="",
                client_message_id=uuid4(),
                file_ids=[init.file_id],
            )
        assert not_staged.value.code == "file_not_found"

        async with session_scope(session_factory) as session:
            row = await FileRepository(session).get_normal_for_user(user_id, init.file_id)
            assert row is not None
            fake_storage.simulate_browser_put(row.object_key, b"a,b\n1,2\n", content_type="text/csv")
        staged = await file_service.complete_upload(user_id=user_id, file_id=init.file_id)

        # Submit blank-content draft conversation with file_ids -> auto-titled "附件：sales.csv"
        cid = uuid4()
        res = await submission.submit(
            user_id=user_id,
            conversation_id=None,
            content="",
            client_message_id=cid,
            file_ids=[staged.id],
        )
        assert res.conversation.title == "附件：sales.csv"
        assert [f.id for f in res.attachments] == [staged.id]

        # Bound file cannot be deleted while conversation is running
        with pytest.raises(AppError) as busy_err:
            await file_service.delete_file(user_id=user_id, file_id=staged.id)
        assert busy_err.value.code == "conversation_agent_busy"

        # Persist sandbox artifact via SandboxService.read_file_bytes
        await sandbox_service.write_file(
            user_id=user_id,
            conversation_id=res.conversation.id,
            path="out/report.md",
            content="# Report\nOK",
        )
        persisted = await file_service.persist_from_sandbox(
            user_id=user_id,
            conversation_id=res.conversation.id,
            turn_id=res.turn.id,
            tool_call_id="call_persist_1",
            path="out/report.md",
        )
        assert persisted.file.kind is FileKind.ARTIFACT
        assert persisted.file.sha256 is not None
        assert persisted.file.source_path == "out/report.md"

        # Hydrate turn page includes both attachment and artifact
        page = await conversations.list_active_turns_page(
            user_id=user_id,
            conversation_id=res.conversation.id,
            before_turn_no=None,
            limit=10,
        )
        assert len(page.items) == 1
        assert [f.id for f in page.items[0].attachments] == [staged.id]
        assert [f.id for f in page.items[0].artifacts] == [persisted.file.id]

        # Mark turn completed & conversation idle, soft-delete attachment, verify idempotent replay!
        async with session_scope(session_factory) as session:
            from backend.app.db import CreateAssistantMessage, MessageRepository, TurnRepository

            final_msg = await MessageRepository(session).create_assistant(
                user_id,
                res.conversation.id,
                CreateAssistantMessage(
                    sequence_no=2,
                    request_message_id=res.user_message.id,
                    turn_id=res.turn.id,
                    content="Done",
                ),
            )
            completed_turn = await TurnRepository(session).mark_completed(
                user_id,
                res.conversation.id,
                res.turn.id,
                final_message_id=final_msg.id,
                first_token_at=None,
                finished_at=datetime.now(UTC) + timedelta(seconds=1),
            )
            assert completed_turn is not None
            await ConversationRepository(session).mark_idle(user_id, res.conversation.id)
        await file_service.delete_file(user_id=user_id, file_id=staged.id)

        # persist_from_sandbox rejects completed (non-running) turn and cleans uploaded object
        with pytest.raises(AppError) as stale_turn_err:
            await file_service.persist_from_sandbox(
                user_id=user_id,
                conversation_id=res.conversation.id,
                turn_id=res.turn.id,
                tool_call_id="call_persist_after_complete",
                path="out/report.md",
            )
        assert stale_turn_err.value.code == "turn_not_found"
        assert any(k.endswith("/report.md") and k != persisted.file.object_key for k in fake_storage.deleted_keys)

        replay = await submission.submit(
            user_id=user_id,
            conversation_id=None,
            content="",
            client_message_id=cid,
            file_ids=[staged.id],
        )
        assert replay.idempotent_replay is True
        assert replay.conversation.id == res.conversation.id

        # Different file_ids with same client_message_id raises 409 conflict
        with pytest.raises(AppError) as conflict_err:
            await submission.submit(
                user_id=user_id,
                conversation_id=None,
                content="different payload",
                client_message_id=cid,
                file_ids=[],
            )
        assert conflict_err.value.code == "client_message_id_conflict"

        # Delete conversation cleans remaining artifact from storage
        await conversations.delete(user_id=user_id, conversation_id=res.conversation.id)
        await file_service.aclose()
        assert persisted.file.object_key in fake_storage.deleted_keys

        # Cancel in-progress multipart upload + Reaper cleans overdue uploading
        reaper_service = FileService(
            session_factory=session_factory,
            storage=fake_storage,
            settings=_storage_settings(),
            now_fn=lambda: now_box[0],
        )
        try:
            mp = await reaper_service.init_upload(
                user_id=user_id,
                filename="huge.mp4",
                size_bytes=20 * 1024 * 1024,
                content_type="video/mp4",
            )
            now_box[0] = now_box[0] + timedelta(hours=2)
            summary = await reaper_service.reap_once()
            assert summary.expired_uploading == 1
            assert summary.objects_cleaned >= 1
            assert any(mp_id for _, mp_id in fake_storage.aborted_uploads)
            assert mp.file_id > 0
        finally:
            await reaper_service.aclose()
    finally:
        await sandbox_service.aclose()
