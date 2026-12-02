"""KPI rubric configuration (targets and weights) per tenant.

Employers configure the target score and weight for each of the five fixed
competencies; employers and supervisors may view them. Defaults (target 80,
weight 0.20) are provisioned lazily per organization and can be reset.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record_activity
from ..auth import get_current_user, require_role, deny_super_admin
from ..database import get_db
from ..ml.catalog import COMPETENCIES
from ..models import ActivityLog, CompetencyEnum, KpiPresetOverride, KpiRubric, User, UserRole
from ..schemas import (
    ActivityLogResponse,
    KpiIndustryPresetUpdate,
    KpiRubricBulkUpsert,
    KpiRubricResponse,
    KpiRubricUpsert,
)

router = APIRouter(prefix="/api/kpi-rubrics", tags=["KPI Rubrics"], dependencies=[Depends(deny_super_admin)])

DEFAULT_TARGET = 80.0
DEFAULT_WEIGHT = 0.20

# Industry KPI template library (weights sum to 1.0 per template).
INDUSTRY_TEMPLATES: dict[str, dict[str, dict[str, float]]] = {
    "retail": {
        "task_completion": {"target_score": 80, "weight": 0.25},
        "attendance_and_punctuality": {"target_score": 80, "weight": 0.25},
        "communication_and_teamwork": {"target_score": 80, "weight": 0.20},
        "initiative_and_adaptability": {"target_score": 80, "weight": 0.10},
        "quality_of_work": {"target_score": 80, "weight": 0.20},
    },
    "bpo": {
        "task_completion": {"target_score": 80, "weight": 0.25},
        "attendance_and_punctuality": {"target_score": 80, "weight": 0.20},
        "communication_and_teamwork": {"target_score": 90, "weight": 0.25},
        "initiative_and_adaptability": {"target_score": 80, "weight": 0.10},
        "quality_of_work": {"target_score": 90, "weight": 0.20},
    },
    "food_service": {
        "task_completion": {"target_score": 80, "weight": 0.20},
        "attendance_and_punctuality": {"target_score": 80, "weight": 0.25},
        "communication_and_teamwork": {"target_score": 80, "weight": 0.20},
        "initiative_and_adaptability": {"target_score": 80, "weight": 0.15},
        "quality_of_work": {"target_score": 80, "weight": 0.20},
    },
    "logistics": {
        "task_completion": {"target_score": 80, "weight": 0.30},
        "attendance_and_punctuality": {"target_score": 80, "weight": 0.25},
        "communication_and_teamwork": {"target_score": 80, "weight": 0.15},
        "initiative_and_adaptability": {"target_score": 80, "weight": 0.10},
        "quality_of_work": {"target_score": 80, "weight": 0.20},
    },
    "construction": {
        "task_completion": {"target_score": 80, "weight": 0.25},
        "attendance_and_punctuality": {"target_score": 80, "weight": 0.25},
        "communication_and_teamwork": {"target_score": 80, "weight": 0.15},
        "initiative_and_adaptability": {"target_score": 80, "weight": 0.15},
        "quality_of_work": {"target_score": 90, "weight": 0.20},
    },
}


async def _ensure_defaults(db: AsyncSession, organization_id: str) -> list[KpiRubric]:
    """Return the tenant's rubrics, provisioning defaults on first access."""
    existing = list(
        (
            await db.execute(
                select(KpiRubric).where(KpiRubric.organization_id == organization_id)
            )
        )
        .scalars()
        .all()
    )
    if existing:
        return existing

    rows = [
        KpiRubric(
            organization_id=organization_id,
            competency=CompetencyEnum(competency),
            target_score=DEFAULT_TARGET,
            weight=DEFAULT_WEIGHT,
        )
        for competency in COMPETENCIES
    ]
    db.add_all(rows)
    await db.commit()
    for row in rows:
        await db.refresh(row)
    return rows


