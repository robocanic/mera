# P03: OpenSandbox Native `read_file_bytes`, `FileService` (Direct/Multipart + Reaper), Submission Binding & Delete Linkage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (recommended) or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade `OpenSandboxProvider.read_file_bytes` to native binary SDK reads, implement multi-worker-safe `FileService` (single & multipart direct-upload init, part URL refresh, `HeadObject` + 8 KiB magic-byte completion with oversize deletion guard, sandbox persistence, Range content streaming, delete/abort, and Reaper), wire atomic `file_ids` binding into `MessageSubmissionService`, and hook file soft-delete + cleanup into `ConversationService.delete`.

**Architecture:** Zero DB transactions across S3/OSS or OpenSandbox network I/O. Direct uploads never load full files into FastAPI RAM (`complete` only runs `HeadObject` + `read_object_head(max_bytes=8192)`). Background cleanup tasks abort any `multipart_upload_id` before deleting objects, with Reaper guaranteeing eventual cleanup on crashes.

**Tech Stack:** Python 3.12, SQLAlchemy async, OpenSandbox SDK 1.3+, asyncio, pytest.

**Spec & Frozen Inputs:** `docs/specs/phase2.1/SPEC.md` (§4.4, §4.5.1), `docs/contracts/phase2.1/adr-001-storage-and-files.md`.

**Prerequisites:** P01 and P02 completed.

**Exclusive Scope:** `backend/app/sandbox/opensandbox.py`, `backend/app/sandbox/service.py`, `backend/app/services/files.py`, `backend/app/services/errors.py`, `backend/app/services/message_submission.py`, `backend/app/services/conversations.py`, `backend/app/services/__init__.py`, `backend/tests/sandbox/test_opensandbox_read_bytes.py`, `backend/tests/services/test_file_service.py`.

**Prohibitions:** Do NOT touch HTTP routers, public Pydantic schemas, Agent tools, or frontend code. Never hold an `AsyncSession` across any `ObjectStorageProvider` or `SandboxProvider` call.

## Global Constraints

- Lock ordering across services MUST always be `users` → `conversations` → `turns`/`messages`/`files` (`id ASC`).
- When `complete_upload` finds `actual_size > max_upload_bytes` from `HeadObject`, it MUST delete the S3 object, soft-delete the DB row with `object_deleted_at=now`, and raise `413 file_too_large`.
- When `file_service is None` (`storage.enabled=false`), `ConversationService` and `MessageSubmissionService` skip all `files` queries (rejecting non-empty `file_ids` with `503 storage_disabled`).

## Review Focus

- `OpenSandboxProvider.read_file_bytes` runs `realpath` + `getsize <= max_bytes` helper BEFORE `client.files.read_bytes(..., offset=0, limit=max_bytes + 1)` and re-checks returned byte count defensively.
- `init_upload` splits cleanly at `multipart_threshold_bytes`: `<= threshold` creates single-PUT `uploading` row; `> threshold` calls `create_multipart_upload`, stores `multipart_upload_id`, and returns initial presigned part URLs (max 100 per batch); if DB insert fails after `create_multipart_upload`, best-effort aborts the multipart upload outside the transaction.
- `complete_upload` is idempotent if the row is already `staging`; rejects `uploading` rows past `uploading_expires_at` with `410 file_upload_expired`, missing S3 objects with `400 file_upload_incomplete`, and oversized actual objects with `413 file_too_large` + immediate deletion.
- `delete_file` allows canceling `uploading` (triggering `abort_multipart_upload` + `delete_object`) and deleting `staging` anytime, while rejecting `bound` deletion during a `running` conversation turn with `409 conversation_busy`.
- `reap_once` expires overdue `uploading` and `staging` rows and cleans every `deleted` row with `object_deleted_at IS NULL` by calling `abort_multipart_upload` (if present) + `delete_object`.

---

### Task 1: Upgrade `OpenSandboxProvider.read_file_bytes` & Expose `SandboxService.read_file_bytes`

**Files:**
- Modify: `backend/app/sandbox/opensandbox.py`
- Modify: `backend/app/sandbox/service.py`
- Create: `backend/tests/sandbox/test_opensandbox_read_bytes.py`

**Interfaces:**
- Produces in `backend/app/sandbox/service.py`: `ReadBytesOutcome(SandboxModel)` (`path: str`, `data: bytes`, `sandbox_reset: bool`) and `SandboxService.read_file_bytes(*, user_id: int, conversation_id: int, path: str, max_bytes: int) -> ReadBytesOutcome`.

- [ ] **Step 1: Write failing tests in `backend/tests/sandbox/test_opensandbox_read_bytes.py`**
  - Verify `OpenSandboxProvider.read_file_bytes` validates `realpath` & `getsize <= max_bytes`, then reads raw binary bytes via `client.files.read_bytes(resolved_path, offset=0, limit=max_bytes + 1)`.
  - Verify symlink escape (`PATH_OUTSIDE_WORKSPACE`), missing file (`FILE_NOT_FOUND`), directory (`NOT_A_FILE`), oversized file (`FILE_TOO_LARGE`), and `SandboxService.read_file_bytes` reset propagation.
- [ ] **Step 2: Run tests and confirm RED**
- [ ] **Step 3: Implement `build_prepare_read_helper` + native `client.files.read_bytes` in `opensandbox.py` and `SandboxService.read_file_bytes` in `service.py`**
- [ ] **Step 4: Run tests and confirm GREEN**
  Run: `uv run pytest backend/tests/sandbox/ -v`

