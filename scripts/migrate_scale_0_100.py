"""One-off: migrate every stored score from the 1.0-5.0 scale to 0-100.

Owner-approved on 2026-10-23 (ARCHITECTURE.md 6a-2). Every score column is
multiplied by 20, then the Evidentiary Labor Score Audit Trail hash chain is
recomputed so ``Verify integrity`` still passes, and a system activity entry
records the rewrite.

The chain has two columns per row — ``record_hash`` and ``prev_hash`` — and the
verifier compares both, so both are rewritten together in creation order.

Why the chain is recomputed rather than preserved: ``audit_record_hash`` includes
``prior_score``/``new_score`` at 4 decimals, so multiplying the stored values
invalidates every hash by construction. Leaving the old hashes would make the app
report the audit trail as tampered. The rewrite is therefore recorded, not hidden.

Usage::

    python scripts/migrate_scale_0_100.py --check             # report only
    python scripts/migrate_scale_0_100.py --apply             # scale + chain
    python scripts/migrate_scale_0_100.py --recompute-chain   # repair the chain only

``--recompute-chain`` exists for a database that was already scaled but whose
``prev_hash`` column was not rewritten. It never multiplies anything.
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
import uuid
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))

from backend.audit_chain import audit_record_hash  # noqa: E402
from backend.audit_immutability import (  # noqa: E402
    AUDIT_TABLE,
    AUDIT_TRIGGER_NO_UPDATE,
    statements_for,
)
from backend.config import Settings, get_settings  # noqa: E402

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


def _resolve_url() -> str:
    """Return a usable connection URL, asking for one if the env var is missing.

    The common failure is leaving ``DATABASE_URL`` as a placeholder or unset, which
    otherwise surfaces as an opaque SQLAlchemy parse error. Prompting keeps the
    value out of shell history and never echoes it.
    """
    configured = get_settings().database_url.strip()
    if configured.startswith(("postgresql", "postgres", "sqlite")):
        return configured

    print(
        "DATABASE_URL is not set in this terminal.\n"
        "Paste the full connection string (it starts with postgresql:// or postgres://)\n"
        "and press Enter. Nothing will be echoed."
    )
    entered = getpass.getpass("Connection string: ").strip().strip("'\"")
    return Settings(database_url=entered).database_url


async def _already_done(conn) -> bool:
    row = await conn.execute(
        text("SELECT 1 FROM activity_logs WHERE action = :marker LIMIT 1").bindparams(
            marker=MARKER
        )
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


async def _recompute_chain(conn) -> int:
    """Rewrite ``prev_hash`` and ``record_hash`` for every employee, in order."""
    rows = (
        await conn.execute(
            text(
                "SELECT id, organization_id, employee_id, evaluator_id, competency, "
                "prior_score, new_score, created_at "
                "FROM evaluation_audit_logs ORDER BY employee_id, created_at, id"
            )
        )
    ).all()

    employee = None
    running = None
    written = 0
    for row in rows:
        if row.employee_id != employee:
            employee = row.employee_id
            running = None
        # Raw SQL gives a str on SQLite and a datetime on PostgreSQL; the hash
        # normalises to UTC either way.
        created_at = row.created_at
        if isinstance(created_at, str):
            created_at = datetime.fromisoformat(created_at)
        digest = audit_record_hash(
            running,
            row.organization_id,
            row.employee_id,
            row.evaluator_id,
            row.competency,
            row.prior_score,
            row.new_score,
            created_at,
        )
        await conn.execute(
            text(
                "UPDATE evaluation_audit_logs SET record_hash = :digest, prev_hash = :prev "
                "WHERE id = :id"
            ).bindparams(digest=digest, prev=running, id=row.id)
        )
        running = digest
        written += 1
    return written


async def _with_trigger_disabled(conn, dialect: str, work) -> None:
    """Run ``work`` with the append-only UPDATE trigger off, then prove it is back.

    ``evaluation_audit_logs`` carries a BEFORE UPDATE trigger that rejects any
    rewrite (ARCHITECTURE.md §5). It is disabled inside this transaction and
    re-enabled in ``finally``, then verified before commit — a crash rolls the
    disable back with everything else, so no path leaves the table writable.
    """
    disabled = False
    outcome = None
    try:
        if dialect == "postgresql":
            await conn.execute(
                text(
                    f"ALTER TABLE {AUDIT_TABLE} DISABLE TRIGGER {AUDIT_TRIGGER_NO_UPDATE}"  # noqa: S608
                )
            )
            disabled = True
        elif dialect == "sqlite":
            await conn.execute(
                text(f"DROP TRIGGER IF EXISTS {AUDIT_TRIGGER_NO_UPDATE}")  # noqa: S608
            )
            disabled = True

        outcome = await work()
    finally:
        if disabled:
            if dialect == "postgresql":
                await conn.execute(
                    text(
                        f"ALTER TABLE {AUDIT_TABLE} ENABLE TRIGGER {AUDIT_TRIGGER_NO_UPDATE}"  # noqa: S608
                    )
                )
            else:
                # CREATE IF NOT EXISTS, so re-running both guards is safe.
                for statement in statements_for("sqlite"):
                    await conn.execute(text(statement))

    if dialect == "postgresql":
        state = (
            await conn.execute(
                text("SELECT tgenabled FROM pg_trigger WHERE tgname = :name").bindparams(
                    name=AUDIT_TRIGGER_NO_UPDATE
                )
            )
        ).scalar_one_or_none()
        # pg_trigger.tgenabled is "char"; asyncpg returns bytes, psycopg returns str.
        if isinstance(state, (bytes, bytearray)):
            state = state.decode()
        if state != "O":
            raise RuntimeError(
                "the audit immutability trigger is not re-enabled "
                f"(tgenabled={state!r}); aborting so the table is never left writable"
            )
    return outcome


async def _apply(conn, dialect: str) -> None:
    for table, column in SCORE_COLUMNS:
        if table == AUDIT_TABLE:
            continue
        await conn.execute(
            text(f"UPDATE {table} SET {column} = {column} * :factor WHERE {column} IS NOT NULL")  # noqa: S608
            .bindparams(factor=FACTOR)
        )

    async def scale_and_chain() -> None:
        for table, column in SCORE_COLUMNS:
            if table != AUDIT_TABLE:
                continue
            await conn.execute(
                text(f"UPDATE {table} SET {column} = {column} * :factor WHERE {column} IS NOT NULL")  # noqa: S608
                .bindparams(factor=FACTOR)
            )
        await _recompute_chain(conn)

    await _with_trigger_disabled(conn, dialect, scale_and_chain)

    await conn.execute(
        text(
            "INSERT INTO activity_logs (id, organization_id, actor_id, action, entity_type, "
            "detail, created_at) VALUES (:id, :org, NULL, :action, 'system', :detail, :at)"
        ).bindparams(
            id=uuid.uuid4(),
            org="acme-ph",
            action=MARKER,
            detail=f"score scale migrated 1.0-5.0 -> 0-100, factor {FACTOR}",
            # Bound rather than NOW(): must run on SQLite and PostgreSQL.
            at=datetime.now(timezone.utc),
        )
    )


async def main(apply: bool, allow_sqlite: bool, recompute: bool) -> int:
    url = _resolve_url()
    if not url.startswith(("postgresql", "sqlite")):
        print(
            "That does not look like a connection string. It should start with "
            "postgresql:// (copy it from Render -> Environment -> DATABASE_URL, "
            "or Neon -> Connect).",
            file=sys.stderr,
        )
        return 2
    if apply and not allow_sqlite and url.startswith("sqlite"):
        print(
            "REFUSING: --apply resolved to a SQLite database "
            f"({url}).\nSet DATABASE_URL to the target database, or pass "
            "--allow-sqlite if you really mean this local file.",
            file=sys.stderr,
        )
        return 2

    engine = create_async_engine(url)
    dialect = engine.dialect.name
    async with engine.begin() as conn:
        if recompute:
            written = await _with_trigger_disabled(
                conn, dialect, lambda: _recompute_chain(conn)
            )
            print(f"chain recomputed: {written} audit rows")
            return 0

        if await _already_done(conn):
            print("already migrated (marker present) - nothing to do")
            return 0
        for line in await _report(conn):
            print(line)
        if not apply:
            print("\n--check only. Re-run with --apply inside a maintenance window.")
            return 0
        await _apply(conn, dialect)
        print("\napplied.")
    await engine.dispose()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="perform the migration")
    parser.add_argument("--check", action="store_true", help="report only (the default)")
    parser.add_argument(
        "--recompute-chain",
        action="store_true",
        help="rewrite prev_hash/record_hash only; never multiplies scores",
    )
    parser.add_argument(
        "--allow-sqlite",
        action="store_true",
        help="permit --apply against a SQLite file (local testing only)",
    )
    args = parser.parse_args()
    raise SystemExit(
        asyncio.run(main(args.apply, args.allow_sqlite, args.recompute_chain))
    )
