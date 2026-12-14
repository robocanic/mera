# 麦芽（Mera） Phase 2.2：工作台通用槽位、可钉住总览浮层与文件渲染体验重构规范

> 状态：Completed（2026-12-10，P01–P04 全部完成；前端 `typecheck` 0 错误、`vitest` 30 文件 197 passed、`vite build` 与 Playwright `e2e/files.spec.ts` 全部通过）  
> 规范版本：1.0  
> 适用阶段：Phase 2.2 — 纯前端工作台壳层架构重构、可钉住 Overview Popover、通用右侧槽位与电商级文件渲染/上传体验加固  
> 实施前置：Phase 1 / 1.1 / 1.2 / `fix-phase1`（F0–F10）/ Phase 2.0 / Phase 2.1（v1.3 P01–P07）已完成基线  
> 仓库路线图：`docs/plans/overview.md`  
> 评审依据：`.impeccable/critique/2026-12-10T00-42-48Z__frontend-src-views-conversationworkspaceview-vue.md`（F1–F38）及 Codex / Antigravity / Qoder 侧边栏与 Overview Panel 交互调研

---

## 1. 文档目的与背景

Phase 2.1 完成了「浏览器零后端中转直传 ↔ 沙箱持久化 ↔ 前端三栏文件预览」的端到端工程闭环，但对 `feature/phase2.1` 的系统化 UX/技术评审暴露出两类结构性问题：

1. **体验阻断与电商高频资产适配缺口（5 个 P0 + 15 个 P1）**：
   - 全屏放大预览弹窗被 `AppModal` 的 `24rem` 宽度硬锁严重溢出，且缺失 `<Teleport to="body">` 导致 `≤1024px` 被 `ElDrawer` 困住及双弹窗 `Esc` 顺序错乱（`F1, F35`）；
   - 关闭右侧栏后音视频仍在 `0px` 隐藏 DOM 续播（`F2`）；收起左/右栏缺少 `inert` 形成键盘焦点陷阱（`F3`）；切换会话静默中止并删除数百 MB 在途上传（`F4`）；发送附件瞬间芯片误闪红色报错图标（`F5`）；
   - `1025px–1440px` 笔记本屏强撑三栏把 `740px` 黄金阅读列压垮至最窄 `373px`（`F7`），`768–1024px` 存在 CSS 优先级幽灵列 Bug（`F8`）；
   - 电商商家最高频的 SKU/GMV 表格（缺 `tabular-nums`、数值未右对齐、Excel 日期退回 UTC ISO、多列竖条化、双滚动条破坏吸顶表头 `F10, F25`）、透明底商品 PNG（缺棋盘格与像素分辨率 `F23`）、带货短视频（HEVC `.mov` 黑屏无降级 `F13`）、活动详情 HTML（深色模式不可读、缺 `375px` 手机视图 `F15`）均停留在「能打开」而非「好用」。
2. **右侧边栏架构天花板（阻塞后续 Todo / SubAgent / Phase 3 演进）**：
   - 当前右侧栏开关 `inspectorOpen` 寄生在 `useFileStore`，可见性硬绑 `storageEnabled`，将「会话级总览索引」与「宽幅内容渲染画布」耦合在单一文件侧栏里（`F6`）。
   - 后续接入 **Agent 待办列表（Todo）**、**Phase 3 异步生图/生视频任务队列**、**Phase 5 HITL（`ask_user_question` / 审批）** 与 **Phase 9 SubAgent 协作** 时，现有架构必然导致顶栏按钮堆叠、状态互殴或 4 栏布局崩溃。

**Phase 2.2 为纯前端重构与体验加固阶段（不改后端数据库 Schema、HTTP/SSE 协议或业务 API）**，目标是一次性收口 Phase 2.1 的全部阻断与高优体验缺陷，并确立面向 Phase 3–9 长期演进的前端工作台信息架构。

本文档不是可执行 Plan。正式实现前须按 `docs/plans/overview.md` 规范：
1. 评审并冻结本 SPEC（含前端状态模型、Slot 契约、响应式断点与验收门禁）。
2. 在 `docs/plans/phase2.2/` 编写 `00-overview.md` 与可执行 Plans（`NN-*.md`）。

---

## 2. 核心设计决策与产品边界

### 2.1 吸收 Codex / Antigravity / Qoder 后的三大架构定稿

