# Phase 2.2 P07：电商级预览精修、无障碍与视觉收口及首屏包体瘦身 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 闭环剩余高频交互与无障碍缺陷（折叠工具抽屉 `:inert`、图片平滑缩放与拖拽平移、表格原始行号/稳定 key/全量搜索、定位到对话、拖拽柄清理、深色危险按钮对比度、移动端热区与跨平台快捷键、`DESIGN.md` 残留文案），同时通过移除全量 UI 库注册、路由懒加载、删除废弃 `AppFilePanel` 与精简流式 Markdown 依赖将首屏 JS 包体大幅瘦身。

**Architecture:** 先修体验与无障碍细节（工具折叠条、图片与表格预览、文件定位与共享分类/拖拽 Composable、双主题对比度与响应式样式），最后在测试全绿的保护下完成入口按需导入、路由懒加载与废弃依赖/死代码剥离。

**Tech Stack:** Vue 3, TypeScript strict, Element Plus (按需导入), Vite code-splitting, CSS Custom Properties, Vitest

**Spec:** `docs/specs/phase2.2/SPEC.md`、`DESIGN.md` 及审查整改清单（P0-8、P1-1/2/5/6）

**Prerequisites / Frozen Inputs:**
- 前置：P06 已完成（`XSender` 已从 `AppChatComposer.vue` 移除，释放了移除 `vue-element-plus-x` 的前提）；
- 冻结输入：保持所有 `data-testid` 向后兼容现有 Playwright E2E，保持 `read-excel-file/browser` 懒加载独立 chunk。

**Forbidden:**
- 不得在业务组件引入裸 Hex/RGB 色值；
- 列表 `v-for` 严禁使用数组 index 作为业务 key；
- 不得破坏浅/深任一主题 WCAG AA 对比度门槛（正文 ≥ 4.5:1，控件 ≥ 3:1）。

## Global Constraints

- 所有字号 ≥ `0.75rem (12px)`；移动端交互热区 ≥ `44px`；
- 折叠态隐藏区域（侧栏、槽位、工具抽屉）必须同时具备 `:inert` 与 `visibility: hidden`；
- `vite build` 需消除 `> 500 kB` 主包警告与 LightningCSS `:deep(svg)` 语法警告。

## Review Focus

