import React, { useEffect, useMemo, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { kpiApi, kpiTemplateApi, getApiErrorMessage } from '../../api';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { TARGET, CRITICAL_GAP_FLOOR, COMPETENCIES, COMPETENCY_DESCRIPTIONS } from '../../config/domain';
import { formatDate } from '../../utils/datetime';
import { displayScore } from '../../utils/format';
import { AlertCircle } from '../../components/icons';
import { Page, Button, Badge, Label, inputClass, SectionHead, Modal } from '../../components/ui';

// Fallback weight used only when the API has not provisioned a tenant default yet.
const DEFAULT_WEIGHT = 0.2;

// The four score bands — defined ONCE. Every competency is read against the same
// bands, so the band header renders a single time above the matrix instead of
// repeating under each competency. Ranges are half-open and shown as percentages
// ("80 – <92", upper bound exclusive) so every whole-percent score lands in exactly
// one band; only the top band includes 100. The Proficient floor comes from TARGET
// (config/domain), so the regularizing boundary lives in one place.
// Exemplary band starts here, on the same 0-100 scale as every other score.
const EXEMPLARY_FLOOR = 92;

const BANDS = [
  { key: 'unsat', range: `1 – <${displayScore(CRITICAL_GAP_FLOOR)}`, title: 'Unsatisfactory', tone: 'bad' },
  { key: 'dev', range: `${displayScore(CRITICAL_GAP_FLOOR)} – <${displayScore(TARGET)}`, title: 'Developing', tone: 'neutral' },
  { key: 'prof', range: `${displayScore(TARGET)} – <${EXEMPLARY_FLOOR}`, title: 'Proficient', tone: 'good' },
  { key: 'exemp', range: `${EXEMPLARY_FLOOR} – 100`, title: 'Exemplary', tone: 'good' },
];

// Level descriptors, keyed by competency and ordered to match BANDS. The
// competency names/descriptions themselves come from config/domain (one source).
const RUBRIC_LEVELS = {
  task_completion: [
    'Consistently misses deadlines; output volume significantly below department baseline.',
    'Meets basic volume requirements; occasionally requires supervisory escalation on complex items.',
    'Consistently completes full work quotas on schedule with minimal oversight.',
    'Exceeds output goals; proactively unblocks team members and streamlines workflows.',
  ],
  quality_of_work: [
    'Frequent errors requiring re-work; fails to follow documented quality checklists.',
    'Acceptable precision on routine tasks; minor oversights on non-routine deliverables.',
    'Deliverables are accurate, thoroughly checked, and comply with all specifications.',
    'Flawless execution; identifies and resolves system errors before they reach stakeholders.',
  ],
  attendance_and_punctuality: [
    'Repeated unexcused tardiness or unscheduled absences; disrupts shift coverage.',
    'Infrequent tardiness; reports unavoidable delays in accordance with policy.',
    'Exemplary attendance record; always ready to start work promptly at scheduled hours.',
    '100% punctuality; flexible to assist in covering emergency team shifts.',
  ],
  communication_and_teamwork: [
    'Displays friction with colleagues; fails to communicate status or blockers.',
    'Communicates clearly on individual tasks; participates adequately in team meetings.',
    'Constructive collaborator; listens actively and resolves issues professionally.',
    'Fosters team morale; bridges communication between departments effectively.',
  ],
  initiative_and_adaptability: [
    'Resistant to feedback; requires constant step-by-step guidance without independent thought.',
    'Accepts coaching willingly; adapts to procedural changes after initial guidance.',
    'Proactive problem solver; applies constructive feedback quickly to improve performance.',
    'Anticipates challenges; introduces novel solutions and mentors peers proactively.',
  ],
};

const TONE_TEXT = { bad: 'text-bad', neutral: 'text-ink-3', good: 'text-good' };

// "retail" -> "Retail", "bpo" -> "BPO", "food_service" -> "Food Service".
const prettyTemplate = (key) =>
  key
    .split('_')
    .map((word) => (word.length <= 3 ? word.toUpperCase() : word.charAt(0).toUpperCase() + word.slice(1)))
    .join(' ');

export default function Rubrics() {
  const { user } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const canEdit = user?.role === 'employer';

  const { data: dbRubrics = [], isError: isRubricsError } = useQuery({
    queryKey: ['kpi-rubrics'],
    queryFn: () => kpiApi.list(),
  });

  // Industry template presets are only needed by the role that can apply them.
  // Distinct key from the tenant's saved templates below: they are different
  // datasets (object vs array), and sharing a key made one clobber the other.
  const { data: templates = {} } = useQuery({
    queryKey: ['kpi-industry-templates'],
    queryFn: () => kpiApi.templates(),
    enabled: canEdit,
  });

  // Audited configuration changes (Employer only).
  const { data: history = [] } = useQuery({
    queryKey: ['kpi-history'],
    queryFn: () => kpiApi.history(),
    enabled: canEdit,
  });

  const [form, setForm] = useState([]);
  const [selectedTemplate, setSelectedTemplate] = useState('');
  const [saveError, setSaveError] = useState('');

  useEffect(() => {
    if (!dbRubrics.length) return;
    const map = Object.fromEntries(dbRubrics.map((r) => [r.competency, r]));
    setForm(
      COMPETENCIES.map((c) => {
        const r = map[c.key];
        return {
          competency: c.key,
          label: c.label,
          target: String(Math.round(Number(r?.target_score ?? TARGET))),
          weightPct: String(Math.round(Number(r?.weight ?? DEFAULT_WEIGHT) * 100)),
        };
      })
    );
  }, [dbRubrics]);

  const rubricMap = useMemo(
    () => Object.fromEntries(dbRubrics.map((r) => [r.competency, r])),
    [dbRubrics]
  );

  const weightTotal = form.reduce((sum, row) => sum + (Number(row.weightPct) || 0), 0);
  // Weights are percentages of one whole: the five together cap at 100%.
  const weightOverLimit = weightTotal > 100 + 1e-6;

  // "Save changes" is a no-op until something actually differs from the saved rubrics.
  const isDirty = useMemo(() => {
    if (!form.length) return false;
    return form.some((row) => {
      const saved = rubricMap[row.competency];
      const savedTarget = Number(saved?.target_score ?? TARGET);
      const savedWeightPct = Math.round(Number(saved?.weight ?? DEFAULT_WEIGHT) * 100);
      return Number(row.target) !== savedTarget || Number(row.weightPct) !== savedWeightPct;
    });
  }, [form, rubricMap]);

  const saveMutation = useMutation({
    // One atomic request: the server applies the whole set in a single
    // transaction, so a failure never leaves a half-applied configuration.
    mutationFn: async () => {
      const items = form.map((row) => ({
        competency: row.competency,
        target_score: Number(row.target),
        weight: (Number(row.weightPct) || 0) / 100,
      }));
      const saved = await kpiApi.saveAll(items);
      // When a preset is loaded, saving also stores this tenant's edited copy of
      // it, so selecting that preset later returns these values, not the defaults.
      if (selectedTemplate) {
        await kpiApi.savePreset(selectedTemplate, items);
      }
      return saved;
    },
    onMutate: () => setSaveError(''),
    onSuccess: () => {
      setSaveError('');
      queryClient.invalidateQueries({ queryKey: ['kpi-rubrics'] });
      queryClient.invalidateQueries({ queryKey: ['kpi-history'] });
      queryClient.invalidateQueries({ queryKey: ['kpi-industry-templates'] });
      toast.success('KPI configuration saved.');
    },
    onError: (err) => {
      // Keep the unsaved form and show the server's reason where the save
      // happened — a toast alone is too easy to miss.
      const message = getApiErrorMessage(err, 'Failed to save KPI configuration.');
      setSaveError(message);
      toast.error(message);
    },
  });

  const resetMutation = useMutation({
    mutationFn: () => kpiApi.reset(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['kpi-rubrics'] });
      queryClient.invalidateQueries({ queryKey: ['kpi-history'] });
      toast.success('Reset to platform defaults.');
    },
    onError: (err) => toast.error(getApiErrorMessage(err, 'Failed to reset KPI configuration.')),
  });

  // Rubric templates: named presets of the five competencies, assigned per employee
  // (ARCHITECTURE.md §2). The organization rubric above stays the default, so an
  // employee without a template is unaffected.
  const { data: rubricTemplatesData } = useQuery({
    queryKey: ['kpi-templates'],
    queryFn: () => kpiTemplateApi.list(),
    enabled: canEdit,
  });
  // Defensive: the list endpoint can be absent in tests or return a non-array.
  const rubricTemplates = Array.isArray(rubricTemplatesData) ? rubricTemplatesData : [];
  const [isTemplateModalOpen, setIsTemplateModalOpen] = useState(false);
  const [templateName, setTemplateName] = useState('');
  const [templateRows, setTemplateRows] = useState(() =>
    COMPETENCIES.map((competency) => ({
      key: competency.key,
      target: String(TARGET),
      weightPct: '20',
    }))
  );

  // A saved rubric that matches a preset (including this tenant's edited copy)
  // is shown as that preset, so the choice is visible after a reload.
  useEffect(() => {
    if (selectedTemplate) return;
    if (!dbRubrics.length || !Object.keys(templates).length) return;
    const savedMap = Object.fromEntries(
      dbRubrics.map((row) => [
        row.competency,
        {
          target: Math.round(Number(row.target_score)),
          weight: Math.round(Number(row.weight) * 100),
        },
      ])
    );
    if (COMPETENCIES.some((competency) => !savedMap[competency.key])) return;
    const match = Object.keys(templates).find((key) => {
      const preset = templates[key];
      return COMPETENCIES.every((competency) => {
        const item = preset[competency.key];
        return (
          item &&
          Math.round(Number(item.target_score)) === savedMap[competency.key].target &&
          Math.round(Number(item.weight) * 100) === savedMap[competency.key].weight
        );
      });
    });
    if (match) setSelectedTemplate(match);
  }, [dbRubrics, templates, selectedTemplate]);

  const setTemplateRow = (key, field, value) =>
    setTemplateRows((rows) =>
      rows.map((row) => (row.key === key ? { ...row, [field]: value } : row))
    );

  const templateWeightTotal = templateRows.reduce(
    (sum, row) => sum + (Number(row.weightPct) || 0),
    0
  );
  const templateWeightOverLimit = templateWeightTotal > 100 + 1e-6;

  const createTemplateMutation = useMutation({
    mutationFn: () =>
      kpiTemplateApi.create({
        name: templateName.trim(),
        items: templateRows.map((row) => ({
          competency: row.key,
          target_score: Number(row.target),
          weight: (Number(row.weightPct) || 0) / 100,
        })),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['kpi-templates'] });
      toast.success('Template created.');
      setIsTemplateModalOpen(false);
      setTemplateName('');
      setTemplateRows(
        COMPETENCIES.map((competency) => ({
          key: competency.key,
          target: String(TARGET),
          weightPct: '20',
        }))
      );
    },
    onError: (err) => toast.error(getApiErrorMessage(err, 'Failed to create the template.')),
  });

  const removeTemplateMutation = useMutation({
    mutationFn: (id) => kpiTemplateApi.remove(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['kpi-templates'] });
      toast.success('Template deleted.');
    },
    onError: (err) => toast.error(getApiErrorMessage(err, 'Failed to delete the template.')),
  });

  const competencyLabel = (key) =>
    COMPETENCIES.find((competency) => competency.key === key)?.label || key;

  function updateRow(competency, patch) {
    setSaveError('');
    setForm((prev) =>
      prev.map((row) => (row.competency === competency ? { ...row, ...patch } : row))
    );
  }

  function applyTemplate(name) {
    const tpl = templates[name];
    if (!tpl) return;
    setSaveError('');
    setForm((prev) =>
      prev.map((row) => {
        const t = tpl[row.competency];
        if (!t) return row;
        return {
          ...row,
          target: String(Math.round(Number(t.target_score))),
          weightPct: String(Math.round(Number(t.weight) * 100)),
        };
      })
    );
  }

  return (
    <Page
      title="KPI Performance Rubrics"
    >
      {isRubricsError && (
        <div className="p-3 rounded-ctl bg-warn/8 border border-line text-warn text-12 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>
            Could not load your configured targets/weights right now. Showing platform defaults.
          </span>
        </div>
      )}

      {/* Statutory basis */}
      <section aria-label="Statutory legal basis">
        <SectionHead title="Statutory legal basis" subtitle="Aliling v. Feliciano / Tamson doctrine" />
        <p className="text-14 text-ink-2 leading-relaxed">
          In Philippine labor law, reasonable standards of performance must be made known to the
          employee at the time of engagement (Day 1). Ratings assigned in weekly evaluations directly
          enforce these communicated criteria.
        </p>
      </section>

      {/* KPI Configuration — Employer only (Art. 296: targets & weights are employer-configurable) */}
      {canEdit && form.length > 0 && (
        <section aria-label="KPI configuration">
          <SectionHead
            title="KPI Configuration"
            subtitle="Targets 0–100 · weights total at most 100%"
            note={<Badge variant={weightOverLimit ? 'bad' : 'neutral'}>Weights {weightTotal}%</Badge>}
          />

          {weightOverLimit && (
            <p role="alert" className="pb-2 text-12 text-bad">
              Total weight is {weightTotal}% — the maximum is 100%. Lower a weight
              before saving.
            </p>
          )}

          <div>
            {form.map((row) => (
              <div
                key={row.competency}
                className="grid grid-cols-1 items-center gap-x-4 gap-y-2 border-t border-line py-2 first:border-t-0 sm:grid-cols-[minmax(0,1fr)_168px_168px]"
              >
                <span className="text-14 text-ink">{row.label}</span>
                <label
                  htmlFor={`target-${row.competency}`}
                  className="flex items-center gap-2 whitespace-nowrap text-14 text-ink-3"
                >
                  Target
                  <input
                    id={`target-${row.competency}`}
                    type="number"
                    inputMode="decimal"
                    min="0"
                    max="100"
                    step={0.1}
                    value={row.target}
                    onChange={(e) => updateRow(row.competency, { target: e.target.value })}
                    className={`${inputClass} w-24 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none`}
                  />
                </label>
                <label
                  htmlFor={`weight-${row.competency}`}
                  className="flex items-center gap-2 whitespace-nowrap text-14 text-ink-3"
                >
                  Weight %
                  <input
                    id={`weight-${row.competency}`}
                    type="number"
                    inputMode="numeric"
                    min={0}
                    max={100}
                    step={5}
                    value={row.weightPct}
                    onChange={(e) => updateRow(row.competency, { weightPct: e.target.value })}
                    className={`${inputClass} w-24 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none`}
                  />
                </label>
              </div>
            ))}
          </div>

          {saveError && (
            <p role="alert" className="pt-2 text-12 text-bad">
              Not saved — {saveError}
            </p>
          )}

          <div className="flex flex-col lg:flex-row lg:items-end gap-3 pt-3 mt-2 border-t border-line">
            <div className="w-full lg:w-64">
              <Label htmlFor="kpi-template">Industry template</Label>
              <select
                id="kpi-template"
                className={inputClass}
                value={selectedTemplate}
                onChange={(e) => {
                  // The chosen preset stays visible as the current selection and
                  // loads its targets/weights into the fields; Save changes is
                  // what persists them.
                  const name = e.target.value;
                  setSelectedTemplate(name);
                  if (name) applyTemplate(name);
                }}
              >
                <option value="" disabled>Load a preset…</option>
                {Object.keys(templates).map((key) => (
                  <option key={key} value={key}>
                    {prettyTemplate(key)}
                  </option>
                ))}
              </select>
              <p className="mt-1 text-12 text-ink-3">
                Presets can be customized · Save changes updates this preset and your
                rubric
              </p>
            </div>
            <div className="flex items-center gap-2 lg:ml-auto">
              {isDirty && <span className="text-12 text-ink-3">Unsaved changes</span>}
              <Button
                variant="secondary"
                isLoading={resetMutation.isPending}
                onClick={() => resetMutation.mutate()}
              >
                Reset to defaults
              </Button>
              <Button
                variant="primary"
                disabled={!isDirty || weightOverLimit}
                isLoading={saveMutation.isPending}
                onClick={() => saveMutation.mutate()}
              >
                Save changes
              </Button>
            </div>
          </div>
        </section>
      )}

      {/* Rubric templates — per-employee presets (Employer only) */}
      {canEdit && (
        <section aria-label="Rubric templates">
          <SectionHead
            title="Rubric templates"
            subtitle="Named presets of the 5 competencies, assigned per employee"
            note={rubricTemplates.length ? <Badge variant="neutral">{rubricTemplates.length}</Badge> : null}
          />
          <p className="text-12 text-ink-3 mb-3 leading-relaxed">
            A template sets a target and weight for each competency and is assigned to one
            employee. Targets are 0–100 and the five weights total at most 100%. An employee
            without a template uses the organization rubric above.
          </p>

          {rubricTemplates.length === 0 ? (
            <p className="text-14 text-ink-3 py-2">No templates yet.</p>
          ) : (
            <ul className="divide-y divide-line mb-3">
              {rubricTemplates.map((template) => (
                <li key={template.id} className="flex items-center justify-between gap-3 py-2.5">
                  <div className="min-w-0">
                    <div className="text-14 text-ink break-words">{template.name}</div>
                    <div className="text-12 text-ink-3">
                      {(template.items || [])
                        .map((item) => {
                          const target = displayScore(item.target_score);
                          const weightPct = Math.round(Number(item.weight) * 100);
                          const weight = Number.isFinite(weightPct) ? `${weightPct}%` : '—';
                          return `${competencyLabel(item.competency)} ${target ?? '—'} · ${weight}`;
                        })
                        .join(' · ')}
                    </div>
                  </div>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-bad hover:bg-bad/10 shrink-0"
                    disabled={removeTemplateMutation.isPending}
                    onClick={() => removeTemplateMutation.mutate(template.id)}
                  >
                    Delete
                  </Button>
                </li>
              ))}
            </ul>
          )}

          <Button variant="secondary" onClick={() => setIsTemplateModalOpen(true)}>
            New template
          </Button>

          <Modal
            isOpen={isTemplateModalOpen}
            onClose={() => setIsTemplateModalOpen(false)}
            label="New rubric template"
            maxWidth="max-w-lg"
          >
            <h3 className="text-16 font-semibold text-ink">New rubric template</h3>
            <p className="text-12 text-ink-3 mt-1">
              Assigned per employee. Targets can be any value from 0 to 100.
            </p>

            <div className="mt-4">
              <Label htmlFor="tpl-name">Template name</Label>
              <input
                id="tpl-name"
                className={inputClass}
                value={templateName}
                maxLength={120}
                onChange={(e) => setTemplateName(e.target.value)}
                placeholder="e.g. Field Operations"
              />
            </div>

            <div className="mt-4 space-y-3">
              {templateRows.map((row) => (
                <div key={row.key} className="grid grid-cols-[1fr_88px_88px] items-end gap-2">
                  <Label>{competencyLabel(row.key)}</Label>
                  <div>
                    <Label htmlFor={`tpl-target-${row.key}`}>Target</Label>
                    <input
                      id={`tpl-target-${row.key}`}
                      className={inputClass}
                      type="number"
                      min="0"
                      max="100"
                      step="0.1"
                      value={row.target}
                      onChange={(e) => setTemplateRow(row.key, 'target', e.target.value)}
                    />
                  </div>
                  <div>
                    <Label htmlFor={`tpl-weight-${row.key}`}>Weight %</Label>
                    <input
                      id={`tpl-weight-${row.key}`}
                      className={inputClass}
                      type="number"
                      min="0"
                      max="100"
                      step="1"
                      value={row.weightPct}
                      onChange={(e) => setTemplateRow(row.key, 'weightPct', e.target.value)}
                    />
                  </div>
                </div>
              ))}
            </div>

            <div className="mt-3 flex items-center justify-between text-12">
              <span className="text-ink-3">Total weight</span>
              <span className={`font-num ${templateWeightOverLimit ? 'text-bad' : 'text-ink-2'}`}>
                {templateWeightTotal}% / 100%
              </span>
            </div>
            {templateWeightOverLimit && (
              <p role="alert" className="mt-1 text-12 text-bad">
                Total weight is {templateWeightTotal}% — the maximum is 100%. Lower a
                weight to create the template.
              </p>
            )}

            <div className="flex justify-end gap-3 pt-4 mt-4 border-t border-line">
              <Button type="button" variant="ghost" onClick={() => setIsTemplateModalOpen(false)}>
                Cancel
              </Button>
              <Button
                type="button"
                variant="primary"
                disabled={!templateName.trim() || templateWeightOverLimit}
                isLoading={createTemplateMutation.isPending}
                onClick={() => createTemplateMutation.mutate()}
              >
                Create template
              </Button>
            </div>
          </Modal>
        </section>
      )}


      {/* Configuration history — every KPI change is audited (Employer only) */}
      {canEdit && (
        <section aria-label="Configuration history">
          <SectionHead
            title="Configuration history"
            subtitle="Recent KPI target & weight changes"
            note={history.length ? <Badge variant="neutral">{history.length}</Badge> : null}
          />
          {history.length === 0 ? (
            <p className="py-3 text-14 text-ink-3">No configuration changes recorded yet.</p>
          ) : (
            <ul className="divide-y divide-line">
              {history.map((entry) => (
                <li
                  key={entry.id}
                  className="flex items-start justify-between gap-3 py-2.5"
                >
                  <div className="min-w-0">
                    <div className="text-14 text-ink break-words">
                      {entry.detail || entry.action}
                    </div>
                    <div className="text-12 text-ink-3">
                      {entry.actor_name || 'Unknown'} · {formatDate(entry.created_at, { withTime: true })}
                    </div>
                  </div>
                  <Badge variant="neutral">{entry.action}</Badge>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* Rating rubric — band headers render once; one row per competency */}
      <section aria-label="Rating rubric">
        <SectionHead
          title="Rating rubric"
          subtitle="What each score band means, per competency"
          note={<Badge variant="ok">Target {displayScore(TARGET)}</Badge>}
        />
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left align-top">
            <caption className="sr-only">
              Performance rating rubric — five competencies by score band
            </caption>
            <thead>
              <tr className="border-b border-line">
                <th
                  scope="col"
                  className="py-2.5 pr-4 font-normal align-bottom"
                  style={{ width: '22%' }}
                >
                  <span className="block text-12 text-ink-3">Competency</span>
                </th>
                {BANDS.map((b) => (
                  <th
                    key={b.key}
                    scope="col"
                    className="py-2.5 pr-4 font-normal align-bottom"
                    style={{ width: '19.5%' }}
                  >
                    <span className={`font-num text-12 ${TONE_TEXT[b.tone]}`}>{b.range}</span>
                    <span className="block text-12 text-ink-2 mt-0.5">{b.title}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {COMPETENCIES.map((c) => {
                const r = rubricMap[c.key];
                const weight = r ? Math.round(Number(r.weight) * 100) : null;
                const target = Number(r?.target_score ?? TARGET);
                return (
                  <tr key={c.key}>
                    <th scope="row" className="py-3.5 pr-4 align-top text-left">
                      <div className="text-14 font-semibold text-ink">{c.label}</div>
                      <div className="text-12 text-ink-3 mt-0.5 leading-relaxed">
                        {COMPETENCY_DESCRIPTIONS[c.key]}
                      </div>
                      <div className="text-12 text-ink-3 font-num mt-1.5">
                        {weight != null ? `Weight ${weight}% · ` : ''}Target{' '}
                        {displayScore(target)}
                      </div>
                    </th>
                    {RUBRIC_LEVELS[c.key].map((text, i) => (
                      <td
                        key={BANDS[i].key}
                        className="py-3.5 pr-4 align-top text-14 text-ink-2 leading-relaxed"
                      >
                        {text}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </Page>
  );
}
