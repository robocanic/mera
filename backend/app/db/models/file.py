"""File ORM model for user uploads and persisted agent artifacts (zero physical FKs)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from backend.app.db.base import AuditMixin, Base, enum_values
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import ENUM as PostgreSQLEnum
from sqlalchemy.orm import Mapped, mapped_column


class FileKind(StrEnum):
    """Domain source of a stored file."""

    UPLOAD = "upload"
    ARTIFACT = "artifact"


class FileBindingStatus(StrEnum):
    """Lifecycle binding state of a file."""

    UPLOADING = "uploading"
    STAGING = "staging"
    BOUND = "bound"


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


class File(AuditMixin, Base):
    """Authoritative metadata row for browser-uploaded files and persisted sandbox artifacts."""

    __tablename__ = "files"
    __table_args__ = (
        CheckConstraint("size_bytes >= 0", name="size_non_negative"),
        CheckConstraint("sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        CheckConstraint(FILES_BINDING_SHAPE_SQL, name="binding_shape"),
        Index("uq_files_object_key", "object_key", unique=True),
        Index(
            "ix_files_user_conversation_active",
            "user_id",
            "conversation_id",
            text("id DESC"),
            postgresql_where=text("status = 'normal' AND binding_status = 'bound'"),
        ),
        Index(
            "ix_files_conversation_turn_active",
            "conversation_id",
            "turn_id",
            text("id ASC"),
            postgresql_where=text("status = 'normal' AND binding_status = 'bound'"),
        ),
        Index(
            "ix_files_message_uploads",
            "message_id",
            text("id ASC"),
            postgresql_where=text("kind = 'upload' AND binding_status = 'bound'"),
        ),
        Index(
            "ix_files_user_pending_active",
            "user_id",
            "binding_status",
            text("id ASC"),
            postgresql_where=text(
                "status = 'normal' AND binding_status IN ('uploading', 'staging')"
            ),
        ),
        Index(
            "ix_files_uploading_expires",
            text("uploading_expires_at ASC"),
            text("id ASC"),
            postgresql_where=text("status = 'normal' AND binding_status = 'uploading'"),
        ),
        Index(
            "ix_files_staging_expires",
            text("staging_expires_at ASC"),
            text("id ASC"),
            postgresql_where=text("status = 'normal' AND binding_status = 'staging'"),
        ),
        Index(
            "ix_files_pending_object_delete",
            text("updated_at ASC"),
            text("id ASC"),
            postgresql_where=text("status = 'deleted' AND object_deleted_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    turn_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tool_call_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    kind: Mapped[FileKind] = mapped_column(
        PostgreSQLEnum(
            FileKind,
            name="file_kind",
            create_type=False,
            values_callable=enum_values,
        ),
        nullable=False,
    )
    binding_status: Mapped[FileBindingStatus] = mapped_column(
        PostgreSQLEnum(
            FileBindingStatus,
            name="file_binding_status",
            create_type=False,
            values_callable=enum_values,
        ),
        nullable=False,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    etag: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    multipart_upload_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    storage_provider: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_bucket: Mapped[str] = mapped_column(String(128), nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    public_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    uploading_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    staging_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    object_deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