async def _preset_overrides(
    db: AsyncSession, organization_id: str
) -> dict[str, dict[str, dict[str, float]]]:
    """This tenant's edited copies of the built-in industry presets."""
    rows = (
        await db.execute(
            select(KpiPresetOverride).where(
                KpiPresetOverride.organization_id == organization_id
            )
        )
    ).scalars().all()
    overrides: dict[str, dict[str, dict[str, float]]] = {}
    for row in rows:
        try:
            parsed = json.loads(row.items)
        except (TypeError, ValueError):
            # A corrupt override must never break the picker: fall back to defaults.
            continue
        if isinstance(parsed, dict):
            overrides[row.preset_key] = parsed
    return overrides


def _merge_presets(
    overrides: dict[str, dict[str, dict[str, float]]],
) -> dict[str, dict[str, dict[str, float]]]:
    """The shared library with the tenant's edited presets swapped in."""
    merged: dict[str, dict[str, dict[str, float]]] = {
        key: {competency: dict(values) for competency, values in preset.items()}
        for key, preset in INDUSTRY_TEMPLATES.items()
    }
    for key, items in overrides.items():
        if key in merged:
            merged[key] = items
    return merged


@router.get("", response_model=list[KpiRubricResponse], summary="List KPI rubrics")
async def list_rubrics(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_role(UserRole.EMPLOYER, UserRole.SUPERVISOR)
    ),
) -> list[KpiRubric]:
    """Return the tenant's competency targets and weights."""
    return await _ensure_defaults(db, current_user.organization_id)


@router.get(
    "/history",
    response_model=list[ActivityLogResponse],
    summary="Recent KPI configuration changes (Employer)",
)
async def rubric_history(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.EMPLOYER)),
) -> list[ActivityLog]:
    """The tenant's recent KPI configuration changes, newest first."""
    rows = (
        await db.execute(
            select(ActivityLog)
            .where(
                ActivityLog.organization_id == current_user.organization_id,
                ActivityLog.action.like("kpi.%"),
            )
            .order_by(ActivityLog.created_at.desc())
            .limit(50)
        )
    ).scalars().all()
    return list(rows)


@router.get("/templates", summary="Industry KPI template library")
async def list_templates(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Return the built-in presets with this tenant's edits applied."""
    return _merge_presets(await _preset_overrides(db, current_user.organization_id))


@router.put(
    "/templates/{preset_key}",
    summary="Save this tenant's copy of an industry preset (Employer)",
)
async def update_industry_preset(
    preset_key: str,
    payload: KpiIndustryPresetUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.EMPLOYER)),
) -> dict:
    """Persist the employer's edits to one built-in industry preset.

    The library itself is shared and never mutated: the edited five targets and
    weights are stored per tenant, so re-selecting the preset returns their copy.
    """
    if preset_key not in INDUSTRY_TEMPLATES:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Preset not found"
        )

    items = {
        item.competency.value: {
            "target_score": float(item.target_score),
            "weight": float(item.weight),
        }
        for item in payload.items
    }
    row = (
        await db.execute(
            select(KpiPresetOverride).where(
                KpiPresetOverride.organization_id == current_user.organization_id,
                KpiPresetOverride.preset_key == preset_key,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        db.add(
            KpiPresetOverride(
                organization_id=current_user.organization_id,
                preset_key=preset_key,
                items=json.dumps(items),
            )
        )
    else:
        row.items = json.dumps(items)

    record_activity(
        db,
        organization_id=current_user.organization_id,
        actor=current_user,
        action="kpi.preset_update",
        entity_type="kpi_preset",
        detail=f"{preset_key}: {len(items)} competencies",
    )
    await db.commit()
    return items


@router.put(
    "/{competency}",
    response_model=KpiRubricResponse,
    summary="Set a competency's target and weight",
)
async def upsert_rubric(
    competency: CompetencyEnum,
    payload: KpiRubricUpsert,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.EMPLOYER)),
) -> KpiRubric:
    """Create or update the rubric for a single competency."""
    # Provision the tenant's defaults first so the total-weight guard always sees
    # the full five-row set; otherwise a first write on a fresh org would look
    # like an isolated row and a legitimate zero-weight write could be rejected.
    await _ensure_defaults(db, current_user.organization_id)

    # Scoring normalizes by the TOTAL weight (routers/evaluations.py), so a total
    # of 0 silently falls back to the unweighted mean and ignores the employer's
    # configuration. Reject any write that would leave the organization at 0.
    other_total = (
        await db.execute(
            select(func.sum(KpiRubric.weight)).where(
                KpiRubric.organization_id == current_user.organization_id,
                KpiRubric.competency != competency,
            )
        )
    ).scalar_one_or_none() or 0.0
    if float(other_total) + float(payload.weight) <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Total weight must be greater than 0 — at least one competency "
                "must keep a non-zero weight."
            ),
        )
    if float(other_total) + float(payload.weight) > 1.0 + 1e-9:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Total weight cannot exceed 100% — reduce this weight so the "
                "five competencies add up to 100% or less."
            ),
        )

    rubric = (
        await db.execute(
            select(KpiRubric).where(
                KpiRubric.organization_id == current_user.organization_id,
                KpiRubric.competency == competency,
            )
        )
    ).scalar_one_or_none()

    if rubric is None:
        rubric = KpiRubric(
            organization_id=current_user.organization_id,
            competency=competency,
            target_score=payload.target_score,
            weight=payload.weight,
        )
        db.add(rubric)
    else:
        rubric.target_score = payload.target_score
        rubric.weight = payload.weight

    record_activity(
        db,
        organization_id=current_user.organization_id,
        actor=current_user,
        action="kpi.update",
        entity_type="kpi_rubric",
        entity_id=rubric.id,
        detail=f"{competency.value}: target={payload.target_score} weight={payload.weight}",
    )
    await db.commit()
    await db.refresh(rubric)
    return rubric


