# P05: Runtime Wiring, Lifespan Reaper, Delete Hook, Docs & Full Verification Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire `SandboxService`, `OpenSandboxProvider`, conditional 6-tool registration, system prompt addendum, lifespan reaper task, and conversation-delete async cleanup into the FastAPI app; update `config.example.yaml` and `README.md`; run full vertical integration tests and quality gates.

**Architecture:** When `settings.sandbox.enabled` is `False` (default), zero sandbox tools are registered, no reaper task runs, and existing system prompt/tests stay 100% unchanged. When `True`, `create_app` constructs `OpenSandboxProvider` (or injected test provider) + `SandboxService`, registers the 6 tools, appends concise `/workspace` guidance to the system prompt, starts `_periodic_sandbox_reaper` in `application_lifespan`, wires `ConversationService.delete` to atomically mark `destroying` + schedule post-commit async destroy, and calls `provider.aclose()` on shutdown.

**Tech Stack:** FastAPI, SQLAlchemy async, Redis, pytest, Playwright/Vitest/Vite, Ruff, mypy strict.

**Spec:** `docs/specs/phase2.0/SPEC.md` §2.2, §4.5, §6.

## Global Constraints

- `/api/v1/health/ready` MUST NOT depend on OpenSandbox Server reachability.
- `sandbox.enabled=false` MUST NOT break any existing Phase 1 / 1.1 / 1.2 / fix-phase1 test.
- Never push to remote.

## Review Focus

- `ConversationService.delete` rejects deleting a `running` conversation (existing invariant) AND when deleting an idle conversation with an active sandbox, marks it `destroying` in the same DB transaction and schedules post-commit remote destroy.
- Application shutdown cancels `_periodic_sandbox_reaper`, drains `task_registry`, and calls `sandbox_provider.aclose()` without destroying active remote sandboxes.
- Vertical integration test proves full HTTP -> Agent Loop -> `write_file` + `bash` + `read_file` -> SSE + PG persistence -> delete conversation -> remote destroy using Fake LLM + `FakeSandboxProvider` + real PG/Redis.

---

### Task 1: Wire `ConversationService.delete` and `backend/app/main.py`

**Files:**
- Modify: `backend/app/services/conversations.py`
- Modify: `backend/app/main.py`
- Modify: `backend/app/api/router.py` (only if `ConversationService` constructor wiring passes optional `sandbox_service`)
- Test: `backend/tests/integration/test_sandbox_vertical.py`

**Interfaces:**
- Consumes: `SandboxService`, `OpenSandboxProvider`, `create_sandbox_tools`.
- Produces: Optional `sandbox_provider: SandboxProvider | None` injection hook on `create_app` (same pattern as existing `runtime_components`), conditional 6-tool registration, system prompt addendum, lifespan reaper, and delete cleanup.

- [ ] **Step 1: Write failing vertical integration tests in `backend/tests/integration/test_sandbox_vertical.py`**
  - Verify `sandbox.enabled=False` exposes zero sandbox tools.
  - Verify `sandbox.enabled=True` with `FakeSandboxProvider` + Fake LLM runs a full Turn: `write_file` -> `bash` -> `read_file` -> `edit_file` -> `glob` -> `grep`, persists Tool Messages, reuses one sandbox across 2 turns, and destroys the remote sandbox when the conversation is deleted via `DELETE /api/v1/conversations/{id}`.
  - Verify `/api/v1/health/ready` still returns 200 even if `FakeSandboxProvider` is configured to fail `create`/`connect`.
- [ ] **Step 2: Run `uv run pytest backend/tests/integration/test_sandbox_vertical.py -v` and confirm RED**
- [ ] **Step 3: Implement wiring in `backend/app/services/conversations.py` and `backend/app/main.py`**
- [ ] **Step 4: Run `uv run pytest backend/tests/integration/test_sandbox_vertical.py -v` and confirm GREEN**

### Task 2: Update `backend/config.example.yaml`, `README.md`, and run full verification gates

**Files:**
- Modify: `backend/config.example.yaml`
- Modify: `README.md`
- Modify: `docs/plans/phase2.0/00-overview.md`
- Modify: `docs/plans/overview.md`

- [ ] **Step 1: Add commented/default `sandbox:` section (`enabled: false`) to `backend/config.example.yaml` and add local OpenSandbox Server startup instructions to `README.md`**
- [ ] **Step 2: Run full backend and frontend verification gates:**
  - `uv run ruff check backend`
  - `uv run mypy backend/app`
  - `uv run pytest`
  - `pnpm --dir frontend typecheck`
  - `pnpm --dir frontend test`
  - `pnpm --dir frontend build`
- [ ] **Step 3: Update `docs/plans/phase2.0/00-overview.md` and `docs/plans/overview.md` with actual verification evidence and completion status**
- [ ] **Step 4: Commit cleanly on `feature/phase2.0` (do NOT push)**
