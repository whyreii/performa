import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, within } from '@testing-library/react';
import { Routes, Route } from 'react-router-dom';
import RateEmployee from './RateEmployee';
import { employeeApi, evaluationApi } from '../../api';
import { renderWithProviders } from '../../test/renderWithProviders';
import { employee, testUser } from '../../test/apiMock';

vi.mock('../../api', async () => (await import('../../test/apiMock')).createApiMock());

const COMPETENCY_KEYS = [
  'task_completion',
  'quality_of_work',
  'attendance_and_punctuality',
  'communication_and_teamwork',
  'initiative_and_adaptability',
];

// The organization default every employee starts on (target 80, equal weights).
const DEFAULT_RUBRIC = {
  employee_id: 'e-1',
  kpi_template_id: null,
  targets: Object.fromEntries(COMPETENCY_KEYS.map((key) => [key, 80])),
  weights: Object.fromEntries(COMPETENCY_KEYS.map((key) => [key, 0.2])),
};

function renderRate() {
  return renderWithProviders(
    <Routes>
      <Route path="/supervisor/rate" element={<RateEmployee />} />
    </Routes>,
    { route: '/supervisor/rate', user: testUser('supervisor') }
  );
}

beforeEach(() => {
  localStorage.clear();
  employeeApi.list.mockReset();
  employeeApi.getRubric.mockReset();
  employeeApi.getRubric.mockResolvedValue(DEFAULT_RUBRIC);
  evaluationApi.submitWeeklyRating.mockReset();
});

describe('RateEmployee', () => {
  it('shows an empty state when no reports are assigned', async () => {
    employeeApi.list.mockResolvedValue([]);
    renderRate();
    expect(await screen.findByText('No assigned probationary staff')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeInTheDocument();
  });

  it('requires meaningful remarks before opening the confirm dialog', async () => {
    employeeApi.list.mockResolvedValue([employee()]);
    renderRate();

    const remarks = await screen.findByLabelText(/Evidentiary Behavioral Remarks/);
    fireEvent.change(remarks, { target: { value: 'short' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit Evaluation' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Please provide meaningful behavioral remarks (at least 10 characters).'
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(evaluationApi.submitWeeklyRating).not.toHaveBeenCalled();
  });

  it('records an evaluation only after the confirm step', async () => {
    employeeApi.list.mockResolvedValue([employee()]);
    evaluationApi.submitWeeklyRating.mockResolvedValue({
      overall_score: 4.0,
      evaluation_date: '2026-03-01',
    });
    renderRate();

    const remarks = await screen.findByLabelText(/Evidentiary Behavioral Remarks/);
    fireEvent.change(remarks, {
      target: { value: 'Consistently meets all assigned deadlines this week.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Submit Evaluation' }));

    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText('Confirm Immutable Evaluation Submission')
    ).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Confirm & Record' }));

    expect(await screen.findByText('Evaluation Successfully Recorded')).toBeInTheDocument();
    expect(evaluationApi.submitWeeklyRating).toHaveBeenCalledTimes(1);
    const [empId, payload] = evaluationApi.submitWeeklyRating.mock.calls[0];
    expect(empId).toBe('e-1');
    expect(payload.remarks).toBe('Consistently meets all assigned deadlines this week.');
    expect(Object.keys(payload)).toEqual(
      expect.arrayContaining([
        'task_completion',
        'quality_of_work',
        'attendance_and_punctuality',
        'communication_and_teamwork',
        'initiative_and_adaptability',
      ])
    );
  });

  it('stores the typed rating unchanged, on the 0-100 scale', async () => {
    employeeApi.list.mockResolvedValue([employee()]);
    evaluationApi.submitWeeklyRating.mockResolvedValue({
      overall_score: 4.0,
      evaluation_date: '2026-03-01',
    });
    renderRate();

    // What the supervisor types is what the record holds — one scale, no conversion.
    const field = await screen.findByLabelText('Task Completion score out of 100');
    fireEvent.change(field, { target: { value: '85' } });
    fireEvent.blur(field);

    const remarks = await screen.findByLabelText(/Evidentiary Behavioral Remarks/);
    fireEvent.change(remarks, {
      target: { value: 'Consistently meets all assigned deadlines this week.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Submit Evaluation' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Confirm & Record' }));

    await screen.findByText('Evaluation Successfully Recorded');
    const [, payload] = evaluationApi.submitWeeklyRating.mock.calls[0];
    expect(payload.task_completion).toBe(85);
    // Untouched competencies keep the 80 (= 4.0) default, never a percentage.
    expect(payload.quality_of_work).toBe(80);
    expect(payload.initiative_and_adaptability).toBe(80);
  });

  it('refuses to submit when a competency has no score', async () => {
    employeeApi.list.mockResolvedValue([employee()]);
    renderRate();

    // Clearing the field is the case the min/max attributes do not catch, so the
    // component's own check is what has to reject it.
    const field = await screen.findByLabelText('Task Completion score out of 100');
    fireEvent.change(field, { target: { value: '' } });

    const remarks = await screen.findByLabelText(/Evidentiary Behavioral Remarks/);
    fireEvent.change(remarks, {
      target: { value: 'Consistently meets all assigned deadlines this week.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Submit Evaluation' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Enter a score from 1 to 100 for each of the five competencies.'
    );
    expect(evaluationApi.submitWeeklyRating).not.toHaveBeenCalled();
  });

  it('renders the target from the employee\u2019s assigned template, not the org default', async () => {
    employeeApi.list.mockResolvedValue([employee()]);
    employeeApi.getRubric.mockResolvedValue({
      ...DEFAULT_RUBRIC,
      kpi_template_id: 't-1',
      targets: { ...DEFAULT_RUBRIC.targets, task_completion: 90 },
    });
    renderRate();

    expect((await screen.findAllByText(/· target 90/)).length).toBeGreaterThan(0);
    // The other four competencies stay on the organization default.
    expect(screen.getAllByText(/· target 80/).length).toBeGreaterThan(0);
  });

  it('surfaces a submission error', async () => {
    employeeApi.list.mockResolvedValue([employee()]);
    evaluationApi.submitWeeklyRating.mockRejectedValue({
      response: { data: { detail: 'Employee is inactive' } },
    });
    renderRate();

    const remarks = await screen.findByLabelText(/Evidentiary Behavioral Remarks/);
    fireEvent.change(remarks, { target: { value: 'Adequately long remarks here.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit Evaluation' }));

    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Confirm & Record' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Employee is inactive');
  });
});
