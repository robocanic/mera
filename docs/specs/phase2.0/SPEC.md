# 麦芽（Mera） Phase 2.0：沙箱接入工程规范

> 状态：Completed（2026-12-06，P01–P05、全仓自动化门禁与本地 OpenSandbox Docker 实机冒烟全部通过）
> 规范版本：1.0
> 适用阶段：Phase 2.0 — 可执行代码的隔离环境（沙箱抽象与 OpenSandbox 落地）
> 分支：`feature/phase2.0`
> 实施前置：Phase 1 / 1.1 / 1.2 / `fix-phase1`（F0–F10）已完成基线
> 仓库路线图：`docs/plans/overview.md`

## 1. 文档目的

本文档定义麦芽（Mera）Phase 2.0 的产品意图、范围边界、架构方案选择、沙箱抽象与多 Worker 生命周期设计、6 个核心工具契约、安全约束与完成定义。

Phase 2.0 为后续路线打下真正的隔离执行底座：
- **Phase 2.1**：把沙箱 `/workspace` 中生成的临时文件显式持久化到 OSS 对象存储。
- **Phase 3**：在沙箱内执行多模态素材后处理（图片/视频/文档/表格处理脚本）。
- **Phase 4**：在确定性隔离工作区内运行 Skills SOP 脚本。
- **Phase 9**：同一会话内的主 Agent 与 SubAgent 共享该会话的隔离工作区。

本文档不是可执行 Plan。正式实现前必须同步完成并冻结：
1. `docs/contracts/phase2.0/adr-001-sandbox-abstraction.md` 中的抽象边界与 OpenSandbox Spike 实测结论。
2. `docs/contracts/phase2.0/` 中的数据库、配置、工具 Schema 与 golden fixtures。
3. `docs/plans/phase2.0/00-overview.md` 与按依赖拆解的可执行 Plans。

---

## 2. 目标、闭环与范围

### 2.1 目标闭环

```text
用户发送需要运行代码/处理数据/生成文档或表格的请求
  → Agent Loop 启动，系统提示词声明隔离工作区 /workspace 与 6 个可用工具
  → Agent 首次调用任一沙箱工具（bash / read_file / write_file / edit_file / glob / grep）
  → SandboxService 校验租户归属与单用户配额，按需懒创建会话专属沙箱并持久化映射
  → 工具在隔离沙箱 /workspace 内受控执行，返回结构化且带截断保护的结果
  → 同会话后续步骤与后续轮次跨 Worker 复连同一沙箱，并自动续期空闲 TTL
  → 空闲超期后由后台任务自动回收销毁；若用户后续继续对话，再次调用时自动重建并显式提示模型环境已重置
  → 用户删除会话时原子标记沙箱待销毁，并在事务外异步销毁远端容器
```

### 2.2 包含范围

- **沙箱抽象层（Port）**：在 `backend/app/sandbox/` 定义厂商无关的 `SandboxProvider` 协议、领域模型与稳定异常体系，未来接入 E2B 等引擎只需新增 Adapter。
- **首个具体实现（Adapter）**：实现 `OpenSandboxProvider`，在 Adapter 边界封装官方异步 `opensandbox` Python SDK；本地开发通过 OpenSandbox Server（Docker runtime）运行，生产可配置切换至 Kubernetes runtime。
- **会话级状态持久化**：新增 `sandboxes` 表（遵循全仓无物理外键规范）与 `SandboxRepository`，支撑多 Worker 复连、并发防重创建、空闲 TTL 续期、单用户活跃上限配额与回收审计。
- **应用服务与生命周期**：实现 `SandboxService` 与定时回收循环（接入 `application_lifespan`），并在 `ConversationService.delete` 软删除会话时触发异步清理。
- **6 个对齐 Claude Code 的 Native Tools**：通过现有 `ToolRegistry` / `ToolExecutor` 注册 `bash`、`read_file`、`write_file`、`edit_file`、`glob`、`grep`，路径全部收窄在 `/workspace` 内。
- **批量工具读写屏障**：在 `ParallelToolBatch` 中激活现有 `ToolDefinition.has_side_effects` 语义——只读工具继续并发执行，有副作用工具（`bash`、`write_file`、`edit_file`）按数组顺序执行读写屏障，避免同批 `write_file` + `bash` 竞态。
- **系统提示词增补**：沙箱启用时向系统提示词追加简洁工作区说明（`/workspace` 约定、非交互式执行与环境易失性提示）；未启用时保持现有提示词不变。
- **分组配置与分环境安全护栏**：新增 `sandbox` 配置组，默认 `enabled: false`（与 `web_fetch` 一致，不破坏存量测试与未配置沙箱的本地环境）；`staging`/`production` 强制显式出网白名单策略。
- **本地开发文档与示例配置**：更新 `backend/config.example.yaml` 与本地运行说明，明确如何启动本地 OpenSandbox Server。