| 决策域 | 确立方案 | 核心理由 |
| --- | --- | --- |
| **1. 总览（Overview）形态** | **顶栏触发的 Popover 浮层，支持一键钉住（Pin）停靠至右侧槽位** | 平时 90% 纯对话场景右侧零占位，守住 `740px` 阅读列纯净度；按需轻点或 `⌘.` 弹出浮层扫视全局，主画布零抖动；需要持续盯盘时一键 Pin 停靠右侧，不悬浮遮挡正文，且屏幕永不出现 4 栏。 |
| **2. 右侧边栏定位** | **纯粹的通用内容槽位（Generic Workspace Slot）** | 右侧栏不再属于「文件模块」，而是统一的插槽壳层，通过 `WorkspaceSlotItem` 注册表承接 **文件预览**、**SubAgent 运行轨迹**、**任务清单详情**、**已钉住的总览** 等多种视图，共享拖拽调宽、返回栈、中屏互斥收起与 `inert` 保护。 |
| **3. HITL（`ask_user_question`）归属** | **100% 留在主对话流，顶栏严禁出现「待确认」或告警色胶囊** | HITL 是对话轮次内的阻塞态交互，紧贴最新回复/输入区上方最符合阅读动线；避免主对话、顶栏、总览三处重复提醒制造视觉焦虑。用户滚离底部时，仅在输入区上方复用轻量「有 1 项需在对话中确认 ↓」回底锚点。 |
| **4. 品牌主色单一真值** | **以线上代码已落地的「麦芽翠绿（Sprout Emerald）」为准** | 同步修订 `DESIGN.md` 与 `PRODUCT.md`，结束与 `tokens.css`（`#16794a` / `#198754` / `#4ade80`）的双源漂移（`F17`）。 |

### 2.2 信息架构总览

```text
┌────────────────────────────────────────────────────────────────────────────┐
│ [☰]  618 防晒霜选品、毛利与主图方案  [● 协同处理中]     [● 总览 ⌘.] [◫]   │ ← 48px 安静顶栏（无 HITL 告警）
├───────────────┬────────────────────────────────────────┬───────────────────┤
│ 左侧会话栏    │  中央对话阅读列（居中 740px）          │                   │
│ (252px)       │                                        │  右侧通用槽位     │
│               │  [用户消息 + 缩略图附件卡]             │  (默认关闭 = 0px) │
│ 1025–1439px   │                                        │                   │
│ 右侧槽位打开  │  [麦芽回复 · 无框直出]                 │  开启时按需承载： │
│ 时自动软收起  │   ├ 折叠 Tool Trace                    │  · 文件预览       │
│               │   ├ 紧凑 SubAgent / Todo 胶囊（未来）  │  · SubAgent 轨迹  │
│               │   ├ 2 列紧凑 Artifact 卡片网格         │  · 任务清单详情   │
│               │   └ 主对话内联 HITL 确认卡（Phase 5）  │  · 已钉住的总览   │
│               │                                        │                   │
│               │  ┌──────────────────────────────────┐  │  ◄ 1px 可拖拽柄   │
│               │  │ 📎  给麦芽发送消息...    [发送↑] │  │                   │
│               │  └──────────────────────────────────┘  │                   │
└───────────────┴────────────────────────────────────────┴───────────────────┘
                                              ▲
                     未钉住时点击 [总览] → 顶栏右下方弹出 384px Popover 浮层
                     点击 [📌 钉住] → 浮层平滑停靠进右侧通用槽位（顶部切出 [📌 总览 | 当前内容]）
```

### 2.3 包含范围（In-Scope — Phase 2.2 必须交付）

1. **工作台壳层与状态重构（纯前端）**：
   - 新增独立 Pinia Store `useWorkspaceSlotStore`（剥离原 `useFileStore.inspectorOpen` / `selectedFileId` 中的壳层控制职责）。
   - 重构 `AppShell.vue`：支持左侧会话栏、中央阅读区、右侧通用槽位三段式自适应布局；实现 `1025px–1439px` 中屏自动软收起左栏、可拖拽 `1px` 分栏调整柄（含键盘 `ArrowLeft`/`ArrowRight` 支持与本地宽度记忆）、修复 `768–1024px` CSS 优先级幽灵列（`F7, F8`）、为收起态侧栏统一绑定 `:inert` + `visibility: hidden`（`F3`）。
   - 新增 `AppOverviewPopover.vue` 与 `AppWorkspaceSlot.vue`：实现顶栏安静「总览」触发器（配合 `⌘.` 快捷键）、未钉住 Popover 浮层、Pin 停靠至右侧槽位及 `Dock` 双项切换条、右侧槽位历史返回栈、以及顶部右侧「展开/收起上次槽位」快捷按钮。
   - **本期真实挂载的数据源**：`Overview` 与 `WorkspaceSlot` 本期真实接入 Phase 2.1 既有的「会话文件（全部 / 本轮 / 产物 / 上传）」模块与 8 类文件预览器；为未来 `todo` / `subagent` / `async-task` 仅定义 TypeScript 接口与条件渲染扩展位，**无数据时零占位渲染，不伪造静态假数据**。
