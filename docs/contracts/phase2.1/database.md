# Phase 2.1 数据库契约：`files`

> 状态：Frozen（2026-12-07，v1.3 支持浏览器直传 `uploading` 与 Multipart 分片）
> 关联规范：`docs/specs/phase2.1/SPEC.md`
> 迁移文件：`backend/app/db/migrations/versions/20261207_0007_phase21_files.py`
> 前置修订：`20261206_0006_phase20_sandboxes`

## 1. 枚举类型

新增两个 PostgreSQL 枚举：
1. `file_kind`：
   - `upload`（用户通过浏览器直传的文件 / 附件，含大视频）
   - `artifact`（Agent 通过 `persist_and_show_file` 持久化的产物）
2. `file_binding_status`：
   - `uploading`（直传占槽中，等待浏览器直传完成并调用 `complete`）
   - `staging`（已通过 `HeadObject` + 前 8 KiB 魔数确认，等待随消息提交绑定）
   - `bound`（已原子绑定到具体会话与轮次）

复用既有枚举：`record_status`（`normal` / `deleted`，`create_type=False`）。

## 2. 表结构：`files`

遵循全仓无物理外键规则：不得声明 `FOREIGN KEY` 或 `ForeignKeyConstraint`，采用 `user_id`、`conversation_id`、`turn_id`、`message_id` 逻辑关联列加索引与事务行锁维护一致性。

| 列名 | PostgreSQL 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | `PRIMARY KEY` | 主键 |
| `user_id` | `BIGINT` | `NOT NULL` | 逻辑关联 `users.id` |
| `conversation_id` | `BIGINT` | `NULL` | 逻辑关联 `conversations.id`（`uploading`/`staging` 为 `NULL`，`bound` 非空） |
| `turn_id` | `BIGINT` | `NULL` | 逻辑关联 `turns.id`（`uploading`/`staging` 为 `NULL`，`bound` 非空） |
| `message_id` | `BIGINT` | `NULL` | 逻辑关联 `messages.id`（`upload` 绑定态非空；`artifact` 在工具消息提交时回填） |
| `tool_call_id` | `VARCHAR(128)` | `NULL` | 仅 `artifact` 非空，指向产生该产物的 `persist_and_show_file` 调用 ID |
| `kind` | `file_kind` | `NOT NULL` | `upload` 或 `artifact` |
| `binding_status` | `file_binding_status` | `NOT NULL` | `uploading`、`staging` 或 `bound` |
| `filename` | `VARCHAR(255)` | `NOT NULL` | 清洗后的展示文件名（允许中文，无控制字符/路径分隔符） |
| `source_path` | `VARCHAR(1024)` | `NULL` | 仅 `artifact` 可非空，记录沙箱 `/workspace` 内相对路径 |
| `mime_type` | `VARCHAR(255)` | `NOT NULL` | 规范化标准 MIME 类型（`complete` 时由前 8 KiB 魔数更新） |
| `size_bytes` | `BIGINT` | `NOT NULL` | 精确字节数（`complete` 更新为 `HeadObject` 权威值，`>= 0`） |
| `etag` | `VARCHAR(128)` | `NULL` | S3/OSS ETag（`uploading` 为 `NULL`，`staging`/`bound` 非空） |
| `sha256` | `CHAR(64)` | `NULL` | 小写十六进制 SHA-256（`artifact` 非空；浏览器直传 `upload` 为 `NULL`） |
| `multipart_upload_id` | `VARCHAR(256)` | `NULL` | 仅分片 `uploading` 期间非空；`complete` 后清空 |
| `storage_provider` | `VARCHAR(64)` | `NOT NULL` | 对象存储 Provider（如 `s3`） |
| `storage_bucket` | `VARCHAR(128)` | `NOT NULL` | 对象存储桶名 |
| `object_key` | `VARCHAR(512)` | `NOT NULL` | 高熵对象 Key（全局唯一） |
| `public_url` | `VARCHAR(1024)` | `NOT NULL` | 完整公网短 URL 快照 |
| `uploading_expires_at` | `TIMESTAMPTZ` | `NULL` | 仅 `uploading` 且 `normal` 非空；进入 `staging` 后清空 |
| `staging_expires_at` | `TIMESTAMPTZ` | `NULL` | 仅 `staging` 且 `normal` 非空；进入 `bound` 后清空 |
| `object_deleted_at` | `TIMESTAMPTZ` | `NULL` | OSS 物理对象与分片会话确认清理时间（供 Reaper 幂等重试） |
| `status` | `record_status` | `NOT NULL DEFAULT 'normal'` | 通用软删除列（继承 `AuditMixin`） |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | 创建时间 |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | 更新时间 |

## 3. CheckConstraints

1. `ck_files_size_non_negative`：`size_bytes >= 0`
2. `ck_files_sha256_format`：`sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'`
3. `ck_files_binding_shape`：
   - `binding_status = 'uploading'`：`kind = 'upload' AND conversation_id IS NULL AND turn_id IS NULL AND message_id IS NULL AND tool_call_id IS NULL AND source_path IS NULL AND etag IS NULL AND staging_expires_at IS NULL AND (status = 'deleted' OR uploading_expires_at IS NOT NULL)`
   - `binding_status = 'staging'`：`kind = 'upload' AND conversation_id IS NULL AND turn_id IS NULL AND message_id IS NULL AND tool_call_id IS NULL AND source_path IS NULL AND multipart_upload_id IS NULL AND uploading_expires_at IS NULL AND etag IS NOT NULL AND (status = 'deleted' OR staging_expires_at IS NOT NULL)`
   - `binding_status = 'bound'`：`conversation_id IS NOT NULL AND turn_id IS NOT NULL AND multipart_upload_id IS NULL AND uploading_expires_at IS NULL AND staging_expires_at IS NULL AND etag IS NOT NULL AND ((kind = 'upload' AND message_id IS NOT NULL AND tool_call_id IS NULL AND source_path IS NULL) OR (kind = 'artifact' AND tool_call_id IS NOT NULL AND sha256 IS NOT NULL))`

## 4. 索引

1. `uq_files_object_key`：`UNIQUE (object_key)`
2. `ix_files_user_conversation_active`：`(user_id, conversation_id, id DESC) WHERE status = 'normal' AND binding_status = 'bound'`
3. `ix_files_conversation_turn_active`：`(conversation_id, turn_id, id ASC) WHERE status = 'normal' AND binding_status = 'bound'`
4. `ix_files_message_uploads`：`(message_id, id ASC) WHERE kind = 'upload' AND binding_status = 'bound'`（同时覆盖 `client_message_id` 幂等全集比对，含后续软删行）
5. `ix_files_user_pending_active`：`(user_id, binding_status, id ASC) WHERE status = 'normal' AND binding_status IN ('uploading', 'staging')`
6. `ix_files_uploading_expires`：`(uploading_expires_at ASC, id ASC) WHERE status = 'normal' AND binding_status = 'uploading'`
7. `ix_files_staging_expires`：`(staging_expires_at ASC, id ASC) WHERE status = 'normal' AND binding_status = 'staging'`
8. `ix_files_pending_object_delete`：`(updated_at ASC, id ASC) WHERE status = 'deleted' AND object_deleted_at IS NULL`
