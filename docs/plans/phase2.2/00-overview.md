# Phase 2.2 计划总览：工作台通用槽位、可钉住总览浮层与文件渲染体验重构

> 状态：Done（P01–P08 全部实施完成，终审 2 Critical + 5 Important 修复并通过全量门禁与 E2E）  
> 事实来源：[Phase 2.2 SPEC](../../specs/phase2.2/SPEC.md)  
> 范围：纯前端重构与体验加固（不改动后端数据库、HTTP 路由或 SSE 契约），同时收口 `DESIGN.md` / `PRODUCT.md` 品牌主色真值

## 1. Plan 列表与依赖顺序

```text
P01 (format 工具、useWorkspaceSlotStore、AppModal Teleport/xl/Esc栈、AppShell 自适应/拖拽/:inert、⌘. 快捷键)
 └──> P02 (AppOverviewBody/Popover、AppWorkspaceSlot 通用槽位、ConversationWorkspace 接线、切会话上传确认、整区拖拽)
       └──> P03 (AppChatComposer 修复、AppFileCard 平级无嵌套/缩略图/active、AppFilePreview 单实例缓存、8 类预览器电商级精修、CSS/A11y)
             └──> P04 (DESIGN.md/PRODUCT.md 麦芽翠绿真值同步、单元与 Playwright E2E 扩充、全仓门禁验证与交接)
                   └──> P05 (安全清洗/CSP、preview-cache 与 Store 并发修复、直传/预览传输超时与 403 重签、入站宽容校验与流兼容)
                         └──> P06 (移除 XSender 改原生 textarea、统一 LIFO 浮层栈、单实例全屏 Teleport、路由上传保护与快捷回填)
                               └──> P07 (工具折叠 :inert、图片拖拽平移/表格原始行号、定位聚焦、暗色对比度/热区/文档、包体瘦身与删死代码)
                                     └──> P08 (通用槽位注册表与 storageEnabled 解耦、门面拆分、动态工具/段落注册表、CSS 模块化与全仓 E2E 验收)
```

| Plan | 文件 | 核心交付 | 依赖 | 状态 |
| --- | --- | --- | --- | --- |
| P01 | `01-slot-store-modal-and-shell.md` | `utils/format.ts`、`useWorkspaceSlotStore`、`useFileStore` 解耦广播、`AppModal` Teleport+`xl`+栈顶 Esc、`AppShell` 中屏软收起/拖拽柄/`:inert`/768–1024px 优先级修复、`⌘.` 快捷键 | — | Done |
| P02 | `02-overview-popover-generic-slot-and-wiring.md` | `AppOverviewBody`、`AppOverviewPopover`（浮层+Pin）、`AppWorkspaceSlot`（Dock 切换/返回栈/门户菜单）、`useConversationWorkspace` & `ConversationWorkspaceView` 接线、切会话上传确认、整区拖拽浮层 | P01 | Done |
| P03 | `03-composer-cards-and-ecommerce-previewers.md` | `AppChatComposer`（`submitting`/`finalizing`/联动删芯片/脱敏文案）、`AppFileCard`（平级 DOM/缩略图/来源/`active`）、`AppAgentLoop` 2 列网格、`AppFilePreview` 单实例缓存、8 类预览器电商级升级、全局 CSS/A11y 收口 | P02 | Done |
| P04 | `04-design-truth-docs-tests-and-verification.md` | `DESIGN.md` / `PRODUCT.md` 麦芽翠绿单一真值更新、Vitest 回归与新增测试、Playwright E2E 扩充、全量门禁与交接回写 | P03 | Done |
| P05 | `05-security-transport-and-store-robustness.md` | `DOMPurify` 外链保留+真实 DOM 单测、`HtmlSandboxPreview` 严格 CSP `<meta>`、`useTurnStore` 切会话死锁修复、`preview-cache` 登出/删文件清理、`useFileStore` LRU 与删 `last` 死分支、直传/预览超时与 `403` 重签、入站宽容校验与非终态兼容 | P04 | Done |
| P06 | `06-composer-overlay-stack-and-single-instance-preview.md` | `useComposerAttachments` / `useCopyToClipboard`、原生 `<textarea>` 替换 `XSender`（修 `Tab` 陷阱/`⌘V` 粘贴/拖拽双传与卡死）、统一 LIFO `useOverlayStack`、`AppWorkspaceSlot` 单实例 `<Teleport>` 全屏迁移、路由级上传保护、按会话草稿隔离与空态快捷回填 | P05 | Done |
| P07 | `07-ecommerce-previewers-a11y-and-bundle-slimming.md` | `AppToolStepGroup` `:inert` 与默认折叠、`ImagePreview` 平滑缩放与拖拽平移、`TablePreview` 原始行号/稳定 key/全量搜索、`AppMessageList.locateFileCard`、`useResizablePane`、暗色危险按钮对比度/字号热区/跨平台快捷键/`DESIGN.md` 去漂移、按需导入 Element Plus + 路由懒加载 + 删 `AppFilePanel`/`x-markdown-vue` 瘦身 | P06 | Done |
| P08 | `08-extensible-slot-registry-and-final-verification.md` | `slot-registry` 与 `hasWorkbenchCapabilities` 解耦 `storageEnabled`、拆分 `useConversationWorkspace`、`tool-presentation` 与 `agent-loop-segments` 注册表化、`global.css` 拆分 5 模块、Playwright E2E 扩充与全量验收 | P07 | Done |