2. **`AppModal` 架构与全屏预览修复**：
   - `AppModal.vue` 迁移至 `<Teleport to="body">`，新增 `size?: "sm" | "md" | "xl"`（`xl` 对应 `width: min(94vw, 76rem); height: min(88vh, 58rem); padding: 0; overflow: hidden;`），实现全局弹窗栈顶优先 `Escape` 关闭与引用计数 `body` 滚动锁（`F1, F35`）。
   - 实现侧栏槽位预览 ↔ 全屏弹窗**单实例状态保留**（或提升预览数据/局部 UI 状态缓存），切换全屏零重复拉取、不丢失 Excel Sheet/筛选词、图片缩放比例与视频播放进度（`F9`）。
3. **P0 交互与防错缺陷彻底清零**：
   - 关闭右侧槽位、切走槽位内容或按 `Esc` 退出媒体预览时强制暂停/卸载 `<video>`/`<audio>`（`F2`）。
   - 切换会话、新建对话或路由离开前检测 `AppChatComposer` 在途上传与已就绪待发附件，存在时弹出明确确认对话框（`F4`）。
   - 修复 `AppChatComposer.vue` 提交期 `status === "submitting"` 误落 `v-else` 闪现红色 `AlertCircle`（`F5`）。
   - 预览头部删除 `staging` 附件时，同步清除输入框对应芯片防止残留僵尸附件（`F11`）。
4. **电商级文件渲染与上传交互升级**：
   - **预览外壳**：顶栏操作收敛至 `≤4` 个可见控件（`< 上一份/下一份 >`、`全屏放大`、`下载`、`··· 更多`、`关闭`），将破坏性「删除文件」与「定位到对话」「复制链接」隔离进 body 级门户 `···` 菜单（`F12, F20`）；头部文件名下方展示紧凑单行元信息（来源、类型、大小、分辨率、时间 `F29`）；外层容器锁定 `overflow: hidden`，固定工具栏与 Sheet 栏，消除双滚动条（`F25`）。
   - **`TablePreview`（最高优）**：启用 `font-variant-numeric: tabular-nums`、自动识别数值/金额/百分比列右对齐、合理最小列宽防止多列竖条化、Excel `Date` 本地时区格式化（`YYYY-MM-DD` / `YYYY-MM-DD HH:mm`）、左侧固定行号列、表内关键词实时筛选、底部单行横向滚动 Sheet 栏 + 行列统计、吸顶表头 `z-index` 与边线修复、`>1 MiB` 截断 CSV 自动丢弃末尾不完整残行防中文乱码（`F10, F25, F28, F34`）。
   - **`ImagePreview`**：双主题透明棋盘格底纹、读取并展示 `naturalWidth × naturalHeight px`、分级缩放（`50%–250%` + 适应窗口）与拖拽平移、骨架加载态与 `@error` 重试/下载恢复卡（`F13, F23`）。
   - **`MediaPreview` & `PdfPreview`**：补齐加载态与 `@error` 清晰中文降级恢复卡（明确覆盖 iPhone HEVC `.mov`/`.mkv` 不兼容编码与移动端 PDF 嵌入白屏）（`F13`）。
   - **`HtmlSandboxPreview`**：严守 `sandbox="allow-scripts"`（无 `allow-same-origin`），默认显式白纸画布底解决深色模式黑字不可读问题，提供「白纸底 / 深色底」与「自适应 / 手机 `375px`」视口切换（`F15`）。
   - **`CodeTextPreview` & `MarkdownPreview`**：补充自动换行开关、行号/语言标签；超 `1 MiB` 截断态点击复制时明确提示「已复制已预览部分（前 1 MB），完整内容请下载」（`F24`）。
   - **`BinaryFallbackCard`**：默认向商家隐藏 `SHA-256` 与沙箱 `/workspace` 内部路径（收敛进折叠「技术详情」）（`F29`）。
   - **文件卡片与上传体验**：`AppFileCard` 拆分为平级非嵌套无障碍结构（修复嵌套 `role="button"` 与键盘事件截胡 `F18, F37`），补齐 `image/*` 懒加载缩略图、来源标签（`产物`/`上传`）、`active` 双向同步高亮（`F16, F19`）；连续多产物卡片在 `AppAgentLoop` 内采用自适应 2 列紧凑网格（`F33`）；`.app-shell__main` 级托管整工作区拖拽上传浮层（`F14`）；大视频上传区分 `uploading`（0–99%）与 `finalizing`（「校验中…」）并展示体积（`F22`）；失败芯片完整文案移至提示/悬浮层并脱敏 `CORS/ETag` 运维黑话（`F21`）；加载态统一改用 `.mera-skeleton` 骨架屏（`F26`）。
   - **样式与无障碍收口**：修复 `.primary-button`/`.secondary-button` 基础内边距与 `<a>` 去下划线（`F36`）；统一共享 `formatBytes` 与全局数值 `tabular-nums`（`F31`）；修正重复 `.workspace-header` 与气泡内卡片 Hover 对比度（`F32`）；补齐超 50 文件 `50+` 展示（`F33`）、`tablist` ARIA 与方向键导航、非可点芯片指针、角标 `≥12px` 字号与移动端 `44px` 触控区（`F27, F30, F38`）；同步更新 `AppShortcutsDialog` 快捷键说明（`F27`）。
