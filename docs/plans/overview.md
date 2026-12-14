# 麦芽（Mera）路线图与需求工作方式

> 状态：Active  
> 产品定名：麦芽（Mera，原工程代号 麦芽（Mera）；历史 Phase 归档文档保留原代号）  
> 文档职责：仓库级入口、阶段路线和新需求工作流  
> 当前基线：Phase 1 已完成建设，后续改动按所属 Phase 维护

## 1. 文档职责

本文档是麦芽（Mera）仓库处理新需求时的第一入口，只负责：

- 说明产品按哪些 Phase 演进，以及每个 Phase 的目标和状态。
- 帮助新需求定位到已有 Phase，或决定是否需要新增 Phase。
- 规定从需求到 SPEC、contracts、可执行 Plan、实现和验收的工作顺序。

本文档不定义具体 API、数据库字段、SSE 结构、组件实现或任务文件所有权。这些内容必须进入对应 Phase 的 SPEC、contracts 和 plans，不能直接从路线图进入代码实现。

## 2. 文档层级与事实来源

| 层级 | 路径 | 职责 |
| --- | --- | --- |
| 仓库协作规则 | `AGENTS.md` | 全仓强制工程规范与红线 |
| 仓库路线图 | `docs/plans/overview.md` | 阶段划分、状态、需求定位和工作流 |
| Phase SPEC | `docs/specs/phaseN/SPEC.md` | 当前 Phase 的范围、架构决策、非目标和完成定义 |
| Phase contracts | `docs/contracts/phaseN/` | 已冻结的 HTTP/SSE/数据/框架契约、golden fixtures 和裁决 |
| Phase 计划总览 | `docs/plans/phaseN/00-overview.md` | Plan 列表、依赖关系、执行波次、文件所有权和统一验证 |
| 可执行 Plan | `docs/plans/phaseN/NN-*.md` | 单个可实施、验证和交接的工作单元 |
| 代码与迁移 | `backend/`、`frontend/` 等 | 按冻结输入完成的实现 |

同一 Phase 内，Plan 必须同时满足该 Phase 的 SPEC 和已冻结 contracts。二者冲突时不得自行选择其一，应停止实现并进行受控修订。

## 3. 新需求标准工作流

```mermaid
flowchart TD
    R["收到新需求"] --> O["阅读仓库 overview"]
    O --> L{"定位到已有 Phase?"}
    L -->|是| S["阅读或修订该 Phase SPEC"]
    L -->|否| N["在 overview 中新增 Phase"]
    N --> S2["创建新 Phase SPEC"]
    S --> G{"SPEC 是否足以冻结边界?"}
    S2 --> G
    G -->|否| S
    G -->|是| C["研究并冻结 contracts / fixtures / ADR"]
    C --> P["编写 Phase 计划总览和可执行 Plans"]
    P --> I["按依赖顺序实现"]
    I --> V["Targeted tests、回归、lint、typecheck、E2E"]
    V --> U["更新交接和 Phase 状态"]
```

具体规则：

1. **先定位 Phase**：任何新需求先阅读本文件，判断它属于现有 Phase 的补强、尚未启动的规划 Phase，还是一个新的跨阶段方向。
2. **先 SPEC，后实现**：没有对应 Phase SPEC，或 SPEC 尚未明确范围、非目标、架构约束和完成定义时，不得直接编写实现代码。
3. **冻结 contracts**：涉及跨层协议、数据库结构、外部框架真实行为或共享 fixture 时，先完成必要 Spike/ADR，并在 `docs/contracts/phaseN/` 固化结果。
4. **再拆可执行 Plan**：根据 SPEC 和 contracts 编写 `00-overview.md` 及 `NN-*.md`。每个 Plan 必须声明前置、冻结输入、独占路径、交付物、禁止项、验证和交接。
5. **最后实现**：实现只能消费已确认的 SPEC、contracts 和 Plan；发现冲突时停止并回到对应文档层修订。
6. **完成后回写状态**：Phase 完成或范围发生变化时，更新本 overview 的状态与链接；不得让路线图长期落后于实际实现。

维护类需求如果只修复既有 Phase 的缺陷，可以沿用该 Phase 的 SPEC 和 contracts，但仍需形成与风险相称的实施 Plan 或明确变更记录。涉及公共契约、架构边界或完成定义的维护，不得以“只是修复”为由绕过文档修订。