@router.put(
    "",
    response_model=list[KpiRubricResponse],
    summary="Set several competency targets/weights atomically",
)
async def bulk_upsert_rubrics(
    payload: KpiRubricBulkUpsert,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.EMPLOYER)),
) -> list[KpiRubric]:
    """Apply a set of rubric changes in one transaction.

    The full set is validated before anything is written: if the resulting total
    weight would be 0 the request is rejected (422) and no row changes. This
    removes the half-applied saves and transient-zero rejections the
    five-parallel-PUT UI path could produce.
    """
    rows = {
        row.competency: row
        for row in await _ensure_defaults(db, current_user.organization_id)
    }

    proposed = {competency: float(row.weight) for competency, row in rows.items()}
    for item in payload.items:
        proposed[item.competency] = float(item.weight)
    if sum(proposed.values()) <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Total weight must be greater than 0 — at least one competency "
                "must keep a non-zero weight."
            ),
        )
    # Weights are percentages of one whole: the five together may not exceed
    # 100%. The epsilon absorbs binary float rounding on a legitimate 100.00%.
    if sum(proposed.values()) > 1.0 + 1e-9:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Total weight cannot exceed 100% — reduce the weights so they "
                "add up to 100% or less."
            ),
        )

    for item in payload.items:
        row = rows[item.competency]
        row.target_score = item.target_score
        row.weight = item.weight
    record_activity(
        db,
        organization_id=current_user.organization_id,
        actor=current_user,
        action="kpi.update",
        entity_type="kpi_rubric",
        detail=f"bulk save: {len(payload.items)} competencies",
    )
    await db.commit()
    for row in rows.values():
        await db.refresh(row)

    return [rows[CompetencyEnum(competency)] for competency in COMPETENCIES]


@router.post(
    "/reset",
    response_model=list[KpiRubricResponse],
    summary="Reset rubrics to platform defaults",
)
async def reset_rubrics(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.EMPLOYER)),
) -> list[KpiRubric]:
    """Delete the tenant's rubrics and re-provision the defaults."""
    await db.execute(
        delete(KpiRubric).where(KpiRubric.organization_id == current_user.organization_id)
    )
    await db.flush()
    rows = await _ensure_defaults(db, current_user.organization_id)
    record_activity(
        db,
        organization_id=current_user.organization_id,
        actor=current_user,
        action="kpi.reset",
        entity_type="kpi_rubric",
        detail="reset to platform defaults",
    )
    await db.commit()
    return rows


__all__ = ["router"]