### Task 2: Implement `FileService` (Direct/Multipart Upload, Complete, Persist, Stream, Delete/Abort, Reaper)

**Files:**
- Create: `backend/app/services/files.py`
- Modify: `backend/app/services/errors.py`
- Modify: `backend/app/services/__init__.py`
- Create: `backend/tests/services/test_file_service.py`

**Interfaces:**
- Produces in `backend/app/services/errors.py`: `storage_disabled()`, `storage_unavailable()`, `file_not_found()`, `file_too_large(max_bytes: int)`, `file_quota_exceeded()`, `file_upload_incomplete()`, `file_upload_expired()`, `invalid_file_range(total_size: int)`.
- Produces in `backend/app/services/files.py`:
  - `UploadInitSingleResult`, `UploadInitMultipartResult`, `PresignedPartItem`, `UploadPartsResult`, `PersistSandboxFileOutcome`, `FileContentStream`, `FilePage`, `FileReapSummary`
  - `FileService`:
    - `init_upload(*, user_id: int, filename: str | None, size_bytes: int, content_type: str | None) -> UploadInitSingleResult | UploadInitMultipartResult`
    - `presign_upload_parts(*, user_id: int, file_id: int, part_numbers: Sequence[int]) -> UploadPartsResult`
    - `complete_upload(*, user_id: int, file_id: int, parts: Sequence[CompletedUploadPart] | None = None) -> FileRecord`
    - `persist_from_sandbox(*, user_id: int, conversation_id: int, turn_id: int, tool_call_id: str, path: str, filename: str | None = None) -> PersistSandboxFileOutcome`
    - `backfill_artifact_message_id(*, user_id: int, conversation_id: int, turn_id: int, file_ids: Sequence[int], message_id: int) -> tuple[FileRecord, ...]`
    - `get_file(*, user_id: int, file_id: int) -> FileRecord`
    - `list_conversation_files(*, user_id: int, conversation_id: int, kind: FileKind | None, cursor: FileCursor | None, limit: int) -> FilePage`
    - `open_content_stream(*, user_id: int, file_id: int, disposition: Literal["inline", "attachment"], range_header: str | None) -> FileContentStream`
    - `delete_file(*, user_id: int, file_id: int) -> None`
    - `schedule_object_deletions(records: Sequence[FileRecord]) -> None`
    - `reap_once() -> FileReapSummary`
    - `aclose() -> None`

- [ ] **Step 1: Write failing tests in `backend/tests/services/test_file_service.py`**
  - Single-PUT direct upload (`<= 16 MiB`): `init_upload` → `FakeObjectStorage.simulate_browser_put` → `complete_upload` verifies `HeadObject` size, sniffs magic bytes from first 8 KiB (catches HTML disguised as `.png`), sets `staging` + `etag` + `sha256=None`; idempotent second `complete_upload` succeeds; tampered oversize object (> `max_upload_bytes`) triggers `delete_object` + `413`.
  - Multipart direct upload (`> 16 MiB`, e.g. 24 MiB video): `init_upload` returns 3 parts → `presign_upload_parts` refreshes part 2 → `simulate_browser_upload_part` × 3 → `complete_upload` merges parts, sniffs MP4 magic bytes, transitions to `staging`.
  - Cancel mid-multipart upload (`delete_file` on `uploading`): calls `abort_multipart_upload` + `delete_object` + sets `object_deleted_at`.
  - `persist_from_sandbox`, `open_content_stream` (`200`, `206` Range, `416`, `404` on `uploading`, MIME-tiered CSP), `delete_file` (`409` while running), and `reap_once` (expires overdue `uploading` & `staging`, aborts abandoned multipart uploads, retries failed deletions).
- [ ] **Step 2: Run tests and confirm RED**
- [ ] **Step 3: Implement `FileService` and error helpers**
- [ ] **Step 4: Run tests and confirm GREEN**

### Task 3: Integrate `file_ids` Binding into `MessageSubmissionService` & Cleanup/Hydration into `ConversationService`

**Files:**
- Modify: `backend/app/services/message_submission.py`
- Modify: `backend/app/services/conversations.py`
- Modify: `backend/tests/services/test_file_service.py`

**Interfaces:**
- Modifies `MessageSubmissionService.submit(..., file_ids: Sequence[int] = ()) -> MessageSubmissionResult` (rejects `uploading`/expired/foreign IDs with `404 file_not_found`, binds `staging` → `bound`, auto-titles blank-content new conversations as `附件：<filename>`, checks full original bound set on `client_message_id` replay).
- Modifies `ConversationService`: batch-hydrates `attachments`/`artifacts` on `TurnDetailRecord` when `file_service is not None`, and soft-deletes + schedules S3 cleanup in `ConversationService.delete`.

- [ ] **Step 1: Write failing tests in `backend/tests/services/test_file_service.py`**
  - Reject binding an incomplete `uploading` file ID (`404`); succeed after `complete_upload` transitions it to `staging`.
  - Blank-content draft submit + auto-title, idempotency after soft-delete, `ConversationService.delete` cleanup, and `storage.enabled=false` zero-query bypass.
- [ ] **Step 2: Run tests and confirm RED**
- [ ] **Step 3: Implement updates in `message_submission.py` and `conversations.py`**
- [ ] **Step 4: Run verification gates**
  Run: `uv run ruff check backend && uv run mypy backend/app && env -u ALL_PROXY -u all_proxy uv run pytest backend/tests/services/ backend/tests/sandbox/ -v`
  Expected: All checks and tests PASS.

## Handoff

Record exact lock ordering, test counts, and ruff/mypy/pytest results before proceeding to P04 and P05.
