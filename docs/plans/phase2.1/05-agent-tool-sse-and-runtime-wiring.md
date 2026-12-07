# P05: `persist_and_show_file` Tool, Context Injection, `agent.file.created` SSE, Runtime Wiring & MinIO Compose Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (recommended) or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the `persist_and_show_file` native tool, inject `<attached_files>` (with deleted-attachment fallback) into LLM context, emit `agent.file.created` SSE events after ordered tool-message persistence with `message_id` backfill, wire `FileService` + Reaper + dev `ensure_bucket` into `main.py` / `compose.yaml` / `config.example.yaml`, and prove the full backend vertical flow against real PostgreSQL and Redis.

**Architecture:** `ToolExecutionMiddleware` remains the sole ordered commit point for tool results; when `ToolExecutionResult.created_file_ids` is non-empty, the middleware backfills `files.message_id = tool_message.id` and emits `InternalFileCreated`, which `AgentRunner` serializes as SSE `agent.file.created`. `AgentRunner` queries `FileService` (when enabled) to enrich user `HumanMessage` objects with `<attached_files>` without mutating `messages.content` in PostgreSQL.

**Tech Stack:** Python 3.12, LangChain 1.3, LangGraph 1.x, FastAPI, Redis Streams, Docker Compose (MinIO), pytest.

**Spec & Frozen Inputs:** `docs/specs/phase2.1/SPEC.md` (§4.5, §4.6, §4.7), `docs/contracts/phase2.1/tools-golden.json`, `docs/contracts/phase2.1/sse-golden.json`.

**Prerequisites:** P03 and P04 completed.

**Exclusive Scope:** `backend/app/agent/models.py`, `backend/app/agent/contracts.py`, `backend/app/agent/tools/base.py`, `backend/app/agent/tools/executor.py`, `backend/app/agent/tools/files.py`, `backend/app/agent/tools/__init__.py`, `backend/app/agent/middleware/tool_execution.py`, `backend/app/agent/context.py`, `backend/app/agent/runner.py`, `backend/app/web/initialize.py`, `backend/app/main.py`, `compose.yaml`, `backend/config.example.yaml`, `backend/tests/agent/test_file_tools.py`, `backend/tests/integration/test_phase21_vertical.py`.

**Prohibitions:** Do NOT add `download_file` or `list_files` tools. Do NOT touch frontend code (P06–P07). Do NOT make `/api/v1/health/ready` depend on MinIO/S3.

## Global Constraints

- `tool_call_id` added to `RESERVED_CONTEXT_FIELDS` so models can never forge it in tool arguments.
- `persist_and_show_file` uses `has_side_effects=True` and `output_redaction=ToolOutputRedaction.SECRETS_ONLY` and obeys `ParallelToolBatch` barriers.
- When `storage.enabled=false`, zero `files` queries run during `AgentRunner` context building, `persist_and_show_file` is not registered, and no File Reaper task starts.
- System prompt only adds the file persistence/URL section when `storage.enabled=true` and `sandbox.enabled=true`.

## Review Focus

- Blank-content user message (`messages.content == ""`) whose attachments were all later deleted MUST render `[用户已删除原始附件]` into `HumanMessage` so OpenAI-compatible providers never receive an empty string `HumanMessage`.
- `ToolExecutionMiddleware` backfills `files.message_id = tool_message.id` and emits `agent.file.created` in deterministic tool-call index order right after `agent.tool.completed` for that call.
- `persist_and_show_file` rejects paths outside `/workspace`, missing files, directories, files > `max_persist_bytes`, and conversation quota overflow as recoverable `ToolOutput(ok=False, error=...)` without triggering `agent.tool.failed` or emitting `agent.file.created`.
- `persist_and_show_file` works in the same assistant batch as `write_file` / `bash` (e.g. `[write_file("a.py"), bash("python3 a.py"), persist_and_show_file("out.csv")]`) strictly sequentially via `ParallelToolBatch` side-effect barrier.
- App lifespan starts `ensure_bucket` only when `storage.enabled=true` and `auto_create_bucket=true` (dev/local), runs the File Reaper cleanly, and cancels/drains both Reaper and `FileService.aclose()` on shutdown without swallowing `CancelledError`.

---

### Task 1: `persist_and_show_file` Tool, `tool_call_id` Plumbing & `created_file_ids` Sideband

**Files:**
- Modify: `backend/app/agent/models.py`
- Modify: `backend/app/agent/tools/base.py`
- Modify: `backend/app/agent/tools/executor.py`
- Create: `backend/app/agent/tools/files.py`
- Modify: `backend/app/agent/tools/__init__.py`
- Create: `backend/tests/agent/test_file_tools.py`

**Interfaces:**
- Updates `AgentExecutionContext`: optional `tool_call_id: str | None = None` (server-injected per invocation inside `ToolExecutor`, forbidden in model `args_schema` via `RESERVED_CONTEXT_FIELDS`).
- Updates `ToolOutput` / `ToolExecutionResult`: optional `created_file_ids: tuple[int, ...] = ()` (default empty tuple, zero breaking change for existing tools).
- Produces in `backend/app/agent/tools/files.py`: `build_file_tools(file_service: FileService, *, timeout_seconds: float) -> tuple[ToolDefinition, ...]` returning `(persist_and_show_file,)` matching `docs/contracts/phase2.1/tools-golden.json`.

