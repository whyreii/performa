"""Read-only production smoke check.

Answers one question in seconds: **is the deployed API actually working?**

Every check is a GET (plus the login POST), so it is safe to run against
production at any time.

Why it exists: the deployed environment differs from the test suite in ways the
suite cannot see. The trained model is built at deploy time, the database is
PostgreSQL rather than SQLite, and the app sits behind a proxy. The 503 outage —
the Random Forest missing from the production build — passed the entire local
suite and was only found by calling the live API by hand.

Usage::

    python scripts/smoke_production.py
    python scripts/smoke_production.py --base-url http://localhost:8000

Environment overrides (defaults are the seeded demo accounts)::

    SMOKE_BASE_URL, SMOKE_EMAIL, SMOKE_PASSWORD

Exits 0 when every check passes, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

DEFAULT_BASE_URL = "https://api.performa.quest"
DEFAULT_EMAIL = "employer@acme.com"
DEFAULT_PASSWORD = "Password123!"
TIMEOUT_SECONDS = 60


def _call(
    method: str,
    url: str,
    *,
    body: Optional[bytes] = None,
    headers: Optional[dict[str, str]] = None,
    cookie: Optional[str] = None,
) -> tuple[int, bytes, Any]:
    """Return ``(status, body, headers)``; HTTP errors are returned, not raised."""
    request = urllib.request.Request(url, data=body, method=method)
    request.add_header("User-Agent", "performa-smoke")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    if cookie:
        request.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.status, response.read(), response.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers


def _json(body: bytes) -> Any:
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def _short(body: bytes, limit: int = 100) -> str:
    text = body.decode("utf-8", errors="replace").strip().replace("\n", " ")
    return text[:limit]


def _session_cookie(headers: Any) -> Optional[str]:
    raw = headers.get("set-cookie") if headers is not None else None
    return raw.split(";")[0] if raw else None


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read-only production smoke check.")
    parser.add_argument(
        "--base-url",
        default=os.getenv("SMOKE_BASE_URL", DEFAULT_BASE_URL),
        help=f"API base URL (default: {DEFAULT_BASE_URL})",
    )
    parser.add_argument(
        "--email",
        default=os.getenv("SMOKE_EMAIL", DEFAULT_EMAIL),
        help="Employer account to sign in with",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("SMOKE_PASSWORD", DEFAULT_PASSWORD),
        help="Password for that account",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    base = args.base_url.rstrip("/")
    checks: list[tuple[str, bool, str]] = []

    def record(name: str, ok: bool, detail: str) -> None:
        checks.append((name, ok, detail))

    # 1. Liveness — the database must be reachable from the deployed app.
    status, body, _ = _call("GET", f"{base}/health")
    health = _json(body) or {}
    record(
        "health",
        status == 200 and health.get("database") == "ok",
        f"{status} db={health.get('database')} ai={health.get('ai', 'unknown')}",
    )

    # 2. Authentication — cookie issuance is what every later check depends on.
    form = urllib.parse.urlencode(
        {"username": args.email, "password": args.password}
    ).encode()
    status, body, headers = _call(
        "POST",
        f"{base}/api/auth/login",
        body=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    cookie = _session_cookie(headers)
    record("login", status == 200 and bool(cookie), f"{status} cookie={'yes' if cookie else 'NO'}")
    if not cookie:
        return _report(base, checks)

    # 3. Tenant read — proves the session is accepted and scoping works.
    status, body, _ = _call("GET", f"{base}/api/employees/", cookie=cookie)
    employees = _json(body)
    employees = employees if isinstance(employees, list) else []
    record("employees list", status == 200, f"{status} {len(employees)} record(s)")

    # 4. The AI pipeline — the exact surface that 503'd when the model was missing
    #    from the production build. 404 (no ratings) is healthy; 503 is not.
    target = next((e for e in employees if isinstance(e, dict) and e.get("id")), None)
    if target is None:
        record("risk explanation", False, "no employee to probe")
    else:
        status, body, _ = _call(
            "GET", f"{base}/api/evaluations/{target['id']}/risk-explanation", cookie=cookie
        )
        payload = _json(body) or {}
        record(
            "risk explanation",
            status in (200, 404),
            f"{status} tier={payload.get('predicted_tier', '-')}",
        )

    # 5. Audit surface — the evidentiary trail must be readable and intact.
    if target is not None:
        status, body, _ = _call(
            "GET", f"{base}/api/evaluations/{target['id']}/audit-trail", cookie=cookie
        )
        record("audit trail", status == 200, f"{status}")

    # 6. Report library — a persisted read that exercises a different router.
    status, body, _ = _call("GET", f"{base}/api/reports", cookie=cookie)
    record("reports library", status == 200, f"{status}")

    return _report(base, checks)


def _report(base: str, checks: list[tuple[str, bool, str]]) -> int:
    width = max(len(name) for name, _, _ in checks)
    print(f"\nPerforma smoke check — {base}\n")
    for name, ok, detail in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {name:<{width}}  {detail}")
    failed = [name for name, ok, _ in checks if not ok]
    print()
    if failed:
        print(f"{len(failed)} of {len(checks)} checks FAILED: {', '.join(failed)}")
        return 1
    print(f"All {len(checks)} checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
