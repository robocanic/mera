# Phase 2.2 P06：原生输入重构、统一 LIFO 浮层栈与单实例全屏预览 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用原生受控自适应 `<textarea>` 彻底替代黑盒 `XSender`（根治 `Tab` 焦点陷阱、`⌘V` 截图粘贴失效、拖拽双传/遮罩卡死与全局 `⌘Z` 劫持），建立统一 LIFO 浮层 `Escape` 栈，实现侧栏 ↔ 全屏预览单实例 `<Teleport>` 迁移，并补齐路由级在途上传保护、按会话草稿隔离与快捷提问回填输入框。

**Architecture:** 先将附件上传与剪贴板能力抽离为无组件耦合的 Composable（`useComposerAttachments`、`useCopyToClipboard`）并重构 `AppChatComposer.vue`；随后引入统一 `useOverlayStack` 协调所有弹窗/浮层/菜单的 LIFO `Escape` 与焦点恢复；再改造 `AppWorkspaceSlot.vue` 用单实例 `<Teleport>` 迁移 `<AppFilePreview>`；最后在 `ConversationWorkspaceView.vue` 接入 `onBeforeRouteUpdate`/`onBeforeRouteLeave`、`beforeunload` 与快捷提问回填闭环。

**Tech Stack:** Vue 3 (`<Teleport>`, `useId`, Composition API), Vue Router guards, TypeScript strict, Vitest

**Spec:** `docs/specs/phase2.2/SPEC.md` 及已确认的审查决策（P0-1/6/7、P1-3、快捷提问改为回填输入框）

**Prerequisites / Frozen Inputs:**
- 前置：P05 已完成（依赖 `preview-cache.ts` 的 `mediaCurrentTime` 兜底与加固后的 `uploadFileDirect`）；
- 冻结输入：保持发送消息、附件上传 API 契约不变。

**Forbidden:**
- 不得再引入任何 `vue-element-plus-x` 组件或样式；
- `AppModal` / `AppWorkspaceSlot` 的 `<Teleport>` 在 SSR (`typeof document === "undefined"`) 下必须安全降级（`:disabled="!isClient"`）。

## Global Constraints

- 键盘用户必须可通过 `Tab` / `Shift+Tab` 顺畅进出聊天输入框与工具栏，零焦点陷阱；
- 弹窗/菜单关闭优先级严格遵循 `确认弹窗 > 更多菜单 > 全屏预览 > 未钉住总览浮层`；
- 未发送文本草稿按 `conversationId` 隔离，切会话严禁串台。

## Review Focus

- 中文 IME 拼写期间按 `Enter` 上屏候选词时，原生 `<textarea>` 严禁误触发送（必须检测 `event.isComposing || event.keyCode === 229`）；
- 从任意位置拖入文件并松手在 `<textarea>` 上，或拖入输入框外框，均只能触发 **1 次** 上传，且松手/拖离窗口后 `AppShell` 全屏遮罩必定归零消失；
- 聚焦输入框按 `⌘V` 粘贴剪贴板图片时，必须调用 `event.preventDefault()` 并创建 1 个上传芯片，而粘贴纯文本时正常写入文本框；
- 浏览器后退/前进手势离开存在在途或已就绪待发附件的会话时，必须弹出二次确认，点击「取消」留在原路由且不中断上传；
- 全屏预览下打开 `··· 更多` 菜单再按 `Esc`，只能关闭菜单，全屏弹窗保持打开；再按一次 `Esc` 才关闭全屏弹窗且视频播放进度不归零。

---

### Task 1: 抽离 `useComposerAttachments` / `useCopyToClipboard` 并以原生 `<textarea>` 替换 `<XSender>` (`P0-1`)

**Files:**
- Create: `frontend/src/composables/useComposerAttachments.ts`
- Create: `frontend/src/composables/useCopyToClipboard.ts`
- Modify: `frontend/src/composables/index.ts`
- Modify: `frontend/src/components/AppChatComposer.vue:1-872`
- Modify: `frontend/src/styles/global.css`（新增原生 `.chat-composer__textarea` 自适应样式，清理 `.elx-x-sender` 覆写）
- Test: `frontend/tests/ui/composer.test.ts`
- Test: `frontend/tests/unit/file-upload-and-cards.test.ts`

**Interfaces:**
- Produces (`frontend/src/composables/useComposerAttachments.ts`):
  - `export type UploadChip`（复用既有 5 态：`uploading | finalizing | ready | submitting | failed`）
  - `export function useComposerAttachments(options: { storageEnabled: Ref<boolean>; maxUploadBytes: Ref<number>; maxAttachments: Ref<number>; onError: (msg: string | null) => void })`
    返回 `{ chips, hasUploadingChips, hasFailedChips, readyFileIds, hasPendingAttachments, addFiles, retryChip, removeChip, removeUploadedFile, markSubmitting, revertSubmitting, clearSubmitted, cancelPendingUploads }`
