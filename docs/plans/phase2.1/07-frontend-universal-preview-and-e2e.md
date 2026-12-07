# P07: Universal File Panel, 8 Safe Previewers (HTML Sandbox & Lazy `.xlsx`), Playwright E2E & MinIO+OpenSandbox Smoke Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (recommended) or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Install `read-excel-file` (`^9.3.24`), build `AppFilePanel.vue`, `AppFilePreview.vue`, and all 8 MIME previewers (Image, Media, Markdown, Code/Text/JSON, CSV/TSV, lazy `.xlsx` multi-sheet table, strict no-`allow-same-origin` HTML sandbox iframe, PDF native iframe, plus Binary fallback & fullscreen Modal), wire Playwright E2E, run real local Docker MinIO + OpenSandbox smoke verification, and close out Phase 2.1 documentation.

**Architecture:** A pure classifier `resolvePreviewKind(mimeType, filename)` dispatches each file to one dedicated previewer component. Native streaming formats (`image`, `media`, `pdf`) point directly to `/api/v1/files/{id}/content`; fetched formats (`markdown`, `code`, `csv`, `xlsx`, `html`) use `AbortController`-managed `fetch()` with preview byte/row limits and cancel cleanly on unmount or file switch. `read-excel-file/browser` is loaded via dynamic `import()` so the initial chat bundle pays zero extra bytes.

**Tech Stack:** Vue 3, TypeScript strict, `read-excel-file@^9.3.24`, DOMPurify, Vite code-splitting, Vitest, Playwright, Docker Compose (PostgreSQL + Redis + MinIO + OpenSandbox).

**Spec & Frozen Inputs:** `docs/specs/phase2.1/SPEC.md` (§4.8, §6 DoD), `docs/contracts/phase2.1/adr-001-storage-and-files.md`.

**Prerequisites:** P05 and P06 completed.

**Exclusive Scope:** `frontend/package.json`, `frontend/pnpm-lock.yaml`, `frontend/src/components/AppFilePanel.vue`, `frontend/src/components/AppFilePreview.vue`, `frontend/src/components/preview/*`, `frontend/src/components/index.ts`, `frontend/src/views/ConversationWorkspaceView.vue`, `frontend/src/styles/global.css`, `frontend/tests/unit/file-previewers.spec.ts`, `frontend/e2e/files.spec.ts`, `docs/specs/phase2.1/SPEC.md`, `docs/plans/phase2.1/00-overview.md`, `docs/plans/overview.md`.

**Prohibitions:** Never add `allow-same-origin`, `allow-top-navigation`, or `allow-popups` to `HtmlSandboxPreview`'s `<iframe>`. Never render SVG inline via `v-html` (always use `<img>`). Never statically import `read-excel-file` at top level.

## Global Constraints

- `HtmlSandboxPreview` MUST render `<iframe sandbox="allow-scripts" referrerpolicy="no-referrer" :srcdoc="htmlText">` (and toggle cleanly with raw source view).
- CSV/TSV and `.xlsx` tables MUST cap rendered viewport to max 500 rows × 50 columns with a clear truncation banner + Download CTA.
- Text/code preview MUST cap fetched preview display at 1 MiB with a truncation notice + Download CTA.
- Vite production build MUST emit `read-excel-file` into a separate lazy async chunk (verified from `vite build` output).

## Review Focus

- `resolvePreviewKind` accurately routes `.md`, `.csv`/`.tsv`, `.xlsx`, `.html`, `.pdf`, `.svg`, images, audio/video, common code extensions (`.py`, `.ts`, `.js`, `.json`, `.yaml`, `.sh`, `.sql`, `.css`), and routes legacy `.xls` / `.docx` / `.zip` to `binary`.
- `HtmlSandboxPreview` test explicitly asserts `iframe.getAttribute("sandbox") === "allow-scripts"` and does NOT contain `allow-same-origin`, plus `referrerpolicy === "no-referrer"`.
- `TablePreview` handles RFC 4180 quoted multiline CSV cells, multi-sheet `.xlsx` tab switching via `read-excel-file/browser`, corrupt `.xlsx` graceful fallback to download card, and row/column truncation notice.
- Switching rapidly between two fetched previews aborts the first request and never allows a stale response to overwrite the newly selected file's preview.
- Full Playwright E2E + real Docker MinIO & OpenSandbox smoke verify every DoD item in `docs/specs/phase2.1/SPEC.md` §6.

