# P03: `SandboxService` & `OpenSandboxProvider` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the multi-worker-safe `SandboxService` (zero DB transactions across network I/O) and the `OpenSandboxProvider` Adapter wrapping `opensandbox==1.3.0`.

**Architecture:** `SandboxService` executes a 3-phase protocol (short DB tx -> external provider I/O -> short DB tx) for lazy creation, anti-double-create waiting, auto-reset on remote loss/expiry, throttled TTL renewal, per-user quota + idle LRU eviction, conversation-delete async destroy, and periodic reaping. `OpenSandboxProvider` isolates all `opensandbox` imports, shares one `httpx.AsyncHTTPTransport`, and executes parameterized `python3 -c` helpers via `Commands.run(list[str])` for symlink-safe slicing/glob/grep/file IO.

**Tech Stack:** Python 3.12, `opensandbox>=1.3,<2`, `httpx`, SQLAlchemy async, pytest-asyncio.

**Spec:** `docs/specs/phase2.0/SPEC.md` §4.3, §4.5, §4.8, §4.9; `docs/contracts/phase2.0/adr-001-sandbox-abstraction.md`.

## Global Constraints

- Never hold a PostgreSQL transaction open during any `SandboxProvider` network call.
- `opensandbox` MUST ONLY be imported in `backend/app/sandbox/opensandbox.py`.
- Cleanup must preserve `asyncio.CancelledError` propagation.
- Zero host/application secrets may be passed in `SandboxCreateSpec.env`.

## Review Focus

- Two concurrent first-time calls for the same conversation must invoke `provider.create()` exactly once; the second waits and reuses the activated sandbox.
- If a conversation is soft-deleted while `provider.create()` is in flight (slot turned `destroying`), the newly created remote sandbox is immediately destroyed and the caller receives `sandbox_unavailable`.
- If `provider.connect()` returns `None` (remote restarted/gone), `SandboxService` marks the stale row `expired`, creates a fresh sandbox, and sets `sandbox_reset=True` on the returned operation result.
- `OpenSandboxProvider` command builder must pass all user arguments via `list[str]` argv JSON (never shell-interpolating untrusted paths/patterns) and block symlinks escaping `/workspace`.
- `OpenSandboxProvider.aclose()` closes only the shared local transport and never kills active remote sandboxes.

---

### Task 1: Implement `SandboxService` with real-PG + `FakeSandboxProvider` tests

**Files:**
- Create: `backend/app/sandbox/service.py`
- Modify: `backend/app/sandbox/__init__.py`
- Test: `backend/tests/sandbox/test_sandbox_service.py`

**Interfaces:**
- Consumes: `SandboxSettings`, `SandboxProvider`, `SandboxRepository`, `AsyncSessionFactory`, `TaskRegistry`, `BaseClock`.
- Produces: `SandboxService` with high-level workspace operations returning `(result, sandbox_reset: bool)` or enriched result models:
  - `exec_command(user_id, conversation_id, *, command, cwd, timeout_seconds)`
  - `read_file(user_id, conversation_id, *, path, offset, limit)`
  - `write_file(user_id, conversation_id, *, path, content)`
  - `edit_file(user_id, conversation_id, *, path, old_string, new_string, replace_all)`
  - `glob(user_id, conversation_id, *, pattern, path)`
  - `grep(user_id, conversation_id, *, pattern, path, glob, case_sensitive, max_results)`
  - `schedule_destroy_external(external_sandbox_id: str, *, sandbox_row_id: int | None = None) -> None`
  - `reap_once() -> int`

- [ ] **Step 1: Write failing tests in `backend/tests/sandbox/test_sandbox_service.py`**
  - Lazy creation + cross-call reuse + throttled TTL renew.
  - Concurrent first-time creation barrier test: 2 tasks -> exactly 1 `provider.create()`, both succeed on same sandbox ID.
  - Remote disconnect (`connect` returns `None`) and local TTL expiry both recreate sandbox and return `sandbox_reset=True`.
  - Per-user quota (`max_active_sandboxes_per_user=1`): idle conversation sandbox gets evicted LRU and destroyed; running conversation sandbox is protected and returns `sandbox_quota_exceeded`.
  - In-flight delete race: deleting slot while `create()` is blocked triggers immediate remote destroy of created sandbox.
  - `edit_file` exact replace, `replace_all`, `edit_no_change`, `edit_target_not_found`, `edit_target_ambiguous`, `file_too_large` (> `write_max_bytes`).
  - `reap_once()` cleans expired active, stale creating, and retries pending destroying rows.
- [ ] **Step 2: Run `uv run pytest backend/tests/sandbox/test_sandbox_service.py -v` and confirm RED**
- [ ] **Step 3: Implement `backend/app/sandbox/service.py`**
- [ ] **Step 4: Run `uv run pytest backend/tests/sandbox/test_sandbox_service.py -v` and confirm GREEN**

### Task 2: Implement `OpenSandboxProvider` Adapter and command-builder / SDK-mapping tests

**Files:**
- Create: `backend/app/sandbox/opensandbox.py`
- Modify: `backend/app/sandbox/__init__.py`
- Test: `backend/tests/sandbox/test_opensandbox_provider.py`

**Interfaces:**
- Consumes: `OpenSandboxConnectionSettings`, `SandboxProvider` Port models, `opensandbox` SDK.
- Produces: `OpenSandboxProvider` implementing `SandboxProvider`, plus pure helper-script/payload builders tested directly in unit tests.

- [ ] **Step 1: Write failing unit tests in `backend/tests/sandbox/test_opensandbox_provider.py`**
  - Network policy mapping (`allow_public` -> `None`, `deny_all` -> `default_action="deny", egress=[]`, `allowlist` -> allow rules).
  - Verify `list[str]` argv helper commands never interpolate untrusted pattern/path strings into shell syntax; execute the embedded helper scripts locally against `tmp_path` to verify `read_text_slice`, `glob_files`, `grep_files`, `read_file_bytes`, `write_file_bytes`, symlink escape blocking, binary detection, and special-character filenames (`a 'b' $(whoami).txt`).
  - Verify SDK exception mapping (`404` -> `connect` returns `None` / `destroy` idempotent; `SandboxTimeoutException` -> `SandboxCommandTimeoutError`; `SandboxConnectionException` -> `SandboxError(SANDBOX_UNAVAILABLE)`).
  - Verify `aclose()` closes shared transport without calling `kill_sandbox`.
- [ ] **Step 2: Run `uv run pytest backend/tests/sandbox/test_opensandbox_provider.py -v` and confirm RED**
- [ ] **Step 3: Implement `backend/app/sandbox/opensandbox.py`**
- [ ] **Step 4: Run `uv run pytest backend/tests/sandbox/test_opensandbox_provider.py -v` and confirm GREEN**
