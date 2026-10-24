import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import ScoreLedger from './ScoreLedger';

const COMPETENCIES = [
  { key: 'task_completion', label: 'Task Completion', score: 90, target: 80 },
  { key: 'quality_of_work', label: 'Quality of Work', score: 42, target: 80 },
];

describe('ScoreLedger', () => {
  it('renders one accessible meter per competency with its value', () => {
    render(<ScoreLedger competencies={COMPETENCIES} />);
    const meters = screen.getAllByRole('meter');
    expect(meters).toHaveLength(2);
    expect(meters[0]).toHaveAttribute('aria-valuenow', '90');
    expect(meters[1]).toHaveAttribute('aria-valuenow', '42');
    expect(meters[0]).toHaveAttribute('aria-valuemin', '0');
    expect(meters[0]).toHaveAttribute('aria-valuemax', '100');
    expect(meters[0]).toHaveAttribute('aria-label', 'Task Completion score');
  });

  it('tones the numeral by score against the target', () => {
    render(<ScoreLedger competencies={COMPETENCIES} />);
    expect(screen.getByText('90').className).toContain('text-good');
    expect(screen.getByText('42').className).toContain('text-bad');
  });

  it('prints the score as a whole 0-100 value, with no second scale', () => {
    render(<ScoreLedger competencies={COMPETENCIES} />);
    expect(screen.getByText('90')).toBeInTheDocument();
    expect(screen.getByText('42')).toBeInTheDocument();
    expect(screen.queryByText(/\(\d+%\)/)).not.toBeInTheDocument();
  });

  it('shows the target notch and the competency descriptions', () => {
    render(<ScoreLedger competencies={COMPETENCIES} />);
    expect(screen.getAllByTitle('Target: 80')).toHaveLength(2);
    expect(screen.getByText(/Deliverables completed on schedule/)).toBeInTheDocument();
  });

  it('states each row status in words, not by colour alone', () => {
    // WCAG 1.4.1: the tone must not be the only cue. 90 clears the 80 standard,
    // 42 sits below the 60 gap floor.
    render(<ScoreLedger competencies={COMPETENCIES} />);
    expect(screen.getByText('meets')).toBeInTheDocument();
    expect(screen.getByText('critical gap')).toBeInTheDocument();
  });

  it('draws the band edges from the shared thresholds', () => {
    const { container } = render(<ScoreLedger competencies={COMPETENCIES} />);
    const track = container.querySelector('.sc-ledger__track');
    expect(track.style.getPropertyValue('--band-warn')).toBe('60%');
    expect(track.style.getPropertyValue('--band-good')).toBe('80%');
  });

  it('renders nothing extra for an empty competency list', () => {
    const { container } = render(<ScoreLedger competencies={[]} />);
    expect(container.querySelectorAll('.sc-ledger__row')).toHaveLength(0);
  });
});