### 2.3 非目标（Non-Goals）

- **不做对象存储与永久产物管理**：不接入 OSS / MinIO，不实现 `persist_artifact`、产物表或右侧产物/文件预览面板（全部留待 Phase 2.1）。
- **不做第二个具体沙箱 Provider**：Phase 2.0 仅落地 `OpenSandboxProvider`；E2B 等作为后续可插拔 Adapter，不在本期引入其 SDK 或配置。
- **不做持久化 Jupyter / Code Interpreter 内核**：代码通过非交互式 `bash`（如 `python3 /workspace/...`）执行，不维护长驻内存 REPL 会话。
- **不做命令实时流式输出**：`bash` 输出在命令结束或超时后作为单次 Tool Result 返回，不新增终端流式 SSE 事件类型。
- **不做权限审批与 HITL**：高危命令人工确认与 Permission Mode 留待 Phase 5.0。
- **不做独立公开 HTTP 沙箱 API**：不暴露 `/api/v1/sandboxes/*` 端点；沙箱仅作为 Agent 内部执行环境，由 `SandboxService` 托管。
- **不做前端新布局或定制终端 UI**：沿用现有 `AppToolCallCard` 展示 6 个工具的调用参数与结构化结果。

### 2.4 反目标（Anti-Goals）

以下情况即使功能“跑通”也视为失败：
- 在持有 PostgreSQL 事务期间发起任何 OpenSandbox 网络请求或阻塞等待（违反 F10 并发与连接池红线）。
- 向沙箱容器环境变量、文件系统或错误消息泄漏宿主机路径、应用密钥、数据库/Redis 凭据、LLM API Key 或 OpenSandbox Server API Key。
- 不同会话之间发生沙箱复用、文件串扰或跨租户（跨 `user_id`）访问。
- 沙箱默认关闭时导致任何现有 Phase 1 / 1.1 / 1.2 / `fix-phase1` 测试失败或行为变化；沙箱服务不可用时导致纯文本对话或登录不可用。

---

## 3. 架构方案对比（Approaches）

在确定实现路径前，评审了以下三种方案：

| 方案 | 做法 | 优点 | 权衡与淘汰原因 |
| --- | --- | --- | --- |
| **方案 A（已选）**：Port/Adapter 抽象 + PostgreSQL `sandboxes` 状态表 + 6 个自建 Native Tool | `SandboxProvider` 抽象 + `OpenSandboxProvider`；PG 表记录会话与沙箱映射、租约、TTL 与状态机；6 个工具注册进现有 `ToolRegistry` / `ToolExecutor` | 严格遵循 `Router → Service → Repository/Port → Adapter`；天然支持多 Worker 复连、并发防双创建与单用户配额；为 Phase 2.1 产物追溯和 Phase 9 SubAgent 共享提供稳定锚点 | 需新增 1 张 Alembic 表与定时回收逻辑（复杂度可控） |
| **方案 B**：Redis 临时映射（不建 PG 表）+ `SandboxProvider` + 6 个 Native Tool | 用 Redis Hash 记录 `conversation_id → external_sandbox_id`，依赖 Redis TTL 与 OpenSandbox 自身过期 | 省去 1 张 PG 迁移表 | Redis 驱逐/重启即丢失孤儿沙箱追踪；跨 Worker 防双创建和精确单用户配额脆弱；会话删除难以可靠清理 |
| **方案 C**：直接引入 LangChain `deepagents` 的 `FilesystemMiddleware` + `OpenSandboxBackend` | 由第三方库托管沙箱工具与系统提示词 | 短期代码量最少 | 绕过麦芽现有 `ToolRegistry`/`ToolExecutor`/严格类型边界，黑盒化核心 Harness 模块，与项目学习目标及后续 Phase 5/8 深度定制冲突 |

**最终选择：方案 A。**

---

## 4. 核心架构与边界设计

### 4.1 分层与依赖方向

严格遵循 `AGENTS.md` 依赖方向：`Router / Agent Tool → Service → Repository / Port → Adapter`。

```text
backend/app/
  sandbox/
    __init__.py
    contracts.py        # SandboxProvider Protocol、领域模型（SandboxHandle / ExecResult / FileEntry 等）、SandboxError
    opensandbox.py      # OpenSandboxProvider（仅此处 import opensandbox SDK）
    path_guard.py       # /workspace 路径规范化与防穿越纯函数
    service.py          # SandboxService（懒创建、复连、续期、配额、LRU 淘汰、过期重建、销毁与回收）
  db/
    models/
      sandbox.py                # Sandbox ORM（`sandboxes` 表，无物理外键）
    repositories/
      sandboxes.py              # SandboxRepository
  agent/
    tools/
      sandbox.py        # 6 个 Claude Code 对齐 ToolDefinition（只依赖 SandboxService）
      parallel.py       # 扩展读写屏障（按 has_side_effects 串行化有副作用调用）
```