5. **设计系统真值同步**：
   - 更新 `DESIGN.md`、`PRODUCT.md`（及对应侧车）将品牌主色统一为 **麦芽翠绿（Sprout Emerald）**，补充「可钉住总览浮层 + 通用右侧槽位」规范（`F17`）。

### 2.4 非目标（Non-Goals）

- **不改动任何后端代码、数据库表结构、HTTP 路由或 SSE 协议**（本期 100% 消费 Phase 2.1 既有 API/SSE）。
- **不在本期实现真实的 Agent Todo、Phase 3 异步生图、Phase 5 HITL 或 Phase 9 SubAgent 后端逻辑与假数据 UI**：本期仅冻结前端插槽类型与渲染扩展边界，实际业务数据源由对应 Phase 按各自 SPEC 接入。
- **不做右侧槽位多窗格分屏（Split View）或浮窗自由拖拽（Floating Window）**：屏幕在任何桌面尺寸下严格保持最多 3 栏，钉住态通过槽位顶部轻量切换条解决。
- **不引入重型第三方代码编辑器（如 Monaco / CodeMirror）或在线表格编辑能力**：保持预览轻量化与首屏包体克制。

### 2.5 反目标（Anti-Goals）

以下情况即使功能可运行也视为验收不通过：
- 在顶栏右侧重新引入「待确认」、黄色告警胶囊或超过 2 个常驻工作台入口按钮。
- 钉住 Overview 后以悬浮窗形式覆盖正文/表格，或在屏幕产生 4 栏并存挤压。
- 在业务组件中硬编码裸 Hex/RGB 颜色值，或破坏浅/深双主题任意一侧的 WCAG AA 对比度（正文 ≥ 4.5:1，控件 ≥ 3:1）。
- 收起态侧栏仍保留可 Tab 聚焦控件，或关闭槽位后 `<video>`/`<audio>` 继续发声。
- 破坏 `HtmlSandboxPreview` 无 `allow-same-origin` 隔离边界，或将 `read-excel-file/browser` 编入首屏主 chunk。

---

## 3. 核心架构与前端状态契约

### 3.1 分层与职责拆分

```text
frontend/src/
  stores/
    workspace-slot.ts     # [新增] 唯一工作台壳层状态源：Overview Popover、Pin、右侧通用槽位、返回栈、宽度记忆
    files.ts              # [精简] 回归纯粹文件领域 Store（列表、分页、筛选、CRUD、SSE 增量、删除事件广播；移出 inspectorOpen）
  components/
    AppShell.vue          # [重构] 三段式自适应壳层 + 1025–1439px 自动软收起左栏 + 1px 拖拽柄 + :inert 焦点隔离
    AppOverviewPopover.vue# [新增] 顶栏触发浮层（未钉住）+ 与停靠态共享的 OverviewBody 内容组件
    AppWorkspaceSlot.vue  # [新增] 通用右侧槽位壳层（Dock 双项切换条、统一头部、历史返回栈、按 kind 分发渲染器）
    AppModal.vue          # [加固] <Teleport to="body">、size="sm|md|xl"、全局弹窗栈顶 Esc、引用计数滚动锁
    AppFileCard.vue       # [重构] 平级无嵌套可交互结构、图片缩略图、来源标识、active 双向同步
    AppFilePreview.vue    # [重构] 作为 kind="file" 槽位渲染器（单实例全屏复用、<=4 头部动作、固定工具栏）
    AppChatComposer.vue   # [加固] submitting 状态修复、finalizing 阶段、staging 联动删除、失败文案脱敏
    AppShortcutsDialog.vue# [更新] 补充 ⌘. 总览开关与槽位操作说明
    preview/              # [升级] 8 类预览器按电商优先级精修 + 共享 formatBytes 工具
  utils/
    format.ts             # [新增或复用] 唯一 formatBytes 与本地日期格式化纯函数
```

