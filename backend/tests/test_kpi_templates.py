"""Employer-defined KPI rubric templates, applied **per employee**.

`ARCHITECTURE.md` §2: a template is a named preset of the five statutory
competencies, selected for an individual employee. Targets are employer-set on
the 0–100 scale (owner decision 2026-10-31 removed the former 80 floor) and the
five weights may total at most 100%. An unassigned employee keeps the
organization default (`KpiRubric`).
"""
from __future__ import annotations

import pytest

from backend.ml.catalog import COMPETENCIES
from backend.tests.helpers import (
    ADMIN_EMAIL,
    EMPLOYER_EMAIL,
    SUPERVISOR_EMAIL,
    find_employee_id,
    login_user,
)


def _items(target: float = 80) -> list[dict]:
    return [
        {"competency": competency, "target_score": target, "weight": 0.20}
        for competency in COMPETENCIES
    ]


def _payload(name: str = "Field Ops", target: float = 80) -> dict:
    return {"name": name, "items": _items(target)}


async def _scorecard_targets(client, headers, employee_id: str) -> set[float]:
    response = await client.get(
        f"/api/evaluations/{employee_id}/scorecard", headers=headers
    )
    assert response.status_code == 200, response.text
    return {item["target"] for item in response.json()["competencies"]}


async def _employee_rubric(client, headers, employee_id: str) -> dict:
    response = await client.get(f"/api/employees/{employee_id}/rubric", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_employer_creates_a_template_and_supervisor_can_read_it(client):
    employer = await login_user(client, EMPLOYER_EMAIL)
    created = await client.post("/api/kpi-templates", headers=employer, json=_payload())
    assert created.status_code == 201, created.text

    body = created.json()
    assert body["name"] == "Field Ops"
    assert {item["competency"] for item in body["items"]} == set(COMPETENCIES)

    supervisor = await login_user(client, SUPERVISOR_EMAIL)
    listed = await client.get("/api/kpi-templates", headers=supervisor)
    assert listed.status_code == 200, listed.text
    assert [template["name"] for template in listed.json()] == ["Field Ops"]


@pytest.mark.asyncio
async def test_supervisor_cannot_create_a_template(client):
    supervisor = await login_user(client, SUPERVISOR_EMAIL)
    response = await client.post("/api/kpi-templates", headers=supervisor, json=_payload())
    assert response.status_code == 403, response.text


@pytest.mark.asyncio
async def test_duplicate_template_name_is_rejected(client):
    employer = await login_user(client, EMPLOYER_EMAIL)
    await client.post("/api/kpi-templates", headers=employer, json=_payload())
    again = await client.post("/api/kpi-templates", headers=employer, json=_payload())
    assert again.status_code == 409, again.text


@pytest.mark.asyncio
async def test_a_template_must_cover_the_five_and_stay_within_0_to_100(client):
    employer = await login_user(client, EMPLOYER_EMAIL)

    partial = {"name": "Partial", "items": _items()[:4]}
    assert (
        await client.post("/api/kpi-templates", headers=employer, json=partial)
    ).status_code == 422

    above_max = {"name": "Too High", "items": _items(target=101)}
    assert (
        await client.post("/api/kpi-templates", headers=employer, json=above_max)
    ).status_code == 422

    # Owner decision 2026-10-31: targets are 0-100, so a below-80 target is valid.
    below_standard = {"name": "Below standard", "items": _items(target=70)}
    accepted = await client.post(
        "/api/kpi-templates", headers=employer, json=below_standard
    )
    assert accepted.status_code == 201, accepted.text
    assert {item["target_score"] for item in accepted.json()["items"]} == {70}


@pytest.mark.asyncio
async def test_template_weights_cannot_exceed_one_hundred_percent(client):
    """A template's five weights may add up to 100%, never more."""
    employer = await login_user(client, EMPLOYER_EMAIL)

    overweight = {
        "name": "Overweight",
        "items": [
            {"competency": competency, "target_score": 80, "weight": 0.30}
            for competency in COMPETENCIES
        ],
    }
    rejected = await client.post("/api/kpi-templates", headers=employer, json=overweight)
    assert rejected.status_code == 422, rejected.text
    assert "100%" in rejected.text

    # Exactly 100% (five 20% shares) is still accepted.
    accepted = await client.post(
        "/api/kpi-templates", headers=employer, json=_payload("Exact")
    )
    assert accepted.status_code == 201, accepted.text


@pytest.mark.asyncio
async def test_an_assigned_template_changes_that_employees_target(client):
    """Per employee, not per org: only the assigned employee moves."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")
    maria_id = await find_employee_id(client, employer, "Maria Midterm")
    await client.post(
        f"/api/evaluations/{carlos_id}/weekly",
        headers=employer,
        json={competency: 84 for competency in COMPETENCIES},
    )
    await client.post(
        f"/api/evaluations/{maria_id}/weekly",
        headers=employer,
        json={competency: 84 for competency in COMPETENCIES},
    )

    assert await _scorecard_targets(client, employer, carlos_id) == {80}

    template = (
        await client.post(
            "/api/kpi-templates", headers=employer, json=_payload("Higher", 90)
        )
    ).json()
    assigned = await client.put(
        f"/api/employees/{carlos_id}/kpi-template",
        headers=employer,
        json={"template_id": template["id"]},
    )
    assert assigned.status_code == 200, assigned.text

    assert await _scorecard_targets(client, employer, carlos_id) == {90}
    # The organization default is untouched for everyone else.
    assert await _scorecard_targets(client, employer, maria_id) == {80}


@pytest.mark.asyncio
async def test_employee_rubric_reports_the_assigned_template(client):
    """The rating screen can read the same effective rubric the scorecard uses."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")

    default = await _employee_rubric(client, employer, carlos_id)
    assert default["kpi_template_id"] is None
    assert set(default["targets"]) == set(COMPETENCIES)
    assert set(default["targets"].values()) == {80}

    template = (
        await client.post(
            "/api/kpi-templates", headers=employer, json=_payload("Higher", 90)
        )
    ).json()
    await client.put(
        f"/api/employees/{carlos_id}/kpi-template",
        headers=employer,
        json={"template_id": template["id"]},
    )

    assigned = await _employee_rubric(client, employer, carlos_id)
    assert assigned["kpi_template_id"] == template["id"]
    assert set(assigned["targets"].values()) == {90}

    # The assigned supervisor reads the same effective rubric; the Admin cannot.
    supervisor = await login_user(client, SUPERVISOR_EMAIL)
    assert set(
        (await _employee_rubric(client, supervisor, carlos_id))["targets"].values()
    ) == {90}
    admin = await login_user(client, ADMIN_EMAIL)
    denied = await client.get(f"/api/employees/{carlos_id}/rubric", headers=admin)
    assert denied.status_code == 403, denied.text


