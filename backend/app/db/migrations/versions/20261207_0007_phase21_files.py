"""Add files table, file_kind and file_binding_status enums (zero physical FKs).

Revision ID: 20261207_0007_phase21_files
Revises: 20261206_0006_phase20_sandboxes
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261207_0007_phase21_files"
down_revision: str | None = "20261206_0006_phase20_sandboxes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

record_status = postgresql.ENUM(
    "normal",
    "deleted",
    name="record_status",
    create_type=False,
)
file_kind = postgresql.ENUM(
    "upload",
    "artifact",
    name="file_kind",
    create_type=False,
)
file_binding_status = postgresql.ENUM(
    "uploading",
    "staging",
    "bound",
    name="file_binding_status",
    create_type=False,
)

FILES_BINDING_SHAPE_SQL = """
(
    binding_status = 'uploading'
    AND kind = 'upload'
    AND conversation_id IS NULL
    AND turn_id IS NULL
    AND message_id IS NULL
    AND tool_call_id IS NULL
    AND source_path IS NULL
    AND etag IS NULL
    AND staging_expires_at IS NULL
    AND (status = 'deleted' OR uploading_expires_at IS NOT NULL)
)
OR
(
    binding_status = 'staging'
    AND kind = 'upload'
    AND conversation_id IS NULL
    AND turn_id IS NULL
    AND message_id IS NULL
    AND tool_call_id IS NULL
    AND source_path IS NULL
    AND multipart_upload_id IS NULL
    AND uploading_expires_at IS NULL
    AND etag IS NOT NULL
    AND (status = 'deleted' OR staging_expires_at IS NOT NULL)
)
OR
(
    binding_status = 'bound'
    AND conversation_id IS NOT NULL
    AND turn_id IS NOT NULL
    AND multipart_upload_id IS NULL
    AND uploading_expires_at IS NULL
    AND staging_expires_at IS NULL
    AND etag IS NOT NULL
    AND (
        (
            kind = 'upload'
            AND message_id IS NOT NULL
            AND tool_call_id IS NULL
            AND source_path IS NULL
        )
        OR
        (
            kind = 'artifact'
            AND tool_call_id IS NOT NULL
            AND sha256 IS NOT NULL
        )
    )
)
"""


def upgrade() -> None:
    bind = op.get_bind()
    postgresql.ENUM("upload", "artifact", name="file_kind").create(bind, checkfirst=True)
    postgresql.ENUM("uploading", "staging", "bound", name="file_binding_status").create(
        bind, checkfirst=True
    )

    op.create_table(
        "files",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=True),
        sa.Column("turn_id", sa.BigInteger(), nullable=True),
        sa.Column("message_id", sa.BigInteger(), nullable=True),
        sa.Column("tool_call_id", sa.String(length=128), nullable=True),
        sa.Column("kind", file_kind, nullable=False),
        sa.Column("binding_status", file_binding_status, nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("source_path", sa.String(length=1024), nullable=True),
        sa.Column("mime_type", sa.String(length=255), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("etag", sa.String(length=128), nullable=True),
        sa.Column("sha256", sa.CHAR(length=64), nullable=True),
        sa.Column("multipart_upload_id", sa.String(length=256), nullable=True),
        sa.Column("storage_provider", sa.String(length=64), nullable=False),
        sa.Column("storage_bucket", sa.String(length=128), nullable=False),
        sa.Column("object_key", sa.String(length=512), nullable=False),
        sa.Column("public_url", sa.String(length=1024), nullable=False),
        sa.Column("uploading_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("staging_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("object_deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "status",
            record_status,
            nullable=False,
            server_default=sa.text("'normal'"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("size_bytes >= 0", name="ck_files_size_non_negative"),
        sa.CheckConstraint(
            "sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_files_sha256_format",
        ),
        sa.CheckConstraint(FILES_BINDING_SHAPE_SQL, name="ck_files_binding_shape"),
        sa.PrimaryKeyConstraint("id", name="pk_files"),
    )

    op.create_index("uq_files_object_key", "files", ["object_key"], unique=True)
    op.create_index(
        "ix_files_user_conversation_active",
        "files",
        ["user_id", "conversation_id", sa.text("id DESC")],
        unique=False,
        postgresql_where=sa.text("status = 'normal' AND binding_status = 'bound'"),
    )
    op.create_index(
        "ix_files_conversation_turn_active",
        "files",
        ["conversation_id", "turn_id", sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text("status = 'normal' AND binding_status = 'bound'"),
    )
    op.create_index(
        "ix_files_message_uploads",
        "files",
        ["message_id", sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text("kind = 'upload' AND binding_status = 'bound'"),
    )
    op.create_index(
        "ix_files_user_pending_active",
        "files",
        ["user_id", "binding_status", sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text(
            "status = 'normal' AND binding_status IN ('uploading', 'staging')"
        ),
    )
    op.create_index(
        "ix_files_uploading_expires",
        "files",
        [sa.text("uploading_expires_at ASC"), sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text("status = 'normal' AND binding_status = 'uploading'"),
    )
    op.create_index(
        "ix_files_staging_expires",
        "files",
        [sa.text("staging_expires_at ASC"), sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text("status = 'normal' AND binding_status = 'staging'"),
    )
    op.create_index(
        "ix_files_pending_object_delete",
        "files",
        [sa.text("updated_at ASC"), sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text("status = 'deleted' AND object_deleted_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_files_pending_object_delete", table_name="files")
    op.drop_index("ix_files_staging_expires", table_name="files")
    op.drop_index("ix_files_uploading_expires", table_name="files")
    op.drop_index("ix_files_user_pending_active", table_name="files")
    op.drop_index("ix_files_message_uploads", table_name="files")
    op.drop_index("ix_files_conversation_turn_active", table_name="files")
    op.drop_index("ix_files_user_conversation_active", table_name="files")
    op.drop_index("uq_files_object_key", table_name="files")
    op.drop_table("files")
    bind = op.get_bind()
    postgresql.ENUM("uploading", "staging", "bound", name="file_binding_status").drop(
        bind, checkfirst=True
    )
    postgresql.ENUM("upload", "artifact", name="file_kind").drop(bind, checkfirst=True)