### 3.2 `useWorkspaceSlotStore` 核心状态模型（TypeScript 契约）

```ts
/**
 * 通用右侧槽位可承载的对象联合类型。
 * Phase 2.2 实现 "overview" | "file"；
 * 后续 Phase 分别按需注册 "todo" | "subagent" | "task" 渲染器，无需重构壳层。
 */
export type WorkspaceSlotItem =
  | { kind: "overview"; id: "pinned" }
  | { kind: "file"; id: EntityId }
  | { kind: "todo"; id: string }       // 预留判别联合类型，由 Todo 阶段接入渲染器
  | { kind: "subagent"; id: string }   // 预留判别联合类型，由 Phase 9 接入渲染器
  | { kind: "task"; id: string };      // 预留判别联合类型，由 Phase 3 接入渲染器

export interface WorkspaceSlotState {
  // 1. Overview Popover 与 Pin 停靠状态
  overviewPopoverOpen: boolean;
  overviewPinned: boolean;             // 持久化至 localStorage

  // 2. 右侧通用槽位状态
  slotOpen: boolean;
  activeItem: WorkspaceSlotItem | null;
  lastDetailItem: Exclude<WorkspaceSlotItem, { kind: "overview" }> | null;
  history: Exclude<WorkspaceSlotItem, { kind: "overview" }>[]; // 上限 20 条

  // 3. 宽度记忆（持久化至 localStorage）
  overviewDockedWidth: number;         // 默认 368px，范围 [320, 520]
  detailSlotWidth: number;             // 默认 520px，范围 [360, 760]

  // 4. 全屏预览态（仅 file 类型支持，单实例提升不重拉）
  fullscreenFileId: EntityId | null;

  // 5. 跨会话边界：切换会话时重置 activeItem / lastDetailItem / history / fullscreenFileId，
  //    保留 overviewPinned 与宽度偏好。
  boundConversationId: EntityId | null;
}
```

### 3.3 关键交互状态机规则

1. **点击顶栏 `[总览]`（或按 `⌘.`）**：
   - 若 `overviewPinned === false`：切换 `overviewPopoverOpen`（打开/关闭浮层，**不改变 `slotOpen` 与主画布宽度**）。
   - 若 `overviewPinned === true`：若当前右侧槽位已展开且正在显示 `overview`，则收起右侧槽位；否则展开右侧槽位并切至 `activeItem = { kind: "overview", id: "pinned" }`。
2. **点击 Overview 头部 `[📌 钉住]`**：
   - `overviewPinned = true`、`overviewPopoverOpen = false`、`slotOpen = true`、`activeItem = { kind: "overview", id: "pinned" }`。
   - 若当前 `lastDetailItem` 非空，槽位顶部显示 `36px` 的 **Dock 双项切换条**（`[📌 总览]` ↔ `[lastDetailItem 标题]`），点击任意一项 0 延迟切换。
3. **点击 Overview 头部 `[取消钉住]`**：
   - `overviewPinned = false`；若 `lastDetailItem` 非空，右侧槽位保持显示 `lastDetailItem`（隐藏 Dock 条）；否则关闭右侧槽位回到纯净双栏。
4. **打开任意详情对象 `openSlot(item)`**（如点击对话内文件卡、Overview 内文件行、未来 SubAgent/Todo 胶囊）：
   - 若当前 `activeItem` 为另一非 `overview` 详情项，将其压入 `history`（支持左上角 `←` 一键返回）。
   - 更新 `lastDetailItem = item`、`activeItem = item`、`slotOpen = true`。
   - 若 `overviewPinned === false`，自动关闭 `overviewPopoverOpen`（随选随走）。
5. **切换对话（`conversationId` 变化）**：
   - 重置 `overviewPopoverOpen = false`、`activeItem = null`、`lastDetailItem = null`、`history = []`、`fullscreenFileId = null`；
   - 若 `overviewPinned === true` 且新会话启用了任意工作台能力，则自动保持 `slotOpen = true` 并展示新会话的 `overview`；否则 `slotOpen = false` 回归纯净双栏。
6. **`Escape` 键全局栈顶优先顺序**：
   - 确认弹窗（`AppConfirmDialog`） > 更多下拉菜单（`MoreMenu`） > 全屏预览弹窗（`fullscreenFileId`） > 未钉住的 `Overview Popover`。每一层只关闭最顶层一个浮层，绝不误关底层。

