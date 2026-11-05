// Human-readable labels for the audit log's action codes.
//
// The codes (`auth.login`, `kpi_template.update`, …) stay the canonical values:
// they are what `record_activity` writes and what the API returns. This module is
// display-only, so the log reads as plain English without changing the data or
// the contract. Unknown codes fall back to a de-slugged sentence, so a new
// backend action still renders sensibly instead of showing raw punctuation.
const ACTION_LABELS = {
  'auth.login': 'Signed in',
  'auth.register': 'Account registered',
  'auth.consent': 'Privacy consent given',
  'auth.password_reset_requested': 'Password reset requested',
  'auth.password_reset': 'Password reset',
  'auth.email_verified': 'Email verified',

  'user.create': 'User account created',
  'user.status': 'User account status changed',

  'employee.create': 'Employee added',
  'employee.assign': 'Employee assigned (clock started)',
  'employee.status': 'Employee decision recorded',
  'employee.kpi_template': 'Rubric template assigned',
  'employee.acknowledge_standards': 'Standards acknowledged',

  'evaluation.submit': 'Weekly rating submitted',
  'rollup.generate': 'Monthly rollup generated',

  'plan.sign_off': 'Training plan decision',
  'plan.complete': 'Training completed',
  'summary.dispatch': 'Monthly summary sent',
  'summary.acknowledge': 'Monthly summary acknowledged',
  'milestone.dispatch': 'Milestone alerts sent',

  'kpi.update': 'KPI target updated',
  'kpi.reset': 'KPI reset to defaults',
  'kpi.preset_update': 'Industry preset customised',
  'kpi_template.create': 'Rubric template created',
  'kpi_template.update': 'Rubric template updated',
  'kpi_template.delete': 'Rubric template deleted',

  'organization.rename': 'Organization renamed',
  'report.delete': 'Report deleted',
};

export function actionLabel(action) {
  if (!action) return '—';
  const known = ACTION_LABELS[action];
  if (known) return known;

  // Fallback: `custom_kpi.deactivate` -> "Custom kpi deactivate"
  const words = String(action).replace(/[._]+/g, ' ').trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export { ACTION_LABELS };
