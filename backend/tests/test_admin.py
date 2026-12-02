"""System Administrator, user management, and tenant oversight tests."""
from __future__ import annotations

import logging

import pytest

from backend.tests.helpers import (
    ADMIN_EMAIL,
    DEFAULT_PASSWORD,
    EMPLOYER_EMAIL,
    SUPER_ADMIN_EMAIL,
    SUPERVISOR_EMAIL,
    login_user,
)
from backend.config import get_settings


@pytest.mark.asyncio
async def test_supervisors_endpoint(client):
    """The supervisors endpoint returns only active supervisors for the tenant (Employer)."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    response = await client.get("/api/employees/supervisors", headers=employer)
    assert response.status_code == 200, response.text
    supervisors = response.json()
    assert len(supervisors) >= 1
    assert all(s["role"] == "supervisor" for s in supervisors)
    assert any(s["email"] == SUPERVISOR_EMAIL for s in supervisors)


@pytest.mark.asyncio
async def test_duplicate_email_returns_conflict(client):
    """Onboarding an employee or user with an already-registered email returns 409 Conflict."""
    admin = await login_user(client, ADMIN_EMAIL)
    admin_resp = await client.post(
        "/api/admin/users",
        headers=admin,
        json={
            "email": "supervisor@acme.com",
            "full_name": "Duplicate User",
            "password": DEFAULT_PASSWORD,
            "role": "supervisor",
        },
    )
    assert admin_resp.status_code == 409, admin_resp.text
    assert "already exists" in admin_resp.json()["detail"].lower()

    employer = await login_user(client, EMPLOYER_EMAIL)
    sup_resp = await client.get("/api/employees/supervisors", headers=employer)
    supervisor_id = sup_resp.json()[0]["id"]

    emp_resp = await client.post(
        "/api/employees/",
        headers=employer,
        json={
            "email": "emp1@acme.com",  # already seeded
            "full_name": "Conflict Employee",
            "department": "Engineering",
            "job_title": "Dev",
            "start_date": "2026-09-01",
            "supervisor_id": supervisor_id,
            "password": DEFAULT_PASSWORD,
        },
    )
    assert emp_resp.status_code == 409, emp_resp.text
    assert "already exists" in emp_resp.json()["detail"].lower()


@pytest.mark.asyncio
async def test_activity_log_records_and_is_admin_only(client):
    """System activity log records operational events and is restricted to administrators."""
    admin = await login_user(client, ADMIN_EMAIL)
    employer = await login_user(client, EMPLOYER_EMAIL)

    forbidden = await client.get("/api/admin/activity", headers=employer)
    assert forbidden.status_code == 403

    allowed = await client.get("/api/admin/activity", headers=admin)
    assert allowed.status_code == 200, allowed.text
    logs = allowed.json()
    assert isinstance(logs, list)
    assert any(entry["action"] == "auth.login" for entry in logs)
    assert any(entry.get("organization_name") == "Acme Philippines Corp." for entry in logs)


@pytest.mark.asyncio
async def test_admin_settings_and_reports(client):
    """Admin settings endpoint returns statutory deadline thresholds and KPI templates."""
    admin = await login_user(client, ADMIN_EMAIL)
    settings = await client.get("/api/admin/settings", headers=admin)
    assert settings.status_code == 200, settings.text
    data = settings.json()
    assert "deadline_thresholds" in data
    assert data["deadline_thresholds"]["day_150"] == 150
    assert "kpi_templates" in data
    # The create form previews the generated sign-in address from this value.
    assert data["account_email_domain"] == get_settings().account_email_domain


@pytest.mark.asyncio
async def test_admin_provisions_new_tenant_for_employer(client):
    """Creating an employer with a new organization name provisions an empty tenant."""
    admin = await login_user(client, ADMIN_EMAIL)
    created = await client.post(
        "/api/admin/users",
        headers=admin,
        json={
            "email": "owner@newco.ph",
            "full_name": "New Owner",
            "password": DEFAULT_PASSWORD,
            "role": "employer",
            "organization_name": "NewCo Philippines",
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["organization_id"] != "acme-ph"

    owner = await login_user(client, "owner@newco.ph")
    listing = await client.get("/api/employees/", headers=owner)
    assert listing.status_code == 200, listing.text
    assert listing.json() == [], "a provisioned tenant must start empty"

    me = await client.get("/api/auth/me", headers=owner)
    assert me.json()["organization_name"] == "NewCo Philippines"

    # The platform administrator can see the provisioned account.
    users = await client.get("/api/admin/users", headers=admin)
    assert any(u["email"] == "owner@newco.ph" for u in users.json())


@pytest.mark.asyncio
async def test_admin_reuses_existing_tenant_by_name(client):
    """Naming an existing organization assigns the account to that tenant."""
    admin = await login_user(client, ADMIN_EMAIL)
    created = await client.post(
        "/api/admin/users",
        headers=admin,
        json={
            "email": "second.supervisor@acme.com",
            "full_name": "Second Supervisor",
            "password": DEFAULT_PASSWORD,
            "role": "supervisor",
            "organization_name": "Acme Philippines Corp.",
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["organization_id"] == "acme-ph"


@pytest.mark.asyncio
async def test_admin_create_without_password_sends_an_invite(client, caplog):
    """No password is generated: the account is unusable until the invite is accepted."""
    admin = await login_user(client, ADMIN_EMAIL)
    with caplog.at_level(logging.WARNING):
        created = await client.post(
            "/api/admin/users",
            headers=admin,
            json={
                "email": "auto.credentials@acme.com",
                "full_name": "Auto Credentials",
                "role": "supervisor",
            },
        )
    assert created.status_code == 201, created.text
    assert "password" not in created.json()

    # The invitation goes to the supplied address and carries a set-password link.
    assert "auto.credentials@acme.com" in caplog.text
    assert "Set your Performa password" in caplog.text

    # The old shared default must NOT authenticate on the new account.
    guess = await client.post(
        "/api/auth/login",
        data={"username": "auto.credentials@acme.com", "password": DEFAULT_PASSWORD},
    )
    assert guess.status_code == 401


@pytest.mark.asyncio
async def test_admin_can_list_organizations(client):
    """The organization list is Admin-only and returns tenant name + slug."""
    admin = await login_user(client, ADMIN_EMAIL)
    employer = await login_user(client, EMPLOYER_EMAIL)

    forbidden = await client.get("/api/admin/organizations", headers=employer)
    assert forbidden.status_code == 403

    allowed = await client.get("/api/admin/organizations", headers=admin)
    assert allowed.status_code == 200, allowed.text
    slugs = {org["slug"] for org in allowed.json()}
    assert "acme-ph" in slugs


@pytest.mark.asyncio
async def test_admin_creates_employee_with_its_profile(client):
    """Creating a probationary employee account also creates its employee record,
    in the pending state, so the account appears on the employer side immediately
    but the 180-day clock has not started."""
    admin = await login_user(client, ADMIN_EMAIL)
    created = await client.post(
        "/api/admin/users",
        headers=admin,
        json={
            "email": "admin.made.employee@acme.com",
            "full_name": "Admin Made Employee",
            "role": "probationary_employee",
            "job_title": "Support Associate",
            "department": "Operations",
        },
    )
    assert created.status_code == 201, created.text

    employer = await login_user(client, EMPLOYER_EMAIL)
    roster = await client.get("/api/employees/", headers=employer)
    assert roster.status_code == 200, roster.text
    match = [
        e for e in roster.json() if e["user"]["email"] == "admin.made.employee@acme.com"
    ]
    assert match, "the admin-created employee must appear in the employer roster"
    assert match[0]["status"] == "pending"
    assert match[0]["start_date"] is None
    assert match[0]["department"] == "Operations"


@pytest.mark.asyncio
async def test_admin_employee_account_requires_hr_fields(client):
    """An employee account without a job title or department is rejected."""
    admin = await login_user(client, ADMIN_EMAIL)
    missing = await client.post(
        "/api/admin/users",
        headers=admin,
        json={
            "email": "no.fields@acme.com",
            "full_name": "No Fields",
            "role": "probationary_employee",
        },
    )
    assert missing.status_code == 400, missing.text
    assert "job_title" in missing.json()["detail"]


@pytest.mark.asyncio
async def test_admin_create_uses_name_parts_and_generates_email(client, caplog):
    """Name parts produce a joined name, a generated sign-in address and a real inbox."""
    import logging

    from backend.config import get_settings

    admin = await login_user(client, ADMIN_EMAIL)
    with caplog.at_level(logging.WARNING):
        created = await client.post(
            "/api/admin/users",
            headers=admin,
            json={
                "first_name": "Maria",
                "middle_name": "Reyes",
                "last_name": "Santos",
                "contact_email": "maria.personal@example.com",
                "role": "supervisor",
            },
        )
    assert created.status_code == 201, created.text
    body = created.json()

    domain = get_settings().account_email_domain
    assert body["email"] == f"maria.santos@{domain}"
    assert body["contact_email"] == "maria.personal@example.com"
    assert body["full_name"] == "Maria Reyes Santos"
    assert body["first_name"] == "Maria"
    assert body["middle_name"] == "Reyes"
    assert body["last_name"] == "Santos"

    # The temporary password goes to the real inbox, not the generated address.
    assert "maria.personal@example.com" in caplog.text


@pytest.mark.asyncio
async def test_admin_create_requires_contact_email_for_generated_address(client):
    """A generated sign-in address cannot receive mail, so a real inbox is required."""
    admin = await login_user(client, ADMIN_EMAIL)
    missing = await client.post(
        "/api/admin/users",
        headers=admin,
        json={
            "first_name": "Maria",
            "middle_name": "Reyes",
            "last_name": "Santos",
            "role": "supervisor",
        },
    )
    assert missing.status_code == 422, missing.text
    assert "contact_email" in missing.text


@pytest.mark.asyncio
async def test_admin_create_requires_middle_name(client):
    """All three name parts are required; a missing middle name is rejected."""
    admin = await login_user(client, ADMIN_EMAIL)
    missing = await client.post(
        "/api/admin/users",
        headers=admin,
        json={
            "first_name": "Maria",
            "last_name": "Santos",
            "contact_email": "maria.personal@example.com",
            "role": "supervisor",
        },
    )
    assert missing.status_code == 422, missing.text

    blank = await client.post(
        "/api/admin/users",
        headers=admin,
        json={
            "first_name": "Maria",
            "middle_name": "   ",
            "last_name": "Santos",
            "contact_email": "maria.personal@example.com",
            "role": "supervisor",
        },
    )
    assert blank.status_code == 422, blank.text


@pytest.mark.asyncio
async def test_admin_generated_email_dedupes_with_numeric_suffix(client):
    """A repeated first/last name gets a numbered local part, not a 409."""
    from backend.config import get_settings

    admin = await login_user(client, ADMIN_EMAIL)
    payload = {
        "first_name": "Maria",
        "middle_name": "Reyes",
        "last_name": "Santos",
        "contact_email": "maria.personal@example.com",
        "role": "supervisor",
    }
    first = await client.post("/api/admin/users", headers=admin, json=payload)
    second = await client.post(
        "/api/admin/users",
        headers=admin,
        json={**payload, "middle_name": "Cruz"},
    )
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text

    domain = get_settings().account_email_domain
    assert first.json()["email"] == f"maria.santos@{domain}"
    assert second.json()["email"] == f"maria.santos2@{domain}"


@pytest.mark.asyncio
async def test_employer_assigns_pending_employee_starts_clock(client):
    """Assignment sets the start date and activates the record; the clock starts there."""
    admin = await login_user(client, ADMIN_EMAIL)
    await client.post(
        "/api/admin/users",
        headers=admin,
        json={
            "email": "assign.me@acme.com",
            "full_name": "Assign Me",
            "role": "probationary_employee",
            "job_title": "Analyst",
            "department": "Operations",
        },
    )

    employer = await login_user(client, EMPLOYER_EMAIL)
    roster = await client.get("/api/employees/", headers=employer)
    employee = next(
        e for e in roster.json() if e["user"]["email"] == "assign.me@acme.com"
    )
    assert employee["status"] == "pending"

    assigned = await client.patch(
        f"/api/employees/{employee['id']}/assign",
        headers=employer,
        json={"start_date": "2026-09-01"},
    )
    assert assigned.status_code == 200, assigned.text
    body = assigned.json()
    assert body["status"] == "active"
    assert body["start_date"] == "2026-09-01"
    assert body["day_180_date"] == "2027-02-28"  # 2026-09-01 + 180 days

    # A second assignment is rejected: the record is no longer pending.
    again = await client.patch(
        f"/api/employees/{employee['id']}/assign",
        headers=employer,
        json={"start_date": "2026-10-01"},
    )
    assert again.status_code == 409, again.text


@pytest.mark.asyncio
async def test_activity_log_filters_combine(client):
    """Audit Log filters narrow by action, actor, and inclusive Manila day range."""
    from backend.timeutils import manila_today

    admin = await login_user(client, ADMIN_EMAIL)
    await login_user(client, EMPLOYER_EMAIL)
    created = await client.post(
        "/api/admin/users",
        headers=admin,
        json={
            "email": "filter.probe@acme.com",
            "full_name": "Filter Probe",
            "password": DEFAULT_PASSWORD,
            "role": "supervisor",
        },
    )
    assert created.status_code == 201, created.text

    async def logs(**params):
        response = await client.get("/api/admin/activity", headers=admin, params=params)
        assert response.status_code == 200, response.text
        return response.json()

    # No params keeps the unfiltered listing.
    assert len(await logs()) > 1

    # Exact action key.
    logins = await logs(action="auth.login")
    assert logins and {entry["action"] for entry in logins} == {"auth.login"}

    # Actor display name (case-insensitive substring).
    by_name = await logs(user="system administrator")
    assert by_name
    assert all(
        "system administrator" in (entry["actor_name"] or "").lower()
        for entry in by_name
    )

    # Actor account id (exact UUID).
    me = (await client.get("/api/auth/me", headers=admin)).json()
    by_id = await logs(user=me["id"])
    assert by_id
    assert all(entry["actor_id"] == me["id"] for entry in by_id)

    # Filters combine freely.
    combined = await logs(action="user.create", user="System Administrator")
    assert len(combined) == 1, combined
    assert combined[0]["action"] == "user.create"
    assert combined[0]["entity_id"] == created.json()["id"]

    # Inclusive Asia/Manila day range; every entry above was just written.
    today = manila_today().isoformat()
    assert len(await logs(**{"from": today, "to": today})) == len(await logs())
    assert await logs(**{"to": "2020-01-01"}) == []
    assert await logs(**{"from": today, "action": "user.create"})

    # skip/limit survive the filters.
    assert len(await logs(limit=1)) == 1

    inverted = await client.get(
        "/api/admin/activity",
        headers=admin,
        params={"from": "2026-12-02", "to": "2026-12-01"},
    )
    assert inverted.status_code == 400, inverted.text


@pytest.mark.asyncio
async def test_platform_report_counts_accounts_not_performance(client):
    """Platform report: account totals plus per-company accounts/admins only."""
    from backend.database import async_session_maker
    from backend.models import Organization

    admin = await login_user(client, ADMIN_EMAIL)
    super_admin = await login_user(client, SUPER_ADMIN_EMAIL)
    employer = await login_user(client, EMPLOYER_EMAIL)

    async with async_session_maker() as session:
        session.add(Organization(name="Empty Workspace Inc.", slug="empty-workspace"))
        await session.commit()

    users = (await client.get("/api/admin/users", headers=admin)).json()
    organizations = (await client.get("/api/admin/organizations", headers=admin)).json()

    for headers in (admin, super_admin):
        response = await client.get("/api/admin/reports/platform", headers=headers)
        assert response.status_code == 200, response.text
        data = response.json()

        # Account data only: no employee/performance field may appear.
        assert set(data) == {
            "total_accounts",
            "active_accounts",
            "deactivated_accounts",
            "total_companies",
            "companies",
        }
        assert data["total_accounts"] == len(users)
        assert (
            data["active_accounts"] + data["deactivated_accounts"]
            == data["total_accounts"]
        )
        assert data["total_companies"] == len(organizations)

        assert all(
            set(company) == {
                "organization_id",
                "organization_name",
                "accounts",
                "admins",
            }
            for company in data["companies"]
        )
        acme = next(c for c in data["companies"] if c["organization_id"] == "acme-ph")
        assert acme["accounts"] == sum(
            1 for user in users if user["organization_id"] == "acme-ph"
        )
        assert acme["admins"] == sum(
            1
            for user in users
            if user["organization_id"] == "acme-ph" and user["role"] == "admin"
        )
        empty = next(
            c for c in data["companies"] if c["organization_id"] == "empty-workspace"
        )
        assert empty["accounts"] == 0
        assert empty["admins"] == 0

    denied = await client.get("/api/admin/reports/platform", headers=employer)
    assert denied.status_code == 403, denied.text


@pytest.mark.asyncio
async def test_platform_analytics_is_super_admin_only(client):
    """Four platform aggregates; a tenant Admin and Employer are refused."""
    from backend.timeutils import manila_today

    admin = await login_user(client, ADMIN_EMAIL)
    super_admin = await login_user(client, SUPER_ADMIN_EMAIL)
    employer = await login_user(client, EMPLOYER_EMAIL)

    for headers in (admin, employer):
        denied = await client.get("/api/admin/analytics", headers=headers)
        assert denied.status_code == 403, denied.text

    before = (await client.get("/api/admin/analytics", headers=super_admin)).json()
    assert set(before) == {"by_role", "by_status", "by_month", "by_company"}

    users = (await client.get("/api/admin/users", headers=admin)).json()
    report = (await client.get("/api/admin/reports/platform", headers=admin)).json()

    # by_status / by_role agree with the platform account report.
    assert before["by_status"] == {
        "active": report["active_accounts"],
        "deactivated": report["deactivated_accounts"],
    }
    assert sum(before["by_role"].values()) == report["total_accounts"]
    for role in ("admin", "employer", "supervisor", "probationary_employee"):
        assert role in before["by_role"]
    for role, count in before["by_role"].items():
        assert count == sum(1 for user in users if user["role"] == role)

    # by_month: the last six Manila months, oldest first, ending this month.
    current_month = manila_today().strftime("%Y-%m")
    months = [block["month"] for block in before["by_month"]]
    assert len(months) == 6
    assert months == sorted(months)
    assert months[-1] == current_month

    # by_company: at most 5, highest headcount first, matching the account list.
    assert len(before["by_company"]) <= 5
    headcounts = [company["accounts"] for company in before["by_company"]]
    assert headcounts == sorted(headcounts, reverse=True)
    acme = next(c for c in before["by_company"] if c["organization_id"] == "acme-ph")
    assert acme["accounts"] == sum(
        1 for user in users if user["organization_id"] == "acme-ph"
    )

    # A new account lands in this month and moves the live counts by exactly one.
    this_month_before = next(
        block["accounts"] for block in before["by_month"] if block["month"] == current_month
    )
    created = await client.post(
        "/api/admin/users",
        headers=admin,
        json={
            "email": "analytics.probe@acme.com",
            "full_name": "Analytics Probe",
            "password": DEFAULT_PASSWORD,
            "role": "supervisor",
        },
    )
    assert created.status_code == 201, created.text

    after = (await client.get("/api/admin/analytics", headers=super_admin)).json()
    assert after["by_status"]["active"] == before["by_status"]["active"] + 1
    assert after["by_role"]["supervisor"] == before["by_role"]["supervisor"] + 1
    this_month_after = next(
        block["accounts"] for block in after["by_month"] if block["month"] == current_month
    )
    assert this_month_after == this_month_before + 1
