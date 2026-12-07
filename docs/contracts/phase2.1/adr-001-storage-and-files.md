# ADR-001：对象存储抽象、浏览器直传（含大视频分片）、统一 File 模型与安全预览技术决策

> 状态：Accepted（2026-12-07，v1.3 已完成 `aioboto3` Presigned PUT + Multipart + CORS、`opensandbox` 与 `read-excel-file` Spike 实测冻结）
> 日期：2026-12-07
> 关联规范：`docs/specs/phase2.1/SPEC.md`

## 1. 背景与决策问题

麦芽（Mera）Phase 2.1 需要补齐“浏览器零后端中转直传文件/大视频 ↔ 沙箱消费与加工 ↔ 持久化产物交付 ↔ 前端通用预览与管理”的完整闭环，同时满足以下工程约束：
1. **零后端大文件内存占用**：支持数百 MB 级大视频（默认上限 512 MiB，可配至 2 GiB）直接由浏览器传至 S3/OSS，绝不经 FastAPI 进程整包缓冲，浏览器侧同样用 `File.slice` 切片避免全量 `ArrayBuffer` 占爆内存。
2. **统一领域边界与跨云兼容**：单一 `files` 表统一管理用户输入文件（`kind=upload`）与 Agent 产物（`kind=artifact`），对象存储抽象无缝兼容阿里云 OSS（S3 兼容）、AWS S3、Cloudflare R2 与本地 MinIO。
3. **模型友好公网短 URL 与极简工具面**：从一开始面向公网可达 OSS URL，向模型提供简短、完整、无冗长签名的 URL，工具面精简为单个 `persist_and_show_file`。
4. **安全校验不因直传退化**：即便浏览器直传对象存储，后端必须在 `complete` 阶段通过 `HeadObject` 核验真实字节数（超限即删对象）并仅读前 8 KiB 做魔数 MIME 嗅探（拦截伪装 HTML/SVG），同时 Reaper 兜底回收超时分片与对象。

## 2. 决策摘要

### 决策 1：浏览器直传混合架构（小文件单 Presigned PUT + 大视频 Multipart Presigned PUT）

- 统一 3 段协议：`POST /api/v1/files/uploads`（初始化 `uploading` 占槽并按 `multipart_threshold_bytes=16 MiB` 分流）→ 浏览器 `XHR PUT` 直传 S3/OSS（支持精确进度条、3 并发分片、单片重试、长传按需调用 `POST /api/v1/files/{id}/upload-parts` 续签）→ `POST /api/v1/files/{id}/complete`（合并分片 + `HeadObject` 核验真实大小 + 仅读前 8 KiB 魔数嗅探 → 转为 `staging`）。
- **不签 `Content-Length`**：浏览器 `fetch`/`XHR` 禁止手动覆盖 `Content-Length` 头且跨代理易引发 `SignatureDoesNotMatch`，因此单 PUT 与分片 PUT 均不将 `Content-Length` 写入签名；恶意超限上传由 `complete` 的 `HeadObject` 权威核验拦截并立即调用 `delete_object`。
- **SigV4 `Host` 端点配置**：支持可选 `storage.presign_endpoint_url`（默认 `null` 直接复用 `endpoint_url`——公网 OSS 只需配一次；本地 Docker 容器内网与宿主机域名不同时可单独覆写），避免签完 URL 再替换域名破坏 SigV4 签名。
- **必需桶 CORS 策略**：S3/OSS 桶必须允许前端 Origin 执行 `PUT` / `GET` / `HEAD`、允许 `Content-Type` 请求头并 **`ExposeHeaders: ["ETag"]`**（否则跨源 JS 读不到分片 `ETag`，无法完成 `CompleteMultipartUpload`）。开发环境 `ensure_bucket` 自动下发 CORS。
- **移除 `python-multipart`**：不再经 FastAPI 接收 `multipart/form-data` 文件上传，后端依赖更精简。
- **被拒绝方案**：FastAPI 流式中转（数百 MB 视频高并发占内存与带宽）；Presigned POST（Cloudflare R2 不支持且无法做大视频 Multipart 分片）；STS 临时凭证 + 云厂商前端 SDK（强绑定单云且增大前端包体积）。

### 决策 2：统一 `files` 表三段绑定态（`uploading` → `staging` → `bound`）与 `etag` / 可空 `sha256`

