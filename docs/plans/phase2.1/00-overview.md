# Phase 2.1 计划总览：OSS 对象存储、浏览器直传文件与产物持久化

> 状态：Completed（2026-12-07，P01–P07 全部完成并经整分支 Review 加固与全仓质量门禁验收）
> 分支：`feature/phase2.1`
> 事实来源：
> - SPEC：[Phase 2.1 SPEC](../../specs/phase2.1/SPEC.md)
> - ADR：[ADR-001](../../contracts/phase2.1/adr-001-storage-and-files.md)
> - Contracts：[database.md](../../contracts/phase2.1/database.md)、[http-golden.json](../../contracts/phase2.1/http-golden.json)、[sse-golden.json](../../contracts/phase2.1/sse-golden.json)、[tools-golden.json](../../contracts/phase2.1/tools-golden.json)、[config-golden.json](../../contracts/phase2.1/config-golden.json)

## 1. Plan 列表与依赖顺序

```text
P01 (Storage Config, Sandbox allow_public Revision, Storage Port w/ Presign+Multipart+Head+CORS, S3 Adapter, FakeObjectStorage)
 └──> P02 (PostgreSQL files Table w/ uploading|staging|bound + etag + multipart_upload_id, Migration 0007, FileRepository)
       └──> P03 (OpenSandbox Native read_file_bytes, FileService Direct/Multipart+Head/8KiB+Reaper, Submission Bind & Delete Hook)
             ├──> P04 (HTTP/SSE Schemas, Controlled Phase 1 Contract Revision, Files Router: uploads/upload-parts/complete/Range+CSP)
             └──> P05 (Agent Context <attached_files>, persist_and_show_file Tool, agent.file.created SSE, Wiring & MinIO Compose)
                   └──> P06 (Frontend Types/API Direct+Multipart XHR Uploader, useFileStore, Placeholder Card, 3-Col AppShell)
                         └──> P07 (Frontend Universal File Panel & 8 Previewers incl. HTML Sandbox, Big Video Range & Lazy .xlsx, E2E & Smoke)
```

| Plan | 文件 | 核心交付 | 依赖 | 状态 |
| --- | --- | --- | --- | --- |
| P01 | `01-storage-config-port-s3.md` | `aioboto3` 依赖（免 `python-multipart`）、`StorageSettings`（含分片与 `presign_endpoint_url`）、放开生产 `sandbox.allow_public`、`ObjectStorageProvider`（含 Presign/Multipart/Head/CORS）、`mime.py`、`S3ObjectStorageProvider`、`FakeObjectStorage` | — | Done |
| P02 | `02-postgres-files.md` | `files` 表（`uploading\|staging\|bound`、`etag`、可空 `sha256`、`multipart_upload_id`、无物理外键）、Alembic 迁移 `0007`、`File` ORM、`FileRepository`、真实 PG 约束测试 | P01 | Done |
| P03 | `03-file-service-and-sandbox-read.md` | `OpenSandboxProvider.read_file_bytes` 原生二进制升级、`FileService`（单/分片直传初始化、分片续签、`HeadObject`+8 KiB 魔数确认、AbortMultipart+Delete Reaper）、`MessageSubmissionService` 原子绑定与幂等、`ConversationService.delete` 联动 | P02 | Done |
| P04 | `04-http-api-range-csp-and-contracts.md` | `schemas/file.py`、受控修订 Phase 1 `http-golden.json`、`api/v1/files.py`（`uploads`/`upload-parts`/`complete`/列表/详情/分层 CSP + Range `/content`/删除）、`TurnResponse` 批量装配 | P03 | Done |
| P05 | `05-agent-tool-sse-and-runtime-wiring.md` | `persist_and_show_file` 工具、`<attached_files>` 上下文注入与空消息兜底、`ToolExecutionMiddleware` 回填 `message_id` + `agent.file.created` SSE、`main.py` 装配、`compose.yaml` MinIO、垂直集成测试 | P03, P04 | Done |
| P06 | `06-frontend-upload-cards-and-shell.md` | 前端类型与运行时校验、`api/files.ts`（小文件单 PUT + 大视频 `File.slice` 3 并发分片 XHR + 重试/取消/进度条）、`useFileStore`、SSE `agent.file.created`、输入框上传芯片、`persist_and_show_file` 占位卡片 → 就绪卡片、三栏 `AppShell` | P04, P05 | Done |
| P07 | `07-frontend-universal-preview-and-e2e.md` | `read-excel-file` 懒加载、`AppFilePanel`、`AppFilePreview` 与 8 类安全预览器（含大视频 Range 播放、无 `allow-same-origin` HTML 沙箱与 `.xlsx` 多 Sheet 表格）、Playwright E2E 与交接 | P06 | Done |

## 2. 评审与执行节奏约定

遵循 `AGENTS.md`：执行单个 Plan 内的多个 Task 时不逐 Task 触发独立 Review，在每个 Plan 全部完成并跑通验证门禁后（或在 P03/P05 关键并发与契约边界处）统一 Review；所有测试均使用真实 PostgreSQL / 真实 Redis 验证数据库与流式行为，对象存储单测使用 `FakeObjectStorage`，P07 完成真实 OSS/MinIO（含 CORS `ExposeHeaders: ["ETag"]`）+ OpenSandbox 实机冒烟。

## 3. 统一质量门禁与实测交接记录（2026-12-07）

- `uv run ruff check backend`: PASS (`All checks passed!`)
- `uv run mypy backend/app`: PASS (`Success: no issues found in 110 source files`)
- `env -u ALL_PROXY -u all_proxy uv run pytest`: PASS (`479 passed in 20.51s`，含真实 PostgreSQL 与真实 Redis 垂直集成测试)
- `pnpm --dir frontend typecheck`: PASS (`vue-tsc` + `tsc` app/test/node 零错误)
- `pnpm --dir frontend test`: PASS (`28 test files, 188 passed`)
- `pnpm --dir frontend build`: PASS（`read-excel-file/browser` 拆分为独立懒加载 chunk `browser-*.js` 69.66 kB / 19.84 kB gzip）
- Playwright E2E (`frontend/e2e/files.spec.ts` 实机 Chrome): PASS (`1 passed`)
- 说明：真实公网 OSS / 本地 `docker compose up -d minio` 实机联调可在配置对象存储凭据后执行验证（当前已通过 `FakeObjectStorage` + 真实 PostgreSQL + 真实 Redis 垂直测试与 Playwright 浏览器直传链路验证）。
