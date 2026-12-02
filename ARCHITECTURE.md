# ARCHITECTURE.md: Performa

What the system is, and the single source of truth for its values (model IDs, competency IDs, milestone days, the 80 / 100 standard). Rules about these values, RBAC, and how to work live in `AGENTS.md`. If a rule here conflicts with `AGENTS.md`, `AGENTS.md` wins and you report it.

---

## 1. Stack

| Layer | Choice |
|---|---|
| Frontend | React 18 (Vite SPA), Tailwind CSS, Phosphor Icons, TanStack Query. Design tokens in `src/tokens.css` |
| Backend | Python 3.10+, FastAPI (async endpoints), SQLAlchemy 2.0 (async), Pydantic v2 |
| Database | SQLite (`aiosqlite`) for local dev; PostgreSQL (`asyncpg`) for production/staging via `DATABASE_URL` |
| Schema creation | `Base.metadata.create_all` on startup. Creates missing tables only; never alters existing ones |
| ML | scikit-learn Random Forest, loaded in memory |
| GenAI | Google Gemini API, async, temperature 0.0. Primary `gemini-3.6-flash`, fallback `gemini-3.1-flash-lite`, configured in `backend/gemini.py` |
| Auth | JWT Bearer tokens, 4 roles: `admin`, `employer`, `supervisor`, `probationary_employee` |

**Backend build.** The trained Random Forest (`backend/ml/models/rf_model.joblib`) is gitignored
(`.gitignore:10`), so no build starts from a clone that already contains it. Every build must produce it:
`python -m backend.ml.train` — deterministic, because `RANDOM_STATE` seeds the synthetic dataset, both splits
and the classifier. Render's Build Command is
`pip install -r backend/requirements.txt && python -m backend.ml.train`; the container image runs the same step
(`Dockerfile`). Without it, `risk-explanation`, `monthly-rollup` and the regularization recommendation all
answer `503 "AI risk model is unavailable"`. Guarded by `backend/tests/guardrails/test_model_artifact.py`.

---

## 2. Domain values (Philippine Labor Code Art. 296, per the manuscript)

- **Probation cap**: 180 calendar days from the start date, computed in `Asia/Manila`.
- **Automatic regularization**: an employee allowed to work past the 180-day cap is a regular employee by
  operation of law — Art. 296: *"An employee who is allowed to work after a probationary period shall be
  considered a regular employee."* No employer decision and no imputation is involved, so the app labels that
  state **"automatic regularization"** (`utils/status.js` `STAGE_LABEL.past`) and never "constructive".
  *(Written as "180-day cap" rather than the day-number form, because
  `test_docs_milestone_days_match_code` allows only the three review milestones in this section.)*
- **Review milestones**: Day 150 (Performance Appraisal), Day 165 (15-Day Written Notice Buffer), Day 178 (Critical 48h to Automatic Regularization). Each triggers an automated alert.
- **Regularizing standard**: **80 / 100** across the 5 core competencies.
- **Competencies (exactly 5)**:

| Identifier | Notes |
|---|---|
| `task_completion` | |
| `attendance_and_punctuality` | Evaluator rating score only. No biometric punch clocks, no leave requests |
| `communication_and_teamwork` | |
| `initiative_and_adaptability` | |
| `quality_of_work` | |

- **Competency status** (classifier output; the Random Forest is a learned *surrogate* that reproduces and explains it): Meets Expectations, Needs Improvement, Critical Gap.
- **Rubric templates (Employer-defined, per employee)**: `KpiRubric` remains the organization-wide
  default. An Employer may create named **rubric templates** (`kpi_templates` + `kpi_template_items`,
  `backend/routers/kpi_templates.py`) — one target and weight for each of the five competencies — and
  assign one to an individual employee (`probationary_employees.kpi_template_id`). A template sets
  each competency's target (0–100, `ge=0, le=100`) and weight (the five total at most 100%): owner
  decision 2026-10-31 removed the former 80 floor on targets. It can only re-target or re-weight the
  five: it can never add, remove, or rename a competency. A template
  assigned to any employee cannot be deleted (409), because that would silently move those employees
  back to the organization default and change the standard they are measured against. `scoring.py`
  resolves an employee's rubric as template-first, organization default otherwise.
- **Score scale**: every score is stored, judged, classified, audited, and displayed as a whole number
  **0–100**. There is no second scale and no conversion: `80` is the regularizing standard and `60` is the
  critical-gap floor. A supervisor types the score it stores, and every surface — rating page, scorecard,
  rollups, audit trail, PDF, CSV — prints that same number.