边界约束：
- `backend/app/agent/tools/sandbox.py` 只调用 `SandboxService`，不得直接访问 `OpenSandboxProvider`、SQLAlchemy 或 `opensandbox` SDK。
- `backend/app/sandbox/opensandbox.py` 是唯一允许 `import opensandbox` 的模块；所有第三方缺失类型标注与异常映射收口在该模块内部。
- 业务代码不得依赖 `opensandbox` 具体异常类或返回值类型。

### 4.2 会话隔离与多阶段演进对齐

- **隔离粒度**：严格 `1 Conversation ↔ 最多 1 个活跃 Sandbox`。不同会话绝不共享沙箱，杜绝并发多会话文件覆盖、依赖冲突、OOM 互相拖垮，并确保 Phase 2.1 产物归属与 Phase 4 Skills 工作目录干净确定。
- **未来 Phase 9 兼容**：同一会话内的 SubAgent 传入相同 `conversation_id` 即可天然复用该会话沙箱，无需破坏本 Phase 表结构。
- **工作区根路径**：统一固定为 `/workspace`（沙箱内所有工具操作的唯一合法根目录）。

### 4.3 `SandboxProvider` 抽象（Port）

`SandboxProvider` 暴露最小且厂商无关的异步原语，不包含任何 OpenSandbox 或 E2B 专有概念，且不预埋 Phase 2.0 未消费的接口：

- **生命周期原语**：
  - `create(spec: SandboxCreateSpec) -> SandboxHandle`：按镜像、资源配额、TTL、出网策略与标签创建新沙箱，并确保 `/workspace` 目录存在。
  - `connect(external_sandbox_id: str) -> SandboxHandle | None`：复连已有沙箱；若远端已不存在/已过期返回 `None`（由上层触发重建）。
  - `renew(handle: SandboxHandle, ttl_seconds: int) -> datetime`：续期远端沙箱 TTL，返回新的预期过期时间。
  - `destroy(external_sandbox_id: str) -> None`：幂等销毁远端沙箱（远端已不存在视为成功）。
  - `aclose() -> None`：关闭本地 HTTP/SDK 连接资源，**不得销毁仍在运行中的远端沙箱**（保障多 Worker 滚动发布期间在途会话不受影响）。
- **执行与工作区原语**：
  - `exec_command(handle: SandboxHandle, request: SandboxExecRequest) -> SandboxExecResult`：在 `/workspace`（或指定合法子目录）执行非交互式命令，受单次超时与输出字节上限保护。
  - `read_file_bytes(handle: SandboxHandle, path: str, *, max_bytes: int) -> bytes`：在校验真实路径不越出 `/workspace` 后按整文件字节上限读取完整内容（服务 `edit_file` 及未来 Phase 2.1 产物读取）。
  - `write_file_bytes(handle: SandboxHandle, path: str, content: bytes) -> None`：在校验目标真实路径不越出 `/workspace` 后自动建父目录并写入文件（服务 `write_file` 与 `edit_file`）。
  - `read_text_slice(handle: SandboxHandle, request: SandboxReadSliceRequest) -> SandboxReadSliceResult`：在沙箱侧按 `offset`/`limit` 行区间与返回片字节上限读取文本切片（含二进制检测、symlink 越界校验与总行数统计），避免读取大文件时整文件过网。
  - `glob_files(handle: SandboxHandle, request: SandboxGlobRequest) -> SandboxGlobResult`：在沙箱 `/workspace` 范围内按 glob 模式检索路径（屏蔽越界 symlink，稳定排序并受条数上限约束）。
  - `grep_files(handle: SandboxHandle, request: SandboxGrepRequest) -> SandboxGrepResult`：在沙箱 `/workspace` 范围内按正则/字面量搜索文本内容（跳过二进制文件、屏蔽越界 symlink、单行截断并受结果条数上限约束）。

> 细化说明（架构师决定，可审阅调整）：
> 1. 将 `read_text_slice`、`glob_files`、`grep_files` 提升至 `SandboxProvider` Port，使 `SandboxService` 与容器内部脚本完全解耦，并让 `FakeSandboxProvider` 可在纯内存中高速、确定性地测试全部 6 个工具；移除了 Phase 2.0 不调用的 `list_entries`。
> 2. `OpenSandboxProvider` 侧实现 `read_text_slice` / `glob_files` / `grep_files` 及 symlink 真实路径校验时，要求所配置的沙箱镜像内置 `python3`（默认 `python:3.12-slim` 已满足），并通过严格参数化传参（非 shell 拼接）杜绝命令注入；具体 SDK 与命令封装细节在 Spike 阶段冻结。

