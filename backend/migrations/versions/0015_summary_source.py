"""summary_source

Revision ID: 0015_summary_source
Revises: 0014_employee_custom_kpis
Create Date: 2026-10-21

Records which producer wrote ``monthly_summaries.performance_summary``: ``gemini``
or ``rule_based``. The rule-based summary is the deterministic fail-safe used when
Gemini is unavailable (missing key or SDK, timeout, repeated failure, or a response
with no usable summary), and the UI must be able to say so rather than present
deterministic text as AI output (ARCHITECTURE.md §4-6).

``NULL`` means "written before this column existed" — those rows predate the
fallback and their provenance is genuinely unknown.

Idempotent: ``create_all`` on a fresh database already includes the column, so it
is only added when absent. Batch mode keeps the operation portable to SQLite.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015_summary_source"
down_revision = "0014_employee_custom_kpis"
branch_labels = None
depends_on = None

_TABLE = "monthly_summaries"
_COLUMN = "summary_source"


def _columns(table: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {column["name"] for column in inspector.get_columns(table)}


def upgrade() -> None:
    if _COLUMN in _columns(_TABLE):
        return
    with op.batch_alter_table(_TABLE) as batch:
        batch.add_column(sa.Column(_COLUMN, sa.String(length=20), nullable=True))


def downgrade() -> None:
    if _COLUMN not in _columns(_TABLE):
        return
    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_column(_COLUMN)
