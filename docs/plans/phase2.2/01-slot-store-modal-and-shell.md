# Phase 2.2 P01：通用槽位 Store、AppModal 栈与 AppShell 响应式重构 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立独立于 `useFileStore` 的 `useWorkspaceSlotStore`、共享格式化工具、`<Teleport to="body">` + `size="xl"` + 栈顶 `Esc` 的 `AppModal`，以及支持 `1025–1439px` 自动软收起左栏、`1px` 拖拽调宽与 `:inert` 焦点保护的 `AppShell`。

**Architecture:** 壳层状态从 `useFileStore` 完整剥离至 `useWorkspaceSlotStore`（持久化 `overviewPinned` 与宽度偏好），`AppModal` 借助模块级弹窗栈管理引用计数滚动锁与栈顶 `Escape`，`AppShell` 改用通用右侧 `#inspector` / `#slot` 槽位宽度 CSS 变量并响应中屏自动软收起。

**Tech Stack:** Vue 3, TypeScript strict, Pinia, Vitest, CSS Custom Properties

**Spec:** `docs/specs/phase2.2/SPEC.md`

## Global Constraints

- 严格遵守 TypeScript `strict` 与 `noUncheckedIndexedAccess`，零 `any`；
- 零裸颜色值，全部样式消费语义 CSS Token；
- 收起态侧栏必须同时设置 `:inert` 与 `visibility: hidden`；
- `AppModal` 必须在 SSR (`renderToString`) 与浏览器客户端两端安全运行（SSR 禁用 Teleport 避免测试崩溃）。

## Review Focus

- `localStorage` 不可用或被禁用/损坏 JSON 时，`useWorkspaceSlotStore` 不得抛异常且应安全回退默认宽度与 `overviewPinned=false`；
- 双弹窗叠放（全屏预览 + 删除确认）按 `Escape` 仅关闭顶层确认弹窗，且关闭顶层后 `document.body.style.overflow` 仍保持 `"hidden"` 直到全部弹窗关闭；
- 在 `1025–1439px` 自动软收起左栏后，若用户手动点开左栏，之后关闭右侧槽位不应意外干扰左栏状态；
- `768–1024px` 收起左栏后再打开右侧抽屉，左侧不得出现 `252px` 幽灵列；
- SSR 渲染下 `AppShell` 与 `AppModal` 不可访问未定义的 `window`/`document`。

---

### Task 1: 共享格式化纯函数 `frontend/src/utils/format.ts`

**Files:**
- Create: `frontend/src/utils/format.ts`
- Test: `frontend/tests/unit/workspace-slot-and-utils.test.ts`

**Interfaces:**
- Produces:
  - `formatBytes(bytes: number): string`
  - `formatLocalDateTime(date: Date, includeTime?: boolean): string`
  - `formatRelativeTime(isoString: string, now?: Date): string`

- [ ] **Step 1: Write unit tests for `formatBytes`, `formatLocalDateTime`, and `formatRelativeTime`**
- [ ] **Step 2: Implement `frontend/src/utils/format.ts` covering B/KB/MB/GB, local timezone `YYYY-MM-DD` (never UTC ISO), and concise Chinese relative time**
- [ ] **Step 3: Run `pnpm --dir frontend test tests/unit/workspace-slot-and-utils.test.ts`**

### Task 2: 新建 `useWorkspaceSlotStore` 并解耦 `useFileStore`

**Files:**
- Create: `frontend/src/stores/workspace-slot.ts`
- Modify: `frontend/src/stores/files.ts`
- Modify: `frontend/src/stores/index.ts`
- Test: `frontend/tests/unit/workspace-slot-and-utils.test.ts`