---

## 4. 响应式几何、焦点安全与媒体生命周期规范

### 4.1 三段式响应式断点表

| 视口宽度 | 左侧会话栏 | 中央对话阅读列 | 右侧通用槽位 | 关键行为 |
| --- | --- | --- | --- | --- |
| **`≥ 1440px`（宽屏桌面）** | `252px`（可手动收起） | `minmax(560px, 1fr)`（内容居中 `740px`） | 默认 `0px`；打开时取记忆宽度（`Overview` `368px` / 详情 `520px`，可拖拽 `320–760px`） | 三栏可共存，左右均设 `:inert` 保护 |
| **`1025px–1439px`（主流笔记本）** | 打开右侧槽位时**自动软收起为 `0px`**；关闭右侧槽位时若为自动软收起则自动还原 | 独享 `~680–740px` 完整阅读列，彻底杜绝压成 `373px` 竖条 | 展开宽度 `clamp(360px, 44vw, 560px)`，支持拖拽微调 | 用户仍可手动点击顶栏左按钮强制展开左栏（此时取消自动还原标记） |
| **`768px–1024px`（平板 / 半屏）** | 保持可收起左栏（修复 CSS 优先级冲突，收起态严格为 `0 minmax(0, 1fr)`） | 全宽自适应 | 右侧 `ElDrawer`（宽 `min(94vw, 500px)`），隐藏拖拽柄 | `AppModal` 经 `<Teleport to="body">` 脱离抽屉变换层 |
| **`< 768px`（移动端）** | 左侧 `ElDrawer` | 全宽 | 右侧 `ElDrawer`（宽 `min(94vw, 500px)`） | 顶栏单行不折行；全部按钮、Tab、芯片操作区触控热区 `≥ 44px` |

### 4.2 焦点、无障碍与媒体生命周期强制约束

- **禁止幽灵焦点（`F3`）**：收起态的 `.app-shell__sidebar` 与 `.app-shell__slot` 必须同时绑定 `:inert` 与 `visibility: hidden`（在过渡结束后或配合 CSS `transition: visibility` 生效），确保 `Tab` 键绝对不会落入不可见区域。
- **媒体零后台续播（`F2`）**：`MediaPreview.vue` 监听槽位激活态（`isActiveMedia`）及组件卸载；只要 `slotOpen` 变为 `false`、用户切换至其他槽位对象或切走文件，必须立即调用 `mediaEl.pause()`。
- **平级无嵌套可交互 DOM（`F18, F37`）**：`AppFileCard.vue` 根元素为普通 `<div>`（禁止 `role="button"` 包裹子链接/按钮）；主体预览触发区为原生 `<button type="button" class="file-card__trigger">`，右侧下载/删除操作区与其平级，补齐清晰的 `:focus-visible` 焦点环。
- **完整 ARIA 语义（`F27, F38`）**：顶栏触发器动态更新 `aria-label` 与 `aria-expanded`；所有 `role="tablist"` 补齐 `aria-controls`、`role="tabpanel"` 及 `ArrowLeft`/`ArrowRight` 键盘漫游；所有正文与徽标字号 `≥ 12px`（`0.75rem`）。

---

## 5. 电商级文件渲染与上传交互规范

### 5.1 预览外壳统一规范（`AppFilePreview`）

- **头部布局（严格 `≤ 4` 个直接操作按钮）**：
  - 左侧：`[← 返回]`（仅返回栈非空时显示）+ 类型徽标 + `[< 1/6 >]` 列表翻页器 + 文件名与紧凑元信息行（`XLSX · 1.8 MB · 今天 14:22`，启用 `tabular-nums`）；
  - 右侧：`[全屏放大]`、`[下载]`、`[··· 更多]`（body 门户菜单：定位到对应对话 / 复制链接 / 分隔线 / 危险色「删除文件…」）、`[× 关闭]`。
- **单滚动容器与固定工具栏（`F25`）**：外层 `.slot-body` 严格 `overflow: hidden; display: flex; flex-direction: column;`，每个预览器自行将工具栏、提示条和底部 Sheet 栏固定，仅把滚动职责交给核心内容画布（`flex: 1 1 auto; min-height: 0; overflow: auto;`）。
- **单实例状态缓存（`F9`）**：建立轻量会话级前端预览缓存（LRU 上限 5 个文本/表格解析结果 + 按 `fileId` 保留 `activeSheetIndex`、`filterQuery`、`zoom`、`viewMode`），侧栏 ↔ 全屏弹窗切换零重复请求、零进度丢失。
- **骨架屏加载（`F26`）**：列表加载、文档拉取与 `.xlsx` 解析统一使用 `.mera-skeleton` 骨架屏，替换所有居中旋转 Spinner。

