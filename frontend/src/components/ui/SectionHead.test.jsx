import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import SectionHead from './SectionHead';

describe('SectionHead', () => {
  it('renders the title, subtitle and note', () => {
    render(
      <SectionHead title="Rubric template" subtitle="A named preset" note="Standard 4.0" />
    );

    expect(screen.getByRole('heading', { name: 'Rubric template' })).toBeInTheDocument();
    expect(screen.getByText('A named preset')).toBeInTheDocument();
    expect(screen.getByText('Standard 4.0')).toBeInTheDocument();
  });

  it('lets the meta block shrink and wrap instead of widening the page', () => {
    // Regression: with `flex-none` the meta block could never go below its content
    // width, so a long subtitle pushed the whole page into horizontal scroll on a
    // phone (the employee record scrolled 121px sideways at 390px).
    render(
      <SectionHead
        title="Feature importance"
        subtitle="Feature importance for legal defensibility"
        note="Random Forest"
      />
    );

    const note = screen.getByText('Random Forest');
    const meta = note.parentElement;

    expect(meta.className).not.toMatch(/flex-none/);
    expect(meta.className).toMatch(/min-w-0/);
    expect(meta.className).toMatch(/flex-wrap/);
    // The note stays intact; the subtitle is the part that yields.
    expect(note.className).toMatch(/shrink-0/);
    expect(screen.getByText('Feature importance for legal defensibility').className).toMatch(
      /min-w-0/
    );
  });

  it('renders no meta block when there is neither subtitle nor note', () => {
    const { container } = render(<SectionHead title="Just a title" />);

    expect(screen.getByRole('heading', { name: 'Just a title' })).toBeInTheDocument();
    expect(container.querySelectorAll('div')).toHaveLength(1);
  });
});
