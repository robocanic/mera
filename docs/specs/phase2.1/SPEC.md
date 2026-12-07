# 麦芽（Mera） Phase 2.1：OSS 对象存储、浏览器直传文件与产物持久化工程规范

> 状态：Completed（2026-12-07，v1.3 P01–P07 全部实施完成，全仓自动化门禁、Playwright E2E 与整分支 Review 修复全部通过）
> 规范版本：1.3
> 适用阶段：Phase 2.1 — 对象存储接入、浏览器直传（含大视频分片）、沙箱文件持久化与通用文件/产物展示预览
> 分支：`feature/phase2.1`
> 实施前置：Phase 1 / 1.1 / 1.2 / `fix-phase1`（F0–F10）/ Phase 2.0 已完成基线
> 仓库路线图：`docs/plans/overview.md`

## 1. 文档目的

本文档定义麦芽（Mera）Phase 2.1 的产品意图、范围边界、架构方案选择、统一文件（`File`）数据模型、对象存储抽象、浏览器直传（含大视频分片上传）与沙箱持久化机制、HTTP/SSE/Tool 契约、安全预览约束与完成定义。

Phase 2.1 解决 Phase 2.0 隔离沙箱环境易失的问题，并补齐“浏览器零后端中转直传大文件/视频 ↔ Agent 沙箱加工 ↔ 永久产物交付”的完整数据闭环，为后续阶段打下统一底座：
- **Phase 3**：多模态理解与生图/生视频任务可直接消费本阶段上传的大视频与产物的完整公网短 URL，并将异步生成的图片/视频统一落库为持久化文件（`kind=artifact`）。
- **Phase 4**：Skills SOP 执行期间的输入模板与标准交付件复用同一套文件与产物机制。
- **Phase 9**：同一会话内的 SubAgent 共享当前会话的文件与产物视图。

本文档不是可执行 Plan。正式实现前必须同步完成并冻结：
1. `docs/contracts/phase2.1/adr-001-storage-and-files.md` 中的 `aioboto3`（Presigned PUT + Multipart + CORS）与前端 `.xlsx` 解析库 Spike 实测结论。
2. `docs/contracts/phase2.1/` 中的数据库 Schema、HTTP/SSE/Tool/配置 golden fixtures。
3. `docs/plans/phase2.1/00-overview.md` 与按依赖拆解的可执行 Plans。

---

## 2. 目标、闭环与范围

### 2.1 统一领域术语约定

为兼顾底层统一管理与上层业务语义清晰，本阶段采用 **统一资源 `File`（`files` 表 / `/api/v1/files`）+ `kind` 业务区分**：
- **`kind = "upload"`（用户上传文件 / 附件）**：用户通过对话输入框经浏览器直传 S3/OSS 并绑定到用户消息的输入文件（含数百 MB 级大视频）。
- **`kind = "artifact"`（Agent 产物）**：Agent 在隔离沙箱中生成并经 `persist_and_show_file` 显式持久化并展示给用户的交付文件。

### 2.2 目标闭环

```text
[路径 A：浏览器直传 S3/OSS（小文件单 PUT / 大视频 Multipart 分片）]
用户在草稿态或已有会话的输入框选择/拖拽/粘贴文件（如 300 MiB 视频或 CSV）
  → 前端调用 POST /api/v1/files/uploads 提交 { filename, size_bytes, content_type }
  → 后端校验配额与大小上限（默认 512 MiB），写入 files（kind=upload, binding_status=uploading），
    按 multipart_threshold_bytes（默认 16 MiB）自动分流：
      - ≤ 16 MiB：签发单次 Presigned PUT URL
      - > 16 MiB：调用 CreateMultipartUpload 并签发分片 UploadPart Presigned PUT URLs（默认 8 MiB/片）
  → 浏览器使用 File.slice 零全量内存直传 S3/OSS（并发分片 + 单片重试 + 实时百分比进度条；长上传可刷新分片签名）
  → 上传完毕后前端调用 POST /api/v1/files/{id}/complete（分片模式附带 parts/ETag 列表）
  → 后端完成 CompleteMultipartUpload（分片模式），仅做 HeadObject 核验真实字节数 + 读前 8 KiB 魔数嗅探真实 MIME
    （FastAPI 零大文件内存占用；若恶意绕过前端导致超限立即删对象并拒收），原子转为 binding_status=staging
  → 用户点击发送（支持文字+附件，或纯附件无文字），POST /api/v1/conversations 携带 file_ids
  → 后端同事务原子将 staging 文件绑定为 bound，构建 LLM 上下文时附带结构化元信息与完整公网短 URL

[路径 B：沙箱产物持久化并展示]
Agent 在隔离沙箱 /workspace 生成文档、代码、表格、图表、HTML 页面或图片
  → Agent 调用 persist_and_show_file(path, filename?)
  → 前端依托该 tool_call_id 在消息流中即时渲染占位文件卡片（saving 态）
  → SandboxService 通过原生文件读取接口校验 realpath 并读取字节（支持大二进制文件）
  → FileService 写入 S3/OSS 并持久化元数据（kind=artifact），生成完整公网短 URL，经 SSE 实时推送 agent.file.created
  → 前端同一张占位卡片按 tool_call_id 原地平滑转为可点击的就绪文件卡片

[路径 C：前端通用展示、侧边栏预览与管理]
用户消息气泡与 Agent 轮次内联展示同一套通用文件卡片（右侧预览栏默认收起，保持宽敞对话区）
  → 点击任意文件卡片（或顶栏「文件与产物」按钮），展开右侧可折叠侧边栏直接展示文件预览（支持切回会话列表或宽屏弹窗放大）
  → 按 MIME 自动分发安全预览（图片、音视频 HTTP Range 流式播放、Markdown、代码/文本/JSON、CSV/TSV、.xlsx 表格、PDF、.html 沙箱 iframe、通用下载兜底）
  → 支持单文件下载、单文件删除与上传中取消（自动 AbortMultipartUpload）；会话删除联动清理；后台 Reaper 回收过期 uploading/staging 与待删对象
```

### 2.3 包含范围