### 4.4 数据库模型与多 Worker 状态机（`sandboxes`）

遵循全仓无物理外键规范：采用逻辑关联列 `user_id`、`conversation_id` 加索引，由事务行锁与 Service 层保障一致性。

核心字段（继承 `AuditMixin` 的 `status`/`created_at`/`updated_at` 风格，或按状态枚举独立管理，最终列类型在 `docs/contracts/phase2.0/database.md` 冻结）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `BIGINT IDENTITY PK` | 主键 |
| `user_id` | `BIGINT NOT NULL` | 所有者用户 ID（逻辑关联 `users.id`） |
| `conversation_id` | `BIGINT NOT NULL` | 所属会话 ID（逻辑关联 `conversations.id`） |
| `provider` | `VARCHAR(64) NOT NULL` | Provider 标识（如 `opensandbox`） |
| `external_sandbox_id` | `VARCHAR(256) NULL` | 远端沙箱 ID；`creating` 阶段为 `NULL`，进入 `active` 时非空 |
| `image` | `VARCHAR(256) NOT NULL` | 创建时使用的镜像名 |
| `workspace_root` | `VARCHAR(256) NOT NULL` | 固定 `/workspace` |
| `sandbox_status` | ENUM `sandbox_status` | `creating` / `active` / `destroyed` / `failed`（4 态收口） |
| `lease_owner` | `VARCHAR(128) NULL` | 创建期持有者标识（防止崩溃卡死在 `creating`） |
| `creating_expires_at` | `TIMESTAMPTZ NULL` | `creating` 阶段超时时间 |
| `expires_at` | `TIMESTAMPTZ NULL` | 沙箱空闲过期时间（`active` 阶段非空） |
| `last_used_at` | `TIMESTAMPTZ NULL` | 最近一次工具调用时间（用于单用户配额 LRU 淘汰） |
| `destroyed_at` | `TIMESTAMPTZ NULL` | 终态时间（`destroyed`/`failed` 非空） |
| `error_code` | `VARCHAR(100) NULL` | 失败时的稳定错误码（仅 `failed` 可非空） |

核心约束与索引：
- **单会话唯一占槽（Partial Unique Index）**：`UNIQUE (conversation_id) WHERE sandbox_status IN ('creating', 'active')`。保证多 Worker 并发下同一会话绝不会同时创建两个沙箱。
- **用户活跃查询与 LRU 索引**：`(user_id, sandbox_status, last_used_at ASC)`，用于配额统计与最久未用空闲沙箱淘汰。
- **过期与僵尸创建回收索引**：
  - `(expires_at, id) WHERE sandbox_status = 'active'`（到期回收）
  - `(creating_expires_at, id) WHERE sandbox_status = 'creating'`（僵尸创建清理）
- **状态形状 CheckConstraint**：约束 `creating` / `active` / `destroyed` / `failed` 四态列非空一致性（对齐 `turns.terminal_shape` 风格）。

### 4.5 生命周期、并发防重与配额策略（禁止事务跨外部 I/O）

1. **懒创建与防双创建协议**：
   - 阶段 1（短 DB 事务）：校验 `conversation` 属于 `user_id` 且处于 `normal`；查询该会话当前 `creating`/`active` 记录。
     - 若存在 `active` 且未过期：直接拿 `external_sandbox_id` 提交事务。
     - 若存在 `active` 但已过期：原子将其转为 `destroyed`（立即释放活跃槽），提交后异步尽力销毁远端容器，同时记录本次触发了 `sandbox_reset=True`。
     - 若存在 `creating` 且未超 `creating_expires_at`：退出事务，以有界短间隔退避轮询等待其变为 `active`（或失败/超时），绝不重复调远端创建。
     - 若无占槽记录：锁定 `users` 行校验 `max_active_sandboxes_per_user` 配额（见第 4 点），插入一条 `sandbox_status='creating'` 占槽记录并提交事务。
   - 阶段 2（事务外网络 I/O）：仅成功插入 `creating` 的调用方执行 `provider.create(spec)`（带明确超时）。
   - 阶段 3（短 DB 事务）：
     - 创建成功：将记录从 `creating` 更新为 `active`，写入 `external_sandbox_id`、`expires_at`、`last_used_at`。若在此期间会话已被软删除（记录已被标记为 `destroyed`），则提交后立即异步销毁刚创建的远端沙箱并返回会话不可用错误。
     - 创建失败/超时/取消：将记录标记为 `failed`（写入脱敏 `error_code`），取消场景清理后继续传播 `CancelledError`。
