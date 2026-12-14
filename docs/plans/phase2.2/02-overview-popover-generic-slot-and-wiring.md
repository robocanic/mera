# Phase 2.2 P02：可钉住 Overview Popover、通用右侧槽位与工作区接线 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 构建顶栏安静触发的可钉住 `AppOverviewPopover` 与通用右侧槽位壳层 `AppWorkspaceSlot`，完成 `useConversationWorkspace` / `ConversationWorkspaceView` 接线、切会话在途上传确认拦截与 `activeFileId` 双向联动。

**Architecture:** `AppOverviewBody` 作为纯展示/交互内容组件同时服务于未钉住的 `AppOverviewPopover` 与停靠态的 `AppWorkspaceSlot(kind="overview")`；`AppWorkspaceSlot` 统一托管 Dock 双项切换条、历史返回、`< 1/N >` 翻页、body 门户更多菜单、删除确认弹窗与 `xl` 全屏弹窗；`ConversationWorkspaceView` 保持顶栏极简（零 HITL 告警）并拦截未完成上传的会话切换。

**Tech Stack:** Vue 3, TypeScript strict, Pinia, Lucide icons, Vitest

**Spec:** `docs/specs/phase2.2/SPEC.md`

## Global Constraints

- 顶栏右侧严禁出现「待确认」或黄色警告胶囊；
- 不得预埋假 Todo 或假 SubAgent 占位 UI（无数据源时对应区块零渲染）；
- 删除文件确认弹窗与全屏预览弹窗共享 `AppModal` 全局栈，按 `Esc` 优先关确认弹窗；
- 保持向后兼容关键 `data-testid`（如 `file-filter-*`, `file-preview-modal`, `file-preview-expand`, `preview-table`, `preview-html-iframe` 等）或同步更新对应 E2E。

## Review Focus

- 在未钉住 Popover 中点击外部空白或按 `Escape` 必须收起 Popover，点击内部筛选按钮不得误关 Popover；
- 钉住 Overview 且已打开某文件时，删除该文件必须自动切回停靠的 Overview 视图并隐藏 Dock 详情标签，不得留空壳；
- 切换会话或新建对话时若 `composerRef.hasPendingAttachments()` 为真，必须弹出 `AppConfirmDialog`；取消则停留在原对话且上传继续，确认后才中止上传并跳转；
- 文件数 `> 50` 且 `hasMoreFiles=true` 时，顶栏总览角标显示 `${count}+` 而非截断数 `50`。

---

### Task 1: 实现 `AppOverviewBody.vue` 与 `AppOverviewPopover.vue`

**Files:**
- Create: `frontend/src/components/AppOverviewBody.vue`
- Create: `frontend/src/components/AppOverviewPopover.vue`
- Test: `frontend/tests/unit/overview-and-slot.test.ts`

**Interfaces:**
- Produces (`AppOverviewBody.vue`):
  - Props: `files`, `filteredFiles`, `filterKind`, `counts`, `activeFileId`, `loading`, `hasMore`, `loadingMore`, `error`, `hasMoreTotal`
  - Emits: `selectFile`, `deleteFile`, `filterChange`, `loadMore`, `retry`, `triggerUpload`
  - Supports `#sections` slot for future Todo/SubAgent blocks (zero chrome when unused)
  - Uses `.mera-skeleton` loading cards and guided empty state with upload CTA
  - Complete `role="tablist"` with `aria-controls` + `ArrowLeft`/`ArrowRight` roving focus
- Produces (`AppOverviewPopover.vue`):
  - Props: `open`, `pinned`
  - Emits: `close`, `pin`
  - Teleports to `body` (SSR-safe), closes on outside click / Escape

- [ ] **Step 1: Implement `AppOverviewBody.vue` and `AppOverviewPopover.vue`**
- [ ] **Step 2: Write SSR & interaction unit tests in `tests/unit/overview-and-slot.test.ts`**

### Task 2: 实现通用右侧槽位 `AppWorkspaceSlot.vue` 并保留 `AppFilePanel.vue` 兼容包装或导出

**Files:**
- Create: `frontend/src/components/AppWorkspaceSlot.vue`
- Modify: `frontend/src/components/AppFilePanel.vue` (retire legacy 24rem modal hack or delegate cleanly so existing imports stay green)
- Modify: `frontend/src/components/index.ts`
- Test: `frontend/tests/unit/overview-and-slot.test.ts`

**Interfaces:**
- Produces (`AppWorkspaceSlot.vue`):
  - Consumes `useWorkspaceSlotStore` + file props (`files`, `filteredFiles`, `activeFile`, `filterKind`, `counts`, `loading`, `hasMore`, `loadingMore`, `error`, `onDeleteFile`)
  - Renders Dock bar (`[📌 总览]` ↔ `[详情项标题]`) whenever `overviewPinned && lastDetailItem !== null`
  - Renders `AppOverviewBody` when `activeItem.kind === "overview"` and `AppFilePreview` when `activeItem.kind === "file"`
  - Hosts `AppModal(size="xl", flush)` for fullscreen file preview (single-state handoff) & `AppConfirmDialog` for file deletion

- [ ] **Step 1: Implement `AppWorkspaceSlot.vue` and update `frontend/src/components/index.ts`**
- [ ] **Step 2: Update `AppFilePanel.vue` to use `size="xl"` / `flush` and non-nested cards if still imported by unit tests**
- [ ] **Step 3: Run `tests/unit/overview-and-slot.test.ts`**

### Task 3: 接线 `useConversationWorkspace.ts`、`ConversationWorkspaceView.vue`、`AppMessageList.vue`、`AppMessageBubble.vue`、`AppAgentLoop.vue`

**Files:**
- Modify: `frontend/src/views/useConversationWorkspace.ts`
- Modify: `frontend/src/views/ConversationWorkspaceView.vue`
- Modify: `frontend/src/components/AppMessageList.vue`
- Modify: `frontend/src/components/AppMessageBubble.vue`
- Modify: `frontend/src/components/AppAgentLoop.vue`

**Interfaces:**
- Produces (`useConversationWorkspace.ts`):
  - Integrates `useWorkspaceSlotStore` (`overviewPopoverOpen`, `overviewPinned`, `slotOpen`, `activeFileId`, `slotWidth`, `toggleOverview`, `pinOverview`, `openFilePreview`, `closeSlot`, `setSlotWidth`, `fileCounts`, `activeTurnId`)
  - Removes stale `fileStore.inspectorOpen` dependencies
- Produces (`ConversationWorkspaceView.vue`):
  - Quiet topbar `[总览]` button (with dynamic `aria-label`, `50+` badge when `hasMoreFiles`, `⌘.` shortcut) + quick right-slot toggle button when `lastDetailItem` or `overviewPinned`
  - Renders `AppOverviewPopover` and `#inspector` → `AppWorkspaceSlot`
  - Intercepts conversation switch / new chat with `AppConfirmDialog` when `composerRef.hasPendingAttachments()` is true
  - Forwards `AppShell` `@drop-files` to `composerRef.addFiles`
  - Passes `:active-file-id` through `AppMessageList` → `AppMessageBubble` & `AppAgentLoop`

- [ ] **Step 1: Wire `useConversationWorkspace.ts` and `ConversationWorkspaceView.vue`**
- [ ] **Step 2: Pass `activeFileId` through `AppMessageList`, `AppMessageBubble`, `AppAgentLoop` and support `locateFile` scroll-into-view**
- [ ] **Step 3: Run `pnpm --dir frontend typecheck` and existing workspace tests**
