import { describe, it, expect } from 'vitest';
import { getInitials, toPercent, percentToScore } from './format';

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

describe('percentToScore', () => {
  // The inverse of toPercent, and the value that is actually stored: the 4.0
  // standard, the Random Forest features and the audit chain are all 1.0–5.0, so
  // a percentage must never reach the API.
  it('divides by 20 so a whole percentage round-trips', () => {
    expect(percentToScore(80)).toBe(4);
    expect(percentToScore(85)).toBe(4.25);
    expect(percentToScore(93)).toBe(4.65);
    expect(percentToScore(100)).toBe(5);
  });

  it('round-trips every whole percentage exactly', () => {
    for (let pct = 1; pct <= 100; pct += 1) {
      expect(toPercent(percentToScore(pct))).toBe(pct);
    }
  });

  it('clamps to the storable 1.0-5.0 range', () => {
    expect(percentToScore(0)).toBe(0.05);
    expect(percentToScore(-40)).toBe(0.05);
    expect(percentToScore(250)).toBe(5);
  });

  it('returns null for a missing rating instead of inventing a score', () => {
    expect(percentToScore('')).toBeNull();
    expect(percentToScore(null)).toBeNull();
    expect(percentToScore(undefined)).toBeNull();
    expect(percentToScore('abc')).toBeNull();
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
