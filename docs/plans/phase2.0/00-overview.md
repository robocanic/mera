# Phase 2.0 计划总览：可执行代码的隔离环境（沙箱抽象与 OpenSandbox 落地）

> 状态：Completed（2026-12-06，P01–P05、全仓自动化门禁与本地 Docker OpenSandbox 实机冒烟均已验收通过）
> 分支：`feature/phase2.0`
> 事实来源：
> - SPEC：[Phase 2.0 SPEC](../../specs/phase2.0/SPEC.md)
> - ADR：[ADR-001](../../contracts/phase2.0/adr-001-sandbox-abstraction.md)
> - Contracts：[database.md](../../contracts/phase2.0/database.md)、[tools-golden.json](../../contracts/phase2.0/tools-golden.json)、[config-golden.json](../../contracts/phase2.0/config-golden.json)

## 1. Plan 列表与依赖顺序

```text
P01 (Config, Port Contracts, Path Guard, FakeSandboxProvider)
 ├──> P02 (PostgreSQL sandboxes Table, Migration, SandboxRepository)
 │     └──> P03 (SandboxService + OpenSandboxProvider Adapter)
 │           ├──> P04 (ToolOutputRedaction, ParallelToolBatch Barrier, 6 Native Tools)
 │           │     └──> P05 (Runtime Wiring, Lifespan Reaper, Delete Hook, Docs, Verification)
```

| Plan | 文件 | 核心交付 | 状态 |
| --- | --- | --- | --- |
| P01 | `01-foundation-config-contracts.md` | `SandboxSettings`、`SandboxProvider` Port、领域模型、`path_guard`、`opensandbox` 依赖、`FakeSandboxProvider` | Completed |
| P02 | `02-postgres-sandboxes.md` | `sandboxes` 表（无物理外键）、Alembic 迁移 `0006`、`Sandbox` ORM、`SandboxRecord`、`SandboxRepository`、真实 PG 约束测试 | Completed |
| P03 | `03-service-and-opensandbox.md` | `SandboxService`（防重创建/复连/续期/配额/LRU/回收）与 `OpenSandboxProvider` Adapter（防注入测试） | Completed |
| P04 | `04-tools-redaction-barrier.md` | `ToolOutputRedaction`、`ParallelToolBatch` 读写屏障、6 个对齐 Claude Code 的工具及全量单测 | Completed |
| P05 | `05-runtime-wiring-docs-e2e.md` | `main.py` 装配与定时回收、`ConversationService.delete` 联动、配置与文档、垂直接口/Agent 集成测试、全仓门禁验收 | Completed |

## 2. 统一质量门禁

```bash
uv run ruff check backend
uv run mypy backend/app
uv run pytest
pnpm --dir frontend typecheck
pnpm --dir frontend test
pnpm --dir frontend build
```

## 3. 交接记录（2026-12-06）

实际运行命令与结果：
- `uv run ruff check backend`：PASS（All checks passed）
- `uv run mypy backend/app`：PASS（Success: no issues found in 99 source files）
- `env -u ALL_PROXY -u all_proxy uv run pytest`：PASS（414 passed in 14.21s；含真实 PostgreSQL 迁移/约束/并发测试、真实 Redis + PG 垂直集成测试；注：宿主机存在 `ALL_PROXY=socks5://...` 时需取消该环境变量或安装 `socksio`）
- `pnpm --dir frontend typecheck`：PASS
- `pnpm --dir frontend test`：PASS（24 test files, 168 passed）
- `pnpm --dir frontend build`：PASS（built in 499ms）
- 架构核查：`opensandbox` SDK 仅在 `backend/app/sandbox/opensandbox.py` 中导入；全库零物理外键。
- 真实 OpenSandbox 本地 Docker 冒烟（DoD #6）：PASS（通过 `docker compose up -d opensandbox` 启动阿里云镜像 `sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/server:latest` + `ops/opensandbox/sandbox.local.toml`，实测 `OpenSandboxProvider` 完成 `create` → `connect` → `write_file_bytes` → `exec_command` → `read_text_slice` → `glob_files` → `grep_files` → symlink `/etc` 逃逸拦截 → `renew` → `destroy` → 销毁后 `connect() == None`）。