@pytest.mark.asyncio
async def test_employee_detail_reports_the_assigned_template_id(client):
    """The UI reads kpi_template_id from the employee payload to show the assignment."""
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")

    before = await client.get(f"/api/employees/{carlos_id}", headers=employer)
    assert before.status_code == 200, before.text
    assert before.json()["kpi_template_id"] is None

    template = (
        await client.post(
            "/api/kpi-templates", headers=employer, json=_payload("Field Ops")
        )
    ).json()
    await client.put(
        f"/api/employees/{carlos_id}/kpi-template",
        headers=employer,
        json={"template_id": template["id"]},
    )

    after = await client.get(f"/api/employees/{carlos_id}", headers=employer)
    assert after.status_code == 200, after.text
    assert after.json()["kpi_template_id"] == template["id"]


@pytest.mark.asyncio
async def test_clearing_the_assignment_restores_the_org_default(client):
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")
    await client.post(
        f"/api/evaluations/{carlos_id}/weekly",
        headers=employer,
        json={competency: 84 for competency in COMPETENCIES},
    )
    template = (
        await client.post(
            "/api/kpi-templates", headers=employer, json=_payload("Higher", 90)
        )
    ).json()
    await client.put(
        f"/api/employees/{carlos_id}/kpi-template",
        headers=employer,
        json={"template_id": template["id"]},
    )

    cleared = await client.put(
        f"/api/employees/{carlos_id}/kpi-template",
        headers=employer,
        json={"template_id": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert await _scorecard_targets(client, employer, carlos_id) == {80}


@pytest.mark.asyncio
async def test_an_unknown_template_cannot_be_assigned(client):
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")
    response = await client.put(
        f"/api/employees/{carlos_id}/kpi-template",
        headers=employer,
        json={"template_id": "00000000-0000-4000-8000-000000000000"},
    )
    assert response.status_code == 404, response.text


@pytest.mark.asyncio
async def test_deleting_a_template_is_refused_while_assigned(client):
    employer = await login_user(client, EMPLOYER_EMAIL)
    carlos_id = await find_employee_id(client, employer, "Carlos Early")
    template = (
        await client.post("/api/kpi-templates", headers=employer, json=_payload())
    ).json()
    await client.put(
        f"/api/employees/{carlos_id}/kpi-template",
        headers=employer,
        json={"template_id": template["id"]},
    )

    blocked = await client.delete(
        f"/api/kpi-templates/{template['id']}", headers=employer
    )
    assert blocked.status_code == 409, blocked.text

    await client.put(
        f"/api/employees/{carlos_id}/kpi-template",
        headers=employer,
        json={"template_id": None},
    )
    allowed = await client.delete(
        f"/api/kpi-templates/{template['id']}", headers=employer
    )
    assert allowed.status_code == 204, allowed.text
