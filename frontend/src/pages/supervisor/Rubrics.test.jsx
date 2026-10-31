import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, waitFor, within } from '@testing-library/react';
import Rubrics from './Rubrics';
import { kpiApi, kpiTemplateApi } from '../../api';
import { TARGET } from '../../config/domain';
import { renderWithProviders } from '../../test/renderWithProviders';
import { testUser } from '../../test/apiMock';

vi.mock('../../api', async () => (await import('../../test/apiMock')).createApiMock());

const RUBRICS = [
  'task_completion',
  'quality_of_work',
  'attendance_and_punctuality',
  'communication_and_teamwork',
  'initiative_and_adaptability',
].map((competency) => ({ competency, target_score: 88, weight: 0.2 }));

const RETAIL_TEMPLATE = {
  task_completion: { target_score: 90, weight: 0.3 },
  quality_of_work: { target_score: 80, weight: 0.2 },
  attendance_and_punctuality: { target_score: 80, weight: 0.2 },
  communication_and_teamwork: { target_score: 80, weight: 0.15 },
  initiative_and_adaptability: { target_score: 80, weight: 0.15 },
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
    // Target reflects the configured API value, not the 80% fallback.
    expect(await screen.findAllByText(/88/)).not.toHaveLength(0);
  });

  it('lets an employer apply an industry template and save the configuration atomically', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
    kpiApi.templates.mockResolvedValue({ retail: RETAIL_TEMPLATE });
    kpiApi.saveAll.mockResolvedValue([]);
    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('employer') });

    expect(
      await screen.findByRole('heading', { name: 'KPI Configuration' })
    ).toBeInTheDocument();

    const picker = screen.getByLabelText('Industry template');
    // Open the preset menu (keyboard mirrors a click) and take the first preset.
    fireEvent.keyDown(picker, { key: 'ArrowDown' });
    fireEvent.keyDown(picker, { key: 'Enter' });
    // Selecting the preset loads it immediately — no separate Apply click.
    expect(document.getElementById('target-task_completion').value).toBe('90');
    // ...and the control returns to the placeholder so it never looks like the
    // saved configuration is "Retail".
    expect(picker).toHaveTextContent('Load a preset…');
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    // One atomic save carrying all five competencies (was five parallel PUTs).
    await waitFor(() => expect(kpiApi.saveAll).toHaveBeenCalledTimes(1));
    expect(kpiApi.update).not.toHaveBeenCalled();
    expect(kpiApi.saveAll).toHaveBeenCalledWith([
      { competency: 'task_completion', target_score: 90, weight: 0.3 },
      { competency: 'quality_of_work', target_score: 80, weight: 0.2 },
      { competency: 'attendance_and_punctuality', target_score: 80, weight: 0.2 },
      { competency: 'communication_and_teamwork', target_score: 80, weight: 0.15 },
      { competency: 'initiative_and_adaptability', target_score: 80, weight: 0.15 },
    ]);
  });

  it('creates a rubric template covering all five competencies', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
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
    expect(payload.items.every((item) => item.target_score >= TARGET)).toBe(true);
  });

  it('blocks saving when the organization weights exceed 100%', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('employer') });

    expect(await screen.findByRole('heading', { name: 'KPI Configuration' })).toBeInTheDocument();

    // 20% each = 100%; raising one row to 60% takes the total to 140%.
    fireEvent.change(document.getElementById('weight-task_completion'), {
      target: { value: '60' },
    });

    expect(await screen.findByRole('alert')).toHaveTextContent('maximum is 100%');
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled();

    fireEvent.change(document.getElementById('weight-task_completion'), {
      target: { value: '10' },
    });
    expect(screen.queryByText(/maximum is 100%/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeEnabled();
  });

  it('blocks creating a template whose weights exceed 100%', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
    kpiTemplateApi.list.mockResolvedValue([]);

    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('employer') });
    fireEvent.click(await screen.findByRole('button', { name: 'New template' }));
    fireEvent.change(screen.getByLabelText('Template name'), {
      target: { value: 'Overweight' },
    });

    // 80 -> 110 total.
    fireEvent.change(document.getElementById('tpl-weight-task_completion'), {
      target: { value: '30' },
    });

    expect(await screen.findByText(/maximum is 100%/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Create template' })).toBeDisabled();
    expect(kpiTemplateApi.create).not.toHaveBeenCalled();
  });

  it('keeps the form and shows the server reason when a save is rejected', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
    kpiApi.saveAll.mockRejectedValue({
      response: {
        data: {
          detail: 'Total weight cannot exceed 100% — reduce the weights so they add up to 100% or less.',
        },
      },
    });

    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('employer') });
    await screen.findByRole('heading', { name: 'KPI Configuration' });

    fireEvent.change(document.getElementById('target-task_completion'), {
      target: { value: '1' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    const alert = await screen.findByText(/Not saved —/);
    expect(alert).toHaveTextContent('Total weight cannot exceed 100%');
    // The typed value survives a rejected save; nothing silently reverts.
    expect(document.getElementById('target-task_completion').value).toBe('1');
  });

  it('accepts a target below 80 (owner decision: targets are 0-100)', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
    kpiApi.saveAll.mockResolvedValue([]);

    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('employer') });
    await screen.findByRole('heading', { name: 'KPI Configuration' });

    fireEvent.change(document.getElementById('target-task_completion'), {
      target: { value: '70' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    await waitFor(() =>
      expect(kpiApi.saveAll).toHaveBeenCalledWith(
        expect.arrayContaining([
          { competency: 'task_completion', target_score: 70, weight: 0.2 },
        ])
      )
    );
  });

  it('keeps the industry presets after a template is created (no shared cache key)', async () => {
    kpiApi.list.mockResolvedValue(RUBRICS);
    kpiApi.templates.mockResolvedValue({ retail: RETAIL_TEMPLATE });
    kpiApi.saveAll.mockResolvedValue([]);
    const created = {
      id: 't-1',
      name: 'Field Ops',
      items: [
        { competency: 'task_completion', target_score: 90, weight: 0.3 },
        { competency: 'quality_of_work', target_score: 80, weight: 0.2 },
        { competency: 'attendance_and_punctuality', target_score: 80, weight: 0.2 },
        { competency: 'communication_and_teamwork', target_score: 80, weight: 0.15 },
        { competency: 'initiative_and_adaptability', target_score: 80, weight: 0.15 },
      ],
    };
    kpiTemplateApi.list.mockResolvedValueOnce([]).mockResolvedValue([created]);
    kpiTemplateApi.create.mockResolvedValue(created);

    renderWithProviders(<Rubrics />, { route: '/rubrics', user: testUser('employer') });

    const industryPicker = await screen.findByLabelText('Industry template');
    fireEvent.keyDown(industryPicker, { key: 'ArrowDown' });
    expect(await screen.findByRole('option', { name: 'Retail' })).toBeInTheDocument();
    fireEvent.keyDown(industryPicker, { key: 'Escape' });

    fireEvent.click(screen.getByRole('button', { name: 'New template' }));
    fireEvent.change(screen.getByLabelText('Template name'), {
      target: { value: 'Field Ops' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create template' }));

    await waitFor(() => expect(kpiTemplateApi.create).toHaveBeenCalled());
    // The saved row now shows the target AND the weight that were set.
    expect(await screen.findByText(/Task Completion 90 · 30%/)).toBeInTheDocument();
    // The industry presets survive the refetch and still apply.
    fireEvent.keyDown(industryPicker, { key: 'ArrowDown' });
    expect(screen.getByRole('option', { name: 'Retail' })).toBeInTheDocument();
    fireEvent.keyDown(industryPicker, { key: 'Enter' });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    await waitFor(() =>
      expect(kpiApi.saveAll).toHaveBeenCalledWith(
        expect.arrayContaining([{ competency: 'task_completion', target_score: 90, weight: 0.3 }])
      )
    );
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
