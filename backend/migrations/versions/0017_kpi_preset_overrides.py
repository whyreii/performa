"""kpi_preset_overrides

Revision ID: 0017_kpi_preset_overrides
Revises: 0016_kpi_templates
Create Date: 2026-10-31

Tenant-scoped customizations of the built-in industry presets
(``routers/kpi.py`` ``INDUSTRY_TEMPLATES``). The library stays the platform
default; an Employer who edits a loaded preset stores their five target/weight
pairs here, per organization, so re-selecting the preset returns their values.

Idempotent: ``create_all`` on a fresh database already creates the table, so it
is only created when absent.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0017_kpi_preset_overrides"
down_revision = "0016_kpi_templates"
branch_labels = None
depends_on = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    if "kpi_preset_overrides" not in _tables():
        op.create_table(
            "kpi_preset_overrides",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("organization_id", sa.String(length=100), nullable=False),
            sa.Column("preset_key", sa.String(length=50), nullable=False),
            sa.Column("items", sa.Text(), nullable=False),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "organization_id", "preset_key", name="uq_kpi_preset_override"
            ),
        )
        op.create_index(
            "ix_kpi_preset_overrides_organization_id",
            "kpi_preset_overrides",
            ["organization_id"],
        )


def downgrade() -> None:
    if "kpi_preset_overrides" in _tables():
        op.drop_index(
            "ix_kpi_preset_overrides_organization_id",
            table_name="kpi_preset_overrides",
        )
        op.drop_table("kpi_preset_overrides")