- **对象存储抽象层（Port / Adapter）**：在 `backend/app/storage/` 定义厂商无关的 `ObjectStorageProvider` 协议与稳定异常体系；实现基于 `aioboto3` 的 `S3ObjectStorageProvider`（支持 `put_object`、Presigned PUT、`CreateMultipartUpload` / Presigned `UploadPart` / `CompleteMultipartUpload` / `AbortMultipartUpload`、`HeadObject`、`Range` 首 8 KiB 读取、流式读取、`DeleteObject`、开发模式 `ensure_bucket` 自动建桶+公读策略+CORS 配置；无需 `python-multipart`）；测试层使用内存 `FakeObjectStorage`。
- **本地对象存储与公网 OSS 双兼容**：默认面向公网可达 S3/OSS 端点（如阿里云 OSS / AWS S3 / R2 / 公网 MinIO），同时在 `compose.yaml` 提供 `minio` 服务供本地无外部依赖开发与冒烟。
- **统一 `files` 数据模型与仓储**：新增 `files` 表（严格遵守无物理外键规范），统一管理用户上传文件（`kind=upload`）与 Agent 持久化产物（`kind=artifact`），支持 `uploading` → `staging` → `bound` 三段绑定状态、`normal` / `deleted` 软删状态、`multipart_upload_id`、`etag`、可空 `sha256`（`artifact` 非空，浏览器直传可空）及 `object_deleted_at`。
- **应用服务与生命周期**：实现 `FileService` 与后台定时回收任务（Reaper，接入 `application_lifespan`），自动回收超时未完成的 `uploading`（调用 `AbortMultipartUpload` + `DeleteObject`）、过期 `staging` 与待删 OSS 对象；在 `ConversationService.delete` 软删除会话时原子联动标记关联文件待清理。
- **浏览器直传与消息提交 API**：
  - `POST /api/v1/files/uploads`（初始化单直传或分片直传会话）
  - `POST /api/v1/files/{id}/upload-parts`（大视频长时上传期间按需续签/获取指定分片 Presigned URL）
  - `POST /api/v1/files/{id}/complete`（完成合并 + `HeadObject` 真实大小校验 + 8 KiB 魔数 MIME 嗅探 → `staging`）
  - `GET /api/v1/conversations/{id}/files`、`GET /api/v1/files/{id}`、`GET /api/v1/files/{id}/content`（支持 `inline`/`attachment` 与 HTTP `Range`）、`DELETE /api/v1/files/{id}`（含取消在途上传并 `AbortMultipartUpload`）。
  - 扩展 `POST /api/v1/conversations` 支持可选 `file_ids`（支持纯附件发送与幂等重放一致性校验）。
  - 扩展 `GET /api/v1/bootstrap` 向前端透出存储开关、单文件上限与分片参数。
- **沙箱文件直读升级与 1 个 Agent 工具**：
  - 升级 `OpenSandboxProvider.read_file_bytes`：保留容器内 `realpath` 防逃逸校验后，改用原生 `client.files.read_bytes` 读取二进制字节。
  - 新增 **`persist_and_show_file`** 工具，通过现有 `ToolRegistry` / `ToolExecutor` / `ParallelToolBatch` 注册与执行，并补充对应系统提示词。
  - 上下文构建时向模型注入用户消息附件的结构化元信息与完整公网短 URL。
- **增量 SSE 事件**：在 `AgentEventType` 新增向后兼容的 `agent.file.created` 事件，在 `ToolExecutionMiddleware` 有序提交阶段发出。
- **Phase 2.0 沙箱出网策略受控修订**：放开 `staging`/`production` 环境下 `sandbox.network.egress_mode = allow_public` 配置校验（保留 `deny_all`/`allowlist` 选项、非空 `allowed_domains` 校验及非占位 `opensandbox.api_key` 校验）。
- **前端直传、占位卡片、三栏预览侧边栏与全量通用预览**：
  - 前端直传客户端支持小文件单 PUT 与大视频并发分片（`File.slice` + 3 并发 + 单片重试 + 精确进度条 + 随时取消）。
  - `AppAgentLoop` 依托 `persist_and_show_file` 的 `tool_call_id` 渲染「流式占位 → 原地就绪」文件卡片。
  - `AppShell` 升级为桌面三栏可折叠布局（右侧默认收起，点击文件卡片展开预览，移动端右侧收口为 `ElDrawer`）。
  - 通用 `AppFileCard` 与 `AppFilePreview`（含宽屏弹窗放大）按 MIME 安全预览 8 类内容 + 二进制兜底。

### 2.4 非目标（Non-Goals）

- **不做跨浏览器刷新持久化断点续传（如 IndexedDB/tus 协议）**：单次页面会话内支持大视频分片并发上传、单片失败重试与超时续签 URL，刷新页面后未完成上传由后台 Reaper 自动 `AbortMultipartUpload` 回收。
- **不做专用 `download_file` / `list_files` 工具**：模型通过上下文中完整的公网短 URL 直接在 `bash` 内按需下载，保持工具集极简（仅新增 `persist_and_show_file`）。
- **不做文件在线编辑与版本树**：每次 `persist_and_show_file` 生成独立记录，不覆盖旧记录。
- **不做跨会话个人网盘或跨用户公开分享页**：本期文件列表与管理严格归属会话及当前登录用户。
- **不做直接将图片/视频编码为多模态 Vision Block 发给对话模型**：留待 Phase 3。
- **不做 `.docx` / `.pptx` / 旧版二进制 `.xls` 原生富排版渲染**：走通用文件信息卡片 + 一键下载。

### 2.5 反目标（Anti-Goals）

以下情况即使功能“跑通”也视为失败：
- 将用户上传的大文件（尤其是数百 MB 视频）整包读入 FastAPI 应用进程内存或浏览器全量 JS `ArrayBuffer`。
- 在持有 PostgreSQL 事务期间发起任何 S3/OSS 或 OpenSandbox 网络 I/O。
- 未清理取消或超时的 S3 Multipart Upload（导致对象存储后台静默累积孤儿分片费用）。
- 浏览器在同源上下文直接执行不可信 HTML/SVG 脚本导致 XSS 或泄露 Cookie / CSRF Token。
- 跨租户（不同 `user_id`）续签、确认、绑定、读取、预览、下载或删除他人的 `uploading` / `staging` / `bound` 文件。
- `storage.enabled=false` 时导致任何现有 Phase 1 / 1.1 / 1.2 / `fix-phase1` / Phase 2.0 业务行为异常或回归测试失败。

