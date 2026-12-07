# P04: HTTP/SSE Schemas, Controlled Phase 1 Contract Revision & Direct-Upload Files API Router Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (recommended) or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add strict Pydantic schemas for direct/multipart upload sessions, `FileSummary`/`FileResponse`, and SSE `agent.file.created`; execute the controlled additive revision of Phase 1/1.1 golden HTTP contracts; and implement `backend/app/api/v1/files.py` (`uploads`, `upload-parts`, `complete`, conversation list, detail, MIME-tiered CSP + Range `/content`, delete) with full HTTP integration tests.

**Architecture:** Keep one single strict wire protocol regardless of `storage.enabled`: additive fields always serialize with deterministic defaults, while all `/api/v1/files/*`, `/api/v1/conversations/{id}/files`, and non-empty `file_ids` submissions fail cleanly with `503 storage_disabled` when disabled. All upload control-plane endpoints are lightweight JSON (zero multipart file bodies hit FastAPI).

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, Starlette `StreamingResponse`, pytest, httpx `AsyncClient`.

**Spec & Frozen Inputs:** `docs/specs/phase2.1/SPEC.md` (§4.6), `docs/contracts/phase2.1/http-golden.json`, `docs/contracts/phase2.1/sse-golden.json`.

**Prerequisites:** P03 completed.

**Exclusive Scope:** `backend/app/schemas/file.py`, `backend/app/schemas/{auth,conversation,turn,sse,common,__init__}.py`, `backend/app/api/v1/files.py`, `backend/app/api/v1/{conversations,system,auth,__init__}.py`, `backend/app/api/{dependencies,router}.py`, `docs/contracts/phase1/http-golden.json`, `backend/tests/unit/api/test_contracts.py`, `backend/tests/integration/http/{test_files,test_auth,test_system}.py`, `backend/tests/e2e_support/app.py`.

**Prohibitions:** Do NOT accept `multipart/form-data` binary file uploads in FastAPI. Do NOT touch Agent loop/runner/middleware, `main.py` lifespan/Reaper (P05), or frontend code (P06–P07).

## Global Constraints

- All request/response schemas inherit `ApiModel` (`extra="forbid"`, `frozen=True`), IDs serialized as `EntityId` strings.
- All mutating routes (`POST /api/v1/files/uploads`, `POST /api/v1/files/{id}/upload-parts`, `POST /api/v1/files/{id}/complete`, `DELETE /api/v1/files/{id}`) require both authenticated session Cookie AND valid CSRF token via `require_authenticated_write`.
- `GET /api/v1/files/{id}/content` MUST close its `ObjectStream` reliably even if the client disconnects mid-stream (essential for big video Range streaming).

## Review Focus

- `FileUploadInitResponse` cleanly discriminates `mode="single"` (`upload_url`, `headers`) vs `mode="multipart"` (`part_size`, `part_count`, `parts`) with `extra="forbid"`.
- `FileUploadPartsRequest` enforces `1 <= len(part_numbers) <= 100` and unique positive integers; `FileUploadCompleteRequest` validates `parts` when provided.
- `GET /api/v1/files/{id}/content` returns `404` for incomplete `uploading` files, sets exact `nosniff` + `Cache-Control` + RFC 5987 `Content-Disposition` + MIME-tiered CSP, and handles HTTP `Range` `206` / `416` cleanly for large video playback.
- When `storage.enabled=false`, ALL 7 file endpoints and non-empty `file_ids` submissions return `503 storage_disabled`; `/bootstrap` returns `storage_enabled: false` with configured caps.
- Controlled update to `docs/contracts/phase1/http-golden.json` and `test_contracts.py` validates both Phase 1 and Phase 2.1 golden fixtures.

---

### Task 1: File/Upload/SSE Schemas & Controlled Revision of Phase 1 Golden Contracts

**Files:**
- Create: `backend/app/schemas/file.py`
- Modify: `backend/app/schemas/auth.py`
- Modify: `backend/app/schemas/conversation.py`
- Modify: `backend/app/schemas/turn.py`
- Modify: `backend/app/schemas/sse.py`
- Modify: `backend/app/schemas/common.py`
- Modify: `backend/app/schemas/__init__.py`
- Modify: `docs/contracts/phase1/http-golden.json`
- Modify: `backend/tests/unit/api/test_contracts.py`