## 4. Phase 路线图

### Phase 1：对话脚手架

> 状态：已完成建设，进入维护  
> SPEC：[Phase 1 SPEC](../specs/phase1/SPEC.md)  
> contracts：[Phase 1 contracts](../contracts/phase1/)  
> plans：[Phase 1 计划总览](phase1/00-overview.md)

建立可运行的对话闭环：Conversation/Message 持久化、LangChain Agent Loop、通用 Tool 基础设施、Redis Streams SSE 续接、开发身份、Vue 对话界面和单镜像交付。Phase 1 不交付右侧待办/产物面板、业务 Tool、对象存储、OpenSandbox 或正式认证。

### Phase 1.1：本地账号认证

> 状态：已完成建设，进入维护；SPEC、contracts、P01–P08 与完整交付门禁均已验收
>
> SPEC：[Phase 1.1 SPEC](../specs/phase1.1/SPEC.md)
>
> contracts：[Phase 1.1 contracts](../contracts/phase1.1/)
>
> plans：[Phase 1.1 计划总览](phase1.1/00-overview.md)

在 Phase 1 已完成的用户隔离基础上补齐本地账号认证：邮箱注册、邮箱密码登录、服务端会话、
同源 Cookie、CSRF 防护、退出登录，以及登录/注册页面。Phase 1.1 位于已完成的 Phase 1 与规划中的
Phase 2 之间；实际实施以 Phase 1 代码为前置，并保持 Conversation/Message 已有 `user_id` 隔离协议不变。

Phase 1.1 不包含邮箱验证、找回或修改密码、MFA、OIDC/OAuth、账号删除、管理员后台或复杂
RBAC。具体数据模型、安全边界、HTTP 协议和完成定义以 Phase 1.1 SPEC 为准。

### Phase 1.2：Web Fetch Tool

> 状态：已完成（2026-08-15）
>
> SPEC：[Phase 1.2 SPEC](../specs/phase1.2/SPEC.md)
>
> contracts：[Phase 1.2 contracts](../contracts/phase1.2/)
>
> plans：[Phase 1.2 计划总览](phase1.2/00-overview.md)

在 Phase 1 通用 Tool Registry/Executor 和 Phase 1.1 身份基线上，新增显式配置的
`web_fetch` Tool，供 Agent 以 HTTP GET 读取小型公开文本资源并验证同批 Tool 并行执行。
Phase 1.2 不提供通用浏览器、JavaScript 执行、认证请求、任意重定向、二进制下载或绕过出站安全策略。

### Phase 1 维护修复（`fix-phase1`）：Turn 模型、主 Loop 竞态修复、Turn-First 协议重构与前端工程治理

> 状态：已完成（2026-12-05，v1.0 P01–P07、v2.0 F8 P08–P12、v3.0 F9 P13–P16 与 v4.0 F10 后端加固全部通过）
>
> SPEC：[fix-phase1 SPEC](../specs/fix-phase1/SPEC.md)
>
> contracts：[Phase 1 contracts](../contracts/phase1/)（随 v1.0 / v2.0 完成受控修订；v3.0 F9 为纯前端治理，不改动公共契约）
>
> plans：[fix-phase1 计划总览](fix-phase1/00-overview.md)