---

## 3. 架构方案对比（Approaches）

针对文件上传与存储整体架构，评审了以下方案：

| 方案 | 做法 | 优点 | 权衡与选择结论 |
| --- | --- | --- | --- |
| **方案 A（已选）：统一 `files` 模型 + 浏览器直传混合架构（单 Presigned PUT + 大视频 Multipart Presigned PUT）+ `HeadObject`/8 KiB 确认** | 小文件（≤16 MiB）单次 Presigned PUT 直传，大文件/视频（>16 MiB，默认上限 512 MiB）自动切换 S3 Multipart 并发分片直传；`complete` 仅做 `HeadObject` 验真实大小与读前 8 KiB 做魔数嗅探；Reaper 自动回收超时分片与对象 | FastAPI 零大文件内存与带宽占用；100% 兼容 AWS S3、MinIO、阿里云 OSS（S3 兼容）、Cloudflare R2；原生支撑数百 MB 大视频进度条与单片重试；免除 `python-multipart` 依赖 | 需在对象存储桶配置 CORS（允许 `PUT` 并 `ExposeHeaders: ["ETag"]`），上传增加 `uploading` 占槽状态 |
| **方案 B：FastAPI 后端流式中转上传** | 浏览器 `multipart/form-data` 发给 FastAPI 再转发 S3 | 无需配 OSS CORS | 大视频（数百 MB）高并发上传占用应用内存、连接与带宽，无法满足大视频直传诉求 |
| **方案 C：S3 Presigned POST（`content-length-range`）** | 表单直传在网关层拦大小 | 网关层原生拒收超限小文件 | Cloudflare R2 不支持 Presigned POST，且不支持大视频 Multipart 分片上传 |
| **方案 D：STS 临时凭证 + 前端云厂商 SDK** | 后端签临时 AK/SK，前端引 `ali-oss` / `aws-sdk` | 自带云厂商分片能力 | 强绑定特定云厂商、前端包体大、权限面放宽到前缀级 |

**最终选择：方案 A（单 Presigned PUT + 大视频 Multipart Presigned PUT 混合直传），统一资源命名为 `File`（`files` 表 / `/api/v1/files`），Agent 工具精简为单个 `persist_and_show_file`，并放开生产/预发环境沙箱 `allow_public` 出网。**

---

## 4. 核心架构与边界设计

### 4.1 分层与依赖方向

严格遵循 `AGENTS.md` 依赖方向：`Router / Agent Tool → Service → Repository / Port → Adapter`。

```text
backend/app/
  storage/
    __init__.py
    contracts.py          # ObjectStorageProvider Protocol、Multipart/Head/Presign 模型、StorageError、高熵 Key/URL 构造
    s3.py                 # S3ObjectStorageProvider（唯一允许 import aioboto3 / botocore 的模块）
    mime.py               # 魔数嗅探 + 扩展名规范化 + 文件名清洗 + 分层 CSP 纯函数
  db/
    models/
      file.py             # File ORM（files 表，无物理外键）
    repositories/
      files.py            # FileRepository（uploading 创建、staging 确认、原子绑定、会话查询、软删与 Reaper 扫描）
  services/
    files.py              # FileService（初始化直传/分片、续签分片、HeadObject+8KiB 确认、沙箱持久化、流式代理、删除/Abort 与 Reaper）
  api/v1/
    files.py              # uploads/upload-parts/complete、会话列表、详情、安全内容代理（含 Range）、删除路由
  schemas/
    file.py               # FileKind、UploadInitRequest/Response、UploadCompleteRequest、FileSummary/Response/ListResponse
  agent/tools/
    files.py              # persist_and_show_file（仅依赖 FileService）

frontend/src/
  api/
    files.ts              # initUpload、presignParts、completeUpload、uploadDirectToS3（单 PUT + 并发分片 XHR + 重试/取消）、列表、删除、运行时校验
  stores/
    files.ts              # 会话文件列表、筛选态、右侧侧边栏展开态、当前预览项与 SSE 联动
  components/
    AppFileCard.vue       # 统一文件卡片（支持 saving 占位态 / ready 就绪态 / failed 失败态）
    AppFilePanel.vue      # 右侧可折叠「文件与产物」侧边栏（列表视图 + 内嵌预览视图）
    AppFilePreview.vue    # 通用预览器外壳（按 MIME 分发 + 宽屏弹窗 + 下载/新页/复制）
    preview/
      ImagePreview.vue        # 图片缩放预览（含 SVG via <img>）
      MediaPreview.vue        # 音频/视频原生播放器（支持大视频 HTTP Range 拖拽）
      MarkdownPreview.vue     # DOMPurify 渲染 + 源码切换
      CodeTextPreview.vue     # 文本/代码/JSON 预览（含截断保护与复制）
      TablePreview.vue        # CSV/TSV 与 Excel (.xlsx) 多 Sheet 表格预览（懒加载 xlsx chunk）
      HtmlSandboxPreview.vue  # 严格无 allow-same-origin 沙箱 iframe 渲染 + 源码切换
      PdfPreview.vue          # PDF 原生嵌入预览 + 新标签打开
      BinaryFallbackCard.vue  # 任意二进制通用下载兜底卡片
```

边界约束：
- `backend/app/storage/s3.py` 是仓库唯一允许导入 `aioboto3` / `botocore` 的模块；缺失类型与第三方异常全部在 Adapter 边界收窄并转换为 `StorageError`。
- `backend/app/agent/tools/files.py` 只依赖 `FileService`，不得直接访问 `ObjectStorageProvider`、SQLAlchemy 或 `SandboxProvider`。
- 前端预览重库（`read-excel-file/browser`）必须通过动态 `import()` 懒加载，不得增大首屏对话页初始 bundle。

### 4.2 `ObjectStorageProvider` 抽象（Port）、CORS 与公网短 URL 约定

`ObjectStorageProvider` 暴露最小、厂商无关的异步原语：

