# P04: Tool Redaction Policy, `ParallelToolBatch` Read-Write Barrier & 6 Native Tools Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `ToolOutputRedaction` (`STRICT` / `SECRETS_ONLY`) to `ToolDefinition`/`ToolExecutor`, implement deterministic read-write barriers in `ParallelToolBatch` using `has_side_effects`, and implement the 6 Claude Code-aligned sandbox tools.

**Architecture:** Existing Phase 1/1.2 tools keep `output_redaction=STRICT` and `has_side_effects=False` unchanged. `ParallelToolBatch` accepts per-index `has_side_effects` metadata so contiguous read-only calls run concurrently while mutating calls wait for earlier calls and block later calls. All 6 tools live in `backend/app/agent/tools/sandbox.py`, call only `SandboxService`, and return structured `ToolOutput` envelopes matching `tools-golden.json`.

**Tech Stack:** Python 3.12, Pydantic v2, asyncio, pytest-asyncio.

**Spec:** `docs/specs/phase2.0/SPEC.md` §4.6, §4.7, §4.9; `docs/contracts/phase2.0/tools-golden.json`.

## Global Constraints

- Default `ToolDefinition.output_redaction` MUST be `ToolOutputRedaction.STRICT` (zero regression to existing `test_executor.py`).
- All 6 tools MUST reject extra fields (`extra="forbid"`) and reserved context fields.
- `ToolDefinition.timeout_seconds` for sandbox tools must cover `exec_max_timeout_seconds + creating_timeout_seconds + 15`.

## Review Focus

- `ToolOutputRedaction.SECRETS_ONLY` preserves `def login(password: str, token: str):` verbatim while still redacting `Bearer <jwt>` and `sk-...` tokens.
- `ParallelToolBatch` barrier: `[read_file, read_file]` runs concurrently (proven with `asyncio.Event` barrier); `[write_file, bash, read_file]` executes strictly `0 -> 1 -> 2`; aborting call 0 unblocks and aborts waiting calls 1 and 2 cleanly.
- `bash` non-zero `exit_code` returns `ok: True`; `sandbox_command_timeout` returns `ok: False` with `error.code == "sandbox_command_timeout"` and truncated partial `stdout`/`stderr`.
- All 13 recoverable error codes serialize as `{"ok": false, "error": {"code": ..., "message": ...}}` without raw exception leakage.

---

### Task 1: `ToolOutputRedaction` in `tools/base.py` and `tools/executor.py`

**Files:**
- Modify: `backend/app/agent/tools/base.py`
- Modify: `backend/app/agent/tools/executor.py`
- Test: `backend/tests/agent/tools/test_executor.py`

**Interfaces:**
- Produces: `ToolOutputRedaction(StrEnum)` (`STRICT`, `SECRETS_ONLY`), `ToolDefinition.output_redaction: ToolOutputRedaction = ToolOutputRedaction.STRICT`.

- [ ] **Step 1: Add failing tests in `backend/tests/agent/tools/test_executor.py` proving `STRICT` keeps redacting `password: str` and `SECRETS_ONLY` preserves code identifiers while redacting `Bearer ...` and `sk-...`**
- [ ] **Step 2: Run `uv run pytest backend/tests/agent/tools/test_executor.py -v` and confirm RED**
- [ ] **Step 3: Implement `ToolOutputRedaction` in `base.py` and branch in `executor.py`**
- [ ] **Step 4: Run `uv run pytest backend/tests/agent/tools/test_executor.py -v` and confirm GREEN**

### Task 2: Read-write execution barrier in `ParallelToolBatch` & `ToolExecutionMiddleware`

**Files:**
- Modify: `backend/app/agent/tools/parallel.py`
- Modify: `backend/app/agent/middleware/tool_execution.py`
- Modify: `backend/app/agent/runner.py` (pass `side_effect_checker` or registry into `ToolExecutionMiddleware`)
- Test: `backend/tests/agent/tools/test_parallel_barrier.py`

**Interfaces:**
- Consumes: `BaseToolRegistry` / `ToolDefinition.has_side_effects`.
- Produces: `ParallelToolBatch(invocations, *, side_effect_indexes=frozenset())` and `ParallelToolCoordinator.register_batch(invocations, *, side_effect_indexes=frozenset())`.

- [ ] **Step 1: Write failing tests in `backend/tests/agent/tools/test_parallel_barrier.py`**
  - Two read-only calls enter simultaneously (proven with two `asyncio.Event`s).
  - `[write(0), bash(1), read(2)]` strictly serializes execution order `0 -> 1 -> 2`.
  - `[read(0), read(1), write(2), read(3), read(4)]`: `0` & `1` run concurrently; `2` waits for both `0` and `1`; `3` & `4` run concurrently after `2`.
  - Abort/exception in call `0` unblocks waiting mutating call `1` with `ToolBatchAbortedError`.
- [ ] **Step 2: Run `uv run pytest backend/tests/agent/tools/test_parallel_barrier.py -v` and confirm RED**
- [ ] **Step 3: Implement execution barrier in `parallel.py` and wire `side_effect_indexes` from `ToolRegistry` in `tool_execution.py` / `runner.py`**
- [ ] **Step 4: Run `uv run pytest backend/tests/agent/tools/ -v` and confirm GREEN**

### Task 3: Implement 6 Claude Code-aligned tools in `backend/app/agent/tools/sandbox.py`

**Files:**
- Create: `backend/app/agent/tools/sandbox.py`
- Modify: `backend/app/agent/tools/__init__.py`
- Test: `backend/tests/agent/tools/test_sandbox_tools.py`

**Interfaces:**
- Consumes: `SandboxService`, `SandboxSettings`, `ToolDefinition`, `ToolOutput`, `ToolOutputRedaction`.
- Produces: `create_sandbox_tools(service: SandboxService, settings: SandboxSettings) -> tuple[ToolDefinition, ...]` returning exact 6 definitions: `bash`, `read_file`, `write_file`, `edit_file`, `glob`, `grep`.

- [ ] **Step 1: Write failing tests in `backend/tests/agent/tools/test_sandbox_tools.py`**
  - Assert exact tool names, `has_side_effects` flags, `output_redaction == SECRETS_ONLY`, and schema alignment against `docs/contracts/phase2.0/tools-golden.json`.
  - End-to-end tool execution via `ToolExecutor` + `SandboxService` + `FakeSandboxProvider` covering all 6 tools, `read_file` -> `edit_file` on code containing `password: str`, non-zero exit code, timeout with partial output, path escape, and error envelopes.
- [ ] **Step 2: Run `uv run pytest backend/tests/agent/tools/test_sandbox_tools.py -v` and confirm RED**
- [ ] **Step 3: Implement `backend/app/agent/tools/sandbox.py` and export in `tools/__init__.py`**
- [ ] **Step 4: Run `uv run pytest backend/tests/agent/tools/test_sandbox_tools.py -v` and confirm GREEN**
