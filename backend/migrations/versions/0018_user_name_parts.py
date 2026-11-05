"""user name parts for Administrator-provisioned accounts

Revision ID: 0018_user_name_parts
Revises: 0017_kpi_preset_overrides
Create Date: 2026-11-05

Adds ``first_name`` / ``middle_name`` / ``last_name`` to ``users``. The
Administrator's create-account form collects the three parts (middle name
required) and joins them into the existing ``full_name`` display string, so every
reader of ``full_name`` keeps working unchanged.

**Nullable, no backfill.** Rows created before this revision — and rows created
through the self-service paths, which still collect one name — keep ``NULL``
parts and are displayed from ``full_name``. Splitting an existing ``full_name``
reliably is not possible, so the migration deliberately does not guess.

**Idempotent.** ``Base.metadata.create_all`` already adds these columns to a
fresh database, so each one is only added when absent. ``batch_alter_table``
keeps the statement portable to SQLite (which cannot ``ALTER TABLE ADD COLUMN``
inside the batch rewrite otherwise) and PostgreSQL.
"""
from __future__ import annotations

from alembic import op
from sqlalchemy import Column, String, inspect

revision = "0018_user_name_parts"
down_revision = "0017_kpi_preset_overrides"
branch_labels = None
depends_on = None

_COLUMNS = {
    "first_name": String(100),
    "middle_name": String(100),
    "last_name": String(100),
}


def _existing_columns(table_name: str) -> set[str]:
    """Return the column names currently present on ``table_name``."""
    inspector = inspect(op.get_bind())
    return {column["name"] for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    present = _existing_columns("users")
    missing = {name: type_ for name, type_ in _COLUMNS.items() if name not in present}
    if not missing:
        return
    with op.batch_alter_table("users") as batch_op:
        for name, type_ in missing.items():
            batch_op.add_column(Column(name, type_, nullable=True))


def downgrade() -> None:
    present = _existing_columns("users")
    removable = [name for name in _COLUMNS if name in present]
    if not removable:
        return
    with op.batch_alter_table("users") as batch_op:
        for name in removable:
            batch_op.drop_column(name)