---

### Task 1: Preview Classifier, RFC 4180 CSV Parser & 8 Safe Previewer Components

**Files:**
- Modify: `frontend/package.json` (`pnpm --dir frontend add read-excel-file@^9.3.24`)
- Create: `frontend/src/components/preview/resolve-preview.ts`
- Create: `frontend/src/components/preview/csv-parser.ts`
- Create: `frontend/src/components/preview/ImagePreview.vue`
- Create: `frontend/src/components/preview/MediaPreview.vue`
- Create: `frontend/src/components/preview/MarkdownPreview.vue`
- Create: `frontend/src/components/preview/CodeTextPreview.vue`
- Create: `frontend/src/components/preview/TablePreview.vue`
- Create: `frontend/src/components/preview/HtmlSandboxPreview.vue`
- Create: `frontend/src/components/preview/PdfPreview.vue`
- Create: `frontend/src/components/preview/BinaryFallbackCard.vue`
- Create: `frontend/tests/unit/file-previewers.spec.ts`

**Interfaces:**
- Produces in `resolve-preview.ts`: `PreviewKind = "image" | "media" | "markdown" | "code" | "csv" | "xlsx" | "html" | "pdf" | "binary"` and `resolvePreviewKind(mimeType: string, filename: string) -> PreviewKind`.
- Produces in `csv-parser.ts`: `parseDelimitedTable(text: string, delimiter: "," | "\t", limits?: { maxRows: number; maxCols: number }) -> ParsedTable`.

- [ ] **Step 1: Install `read-excel-file@^9.3.24` in `frontend/`**
- [ ] **Step 2: Write failing unit/component tests in `frontend/tests/unit/file-previewers.spec.ts`**
  - Test `resolvePreviewKind` across all 9 categories (including `.svg` → `image`, `.xls` → `binary`, `.xlsx` → `xlsx`).
  - Test `parseDelimitedTable` with quoted commas, escaped `""`, embedded newlines, TSV, and 500-row / 50-col truncation flags.
  - Test each previewer component:
    - `ImagePreview` renders `<img>` (never inline SVG DOM) + zoom toggle.
    - `MediaPreview` renders `<video controls>` / `<audio controls>`.
    - `MarkdownPreview` renders sanitized `AppMarkdown` + source toggle.
    - `CodeTextPreview` formats JSON, shows truncation notice > 1 MiB, copies text.
    - `TablePreview` renders CSV and multi-sheet `.xlsx` (mocking/testing `read-excel-file/browser` lazy import) + corrupt fallback.
    - `HtmlSandboxPreview` asserts `sandbox="allow-scripts"` (no `allow-same-origin`), `referrerpolicy="no-referrer"`, `srcdoc`, and source toggle.
    - `PdfPreview` renders `<iframe :src="inlineUrl">` + open-in-new-tab link.
    - `BinaryFallbackCard` displays metadata, SHA-256 prefix, and download CTA.
- [ ] **Step 3: Run tests and confirm RED**
  Run: `pnpm --dir frontend test tests/unit/file-previewers.spec.ts`
- [ ] **Step 4: Implement classifier, CSV parser, and all 8 previewer components**
- [ ] **Step 5: Run tests and confirm GREEN**
  Run: `pnpm --dir frontend test tests/unit/file-previewers.spec.ts`

### Task 2: `AppFilePanel.vue`, `AppFilePreview.vue` (with Wide Modal) & Workspace Integration

