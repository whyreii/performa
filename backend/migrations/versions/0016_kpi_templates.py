"""kpi_templates

Revision ID: 0016_kpi_templates
Revises: 0015_summary_source
Create Date: 2026-10-22

Employer-defined rubric presets, applied **per employee**. ``KpiRubric`` stays the
organization-wide default; a template is one of several named sets and is selected
for an individual employee through ``probationary_employees.kpi_template_id``
(ARCHITECTURE.md §2).

Idempotent: ``create_all`` on a fresh database already includes these tables and
the column, so each object is only created when absent. Batch mode keeps the added
column portable to SQLite.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0016_kpi_templates"
down_revision = "0015_summary_source"
branch_labels = None
depends_on = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {column["name"] for column in inspector.get_columns(table)}


def upgrade() -> None:
    if "kpi_templates" not in _tables():
        op.create_table(
            "kpi_templates",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("organization_id", sa.String(length=100), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "organization_id", "name", name="uq_kpi_template_org_name"
            ),
        )
        op.create_index(
            "ix_kpi_templates_organization_id",
            "kpi_templates",
            ["organization_id"],
        )

    if "kpi_template_items" not in _tables():
        op.create_table(
            "kpi_template_items",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("template_id", sa.Uuid(), nullable=False),
            sa.Column(
                "competency",
                sa.Enum(
                    "task_completion",
                    "quality_of_work",
                    "attendance_and_punctuality",
                    "communication_and_teamwork",
                    "initiative_and_adaptability",
                    name="competency_enum",
                ),
                nullable=False,
            ),
            sa.Column("target_score", sa.Float(), nullable=False),
            sa.Column("weight", sa.Float(), nullable=False),
            sa.ForeignKeyConstraint(["template_id"], ["kpi_templates.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "template_id", "competency", name="uq_kpi_template_item"
            ),
        )
        op.create_index(
            "ix_kpi_template_items_template_id",
            "kpi_template_items",
            ["template_id"],
        )

    if "kpi_template_id" not in _columns("probationary_employees"):
        with op.batch_alter_table("probationary_employees") as batch:
            batch.add_column(sa.Column("kpi_template_id", sa.Uuid(), nullable=True))
            batch.create_foreign_key(
                "fk_probationary_employees_kpi_template_id",
                "kpi_templates",
                ["kpi_template_id"],
                ["id"],
            )


def downgrade() -> None:
    if "kpi_template_id" in _columns("probationary_employees"):
        with op.batch_alter_table("probationary_employees") as batch:
            batch.drop_constraint(
                "fk_probationary_employees_kpi_template_id", type_="foreignkey"
            )
            batch.drop_column("kpi_template_id")
    if "kpi_template_items" in _tables():
        op.drop_table("kpi_template_items")
    if "kpi_templates" in _tables():
        op.drop_table("kpi_templates")
