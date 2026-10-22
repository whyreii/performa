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

// The inverse of toPercent: a 1–100 rating becomes the 1.00–5.00 value that is
// actually stored. Lossless for whole percentages, because 1–5 in 0.05 steps is
// exactly 20–100 (85 -> 4.25 -> 85). Never store a percentage: the 4.0 standard,
// the Random Forest features and the audit chain are all 1.0–5.0.
export function percentToScore(pct) {
  // Same guard as toPercent: Number('') and Number(null) are 0, which would clamp
  // up to a real 1.0 score for a rating the supervisor never entered.
  if (pct === null || pct === undefined || pct === '') return null;
  const value = Number(pct);
  if (!Number.isFinite(value)) return null;
  return Math.round((Math.min(100, Math.max(1, value)) / 20) * 100) / 100;
}

export function getInitials(name) {
  if (!name) return 'U';
  const parts = name.trim().split(/\s+/);
  return parts.length > 1
    ? (parts[0][0] + parts[1][0]).toUpperCase()
    : parts[0][0].toUpperCase();
}