2. **远端失联与自动重建**：
   - 若 `provider.connect(external_sandbox_id)` 返回 `None`（例如 OpenSandbox Server 重启或远端提前回收），短事务将旧记录标记为 `destroyed`，自动重新走懒创建流程，并把 `sandbox_reset: true` 附带在本次工具返回中，提醒模型 `/workspace` 之前的文件已不存在。
3. **自动续期 TTL**：
   - 每次工具执行成功后（距上次续期超过 60s 节流阈值或剩余 TTL 不足一半时），在事务外调用 `provider.renew()` 并在短事务更新 `expires_at` 和 `last_used_at`。
4. **单用户活跃沙箱上限与 LRU 淘汰**：
   - 默认配额 `max_active_sandboxes_per_user`（建议默认 `3`，可配置 `1–20`）。
   - 达上限时，在用户其他会话中寻找满足以下全部条件的候选沙箱：**所属会话当前没有正在运行的 Turn（`conversations.agent_status != 'running'`）** 且 **`sandbox_status == 'active'`**，按 `last_used_at ASC` 选出最久未用者，原子将其标记为 `destroyed` 释放配额并在事务外异步销毁远端容器。
   - 若所有活跃沙箱对应的会话都在运行中（无法安全驱逐），返回稳定可恢复工具错误 `sandbox_quota_exceeded`，引导模型向用户说明当前并发沙箱已达上限。
5. **会话软删除联动**：
   - 在 `ConversationService.delete` 同一 DB 事务内，将关联的 `creating`/`active` 沙箱记录原子转为 `destroyed`（收集待销毁 `external_sandbox_id`）。
   - 事务提交后通过应用托管的后台任务立即发起一次最佳努力 `provider.destroy()`；极端网络失败或进程重启由 OpenSandbox Server 侧 TTL 兜底回收。
6. **后台定时回收循环（Reaper）**：
   - 在 `application_lifespan` 启动独立受管后台任务（对齐 `_periodic_lease_recovery` 风格），按配置间隔（如 30s）分批扫描：
     - `creating` 且 `creating_expires_at <= now` → 置为 `failed`（避免 Worker 崩溃导致会话永久无法创建沙箱）。
     - `active` 且 `expires_at <= now` → 置为 `destroyed` 并在事务外调用 `provider.destroy()` 销毁远端容器。
7. **Readiness 健康检查裁决**（架构师决定，可审阅调整）：
   - `/api/v1/health/ready` 仍只校验 PostgreSQL 与 Redis，**不强依赖 OpenSandbox Server**。原因：避免 OpenSandbox 临时重启或维护导致整个应用的登录、历史查询与纯文字对话全部 503 摘流；沙箱不可达时由沙箱工具返回可恢复错误 `sandbox_unavailable`。

### 4.6 6 个对齐 Claude Code 的 Native Tools

全部工具均配置 `extra="forbid"`，禁止模型传入保留上下文字段（`user_id`、`conversation_id`、`request_message_id`、`turn_id`），并全部经过现有 `ToolExecutor` 的脱敏与字节上限校验。所有工具（含执行器级错误）统一采用标准 JSON 信封：成功 `{"ok": true, "data": {...}, "meta"?: {"sandbox_reset": bool}}`，失败 `{"ok": false, "error": {"code": "...", "message": "...", "details"?: {...}}}`。

| Tool 名称 | `has_side_effects` | 核心入参（均为闭合 Pydantic Schema） | `data` 核心字段（另附 `meta.sandbox_reset`） |
| --- | --- | --- | --- |
| `bash` | `True` | `command: str`（非空，长度上限）、`cwd: str \| None = None`（相对 `/workspace` 或其子路径）、`timeout_seconds: int \| None = None`（受配置上限钳制） | `exit_code`, `stdout`, `stderr`, `truncated`, `duration_ms`, `cwd` |
| `read_file` | `False` | `path: str`、`offset: int = 1`（1-based 起始行）、`limit: int = 200`（受配置上限钳制） | `path`, `content`（带 `行号\|内容` 格式）, `start_line`, `end_line`, `total_lines`, `truncated` |
| `write_file` | `True` | `path: str`、`content: str`（受单次写入字节上限约束） | `path`, `bytes_written` |
| `edit_file` | `True` | `path: str`、`old_string: str`（非空）、`new_string: str`、`replace_all: bool = False` | `path`, `replacements` |
| `glob` | `False` | `pattern: str`（非空 glob 模式）、`path: str \| None = None`（起始目录，默认 `/workspace`） | `base_path`, `matches: list[FileMatch]`（含相对路径/大小/类型）, `total_matches`, `truncated` |
| `grep` | `False` | `pattern: str`（正则或字面量）、`path: str \| None = None`、`glob: str \| None = None`、`case_sensitive: bool = True`、`max_results: int = 50` | `matches: list[GrepMatch]`（`path`/`line_number`/`line`）, `total_matches`, `truncated` |