- **直传与分片原语**：
  - `presign_put_object(key: str, *, content_type: str, expires_in: int) -> PresignedPutTarget`：使用 `presign_endpoint_url`（未配置时复用 `endpoint_url`）签发单次 `PUT` URL（**不签 `Content-Length`**，避免浏览器 `fetch`/`XHR` 触发 `SignatureDoesNotMatch`）。
  - `create_multipart_upload(key: str, *, content_type: str) -> str`：初始化 S3 Multipart Upload，返回 `upload_id`。
  - `presign_upload_part(key: str, *, upload_id: str, part_number: int, expires_in: int) -> str`：签发单个分片的 `UploadPart` PUT URL。
  - `complete_multipart_upload(key: str, *, upload_id: str, parts: Sequence[CompletedUploadPart]) -> ObjectHead`：合并分片并返回对象元信息。
  - `abort_multipart_upload(key: str, *, upload_id: str) -> None`：幂等中止分片上传（`NoSuchUpload` 视为成功）。
- **校验、写入、流式读与运维原语**：
  - `head_object(key: str) -> ObjectHead | None`：返回权威 `size_bytes`、`etag`、`content_type`（不存在返回 `None`）。
  - `read_object_head(key: str, *, max_bytes: int = 8_192) -> bytes`：仅通过 `Range: bytes=0-{max_bytes-1}` 读取前 8 KiB（0 字节文件直接返回 `b""`）用于魔数 MIME 嗅探。
  - `put_object(key: str, data: bytes, *, content_type: str) -> ObjectHead`：后端直接上传（服务 `persist_and_show_file` 沙箱产物）。
  - `open_object_stream(key: str, *, byte_range: tuple[int, int] | None = None) -> ObjectStream`：返回分块异步流供 FastAPI `StreamingResponse` 低内存代理与 HTTP `Range` 视频拖拽播放。
  - `delete_object(key: str) -> None`：幂等删除对象（远端已不存在视为成功）。
  - `ensure_bucket(*, public_read: bool = False, cors_allowed_origins: Sequence[str] = ()) -> None`：仅用于本地/开发模式自动建桶、配置只读策略与桶 CORS 规则（生产配置禁止开启）。
  - `aclose() -> None`：释放本地连接资源。

对象 Key、公网短 URL 与桶 CORS 约定：
- **对象 Key**：`{key_prefix}/{yyyy}/{mm}/{random_32hex}/{safe_filename}`（`secrets.token_hex(16)` 防枚举，不暴露 `user_id`/`conversation_id`）。
- **完整公网短 URL**：`{storage.public_base_url.rstrip('/')}/{object_key}`（例如 `https://cdn.example.com/files/2026/12/7f9c.../demo.mp4`）。模型在上下文、沙箱公网 `bash` 下载与未来 Phase 3 多模态任务提交中直接使用该短 URL；前端所有预览与权限管理走同源鉴权代理 `/api/v1/files/{id}/content`。
- **必需桶 CORS 策略**（阿里云 OSS / AWS S3 / R2 / MinIO 通用）：
  - `AllowedOrigins`：应用前端 Origin（如 `https://mera.example.com` 或本地 `http://localhost:5173` / `http://127.0.0.1:8000`）
  - `AllowedMethods`：`["PUT", "GET", "HEAD"]`
  - `AllowedHeaders`：`["Content-Type"]`
  - **`ExposeHeaders`：`["ETag"]`**（关键！浏览器 Multipart 上传必须读取响应头 `ETag` 才能组装 `CompleteMultipartUpload`）

### 4.3 数据库模型（`files` 表，无物理外键）

严格遵守全仓无物理外键规范，继承 `AuditMixin`（`status` / `created_at` / `updated_at`）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `BIGINT IDENTITY PK` | 主键 |
| `user_id` | `BIGINT NOT NULL` | 所有者用户 ID（逻辑关联 `users.id`） |
| `conversation_id` | `BIGINT NULL` | 所属会话 ID（`uploading`/`staging` 为 `NULL`，`bound` 非空） |
| `turn_id` | `BIGINT NULL` | 来源轮次 ID（`uploading`/`staging` 为 `NULL`，`bound` 非空） |
| `message_id` | `BIGINT NULL` | 来源消息 ID（`upload` 绑定态为 `user_message.id`；`artifact` 在工具消息提交时回填） |
| `tool_call_id` | `VARCHAR(128) NULL` | 仅 `artifact` 非空，指向产生该产物的 `persist_and_show_file` 调用 ID |
| `kind` | ENUM `file_kind` | `upload`（用户上传）/ `artifact`（Agent 产物） |
| `binding_status` | ENUM `file_binding_status` | `uploading`（直传占槽中）/ `staging`（已落盘待发）/ `bound`（已绑定消息与轮次） |
| `status` | ENUM `record_status` | 继承 `AuditMixin`：`normal` / `deleted` |
| `filename` | `VARCHAR(255) NOT NULL` | 清洗后的展示文件名（允许中文，禁止控制字符与路径分隔符） |
| `source_path` | `VARCHAR(1024) NULL` | 仅 `artifact` 可非空，记录沙箱 `/workspace` 内相对路径 |
| `mime_type` | `VARCHAR(255) NOT NULL` | 规范化 MIME（`uploading` 为初始推断值，`complete` 经前 8 KiB 魔数嗅探更新为权威值） |
| `size_bytes` | `BIGINT NOT NULL` | 精确字节数（`uploading` 为声明值，`complete` 更新为 S3 `HeadObject` 权威值，`>= 0`） |
| `etag` | `VARCHAR(128) NULL` | 对象存储返回的 ETag（`uploading` 为 `NULL`，`staging`/`bound` 非空） |
| `sha256` | `CHAR(64) NULL` | 小写十六进制 SHA-256（`artifact` 非空；浏览器直传 `upload` 为 `NULL`，由 `etag` 承担完整性校验，避免全量读入后端/前端内存） |
| `multipart_upload_id` | `VARCHAR(256) NULL` | 仅 `uploading` 分片模式下非空；`complete` 或取消后清空，供续签与 Reaper `AbortMultipartUpload` 使用 |
| `storage_provider` | `VARCHAR(64) NOT NULL` | 对象存储 Provider 标识（如 `s3`） |
| `storage_bucket` | `VARCHAR(128) NOT NULL` | 对象存储桶名 |
| `object_key` | `VARCHAR(512) NOT NULL` | 对象 Key（全局唯一） |
| `public_url` | `VARCHAR(1024) NOT NULL` | 创建时生成的完整公网短 URL |
| `uploading_expires_at` | `TIMESTAMPTZ NULL` | 仅 `uploading` 且 `normal` 非空；进入 `staging` 后清空 |
| `staging_expires_at` | `TIMESTAMPTZ NULL` | 仅 `staging` 且 `normal` 非空；进入 `bound` 后清空 |
| `object_deleted_at` | `TIMESTAMPTZ NULL` | 对象存储物理对象（及分片会话）确认清理完成时间（供 Reaper 幂等重试） |
| `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL` | 继承 `AuditMixin` |