### 5.2 8 类预览器升级验收标准

| 预览器 | Phase 2.2 必须满足的体验标准 |
| --- | --- |
| **`TablePreview`（CSV / TSV / XLSX）** | 1. 全局 `font-variant-numeric: tabular-nums`；<br>2. 自动探测纯数字/货币/百分比列右对齐；<br>3. 表格 `width: max-content; min-width: 100%` + 列宽 `min-width: 5.5rem; max-width: 20rem`，彻底消除多列竖条化；<br>4. 左侧固定行号列 + `border-collapse: separate` 吸顶表头（`z-index: 2` + 底边线）；<br>5. Excel `Date` 格式化为本地时区 `YYYY-MM-DD`（含非零时间时为 `YYYY-MM-DD HH:mm`），禁止输出 UTC ISO；<br>6. 顶部常驻轻量行筛选框；底部单行横向滚动 Sheet 栏 + 行列统计；<br>7. 超 `1 MiB` 截断 CSV 丢弃末尾不完整残行，杜绝中文 UTF-8 乱码（`F28`）。 |
| **`ImagePreview`** | 双主题 CSS 棋盘格透明画布；`@load` 读取并显示 `naturalWidth × naturalHeight px`；支持 `50% / 75% / 100% / 150% / 200% / 适应窗口` 缩放及放大态拖拽平移；补齐骨架加载态与 `@error` 重试/下载恢复卡。 |
| **`MediaPreview`** | 关槽位/切项自动暂停；监听 `@error` 渲染清晰中文编码降级卡（「当前浏览器不支持该视频编码，可下载到本地播放器查看」+ 一键下载 + 重试），专治 iPhone HEVC `.mov` / `.mkv`。 |
| **`HtmlSandboxPreview`** | 保持 `sandbox="allow-scripts"`（严禁 `allow-same-origin`）；默认白纸画布底解决深色模式黑字不可读，工具栏提供「白纸底 / 深色底」与「自适应 / 手机 `375px`」视口切换 + 源码视图。 |
| **`CodeTextPreview` & `MarkdownPreview`** | 源码视图提供「自动换行」开关与紧凑行号/语言标签；超 `1 MiB` 截断文件复制按钮文案显式标明「复制已预览部分」并在 Toast 提示完整内容请下载。 |
| **`PdfPreview`** | 补齐加载态及移动端/内嵌失败时的清晰「新标签打开 / 下载 PDF」引导卡。 |
| **`BinaryFallbackCard`** | 仅面向商家展示文件名、格式、体积与一键下载；`SHA-256` 与沙箱路径默认折叠进「技术详情」`<details>`。 |

### 5.3 上传与对话内卡片体验规范

- **整工作区拖拽托管（`F14`）**：在 `.app-shell__main` 级通过深度计数器托管 `dragenter`/`dragover`/`dragleave`/`drop`，拖入文件时浮现半透明整区 Dropzone，彻底杜绝拖到消息区松手触发浏览器跳页。
- **上传状态精确可视化（`F5, F21, F22`）**：
  - 状态严格区分：`uploading`（0–99% 进度 + 体积）→ `finalizing`（「校验中…」等待 `complete`/`HeadObject`）→ `ready` → `submitting`（禁用半透明态，**严禁落入 `failed` 分支显示红感叹号**）→ `failed`；
  - 失败芯片内仅简洁标红失败态，完整原因通过悬浮提示与输入框下方汇总区呈现；`storage_cors_etag_missing` 等运维错误码在 `errors/catalog.ts` 翻译为商家可读文案（技术细节仅记 `console.error`）。
- **防误丢与双向联动（`F4, F11, F16, F19, F33`）**：
  - 切会话 / 新建对话前检测存在 `uploading` 或 `ready` 待发附件时弹窗二次确认；
  - 预览内删除 `staging` 附件经 `useFileStore` 广播同步移除输入框对应芯片；
  - `AppFileCard` 支持 `image/*` 懒加载缩略图、来源标签（`产物`/`上传`）与 `active` 双向高亮；`AppAgentLoop` 中相邻连续产物卡片自动按 2 列紧凑网格排布；列表超 50 项（`hasMore === true`）显示 `50+`。

---

## 6. 面向后续 Phase 的扩展契约（只定边界，不预埋代码）

