# P06: Frontend Types/API (Direct + Multipart XHR Uploader), `useFileStore`, Placeholder Card & 3-Column Shell Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (recommended) or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add strict TypeScript file/upload types & parsers, build `api/files.ts` with hybrid browser direct-to-S3 upload (single `XHR PUT` for small files + `File.slice` 3-concurrency `XHR PUT` multipart uploader with per-part retry, URL refresh, `ETag` extraction, real percentage progress, and mid-upload abort for large videos), add `useFileStore` with `agent.file.created` SSE integration, render `persist_and_show_file` placeholder-to-ready `AppFileCard` in `AppAgentLoop`, and upgrade `AppShell` to a 3-column collapsible layout.

**Architecture:** Follow Mera frontend layer boundaries strictly: `types/` parses `unknown` with `assertOnlyKeys`, `api/files.ts` owns direct-to-S3 transport (never reading large videos into a full JS `ArrayBuffer`; slicing only 8 MiB parts via `File.slice`), `stores/files.ts` manages per-conversation file lists + active preview selection + right sidebar open state, and components stay purely presentational. Preview body components (`AppFilePanel` / `AppFilePreview` and 8 MIME previewers) are isolated to P07.

**Tech Stack:** Vue 3 (`<script setup lang="ts">`), TypeScript strict (`noUncheckedIndexedAccess`), Pinia, Element Plus, Lucide Vue, Vitest.

**Spec & Frozen Inputs:** `docs/specs/phase2.1/SPEC.md` (§4.6, §4.8), `docs/contracts/phase2.1/http-golden.json`, `docs/contracts/phase2.1/sse-golden.json`.

**Prerequisites:** P04 and P05 contracts frozen.

**Exclusive Scope:** `frontend/src/types/{api,streaming,index}.ts`, `frontend/src/api/{files,conversations,index}.ts`, `frontend/src/stores/{files,turns,stream-reducer,session,index}.ts`, `frontend/src/errors/catalog.ts`, `frontend/src/components/{AppFileCard,AppChatComposer,AppShell,AppMessageBubble,AppAgentLoop,AppToolCallCard,composer,message-list-model,index}.*`, `frontend/src/views/{ConversationWorkspaceView.vue,useConversationWorkspace.ts}`, `frontend/src/styles/*`, `frontend/tests/unit/{file-types-and-store,file-upload-and-cards,app-shell-three-col}.spec.ts` (and updated existing unit test fixtures for additive `bootstrap.config`/`turn` fields).

**Prohibitions:** Do NOT add `read-excel-file` or implement the 8 MIME previewer internals yet (P07 owns `AppFilePanel`, `AppFilePreview`, and `components/preview/*`). Zero `any`, zero `as any`, zero array-index keys, zero raw hex colors outside `tokens.css`. Never call `file.arrayBuffer()` on large uploads.

## Global Constraints

- `pnpm --dir frontend typecheck`, `pnpm --dir frontend test`, and `pnpm --dir frontend build` must stay green.
- All external JSON (HTTP & SSE `agent.file.created`) validated at runtime via strict parsers in `types/api.ts` and `types/streaming.ts`.
- Direct upload MUST use `File.slice(start, end)` per part with max concurrency 3, up to 2 retries per part, and abort all active `XMLHttpRequest` instances + call `DELETE /api/v1/files/{id}` when a chip is canceled or removed.
- Right sidebar defaults to collapsed; clicking any ready `AppFileCard` (attachment or artifact) or header toggle opens it.

## Review Focus

