"""user contact email for credential delivery

Revision ID: 0019_user_contact_email
Revises: 0018_user_name_parts
Create Date: 2026-11-05

Administrator-provisioned accounts get a generated login address
(``first.last@<ACCOUNT_EMAIL_DOMAIN>``). That domain cannot be assumed to accept
mail, so the real inbox the temporary password is sent to is stored separately in
``users.contact_email``.

**Nullable, no backfill.** Rows created before this revision — and rows created
through the self-service paths, which collect a real email — keep ``NULL`` and
fall back to ``email`` for delivery.

**Idempotent.** ``Base.metadata.create_all`` already adds the column to a fresh
database, so it is only added when absent.
"""
from __future__ import annotations

from alembic import op
from sqlalchemy import Column, String, inspect

revision = "0019_user_contact_email"
down_revision = "0018_user_name_parts"
branch_labels = None
depends_on = None

_COLUMN = "contact_email"


def _existing_columns(table_name: str) -> set[str]:
    """Return the column names currently present on ``table_name``."""
    inspector = inspect(op.get_bind())
    return {column["name"] for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    if _COLUMN in _existing_columns("users"):
        return
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(Column(_COLUMN, String(255), nullable=True))


def downgrade() -> None:
    if _COLUMN not in _existing_columns("users"):
        return
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column(_COLUMN)
