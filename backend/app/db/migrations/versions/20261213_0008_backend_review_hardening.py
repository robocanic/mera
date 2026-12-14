"""Fix Phase 2.1 files schema drift, widen tool_call_id, tighten sandbox index, drop unused indexes.

Revision ID: 20261213_0008_backend_review_hardening
Revises: 20261207_0007_phase21_files
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261213_0008_backend_review_hardening"
down_revision: str | None = "20261207_0007_phase21_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Fix double-prefixed CHECK constraint names created by 0007.
    op.execute(
        "ALTER TABLE files RENAME CONSTRAINT "
        "ck_files_ck_files_size_non_negative TO ck_files_size_non_negative"
    )
    op.execute(
        "ALTER TABLE files RENAME CONSTRAINT "
        "ck_files_ck_files_sha256_format TO ck_files_sha256_format"
    )
    op.execute(
        "ALTER TABLE files RENAME CONSTRAINT "
        "ck_files_ck_files_binding_shape TO ck_files_binding_shape"
    )

    # 2. Align files.sha256 with ORM String(64) and widen files.tool_call_id to match messages(200).
    op.alter_column(
        "files",
        "sha256",
        existing_type=sa.CHAR(length=64),
        type_=sa.String(length=64),
        existing_nullable=True,
    )
    op.alter_column(
        "files",
        "tool_call_id",
        existing_type=sa.String(length=128),
        type_=sa.String(length=200),
        existing_nullable=True,
    )

    # 3. Narrow ix_sandboxes_user_active_lru to exclude terminal rows (destroyed/failed).
    op.drop_index("ix_sandboxes_user_active_lru", table_name="sandboxes")
    op.create_index(
        "ix_sandboxes_user_active_lru",
        "sandboxes",
        ["user_id", "sandbox_status", sa.text("last_used_at ASC"), sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text(
            "status = 'normal' AND sandbox_status IN ('creating', 'active')"
        ),
    )

    # 4. Drop 4 zero-reference legacy/speculative indexes to reduce write amplification.
    op.drop_index("ix_turns_user_conversation_active_parent", table_name="turns")
    op.drop_index("ix_turns_analytics_created_status_model", table_name="turns")
    op.drop_index("ix_messages_user_conversation_request_sequence", table_name="messages")
    op.drop_index("ix_sandboxes_user_conversation", table_name="sandboxes")


def downgrade() -> None:
    op.create_index(
        "ix_sandboxes_user_conversation",
        "sandboxes",
        ["user_id", "conversation_id", sa.text("id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_messages_user_conversation_request_sequence",
        "messages",
        ["user_id", "conversation_id", "request_message_id", "sequence_no"],
        unique=False,
    )
    op.create_index(
        "ix_turns_analytics_created_status_model",
        "turns",
        ["created_at", "turn_status", "provider", "model"],
        unique=False,
    )
    op.create_index(
        "ix_turns_user_conversation_active_parent",
        "turns",
        ["user_id", "conversation_id", "is_active", "parent_turn_id"],
        unique=False,
    )

    op.drop_index("ix_sandboxes_user_active_lru", table_name="sandboxes")
    op.create_index(
        "ix_sandboxes_user_active_lru",
        "sandboxes",
        ["user_id", "sandbox_status", sa.text("last_used_at ASC"), sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text("status = 'normal'"),
    )

    op.alter_column(
        "files",
        "tool_call_id",
        existing_type=sa.String(length=200),
        type_=sa.String(length=128),
        existing_nullable=True,
    )
    op.alter_column(
        "files",
        "sha256",
        existing_type=sa.String(length=64),
        type_=sa.CHAR(length=64),
        existing_nullable=True,
    )

    op.execute(
        "ALTER TABLE files RENAME CONSTRAINT "
        "ck_files_binding_shape TO ck_files_ck_files_binding_shape"
    )
    op.execute(
        "ALTER TABLE files RENAME CONSTRAINT "
        "ck_files_sha256_format TO ck_files_ck_files_sha256_format"
    )
    op.execute(
        "ALTER TABLE files RENAME CONSTRAINT "
        "ck_files_size_non_negative TO ck_files_ck_files_size_non_negative"
    )