核心约束与索引：
- **唯一索引**：`UNIQUE (object_key)`。
- **CheckConstraints**：
  - `ck_files_size_non_negative`：`size_bytes >= 0`
  - `ck_files_sha256_format`：`sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'`
  - `ck_files_binding_shape`：
    - `binding_status = 'uploading'`：`kind = 'upload' AND conversation_id IS NULL AND turn_id IS NULL AND message_id IS NULL AND tool_call_id IS NULL AND source_path IS NULL AND etag IS NULL AND staging_expires_at IS NULL AND (status = 'deleted' OR uploading_expires_at IS NOT NULL)`
    - `binding_status = 'staging'`：`kind = 'upload' AND conversation_id IS NULL AND turn_id IS NULL AND message_id IS NULL AND tool_call_id IS NULL AND source_path IS NULL AND multipart_upload_id IS NULL AND uploading_expires_at IS NULL AND etag IS NOT NULL AND (status = 'deleted' OR staging_expires_at IS NOT NULL)`
    - `binding_status = 'bound'`：`conversation_id IS NOT NULL AND turn_id IS NOT NULL AND multipart_upload_id IS NULL AND uploading_expires_at IS NULL AND staging_expires_at IS NULL AND etag IS NOT NULL AND ((kind = 'upload' AND message_id IS NOT NULL AND tool_call_id IS NULL AND source_path IS NULL) OR (kind = 'artifact' AND tool_call_id IS NOT NULL AND sha256 IS NOT NULL))`
- **业务与回收索引**：
  - `(user_id, conversation_id, id DESC) WHERE status = 'normal' AND binding_status = 'bound'`
  - `(conversation_id, turn_id, id ASC) WHERE status = 'normal' AND binding_status = 'bound'`
  - `(message_id, id ASC) WHERE kind = 'upload' AND binding_status = 'bound'`（覆盖 `client_message_id` 幂等全集比对）
  - `(user_id, binding_status, id ASC) WHERE status = 'normal' AND binding_status IN ('uploading', 'staging')`（单用户未发送/在途占槽配额统计）
  - `(uploading_expires_at ASC, id ASC) WHERE status = 'normal' AND binding_status = 'uploading'`（Reaper 回收超时未完成直传/分片）
  - `(staging_expires_at ASC, id ASC) WHERE status = 'normal' AND binding_status = 'staging'`（Reaper 回收过期未发送附件）
  - `(updated_at ASC, id ASC) WHERE status = 'deleted' AND object_deleted_at IS NULL`（Reaper 兜底执行 `AbortMultipartUpload` + `DeleteObject`）

### 4.4 浏览器直传、消息提交绑定、幂等与回收协议（禁止事务跨外部 I/O）

1. **阶段 A：初始化直传会话（`POST /api/v1/files/uploads`）**：
   - 请求体：`{ filename: str, size_bytes: int, content_type: str | None = None }`。
   - 校验：`storage.enabled=true`、`0 <= size_bytes <= max_upload_bytes`（超限返回 `413 file_too_large`）、单用户活跃 `uploading + staging` 总数不超过 `max_staging_per_user`（超限返回 `429 file_quota_exceeded`）。
   - 自动分流：
     - **单文件直传（`size_bytes <= multipart_threshold_bytes`）**：生成高熵 `object_key`，短 DB 事务插入 `uploading` 行，事务外签发 `PresignedPutTarget`，返回 `mode="single"`, `upload_url`, `headers`（含 `Content-Type`）, `expires_at`。
     - **大文件/视频分片直传（`size_bytes > multipart_threshold_bytes`）**：计算 `part_size`（默认 `multipart_part_size_bytes = 8 MiB`，若 `ceil(size_bytes / part_size) > 10_000` 自动上调至 `ceil(size_bytes / 10_000)` 并向上对齐到 MiB）；事务外调用 `storage.create_multipart_upload(...)` 获得 `upload_id`；短 DB 事务锁定 `users` 行复核配额并插入 `uploading` 行（写入 `multipart_upload_id`）；若 DB 事务失败，事务外最佳努力调用 `abort_multipart_upload`；事务外批量签发首批分片 URL（默认最多 100 片，覆盖 ≤800 MiB 单批全签；更大文件由前端按需调 `upload-parts` 获取后续批次），返回 `mode="multipart"`, `part_size`, `part_count`, `parts: [{ part_number, upload_url }]`, `expires_at`。

2. **阶段 B：大视频长传分片 URL 续签（`POST /api/v1/files/{file_id}/upload-parts`）**：
   - 请求体：`{ part_numbers: list[int] }`（每次最多 100 个，校验均在 `1..part_count` 范围内）。
   - 短只读事务校验该 `file_id` 属于 `user_id`、`status='normal'`、`binding_status='uploading'`、`multipart_upload_id IS NOT NULL` 且未超 `uploading_expires_at`；事务外签发新一批 `UploadPart` Presigned URL 返回。

