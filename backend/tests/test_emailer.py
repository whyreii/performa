"""Unit tests for provider-based email delivery (no network)."""
from __future__ import annotations

import pytest

from backend import emailer


class _Settings:
    def __init__(self, **kw):
        self.email_provider = kw.get("email_provider")
        self.email_from = kw.get("email_from")
        self.app_base_url = kw.get("app_base_url")
        self.sendgrid_api_key = kw.get("sendgrid_api_key")
        self.resend_api_key = kw.get("resend_api_key")
        self.smtp_host = kw.get("smtp_host")
        self.smtp_from = kw.get("smtp_from")
        self.smtp_user = kw.get("smtp_user")
        # Extended for the SMTP delivery tests below.
        self.smtp_port = kw.get("smtp_port", 587)
        self.smtp_password = kw.get("smtp_password")
        self.smtp_ssl = kw.get("smtp_ssl", False)
        self.smtp_starttls = kw.get("smtp_starttls", False)


def _patch(monkeypatch, **kw):
    monkeypatch.setattr(emailer, "get_settings", lambda: _Settings(**kw))


def test_render_includes_sign_in_link(monkeypatch):
    _patch(monkeypatch, app_base_url="https://app.performa.ph/")
    subject, body = emailer._render("ana@acme.com", "Ana", "Pw123456!", "Acme")
    assert subject == "Your Performa account credentials"
    assert "Sign in at https://app.performa.ph/login" in body
    assert "Temporary password: Pw123456!" in body


def test_render_omits_sign_in_link_without_base_url(monkeypatch):
    _patch(monkeypatch, app_base_url=None)
    _, body = emailer._render("ana@acme.com", "Ana", "Pw123456!", None)
    assert "Sign in at" not in body


@pytest.mark.parametrize(
    "kw, expected",
    [
        (dict(sendgrid_api_key="k"), "sendgrid"),
        (dict(resend_api_key="k"), "resend"),
        (dict(smtp_host="smtp.example.com"), "smtp"),
        (dict(), "log"),
        (dict(email_provider="log", sendgrid_api_key="k"), "log"),
        (dict(email_provider="sendgrid"), "log"),  # forced, but no key
    ],
)
def test_resolve_provider(monkeypatch, kw, expected):
    _patch(monkeypatch, **kw)
    assert emailer._resolve_provider() == expected


def test_sendgrid_payload(monkeypatch):
    _patch(
        monkeypatch,
        sendgrid_api_key="k",
        email_from="Performa <no-reply@acme.ph>",
        app_base_url=None,
    )
    payload = emailer._sendgrid_payload("ana@acme.com", "Ana", "Pw123456!", "Acme")
    assert payload["personalizations"][0]["to"][0]["email"] == "ana@acme.com"
    assert payload["from"] == {"email": "no-reply@acme.ph", "name": "Performa"}
    assert payload["content"][0]["type"] == "text/plain"
    assert "Temporary password: Pw123456!" in payload["content"][0]["value"]


def test_sender_defaults(monkeypatch):
    _patch(monkeypatch)
    assert emailer._sender() == ("no-reply@performa.local", "Performa")


def test_render_milestone_includes_dashboard_link(monkeypatch):
    _patch(monkeypatch, app_base_url="https://app.performa.ph/")
    subject, body = emailer._render_milestone("Cecile", "Ana Urgent", 178, "Final milestone")
    assert "Ana Urgent" in subject and "Day 178" in subject
    assert "Ana Urgent has reached the Day 178 milestone" in body
    assert "Open the dashboard: https://app.performa.ph/dashboard" in body


def test_render_reset_includes_link_and_ttl(monkeypatch):
    _patch(monkeypatch)
    subject, body = emailer._render_reset("Ana", "https://app.performa.ph/reset-password?token=x", 30)
    assert subject == "Reset your Performa password"
    assert "https://app.performa.ph/reset-password?token=x" in body
    assert "valid for 30 minutes" in body


# ---------------------------------------------------------------------------
# Provider delivery paths. This is the code that actually talks to a provider,
# and it was the least-covered part of the module. The Resend path in particular
# is what broke in production: the credentials email silently fell back to
# logging because the API key was never set.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kw, expected",
    [
        (dict(email_provider="resend", resend_api_key="k"), "resend"),
        (dict(email_provider="resend"), "log"),  # forced, but no key
        (dict(email_provider="smtp", smtp_host="smtp.example.com"), "smtp"),
        (dict(email_provider="smtp"), "log"),  # forced, but no host
        (dict(email_provider="Resend", resend_api_key="k"), "resend"),  # case-insensitive
    ],
)
def test_resolve_provider_forced_paths(monkeypatch, kw, expected):
    _patch(monkeypatch, **kw)
    assert emailer._resolve_provider() == expected


def test_resend_payload_shape(monkeypatch):
    _patch(
        monkeypatch,
        resend_api_key="k",
        email_from="Performa <no-reply@acme.ph>",
        app_base_url=None,
    )
    payload = emailer._resend_payload("ana@acme.com", "Ana", "Pw123456!", "Acme")
    assert payload["from"] == "Performa <no-reply@acme.ph>"
    assert payload["to"] == ["ana@acme.com"]
    assert "Temporary password: Pw123456!" in payload["text"]


class _FakeResponse:
    def __init__(self, status_code: int, text: str = ""):
        self.status_code = status_code
        self.text = text