**Interfaces:**
- Produces (`useWorkspaceSlotStore`):
  - `WorkspaceSlotItem = { kind: "overview"; id: "pinned" } | { kind: "file"; id: EntityId } | { kind: "todo"; id: string } | { kind: "subagent"; id: string } | { kind: "task"; id: string }`
  - Actions: `toggleOverviewPopover`, `openOverviewPopover`, `closeOverviewPopover`, `setOverviewPinned`, `openSlot`, `closeSlot`, `goBack`, `focusDockedOverview`, `focusLastDetail`, `setSlotWidth`, `openFullscreenFile`, `closeFullscreenFile`, `syncConversation`, `handleFileDeleted`, `resetAll`
- Produces (`useFileStore`):
  - Add `FileFilterKind = "all" | "last" | FileKind`, `lastDeletedFileId: EntityId | null`, `deletedEventSeq: number`, `fileCountsForConversation(conversationId, activeTurnId)`
  - Keep `filesForConversation`, `filteredFilesForConversation(conversationId, activeTurnId?)`, `getFileById(fileId)`

- [ ] **Step 1: Add unit tests for `useWorkspaceSlotStore` state machine (popover toggle, pin/unpin, dock switcher, history back, conversation switch, deleted file cleanup, corrupted localStorage fallback)**
- [ ] **Step 2: Implement `frontend/src/stores/workspace-slot.ts` and refactor `frontend/src/stores/files.ts` (decouple `inspectorOpen` and broadcast file deletion via `deletedEventSeq` + `lastDeletedFileId`)**
- [ ] **Step 3: Export from `frontend/src/stores/index.ts` and run targeted tests**

### Task 3: 加固 `AppModal.vue`（Teleport、`size="xl"`、栈顶 Esc、引用计数锁）

**Files:**
- Modify: `frontend/src/components/AppModal.vue`
- Modify: `frontend/src/styles/global.css`
- Test: `frontend/tests/unit/workspace-slot-and-utils.test.ts`

**Interfaces:**
- Produces (`AppModal.vue`):
  - Props add `size?: "sm" | "md" | "xl"` (default `"sm"`) and `flush?: boolean` (default `false`)
  - Exports `getActiveModalCount()` (internal module stack)

- [ ] **Step 1: Add module-level modal stack + ref-counted body scroll lock + `<Teleport to="body" :disabled="isSsr">` + `.mera-dialog--xl` / `.mera-dialog--flush` styling**
- [ ] **Step 2: Verify nested modal Escape order & scroll lock in unit tests**

### Task 4: 重构 `AppShell.vue`、新增 `⌘.` 快捷键与更新 `AppShortcutsDialog.vue`

**Files:**
- Modify: `frontend/src/components/AppShell.vue`
- Modify: `frontend/src/composables/useWorkspaceShortcuts.ts`
- Modify: `frontend/src/components/AppShortcutsDialog.vue`
- Modify: `frontend/src/styles/global.css`
- Test: `frontend/tests/unit/app-shell-three-col.test.ts`

**Interfaces:**
- Produces (`AppShell.vue`):
  - Props add `inspectorWidth?: number`, `dropEnabled?: boolean`
  - Emits add `resizeInspector: [width: number]`, `dropFiles: [files: File[]]`
  - Applies `:inert="sidebarCollapsed"` and `:inert="!inspectorOpen"`
  - Implements `1025–1439px` auto-soft-collapse of left sidebar when right slot opens (and restores when closed unless user manually toggled left sidebar)
  - Implements `1px` draggable splitter with keyboard `ArrowLeft`/`ArrowRight`
  - Hosts full-workspace `.app-shell__drop-overlay` on `.app-shell__main`
- Produces (`useWorkspaceShortcuts.ts`):
  - Adds optional `onToggleOverview?: () => void` bound to `⌘.` / `Ctrl+.`

- [ ] **Step 1: Implement `AppShell.vue` updates, `useWorkspaceShortcuts.ts` `⌘.` support, `AppShortcutsDialog.vue` copy update, and fix `@media (max-width: 64rem)` selector specificity**
- [ ] **Step 2: Update & run `tests/unit/app-shell-three-col.test.ts` and `pnpm --dir frontend typecheck`**