- [ ] **Step 1: Write failing unit tests in `backend/tests/agent/test_file_tools.py`**
  - Verify `persist_and_show_file` schema matches `docs/contracts/phase2.1/tools-golden.json` (`extra="forbid"`, rejects reserved fields including `tool_call_id`, `has_side_effects=True`, `output_redaction=SECRETS_ONLY`).
  - Verify success path persists binary/text file from `FakeSandboxProvider` into `FakeObjectStorage` + PG, returns all 10 `success_fields` (`ok`, `file_id`, `kind`, `filename`, `mime_type`, `size_bytes`, `sha256`, `url`, `source_path`, `sandbox_reset`), and populates `ToolExecutionResult.created_file_ids == (file_id,)`.
  - Verify all 8 recoverable error codes (`path_outside_workspace`, `file_not_found`, `not_a_file`, `file_too_large`, `file_quota_exceeded`, `storage_unavailable`, `sandbox_unavailable`, `sandbox_quota_exceeded`) return `ToolExecutionResult(success=True)` with `{"ok": false, "error": {...}}` and `created_file_ids == ()`.
- [ ] **Step 2: Run tests and confirm RED**
  Run: `env -u ALL_PROXY -u all_proxy uv run pytest backend/tests/agent/test_file_tools.py -v`
- [ ] **Step 3: Implement `tool_call_id` plumbing, `created_file_ids`, and `backend/app/agent/tools/files.py`**
- [ ] **Step 4: Run tests and confirm GREEN**
  Run: `env -u ALL_PROXY -u all_proxy uv run pytest backend/tests/agent/test_file_tools.py -v`

### Task 2: Context `<attached_files>` Injection, `message_id` Backfill & `agent.file.created` SSE

**Files:**
- Modify: `backend/app/agent/models.py`
- Modify: `backend/app/agent/contracts.py`
- Modify: `backend/app/agent/middleware/tool_execution.py`
- Modify: `backend/app/agent/context.py`
- Modify: `backend/app/agent/runner.py`
- Modify: `backend/tests/agent/test_file_tools.py`

**Interfaces:**
- Adds `InternalFileCreated(FrozenModel)` (`tool_call_id: str | None`, `file: FileSummary`) to `InternalAgentEvent` union.
- Adds optional `attachments_by_message_id: Mapping[int, Sequence[FileRecord]] | None = None` to `build_context` (or helper `format_user_message_with_attachments(content: str, attachments: Sequence[FileRecord], *, had_deleted_attachments: bool) -> str`).
- Adds optional `file_service: FileService | None = None` to `AgentRunner` & `ToolExecutionMiddleware` (for post-commit `message_id` backfill + emitting `InternalFileCreated`).

- [ ] **Step 1: Write failing tests in `backend/tests/agent/test_file_tools.py`**
  - Verify `build_context` appends `<attached_files>` block with `file_id`, `filename`, `mime_type`, `size_bytes`, `url` to user messages with attachments, leaves PG `messages.content` unchanged, and injects `[用户已删除原始附件]` when `content == ""` and all attachments were deleted.
  - Verify full `AgentRunner` turn calling `[write_file, persist_and_show_file]` backfills `files.message_id == tool_message.id`, emits `agent.file.created` matching `docs/contracts/phase2.1/sse-golden.json` strictly after `agent.tool.completed`, and persists the event in Redis Streams.
- [ ] **Step 2: Run tests and confirm RED**
- [ ] **Step 3: Implement context injection, middleware backfill, and `AgentRunner` `agent.file.created` emission**
- [ ] **Step 4: Run tests and confirm GREEN**
  Run: `env -u ALL_PROXY -u all_proxy uv run pytest backend/tests/agent/ -v`

### Task 3: Application Wiring, Lifespan Reaper, MinIO Compose, Config Example & Vertical Integration Tests

**Files:**
- Modify: `backend/app/web/initialize.py`
- Modify: `backend/app/main.py`
- Modify: `compose.yaml`
- Modify: `backend/config.example.yaml`
- Create: `backend/tests/integration/test_phase21_vertical.py`

**Interfaces:**
- Wires `S3ObjectStorageProvider`, `FileService`, `persist_and_show_file` (when `storage.enabled and sandbox.enabled`), system prompt addendum, dev `ensure_bucket`, and `_periodic_file_reap` into `create_app` / `application_lifespan`.
- Adds `minio` service (`minio/minio`, ports `9000:9000` & `9001:9001`, volume `mera_minio_data`, healthcheck) to `compose.yaml` and `storage:` section to `backend/config.example.yaml`.

- [ ] **Step 1: Write failing vertical integration tests in `backend/tests/integration/test_phase21_vertical.py`**
  - End-to-end (real PG + real Redis + `FakeObjectStorage` + `FakeSandboxProvider` + scripted LLM): init direct upload via `POST /api/v1/files/uploads` → simulate browser PUT → confirm via `POST /api/v1/files/{id}/complete` → submit draft conversation with `file_ids` & empty text → verify LLM receives `<attached_files>` with public URL → LLM runs `write_file` + `persist_and_show_file` → SSE stream delivers `agent.file.created` → `GET /turns` returns `user_message.attachments` and `turn.artifacts` → `GET /conversations/{id}/files` lists both files → `GET /files/{id}/content` streams with exact CSP & Range → `DELETE /conversations/{id}` marks files deleted and removes objects from `FakeObjectStorage`.
  - Verify `storage.enabled=false` boots cleanly with zero Reaper task and all legacy tests pass.
- [ ] **Step 2: Run tests and confirm RED**
- [ ] **Step 3: Implement wiring in `initialize.py`, `main.py`, `compose.yaml`, and `backend/config.example.yaml`**
- [ ] **Step 4: Run full backend verification gates**
  Run: `uv run ruff check backend && uv run mypy backend/app && env -u ALL_PROXY -u all_proxy uv run pytest`
  Expected: All lint, strict mypy, and full backend test suite PASS.

## Handoff

Record modified files, full backend test count, and ruff/mypy/pytest results before proceeding to P06.
