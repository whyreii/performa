import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { screen, fireEvent, waitFor, within } from '@testing-library/react';
import { Routes, Route } from 'react-router-dom';
import EmployeeDetail from './EmployeeDetail';
import { employeeApi, evaluationApi, kpiTemplateApi } from '../../api';
import { renderWithProviders } from '../../test/renderWithProviders';
import { employee, auditRows, scorecard, testUser } from '../../test/apiMock';

vi.mock('../../api', async () => (await import('../../test/apiMock')).createApiMock());

function renderDetail(role = 'employer') {
  return renderWithProviders(
    <Routes>
      <Route path="/employees/:id" element={<EmployeeDetail />} />
    </Routes>,
    { route: '/employees/e-1', user: testUser(role) }
  );
}

function primeHappyPath() {
  employeeApi.getById.mockResolvedValue(employee());
  evaluationApi.getAuditTrail.mockResolvedValue(auditRows());
  evaluationApi.getScorecard.mockResolvedValue(scorecard());
  evaluationApi.getTrend.mockResolvedValue([]);
  evaluationApi.getRiskExplanation.mockResolvedValue({
    predicted_tier: 'Meets Expectations',
    confidence: 0.9,
    probabilities: {},
    feature_importances: { task_completion: 0.5 },
    flagged_competencies: [],
    shap_values: {},
    shap_base_value: 0.1,
    shap_target_class: 'Meets Expectations',
    shap_risk_polarity: 'safe',
    permutation_importances: {},
    explanation_method: 'Exact Shapley',
  });
  evaluationApi.getRegularization.mockRejectedValue({ response: { status: 404 } });
  evaluationApi.listWeekly.mockResolvedValue([
    {
      id: 'w-1',
      evaluation_date: '2026-03-01',
      week_number: 1,
      evaluator_name: 'Supervisor Juan',
      overall_score: 4,
      remarks: 'Consistently strong delivery and clear communication.',
    },
  ]);
}

beforeEach(() => {
  localStorage.clear();
  vi.clearAllMocks();
  kpiTemplateApi.list.mockResolvedValue([]);
});

afterEach(() => {
  vi.unstubAllEnvs();
});

