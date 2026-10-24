"""One-off: migrate every stored score from the 1.0-5.0 scale to 0-100.

Owner-approved on 2026-10-23 (ARCHITECTURE.md 6a-2). Every score column is
multiplied by 20, then the Evidentiary Labor Score Audit Trail hash chain is
recomputed in ``created_at`` order so ``Verify integrity`` still passes, and a
system activity entry records the rewrite.

Why the chain is recomputed rather than preserved: ``audit_record_hash`` includes
``prior_score``/``new_score`` at 4 decimals, so multiplying the stored values
invalidates every hash by construction. Leaving the old hashes would make the app
report the audit trail as tampered. The rewrite is therefore recorded, not hidden.

Usage::

    python scripts/migrate_scale_0_100.py --check      # report what would change
    python scripts/migrate_scale_0_100.py --apply      # do it (inside one transaction)

Reads ``DATABASE_URL`` (same as the app). Safe to re-run: it refuses to run twice
by looking for the migration's activity-log marker.
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))

from backend.audit_chain import audit_record_hash  # noqa: E402
from backend.config import get_settings  # noqa: E402

FACTOR = 20
MARKER = "scale_migration_0_100"

# (table, column) pairs holding a 1.0-5.0 score.
SCORE_COLUMNS: list[tuple[str, str]] = [
    ("weekly_evaluations", "task_completion"),
    ("weekly_evaluations", "attendance_and_punctuality"),
    ("weekly_evaluations", "communication_and_teamwork"),
    ("weekly_evaluations", "initiative_and_adaptability"),
    ("weekly_evaluations", "quality_of_work"),
    ("weekly_evaluations", "overall_score"),
    ("monthly_summaries", "avg_task_completion"),
    ("monthly_summaries", "avg_attendance"),
    ("monthly_summaries", "avg_communication"),
    ("monthly_summaries", "avg_initiative"),
    ("monthly_summaries", "avg_quality"),
    ("monthly_summaries", "overall_average"),
    ("evaluation_audit_logs", "prior_score"),
    ("evaluation_audit_logs", "new_score"),
    ("regularization_recommendations", "overall_average"),
    ("kpi_rubrics", "target_score"),
    ("kpi_template_items", "target_score"),
]


async def _already_done(conn) -> bool:
    row = await conn.execute(
        text(
            "SELECT 1 FROM activity_logs WHERE action = :marker LIMIT 1"
        ).bindparams(marker=MARKER)
    )
    return row.first() is not None


async def _report(conn) -> list[str]:
    out: list[str] = []
    for table, column in SCORE_COLUMNS:
        result = await conn.execute(
            text(f"SELECT COUNT(*), MIN({column}), MAX({column}) FROM {table}")  # noqa: S608
        )
        count, lo, hi = result.first()
        out.append(f"{table}.{column}: rows={count} range=[{lo}, {hi}]")
    return out


async def _apply(conn) -> None:
    for table, column in SCORE_COLUMNS:
        await conn.execute(
            text(f"UPDATE {table} SET {column} = {column} * :factor WHERE {column} IS NOT NULL")  # noqa: S608
            .bindparams(factor=FACTOR)
        )

    # Recompute the evidentiary chain, per employee, in creation order.
    rows = (
        await conn.execute(
            text(
                "SELECT id, organization_id, employee_id, evaluator_id, competency, "
                "prior_score, new_score, created_at, record_hash "
                "FROM evaluation_audit_logs ORDER BY employee_id, created_at, id"
            )
        )
    ).all()

    previous_employee = None
    prev_hash = None
    for row in rows:
        if row.employee_id != previous_employee:
            previous_employee = row.employee_id
            prev_hash = None
        new_hash = audit_record_hash(
            prev_hash,
            row.organization_id,
            row.employee_id,
            row.evaluator_id,
            row.competency,
            row.prior_score,
            row.new_score,
            row.created_at,
        )
        await conn.execute(
            text("UPDATE evaluation_audit_logs SET record_hash = :hash WHERE id = :id").bindparams(
                hash=new_hash, id=row.id
            )
        )
        prev_hash = new_hash

    await conn.execute(
        text(
            "INSERT INTO activity_logs (id, organization_id, actor_id, action, entity_type, "
            "detail, created_at) VALUES (:id, :org, NULL, :action, 'system', :detail, :at)"
        ).bindparams(
            id=__import__("uuid").uuid4(),
            org="acme-ph",
            action=MARKER,
            detail=f"score scale migrated 1.0-5.0 -> 0-100, factor {FACTOR}",
            # Bound rather than NOW(): the script must run on SQLite and PostgreSQL.
            at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        )
    )


async def main(apply: bool, allow_sqlite: bool) -> int:
    url = get_settings().database_url
    if apply and not allow_sqlite and url.startswith("sqlite"):
        print(
            "REFUSING: --apply resolved to a SQLite database "
            f"({url}).\nSet DATABASE_URL to the target database, or pass "
            "--allow-sqlite if you really mean this local file.",
            file=sys.stderr,
        )
        return 2
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        if await _already_done(conn):
            print("already migrated (marker present) - nothing to do")
            return 0
        for line in await _report(conn):
            print(line)
        if not apply:
            print("\n--check only. Re-run with --apply inside a maintenance window.")
            return 0
        await _apply(conn)
        print("\napplied.")
    await engine.dispose()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="perform the migration")
    parser.add_argument(
        "--check", action="store_true", help="report only (the default)"
    )
    parser.add_argument(
        "--allow-sqlite",
        action="store_true",
        help="permit --apply against a SQLite file (local testing only)",
    )
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.apply, args.allow_sqlite)))