3. **阶段 C：直传完成确认（`POST /api/v1/files/{file_id}/complete`）**：
   - 请求体：`{ parts: list[{ part_number: int, etag: str }] | None = None }`。
   - 短只读事务校验归属、状态为 `uploading` 且未过期（若已为 `staging`，幂等直接返回该 `FileResponse`！）。
   - 事务外对象存储校验（**零全量文件内存**）：
     - 若为分片模式：校验 `parts` 编号连续覆盖 `1..part_count` 且 ETag 非空，调用 `storage.complete_multipart_upload(object_key, upload_id, parts)`；
     - 调用 `storage.head_object(object_key)` 获取权威 `actual_size` 与 `etag`（不存在返回 `400 file_upload_incomplete`）；
     - **防绕过硬拦截**：若 `actual_size > max_upload_bytes`（例如恶意客户端绕过前端限制），立即调用 `storage.delete_object(object_key)`、短事务置为 `deleted` + `object_deleted_at=now`，返回 `413 file_too_large`；
     - 仅调用 `storage.read_object_head(object_key, max_bytes=8_192)` 读取前 8 KiB，执行 `detect_mime_type` 规范化真实 MIME（阻断伪装 HTML/SVG）。
   - 短 DB 事务将记录原子更新为 `binding_status='staging'`、`size_bytes=actual_size`、`etag`、`mime_type`、`multipart_upload_id=NULL`、`uploading_expires_at=NULL`、`staging_expires_at=now + staging_ttl_seconds`；若期间已被并发删除则事务外 `delete_object` 并返回 `404 file_not_found`。

4. **消息提交原子绑定（`POST /api/v1/conversations`）**：
   - 与前版一致：请求体可选 `file_ids: tuple[EntityId, ...] = ()`（仅允许 `binding_status='staging'` 且未过期的本人 `upload` 文件；未完成 `uploading` 状态的 ID 会被拒绝）；支持纯附件无文字提交（自动标题 `附件：<首文件名>`）；同事务原子绑定为 `bound`；`client_message_id` 幂等重放比对原始绑定全集（含后续软删行）。

5. **删除、取消上传与后台回收（Reaper）**（架构师决定，可审阅调整）：
   - **单文件删除 / 取消上传（`DELETE /api/v1/files/{file_id}`）**：
     - `uploading` 或 `staging` 文件：随时可删（取消上传或移除待发芯片）；
     - `bound` 文件：按 `users` → `conversations` → `files` 锁序校验所属会话非 `running`（运行中返回 `409 conversation_busy`）；
     - 短事务置 `status='deleted'`；事务提交后由受管后台任务执行：若 `multipart_upload_id` 非空则先 `abort_multipart_upload`，再 `delete_object`，全部成功后短事务写入 `object_deleted_at=now`。
   - **会话软删除联动**：`ConversationService.delete` 同事务软删关联文件并异步调度清理。
   - **Reaper 受管定时任务**：每 `reaper_interval_seconds` 分批执行三类回收：
     1. 过期 `uploading`（`uploading_expires_at <= now`）→ 短事务置 `deleted`；
     2. 过期 `staging`（`staging_expires_at <= now`）→ 短事务置 `deleted`；
     3. 待删对象（`status='deleted' AND object_deleted_at IS NULL`）→ 事务外先 `abort_multipart_upload`（若 `multipart_upload_id` 非空）再 `delete_object`，成功后短事务回写 `object_deleted_at=now`（零孤儿对象与零孤儿分片泄漏）。

### 4.5 沙箱升级、上下文注入与 `persist_and_show_file` 工具

- **`OpenSandboxProvider.read_file_bytes` 升级**：保留容器内 `realpath` + `getsize <= max_bytes` helper 校验后，改用原生 `client.files.read_bytes(resolved_path, offset=0, limit=max_bytes + 1)` 直读原始字节。
- **用户上传文件注入模型上下文**：PG `messages.content` 保持原文不变；`AgentRunner` 构建上下文时批量查询窗口内 `normal` `upload` 文件，为 `HumanMessage` 追加 `<attached_files>` 元信息块（`file_id | filename | mime_type | size_bytes | url`）；若纯附件消息的附件全部被用户删除，注入 `[用户已删除原始附件]` 避免空消息触发 Provider 400。
- **单个新增工具 `persist_and_show_file`**（`has_side_effects=True`，`output_redaction=SECRETS_ONLY`，入参 `path`、`filename?`）：
  - 仅在 `storage.enabled=true` 且 `sandbox.enabled=true` 时注册；
  - 服务端通过 `RESERVED_CONTEXT_FIELDS` 安全注入 `tool_call_id`；`ToolExecutionResult` 携带 `created_file_ids`，由 `ToolExecutionMiddleware` 在持久化 `tool` 消息后回填 `message_id` 并发出 `InternalFileCreated` → `AgentRunner` 推送 SSE `agent.file.created`。
  - 系统提示词明确告知模型：仅对最终交付展示给用户的文件调用 `persist_and_show_file`；需要处理用户上传文件（含视频/表格/图片）或历史产物时，可直接在 `bash` 中按上下文里的公网 URL 下载到 `/workspace`。

### 4.6 HTTP API 与 SSE 协议扩展

全部遵循 `ApiModel`（`extra="forbid"`, `EntityId` 字符串）、`ErrorEnvelopeRoute`、同源 Cookie 鉴权与写操作 CSRF 保护：

1. **Bootstrap 配置与 Phase 1 黄金契约受控修订（架构师决定，可审阅调整）**：
   - `AuthenticatedBootstrapResponse.config` 新增：`storage_enabled: bool`、`max_upload_bytes: int`、`max_attachments_per_message: int`、`multipart_threshold_bytes: int`、`multipart_part_size_bytes: int`。
   - 单一严格线协议：上述字段以及 `TurnUserMessageResponse.attachments`（`[]`）、`TurnResponse.artifacts`（`[]`）始终稳定输出；同步对 `docs/contracts/phase1/http-golden.json` 执行受控增量修订。
   - 当 `storage.enabled=false` 时：所有 `/api/v1/files/*`、`/api/v1/conversations/{id}/files` 及非空 `file_ids` 提交统一返回 `503 storage_disabled`；`GET /turns` 与 `AgentRunner` 上下文完全跳过 `files` 表查询。
