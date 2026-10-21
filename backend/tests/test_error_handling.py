"""Error-path contract: what the browser can read, and with which status.

Two distinct failures, deliberately told apart:

* a **database outage** (suspended Neon compute, dropped socket) is *temporarily*
  unavailable — 503 + ``Retry-After`` tells the client to retry;
* an **unexpected exception** is a bug — 500, with a plain message and a short
  reference the user can quote.

Starlette's ``ServerErrorMiddleware`` sits *outside* ``CORSMiddleware``, so a 500
produced by the unhandled-exception handler never passes back through CORS. Without
the header the browser blocks the response and the client can only report a generic
"Network Error" — which hides the real failure and is exactly what happened to
report generation before the renderer was fixed. A *registered* handler (the 503
one) sits inside CORS and needs no manual header.
"""
from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy.exc import InterfaceError, OperationalError
from starlette.requests import Request

from backend.main import (
    CORS_ORIGINS,
    app,
    database_unavailable_handler,
    unhandled_exception_handler,
)


def _request(origin: str | None, request_id: uuid.UUID | None = None) -> Request:
    headers = [(b"origin", origin.encode())] if origin is not None else []
    request = Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 12345),
            "root_path": "",
            "path": "/api/reports",
            "query_string": b"",
            "headers": headers,
        }
    )
    request.state.request_id = request_id or uuid.uuid4()
    return request


def _operational_error() -> OperationalError:
    return OperationalError("SELECT 1", {}, Exception("connection refused"))


@pytest.mark.asyncio
async def test_500_echoes_an_allowed_origin():
    """A browser on an allowed origin must be able to read the error body."""
    origin = CORS_ORIGINS[0]
    response = await unhandled_exception_handler(_request(origin), RuntimeError("boom"))

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"
    assert response.headers["vary"] == "Origin"
    assert "request_id" in response.body.decode()


@pytest.mark.asyncio
async def test_500_does_not_echo_a_foreign_origin():
    """Only configured origins are echoed — the 500 must not open CORS up."""
    response = await unhandled_exception_handler(
        _request("https://evil.example"), RuntimeError("boom")
    )

    assert response.status_code == 500
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.asyncio
async def test_500_without_an_origin_is_unchanged():
    """A same-origin or non-browser request needs no CORS header."""
    response = await unhandled_exception_handler(_request(None), RuntimeError("boom"))

    assert response.status_code == 500
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.asyncio
async def test_handled_errors_carry_cors_headers_for_an_allowed_origin(client):
    """The ordinary error path must stay readable too.

    The 500 handler is covered above; this pins a raised HTTPException end to end
    so a future middleware reorder cannot silently drop the header.
    """
    allowed = CORS_ORIGINS[0]
    response = await client.get("/api/employees/", headers={"Origin": allowed})

    assert response.status_code == 401, response.text
    assert response.headers.get("access-control-allow-origin") == allowed
    assert response.headers.get("access-control-allow-credentials") == "true"


@pytest.mark.asyncio
async def test_handled_errors_do_not_echo_a_foreign_origin(client):
    """Only configured origins are echoed — an error must not open CORS up."""
    response = await client.get(
        "/api/employees/", headers={"Origin": "https://evil.example"}
    )

    assert response.status_code == 401, response.text
    assert "access-control-allow-origin" not in response.headers


# ---------------------------------------------------------------------------
# Database outages: temporarily unavailable, not a bug. 503 + Retry-After tells
# the client to retry, which keeps 500 meaning "something is actually broken".
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_database_outage_answers_503_with_retry_after():
    response = await database_unavailable_handler(_request(None), _operational_error())

    assert response.status_code == 503
    assert response.headers["retry-after"] == "5"
    body = json.loads(response.body)
    assert "try again" in body["detail"].lower()
    assert body["request_id"]


def test_the_connection_error_classes_are_registered():
    """The handler only runs if the classes are registered on the app."""
    assert OperationalError in app.exception_handlers
    assert InterfaceError in app.exception_handlers

    # IntegrityError must NOT live here: a duplicate KPI name is not an outage,
    # and reporting it as "temporarily unavailable" would be a lie.
    from sqlalchemy.exc import IntegrityError

    assert IntegrityError not in app.exception_handlers


@pytest.mark.asyncio
async def test_an_outage_through_the_app_is_503_and_keeps_cors(client):
    """A *registered* handler runs inside CORSMiddleware, so CORS is automatic."""
    from backend.database import get_db

    async def _broken_db():
        raise _operational_error()

    allowed = CORS_ORIGINS[0]
    app.dependency_overrides[get_db] = _broken_db
    try:
        response = await client.get("/api/employees/", headers={"Origin": allowed})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503, response.text
    assert response.headers["retry-after"] == "5"
    assert response.headers.get("access-control-allow-origin") == allowed


# ---------------------------------------------------------------------------
# The 500 body: plain, actionable, reportable — and silent about internals.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_500_message_is_plain_reportable_and_leaks_nothing():
    request_id = uuid.uuid4()
    response = await unhandled_exception_handler(
        _request(None, request_id=request_id), RuntimeError("boom")
    )
    detail = json.loads(response.body)["detail"]

    assert "went wrong" in detail.lower()
    assert "try again" in detail.lower()
    assert "contact your administrator" in detail.lower()
    # The short prefix, so the user's reference can be grepped in the request log.
    assert str(request_id)[:8] in detail

    # Nothing internal may reach the browser.
    for leak in ("traceback", "sqlalchemy", "asyncpg", "runtimeerror", "select "):
        assert leak not in detail.lower(), f"the 500 body leaked {leak!r}"


@pytest.mark.asyncio
async def test_the_500_message_drops_the_reference_when_there_is_no_request_id():
    """Never render 'quote reference None'."""
    request = _request(None)
    request.state.request_id = None

    response = await unhandled_exception_handler(request, RuntimeError("boom"))
    detail = json.loads(response.body)["detail"]

    assert "went wrong" in detail.lower()
    assert "reference" not in detail.lower()
    assert "None" not in detail