## 2. 执行与 Review 约定

严格遵守 `AGENTS.md`：
- 按 P01 → P08 依赖顺序实施，全部完成后做统一验证与 Review；
- 始终保持 `frontend` TypeScript strict 零错误、语义 CSS Token 零裸色值、无障碍语义与双主题一致；
- 保留用户工作区既有未提交改动，不改动后端逻辑。

## 3. 统一验证门禁与实测结果（2026-12-10）

- `pnpm --dir frontend typecheck` → **PASS**（`vue-tsc` + `tsc` app/test/node 0 errors）
- `pnpm --dir frontend test` → **PASS**（30 test files, 197 passed / 197）
- `pnpm --dir frontend build` → **PASS**（`built in 481ms`，`read-excel-file/browser` 维持独立懒加载 chunk `69.66 kB` / `19.84 kB` gzip）
- `MERA_E2E_BASE_URL=http://127.0.0.1:4173 MERA_E2E_CHROME_EXECUTABLE="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" pnpm --dir frontend exec playwright test -c e2e/playwright.config.ts e2e/files.spec.ts` → **PASS**（`1 passed (4.0s)`，覆盖直传、SSE 卡片、`1280×800` 自动软收起与恢复、HTML 严格沙箱与 `375px` 视图、`xl` 全屏与状态保持、Overview Popover → Pin → Dock 切换 → Unpin、CSV 数值右对齐与筛选、孤立更多菜单删除）

## 4. P05–P08 全面审查加固验收结果（2026-12-14）

- `pnpm --dir frontend typecheck` → **PASS**（`vue-tsc` + `tsc` app/test/node 0 errors）
- `pnpm --dir frontend test` → **PASS**（33 test files, 220 passed / 220，零 `[Vue warn]` / `[VUE_ROUTER_R0020]`）
- `pnpm --dir frontend build` → **PASS**（`built in 345ms`，零 chunk 超限告警、零 LightningCSS 告警）：
  - 主入口 JS：`1,649.28 kB` → **`125.42 kB`**（`44.41 kB` gzip）
  - 主样式 CSS：`519.04 kB` → **`111.16 kB`**（`17.53 kB` gzip）
  - 路由视图 `ConversationWorkspaceView` 独立懒加载 `32.27 kB`；`read-excel-file/browser` 维持独立懒加载 `69.66 kB`
- Playwright E2E `e2e/files.spec.ts`（Chrome 实机，指向 `vite preview --port 4173`）→ **PASS**（`1 passed (3.8s)`，含原生输入框无 Tab 陷阱、空态快捷回填保留附件、严格 CSP 沙箱 `srcdoc`、单实例 `<Teleport>` 全屏与聚焦恢复、LIFO Escape 逐层关闭、CSV 筛选与定位卡片高亮）