- 一张 `3000×3000` 高清商品主图在 `500px` 侧栏内从 `100%` 点一次 `+` 到 `125%` 时，渲染宽度应平滑增长为适配宽度的 `1.25` 倍而非骤增到 `3750px`，且拖拽平移在 `pointercancel` 或鼠标移出窗口后不得卡在 `grabbing` 态；
- 在 600 行 Excel 表格（默认预览展示前 200 行）中搜索位于第 342 行的 SKU 时，必须能检索命中且行号列显示 `#342` 而非 `#1`，无命中时展示空态与一键清空按钮；
- 全屏弹窗或移动端抽屉打开时点击「定位到对应对话」，必须先关闭全屏/抽屉，滚入对应卡片并聚焦其内部 `.file-card__trigger` 按钮；
- Windows 平台打开快捷键说明弹窗与悬停按钮提示时，应显示 `Ctrl+K` / `Ctrl+\` / `Ctrl+.` 而非 `⌘`；
- 移除 `app.use(ElementPlus)` 与 `x-markdown-vue` 后，生产构建、登录页、工作台抽屉/下拉菜单、流式 Markdown 与全部 Vitest 单测均零缺失组件警告。

---

### Task 1: 修复 `AppToolStepGroup` 折叠态 `:inert` 与默认折叠规范 (`P0-8`)

**Files:**
- Modify: `frontend/src/components/AppToolStepGroup.vue:19-39,118-135`
- Modify: `frontend/src/styles/global.css`（`.tool-step-group__drawer` 折叠态补 `visibility: hidden`，展开态 `visibility: visible`）
- Test: `frontend/tests/ui/rendering.test.ts`

**Interfaces:**
- Behavior (`AppToolStepGroup.vue`):
  - `expanded = ref(false)` 默认折叠（遵循 `DESIGN.md` 工具轨迹默认单行折叠原则，不因 `hasActiveTool` 自动弹开打断正文）；
  - `.tool-step-group__drawer` 同时绑定 `:aria-hidden="!expanded"` 与 `:inert="!expanded || undefined"`。

- [ ] **Step 1: 在 `frontend/tests/ui/rendering.test.ts` 中编写/更新测试**
  - 验证工具运行中与已完成状态下 `AppToolStepGroup` 默认 `aria-expanded="false"` 且 `.tool-step-group__drawer` 带 `inert` 属性。
- [ ] **Step 2: 运行 `pnpm --dir frontend test tests/ui/rendering.test.ts` 确认新断言 FAIL**
- [ ] **Step 3: 修改 `AppToolStepGroup.vue` 与 `global.css`**
- [ ] **Step 4: 运行 `pnpm --dir frontend test tests/ui/rendering.test.ts` 确认 PASS**

---

### Task 2: 精修 `ImagePreview`（平滑缩放 + 拖拽平移）与 `TablePreview`（原始行号、稳定 key、全量搜索与无障碍） (`P1-2`)

**Files:**
- Modify: `frontend/src/components/preview/ImagePreview.vue:1-168`
- Modify: `frontend/src/components/preview/csv-parser.ts`（为每行附加不可变 `rowNumber: number`）
- Modify: `frontend/src/components/preview/TablePreview.vue:1-341`
- Modify: `frontend/src/styles/global.css`（`.preview-image__stage--zoomed` 平滑尺寸与 `grab`/`grabbing` 样式、`.preview-table__empty-filter` 样式）
- Test: `frontend/tests/unit/file-previewers.test.ts`

**Interfaces:**
- Produces (`csv-parser.ts`):
  - `export type ParsedTableRow = Readonly<{ rowNumber: number; cells: readonly string[] }>`（或 `ParsedTable` 保留向后兼容同时新增 `allRows: readonly ParsedTableRow[]` / `rows: readonly ParsedTableRow[]`，行号为 1-based 原始数据行号）
- Behavior (`ImagePreview.vue`):
  - `@load` 时记录自然尺寸与舞台适配基准尺寸 `fittedSize`；缩放时基于 `fittedSize * zoom` 设置图片显式宽/高（`zoom === 1` 时保持自适应约束，避免跳变）；
  - `zoom > 1` 时舞台监听 `pointerdown`/`pointermove`/`pointerup`/`pointercancel` 驱动 `scrollLeft`/`scrollTop` 拖拽平移并支持 `setPointerCapture`。
- Behavior (`TablePreview.vue`):
  - `filteredRows` 在解析后的完整数据行上执行搜索过滤，再按 `DEFAULT_MAX_PREVIEW_ROWS` 切片展示；
  - `<tr>` 使用 `:key="row.rowNumber"`（杜绝数组下标 key），行号列渲染 `{{ row.rowNumber }}`；
  - `filterQuery.trim().length > 0 && filteredRows.length === 0` 时展示“未找到匹配行”空态与「清空筛选」按钮；
  - 使用 Vue `useId()` 生成唯一 panel/tab ID，仅在多 Sheet（`props.mode === 'xlsx' && sheets.length > 1`）时为表格容器绑定 `role="tabpanel"` 与 `aria-labelledby`。

- [ ] **Step 1: 在 `frontend/tests/unit/file-previewers.test.ts` 中编写失败测试**
  - 测试搜索筛选后命中的第 3 行仍显示原始行号 `3` 且不显示 `#1`；
  - 测试超 `DEFAULT_MAX_PREVIEW_ROWS`（如 250 行）数据搜索第 240 行关键字仍能命中；
  - 测试无匹配关键词时渲染空态提示与清空按钮；
  - 测试单 Sheet CSV 不输出孤立的 `role="tabpanel"`；
  - 测试 `ImagePreview` 放大态输出平移舞台类与清晰像素尺寸。
- [ ] **Step 2: 运行 `pnpm --dir frontend test tests/unit/file-previewers.test.ts` 确认 FAIL**
- [ ] **Step 3: 实现 `csv-parser.ts`、`TablePreview.vue`、`ImagePreview.vue` 与 `global.css` 更新**
- [ ] **Step 4: 运行 `pnpm --dir frontend test tests/unit/file-previewers.test.ts` 确认 PASS**

---

### Task 3: 修复“定位到对应对话”、抽离 `useResizablePane` 与统一文件元信息解析 (`P1-5`)