在进入 Phase 2 前，针对主 Agent Loop、前后端对话链路与前端工程基线做三轮加固：
- **v1.0（F0–F7 / P01–P07，已完成）**：引入无物理外键的 `Turn` 模型（拆除全库 4 个存量物理外键）、Token 采集与展示、收口主 Loop 冷启动/终态/畸形工具调用/日志/优雅退出等竞态缺陷。
- **v2.0（F8 / P08–P12，已完成）**：彻底收口为 Turn-First 协议与前端模型——统一 `POST /api/v1/conversations` 取消空会话、`GET /turns` 倒序分页（仅带 `user_message` + `final_message`，不含 `total_usage`）+ 紧接单次批量 `GET /messages?turn_id=...`、`GET .../turns/{turn_id}/events` 按轮 SSE 与终态零全量重载、前端合并为单一 `useTurnStore`、删除 `sessionStorage` 快照、错误内联到失败轮次卡片。
- **v3.0（F9 / P13–P16，已完成）**：纯前端工程规范与架构治理——建立统一中文错误翻译层与 5 级错误展示载体规范（Toast / 独立 `#banner` 槽 / 404 状态页 / 消除双报与静默吞错）、HTTP/SSE 封装超时/取消/领域拆分与断连鉴权探测、抽离高频复用组件并修复流式 `O(1)` `watch` 性能与表单校验拦截、收口 Store 与 Router 边界（兜底路由、参数正则、重试跳转闭环、移出连接句柄、LRU 淘汰）。
- **v4.0（F10，已完成）**：后端全维度工程加固与多 Worker 租约——新增 `turns` 租约列/心跳与分批过期回收以支持多 Worker 滚动发布，修复 SSE 回放空洞/每 Token 鉴权放大/TTL 续期、`AgentRunner` 缺失 `aclose()` 与双终态、`web_fetch` DNS Rebinding 与同步 CA 读取、认证事务跨 Redis I/O（修订 Phase 1.1 D07/D08）、请求体无界缓冲、`REPEATABLE READ` 只读快照、资源池与超时上限及跨层代码去重。

### Phase 2：可执行代码的隔离环境与产物持久化

> 状态：规划与演进中；按 `phase2.0`、`phase2.1` 与 `phase2.2` 顺序推进（分支对应 `feature/phase2.0`、`feature/phase2.1`、`feature/phase2.2`）

由于后续多模态处理、文档/表格产出与复杂技能编排都依赖一个真正的运行环境，Phase 2 先引入隔离沙箱执行能力，再补齐产物文件的持久化对象存储与访问。

#### Phase 2.0：沙箱接入（E2B / OpenSandbox）

> 状态：已完成（2026-12-06，P01–P05、全仓自动化门禁与本地 Docker OpenSandbox 实机冒烟全部通过）
>
> SPEC：[Phase 2.0 SPEC](../specs/phase2.0/SPEC.md)
>
> contracts：[Phase 2.0 contracts](../contracts/phase2.0/)
>
> plans：[Phase 2.0 计划总览](phase2.0/00-overview.md)

增加受控的命令和代码隔离执行能力：

- 接入 E2B / OpenSandbox（具体选型与适配器边界由 ADR 冻结），引入应用侧 `SandboxService` 抽象。
- 复用 Phase 1 通用 Tool Registry、Executor 与 Turn/Message 轨迹持久化，让 Agent 能够在隔离沙箱中执行命令与代码，生成代码、文档、表格等多种类型的产物。
- 明确 Sandbox 与 Conversation 的绑定关系、TTL、资源配额、出网策略、密钥注入和生命周期回收策略。
- 本地与生产 runtime 边界及安全隔离约束在 `docs/specs/phase2.0/SPEC.md` 与 ADR 中明确；Phase 2.0 不交付永久对象存储与右侧持久化产物面板（留待 Phase 2.1）。

#### Phase 2.1：OSS 对象存储、浏览器直传文件与产物持久化

> 状态：已完成（2026-12-07，v1.3 P01–P07 全部实施与整分支 Review 修复完成，全仓后端 479 tests、前端 188 tests、构建与 Playwright E2E 全部通过）
>
> SPEC：[Phase 2.1 SPEC](../specs/phase2.1/SPEC.md)
>
> contracts：[Phase 2.1 contracts](../contracts/phase2.1/)
>
> plans：[Phase 2.1 计划总览](phase2.1/00-overview.md)

解决沙箱环境非持久的问题，并打通「浏览器零后端中转直传文件/大视频 ↔ 沙箱消费加工 ↔ 永久产物交付」闭环：

