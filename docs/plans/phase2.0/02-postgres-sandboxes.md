# P02: PostgreSQL `sandboxes` Table, Migration & Repository Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the `sandboxes` PostgreSQL table (zero physical FKs), Alembic migration `0006`, `Sandbox` ORM, `SandboxRecord` entity/mapper, and `SandboxRepository` with real PostgreSQL constraint and concurrency tests.

**Architecture:** Follows exact `Turn` / `TurnRepository` patterns: `sandbox_status` PG enum, `CheckConstraint` on state-dependent columns, partial unique index enforcing at most one `creating`/`active` sandbox per conversation, and indexed queries for user LRU eviction and periodic reaping.

**Tech Stack:** SQLAlchemy 2.0 async, asyncpg, Alembic, PostgreSQL 17, Pydantic v2.

**Spec:** `docs/specs/phase2.0/SPEC.md` §4.4, `docs/contracts/phase2.0/database.md`.

## Global Constraints

- Zero physical foreign keys (`FOREIGN KEY` / `ForeignKeyConstraint` strictly forbidden).
- One `AsyncSession` per concurrent task/transaction; no implicit lazy I/O.
- Real PostgreSQL verification required for enum, check constraints, partial unique index, and row locking.

## Review Focus

- Partial unique index `uq_sandboxes_conversation_slot` allows multiple historical (`destroyed`/`expired`/`failed`) rows for the same `conversation_id`, while blocking a second concurrent `creating` or `active` row.
- `ck_sandboxes_state_shape` rejects invalid transitions (e.g., `active` without `external_sandbox_id`, `failed` without `error_code`, `creating` with non-null `external_sandbox_id`).
- `find_evictable_idle_sandbox_for_user` must NEVER select a sandbox whose conversation currently has `agent_status = 'running'`.
- `mark_conversation_sandboxes_destroying` atomically marks active/creating sandboxes for soft-deleted conversations and returns any non-null `external_sandbox_id` values for post-commit cleanup.

---

### Task 1: ORM model, entity, mapper, and Alembic migration `0006`

**Files:**
- Create: `backend/app/db/models/sandbox.py`
- Modify: `backend/app/db/models/__init__.py`
- Modify: `backend/app/db/entities.py`
- Modify: `backend/app/db/repositories/mappers.py`
- Create: `backend/app/db/migrations/versions/20261206_0006_phase20_sandboxes.py`

**Interfaces:**
- Consumes: `SandboxStatus` from `backend/app/sandbox/contracts.py`.
- Produces: `Sandbox` ORM, `SandboxRecord`, `CreateSandboxSlot`, `to_sandbox_record`.

- [ ] **Step 1: Create `backend/app/db/models/sandbox.py`, export in `models/__init__.py`, add `SandboxRecord` & `CreateSandboxSlot` to `entities.py` and `to_sandbox_record` to `mappers.py`**
- [ ] **Step 2: Create migration `20261206_0006_phase20_sandboxes.py` (down_revision `20261205_0005`) creating `sandbox_status` enum, `sandboxes` table, `ck_sandboxes_state_shape`, and all 6 indexes with clean `downgrade()`**

### Task 2: `SandboxRepository` and real PostgreSQL tests

**Files:**
- Create: `backend/app/db/repositories/sandboxes.py`
- Modify: `backend/app/db/repositories/__init__.py`
- Modify: `backend/app/db/__init__.py`
- Test: `backend/tests/db/test_sandboxes_repository.py`

**Interfaces:**
- Produces: `SandboxRepository` with:
  - `get_current_slot(user_id, conversation_id) -> SandboxRecord | None`
  - `try_create_slot(user_id, conversation_id, data: CreateSandboxSlot) -> SandboxRecord | None` (uses savepoint/conflict handling for `uq_sandboxes_conversation_slot`)
  - `activate_slot(sandbox_id, *, external_sandbox_id, expires_at, now) -> SandboxRecord | None`
  - `mark_failed(sandbox_id, *, error_code, now) -> SandboxRecord | None`
  - `mark_destroying(sandbox_id, *, now) -> SandboxRecord | None`
  - `mark_destroying_for_conversation(user_id, conversation_id, *, now) -> tuple[SandboxRecord, ...]`
  - `mark_destroyed(sandbox_id, *, now) -> SandboxRecord | None`
  - `mark_expired(sandbox_id, *, now) -> SandboxRecord | None`
  - `touch_and_renew(sandbox_id, *, expires_at, last_used_at) -> SandboxRecord | None`
  - `count_user_slots(user_id) -> int`
  - `find_evictable_idle_for_user(user_id, *, exclude_conversation_id) -> SandboxRecord | None`
  - `list_expired_active(*, now, limit) -> tuple[SandboxRecord, ...]`
  - `list_stale_creating(*, now, limit) -> tuple[SandboxRecord, ...]`
  - `list_pending_destroying(*, limit) -> tuple[SandboxRecord, ...]`

- [ ] **Step 1: Write failing real-PostgreSQL tests in `backend/tests/db/test_sandboxes_repository.py`**
  - Verify partial unique index rejects second concurrent slot, allows new slot after `destroying`/`destroyed`/`expired`/`failed`.
  - Verify `ck_sandboxes_state_shape` rejects invalid shapes.
  - Verify `find_evictable_idle_for_user` skips `running` conversations and picks oldest `last_used_at` among idle ones.
  - Verify `mark_destroying_for_conversation` transitions active slot and returns external IDs.
  - Verify reaper queries (`list_expired_active`, `list_stale_creating`, `list_pending_destroying`).
- [ ] **Step 2: Run `uv run pytest backend/tests/db/test_sandboxes_repository.py -v` and confirm RED**
- [ ] **Step 3: Implement `SandboxRepository` and exports**
- [ ] **Step 4: Run `uv run pytest backend/tests/db/test_sandboxes_repository.py -v` and confirm GREEN**
