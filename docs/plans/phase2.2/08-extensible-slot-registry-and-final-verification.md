# Phase 2.2 P08：通用槽位注册表解耦、门面拆分、动态渲染扩展点与全仓验证 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 完成面向 Phase 3（多模态异步生成）、Phase 5（内联 HITL）、Phase 6（MCP 工具）与 Phase 9（SubAgent）的前端扩展架构解耦——打破通用槽位与 `storageEnabled`/文件 Props 的硬绑定、拆分 56 属性上帝门面、将工具展示与 Agent Loop 段落升级为声明式注册表、模块化拆分 4,838 行 `global.css`，并执行全量单元测试与 Playwright E2E 回归验收。

**Architecture:** 先定义通用工作台能力与 `SlotRendererRegistry`，让 `AppWorkspaceSlot` 与 `AppOverviewBody` 成为真正领域无关的壳层，把文件专属状态收归独立领域面板与 `useWorkspaceFiles`；再将 `tool-presentation` 与 `agent-loop-segments` 改为可扩展注册表，并把单体 `global.css` 按域拆分为 5 个可维护样式文件；最后扩充 E2E 闭环验证并回写文档交接。

**Tech Stack:** Vue 3, TypeScript strict, Pinia, Vitest, Playwright, Modular CSS

**Spec:** `docs/specs/phase2.2/SPEC.md` §3 & §6、`docs/plans/overview.md`（Phase 3–9 扩展边界）及审查整改清单（P2-1、P2-2）

**Prerequisites / Frozen Inputs:**
- 前置：P05–P07 全部完成并通过全量 `typecheck` / `test` / `build`；
- 冻结输入：保持所有现有面向用户的交互与视觉完全一致，不为未来 Phase 渲染假数据 UI。

**Forbidden:**
- 不得为 Todo / SubAgent / HITL 预埋任何假数据占位 UI（无数据时零渲染）；
- 不得修改任何后端文件或公共 API 契约。

## Global Constraints

- 严格遵守 `AGENTS.md` §2（不预埋未被 SPEC 要求的假功能）与 §4（前端红线）；
- 拆分后所有组件/Composable 仍保持 100% 强类型，零 `any`；
- 最终必须实跑 `typecheck`、`test`、`build` 与 Playwright E2E，并如实记录实际命令与结果。

## Review Focus

- `storage_enabled=false` 时：现有对话行为完全不受影响，且只要未来任一工作台能力开启，顶栏总览与右侧槽位壳层即可独立挂载而无需修改 `AppShell` 或 `AppWorkspaceSlot`；
- `AppWorkspaceSlot` 传入未知或尚未注册的 `kind`（如测试传入 `{ kind: "todo", id: "t1" }`）时，必须安全降级且不抛运行时异常；
- `tool-presentation` 收到未知 MCP 工具名（如 `mcp__tikhub__search_goods`）时，可经前缀规则输出商家可读标签而非裸露原始 snake_case；
- 拆分 `global.css` 为模块化 CSS 后，层叠导入顺序严格保持 `tokens → base → shell → chat → files-preview → auth-dialogs`，浅/深双主题与全部响应式断点零视觉回归；
- Playwright E2E 覆盖 P05–P07 修复的真实浏览器行为（`Tab` 进出输入框、拖拽不双传、`Esc` 逐层关闭、全屏视频保留进度、图片拖拽平移、表格原始行号筛选、后退拦截上传）。

---

### Task 1: 通用槽位注册表解耦、`storageEnabled` 去耦合与拆分 `useConversationWorkspace` (`P2-1`)

