"""Add sandboxes table and sandbox_status enum with zero physical foreign keys.

Revision ID: 20261206_0006_phase20_sandboxes
Revises: 20261205_0005_fix_phase1_f10_backend_hardening
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261206_0006_phase20_sandboxes"
down_revision: str | None = "20261205_0005_fix_phase1_f10_backend_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

record_status = postgresql.ENUM(
    "normal",
    "deleted",
    name="record_status",
    create_type=False,
)
sandbox_status = postgresql.ENUM(
    "creating",
    "active",
    "destroying",
    "destroyed",
    "expired",
    "failed",
    name="sandbox_status",
    create_type=False,
)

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


def upgrade() -> None:
    """Create sandbox_status enum, sandboxes table, constraints, and indexes."""
    op.execute(
        """
        DO $$
        BEGIN
            CREATE TYPE sandbox_status AS ENUM (
                'creating',
                'active',
                'destroying',
                'destroyed',
                'expired',
                'failed'
            );
        EXCEPTION
            WHEN duplicate_object THEN NULL;
        END $$;
        """
    )
    op.create_table(
        "sandboxes",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("external_sandbox_id", sa.String(length=256), nullable=True),
        sa.Column("image", sa.String(length=256), nullable=False),
        sa.Column("workspace_root", sa.String(length=256), nullable=False),
        sa.Column("sandbox_status", sandbox_status, nullable=False),
        sa.Column("lease_owner", sa.String(length=128), nullable=True),
        sa.Column("creating_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("destroyed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "status",
            record_status,
            nullable=False,
            server_default=sa.text("'normal'::record_status"),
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
        sa.CheckConstraint(SANDBOX_STATE_SHAPE_SQL, name=op.f("ck_sandboxes_state_shape")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sandboxes")),
    )
    op.create_index(
        "uq_sandboxes_conversation_slot",
        "sandboxes",
        ["conversation_id"],
        unique=True,
        postgresql_where=sa.text(
            "status = 'normal' AND sandbox_status IN ('creating', 'active')"
        ),
    )
    op.create_index(
        "ix_sandboxes_user_active_lru",
        "sandboxes",
        ["user_id", "sandbox_status", sa.text("last_used_at ASC"), sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text("status = 'normal'"),
    )
    op.create_index(
        "ix_sandboxes_active_expires",
        "sandboxes",
        [sa.text("expires_at ASC"), sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text("status = 'normal' AND sandbox_status = 'active'"),
    )
    op.create_index(
        "ix_sandboxes_creating_expires",
        "sandboxes",
        [sa.text("creating_expires_at ASC"), sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text("status = 'normal' AND sandbox_status = 'creating'"),
    )
    op.create_index(
        "ix_sandboxes_destroying_updated",
        "sandboxes",
        [sa.text("updated_at ASC"), sa.text("id ASC")],
        unique=False,
        postgresql_where=sa.text("status = 'normal' AND sandbox_status = 'destroying'"),
    )
    op.create_index(
        "ix_sandboxes_user_conversation",
        "sandboxes",
        ["user_id", "conversation_id", sa.text("id DESC")],
        unique=False,
    )


def downgrade() -> None:
    """Drop sandboxes table and sandbox_status enum."""
    op.drop_index("ix_sandboxes_user_conversation", table_name="sandboxes")
    op.drop_index("ix_sandboxes_destroying_updated", table_name="sandboxes")
    op.drop_index("ix_sandboxes_creating_expires", table_name="sandboxes")
    op.drop_index("ix_sandboxes_active_expires", table_name="sandboxes")
    op.drop_index("ix_sandboxes_user_active_lru", table_name="sandboxes")
    op.drop_index("uq_sandboxes_conversation_slot", table_name="sandboxes")
    op.drop_table("sandboxes")
    op.execute("DROP TYPE IF EXISTS sandbox_status")