- 新增 `uploading` 状态及 `multipart_upload_id`、`uploading_expires_at` 列，使未完成直传（包括大视频分片）与未发送 `staging` 均受单用户配额管控，并由后台 Reaper 自动执行 `AbortMultipartUpload` + `DeleteObject`（杜绝对象存储隐性孤儿分片计费）。
- 浏览器直传文件以 S3 权威 `etag` 作为完整性标签，`sha256` 为 `NULL`（避免为算哈希把 500 MiB 视频整包读入 FastAPI 或浏览器内存）；沙箱产物 `persist_and_show_file` 同时写入 `etag` 与 `sha256`。

### 决策 3：厂商无关 `ObjectStorageProvider` Port + `S3ObjectStorageProvider`（封装 `aioboto3`）

- `backend/app/storage/s3.py` 是仓库唯一允许导入 `aioboto3` / `botocore` 的模块；`pyproject.toml` 在 `[[tool.mypy.overrides]]` 为 `aioboto3.*` 与 `botocore.*` 配置 `ignore_missing_imports = true`。
- 显式配置 `botocore.config.Config(signature_version="s3v4", s3={"addressing_style": "path" | "virtual"}, request_checksum_calculation="when_required", response_checksum_validation="when_required")`，规避 `botocore>=1.36` 默认 CRC32 校验头触发阿里云 OSS / MinIO 报错。

### 决策 4：公网短 URL + 放开 `allow_public` + 单个 `persist_and_show_file` + `agent.file.created` SSE

- 对象 Key 采用高熵随机段 `{key_prefix}/{yyyy}/{mm}/{secrets.token_hex(16)}/{safe_filename}`，拼接 `storage.public_base_url` 生成完整短 URL；放开 `staging`/`production` 沙箱 `egress_mode = allow_public`；Agent 工具面精简为单个 `persist_and_show_file`。
- 升级 `OpenSandboxProvider.read_file_bytes` 使用原生 `client.files.read_bytes(resolved_path, offset=0, limit=max_bytes + 1)`；`ToolExecutionMiddleware` 有序提交工具消息后回填 `files.message_id` 并发出 `agent.file.created` SSE；对 Phase 1 黄金契约执行受控增量修订。

### 决策 5：按 MIME 分层 CSP + 无 `allow-same-origin` 沙箱 HTML + `read-excel-file/browser` 懒加载 `.xlsx`

- `/api/v1/files/{id}/content` 统一流式转发（支持 HTTP `Range` 播放大视频）并按 MIME 分层下发 CSP；`.html` 预览严格 `<iframe sandbox="allow-scripts" referrerpolicy="no-referrer" :srcdoc>`；`.xlsx` 动态 `import("read-excel-file/browser")` 懒加载；历史 `.xls` 走通用下载兜底卡片。

## 3. Spike 实测记录与锁定结论（2026-12-07）

| 编号 | 验证项 | 实测锁定结论 |
| --- | --- | --- |
| S1 | Python S3 SDK 依赖 | 在隔离 Python 3.12 环境验证 `aioboto3==15.5.0`（`aiobotocore==2.25.1`、`botocore==1.40.61`）；`pyproject.toml` 仅新增 `aioboto3>=15,<16`（无需 `python-multipart`）。 |
| S2 | Presigned PUT / Multipart / CORS / 校验配置 | 实测 `generate_presigned_url('put_object')`（330 chars）、`generate_presigned_url('upload_part')`（342 chars）以及 `create_multipart_upload`、`complete_multipart_upload`、`abort_multipart_upload`、`head_object`、`put_bucket_cors` 均可用；`botocore.config.Config(..., request_checksum_calculation="when_required", response_checksum_validation="when_required")` 合法通过。 |
| S3 | OpenSandbox 原生二进制读取签名 | 实测 `Filesystem.read_bytes(self, path: str, *, range_header: str \| None = None, offset: int \| None = None, limit: int \| None = None) -> bytes`，可在 `realpath` 校验后以 `offset=0, limit=max_bytes + 1` 安全读取二进制产物。 |
| S4 | 前端 `.xlsx` 解析库选型 | 锁定 `read-excel-file@9.3.24`（unpacked 2.7 MB，依赖 `fflate`+`saxen`），经 `await import("read-excel-file/browser")` 懒加载，默认导出 `readXlsxFile(input: ArrayBuffer \| Blob): Promise<Sheet[]>`，其中 `Sheet = { sheet: string; data: (string \| number \| boolean \| Date \| null)[][] }`，自带严格 TypeScript 声明且零 Node polyfill。 |
