"""super admin role above the tenants

Revision ID: 0020_super_admin
Revises: 0019_user_contact_email
Create Date: 2026-12-02

Adds the platform-level ``super_admin`` role and relaxes ``users.organization_id``
to nullable, because a Super Admin belongs to no company (`ARCHITECTURE.md`
§6a-9). Every other role still requires a tenant: the application always sets
``organization_id`` for them, and every tenant-scoped query keeps filtering on it.

**No data change.** No existing row is touched; the column only stops being
NOT NULL, and no row is re-pointed.

**Idempotent.** The enum label is added only when absent, and the column is only
altered while it is still NOT NULL.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0020_super_admin"
down_revision = "0019_user_contact_email"
branch_labels = None
depends_on = None

_ENUM_LABEL = "super_admin"


def _organization_id_nullable() -> bool:
    """True when ``users.organization_id`` already accepts NULL."""
    inspector = sa.inspect(op.get_bind())
    for column in inspector.get_columns("users"):
        if column["name"] == "organization_id":
            return bool(column["nullable"])
    return False


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Native enum: a label must be committed before any row can use it.
        op.execute(
            f"ALTER TYPE user_role ADD VALUE IF NOT EXISTS '{_ENUM_LABEL}'"
        )

    if not _organization_id_nullable():
        with op.batch_alter_table("users") as batch:
            batch.alter_column(
                "organization_id",
                existing_type=sa.String(length=100),
                nullable=True,
            )


def downgrade() -> None:
    # A Super Admin row cannot survive a NOT NULL column, so remove the accounts
    # first; the PostgreSQL enum label stays (PostgreSQL cannot drop one safely).
    op.execute(
        sa.text("DELETE FROM users WHERE role::text = 'super_admin'")
        if op.get_bind().dialect.name == "postgresql"
        else sa.text("DELETE FROM users WHERE role = 'super_admin'")
    )
    if _organization_id_nullable():
        with op.batch_alter_table("users") as batch:
            batch.alter_column(
                "organization_id",
                existing_type=sa.String(length=100),
                nullable=False,
            )
