# Phase 2.2 P03：Composer/卡片加固、单实例预览外壳与 8 类电商预览器升级 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 清零上传、卡片、8 类文件预览器与全局样式的全部剩余 P0/P1/P2/P3 缺陷，打造面向电商商家的高可读、高可控文件渲染与上传体验。

**Architecture:** 引入轻量预览缓存与状态记忆（`preview-cache.ts`）确保侧栏 ↔ 全屏零重拉不丢状态；按平级无嵌套语义重构 `AppFileCard`；逐一升级 8 类预览器（表格数值右对齐/本地日期/行号/搜索/单行 Sheet/CSV 残行清洗、图片棋盘格/分辨率/缩放、视频关栏停播与 HEVC 降级、HTML 白纸底与 `375px` 手机视图、代码换行与诚实截断复制、PDF 降级、兜底卡隐藏技术路径）并在 `global.css` 统一修复按钮内边距、双滚动条与触控热区。

**Tech Stack:** Vue 3, TypeScript strict, Lucide icons, `read-excel-file/browser` (lazy chunk), Vitest

**Spec:** `docs/specs/phase2.2/SPEC.md`

## Global Constraints

- `HtmlSandboxPreview` 必须严守 `sandbox="allow-scripts"` 且绝不可加入 `allow-same-origin`；
- `read-excel-file/browser` 必须保持动态 `import()` 懒加载；
- 所有数值区域必须启用 `font-variant-numeric: tabular-nums`；
- 业务组件零裸颜色值；`prefers-reduced-motion: reduce` 完整兼容。

## Review Focus

- 超 1 MiB 截断 CSV 末尾落在多字节中文或未闭合引号中时，必须清洗残行且不得抛异常；
- Excel `Date` 单元格在东八区等非 UTC 时区必须显示本地日期 `YYYY-MM-DD`，不得偏移到前一天；
- 携带附件点击发送时，`submitting` 态绝不得闪现红色 `AlertCircle`；
- 在右侧预览栏删除 `staging` 附件后，输入框中对应芯片必须立即消失；
- `AppFileCard` 聚焦内部下载或删除按钮按 `Enter`/`Space` 时不得触发外层预览。

---

### Task 1: 加固 `AppChatComposer.vue` 与 `errors/catalog.ts`

**Files:**
- Modify: `frontend/src/components/AppChatComposer.vue`
- Modify: `frontend/src/api/files.ts` (emit optional `onPhaseChange` for `uploading` → `finalizing`)
- Modify: `frontend/src/errors/catalog.ts`
- Test: `frontend/tests/unit/file-upload-and-cards.test.ts`

- [ ] **Step 1: Add `finalizing` status before `completeFileUpload`, fix `submitting` template branch so `AlertCircle` only renders for `status === 'failed'`, add file size text with `tabular-nums`, expose `hasPendingAttachments()`, watch `fileStore.deletedEventSeq` to drop deleted `staging` chips**
- [ ] **Step 2: Sanitize `storage_cors_etag_missing` message in `frontend/src/errors/catalog.ts` for non-technical merchants (keep technical hint in console error only)**
- [ ] **Step 3: Add unit tests for `submitting` rendering, `hasPendingAttachments`, and `staging` deletion sync**

### Task 2: 重构 `AppFileCard.vue` 与 `AppAgentLoop.vue` 多产物 2 列网格

**Files:**
- Modify: `frontend/src/components/AppFileCard.vue`
- Modify: `frontend/src/components/AppAgentLoop.vue`
- Test: `frontend/tests/unit/file-upload-and-cards.test.ts`

- [ ] **Step 1: Refactor `AppFileCard.vue` into non-nested `<div class="file-card">` with sibling `<button class="file-card__trigger">` and `.file-card__actions`; add lazy `image/*` thumbnail with fallback, `产物`/`上传` label, shared `formatBytes`, and `aria-current` for `active`**
- [ ] **Step 2: Group consecutive `file-card` segments in `AppAgentLoop.vue` into `.agent-loop__file-grid` (2-column compact grid)**
- [ ] **Step 3: Run `tests/unit/file-upload-and-cards.test.ts`**

### Task 3: 升级 `AppFilePreview.vue`（缓存、≤4 头部操作、门户更多菜单、固定工具栏）与 8 类预览器

**Files:**
- Create: `frontend/src/components/preview/preview-cache.ts`
- Modify: `frontend/src/components/preview/csv-parser.ts`
- Modify: `frontend/src/components/AppFilePreview.vue`
- Modify: `frontend/src/components/preview/TablePreview.vue`
- Modify: `frontend/src/components/preview/ImagePreview.vue`
- Modify: `frontend/src/components/preview/MediaPreview.vue`
- Modify: `frontend/src/components/preview/HtmlSandboxPreview.vue`
- Modify: `frontend/src/components/preview/CodeTextPreview.vue`
- Modify: `frontend/src/components/preview/MarkdownPreview.vue`
- Modify: `frontend/src/components/preview/PdfPreview.vue`
- Modify: `frontend/src/components/preview/BinaryFallbackCard.vue`
- Test: `frontend/tests/unit/file-previewers.test.ts`

- [ ] **Step 1: Create `preview-cache.ts` (LRU 5 entries + per-file UI state: sheet index, search query, zoom, view modes) and enhance `csv-parser.ts` (`stripIncompleteTrailingRow` for `truncatedBytes` + `detectNumericColumns`)**
- [ ] **Step 2: Refactor `AppFilePreview.vue` header (`≤4` visible buttons, `< 1/N >` pager, meta subtitle, body-teleported `···` menu with Locate / Copy Link / Delete, skeleton loading, `active` prop passed to `MediaPreview`)**
- [ ] **Step 3: Upgrade all 8 previewers per SPEC §5.2 (`TablePreview`, `ImagePreview`, `MediaPreview`, `HtmlSandboxPreview`, `CodeTextPreview`, `MarkdownPreview`, `PdfPreview`, `BinaryFallbackCard`)**
- [ ] **Step 4: Run `tests/unit/file-previewers.test.ts`**

### Task 4: 全局样式、双主题、无障碍与移动端触控收口

**Files:**
- Modify: `frontend/src/styles/tokens.css` (add `--checker-a` / `--checker-b` dual-theme tokens)
- Modify: `frontend/src/styles/global.css`

- [ ] **Step 1: Fix base `.primary-button`/`.secondary-button` inline-flex/padding/text-decoration, merge duplicate `.workspace-header`, fix mobile header wrap, add bubble card hover contrast, enforce `≥12px` badges, `tabular-nums`, `24px`/`44px` touch targets, single-scroll preview layout, checkerboard, Dock bar, Overview Popover, splitter, and dropzone overlay styles**
- [ ] **Step 2: Run `pnpm --dir frontend typecheck && pnpm --dir frontend test && pnpm --dir frontend build`**