**Files:**
- Create: `frontend/src/components/slot-registry.ts`
- Create: `frontend/src/components/AppFileSlotPanel.vue`（封装 `kind === "file"` 的文件预览与删文件确认，自取 `useFileStore` / `useWorkspaceSlotStore`）
- Create: `frontend/src/components/AppOverviewFilesSection.vue`（封装 Overview 内的文件区块，供 `AppOverviewBody` 组合）
- Create: `frontend/src/views/useWorkspaceFiles.ts`
- Modify: `frontend/src/components/AppWorkspaceSlot.vue`（移除 10 个文件专属 Props，按 `slot-registry` 渲染对应面板，仅接收 `onLocateFile` 等壳层回调）
- Modify: `frontend/src/components/AppOverviewBody.vue`（领域无关化，通过 `sections` 组合文件与未来区块）
- Modify: `frontend/src/views/useConversationWorkspace.ts`（精简为薄协调层，组合 `useWorkspaceFiles` 并暴露 `hasWorkbenchCapabilities` 替代直接耦合 `storageEnabled`）
- Modify: `frontend/src/views/ConversationWorkspaceView.vue`（`showOverview` 与 `#inspector` 改为依赖 `workspace.hasWorkbenchCapabilities.value`，不再向 `AppWorkspaceSlot` 透传文件 Props）
- Test: `frontend/tests/unit/overview-and-slot.test.ts`
- Test: `frontend/tests/ui/workspace.test.ts`

**Interfaces:**
- Produces (`frontend/src/components/slot-registry.ts`):
  - `export type WorkspaceDetailKind = WorkspaceDetailSlotItem["kind"]`
  - `export interface SlotRendererDescriptor { readonly kind: WorkspaceDetailKind; readonly component: Component; readonly resolveTitle: (id: string) => string }`
  - `export function registerSlotRenderer(descriptor: SlotRendererDescriptor): void`
  - `export function getSlotRenderer(kind: WorkspaceDetailKind): SlotRendererDescriptor | null`
  - 默认注册 `kind: "file"` → `AppFileSlotPanel`（其 `resolveTitle` 读取 `useFileStore().getFileById(id)?.filename ?? "文件预览"`）。
- Produces (`useWorkspaceFiles.ts`):
  - 封装 `files` / `filteredFiles` / `fileCounts` / `loadingFiles` / `hasMoreFiles` / `loadingMoreFiles` / `filesError` / `fileFilterKind` / `selectedFile` / `ensureLoaded` / `setFilterKind` / `loadMoreFiles` / `reloadFiles` / `deleteFile`。

- [ ] **Step 1: 在 `overview-and-slot.test.ts` 中编写 `slot-registry` 与通用 `AppWorkspaceSlot` 测试**
  - 验证注册与解析 `kind="file"` 渲染器、未注册 `kind` 安全降级、无文件 Props 透传即可正常渲染与删除文件。
- [ ] **Step 2: 运行 `pnpm --dir frontend test tests/unit/overview-and-slot.test.ts` 确认新用例 FAIL**
- [ ] **Step 3: 实现 `slot-registry.ts`、`AppFileSlotPanel.vue`、`AppOverviewFilesSection.vue`、`useWorkspaceFiles.ts`，重构 `AppWorkspaceSlot.vue`、`AppOverviewBody.vue`、`useConversationWorkspace.ts` 与 `ConversationWorkspaceView.vue`**
- [ ] **Step 4: 运行 `pnpm --dir frontend test tests/unit/overview-and-slot.test.ts tests/ui/workspace.test.ts` 确认 PASS**

---

### Task 2: 工具展示与 Agent Loop 段落注册表 + `global.css` 模块化拆分 (`P2-2`)

**Files:**
- Modify: `frontend/src/components/tool-presentation.ts`（重构为三层声明式注册表：精确工具名 → 前缀匹配器如 `mcp__*` → 通用兜底）
- Modify: `frontend/src/components/agent-loop-segments.ts`（抽象 `AgentSegmentMatcher` 插件接口，将 `persist_and_show_file` 卡片提升改为默认注册的首个插件）
- Create: `frontend/src/styles/base.css`
- Create: `frontend/src/styles/shell.css`
- Create: `frontend/src/styles/chat.css`
- Create: `frontend/src/styles/files-preview.css`
- Create: `frontend/src/styles/auth-dialogs.css`
- Modify: `frontend/src/styles/global.css`（改为按严格层叠顺序 `@import` 入口：`./tokens.css` → `./base.css` → `./shell.css` → `./chat.css` → `./files-preview.css` → `./auth-dialogs.css`）
- Test: `frontend/tests/unit/tool-presentation.test.ts`
- Test: `frontend/tests/unit/agent-loop-segments.test.ts`