- `parseBootstrapResponse`, `parseUploadInitResponse`, `parseFileSummary`, `parseTurnResponse`, and `parseAgentEvent` enforce `assertOnlyKeys` with the exact Phase 2.1 keys (including `etag`, nullable `sha256`, `multipart_threshold_bytes`, `multipart_part_size_bytes`).
- Multipart uploader extracts `ETag` cleanly from `xhr.getResponseHeader("ETag")`, handles missing `ETag` (e.g., misconfigured CORS) with a clear actionable error, refreshes part URLs via `POST /api/v1/files/{id}/upload-parts` when `expires_at` approaches or more than 100 parts exist, and reports monotonic aggregate `0–100%` progress.
- `persist_and_show_file` placeholder card uses stable `tool_call_id` key so transitioning from `saving` → `ready` (on `agent.file.created`) or `failed` never flickers or gets stuck in loading.
- Blank-content user message (`content === ""`) whose attachments were all deleted renders a clean muted `附件已删除` notice instead of an empty bubble.
- Switching conversations or logging out aborts active XHR uploads (calling `DELETE /api/v1/files/{id}` best-effort) and resets preview selection cleanly.

---

### Task 1: Strict Runtime Types, Hybrid Direct/Multipart `api/files.ts`, `errors/catalog.ts`, `useFileStore` & SSE `agent.file.created`

**Files:**
- Modify: `frontend/src/types/api.ts`
- Modify: `frontend/src/types/streaming.ts`
- Modify: `frontend/src/types/index.ts`
- Create: `frontend/src/api/files.ts`
- Modify: `frontend/src/api/conversations.ts`
- Modify: `frontend/src/api/index.ts`
- Modify: `frontend/src/errors/catalog.ts`
- Create: `frontend/src/stores/files.ts`
- Modify: `frontend/src/stores/turns.ts`
- Modify: `frontend/src/stores/stream-reducer.ts`
- Modify: `frontend/src/stores/session.ts`
- Modify: `frontend/src/stores/index.ts`
- Create: `frontend/tests/unit/file-types-and-store.spec.ts`

**Interfaces:**
- Produces in `frontend/src/types/api.ts`: `FileKind`, `FileSummary`, `FileListResponse`, `FileUploadInitResponse` (`single` | `multipart`), `FileUploadPartsResponse`, and strict runtime parsers; updates `FrontendConfig` (`storage_enabled`, `max_upload_bytes`, `max_attachments_per_message`, `multipart_threshold_bytes`, `multipart_part_size_bytes`), `TurnUserMessage.attachments`, `TurnResponse.artifacts`.
- Produces in `frontend/src/api/files.ts`:
  - `initFileUpload(payload: { filename: string; size_bytes: number; content_type: string | null }) -> Promise<FileUploadInitResponse>`
  - `presignUploadParts(fileId: EntityId, partNumbers: readonly number[]) -> Promise<FileUploadPartsResponse>`
  - `completeFileUpload(fileId: EntityId, parts?: readonly { part_number: number; etag: string }[]) -> Promise<FileSummary>`
  - `uploadFileDirect(file: File, options?: { signal?: AbortSignal; onProgress?: (percent: number, loaded: number, total: number) => void; onFileIdAssigned?: (fileId: EntityId) => void; transport?: DirectPutTransport }) -> Promise<FileSummary>` (orchestrates single PUT or 3-concurrency `File.slice` multipart PUT + retry + URL refresh + `completeFileUpload`)
  - `listConversationFiles`, `deleteFile`, `buildFileContentUrl`
- Produces in `frontend/src/stores/files.ts`: `useFileStore()`.

- [ ] **Step 1: Write failing tests in `frontend/tests/unit/file-types-and-store.spec.ts`**
  - Validate golden fixtures from `docs/contracts/phase2.1/http-golden.json` & `sse-golden.json`.
  - Test `uploadFileDirect` with injectable fake `DirectPutTransport`:
    - Small file (`mode="single"`): `initFileUpload` → 1 PUT with progress callbacks → `completeFileUpload`.
    - Large video (`mode="multipart"`, e.g. 3 parts): `File.slice` chunks uploaded with max concurrency 3, retries a transient part failure once, extracts `ETag`s, refreshes additional batch via `presignUploadParts` when parts > initial batch, sends ordered `parts` to `completeFileUpload`, aggregates 0–100% progress.
    - Mid-upload `AbortSignal`: aborts in-flight PUTs and triggers `deleteFile(fileId)` cleanup.
  - Verify `stream-reducer` handles `agent.file.created` and error catalog maps `storage_disabled`, `storage_unavailable`, `file_not_found`, `file_too_large`, `file_quota_exceeded`, `file_upload_incomplete`, `file_upload_expired`.