class _FakeAsyncClient:
    """Stands in for httpx.AsyncClient so no test touches the network."""

    def __init__(self, response):
        self._response = response
        self.posts: list[dict] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, headers=None, json=None):
        self.posts.append({"url": url, "headers": headers, "json": json})
        return self._response


def _fake_http(monkeypatch, response):
    client = _FakeAsyncClient(response)
    monkeypatch.setattr(emailer.httpx, "AsyncClient", lambda **kw: client)
    return client


@pytest.mark.asyncio
async def test_post_json_reports_success_and_failure(monkeypatch):
    _fake_http(monkeypatch, _FakeResponse(202))
    assert await emailer._post_json("https://x", {}, {}) == (True, "")

    _fake_http(monkeypatch, _FakeResponse(401, "bad key"))
    ok, detail = await emailer._post_json("https://x", {}, {})
    assert ok is False
    assert "401" in detail and "bad key" in detail


@pytest.mark.asyncio
async def test_send_resend_authorises_and_reports(monkeypatch):
    _patch(monkeypatch, resend_api_key="re_test", email_from="Performa <no-reply@acme.ph>")
    client = _fake_http(monkeypatch, _FakeResponse(200))

    assert await emailer._send_resend("ana@acme.com", "Hi", "Body") is True
    assert client.posts[0]["url"] == emailer._RESEND_URL
    assert client.posts[0]["headers"]["Authorization"] == "Bearer re_test"

    _fake_http(monkeypatch, _FakeResponse(403, "domain not verified"))
    assert await emailer._send_resend("ana@acme.com", "Hi", "Body") is False


@pytest.mark.asyncio
async def test_send_sendgrid_authorises(monkeypatch):
    _patch(monkeypatch, sendgrid_api_key="sg_test", email_from="no-reply@acme.ph")
    client = _fake_http(monkeypatch, _FakeResponse(202))

    assert await emailer._send_sendgrid("ana@acme.com", "Hi", "Body") is True
    assert client.posts[0]["url"] == emailer._SENDGRID_URL
    assert client.posts[0]["headers"]["Authorization"] == "Bearer sg_test"


class _FakeSMTP:
    """Records what the SMTP sender did, without opening a socket."""

    instances: list["_FakeSMTP"] = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port
        self.started_tls = False
        self.logged_in = None
        self.sent: list = []
        _FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.started_tls = True

    def login(self, user, password):
        self.logged_in = (user, password)

    def send_message(self, message):
        self.sent.append(message)


def test_smtp_without_a_host_refuses(monkeypatch):
    _patch(monkeypatch, email_provider="smtp")
    assert emailer._send_smtp_sync("ana@acme.com", "Hi", "Body") is False


def test_smtp_sends_over_starttls_and_logs_in(monkeypatch):
    _FakeSMTP.instances = []
    monkeypatch.setattr(emailer.smtplib, "SMTP", _FakeSMTP)
    _patch(
        monkeypatch,
        email_provider="smtp",
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_user="u",
        smtp_password="p",
        smtp_starttls=True,
        smtp_from="no-reply@acme.ph",
    )

    assert emailer._send_smtp_sync("ana@acme.com", "Subject", "Body") is True
    client = _FakeSMTP.instances[-1]
    assert (client.host, client.port) == ("smtp.example.com", 587)
    assert client.started_tls is True
    assert client.logged_in == ("u", "p")
    assert client.sent[0]["To"] == "ana@acme.com"
    assert client.sent[0]["Subject"] == "Subject"


def test_smtp_uses_ssl_and_skips_starttls(monkeypatch):
    _FakeSMTP.instances = []
    monkeypatch.setattr(emailer.smtplib, "SMTP_SSL", _FakeSMTP)
    _patch(
        monkeypatch,
        email_provider="smtp",
        smtp_host="smtp.example.com",
        smtp_ssl=True,
        smtp_starttls=True,  # must be ignored over an already-encrypted socket
        smtp_from="no-reply@acme.ph",
    )

    assert emailer._send_smtp_sync("ana@acme.com", "Subject", "Body") is True
    assert _FakeSMTP.instances[-1].started_tls is False


def test_smtp_failure_is_reported_not_raised(monkeypatch):
    class _Boom(_FakeSMTP):
        def send_message(self, message):
            raise OSError("connection refused")

    monkeypatch.setattr(emailer.smtplib, "SMTP", _Boom)
    _patch(monkeypatch, email_provider="smtp", smtp_host="smtp.example.com")

    assert emailer._send_smtp_sync("ana@acme.com", "Hi", "Body") is False


@pytest.mark.asyncio
async def test_deliver_dispatches_to_resend(monkeypatch):
    _patch(monkeypatch, email_provider="resend", resend_api_key="re_test")
    sent: list = []

    async def _fake(to_email, subject, body):
        sent.append((to_email, subject, body))
        return True

    monkeypatch.setattr(emailer, "_send_resend", _fake)
    assert await emailer._deliver("ana@acme.com", "Hi", "Body") is True
    assert sent == [("ana@acme.com", "Hi", "Body")]


@pytest.mark.asyncio
async def test_deliver_never_raises_when_a_provider_breaks(monkeypatch):
    """Delivery problems must not block the caller (reset / verify flows)."""
    _patch(monkeypatch, email_provider="resend", resend_api_key="re_test")

    async def _boom(to_email, subject, body):
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(emailer, "_send_resend", _boom)
    assert await emailer._deliver("ana@acme.com", "Hi", "Body") is False
