# P01: Sandbox Config, Port Contracts, Path Guard & Fake Provider Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Lock `opensandbox>=1.3,<2`, add grouped `SandboxSettings` with production security guards, define provider-neutral `SandboxProvider` Port contracts and `/workspace` path guard, and build `FakeSandboxProvider` for tests.

**Architecture:** All sandbox types live under `backend/app/sandbox/contracts.py` with zero dependency on `opensandbox` or SQLAlchemy. `SandboxSettings` plugs into `Settings` with `enabled: false` default and strict staging/production egress + API key validation. `path_guard.py` enforces strict `/workspace` containment before any provider call.

**Tech Stack:** Python 3.12, Pydantic v2 / Pydantic Settings, `opensandbox>=1.3,<2`, uv, pytest.

**Spec:** `docs/specs/phase2.0/SPEC.md`, `docs/contracts/phase2.0/adr-001-sandbox-abstraction.md`, `docs/contracts/phase2.0/config-golden.json`.

## Global Constraints

- `extra="forbid"`, `frozen=True` on all Pydantic models and settings groups.
- `mypy --strict` and `ruff` clean; zero bare `Any` or `# type: ignore`.
- `backend/app/sandbox/contracts.py` and `path_guard.py` MUST NOT import `opensandbox`, `fastapi`, or `sqlalchemy`.
- Test doubles (`FakeSandboxProvider`) live strictly in `backend/tests/support/`.

## Review Focus

- Relative paths with `.` / `..` segments or leading `/workspace2` prefix-spoofing must be rejected as `path_outside_workspace`.
- NUL byte (`\x00`) in any path or pattern must be rejected cleanly before reaching a provider.
- `staging`/`production` with `sandbox.enabled=true` must reject `egress_mode="allow_public"` AND placeholder/missing `opensandbox.api_key`; `sandbox.enabled=false` in staging/production must still pass validation.
- `egress_mode="allowlist"` with empty `allowed_domains` must fail validation in ALL environments when `enabled=true`.
- `exec_default_timeout_seconds > exec_max_timeout_seconds` must fail settings validation.

---

### Task 1: Add `opensandbox>=1.3,<2` dependency and `SandboxSettings`

**Files:**
- Modify: `pyproject.toml`
- Modify: `backend/app/common/config.py`
- Test: `backend/tests/sandbox/test_sandbox_config.py`

**Interfaces:**
- Produces: `SandboxProviderName`, `SandboxEgressMode`, `SandboxResourceSettings`, `SandboxNetworkSettings`, `SandboxLimitSettings`, `OpenSandboxConnectionSettings`, `SandboxSettings`, and `Settings.sandbox: SandboxSettings` in `backend/app/common/config.py`.

- [ ] **Step 1: Add `opensandbox>=1.3,<2` via `uv add "opensandbox>=1.3,<2"` and verify lock succeeds**
- [ ] **Step 2: Write failing tests in `backend/tests/sandbox/test_sandbox_config.py`**
  - Verify `Settings` defaults (`sandbox.enabled is False`, `provider == "opensandbox"`, `default_image == "python:3.12-slim"`, `workspace_root == "/workspace"`, limits matching `config-golden.json`).
  - Verify `allowlist` with empty `allowed_domains` fails when `enabled=True`.
  - Verify `exec_default_timeout_seconds > exec_max_timeout_seconds` fails.
  - Verify `staging`/`production` with `enabled=True` rejects `allow_public`, missing `api_key`, and placeholder `api_key` (`replace-me`), while `enabled=False` passes.
  - Verify `workspace_root` must be absolute POSIX path (default `/workspace`).
- [ ] **Step 3: Run `uv run pytest backend/tests/sandbox/test_sandbox_config.py -v` and confirm RED**
- [ ] **Step 4: Implement `SandboxSettings` hierarchy in `backend/app/common/config.py` and hook into `Settings.validate_auth_environment`**
- [ ] **Step 5: Run `uv run pytest backend/tests/sandbox/test_sandbox_config.py -v` and confirm GREEN**

