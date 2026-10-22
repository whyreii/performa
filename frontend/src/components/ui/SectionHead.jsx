import React from 'react';

// Canonical section header (layout grammar): a single line — title left, meta
// (subtitle + note) right — closed by a hairline rule. This is the iMac
// concept's quiet section label. The single definition of a section heading
// across the app — pages must not define their own CardHead/SectionHead. See
// docs/LAYOUT_GRAMMAR.md; enforced by backend/tests/guardrails/test_layout_grammar.py.
export default function SectionHead({ title, subtitle, note, className = '' }) {
  return (
    <div
      className={`flex items-baseline justify-between gap-3 pb-2 mb-3 border-b border-line${
        className ? ` ${className}` : ''
      }`}
    >
      <h2 className="min-w-0 truncate text-14 font-medium text-ink-2">{title}</h2>
      {subtitle || note ? (
        // `min-w-0` + `flex-wrap` let the meta block shrink and wrap instead of
        // forcing the page wider. With `flex-none` it could never go below its
        // content width, so a long subtitle made the whole page scroll sideways
        // on a phone.
        <div className="flex min-w-0 flex-wrap items-baseline justify-end gap-x-3 gap-y-1">
          {subtitle ? (
            <span className="min-w-0 truncate text-12 text-ink-3">{subtitle}</span>
          ) : null}
          {note ? <span className="shrink-0 text-12 text-ink-3">{note}</span> : null}
        </div>
      ) : null}
    </div>
  );
}
