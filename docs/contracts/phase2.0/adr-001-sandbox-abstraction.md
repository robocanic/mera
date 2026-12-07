# ADR-001：沙箱抽象边界、OpenSandbox 适配与并发生命周期决策

> 状态：Accepted（2026-12-06，已完成 OpenSandbox 1.3.0 SDK Spike 实测冻结）
> 日期：2026-12-06
> 关联规范：`docs/specs/phase2.0/SPEC.md`

## 1. 背景与决策问题

麦芽（Mera）Phase 2.0 需要为 Agent 提供隔离的代码与命令执行能力，同时满足以下工程约束：
1. **可替换性**：前期仅落地 OpenSandbox（支持本地 Docker runtime 与生产 Kubernetes runtime），后续需要能以极低成本新增 E2B 等云端沙箱适配器，不改动 Agent Tool 或业务 Service。
2. **多 Worker 一致性**：继承 `fix-phase1` F10 的多 Worker 架构，不允许进程内内存缓存成为唯一状态来源，也不允许在 PostgreSQL 事务内执行外部网络 I/O。
3. **无物理外键与严格类型**：遵守全仓无物理外键规则、`mypy --strict` 与 `extra="forbid"` 数据边界。
4. **可测性**：常规单元测试与 PostgreSQL 集成测试不得依赖真实 Docker daemon 或外部云服务。

## 2. 决策摘要

### 决策 1：定义厂商无关 `SandboxProvider` Protocol（Port），`opensandbox` SDK 严格隔离在 Adapter 内

- `backend/app/sandbox/contracts.py` 定义纯应用侧异步 `SandboxProvider` Protocol（包含 `create`/`connect`/`renew`/`destroy`/`aclose` 生命周期原语，以及 `exec_command`/`read_file_bytes`/`write_file_bytes`/`read_text_slice`/`glob_files`/`grep_files` 工作区原语）、不可变 Pydantic 模型及稳定 `SandboxError` 层级；不预埋 Phase 2.0 未使用的 `list_entries`。
- 将 `read_text_slice`、`glob_files`、`grep_files` 放在 Port 层使 `SandboxService` 完全不依赖容器内 shell/Python 实现，并让 `FakeSandboxProvider` 可在纯内存中确定性测试全部 6 个工具。
- `backend/app/sandbox/opensandbox.py` 是仓库中唯一允许导入 `opensandbox` 包的模块；第三方缺失类型与 SDK 异常必须在 Adapter 边界收窄并映射为稳定领域错误。`OpenSandboxProvider` 要求配置的沙箱镜像内置 `python3`（默认 `python:3.12-slim` 已满足），以便在容器内参数化安全执行切片读取、检索与 symlink 真实路径校验。
- 测试层通过 `FakeSandboxProvider` 注入 `SandboxService`（遵循“测试辅助留在 `backend/tests/`、生产源码不埋测试分支”红线），并为 `OpenSandboxProvider` 的命令构造逻辑编写专项防注入单测。

**被拒绝方案**：
- 直接在 Tool Handler 中调用 `opensandbox.Sandbox`：耦合具体供应商，无法无 Docker 单元测试，且多 Worker 状态与配额逻辑会散落在 6 个工具里。
- 引入 `deepagents` 的 `OpenSandboxBackend`：绕过麦芽自研 `ToolRegistry`/`ToolExecutor` 与严格错误脱敏体系，黑盒化核心 Harness 能力。

### 决策 2：使用 PostgreSQL `sandboxes` 表管理会话级绑定与租约，禁止事务跨外部 I/O

- 采用 `1 Conversation ↔ 最多 1 个活跃 Sandbox`（由 partial unique index `WHERE sandbox_status IN ('creating', 'active')` 在数据库层兜底）。
- 生命周期收口为 **4 态（`creating` / `active` / `destroyed` / `failed`）** 并遵循 **三段式无长事务协议**：
  1. 短 DB 事务占槽（`creating`）或读取已有 `active` 句柄；
  2. 事务外执行 `SandboxProvider` 网络 I/O（`create`/`connect`/`exec`/`destroy`）；
  3. 短 DB 事务回写状态（`active`/`destroyed`/`failed`）。