**Files:**
- Create: `frontend/src/composables/useResizablePane.ts`
- Modify: `frontend/src/composables/index.ts`
- Modify: `frontend/src/components/AppShell.vue:149-184`
- Modify: `frontend/src/components/AppMessageList.vue`（暴露 `locateFileCard(fileId: EntityId): boolean`）
- Modify: `frontend/src/views/ConversationWorkspaceView.vue:178-190`
- Modify: `frontend/src/components/preview/resolve-preview.ts`（统一导出 `getFileExtensionLabel`、`resolveFileVisualCategory`）
- Modify: `frontend/src/components/AppFileCard.vue`、`AppFilePreview.vue`、`AppChatComposer.vue`（改为消费统一 helper 与 `useCopyToClipboard`）
- Test: `frontend/tests/unit/app-shell-three-col.test.ts`
- Test: `frontend/tests/unit/file-previewers.test.ts`

**Interfaces:**
- Produces (`useResizablePane.ts`):
  - `export function useResizablePane(options: { getWidth: () => number; min: number; max: () => number; onResize: (width: number) => void }): { isResizing: Ref<boolean>; onPointerDown: (event: PointerEvent) => void; onKeydown: (event: KeyboardEvent) => void }`（内置 `setPointerCapture`、`pointercancel` 与 `onBeforeUnmount` 自动解绑）
- Produces (`AppMessageList.vue`):
  - `defineExpose({ locateFileCard(fileId: EntityId): boolean })`：在消息列表根元素内定位 `[data-file-id="..."]`，滚动居中、聚焦内部 `.file-card__trigger` 按钮并施加 `1.6s` 高亮脉冲类。
- Produces (`preview/resolve-preview.ts`):
  - `export type FileVisualCategory = "spreadsheet" | "code" | "media" | "document" | "generic"`
  - `export function getFileExtensionLabel(filename: string): string`
  - `export function resolveFileVisualCategory(mimeType: string, filename: string): FileVisualCategory`

- [ ] **Step 1: 编写单元测试覆盖 `useResizablePane` 卸载/`pointercancel` 清理与 `resolveFileVisualCategory` / `getFileExtensionLabel` 统一分类**
- [ ] **Step 2: 实现 `useResizablePane.ts` 并接入 `AppShell.vue`**
- [ ] **Step 3: 实现 `AppMessageList.locateFileCard` 并改造 `ConversationWorkspaceView.handleLocateFile`（调用前自动关闭全屏弹窗与移动端抽屉，移除生产 `data-testid` 选择器）**
- [ ] **Step 4: 统一 `AppChatComposer`、`AppFileCard`、`AppFilePreview` 复用 `resolve-preview.ts` 与 `useCopyToClipboard`**
- [ ] **Step 5: 运行 `pnpm --dir frontend test tests/unit/app-shell-three-col.test.ts tests/unit/file-previewers.test.ts tests/unit/file-upload-and-cards.test.ts` 确认 PASS**

---

### Task 4: 深色危险按钮对比度、视觉/触控无障碍、跨平台快捷键与 `DESIGN.md` 真值收口 (`P1-6`)

**Files:**
- Create: `frontend/src/utils/platform.ts`
- Modify: `frontend/index.html:5`（`viewport-fit=cover`）
- Modify: `frontend/src/styles/tokens.css:70-75,180-186`（新增 `--color-danger-action` / `--color-danger-action-hover`，深色实底 `#dc2626` / `#b91c1c` 确保白字对比度 ≥ `4.6:1`）
- Modify: `frontend/src/styles/global.css`（`.danger-button` 改用 `--color-danger-action`；`.overview-popover` 宽对齐 `24rem`；排查并升级所有 `< 0.75rem` 字号至 `≥ 0.75rem`；移动端根高 `100dvh`、触控按钮 `≥ 44px`、`@media (hover: none)` 暴露会话操作并增加右侧安全间距避免覆盖运行圆点）
- Modify: `frontend/src/components/AppShortcutsDialog.vue`、`AppShell.vue`、`ConversationWorkspaceView.vue`（消费 `utils/platform.ts` 动态展示 `⌘` / `Ctrl+`）
- Modify: `DESIGN.md:154,258,270,274`（清除残留「活力珊瑚橘」文案，统一为「麦芽翠绿」）
- Test: `frontend/tests/ui/shortcuts.test.ts`

