import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, waitFor } from '@testing-library/react';
import Rubrics from './Rubrics';
import { kpiApi, customKpiApi, kpiTemplateApi } from '../../api';
import { renderWithProviders } from '../../test/renderWithProviders';
import { testUser } from '../../test/apiMock';

vi.mock('../../api', async () => (await import('../../test/apiMock')).createApiMock());

const RUBRICS = [
  'task_completion',
  'quality_of_work',
  'attendance_and_punctuality',
  'communication_and_teamwork',
  'initiative_and_adaptability',
].map((competency) => ({ competency, target_score: 4.4, weight: 0.2 }));

const RETAIL_TEMPLATE = {
  task_completion: { target_score: 4.5, weight: 0.3 },
  quality_of_work: { target_score: 4.0, weight: 0.2 },
  attendance_and_punctuality: { target_score: 4.0, weight: 0.2 },
  communication_and_teamwork: { target_score: 4.0, weight: 0.15 },
  initiative_and_adaptability: { target_score: 4.0, weight: 0.15 },
};

beforeEach(() => localStorage.clear());

describe('Rubrics', () => {
  it('renders the five competency rubrics with targets from the API', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('employer') });
    expect(
      await screen.findByRole('heading', { name: 'KPI Performance Rubrics' })
    ).toBeInTheDocument();
    // Competency names come from config/domain (one source), not a local copy.
    expect((await screen.findAllByText('Task Completion')).length).toBeGreaterThan(0);
    // A rubric level descriptor renders in the matrix.
    expect(screen.getByText(/Exceeds output goals/)).toBeInTheDocument();
    // Target reflects the configured API value, not the 4.0 fallback literal.
    expect(await screen.findAllByText(/4\.4 \/ 5\.0/)).not.toHaveLength(0);
  });

  it('lets an employer apply an industry template and save the configuration atomically', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
    kpiApi.templates.mockResolvedValue({ retail: RETAIL_TEMPLATE });
    kpiApi.saveAll.mockResolvedValue([]);
    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('employer') });

    expect(
      await screen.findByRole('heading', { name: 'KPI Configuration' })
    ).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Industry template'), { target: { value: 'retail' } });
    fireEvent.click(screen.getByRole('button', { name: 'Apply template' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    // One atomic save carrying all five competencies (was five parallel PUTs).
    await waitFor(() => expect(kpiApi.saveAll).toHaveBeenCalledTimes(1));
    expect(kpiApi.update).not.toHaveBeenCalled();
    expect(kpiApi.saveAll).toHaveBeenCalledWith([
      { competency: 'task_completion', target_score: 4.5, weight: 0.3 },
      { competency: 'quality_of_work', target_score: 4.0, weight: 0.2 },
      { competency: 'attendance_and_punctuality', target_score: 4.0, weight: 0.2 },
      { competency: 'communication_and_teamwork', target_score: 4.0, weight: 0.15 },
      { competency: 'initiative_and_adaptability', target_score: 4.0, weight: 0.15 },
    ]);
  });

  it('lets an employer define a custom KPI and suggests a catalog course', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
    customKpiApi.list.mockResolvedValue([]);
    customKpiApi.suggestCourse.mockResolvedValue({
      custom_kpi_name: 'Client Rapport',
      suggested_catalog_id: 'TC-103',
      suggested_title: 'Client Communication Essentials',
      match_score: 0.7,
      alternatives: [],
    });
    customKpiApi.create.mockResolvedValue({
      id: 'k-1',
      name: 'Client Rapport',
      mapped_catalog_id: 'TC-103',
      is_active: true,
      organization_id: 'acme-ph',
      created_at: '2026-03-01T00:00:00+00:00',
    });

    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('employer') });
    expect(await screen.findByRole('heading', { name: 'Custom KPIs' })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('New custom KPI'), {
      target: { value: 'Client Rapport' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Suggest course' }));
    expect(await screen.findByText(/Client Communication Essentials/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Add KPI' }));
    await waitFor(() =>
      expect(customKpiApi.create).toHaveBeenCalledWith({
        name: 'Client Rapport',
        mapped_catalog_id: 'TC-103',
      })
    );
  });

  it('creates a rubric template covering all five competencies', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
    customKpiApi.list.mockResolvedValue([]);
    kpiTemplateApi.list.mockResolvedValue([]);
    kpiTemplateApi.create.mockResolvedValue({ id: 't-1', name: 'Field Ops', items: [] });

    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('employer') });
    expect(await screen.findByRole('heading', { name: 'Rubric templates' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'New template' }));
    fireEvent.change(screen.getByLabelText('Template name'), {
      target: { value: 'Field Ops' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create template' }));

    await waitFor(() => expect(kpiTemplateApi.create).toHaveBeenCalled());
    const payload = kpiTemplateApi.create.mock.calls[0][0];
    expect(payload.name).toBe('Field Ops');
    expect(payload.items).toHaveLength(5);
    // The statutory floor is never lowered by a template.
    expect(payload.items.every((item) => item.target_score >= 4.0)).toBe(true);
  });

  it('says to pick manually when no course matches the KPI name', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
    customKpiApi.list.mockResolvedValue([]);
    // The server drops every course below MIN_COURSE_MATCH_SCORE, so a name the
    // catalog does not cover comes back as an empty suggestion — the UI must say
    // so rather than look broken.
    customKpiApi.suggestCourse.mockResolvedValue({
      custom_kpi_name: 'Being goated',
      suggested_catalog_id: null,
      suggested_title: null,
      match_score: 0.0,
      alternatives: [],
    });

    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('employer') });
    expect(await screen.findByRole('heading', { name: 'Custom KPIs' })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('New custom KPI'), {
      target: { value: 'Being goated' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Suggest course' }));

    expect(await screen.findByText(/No strong match/)).toBeInTheDocument();
  });

  it('shows the rubrics read-only for a supervisor (no configuration controls)', async () => {    kpiApi.list.mockResolvedValue(RUBRICS);
    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('supervisor') });

    expect(
      await screen.findByRole('heading', { name: 'KPI Performance Rubrics' })
    ).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'KPI Configuration' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save changes' })).not.toBeInTheDocument();
    expect(kpiApi.templates).not.toHaveBeenCalled();
  });
});
