# P02: PostgreSQL `files` Table (`uploading|staging|bound`), Migration 0007 & `FileRepository` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (recommended) or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the `files` table (`file_kind` and 3-state `file_binding_status` enums, `etag`, nullable `sha256`, `multipart_upload_id`, `uploading_expires_at`, zero physical foreign keys, 3 CheckConstraints, and 8 indexes) via Alembic migration `0007`, map `File` ORM to immutable `FileRecord`, and implement `FileRepository` verified against real PostgreSQL.

**Architecture:** Follow `backend/app/db/` conventions (`AuditMixin`, logical association columns `user_id`/`conversation_id`/`turn_id`/`message_id`, zero `ForeignKey`, deterministic `id ASC` `FOR UPDATE` locking).

**Tech Stack:** Python 3.12, SQLAlchemy async, asyncpg, Alembic, PostgreSQL 17, Pydantic v2, pytest.

**Spec & Frozen Inputs:** `docs/specs/phase2.1/SPEC.md` (§4.3), `docs/contracts/phase2.1/database.md`.

**Prerequisites:** P01 completed.

**Exclusive Scope:** `backend/app/db/models/file.py`, `backend/app/db/models/__init__.py`, `backend/app/db/migrations/versions/20261207_0007_phase21_files.py`, `backend/app/db/entities.py`, `backend/app/db/mappers.py`, `backend/app/db/repositories/files.py`, `backend/app/db/repositories/__init__.py`, `backend/app/db/__init__.py`, `backend/tests/db/test_files_repository.py`.

**Prohibitions:** Zero `ForeignKey` or `ForeignKeyConstraint` anywhere in ORM or migration. Do NOT modify `ConversationRepository`, `TurnRepository`, or `MessageRepository`.

## Global Constraints

- Migration revises `20261206_0006_phase20_sandboxes` and supports clean `upgrade` and `downgrade`.
- ORM objects never cross Repository boundaries; all repository return values are immutable `FileRecord` Pydantic models.
- All PostgreSQL enum/check/index invariants verified against real PostgreSQL.

## Review Focus

- `ck_files_binding_shape` rejects: `uploading` with non-null `etag` or `conversation_id`, `staging` with non-null `multipart_upload_id` or `uploading_expires_at` or null `etag`, `bound` `upload` without `message_id`, `bound` `artifact` without `tool_call_id` or without `sha256`.
- `count_active_pending_for_user` counts BOTH `uploading` and `staging` normal rows so malicious users cannot spam unbounded `uploading` sessions.
- `list_all_bound_upload_ids_for_message` returns ALL originally bound upload IDs (INCLUDING `status='deleted'`) for `client_message_id` idempotency replay.
- `expire_uploading_batch` and `expire_staging_batch` transition overdue rows to `deleted` cleanly while preserving `multipart_upload_id` so the object-deletion Reaper step can call `abort_multipart_upload`.
- Migration leaves zero physical foreign keys across the entire PostgreSQL `public` schema (`pg_constraint WHERE contype = 'f'` == 0).

---

### Task 1: `File` ORM Model, Enums, `FileRecord` Entity, and Migration `0007`

**Files:**
- Create: `backend/app/db/models/file.py`
- Modify: `backend/app/db/models/__init__.py`
- Modify: `backend/app/db/entities.py`
- Modify: `backend/app/db/mappers.py`
- Create: `backend/app/db/migrations/versions/20261207_0007_phase21_files.py`
- Create: `backend/tests/db/test_files_repository.py`

**Interfaces:**
- Produces in `backend/app/db/models/file.py`: `FileKind(StrEnum)` (`upload`, `artifact`), `FileBindingStatus(StrEnum)` (`uploading`, `staging`, `bound`), `File(AuditMixin, Base)`.
- Produces in `backend/app/db/entities.py`: `FileRecord(EntityModel)`, `CreateUploadingFile(EntityModel)`, `CreateArtifactFile(EntityModel)`, `FileCursor(EntityModel)`.

- [ ] **Step 1: Implement `File` ORM, enums, `FileRecord`, mapper `to_file_record`, and Alembic migration `20261207_0007_phase21_files.py`**
  Match every column, enum, 3 CheckConstraints, and 8 indexes in `docs/contracts/phase2.1/database.md`.