**Interfaces:**
- Produces (`tool-presentation.ts`):
  - `export type ToolPresenter = (input: ToolPresentationInput) => ToolPresentation`
  - `export function registerToolPresenter(name: string, presenter: ToolPresenter): void`
  - `export function registerToolPrefixPresenter(prefix: string, presenter: ToolPresenter): void`
  - 默认内置 `mcp__` 前缀匹配器将 `mcp__<server>__<tool>` 友好呈现为「调用外部工具 · `<server>/<tool>`」。
- Produces (`agent-loop-segments.ts`):
  - `export interface AgentSegmentMatcher { readonly matchTool: (tool: MessageListToolEntry) => boolean; readonly buildSegment: (...) => RawSegment }`

- [ ] **Step 1: 在 `tool-presentation.test.ts` 与 `agent-loop-segments.test.ts` 中编写注册表与 `mcp__*` 前缀匹配单测**
- [ ] **Step 2: 重构 `tool-presentation.ts` 与 `agent-loop-segments.ts` 并运行单测确认 PASS**
- [ ] **Step 3: 将 `global.css` 按域无损拆分为 5 个模块文件，由 `global.css` 按严格顺序 `@import`，清理残留无用选择器（如 `.elx-x-sender` 与旧 `AppFilePanel` 规则）**
- [ ] **Step 4: 运行 `pnpm --dir frontend build` 与 `pnpm --dir frontend test` 确认零样式错误与单测全绿**

---

### Task 3: Playwright E2E 扩充、全仓自动化门禁与交接回写

**Files:**
- Modify: `frontend/e2e/files.spec.ts`（新增覆盖 P05–P08 关键浏览器修复用例）
- Modify: `docs/plans/phase2.2/00-overview.md`（回写 P05–P08 状态与最新门禁/包体实测结果）
- Modify: `docs/plans/overview.md`（同步 Phase 2.2 收口加固完成记录）

- [ ] **Step 1: 在 `frontend/e2e/files.spec.ts` 中新增真实浏览器回归断言**
  - 键盘 `Tab` 正常从输入框切到发送按钮（无焦点陷阱）；
  - 拖拽文件到输入框仅触发 1 次上传且松手遮罩消失；
  - 视频播放进度在侧栏 ↔ 全屏切换后保持不归零；
  - 全屏预览内打开 `··· 更多` 菜单按 `Esc` 仅关闭菜单、再按 `Esc` 才关闭全屏弹窗；
  - 表格关键词筛选保留原始行号；
  - 携带待发附件点击浏览器后退触发二次确认拦截；
  - 点击空态快捷提问按钮回填至输入框且保留已上传附件。
- [ ] **Step 2: 运行全量前端验证门禁并记录真实输出**：
  ```bash
  pnpm --dir frontend typecheck
  pnpm --dir frontend test
  pnpm --dir frontend build
  ```
- [ ] **Step 3: 若本地测试环境就绪，运行 Playwright E2E 验证**：
  ```bash
  MERA_E2E_BASE_URL=http://127.0.0.1:4173 MERA_E2E_CHROME_EXECUTABLE="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" pnpm --dir frontend exec playwright test -c e2e/playwright.config.ts e2e/files.spec.ts
  ```
- [ ] **Step 4: 回写 `docs/plans/phase2.2/00-overview.md` 与 `docs/plans/overview.md` 的完成状态与实测数据**

## Handover / Verification

- 全部 4 份收口加固 Plan（P05–P08）实施完毕后，按 `AGENTS.md` §2 在整套改动收口时执行一次统一的最终 Code Review，确认无回归后即可提交合并。