- 崩溃与回收兜底：
  - `creating` 状态带 `creating_expires_at` 租约，Worker 崩溃后由 Reaper 回收并置为 `failed`。
  - 到期、LRU 淘汰与会话删除均在短事务内直接置为 `destroyed` 立即释放槽位，并在事务外最佳努力调用 `provider.destroy()`；极端网络失败或进程重启由 OpenSandbox Server 侧 TTL 兜底回收。

**被拒绝方案**：
- 仅用 Redis 记录 `conversation_id → external_sandbox_id`：无法与会话软删除组成原子事务，Redis 淘汰/重启会丢失孤儿沙箱追踪，难以严格执行单用户活跃配额与防双创建。
- 多会话共享同一个用户级沙箱：与多会话并发 `max_active_loops_per_user`、Phase 2.1 会话级产物归属、Phase 4 Skills 干净工作区和 Phase 5 会话级权限边界全面冲突。

### 决策 3：6 个对齐 Claude Code 的 Native Tool + `ParallelToolBatch` 读写屏障 + 细粒度输出脱敏与错误契约

- 暴露 `bash`、`read_file`、`write_file`、`edit_file`、`glob`、`grep` 6 个 `ToolDefinition`，复用现有 `ToolRegistry`、`ToolExecutor` 与 `ToolExecutionMiddleware`。
- 激活 `ToolDefinition.has_side_effects`：
  - `read_file`、`glob`、`grep` 标记 `has_side_effects=False`，可与 `web_fetch` 及同类只读工具并发执行。
  - `bash`、`write_file`、`edit_file` 标记 `has_side_effects=True`，在 `ParallelToolBatch` 内触发数组顺序读写屏障，确保同一 assistant 消息内 `write_file` → `bash` 等有序依赖不会发生竞态。
- 所有工具（含执行器错误与 6 个沙箱工具、`web_fetch`）统一采用 `ToolOutput` 闭合信封：成功 `{"ok": true, "data": ..., "meta"?: {...}}`（沙箱工具携带 `meta.sandbox_reset`），失败 `{"ok": false, "error": {"code": ..., "message": ..., "details"?: {...}}}`；`bash` 正常退出但非零 `exit_code` 返回 `ok=true`，不改动现有 SSE `agent.tool.failed` 与前端错误目录契约。
- 为 `ToolDefinition` 新增 `output_redaction: ToolOutputRedaction = STRICT`；6 个沙箱工具使用 `SECRETS_ONLY`（仅脱敏 `Bearer ...` 与 `sk-...` 等高置信度凭据，避免 `password: str`、`token = ...` 被误替换为 `[REDACTED]` 导致 `read_file` → `edit_file` 失败）。
- `read_file` 的 `read_max_bytes`（128 KiB）只限制单次返回切片，支持分页读取大文件；`edit_file` 受 `write_max_bytes`（512 KiB）约束，保证可写文件均可编辑。

### 决策 4：分环境出网策略与零密钥透传

- `development` / `local` / `test` 默认 `egress_mode=allow_public`（依赖 OpenSandbox 隔离私网/回环/云元数据地址），支持按需装包。
- `staging` / `production` 在 `Settings` 校验期强制禁止 `allow_public`，要求显式 `deny_all` 或 `allowlist`（非空 `allowed_domains`）及非占位 `opensandbox.api_key`。
- 沙箱创建期只注入白名单基础环境变量（如 `HOME=/workspace`、`PYTHONUNBUFFERED=1`、`TERM=dumb`、`CI=true`），严禁透传宿主机或应用 `Settings` 中的任何凭据。

### 决策 5：应用关闭不销毁活跃远端沙箱，Readiness 不强依赖 OpenSandbox

- `SandboxProvider.aclose()` 仅关闭本进程 HTTP/SDK 连接池，不销毁活跃远端沙箱，保证多 Worker 滚动部署期间其他 Worker 可通过 `Sandbox.connect()` 无缝接管。
- `/api/v1/health/ready` 维持只检查 PostgreSQL 与 Redis，避免沙箱后端抖动导致登录与纯对话流量整体摘除。

## 3. Spike 实测记录与锁定结论（2026-12-06）

