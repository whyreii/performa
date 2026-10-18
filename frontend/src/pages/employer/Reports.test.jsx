import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, waitFor } from '@testing-library/react';
import Reports from './Reports';
import { employeeApi, reportApi } from '../../api';
import { renderWithProviders } from '../../test/renderWithProviders';
import { employee, testUser } from '../../test/apiMock';

vi.mock('../../api', async () => (await import('../../test/apiMock')).createApiMock());

const RECORDED = {
  id: 'r-1',
  employee_id: 'e-1',
  employee_name: 'Maria Midterm',
  report_type: 'performance',
  title: 'Performance Evaluation Report (Article 296)',
  size_bytes: 2048,
  generated_by_name: 'Test Employer',
  created_at: '2026-03-01T00:00:00+00:00',
};

beforeEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
});

describe('Reports', () => {
  it('lists recorded reports and generates one on demand', async () => {
    reportApi.list.mockResolvedValue([RECORDED]);
    employeeApi.list.mockResolvedValue([employee()]);
    reportApi.generate.mockResolvedValue({ ...RECORDED, id: 'r-2' });
    reportApi.downloadPdf.mockResolvedValue(new Blob(['%PDF-'], { type: 'application/pdf' }));
    URL.createObjectURL = vi.fn(() => 'blob:report');
    URL.revokeObjectURL = vi.fn();

    renderWithProviders(<Reports />, { route: '/reports', user: testUser('employer') });

    expect(await screen.findByRole('heading', { name: 'Reports' })).toBeInTheDocument();
    // The recorded report is listed.
    expect(await screen.findByText('Maria Midterm')).toBeInTheDocument();

    // Generate a new one from the toolbar modal, then it downloads.
    fireEvent.click(screen.getByRole('button', { name: /Generate report/i }));
    fireEvent.click(await screen.findByRole('button', { name: /Generate & download/i }));

    await waitFor(() => expect(reportApi.generate).toHaveBeenCalled());
    expect(reportApi.generate.mock.calls[0][0]).toBe('e-1');
    await waitFor(() => expect(reportApi.downloadPdf).toHaveBeenCalledWith('r-2'));
  });

  it('offers only employees whose probation clock has started', async () => {
    reportApi.list.mockResolvedValue([{ ...RECORDED, employee_name: 'Recorded Person' }]);
    employeeApi.list.mockResolvedValue([
      employee(),
      // Unassigned: no start date, so the API refuses to generate a report.
      employee({
        id: 'e-2',
        status: 'pending',
        start_date: null,
        day_180_date: null,
        user: { id: 'u-2', full_name: 'Pending Person', email: 'pending@acme.com' },
      }),
    ]);

    renderWithProviders(<Reports />, { route: '/reports', user: testUser('employer') });

    // Let the queries settle before opening the modal: the picker defaults to the
    // first employee at open time.
    expect(await screen.findByText('Recorded Person')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Generate report/i }));

    // The assigned employee is offered; the unassigned one is not.
    expect(await screen.findByText('Maria Midterm (Operations)')).toBeInTheDocument();
    expect(screen.queryByText(/Pending Person/)).not.toBeInTheDocument();
  });

  it('explains when no employee can produce a report yet', async () => {
    reportApi.list.mockResolvedValue([{ ...RECORDED, employee_name: 'Recorded Person' }]);
    employeeApi.list.mockResolvedValue([
      employee({ status: 'pending', start_date: null, day_180_date: null }),
    ]);

    renderWithProviders(<Reports />, { route: '/reports', user: testUser('employer') });
    expect(await screen.findByText('Recorded Person')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Generate report/i }));

    expect(
      await screen.findByText(/No employee has a probation start date yet/)
    ).toBeInTheDocument();
  });

  it('removes a recorded report only after confirmation', async () => {
    reportApi.list.mockResolvedValue([RECORDED]);
    employeeApi.list.mockResolvedValue([employee()]);
    reportApi.remove.mockResolvedValue({});

    renderWithProviders(<Reports />, { route: '/reports', user: testUser('employer') });
    expect(await screen.findByText('Maria Midterm')).toBeInTheDocument();

    // Opening the confirm dialog must not call the API yet.
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
    expect(await screen.findByText('Remove this report?')).toBeInTheDocument();
    expect(reportApi.remove).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Remove report' }));
    await waitFor(() => expect(reportApi.remove).toHaveBeenCalledWith('r-1'));
  });
});