**Interfaces:**
- Produces in `backend/app/schemas/file.py`: `FileUploadInitRequest`, `FileUploadInitSingleResponse`, `FileUploadInitMultipartResponse`, `FileUploadInitResponse`, `FileUploadPartsRequest`, `FileUploadPartsResponse`, `FileUploadCompletePart`, `FileUploadCompleteRequest`, `FileSummary`, `FileResponse`, `FileListResponse`, `FileListQuery`, `encode_file_cursor`, `decode_file_cursor`.
- Updates in `backend/app/schemas/auth.py`: `AuthenticatedFrontendConfigResponse` adds `storage_enabled`, `max_upload_bytes`, `max_attachments_per_message`, `multipart_threshold_bytes`, `multipart_part_size_bytes`.
- Updates in `backend/app/schemas/conversation.py`: `ConversationSubmitRequest.file_ids: tuple[EntityId, ...] = ()` and blank-content allowance when `file_ids` is non-empty.
- Updates in `backend/app/schemas/turn.py`: `TurnUserMessageResponse.attachments`, `TurnResponse.artifacts`.
- Updates in `backend/app/schemas/sse.py`: `AgentEventType.FILE_CREATED = "agent.file.created"`, `FileCreatedData(tool_call_id, file)`.

- [ ] **Step 1: Write failing contract tests in `backend/tests/unit/api/test_contracts.py`**
  - Validate every fixture in `docs/contracts/phase2.1/http-golden.json` and `sse-golden.json`.
  - Verify `ConversationSubmitRequest` accepts `content=""` + `file_ids=["501"]` and rejects blank `content` with empty `file_ids`.
- [ ] **Step 2: Run contract tests and confirm RED**
- [ ] **Step 3: Implement schema updates and controlled additive revision of `docs/contracts/phase1/http-golden.json`**
- [ ] **Step 4: Run contract tests and confirm GREEN**

### Task 2: Direct-Upload & Content-Proxy Files Router & Integration Tests

**Files:**
- Create: `backend/app/api/v1/files.py`
- Modify: `backend/app/api/v1/conversations.py`
- Modify: `backend/app/api/v1/system.py`
- Modify: `backend/app/api/v1/auth.py`
- Modify: `backend/app/api/v1/__init__.py`
- Modify: `backend/app/api/dependencies.py`
- Modify: `backend/app/api/router.py`
- Modify: `backend/tests/integration/http/test_auth.py`
- Modify: `backend/tests/integration/http/test_system.py`
- Modify: `backend/tests/e2e_support/app.py`
- Create: `backend/tests/integration/http/test_files.py`

**Interfaces:**
- Produces `build_files_router() -> APIRouter` exposing:
  - `POST /files/uploads` (`201`)
  - `POST /files/{file_id}/upload-parts` (`200`)
  - `POST /files/{file_id}/complete` (`200`)
  - `GET /conversations/{conversation_id}/files` (`200`)
  - `GET /files/{file_id}` (`200`)
  - `GET /files/{file_id}/content` (`200` / `206` / `416`)
  - `DELETE /files/{file_id}` (`204`)

- [ ] **Step 1: Write failing HTTP integration tests in `backend/tests/integration/http/test_files.py`**
  - Single-PUT flow (`POST /files/uploads` `201` → simulate PUT → `POST /files/{id}/complete` `200` → bind via `POST /conversations` `202` with `content=""`).
  - Multipart big-video flow (`POST /files/uploads` `201` mode=multipart → `POST /files/{id}/upload-parts` `200` → simulate part PUTs → `POST /files/{id}/complete` `200` → `GET /files/{id}/content` with `Range: bytes=0-1023` `206` & invalid range `416`).
  - Security checks: CSRF required on all mutating endpoints, `413` on oversized init OR tampered oversize object at `complete`, `404` on `/content` before `complete`, MIME-tiered CSP verified (`text/html`, `image/svg+xml`, `application/pdf`, `video/mp4`), `409` on deleting bound file during running turn, cross-user `404`.
  - Disabled mode (`storage.enabled=false`): all 7 file endpoints + non-empty `file_ids` submit return `503 storage_disabled`.
- [ ] **Step 2: Run tests and confirm RED**
- [ ] **Step 3: Implement `api/v1/files.py`, wire dependencies/router/conversations/system/auth, and update exact-config assertions in `test_auth.py` / `test_system.py` / `e2e_support/app.py`**
- [ ] **Step 4: Run verification gates**
  Run: `uv run ruff check backend && uv run mypy backend/app && env -u ALL_PROXY -u all_proxy uv run pytest backend/tests/unit/api/ backend/tests/integration/http/ -v`
  Expected: All checks and tests PASS.

## Handoff

Record OpenAPI route inventory, golden fixture updates, and exact ruff/mypy/pytest output before proceeding to P05.