**Files:**
- Create: `frontend/src/components/AppFilePanel.vue`
- Create: `frontend/src/components/AppFilePreview.vue`
- Modify: `frontend/src/components/index.ts`
- Modify: `frontend/src/views/ConversationWorkspaceView.vue`
- Modify: `frontend/src/styles/global.css`
- Modify: `frontend/tests/unit/file-previewers.spec.ts`

**Interfaces:**
- Produces `AppFilePanel.vue`: renders either file list (with `全部 | 产物 | 上传` filter tabs + `AppFileCard` list + delete confirmation) or `AppFilePreview.vue` (with Back-to-List, Fullscreen Modal toggle via `AppModal`, Download, Delete, and AbortController-backed content fetch).

- [ ] **Step 1: Write failing integration tests in `frontend/tests/unit/file-previewers.spec.ts`**
  - Panel filter tabs (`all`/`artifact`/`upload`), switching from list to preview and back, fullscreen modal open/close, delete confirmation flow, and rapid file switch aborting in-flight fetch.
- [ ] **Step 2: Implement `AppFilePanel.vue`, `AppFilePreview.vue`, wire into `ConversationWorkspaceView.vue` `#inspector` slot, and style cleanly using CSS tokens**
- [ ] **Step 3: Run frontend build & verify lazy `.xlsx` chunk separation**
  Run: `pnpm --dir frontend typecheck && pnpm --dir frontend test && pnpm --dir frontend build`
  Expected: PASS, and `vite build` output shows `read-excel-file` in an async lazy chunk separate from main `index-*.js`.

### Task 3: Playwright E2E, Local Docker MinIO + OpenSandbox Smoke & Handoff Closeout

**Files:**
- Create: `frontend/e2e/files.spec.ts`
- Modify: `docs/specs/phase2.1/SPEC.md` (status → Completed with date)
- Modify: `docs/plans/phase2.1/00-overview.md` (status & exact verification commands/results)
- Modify: `docs/plans/overview.md` (mark Phase 2.1 Completed with links)

- [ ] **Step 1: Write and run Playwright E2E (`frontend/e2e/files.spec.ts`)**
  - Covers: browser direct upload (both single PUT & multipart progress bar + cancel) + file-only submit → `persist_and_show_file` placeholder card transitioning to ready card via SSE `agent.file.created` → clicking card opens right sidebar → preview Markdown, CSV, `.html` (verifying sandboxed iframe), `.xlsx`, video Range player, and download → wide modal expand → delete single file → delete conversation.
- [ ] **Step 2: Run real object storage (public OSS or local MinIO + CORS) + OpenSandbox smoke**
  - Verify `S3ObjectStorageProvider` against real MinIO/OSS (`ensure_bucket(public_read=True, cors_allowed_origins=...)`, single Presigned PUT, >16 MiB big-video Multipart Presigned Upload + `complete_multipart_upload`, `head_object`, 8 KiB `read_object_head`, ranged `open_object_stream`, `abort_multipart_upload`, `delete_object`).
  - Verify full Agent vertical flow: direct upload CSV & >16 MiB MP4 video → OpenSandbox downloads via public short URL in `bash` → generates `.html`, `.xlsx`, and `.png` → `persist_and_show_file` persists to OSS & PostgreSQL → preview/Range-seek/download via HTTP API → conversation delete removes sandbox container and OSS objects.
- [ ] **Step 3: Run full repository quality gate and rebuild embedded SPA if needed**
  ```bash
  uv run ruff check backend
  uv run mypy backend/app
  env -u ALL_PROXY -u all_proxy uv run pytest
  pnpm --dir frontend typecheck
  pnpm --dir frontend test
  pnpm --dir frontend build
  ```
- [ ] **Step 4: Update `docs/specs/phase2.1/SPEC.md`, `docs/plans/phase2.1/00-overview.md`, and `docs/plans/overview.md` with exact verification handoff records**

## Handoff

Phase 2.1 complete once all 6 DoD criteria in `docs/specs/phase2.1/SPEC.md` §6 and all repository quality gates pass with recorded evidence.