describe('EmployeeDetail', () => {
  it('shows Retry — never "no evaluations" — when the audit fetch fails', async () => {
    employeeApi.getById.mockResolvedValue(employee());
    evaluationApi.getAuditTrail.mockRejectedValue(new Error('down'));
    renderDetail();

    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument();
    expect(screen.queryByText('No evaluations yet')).not.toBeInTheDocument();

    const callsBefore = evaluationApi.getAuditTrail.mock.calls.length;
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await waitFor(() =>
      expect(evaluationApi.getAuditTrail.mock.calls.length).toBeGreaterThan(callsBefore)
    );
  });

  it('renders the scorecard and the ML feature-importance panel', async () => {
    primeHappyPath();
    renderDetail();
    expect(
      await screen.findByText(/Feature importance for legal defensibility/)
    ).toBeInTheDocument();
  });

  it('shows the newly assigned rubric template without a manual reload', async () => {
    primeHappyPath();
    employeeApi.getById
      .mockResolvedValueOnce(employee())
      .mockResolvedValue(employee({ kpi_template_id: 't-1' }));
    kpiTemplateApi.list.mockResolvedValue([{ id: 't-1', name: 'Field Ops', items: [] }]);
    kpiTemplateApi.assign.mockResolvedValue({ employee_id: 'e-1', kpi_template_id: 't-1' });

    renderDetail();
    const picker = await screen.findByRole('combobox', { name: 'Rubric template' });
    expect(picker).toHaveTextContent('Organization default');

    fireEvent.keyDown(picker, { key: 'ArrowDown' }); // open
    fireEvent.keyDown(picker, { key: 'ArrowDown' }); // move to Field Ops
    fireEvent.keyDown(picker, { key: 'Enter' }); // pick

    await waitFor(() => expect(kpiTemplateApi.assign).toHaveBeenCalledWith('e-1', 't-1'));
    // The employee query is invalidated on success, so the selector updates.
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: 'Rubric template' })).toHaveTextContent(
        'Field Ops'
      )
    );
  });

  it('opens the status transition dialog', async () => {
    primeHappyPath();
    renderDetail();
    fireEvent.click(await screen.findByRole('button', { name: /Record outcome/i }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
  });

  it('shows the supervisor’s behavioral remarks', async () => {
    primeHappyPath();
    renderDetail();
    expect(await screen.findByRole('heading', { name: 'Supervisor remarks' })).toBeInTheDocument();
    expect(
      await screen.findByText('Consistently strong delivery and clear communication.')
    ).toBeInTheDocument();
  });

  it('shows the non-regularization reason when the employee is terminated', async () => {
    primeHappyPath();
    employeeApi.getById.mockResolvedValue(
      employee({
        status: 'terminated',
        status_reason: 'Repeated failure to meet quality standards.',
      })
    );
    renderDetail();
    expect(await screen.findByText('Non-regularization reason:')).toBeInTheDocument();
    expect(
      await screen.findByText('Repeated failure to meet quality standards.')
    ).toBeInTheDocument();
  });

  it('shows the pending state — never "Day 0 of 180" — before a start date is assigned', async () => {
    primeHappyPath();
    employeeApi.getById.mockResolvedValue(employee({ status: 'pending', start_date: null }));
    renderDetail();

    // No probation clock has started yet, so the record must not assert a running
    // day count or an "In evaluation" stage — that would claim a milestone
    // timeline the employee is not on. The employer dashboard shows "Pending
    // assignment" for the same record; the detail view must agree.
    expect(await screen.findByText('Pending assignment')).toBeInTheDocument();
    expect(screen.getAllByText('Not started').length).toBeGreaterThan(0);
    expect(screen.queryByText('Day 0 of 180')).not.toBeInTheDocument();
    expect(screen.queryByText('In evaluation')).not.toBeInTheDocument();
  });

  it('shows the latest week and the probation average as separate, labelled figures', async () => {
    // Regression: one unqualified "meets the standard" from a single week sat
    // directly above a "Do Not Regularize" derived from every rating.
    primeHappyPath();
    evaluationApi.getRegularization.mockResolvedValue({
      recommendation: 'Do Not Regularize',
      status_classification: 'Needs Improvement',
      overall_average: 57,
      rationale: 'Below standard across competencies.',
    });
    renderDetail();

    const standing = (
      await screen.findByRole('heading', { name: 'Competency standing' })
    ).closest('section');

    // The heading paints before the scorecard resolves, so wait for the figures.
    expect(await within(standing).findByText('Latest week')).toBeInTheDocument();

    const weekRow = within(standing).getByText('Latest week').closest('div');
    expect(weekRow.textContent).toContain('82');
    expect(weekRow.textContent).toContain('meets');

    const avgRow = within(standing).getByText(/Months 1–5 average/).closest('div');
    expect(avgRow.textContent).toContain('57');
    expect(avgRow.textContent).toContain('below');
    expect(avgRow.textContent).toContain('basis of the recommendation');
  });

  it('shows the final decision, not the AI recommendation, once regularized', async () => {
    primeHappyPath();
    employeeApi.getById.mockResolvedValue(employee({ status: 'regularized' }));
    evaluationApi.getRegularization.mockResolvedValue({
      recommendation: 'Do Not Regularize',
      status_classification: 'Needs Improvement',
      overall_average: 2.8,
      rationale: 'Below standard across competencies.',
    });
    renderDetail();

    expect(
      await screen.findByText('Final decision recorded: conferring regular status.')
    ).toBeInTheDocument();
    // The AI artifact is demoted and clearly labelled as pre-decision.
    expect(
      await screen.findByText(/AI recommendation generated before this decision:/)
    ).toBeInTheDocument();
    expect(screen.getByText('Do Not Regularize')).toBeInTheDocument();
    // No live milestone clock, and no regenerate control on a terminal record.
    expect(screen.getByText('Final record')).toBeInTheDocument();
    expect(screen.queryByText(/days remaining/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Generate|Regenerate/ })).not.toBeInTheDocument();
  });

  it('disables Generate before Day 150 and says when it unlocks', async () => {
    // Employee starts 2026-01-01; today is Day 59. The backend rejects the
    // request with 400 below Day 150, so the control must not invite a POST.
    vi.stubEnv('VITE_PERFORMA_TODAY', '2026-03-01');
    primeHappyPath();
    renderDetail();

    expect(
      await screen.findByText(
        'Recommendation available at Day 150 — 91 days remaining (May 31, 2026)'
      )
    ).toBeInTheDocument();

    const generate = screen.getByRole('button', { name: 'Generate' });
    expect(generate).toBeDisabled();
    fireEvent.click(generate);
    expect(evaluationApi.generateRegularization).not.toHaveBeenCalled();
  });

  it('enables Generate from Day 150 itself', async () => {
    vi.stubEnv('VITE_PERFORMA_TODAY', '2026-05-31'); // exactly Day 150
    primeHappyPath();
    renderDetail();

    const generate = await screen.findByRole('button', { name: 'Generate' });
    expect(generate).toBeEnabled();
    expect(screen.queryByText(/Recommendation available at Day 150/)).not.toBeInTheDocument();
  });

  it('verifies the tamper-evident audit chain on demand', async () => {
    primeHappyPath();
    evaluationApi.verifyAuditChain.mockResolvedValue({
      valid: true,
      checked: 12,
      first_broken_id: null,
    });
    renderDetail();

    fireEvent.click(await screen.findByRole('button', { name: 'Verify integrity' }));
    expect(await screen.findByText(/12 records verified/)).toBeInTheDocument();
    expect(evaluationApi.verifyAuditChain).toHaveBeenCalledWith('e-1');
  });

  it('hides the recommendation and ML panel from the employee (self view)', async () => {
    primeHappyPath();
    renderDetail('probationary_employee');

    expect(
      await screen.findByRole('heading', { name: 'Competency standing' })
    ).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Recommendation' })).not.toBeInTheDocument();
    expect(
      screen.queryByRole('heading', { name: 'ML Risk Explanation' })
    ).not.toBeInTheDocument();
  });

  it('supervisor lens leads with "This week\'s rating" and hides the AI panel', async () => {
    primeHappyPath();
    renderDetail('supervisor');

    expect(await screen.findByText("This week's rating")).toBeInTheDocument();
    expect(
      screen.queryByRole('heading', { name: 'ML Risk Explanation' })
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Update Status/i })).not.toBeInTheDocument();
  });
});