在隔离环境使用 `uv run --no-project --python 3.12 --with opensandbox` 验证 `opensandbox==1.3.0`：

| 编号 | 验证项 | 实测锁定结论 |
| --- | --- | --- |
| S1 | 依赖与类型 | `opensandbox==1.3.0` 附带 `py.typed`；核心依赖 `httpx<1,>=0.27`、`pydantic<3,>=2.4.2`、`httpcore<2,>=1.0`、`httpx-sse`、`attrs`、`opentelemetry-api`、`python-dateutil`，与 `pyproject.toml` 无冲突；`pyproject.toml` 锁定范围 `opensandbox>=1.3,<2`。 |
| S2 | 创建/复连/销毁/关闭 | `Sandbox.create(image, timeout=timedelta(...), ready_timeout=timedelta(...), env=..., metadata=..., resource=..., network_policy=..., connection_config=...)`；`Sandbox.connect(sandbox_id, connection_config=..., connect_timeout=...)`；`Sandbox.close()` 仅关闭本地非共享 transport（不销毁远端）；`Sandbox.destroy()` 先 `kill()` 再 `close()`；`SandboxManager.create(connection_config=...)` 提供 `kill_sandbox(sandbox_id)` 与 `renew_sandbox(sandbox_id, timeout)`，无需先 `connect()` 即可按 ID 销毁或续期。 |
| S3 | 命令执行与退出码 | 实机验证 `opensandbox/execd:v1.1.0` 要求 `Commands.run` 的 `command` 为非空 `str`；因此 `OpenSandboxProvider` 对 `bash` 传入 `exec </dev/null\n<cmd>`，对内置 `python3 -c` 辅助脚本通过 `RunCommandOpts(envs={"MERA_HELPER_PAYLOAD": json_payload})` 传递全部用户参数（零 shell 拼接，彻底免疫注入且兼容 `execd:v1.1.0`）。创建镜像时显式传入 POSIX 保活 `entrypoint` 防止基础 `python:3.12-slim` 立即退出。 |
| S4 | 文件系统与安全路径 | `write_file_bytes` 先经容器内 helper 完成 `realpath` 防 symlink 逃逸与父目录创建，再通过原生 `client.files.write_files([WriteEntry(...)])` 写入字节（无 `MAX_ARG_STRLEN` 大小限制）；`read_file_bytes` / `read_text_slice` / `glob_files` / `grep_files` 经 `MERA_HELPER_PAYLOAD` 参数化 helper 在容器内校验 `realpath` 归属 `/workspace` 后执行。已在真实 Docker 沙箱实测拦截 `ln -s /etc /workspace/escape_etc` 逃逸。 |
| S5 | 出网策略与资源配额 | `NetworkPolicy(default_action="allow" \| "deny", egress=[NetworkRule(action="allow" \| "deny", target=...)])`（snake_case 字段名，同时支持 alias）；`resource={"cpu": ..., "memory": ...}`。开发模式 `allow_public` 不传受限 `network_policy`（沿用 OpenSandbox 默认公网策略）；`deny_all` 传 `NetworkPolicy(default_action="deny", egress=[])`；`allowlist` 传 `NetworkPolicy(default_action="deny", egress=[NetworkRule(action="allow", target=d) for d in allowed_domains])`。 |
| S6 | TTL 续期与异常映射 | `Sandbox.renew(timedelta(seconds=ttl))` 与 `SandboxManager.renew_sandbox(sandbox_id, timedelta(seconds=ttl))` 返回 `SandboxRenewResponse(expires_at: datetime)`。`SandboxApiException(status_code=404)` 或 `SandboxUnhealthyException` 映射为远端失联（触发自动重建）；`SandboxTimeoutException` / `SandboxReadyTimeoutException` 映射为超时；`SandboxConnectionException` / `SandboxRateLimitException` / 其他 `SandboxException` 映射为脱敏 `sandbox_unavailable`。 |
| S7 | 共享连接池 | `OpenSandboxProvider` 拥有单个共享 `httpx.AsyncHTTPTransport` 注入 `ConnectionConfig`；每次操作结束后调用 `sandbox.close()` 释放非共享句柄，`OpenSandboxProvider.aclose()` 统一关闭共享 transport，不销毁活跃远端沙箱。 |