2. **文件直传、CRUD 与流式代理端点**：
   - `POST /api/v1/files/uploads`（`201 Created`，JSON）：初始化单直传或分片直传会话，返回 `FileUploadInitResponse`。
   - `POST /api/v1/files/{file_id}/upload-parts`（`200 OK`，JSON）：为在途分片上传续签/签发指定分片 URL，返回 `FileUploadPartsResponse`。
   - `POST /api/v1/files/{file_id}/complete`（`200 OK`，JSON）：完成确认、合并分片与安全核验，返回 `FileResponse`。
   - `GET /api/v1/conversations/{conversation_id}/files`（`200 OK`，`kind=all|upload|artifact`、`cursor`、`limit`）：游标分页 `FileListResponse`。
   - `GET /api/v1/files/{file_id}`（`200 OK`）：返回 `FileResponse`（跨用户 `404`）。
   - `GET /api/v1/files/{file_id}/content`（`200 OK` / `206 Partial Content` / `416`）：
     - 严格校验 `user_id` 归属（允许访问本人 `staging` 或 `bound` 的 `normal` 文件；`uploading` 未完成返回 `404`）。
     - 统一响应头：`X-Content-Type-Options: nosniff`、`Cache-Control: private, no-store`、`Accept-Ranges: bytes`、RFC 5987 `Content-Disposition`。
     - 按 MIME 分层 CSP（不可信类型 `default-src 'none'; sandbox`；安全媒体与 PDF `default-src 'none'; object-src 'self'; media-src 'self'; img-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'self'`）。
     - 支持 HTTP `Range` 分段流式转发（大视频播放与拖拽零全量内存缓冲）。
   - `DELETE /api/v1/files/{file_id}`（`204 No Content`，支持取消 `uploading`、移除 `staging` 或删除非运行会话的 `bound` 文件）。
3. **Turn 响应与 SSE 增量事件**：
   - `TurnUserMessageResponse.attachments: tuple[FileSummary, ...] = ()`、`TurnResponse.artifacts: tuple[FileSummary, ...] = ()`。
   - `FileSummary` / `FileResponse` 字段：`id`、`conversation_id`、`turn_id`、`message_id`、`tool_call_id`、`kind`、`filename`、`source_path`、`mime_type`、`size_bytes`、`etag`、`sha256`（`str | None`）、`url`、`content_url`、`created_at`。
   - SSE 新增 `AgentEventType.FILE_CREATED = "agent.file.created"`，载荷 `FileCreatedData(tool_call_id: str | None, file: FileSummary)`。

### 4.7 配置设计、安全门禁与本地 MinIO 编排