- **Regularization decision basis**: weekly ratings are aggregated into **monthly** scores for
  months 1–5 (`REGULARIZATION_REVIEW_MONTHS`, derived from the Day 150 milestone) — average within each
  month, then across months, exactly as the trend chart computes them — and that monthly profile is
  classified and passed to Gemini. A flat average across raw weekly ratings would weight months by how
  many ratings they hold and is not the documented method. Months after the review window never
  contribute, and the rationale receives the real date range (`period_label`), not a hardcoded month.
- **Two standing figures**: the employee record shows the **latest week** and the **months 1–5
  average** side by side, both labelled. The latest week alone must never be presented as "meets the
  standard", because the regularization decision is not derived from it.

---

## 3. Roles and tenancy

- Five roles (permission matrix in `AGENTS.md` §2). JWT Bearer on every protected endpoint; role and tenant checks happen server-side.
- The Admin manages tenant operations, so every query touching tenant data must be tenant-scoped. The tenant key and scoping mechanism are read from the code (§6c).
- **The Admin is tenant-scoped** (owner decision 2026-12-02): its account list, organization list, activity log, and any provisioning are limited to its own company. Cross-company provisioning is the Super Admin's job (§6a-9).
- **Super Admin sits above the tenants** (owner decision 2026-12-02, §6a-9). It has **no** `organization_id` — that column is `NULL` for this role only — and it never reads probationary-employee performance data. A company is a labelled `organizations` row: the Super Admin creates an account and types the company name, which reuses that row or creates it.

---

## 4. Intervention and decision pipeline

1. **Weekly ratings** per competency, entered by the Employer, or by a Supervisor for assigned direct reports only.
2. **Monthly rollup**: weekly scores average into one score per competency per month.
3. **Classification**: a learned **Random Forest surrogate** reproduces the deterministic Article 296 competency cascade. It emits one employee-level tier (Meets Expectations / Needs Improvement / Critical Gap); any competency scoring below 3.0 is separately flagged as a gap. The cascade is the authoritative classifier (legal determinism); the forest is a surrogate so that exact Shapley and permutation explanations can be computed over it (see `docs/XAI_METHODOLOGY.md`).
4. **Catalog mapping**: Needs Improvement and Critical Gap map deterministically to `backend/ml/training_catalog.json`. No model decides which interventions apply.
5. **Gemini generates ONLY**:
   - a 2-sentence performance summary, and
   - a 1-sentence rationale per catalog intervention.
   Gemini never selects, adds, removes, or reorders interventions.
6. **Fallback**: Gemini is never load-bearing. If it is unavailable — missing key or SDK, a timeout, repeated failures, or a response with no usable summary — the rollup is written with a **deterministic rule-based summary** built from the five competency averages, plus one rule-based rationale per catalog course. Saving is never blocked by Gemini. `monthly_summaries.summary_source` records which producer wrote the text (`gemini` or `rule_based`; `NULL` predates the column) and the UI labels rule-based text as such, so deterministic copy is never presented as AI output.
7. **Human in the loop**: interventions stay `pending_approval` until an Employer explicitly signs off.

---

## 5. Audit

Two separate logs. Never merge or remove either.

- **`/audits`: Evidentiary Labor Score Audit Trail.** Any score update writes an immutable record: evaluator ID, employee ID, prior score, new score, timestamp.
- **`/admin/activity`: Audit Log (IT System Activity Log).** Security and system activity for the Admin. The UI label is "Audit Log"; it is not the Evidentiary Labor Score Audit Trail below.

---

## 6. Open items

Agents: do not guess on anything in this section.

### 6a. Owner decisions (RESOLVED)

1. **Day-count convention**: the start date is **Day 0**; `days_elapsed = (manila_today() - start_date).days`.
   **Day 180** is the statutory cap (`day_180_date = start_date + 180`) and is still a valid probation day.
2. **The 80 standard**: the **capstone's immutable regularizing benchmark** — **80 / 100 across all 5
   competencies** defines the score bands, classification, and regularization basis (`default=80` in
   `backend/schemas.py`). Rubric **targets** are separate employer configuration: 0–100 per competency
   (`ge=0, le=100`), with the five weights totaling at most 100% (owner decision 2026-10-31 removed the
   former 80 floor on targets). The 0–100 scale replaced the earlier 1.0–5.0 scale on
   2026-10-23 (owner decision, adviser-flagged); stored scores were multiplied by 20 and the audit hash
   chain was recomputed in order, with the migration recorded in the system activity log.