- 接入 S3 兼容对象存储 / OSS（`ObjectStorageProvider` Port + `aioboto3` Adapter；面向公网可达 OSS URL，同时在 `compose.yaml` 提供本地 MinIO）。
- 统一采用 `File` 领域模型（`files` 表，无物理外键，`kind=upload|artifact`、`binding_status=uploading|staging|bound`），文件正文存入对象存储（高熵不可枚举 Key + 完整公网短 URL），PostgreSQL 仅保存元数据、分片会话与对象回收追踪。
- 对话输入框采用浏览器直传混合方案（小文件 ≤16 MiB 单 Presigned PUT，大视频 >16 MiB 自动切 S3 Multipart 并发分片直传，默认上限 512 MiB），后端 `complete` 仅做 `HeadObject` 核验真实大小 + 读前 8 KiB 魔数 MIME 嗅探（FastAPI 零大文件内存占用）；上下文向模型注入文件元信息与完整公网短 URL；放开生产/预发环境沙箱 `allow_public` 出网配置；Agent 仅新增单个 `persist_and_show_file` 工具经 SSE `agent.file.created` 实时展示。
- 前端升级三栏可折叠布局：依托 `persist_and_show_file` 渲染「占位卡片 → 原地就绪卡片」，点击卡片在右侧边栏展开通用安全预览（图片、大视频 HTTP `Range` 播放、Markdown、代码/JSON、CSV/TSV、懒加载 `.xlsx` 多 Sheet 表格、无 `allow-same-origin` 沙箱 `.html`、PDF 与通用下载兜底）。

#### Phase 2.2：工作台通用槽位、可钉住总览浮层与文件渲染体验重构

> 状态：已完成（2026-12-10 完成 P01–P04；2026-12-14 完成 P05–P08 前端全面审查加固与终审修复；前端 `typecheck` 0 错误、Vitest 33 文件 220 passed、`vite build` 主入口 JS 降至 125.42 kB / CSS 降至 111.16 kB、Playwright `e2e/files.spec.ts` 全部通过）
>
> SPEC：[Phase 2.2 SPEC](../specs/phase2.2/SPEC.md)
>
> plans：[Phase 2.2 计划总览](phase2.2/00-overview.md)

纯前端工作台架构重构与 Phase 2.1 体验加固（不改动后端 Schema/API/SSE）：

- 将原寄生在 `useFileStore` 的文件侧栏解耦重构为 **顶栏可钉住 Overview Popover（浮层 ↔ 停靠同槽）+ 纯粹的右侧通用内容槽位（`useWorkspaceSlotStore` / `AppWorkspaceSlot` + `slot-registry.ts`）**，解除槽位与 `storageEnabled` 硬耦合，为后续 Agent Todo、Phase 3 异步生成、Phase 9 SubAgent 轨迹确立统一前端扩展契约，并明确 Phase 5 HITL（`ask_user_question`）仅留在主对话流、不进入顶栏。
- 清零 Phase 2.1 与前端全面审查发现的全部 P0/P1/P2 架构缺陷：安全层（`DOMPurify` 外链保留 + 真实 `jsdom` 验证、`HtmlSandboxPreview` 严格 CSP `<meta>`）、传输与状态层（直传 XHR 超时/`403` 驱逐重签/`complete` 超时不误删、预览流读含超时与 `AbortSignal`/`401` 闭环、`useTurnStore` 切会话与覆盖竞态、`preview-cache` 登出/删文件清理与 LRU、入站宽容校验）、交互层（移除 `vue-element-plus-x`/`x-markdown-vue` 改用原生 `<textarea>`、统一 LIFO `useOverlayStack`、单实例 `<Teleport>` 全屏与焦点恢复、路由级上传保护与空态快捷回填）、包体瘦身与 CSS 5 模块拆分。
- 同步收口 `DESIGN.md` 与 `PRODUCT.md` 品牌主色为线上已落地的「麦芽翠绿（Sprout Emerald）」。

### Phase 3：多模态理解与生成模型接入

> 状态：规划中；启动前按子阶段创建对应 SPEC

补齐电商场景必需的图片与视频多模态理解及生成能力：

- `phase3.0`：接入 Gemini，具备图片/视频理解能力。
- `phase3.1`：建立统一的生成任务状态机（结合消息队列与持久化状态），支持图片/视频等异步生成任务的全流程管理。
- `phase3.2`：接入图片生成模型（如 Nano Banana / GPT Image 2，待定）。
- `phase3.3`：接入视频生成模型（如 Seedance / Kling，待定）。

### Phase 4：流程编排 SOP —— Skills 接入

> 状态：规划中；启动前按子阶段创建对应 SPEC

把高频电商场景的不稳定临场发挥固化为可复用、可编排的流程 SOP：