- Produces (`frontend/src/composables/useCopyToClipboard.ts`):
  - `export function useCopyToClipboard(resetDelayMs?: number): { copied: Ref<boolean>; copy: (text: string, successToast?: string) => Promise<boolean> }`
- Produces (`AppChatComposer.vue`):
  - Props 新增：`conversationKey?: string`（用于按会话隔离草稿，默认 `"__draft__"`）、`handleLocalDrop?: boolean`（默认 `false`，在 `AppShell` 托管整区拖拽时关闭本地 drop 防双传；独立使用组件时可传 `true` 且使用 `@drop.prevent.stop`）
  - `defineExpose` 新增：`setDraft(text: string, options?: { focus?: boolean }): void`（供空态快捷提问回填）

- [ ] **Step 1: 编写 `useComposerAttachments`、`useCopyToClipboard` 与 `AppChatComposer` 原生输入单测**
  - 测试 `Enter` 发送、`Shift+Enter` 换行、IME `isComposing=true` 时 `Enter` 不发送；
  - 测试 `Tab` 键不调用 `preventDefault()`（无键盘陷阱）；
  - 测试 `paste` 携带图片文件触发上传且阻止默认行为、纯文本粘贴不触发上传；
  - 测试切换 `conversationKey` 自动保存/恢复对应草稿互不串台，`setDraft("xxx", { focus: true })` 正确回填内容；
  - 测试 `handleLocalDrop=false` 时 composer 不重复触发上传。
- [ ] **Step 2: 运行 `pnpm --dir frontend test tests/ui/composer.test.ts tests/unit/file-upload-and-cards.test.ts` 确认新用例 FAIL**
- [ ] **Step 3: 创建 `useComposerAttachments.ts` 与 `useCopyToClipboard.ts` 并在 `composables/index.ts` 导出**
- [ ] **Step 4: 重构 `AppChatComposer.vue` 移除 `XSender` 改用原生自适应 `<textarea>`，并更新 `global.css` 样式**
  - 复用 `preview/resolve-preview.ts`（或保留调用点在 P07 统一收口）保持轻量；
  - 保留全部现有 `data-testid`（`composer`、`composer-attach`、`composer-send`、`composer-file-input`、`composer-upload-chips`、`upload-chip` 等）确保向后兼容。
- [ ] **Step 5: 运行 `pnpm --dir frontend test tests/ui/composer.test.ts tests/unit/file-upload-and-cards.test.ts` 确认 PASS**

---

### Task 2: 统一 LIFO 浮层 `Escape` 调度栈 (`P0-6`)

**Files:**
- Create: `frontend/src/composables/useOverlayStack.ts`
- Modify: `frontend/src/composables/index.ts`
- Modify: `frontend/src/components/AppModal.vue:1-212`
- Modify: `frontend/src/components/AppOverviewPopover.vue:1-119`
- Modify: `frontend/src/components/AppFilePreview.vue:243-351`
- Modify: `frontend/src/components/AppConversationItem.vue:75-83`
- Modify: `frontend/src/composables/useWorkspaceShortcuts.ts:22-66`
- Test: `frontend/tests/unit/overview-and-slot.test.ts`
- Test: `frontend/tests/ui/shortcuts.test.ts`

**Interfaces:**
- Produces (`frontend/src/composables/useOverlayStack.ts`):
  - `export type OverlayLayerOptions = Readonly<{ id: symbol; modal?: boolean; lockScroll?: boolean; onEscape: () => void; onKeydown?: (event: KeyboardEvent) => void }>`
  - `export function pushOverlayLayer(layer: OverlayLayerOptions): void`
  - `export function removeOverlayLayer(id: symbol): void`
  - `export function getOverlayStackDepth(): number`
  - `export function getActiveModalStackDepth(): number`（仅计数 `modal: true` 层，向后兼容 `AppModal` 原导出）