在 [config.py](file:///Users/robocanic/code/mera/backend/app/common/config.py) 新增顶层 `storage` 配置组（`extra="forbid"`, `frozen=True`）：

```yaml
storage:
  enabled: false
  provider: s3
  endpoint_url: http://127.0.0.1:9000              # 后端访问 S3/OSS API 端点（如 https://oss-cn-hangzhou.aliyuncs.com）
  presign_endpoint_url: null                       # 浏览器直传签名端点；null 时直接复用 endpoint_url（公网 OSS 无需重复配置）
  public_base_url: http://localhost:9000/mera-files # 模型/沙箱公网短 URL 前缀（生产如 https://cdn.example.com）
  bucket: mera-files
  region: us-east-1
  access_key_id: minioadmin                        # SecretStr
  secret_access_key: minioadmin                    # SecretStr
  force_path_style: true                           # MinIO 为 true，云 OSS/S3 可配 false
  key_prefix: files
  auto_create_bucket: true                         # 仅非生产允许 true
  auto_public_read_policy: true                    # 仅非生产开发 MinIO 允许 true
  cors_allowed_origins:                            # 仅开发模式 ensure_bucket 自动下发 CORS 时使用
    - http://localhost:5173
    - http://127.0.0.1:8000
  max_upload_bytes: 536870912                      # 单次浏览器直传上限 512 MiB（范围 1 KiB–2 GiB，支持大视频）
  multipart_threshold_bytes: 16777216              # 超过 16 MiB 自动切换分片直传（范围 5 MiB–100 MiB）
  multipart_part_size_bytes: 8388608               # 单片大小 8 MiB（范围 5 MiB–64 MiB，满足 S3 最低 5 MiB 约束）
  max_persist_bytes: 52428800                      # 单次沙箱持久化上限 50 MiB（范围 1 KiB–200 MiB）
  max_attachments_per_message: 10                  # 单条消息最多附件数（1–20）
  max_files_per_conversation: 200                  # 单会话最多有效文件/产物数（1–1000）
  max_staging_per_user: 50                         # 单用户活跃 uploading+staging 上限（1–200）
  presign_ttl_seconds: 900                         # 单个直传签名 URL 有效期 15 分钟（60–3600）
  upload_ttl_seconds: 3600                         # 未完成 uploading 占槽过期时间 1 小时（300–86400）
  staging_ttl_seconds: 86400                       # 未发送 staging 保留 24 小时（300–604800）
  reaper_interval_seconds: 60                      # 回收周期（5–600）
  request_timeout_seconds: 30                      # 单次 S3/OSS 控制面请求超时（1–300）
```

分环境安全校检：
- **`storage.enabled=true` 且处于 `staging` / `production`**：
  - `endpoint_url`、`public_base_url` 以及非空的 `presign_endpoint_url` 均必须为 `https://`。
  - 禁止默认/占位凭据（`minioadmin`、`replace`、`example`、`development`）。
  - 禁止 `auto_create_bucket=true` 与 `auto_public_read_policy=true`。
- **受控修订 Phase 2.0 `sandbox` 出网校验**：
  - 移除 `staging`/`production` 禁止 `sandbox.network.egress_mode = allow_public` 的限制，保留 `allowlist` 非空校验与非占位 `opensandbox.api_key` 校验。
- **Readiness 健康检查裁决**（架构师决定，可审阅调整）：`/api/v1/health/ready` 维持只校验 PostgreSQL 与 Redis。

### 4.8 前端直传交互、占位卡片、三栏布局与通用预览安全设计

1. **大文件/视频浏览器直传体验（`api/files.ts` + `AppChatComposer.vue`）**：
   - 点击回形针、拖拽或粘贴文件后，前端先调用 `POST /api/v1/files/uploads`；
   - `mode === "single"`：通过 `XMLHttpRequest` `PUT` 直传，实时上报 `0–100%` 进度条；
   - `mode === "multipart"`：通过 `file.slice(start, end)` 按片切片（**零全量文件 JS 内存占用**），以 **3 并发队列**执行 `XHR PUT`、从响应头读取 `ETag`、支持单片最多 2 次指数退避重试，并在签名临近过期时自动调 `POST /api/v1/files/{id}/upload-parts` 续签，汇总实时总进度百分比；
   - 上传中点击芯片 `×` 立即 `xhr.abort()` 并调用 `DELETE /api/v1/files/{id}` 触发后端 `AbortMultipartUpload`；
   - 全部上传完毕并 `complete` 成功后芯片进入就绪态，支持点击直接预览与纯附件发送；仍有上传中芯片时禁用发送按钮。
2. **三栏响应式工作区（`AppShell.vue`）**：桌面端右侧「文件与产物」侧边栏默认收起，点击任意文件卡片或顶栏按钮展开；移动端自动收口为右侧 `ElDrawer`。
3. **依托 `persist_and_show_file` 生命周期的占位文件卡片（`AppAgentLoop.vue` + `AppFileCard.vue`）**：流式 `pending`/`started` 时按 `tool_call_id` 渲染占位卡片 → 收到 `agent.file.created` 原地无闪烁转为就绪卡片 → 失败转轻量错误态；历史刷新利用 `TurnResponse.artifacts` 保持完全一致。
4. **全量通用预览矩阵（`AppFilePreview.vue` + 8 个子预览器）**：支持侧边栏内嵌与宽屏弹窗放大，覆盖图片（SVG 走 `<img>`）、音视频（`<video controls>` / `<audio controls>` 配合 HTTP `Range` 流畅播放大视频）、Markdown（DOMPurify 净化 + 源码切换）、代码/文本/JSON（>1 MiB 截断提示下载）、CSV/TSV（RFC 4180 解析，前 500×50 表格）、`.xlsx`（`read-excel-file/browser` 懒加载多 Sheet 表格；旧版 `.xls` 走兜底下载）、HTML（严格 `<iframe sandbox="allow-scripts" referrerpolicy="no-referrer" :srcdoc>` + 源码切换）、PDF（`<iframe :src="inlineUrl">` + 新标签打开）与二进制兜底卡片。

---

## 5. 留待 Contracts / Spike 冻结的事项（已实测冻结）

已在 `docs/contracts/phase2.1/` 完成 Spike 并冻结：
1. `aioboto3==15.5.0`（`generate_presigned_url('put_object')`、`create_multipart_upload`、`generate_presigned_url('upload_part')`、`complete_multipart_upload`、`abort_multipart_upload`、`head_object`、`put_bucket_cors` 与 `request_checksum_calculation="when_required"`）。
2. OpenSandbox 原生 `Filesystem.read_bytes(path, offset=..., limit=...)`。
3. 前端 `read-excel-file@9.3.24`（`read-excel-file/browser` 懒加载多 Sheet 解析）。

---

## 6. 完成定义（Definition of Done）

Phase 2.1 只有在满足以下全部条件后才能标记完成：

1. **抽象与开关解耦**：`backend/app/storage/contracts.py` 无任何 `aioboto3`/`botocore` 依赖，无需 `python-multipart`；`storage.enabled=false` 时不注册 `persist_and_show_file`、不启动文件 Reaper、所有文件端点与非空 `file_ids` 返回 `503 storage_disabled`、Turn/上下文零 `files` 查询开销，且全部受控修订后的既有回归测试 100% 通过。
2. **Phase 2.0 修订验证**：`staging`/`production` 下 `sandbox.network.egress_mode=allow_public` 通过校验；`OpenSandboxProvider.read_file_bytes` 通过原生二进制直读与 symlink 防逃逸测试。
3. **后端直传与核心链路测试**（`FakeObjectStorage` + 真实 PostgreSQL + 真实 Redis）：
   - 单直传（≤16 MiB）与分片直传（>16 MiB）全流程：`uploads` 初始化 → `upload-parts` 续签 → `complete` 合并、`HeadObject` 真实大小拦截（超限立即删对象返 `413`）与 8 KiB 魔数 MIME 嗅探 → `staging` 幂等确认。
   - 取消 `uploading` 与 Reaper 过期回收正确触发 `AbortMultipartUpload` + `DeleteObject` 并标记 `object_deleted_at`。
   - 草稿/已有会话原子绑定、纯附件自动标题、跨用户/未完成 `uploading`/过期 ID 拒绝、`client_message_id` 幂等重放与冲突检测通过测试。
   - `persist_and_show_file`、`GET /api/v1/files/{id}/content`（分层 CSP + HTTP `Range` `206`/`416`）、`agent.file.created` SSE、单删（运行中 `409`）与会话删除联动全部通过测试。
4. **前端单元与组件测试**（Vitest）：
   - 运行时校验、`useFileStore` 与 SSE 联动、单 PUT 与并发分片上传（含进度汇总、单片重试、中途取消 `abort`、`ETag` 提取）、`persist_and_show_file` 占位卡片 → 就绪卡片、三栏折叠与点击展开预览、全部 8 类预览器（含 HTML 沙箱 iframe 属性断言与懒加载 `.xlsx`）均通过测试。
5. **端到端与实机冒烟验证**：
   - 真实对象存储（公网 OSS 或本地 MinIO + CORS `ExposeHeaders: ["ETag"]`）实机闭环验证：浏览器直传小文件与 >16 MiB 大视频分片上传（含 `<video controls>` HTTP `Range` 拖拽播放）→ 模型按公网短 URL 在 OpenSandbox 中处理并调用 `persist_and_show_file` → 占位卡片就绪并侧边栏预览 → 取消/删除后分片与对象均被彻底清理。
   - Playwright E2E 覆盖核心直传、占位卡片、侧边栏预览、下载与删除交互。
6. **全仓质量门禁通过**：
   - `uv run ruff check backend`
   - `uv run mypy backend/app`
   - `env -u ALL_PROXY -u all_proxy uv run pytest`
   - `pnpm --dir frontend typecheck && pnpm --dir frontend test && pnpm --dir frontend build`
