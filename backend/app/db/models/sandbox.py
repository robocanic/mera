"""Sandbox ORM model (zero physical foreign keys)."""

from __future__ import annotations

from datetime import datetime

from backend.app.db.base import AuditMixin, Base, enum_values
from backend.app.sandbox.contracts import SandboxStatus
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

SANDBOX_STATE_SHAPE_SQL = """
(
    sandbox_status = 'creating'
    AND external_sandbox_id IS NULL
    AND lease_owner IS NOT NULL
    AND creating_expires_at IS NOT NULL
    AND expires_at IS NULL
    AND destroyed_at IS NULL
    AND error_code IS NULL
)
OR
(
    sandbox_status = 'active'
    AND external_sandbox_id IS NOT NULL
    AND expires_at IS NOT NULL
    AND last_used_at IS NOT NULL
    AND destroyed_at IS NULL
    AND error_code IS NULL
)
OR
(
    sandbox_status = 'destroying'
    AND destroyed_at IS NULL
    AND error_code IS NULL
)
OR
(
    sandbox_status IN ('destroyed', 'expired')
    AND destroyed_at IS NOT NULL
    AND error_code IS NULL
)
OR
(
    sandbox_status = 'failed'
    AND destroyed_at IS NOT NULL
    AND error_code IS NOT NULL
)
"""


class Sandbox(AuditMixin, Base):
    """Authoritative PostgreSQL lifecycle record for a conversation sandbox."""

    __tablename__ = "sandboxes"
    __table_args__ = (
        CheckConstraint(SANDBOX_STATE_SHAPE_SQL, name="state_shape"),
        Index(
            "uq_sandboxes_conversation_slot",
            "conversation_id",
            unique=True,
            postgresql_where=text(
                "status = 'normal' AND sandbox_status IN ('creating', 'active')"
            ),
        ),
        Index(
            "ix_sandboxes_user_active_lru",
            "user_id",
            "sandbox_status",
            text("last_used_at ASC"),
            text("id ASC"),
            postgresql_where=text("status = 'normal'"),
        ),
        Index(
            "ix_sandboxes_active_expires",
            text("expires_at ASC"),
            text("id ASC"),
            postgresql_where=text("status = 'normal' AND sandbox_status = 'active'"),
        ),
        Index(
            "ix_sandboxes_creating_expires",
            text("creating_expires_at ASC"),
            text("id ASC"),
            postgresql_where=text("status = 'normal' AND sandbox_status = 'creating'"),
        ),
        Index(
            "ix_sandboxes_destroying_updated",
            text("updated_at ASC"),
            text("id ASC"),
            postgresql_where=text("status = 'normal' AND sandbox_status = 'destroying'"),
        ),
        Index(
            "ix_sandboxes_user_conversation",
            "user_id",
            "conversation_id",
            text("id DESC"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    external_sandbox_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    image: Mapped[str] = mapped_column(String(256), nullable=False)
    workspace_root: Mapped[str] = mapped_column(String(256), nullable=False)
    sandbox_status: Mapped[SandboxStatus] = mapped_column(
        PostgreSQLEnum(
            SandboxStatus,
            name="sandbox_status",
            create_type=False,
            values_callable=enum_values,
        ),
        nullable=False,
    )
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    creating_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    destroyed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
