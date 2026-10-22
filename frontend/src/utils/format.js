// Shared display helpers.

// Percentage of the maximum score (5.0). Display only: stored scores stay on the
// 1.0–5.0 scale, and the 4.0 standard remains the constant that governs pass/fail
// (ARCHITECTURE.md §2). This is a projection of the same number, never a second
// scale — so nothing may ever compare against it.
export function toPercent(score) {
  // A missing score must not render as "0%": Number(null) and Number('') are both
  // 0, so they are rejected before the numeric coercion (AGENTS.md §1.10).
  if (score === null || score === undefined || score === '') return null;
  const value = Number(score);
  if (!Number.isFinite(value)) return null;
  return Math.round((value / 5) * 100);
}

export function getInitials(name) {
  if (!name) return 'U';
  const parts = name.trim().split(/\s+/);
  return parts.length > 1
    ? (parts[0][0] + parts[1][0]).toUpperCase()
    : parts[0][0].toUpperCase();
}