3. **Admin access to performance data**: **none** (Manuscript Scope of the Study, as amended). Admin has no
   access to probationary-employee records, scorecards, evaluations, interventions, or the Evidentiary
   Labor Score Audit Trail; those are Employer/Supervisor/Employee only. Admin retains system/IT oversight
   (`/admin/*`, `/settings`, `/notifications`); the KPI rubric library is Employer/Supervisor only. Enforced in
   `backend/tests/test_rbac.py` and `backend/tests/guardrails/test_rbac_matrix.py`; see `AGENTS.md` §2.
4. **Deadline thresholds**: **Days 150, 165, and 178 are fixed statutory Article 296 milestones** and are
   **not configurable**. `GET /api/admin/settings` (`backend/routers/admin.py`) exposes `DEADLINE_THRESHOLDS`
   to the Admin for **oversight only** (non-configurable cutoffs).
5. **KPIs vs competencies**: exactly the **5 statutory competencies**. "KPI configuration" = setting the
   **weight** and **target (0–100)** for those 5, plus industry **template presets** (`docs/DECISIONS.md` J2).
   Arbitrary per-role KPIs are out of scope.
6. **Score corrections / audit**: any score change appends an **immutable** `EvaluationAuditLog` record
   (one per changed competency; no edit/delete path); monthly rollups **lock (HTTP 409)** once dispatched
   or acknowledged.

**Still open (owner to confirm):**

7. **Leftover code from earlier stack iterations**: list paths, or "none".
8. **Gemini temperature**: currently 0.0. Google's docs recommend leaving Gemini 3.x models at the default
   1.0, because lower values can cause looping or degraded output. Keep 0.0, or switch to the default and
   rely on code-side validation and stored outputs for reproducibility? Test on real prompts first. Do not
   change it unasked.

9. **Super Admin** (owner decision 2026-12-02) — **RESOLVED**: a **platform-level** role that sits above
   the tenants.
   - **Scope**: no `organization_id` (`NULL` for this role only). It provisions a company's **Admin**
     account and labels it with a company name; the name reuses an existing `organizations` row or creates
     one. There is **no separate company table** — a company is that label.
   - **May**: list every account on the platform, create an account (always role `admin`, i.e. a company's
     Admin), activate/deactivate an account, list organizations, and read the platform Activity Log.
   - **Never**: read employee records, scorecards, evaluations, interventions, or the Evidentiary Labor
     Score Audit Trail; manage KPI rubrics or system settings; take regularization/termination actions.
   - **Why it is not an Admin flag**: it is cross-tenant, and an Admin is defined by belonging to exactly one
     tenant. Keeping them separate keeps every Admin query tenant-scoped.
   - **Audit scope**: system-activity rows written by a Super Admin carry the affected company's slug; rows
     with no company (its own sign-in) carry the `platform` scope.

### 6b. Proposed defaults (ask before implementing; marked items are owner-resolved)

1. Audit record also stores competency and period; `prior score` is nullable for a first entry. — **RESOLVED** (owner-confirmed; implemented in `backend/models.py` `EvaluationAuditLog`, tested by `test_audit.py` 6b-1).
2. The audit row is written in the same DB transaction as the score update (both commit or neither). — **RESOLVED** (owner-confirmed; single commit in `backend/routers/evaluations.py:submit_weekly_rating`, tested by 6b-2).
3. No update/delete path for audit rows in app code, plus a DB-level block (permissions or trigger on PostgreSQL). — **RESOLVED** (owner-confirmed; dialect triggers in `backend/audit_immutability.py`, applied on `create_all` and by Alembic `0003_immutable_audit`; tested by 6b-3).
4. Every transition out of `pending_approval` has a server-side Employer role check.
5. Gemini output is validated in code (sentence count, non-empty). Invalid output is treated as a failure: save empty rationales and log it. Evaluator free text is untrusted input to the prompt.
6. Each generated summary records which model answered (primary vs fallback), since `gemini-flash-latest` is a moving alias.

### 6c. Facts to read from the code (report what you found; ask only if the code is ambiguous or contradicts itself)

- Tenant key and scoping mechanism
- Intervention status values beyond `pending_approval`
- Random Forest artifact path, feature column order, label encoding
- How `training_catalog.json` is keyed (competency + status to items)
- Schema change method (Alembic or manual SQL)
- Where the `/audits` and `/admin/activity` records are written

---

## 7. Generated snapshot

`docs/generated/architecture-snapshot.md` is generated from the code (schema, routes, environment variables, key paths) — never hand-edit it. Regenerate with:

```
python scripts/gen_architecture_snapshot.py
```

`backend/tests/guardrails/test_snapshot.py` fails if the committed snapshot is stale.
