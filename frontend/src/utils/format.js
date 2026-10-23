// Shared display helpers.

// A score is a whole 0-100 value (ARCHITECTURE.md §2). A computed average — the
// overall, a monthly rollup — is rounded for display and never for storage.
export function displayScore(value) {
  // A missing score must not render as "0": Number(null) and Number('') are both
  // 0, so they are rejected before the numeric coercion (AGENTS.md §1.10).
  if (value === null || value === undefined || value === '') return null;
  const number = Number(value);
  if (!Number.isFinite(number)) return null;
  return Math.round(number);
}

export function getInitials(name) {
  if (!name) return 'U';
  const parts = name.trim().split(/\s+/);
  return parts.length > 1
    ? (parts[0][0] + parts[1][0]).toUpperCase()
    : parts[0][0].toUpperCase();
}