关键 ACI 防呆（Poka-Yoke）与实现约束：
- **路径护栏（`path_guard.py`）**：
  - 相对路径自动以 `/workspace` 为基准解析；绝对路径必须位于 `/workspace` 之下（含 `/workspace` 本身）。
  - 规范化 `..`、拒绝 NUL 字节与路径穿越 `/workspace` 之外的访问（返回可恢复错误 `path_outside_workspace`）。
  - 符号链接（symlink）逃逸防护：文件读写/切片/遍历在沙箱侧校验规范真实路径（`realpath`）不越界出 `/workspace`。
- **`bash` 退出码语义与防呆截断**：
  - 命令正常执行结束（无论 `exit_code == 0` 还是非零退出码如测试失败/脚本报错）均返回 `ok: true` 及对应 `exit_code`、`stdout`、`stderr`（对齐 `web_fetch` HTTP 404 返回 `ok: true` 的既有语义），交由模型自行排查修复。
  - 命令超过单次超时上限时，由沙箱层捕获并返回结构化 `ToolOutput`（`ok: false`, `error.code: "sandbox_command_timeout"`，`error.details` 附带已收集的截断后 `stdout`/`stderr`/`truncated`/`duration_ms`），避免直接抛 `TimeoutError` 丢失现场输出。
  - 以非交互式方式运行（关闭 stdin / `< /dev/null`、`TERM=dumb`、`CI=true` 等），避免交互式提示永久挂起。
  - `stdout` 与 `stderr` 各自按 `exec_max_output_bytes` 做**头尾保留截断**（保留头部上下文 + 尾部报错堆栈，中间标注省略字节数），确保不会因大输出触发 `ToolExecutor` 的 `tool_output_too_large` 而丢光报错信息。
- **`read_file` 与 `edit_file` 字节上限语义（架构师决定，可审阅调整）**：
  - `read_file`：`read_max_lines`（500）与 `read_max_bytes`（128 KiB）仅约束**单次返回的切片**而非整文件大小，确保 Agent 可用 `offset`/`limit` 分页检视更大的 CSV/日志/代码文件；检测 NUL 字节或非法 UTF-8 时返回 `binary_file_not_supported`（提示模型改用 `bash` 配合 Python/工具处理）。
  - `edit_file`：受 `write_max_bytes`（512 KiB）约束整文件读取与写回上限，保证所有 `write_file` 创建的文件都可被 `edit_file` 编辑；超过上限时返回 `file_too_large` 并提示改用 `bash` 脚本修改。
- **`edit_file` 面向模型自纠**：
  - `old_string == new_string` 返回 `edit_no_change`。
  - 未找到 `old_string` 返回 `edit_target_not_found`，提示模型先调用 `read_file` 核对原文。
  - `replace_all=False` 且匹配多于 1 处时返回 `edit_target_ambiguous`（附带匹配次数），提示提供更多上下文或设 `replace_all=true`。
- **`glob` / `grep` 防注入与输出保护**：
  - 所有参数通过结构化参数传递进入 `OpenSandboxProvider`（严禁 shell 字符串拼接），并对 `OpenSandboxProvider` 的命令构造器编写专项防注入单测。
  - `grep` 跳过二进制文件、对超长单行截断并受 `grep_max_results` 约束；`glob` 按稳定顺序返回并受 `glob_max_results` 约束。