- `phase4.0`：接入 Skills，固定不同业务场景下的流程 SOP，提升输出稳定性。
- `phase4.1`：引入 Skills 编排能力，引导模型自行完成意图识别和分流。
- `phase4.2`（待定）：引入向量能力与 `FindSkills`，支持接入更多 Skills 同时控制 Token 消耗。

### Phase 5：Permission Mode 与 HITL 接入

> 状态：规划中；启动前必须创建 `docs/specs/phase5.0/SPEC.md`

针对高成本或关键操作（如图片/视频生成等）收紧权限并在关键节点引入人工确认：

- `phase5.0`：完成 Permissions 划分（含 Tool 可见性/执行权限控制）与 Human-in-the-Loop（执行前中断、人工确认与恢复）实现。

### Phase 6：竞对与平台数据接入 —— TikHub MCP

> 状态：规划中；启动前按子阶段创建对应 SPEC

通过 MCP 接入主流电商平台商品与趋势数据，打通「选品 → 素材生成」链路：

- `phase6.0`：完善 MCP 基建，接入 TikHub MCP Server。
- `phase6.1`：新增「智能选品」Skill，串联后续「素材生成」阶段。

### Phase 7：跨对话长期记忆

> 状态：规划中；启动前按子阶段创建对应 SPEC

解决新开对话遗忘用户偏好与历史需求的问题：

- `phase7.0`：梳理长期记忆分类并对比主流开源技术方案。
- `phase7.1`：实现麦芽（Mera）的长期记忆（基于 PostgreSQL + PGVector 的向量化存储、检索与遗忘），并与 Conversation Message、Agent 工作状态保持独立存储边界。

### Phase 8：上下文压缩

> 状态：规划中；启动前按子阶段创建对应 SPEC

主动压缩长对话上下文，延长单次对话的有效生命周期：

- `phase8.0`：梳理上下文压缩的阶段划分与主流实现方式。
- `phase8.1`：实现麦芽（Mera）的三阶段上下文压缩与派生摘要；原始 PostgreSQL Message 不因压缩而删除或覆盖。

### Phase 9：SubAgent 协作

> 状态：规划中；启动前按子阶段创建对应 SPEC

引入多 Agent 并行协作，提高复杂调研与多步骤交付效率并降低主上下文占用：

- `phase9.0`：对比主流 SubAgent 实现方式（Supervisor vs Swarm）。
- `phase9.1`：实现麦芽（Mera）的 Supervisor SubAgent 协作方式。

### Phase 10：IM 接入

> 状态：方向预告；启动前必须创建对应 SPEC

将麦芽（Mera）从 Web 延伸到即时通信渠道入口，具体渠道与能力边界以后续 SPEC 为准。

### Phase 11：定时任务

> 状态：方向预告；启动前必须创建对应 SPEC

扩展可按时间主动触发的 Agent 任务能力，具体调度与隔离边界以后续 SPEC 为准。

### 候选能力池（非主线阶段，按需拆分专题或并入对应 Phase）

以下能力不属于上述 Phase 2–11 主线编号，后续如有需要可按内聚边界单独拆出子阶段 SPEC：

- Agent 待办（如 `set_todos` Tool 与工作区待办列表）。
- Phase 1.1 之外的扩展身份与权限能力（MFA、OIDC/OAuth、邮箱验证、密码找回、管理员后台与可扩展 RBAC）。
- 更多对话模型 Provider（Anthropic-compatible、OpenAI Responses-compatible）与用户级模型配置 / BYOK。
- 应用级 Hook 系统（通过 Adapter 映射到 LangChain Agent Middleware 生命周期）。
- OpenTelemetry 等完整可观测性；如未来确有需求，再评估独立 Worker。

## 5. Phase 启动与完成门槛

一个 Phase 可以进入实现前，至少应具备：

- 已在本 overview 中明确目标、状态和与前置 Phase 的关系。
- 已创建对应 Phase SPEC，并明确范围、非目标、核心架构和完成定义。
- 对公共协议和高风险框架行为完成必要研究，contracts/fixtures/ADR 已冻结。
- 已创建 Phase 计划总览和可执行 Plans，依赖关系与文件所有权无冲突。
- 每个 Plan 都有可实际运行的验证命令。

一个 Phase 只有在 SPEC 的完成定义、contracts 一致性、所有 Plans 验收和必要 E2E 均通过后，才能在本 overview 中标记为完成。