**Interfaces:**
- Produces (`frontend/src/utils/platform.ts`):
  - `export function isApplePlatform(): boolean`
  - `export function formatModShortcut(key: string): string`（macOS 返回 `⌘${key}`，其余返回 `Ctrl+${key}`）
  - `export function getModKeyLabel(): string`（`"⌘"` 或 `"Ctrl"`）

- [ ] **Step 1: 创建 `frontend/src/utils/platform.ts` 并在 `tests/ui/shortcuts.test.ts` 覆盖 macOS 与 Windows 两种平台文案**
- [ ] **Step 2: 更新 `tokens.css`、`global.css`、`index.html`、`AppShortcutsDialog.vue`、`AppShell.vue`、`ConversationWorkspaceView.vue` 与 `DESIGN.md`**
- [ ] **Step 3: 校验 `grep -rn "珊瑚\|coral" DESIGN.md PRODUCT.md` 零残留，并运行 `pnpm --dir frontend test tests/ui/shortcuts.test.ts`**

---

### Task 5: 首屏包体瘦身（按需导入 Element Plus、路由懒加载、清理 `AppFilePanel` 与精简 `AppMarkdown`） (`P1-1`)

**Files:**
- Modify: `frontend/package.json`（移除 `vue-element-plus-x`、`x-markdown-vue`，更新 lockfile）
- Modify: `frontend/src/main.ts:1-25`（移除 `app.use(ElementPlus)`、`app.use(ElementPlusX)` 与全量 `element-plus/dist/index.css`、`vue-element-plus-x/styles/index.css`、`x-markdown-vue/style`）
- Modify: `frontend/src/components/AppShell.vue`（显式导入 `ElDrawer` 及其按需样式 `element-plus/es/components/drawer/style/css` + `overlay/style/css`）
- Modify: `frontend/src/components/AppAccountMenu.vue`、`AppConversationItem.vue`（显式导入 `ElDropdown`/`ElDropdownMenu`/`ElDropdownItem` 及按需样式 `element-plus/es/components/dropdown/style/css`、`dropdown-menu/style/css`、`dropdown-item/style/css`、`popper/style/css`）
- Modify: `frontend/src/router/index.ts:11-49`（路由视图改为 `() => import(...)` 懒加载）
- Delete: `frontend/src/components/AppFilePanel.vue`
- Modify: `frontend/src/components/index.ts:12`（移除 `AppFilePanel` 导出）
- Modify: `frontend/src/components/AppMarkdown.vue`、Delete or simplify `frontend/src/components/streaming-markdown.ts`（统一由轻量 `renderSafeMarkdown` + `requestAnimationFrame` 节流渲染承载流式与静态 Markdown，并正确响应 `props.streaming` 变化）
- Modify: `frontend/tests/unit/file-previewers.test.ts`、`frontend/tests/ui/streaming-markdown.test.ts`

- [ ] **Step 1: 按需显式导入 `ElDrawer` / `ElDropdown*` 并从 `main.ts` 移除全局 `ElementPlus`/`ElementPlusX` 与全量 CSS**
- [ ] **Step 2: 将 `router/index.ts` 中 4 个 View 改为动态 `() => import(...)` 路由懒加载**
- [ ] **Step 3: 删除废弃的 `AppFilePanel.vue`、导出项及对应废弃测试与 CSS 规则**
- [ ] **Step 4: 重构 `AppMarkdown.vue` 移除 `x-markdown-vue` 依赖并实现轻量流式渲染（附 `props.streaming` 监听），卸载 `vue-element-plus-x` 与 `x-markdown-vue`**
- [ ] **Step 5: 运行全量验证检查构建体积与零告警**：
  ```bash
  pnpm --dir frontend typecheck
  pnpm --dir frontend test
  pnpm --dir frontend build
  ```
  Expected: Vitest 零 `[Vue warn]`；`vite build` 零 LightningCSS 告警、零 `> 500 kB` 主包警告，主 JS chunk 明显下降。

## Handover / Verification

完成 P07 后记录 `vite build` 最新产物尺寸对比，确认全量单测与构建全绿后再进入 P08。