- **`ToolExecutor` 输出脱敏策略保护代码完整性（架构师决定，可审阅调整）**：
  - 现有 [executor.py](file:///Users/robocanic/code/mera/backend/app/agent/tools/executor.py) 的通用脱敏正则会把普通源码中的 `password: str`、`token = ...`、`secret = ...` 改写为 `[REDACTED]`，从而破坏 `read_file` → `edit_file` 的精确匹配闭环。
  - 扩展 `ToolDefinition` 增加显式脱敏策略枚举 `output_redaction: ToolOutputRedaction = ToolOutputRedaction.STRICT`（默认 `STRICT`，100% 保持现有 Phase 1 / `web_fetch` 行为与测试不变）。
  - 6 个沙箱工具（基于 4.8 节“沙箱内零宿主机/应用密钥注入”前提）使用 `ToolOutputRedaction.SECRETS_ONLY`：仅脱敏高置信度凭据模式（如 `Bearer <token>`、`sk-...`），不对代码标识符（`password:`、`token =` 等）做误伤替换。

### 4.7 `ParallelToolBatch` 读写屏障

当前 [parallel.py](file:///Users/robocanic/code/mera/backend/app/agent/tools/parallel.py) 对同一条 assistant 消息内的全部 Tool Calls 无条件并发执行，仅按数组顺序提交结果。Phase 2.0 必须基于 [base.py](file:///Users/robocanic/code/mera/backend/app/agent/tools/base.py) 已有的 `ToolDefinition.has_side_effects` 引入**确定性读写屏障**：

- 同一批次内，连续的只读工具（`has_side_effects=False`，如 `web_fetch`、`read_file`、`glob`、`grep`）**继续完全并发执行**（100% 保持 Phase 1.2 并行测试行为）。
- 遇到任意有副作用工具（`has_side_effects=True`，如 `bash`、`write_file`、`edit_file`）时：
  - 它必须等待**数组下标在它之前的所有调用**执行完成后才开始执行；
  - **数组下标在它之后的所有调用**必须等待该有副作用调用执行完成后才开始执行。
- 提交顺序与 abort 语义与现有 `ParallelToolBatch` 保持完全一致。

这样可以保证 `[write_file("a.py"), bash("python3 a.py"), read_file("out.csv")]` 在同一轮中严格按 0 → 1 → 2 执行，而 `[read_file("a.py"), read_file("b.py"), glob("*.csv")]` 依然并发加速。

### 4.8 配置设计与安全边界

在 [config.py](file:///Users/robocanic/code/mera/backend/app/common/config.py) 新增顶层 `sandbox` 配置组（严格 `extra="forbid"`, `frozen=True`）：

```yaml
sandbox:
  enabled: false
  provider: opensandbox
  default_image: python:3.12-slim
  workspace_root: /workspace
  idle_ttl_seconds: 1800               # 空闲 TTL（默认 30 分钟，范围 60–86400）
  creating_timeout_seconds: 60         # 创建占槽超时（范围 5–300）
  reaper_interval_seconds: 30          # 后台回收周期（范围 5–600）
  max_active_sandboxes_per_user: 3     # 单用户并发活跃沙箱上限（范围 1–20）
  resources:
    cpu: "1"                           # 容器 CPU 限额
    memory: "1Gi"                      # 容器内存限额
  network:
    egress_mode: allow_public          # allow_public | deny_all | allowlist
    allowed_domains: []                # egress_mode == allowlist 时非空
  limits:
    exec_default_timeout_seconds: 30
    exec_max_timeout_seconds: 120
    exec_max_output_bytes: 65536       # stdout/stderr 单流截断上限
    read_max_lines: 500
    read_max_bytes: 131072
    write_max_bytes: 524288
    glob_max_results: 200
    grep_max_results: 100
  opensandbox:
    domain: localhost:8080
    protocol: http                     # http | https
    api_key: null                      # SecretStr | None
    request_timeout_seconds: 30
```

分环境强制安全校检（沿用 `Settings.validate_auth_environment` 模式）：
- **`staging` / `production`**：
  - 启用 `sandbox.enabled=true` 时，**禁止** `network.egress_mode == allow_public`（必须使用 `deny_all` 或 `allowlist` + 非空 `allowed_domains`）。
  - 强制要求非空 `opensandbox.api_key`（且不得包含 `replace`/`example`/`development` 占位词）。
- **密钥零泄漏原则**：
  - 创建沙箱时只传入最小无害环境变量（如 `HOME=/workspace`、`PYTHONUNBUFFERED=1`、`TERM=dumb`、`CI=true`）；**绝不**从宿主机 `os.environ` 或 `Settings` 透传任何凭据进入沙箱。
- **超时层级关系**：
  - `ToolDefinition.timeout_seconds` 必须大于等于 `sandbox.limits.exec_max_timeout_seconds + creating_timeout_seconds`（或为 `bash` 显式设置充裕的外部工具超时），避免首次冷启动创建沙箱时被 `ToolExecutor` 默认 60s 超时提前腰斩。

### 4.9 稳定错误码与传输契约边界

沿用 Phase 1.2 `web_fetch` 已冻结的可恢复错误契约（架构师决定，可审阅调整）：
- **所有工具与执行器错误统一使用 `ToolOutput` 信封**：成功为 `{"ok": true, "data": ..., "meta"?: {...}}`，失败为 `{"ok": false, "error": {"code": ..., "message": ..., "details"?: {...}}}`。沙箱业务与可恢复错误通过 `ToolOutput.failure(...)` 返回（由 `ToolExecutor` 正常封装为 `ToolExecutionResult(success=True)` 交回模型自纠）。
- **`ToolExecutionResult(success=False, error_code=...)` 与 SSE `agent.tool.failed` 严格保留给现有 5 个 `ToolExecutor` 级契约/兜底错误**（`tool_not_found`、`tool_invalid_arguments`、`tool_timeout`、`tool_output_too_large`、`tool_execution_failed`）。这样可以保持 Phase 1 的 `ToolExecutionMiddleware`、SSE 协议、`Message.metadata` 与前端 `errors/catalog.ts` 零破坏。
- 所有错误消息面向模型脱敏输出，不得包含内部 URL、Docker/K8s 报错或原始堆栈：
  - `sandbox_unavailable`：沙箱服务不可达或内部创建/连接故障
  - `sandbox_quota_exceeded`：单用户活跃沙箱均处于运行中，无法分配新沙箱
  - `sandbox_command_timeout`：命令超过单次执行超时上限（随结果附带截断后的已产出 `stdout`/`stderr`）
  - `path_outside_workspace`：访问路径越出 `/workspace`（含符号链接越界）
  - `file_not_found` / `not_a_file` / `not_a_directory`
  - `file_too_large` / `binary_file_not_supported`
  - `edit_target_not_found` / `edit_target_ambiguous` / `edit_no_change`
  - `invalid_pattern`：`glob` 或 `grep` 模式语法非法

---

## 5. 留待 Contracts / Spike 冻结的事项（Builder 输入）

在编写 `docs/plans/phase2.0/` 前，必须先完成一次短小的 **OpenSandbox SDK Spike** 并冻结以下内容到 `docs/contracts/phase2.0/`：
1. 锁定 `opensandbox` Python SDK 版本范围及真实异步 API 签名（`Sandbox.create`、`Sandbox.connect`、`commands.run`、`files.read_bytes` / `read_file`、`files.write_files`、`renew`、`kill`/`destroy`、`close`、`NetworkPolicy` 字段名与行为）。
2. 验证本地 `opensandbox-server`（Docker runtime）下 `NetworkPolicy`、`resource` 限制、`/workspace` 初始化及命令退出码/超时行为的真实表现，记录到 `adr-001-sandbox-abstraction.md`。
3. 冻结 `docs/contracts/phase2.0/database.md`、`tools-golden.json` 与 `config-golden.json`。

---

## 6. 完成定义（Definition of Done）

Phase 2.0 只有在满足以下全部条件后才能标记完成：

1. **抽象与实现解耦**：`backend/app/sandbox/contracts.py` 无任何 `opensandbox` 依赖；`OpenSandboxProvider` 是唯一接触 `opensandbox` SDK 的模块。
2. **默认开关兼容**：`sandbox.enabled=false` 时不注册 6 个沙箱工具、不启动沙箱回收循环，且全部 Phase 1 / 1.1 / 1.2 / `fix-phase1` 回归测试 100% 通过。
3. **6 个工具全覆盖测试**（使用 `FakeSandboxProvider`，无外网/Docker 依赖）：
   - `bash`、`read_file`、`write_file`、`edit_file`、`glob`、`grep` 的正常路径、边界截断、路径穿越/符号链接拦截与全部可恢复错误码均通过单元测试。
   - `bash` 命令注入防护（含含空格/引号/特殊字符的文件名与 `grep` 模式）通过测试。
4. **并发与多 Worker 生命周期验证**（使用真实 PostgreSQL）：
   - 同会话并发首次调用只触发 1 次 `provider.create()`，其余调用等待并复用同一 `external_sandbox_id`。
   - `ParallelToolBatch` 读写屏障证明：多个 `read_file`/`glob` 并发执行；`write_file` + `bash` 按 index 严格串行。
   - 远端失联与 TTL 过期后自动重建并向工具结果返回 `sandbox_reset=true`。
   - 单用户超出 `max_active_sandboxes_per_user` 时正确淘汰最久未用的空闲会话沙箱；所有会话均 `running` 时返回 `sandbox_quota_exceeded`。
   - 删除会话原子标记 `destroyed` 并在事务外异步销毁；定时回收循环正确清理过期 `active` 与僵尸 `creating` 记录。
5. **配置安全门禁**：`staging`/`production` 拒绝 `allow_public` 出网及占位 API Key 均有单测覆盖。
6. **真实 OpenSandbox 本地冒烟验证**：在本地 Docker + `opensandbox-server` 环境下完成端到端对话验证（Agent 写 Python 脚本生成文件、读取并修改、再执行验证，会话删除后容器被回收）。
7. **全仓质量门禁通过**：
   - `uv run ruff check backend`
   - `uv run mypy backend/app`
   - `uv run pytest`
   - `pnpm --dir frontend typecheck && pnpm --dir frontend test && pnpm --dir frontend build`
