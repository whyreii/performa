import { describe, it, expect } from 'vitest';
import { getInitials, displayScore } from './format';

describe('displayScore', () => {
  // Scores are whole 0-100 values (ARCHITECTURE.md §2). The only job here is
  // rounding a computed average and refusing to invent a number.
  it('passes a whole score through unchanged', () => {
    expect(displayScore(0)).toBe(0);
    expect(displayScore(60)).toBe(60);
    expect(displayScore(80)).toBe(80);
    expect(displayScore(100)).toBe(100);
  });

  it('rounds a computed average to a whole number', () => {
    expect(displayScore(82.4)).toBe(82);
    expect(displayScore(82.6)).toBe(83);
    expect(displayScore(79.5)).toBe(80);
  });

  it('returns null for a missing score instead of inventing one', () => {
    expect(displayScore(undefined)).toBeNull();
    expect(displayScore(null)).toBeNull();
    expect(displayScore('')).toBeNull();
    expect(displayScore('abc')).toBeNull();
  });

  it('accepts a numeric string from the API', () => {
    expect(displayScore('82')).toBe(82);
    expect(displayScore('82.4')).toBe(82);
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
