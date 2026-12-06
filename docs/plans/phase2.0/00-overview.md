# Phase 2.0 计划总览：可执行代码的隔离环境（沙箱抽象与 OpenSandbox 落地）

> 状态：In Progress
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
| P01 | `01-foundation-config-contracts.md` | `SandboxSettings`、`SandboxProvider` Port、领域模型、`path_guard`、`opensandbox` 依赖、`FakeSandboxProvider` | Pending |
| P02 | `02-postgres-sandboxes.md` | `sandboxes` 表（无物理外键）、Alembic 迁移 `0006`、`Sandbox` ORM、`SandboxRecord`、`SandboxRepository`、真实 PG 约束测试 | Pending |
| P03 | `03-service-and-opensandbox.md` | `SandboxService`（防重创建/复连/续期/配额/LRU/回收）与 `OpenSandboxProvider` Adapter（防注入测试） | Pending |
| P04 | `04-tools-redaction-barrier.md` | `ToolOutputRedaction`、`ParallelToolBatch` 读写屏障、6 个对齐 Claude Code 的工具及全量单测 | Pending |
| P05 | `05-runtime-wiring-docs-e2e.md` | `main.py` 装配与定时回收、`ConversationService.delete` 联动、配置与文档、垂直接口/Agent 集成测试、全仓门禁验收 | Pending |

## 2. 统一质量门禁

```bash
uv run ruff check backend
uv run mypy backend/app
uv run pytest
pnpm --dir frontend typecheck
pnpm --dir frontend test
pnpm --dir frontend build
```

## 3. 交接记录

- 完成所有 Plan 与验收门禁后，在此回写每项命令的实际结果并更新 `docs/plans/overview.md`。