### Task 2: Define `SandboxProvider` Port contracts and `/workspace` path guard

**Files:**
- Create: `backend/app/sandbox/__init__.py`
- Create: `backend/app/sandbox/contracts.py`
- Create: `backend/app/sandbox/path_guard.py`
- Test: `backend/tests/sandbox/test_path_guard.py`

**Interfaces:**
- Produces in `backend/app/sandbox/contracts.py`:
  - `SandboxStatus(StrEnum)`: `creating`, `active`, `destroying`, `destroyed`, `expired`, `failed`
  - `SandboxErrorCode(StrEnum)`: all 13 recoverable error codes from `tools-golden.json`
  - `SandboxError(RuntimeError)` with `.code: SandboxErrorCode`, `.safe_message: str`
  - `SandboxCommandTimeoutError(SandboxError)` carrying `.stdout: str`, `.stderr: str`, `.truncated: bool`, `.duration_ms: int`
  - Immutable Pydantic models: `SandboxNetworkPolicy`, `SandboxCreateSpec`, `SandboxHandle`, `SandboxExecRequest`, `SandboxExecResult`, `SandboxReadSliceRequest`, `SandboxReadSliceResult`, `SandboxGlobRequest`, `SandboxFileMatch`, `SandboxGlobResult`, `SandboxGrepRequest`, `SandboxGrepMatch`, `SandboxGrepResult`
  - `SandboxProvider(Protocol)`: `provider_name: str`, async `create`, `connect`, `renew`, `destroy`, `aclose`, `exec_command`, `read_file_bytes`, `write_file_bytes`, `read_text_slice`, `glob_files`, `grep_files`
- Produces in `backend/app/sandbox/path_guard.py`:
  - `resolve_workspace_path(raw_path: str | None, *, workspace_root: str = "/workspace") -> str`
  - `to_workspace_relative(absolute_path: str, *, workspace_root: str = "/workspace") -> str`
  - `truncate_head_tail(text: str, *, max_bytes: int) -> tuple[str, bool]`

- [ ] **Step 1: Write failing tests in `backend/tests/sandbox/test_path_guard.py`**
  - Relative resolution (`"a/b.py"` -> `"/workspace/a/b.py"`, `None` -> `"/workspace"`).
  - Absolute allowed (`"/workspace/sub/file.txt"` -> `"/workspace/sub/file.txt"`).
  - Rejects `"../etc/passwd"`, `"/etc/passwd"`, `"/workspace2/a.txt"`, `"/workspace/a/../../etc/passwd"`, NUL byte `"\x00"` with `SandboxError(SandboxErrorCode.PATH_OUTSIDE_WORKSPACE)`.
  - `truncate_head_tail` preserves valid UTF-8, keeps both head and tail when exceeding `max_bytes`, returns `(text, False)` when within budget.
- [ ] **Step 2: Run `uv run pytest backend/tests/sandbox/test_path_guard.py -v` and confirm RED**
- [ ] **Step 3: Implement `contracts.py`, `path_guard.py`, and `__init__.py`**
- [ ] **Step 4: Run `uv run pytest backend/tests/sandbox/test_path_guard.py -v` and confirm GREEN**

### Task 3: Implement `FakeSandboxProvider` test double

**Files:**
- Create: `backend/tests/support/fake_sandbox.py`
- Test: `backend/tests/sandbox/test_fake_sandbox.py`

**Interfaces:**
- Produces: `FakeSandboxProvider` implementing `SandboxProvider` with deterministic in-memory filesystem per sandbox ID, configurable command handler, failure/disconnect/timeout injection hooks, and create/connect/renew/destroy call counters + asyncio barrier hooks for concurrency tests.

- [ ] **Step 1: Write `FakeSandboxProvider` and verify via `backend/tests/sandbox/test_fake_sandbox.py` (create, connect, read/write/slice/glob/grep, symlink escape rejection, destroy idempotency)**
- [ ] **Step 2: Run `uv run ruff check backend && uv run mypy backend/app && uv run pytest backend/tests/sandbox/`**
