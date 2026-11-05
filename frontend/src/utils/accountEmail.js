// Display-only preview of the sign-in address the server will generate.
//
// The authoritative rule lives in `backend/routers/admin.py::_email_local_part`
// (diacritics folded, non-alphanumerics to dots, collisions suffixed). This
// mirrors it closely enough to show the Admin what to expect; the server's
// answer is the one that is stored, so a rare mismatch (e.g. a collision suffix)
// is corrected by the success message.
export function emailLocalPart(firstName = '', lastName = '') {
  const raw = `${firstName}.${lastName}`;
  const ascii = raw
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^\x00-\x7F]/g, '')
    .toLowerCase();
  const slug = ascii
    .replace(/[^a-z0-9]+/g, '.')
    .replace(/^\.+|\.+$/g, '');
  return slug || 'user';
}

export function previewEmail(firstName, lastName, domain) {
  const host = (domain || '').trim().replace(/^@/, '') || 'performa.quest';
  return `${emailLocalPart(firstName, lastName)}@${host}`;
}
