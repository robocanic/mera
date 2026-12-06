# Phase 2.0 数据库契约：`sandboxes`

> 状态：Frozen（2026-12-06）
> 关联规范：`docs/specs/phase2.0/SPEC.md`
> 迁移文件：`backend/app/db/migrations/versions/20261206_0006_phase20_sandboxes.py`

## 1. 枚举类型

新增 PostgreSQL 枚举 `sandbox_status`：
- `creating`
- `active`
- `destroying`
- `destroyed`
- `expired`
- `failed`

## 2. 表结构：`sandboxes`

遵循全仓无物理外键规则：不得声明 `FOREIGN KEY` 或 `ForeignKeyConstraint`，采用 `user_id`、`conversation_id` 逻辑关联列加索引与事务行锁维护一致性。

| 列名 | PostgreSQL 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | `PRIMARY KEY` | 主键 |
| `user_id` | `BIGINT` | `NOT NULL` | 逻辑关联 `users.id` |
| `conversation_id` | `BIGINT` | `NOT NULL` | 逻辑关联 `conversations.id` |
| `provider` | `VARCHAR(64)` | `NOT NULL` | 沙箱 Provider 名称（如 `opensandbox`） |
| `external_sandbox_id` | `VARCHAR(256)` | `NULL` | 远端沙箱唯一 ID |
| `image` | `VARCHAR(256)` | `NOT NULL` | 创建期镜像 |
| `workspace_root` | `VARCHAR(256)` | `NOT NULL` | 固定 `/workspace` |
| `sandbox_status` | `sandbox_status` | `NOT NULL` | 生命周期状态 |
| `lease_owner` | `VARCHAR(128)` | `NULL` | `creating` 阶段占槽 Worker 标识 |
| `creating_expires_at` | `TIMESTAMPTZ` | `NULL` | `creating` 阶段租约过期时间 |
| `expires_at` | `TIMESTAMPTZ` | `NULL` | `active` 阶段空闲过期时间 |
| `last_used_at` | `TIMESTAMPTZ` | `NULL` | 最近一次工具调用时间 |
| `destroyed_at` | `TIMESTAMPTZ` | `NULL` | 终态时间（`destroyed`/`expired`/`failed`） |
| `error_code` | `VARCHAR(100)` | `NULL` | 仅 `failed` 时可非空 |
| `status` | `record_status` | `NOT NULL DEFAULT 'normal'` | 通用软删除列（继承 `AuditMixin`） |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | 创建时间 |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | 更新时间 |

## 3. CheckConstraints

1. `ck_sandboxes_state_shape`：
   - `sandbox_status = 'creating'`：`external_sandbox_id IS NULL AND lease_owner IS NOT NULL AND creating_expires_at IS NOT NULL AND expires_at IS NULL AND destroyed_at IS NULL AND error_code IS NULL`
   - `sandbox_status = 'active'`：`external_sandbox_id IS NOT NULL AND expires_at IS NOT NULL AND last_used_at IS NOT NULL AND destroyed_at IS NULL AND error_code IS NULL`
   - `sandbox_status = 'destroying'`：`destroyed_at IS NULL AND error_code IS NULL`
   - `sandbox_status IN ('destroyed', 'expired')`：`destroyed_at IS NOT NULL AND error_code IS NULL`
   - `sandbox_status = 'failed'`：`destroyed_at IS NOT NULL AND error_code IS NOT NULL`

## 4. 索引

1. `uq_sandboxes_conversation_slot`（Partial Unique Index）：
   `UNIQUE (conversation_id) WHERE status = 'normal' AND sandbox_status IN ('creating', 'active')`
2. `ix_sandboxes_user_active_lru`：
   `(user_id, sandbox_status, last_used_at ASC, id ASC) WHERE status = 'normal'`
3. `ix_sandboxes_active_expires`：
   `(expires_at ASC, id ASC) WHERE status = 'normal' AND sandbox_status = 'active'`
4. `ix_sandboxes_creating_expires`：
   `(creating_expires_at ASC, id ASC) WHERE status = 'normal' AND sandbox_status = 'creating'`
5. `ix_sandboxes_destroying_updated`：
   `(updated_at ASC, id ASC) WHERE status = 'normal' AND sandbox_status = 'destroying'`
6. `ix_sandboxes_user_conversation`：
   `(user_id, conversation_id, id DESC)`