- [ ] **Step 2: Write failing migration & constraint tests in `backend/tests/db/test_files_repository.py`**
  - Verify `alembic upgrade head`, all 8 indexes, zero physical FKs across `public` schema, and `IntegrityError` for every invalid `uploading`/`staging`/`bound` shape, negative size, malformed `sha256`, or duplicate `object_key`.
- [ ] **Step 3: Run tests against real PostgreSQL and confirm PASS**

### Task 2: `FileRepository` Implementation & Real-PostgreSQL Verification

**Files:**
- Create: `backend/app/db/repositories/files.py`
- Modify: `backend/app/db/repositories/__init__.py`
- Modify: `backend/app/db/__init__.py`
- Modify: `backend/tests/db/test_files_repository.py`

**Interfaces:**
- Produces `FileRepository(session: AsyncSession)` with:
  - `count_active_pending_for_user(user_id: int) -> int` (`uploading` + `staging`)
  - `count_active_for_conversation(user_id: int, conversation_id: int) -> int`
  - `create_uploading(payload: CreateUploadingFile) -> FileRecord`
  - `mark_upload_staging(*, user_id: int, file_id: int, size_bytes: int, etag: str, mime_type: str, staging_expires_at: datetime, now: datetime) -> FileRecord | None`
  - `create_artifact(payload: CreateArtifactFile) -> FileRecord`
  - `attach_message_id_to_artifacts(*, user_id: int, conversation_id: int, turn_id: int, file_ids: Sequence[int], message_id: int) -> tuple[FileRecord, ...]`
  - `lock_staging_uploads_for_user(*, user_id: int, file_ids: Sequence[int]) -> tuple[FileRecord, ...]`
  - `bind_staging_to_turn(*, user_id: int, file_ids: Sequence[int], conversation_id: int, turn_id: int, message_id: int) -> tuple[FileRecord, ...]`
  - `get_normal_for_user(user_id: int, file_id: int) -> FileRecord | None`
  - `lock_normal_for_user(user_id: int, file_id: int) -> FileRecord | None`
  - `list_for_conversation(*, user_id: int, conversation_id: int, kind: FileKind | None, cursor: FileCursor | None, limit: int) -> tuple[FileRecord, ...]`
  - `list_active_for_turns(*, user_id: int, conversation_id: int, turn_ids: Sequence[int]) -> tuple[FileRecord, ...]`
  - `list_active_uploads_for_messages(*, user_id: int, conversation_id: int, message_ids: Sequence[int]) -> tuple[FileRecord, ...]`
  - `list_all_bound_upload_ids_for_message(*, user_id: int, message_id: int) -> tuple[int, ...]`
  - `soft_delete_by_id(user_id: int, file_id: int, *, now: datetime, object_deleted_at: datetime | None = None) -> FileRecord | None`
  - `soft_delete_for_conversation(user_id: int, conversation_id: int, *, now: datetime) -> tuple[FileRecord, ...]`
  - `expire_uploading_batch(*, now: datetime, limit: int) -> tuple[FileRecord, ...]`
  - `expire_staging_batch(*, now: datetime, limit: int) -> tuple[FileRecord, ...]`
  - `list_pending_object_deletions(*, limit: int) -> tuple[FileRecord, ...]`
  - `mark_objects_deleted(*, file_ids: Sequence[int], deleted_at: datetime) -> int`

- [ ] **Step 1: Write failing repository tests in `backend/tests/db/test_files_repository.py`**
  - Full lifecycle: `create_uploading` (single & multipart) → `mark_upload_staging` → `bind_staging_to_turn` → list/paginate/hydrate → soft-delete → Reaper batches (`expire_uploading_batch`, `expire_staging_batch`, `list_pending_object_deletions`, `mark_objects_deleted`).
  - Artifact create (`sha256` required) → `attach_message_id_to_artifacts`.
  - `list_all_bound_upload_ids_for_message` retains soft-deleted bound IDs; cross-user isolation enforced.
- [ ] **Step 2: Run tests and confirm RED**
- [ ] **Step 3: Implement `FileRepository` and exports**
- [ ] **Step 4: Run verification gates**
  Run: `uv run ruff check backend && uv run mypy backend/app && env -u ALL_PROXY -u all_proxy uv run pytest backend/tests/db/test_files_repository.py -v`
  Expected: All checks and tests PASS.

## Handoff

Record migration revision ID, schema verification results, and exact test outputs before proceeding to P03.