- [ ] **Step 1: 在 `overview-and-slot.test.ts` 与 `shortcuts.test.ts` 编写 LIFO 浮层栈测试**
  - 测试依次压入 `AppModal`（全屏预览）→ `MoreMenu`（非模态）后派发 `Escape`：仅触发 `MoreMenu.onEscape`，`AppModal` 保持打开；再次派发 `Escape` 才关闭 `AppModal`；
  - 测试存在模态弹窗时 `handleWorkspaceKeydown` 屏蔽 `⌘K` / `⌘\` / `⌘/` / `⌘.` 背景快捷键；
  - 测试两个滚动锁弹窗先后关闭时，`document.body.style.overflow` 仅在最后一个关闭后恢复。
- [ ] **Step 2: 运行目标单测确认 FAIL**
- [ ] **Step 3: 实现 `useOverlayStack.ts` 并改造 `AppModal.vue`、`AppOverviewPopover.vue`、`AppFilePreview.vue`（`MoreMenu` 改为入栈，移除手写 `document` `keydown` 监听，打开后自动聚焦首项、关闭后焦点回退至 `moreTriggerRef`）、`AppConversationItem.vue`（`@keydown.esc.prevent.stop`）及 `useWorkspaceShortcuts.ts`**
- [ ] **Step 4: 运行 `pnpm --dir frontend test tests/unit/overview-and-slot.test.ts tests/ui/shortcuts.test.ts` 确认 PASS**

---

### Task 3: 侧栏 ↔ 全屏预览单实例 `<Teleport>` 迁移 (`P0-7`)

**Files:**
- Modify: `frontend/src/components/AppWorkspaceSlot.vue:205-259`
- Modify: `frontend/src/components/preview/MediaPreview.vue:1-127`
- Test: `frontend/tests/unit/overview-and-slot.test.ts`
- Test: `frontend/tests/unit/file-previewers.test.ts`

**Interfaces:**
- Behavior (`AppWorkspaceSlot.vue`):
  - `<AppModal>` 内部提供具名挂载容器 `<div ref="fullscreenHostRef" class="file-preview-modal-frame">`；
  - 仅挂载**一个** `<AppFilePreview>`，通过 `<Teleport :to="fullscreenHostRef" :disabled="!isClient || !fullscreenOpen || fullscreenHostRef === null">` 在侧栏与全屏弹窗之间迁移同一组件实例；
  - `:in-modal="fullscreenOpen"`、`:active="slotStore.slotOpen"`，切换全屏零卸载。
- Behavior (`MediaPreview.vue`):
  - 监听 `@timeupdate` / 切文件 / 卸载将 `el.currentTime` 写入 `patchPreviewUiState(props.file.id, { mediaCurrentTime })`，在 `@loadedmetadata` 时恢复已保存进度（兜底跨断点抽屉重挂载场景）。

- [ ] **Step 1: 在 `overview-and-slot.test.ts` 与 `file-previewers.test.ts` 中编写单实例与进度缓存单测**
  - 验证 `fullscreenOpen` 切换前后 `AppWorkspaceSlot` 仅存在 1 个 `AppFilePreview` 实例，不销毁重建；
  - 验证 `MediaPreview` 在 `loadedmetadata` 触发时恢复 `preview-cache` 中的 `mediaCurrentTime`。
- [ ] **Step 2: 运行目标单测确认 FAIL**
- [ ] **Step 3: 实现 `AppWorkspaceSlot.vue` 单实例 `<Teleport>` 迁移与 `MediaPreview.vue` 进度持久化**
- [ ] **Step 4: 运行 `pnpm --dir frontend test tests/unit/overview-and-slot.test.ts tests/unit/file-previewers.test.ts` 确认 PASS**

---

### Task 4: 路由级在途上传拦截、关闭页保护与空态快捷提问回填 (`P1-3`)

**Files:**
- Modify: `frontend/src/views/ConversationWorkspaceView.vue:26-170,295-320,466-486`
- Test: `frontend/tests/ui/workspace.test.ts`

**Interfaces:**
- Behavior (`ConversationWorkspaceView.vue`):
  - 注册 `onBeforeRouteUpdate` 与 `onBeforeRouteLeave`：若目标路由会离开当前会话且 `composerRef.value?.hasPendingAttachments()` 为真（且非用户已确认的放行跳转），拦截路由并打开 `pending-upload-confirm-dialog`，确认后取消暂存上传并放行目标路由；
  - 监听 `composerRef` 存在活跃上传（`uploading` / `finalizing`）时绑定 `window.addEventListener("beforeunload", handleBeforeUnload)`；
  - `handleQuickPrompt(prompt: string)` 改为调用 `composerRef.value?.setDraft(prompt, { focus: true })`，不再直接调用 `workspace.sendMessage(prompt)`（方便商家补充 SKU/商品数据，同时保留已上传附件）；
  - 向 `<AppChatComposer>` 传入 `:conversation-key="workspace.current.value?.id ?? '__draft__'"` 启用按会话草稿隔离，且保持 `:handle-local-drop="false"`。

- [ ] **Step 1: 在 `frontend/tests/ui/workspace.test.ts` 中编写失败测试**
  - 测试点击空态快捷提问后不立即发请求，而是将提示词写入输入框草稿并保留附件；
  - 测试存在待发附件时通过路由跳转触发 `onBeforeRouteUpdate` 拦截并返回 `false`，确认后才放行。
- [ ] **Step 2: 运行 `pnpm --dir frontend test tests/ui/workspace.test.ts` 确认新用例 FAIL**
- [ ] **Step 3: 更新 `frontend/src/views/ConversationWorkspaceView.vue` 实现上述逻辑**
- [ ] **Step 4: 运行 `pnpm --dir frontend test tests/ui/workspace.test.ts` 与 `pnpm --dir frontend typecheck` 确认 PASS**

## Handover / Verification

完成 P06 全部 Task 后运行：
```bash
pnpm --dir frontend typecheck
pnpm --dir frontend test
```
确认所有 UI、流式、上传与浮层栈测试全绿后进入 P07。
