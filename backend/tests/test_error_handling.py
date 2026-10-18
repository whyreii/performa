"""The unhandled-exception handler must stay readable from the browser.

Starlette's ``ServerErrorMiddleware`` sits *outside* ``CORSMiddleware``, so a 500
produced by an unhandled exception never passes back through CORS. Without an
``Access-Control-Allow-Origin`` header the browser blocks the response and the
client can only report a generic "Network Error" — which hides the real failure
and is exactly what happened to report generation before the renderer was fixed.
"""
from __future__ import annotations

import pytest
from starlette.requests import Request

from backend.main import CORS_ORIGINS, unhandled_exception_handler


def _request(origin: str | None) -> Request:
    headers = [(b"origin", origin.encode())] if origin is not None else []
    return Request(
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
