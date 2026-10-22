import { describe, it, expect } from 'vitest';
import { getInitials, toPercent } from './format';

describe('toPercent', () => {
  // Display-only projection of the 1.0–5.0 scale: the statutory standard stays
  // 4.0, so these numbers must never be compared against a 0–100 threshold.
  it('maps the scale linearly, with the 4.0 standard at 80%', () => {
    expect(toPercent(1.0)).toBe(20);
    expect(toPercent(3.0)).toBe(60);
    expect(toPercent(4.0)).toBe(80);
    expect(toPercent(5.0)).toBe(100);
  });

  it('rounds to a whole percent', () => {
    expect(toPercent(3.65)).toBe(73);
    expect(toPercent(4.02)).toBe(80);
  });

  it('returns null for a missing score instead of inventing one', () => {
    expect(toPercent(undefined)).toBeNull();
    expect(toPercent(null)).toBeNull();
    expect(toPercent('')).toBeNull();
    expect(toPercent('abc')).toBeNull();
  });

  it('accepts a numeric string from the API', () => {
    expect(toPercent('4.5')).toBe(90);
  });
});

describe('getInitials', () => {
  it('takes the first letters of the first two words', () => {
    expect(getInitials('Maria Midterm')).toBe('MM');
  });

  it('handles a single word and empty input', () => {
    expect(getInitials('Cher')).toBe('C');
    expect(getInitials('')).toBe('U');
  });
});
