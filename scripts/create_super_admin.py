"""Create (or repair) the platform Super Admin account.

Deliberately **not** ``backend/seed.py``: that resets the demo tenant. This script
touches exactly one row and leaves every other account alone, so it is safe to run
against production.

    python scripts/create_super_admin.py

The password is read from ``SUPERADMIN_PASSWORD``, or prompted for when the
variable is unset. It is never printed and never written to a file.

Prerequisites (`ARCHITECTURE.md` §6a-9), applied by Alembic ``0020_super_admin``:

    ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'super_admin';
    ALTER TABLE users ALTER COLUMN organization_id DROP NOT NULL;
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.exc import DBAPIError, IntegrityError  # noqa: E402

from backend.auth import get_password_hash  # noqa: E402
from backend.database import async_session_maker  # noqa: E402
from backend.models import User, UserRole  # noqa: E402

DEFAULT_EMAIL = "superadmin@performa.quest"
DEFAULT_NAME = "Platform Super Admin"
MIN_PASSWORD_LENGTH = 8

_MIGRATION_HINT = (
    "The database is not ready for this role. Run these first, in this order:\n"
    "  ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'super_admin';\n"
    "  ALTER TABLE users ALTER COLUMN organization_id DROP NOT NULL;\n"
    "(or: python -m alembic upgrade head)"
)


def _resolve_password(provided: str | None) -> str:
    """Password from the flag, then the environment, then a prompt."""
    password = (provided or os.environ.get("SUPERADMIN_PASSWORD") or "").strip()
    if password:
        return password
    first = getpass.getpass("Super Admin password: ").strip()
    second = getpass.getpass("Repeat the password: ").strip()
    if first != second:
        raise SystemExit("Passwords do not match. Nothing was changed.")
    return first


async def create_super_admin(
    *, email: str, password: str, full_name: str, reset_password: bool
) -> int:
    """Insert the account, or report that it already exists."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SystemExit(
            f"The password must be at least {MIN_PASSWORD_LENGTH} characters. Nothing was changed."
        )

    async with async_session_maker() as session:
        existing = (
            await session.execute(select(User).where(User.email == email))
        ).scalar_one_or_none()

        if existing is not None:
            if existing.role != UserRole.SUPER_ADMIN:
                print(
                    f"Refusing: {email} already exists with role '{existing.role.value}'. "
                    "Pick another address with --email."
                )
                return 2
            if not reset_password:
                print(f"{email} already exists as a Super Admin. Nothing to do.")
                return 0
            existing.hashed_password = get_password_hash(password)
            existing.is_active = True
            existing.email_verified = True
            await session.commit()
            print(f"Password reset for the existing Super Admin {email}.")
            return 0

        session.add(
            User(
                email=email,
                hashed_password=get_password_hash(password),
                full_name=full_name,
                role=UserRole.SUPER_ADMIN,
                # A Super Admin belongs to no company (§6a-9).
                organization_id=None,
                is_active=True,
                email_verified=True,
            )
        )
        try:
            await session.commit()
        except (IntegrityError, DBAPIError) as exc:
            await session.rollback()
            print(f"Could not create the account: {exc.orig if hasattr(exc, 'orig') else exc}")
            print(_MIGRATION_HINT)
            return 1

        print(f"Created the platform Super Admin {email}.")
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create the platform Super Admin without resetting any tenant."
    )
    parser.add_argument("--email", default=DEFAULT_EMAIL)
    parser.add_argument("--full-name", default=DEFAULT_NAME)
    parser.add_argument(
        "--password",
        default=None,
        help="Prefer SUPERADMIN_PASSWORD; this flag is for scripted environments.",
    )
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="If the account exists, set this password instead of doing nothing.",
    )
    args = parser.parse_args(argv)

    password = _resolve_password(args.password)
    return asyncio.run(
        create_super_admin(
            email=args.email.strip().lower(),
            password=password,
            full_name=args.full_name.strip() or DEFAULT_NAME,
            reset_password=args.reset_password,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