- [ ] **Step 2: Run tests and confirm RED**
- [ ] **Step 3: Implement types, hybrid direct uploader, error catalog, store, and SSE reducer updates**
- [ ] **Step 4: Run tests and confirm GREEN**
  Run: `pnpm --dir frontend test`

### Task 2: `AppFileCard.vue`, Composer Upload Chips (with Live Progress & Cancel) & `persist_and_show_file` Placeholder-to-Ready Lifecycle

**Files:**
- Create: `frontend/src/components/AppFileCard.vue`
- Modify: `frontend/src/components/AppChatComposer.vue`
- Modify: `frontend/src/components/composer.ts`
- Modify: `frontend/src/components/AppMessageBubble.vue`
- Modify: `frontend/src/components/AppAgentLoop.vue`
- Modify: `frontend/src/components/AppToolCallCard.vue`
- Modify: `frontend/src/components/message-list-model.ts`
- Modify: `frontend/src/components/index.ts`
- Create: `frontend/tests/unit/file-upload-and-cards.spec.ts`

**Interfaces:**
- Produces `AppFileCard.vue` (`state: "saving" | "ready" | "failed"`, emits `preview`, `download`, `delete`).
- Updates `AppChatComposer.vue`: renders uploading chips with live `0–100%` progress indicator, cancel mid-upload (`abort` + `DELETE`), retry on error, click-to-preview once ready, and file-only submit.
- Updates `AppAgentLoop.vue`: lifts `persist_and_show_file` into first-class `AppFileCard` segments keyed by `toolCallId` (`saving` → `ready` / `failed`).

- [ ] **Step 1: Write failing component tests in `frontend/tests/unit/file-upload-and-cards.spec.ts`**
  - Composer: hidden upload when `storageEnabled=false`; live upload progress bar & cancel mid-upload; >`maxUploadBytes` or >`maxAttachmentsPerMessage` validation; Send disabled while uploading; file-only submit (`content=""`).
  - `AppAgentLoop`: `persist_and_show_file` placeholder → ready → click emits `preview`, plus failure state.
  - `AppMessageBubble`: renders `attachments` and muted `附件已删除` fallback.
- [ ] **Step 2: Run tests and confirm RED**
- [ ] **Step 3: Implement `AppFileCard.vue`, composer upload chips, message bubble attachments, and `AppAgentLoop` placeholder lifecycle**
- [ ] **Step 4: Run tests and confirm GREEN**

### Task 3: 3-Column Collapsible `AppShell` & Workspace Wiring

**Files:**
- Modify: `frontend/src/components/AppShell.vue`
- Modify: `frontend/src/views/ConversationWorkspaceView.vue`
- Modify: `frontend/src/views/useConversationWorkspace.ts`
- Modify: `frontend/src/styles/global.css`
- Modify: `frontend/src/styles/tokens.css`
- Create: `frontend/tests/unit/app-shell-three-col.spec.ts`

- [ ] **Step 1: Write failing layout/workspace tests in `frontend/tests/unit/app-shell-three-col.spec.ts`**
  - Right sidebar starts collapsed; clicking header button or any `AppFileCard` opens it; Escape / collapse closes it; conversation switch cancels in-flight uploads and resets preview selection.
- [ ] **Step 2: Implement 3-column `AppShell.vue`, token-based CSS, and `useConversationWorkspace.ts` wiring**
- [ ] **Step 3: Run full frontend verification gates**
  Run: `pnpm --dir frontend typecheck && pnpm --dir frontend test && pnpm --dir frontend build`
  Expected: All typecheck, unit tests, and build PASS.

## Handoff

Record modified files, unit test counts, and typecheck/test/build outputs before proceeding to P07.