| 未来能力 | 所属阶段 | 接入点 | 明确约束 |
| --- | --- | --- | --- |
| **Agent 待办（Todo）** | 候选能力池 / 后续子阶段 | ① `Overview` 顶部紧凑进度与条目摘要；<br>② `WorkspaceSlot(kind="todo")` 完整清单与产物直达 | 无 Todo 数据时 `Overview` 对应区块完全隐藏，零空区块占位。 |
| **异步生图 / 生视频任务** | Phase 3.1–3.3 | `Overview`「协作与后台任务」区块展示进度与取消；完成后落库为 `kind="artifact"` 文件卡 | 直接复用 Phase 2.2 的图片/视频预览器与 2 列网格卡片。 |
| **HITL / `ask_user_question`** | Phase 5.0 | **仅在主对话流最新轮次底部渲染结构化确认/问答卡片**；滚离底部时输入区上方浮现轻量回底锚点 | **严禁进入顶栏按钮或 Overview 浮层**；回答后就地折叠为轻量历史记录。 |
| **SubAgent 协作** | Phase 9.0–9.1 | ① 主对话流以紧凑委派胶囊呈现（不倾倒子 Agent 过程噪音）；<br>② `Overview`「协作与后台任务」实时汇总；<br>③ `WorkspaceSlot(kind="subagent")` 展示隔离轨迹与关联产物 | 点击关联产物直接 `openSlot({ kind: "file", id })`，左上角 `←` 一键回到该 SubAgent 轨迹。 |

---

## 7. 设计系统真值统一（`F17`）

Phase 2.2 实施前或首批任务中，必须同步收口设计文档真值：
- 将 `DESIGN.md` 与 `PRODUCT.md` 中的品牌主色由「活力珊瑚橘（Merchant Coral `#ce411f`）」更新为线上代码已落地的 **「麦芽翠绿（Sprout Emerald）」**（浅色 `#16794a` / Hover `#12633d` / 文字 `#146c42` / 软底 `#eaf6f0`；深色 `#198754` / Hover `#157347` / 文字 `#4ade80` / 软底 `#13281d`），保持 90%+ Codex 无彩中性骨架与 WCAG AA 对比度门槛不变；
- 在 `DESIGN.md` 的 Layout 与 Components 章节补充「顶栏 Overview Popover（可钉住）」「右侧通用内容槽位（Generic Slot）」「中屏自动软收起规则」与「电商级文件渲染规范」。

---

## 8. 验收标准与完成定义（Definition of Done）

Phase 2.2 只有在以下全部条件满足后方可标记完成：

1. **架构与边界验证**：
   - `useFileStore` 不再持有右侧栏展开/宽度/壳层状态，由 `useWorkspaceSlotStore` 统一管理；
   - 顶栏右侧无任何「待确认」或告警色胶囊；Overview 默认以 Popover 浮层呈现，支持一键 Pin 停靠右侧槽位且在同时查看文件时提供 Dock 双项切换条；
   - `storage.enabled=false` 时不破坏任何既有 Phase 1 / 1.1 / 1.2 / 2.0 行为。
2. **Critique 缺陷清零验证**：
   - 5 个 P0（`F1–F5`）与全部 15 个 P1（`F6–F17, F35–F37`）100% 关闭并有对应单元测试或 E2E 覆盖；
   - 重新运行 `/impeccable critique` 目标 `ConversationWorkspaceView.vue`，设计健康总分从 `18/40` 提升至 `≥ 32/40`（Good 及以上，零 P0、零 P1）。
3. **关键场景 E2E 与自动化门禁**：
   - Playwright E2E 覆盖：① 默认纯净双栏 → 打开 Overview Popover → Pin 停靠右侧 → 点开文件出现 Dock 切换条 → 取消钉住；② `1280×800` 下打开右侧槽位自动软收起左栏、关闭后自动还原；③ 表格预览（数值右对齐、本地日期、搜索、切换 Sheet）→ 全屏放大弹窗（不溢出视口且保留当前 Sheet 与筛选词）→ `Esc` 逐层退出；④ 播放视频时关闭右侧槽位验证自动暂停；⑤ 携带上传中/待发附件切会话触发确认拦截；⑥ 整工作区拖拽上传不跳页；⑦ 深色模式下 HTML 沙箱预览可读性与手机 `375px` 视口切换；
   - 前端全量门禁通过：
     - `pnpm --dir frontend typecheck`
     - `pnpm --dir frontend test`
     - `pnpm --dir frontend build`
     - 相关 Playwright E2E 用例全部通过。
4. **文档回写**：
   - `DESIGN.md`、`PRODUCT.md` 已同步为麦芽翠绿单一真值；
   - `docs/plans/overview.md` 中的 Phase 2.2 状态更新为已完成。
