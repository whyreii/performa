import React from 'react';
import { COMPETENCY_DESCRIPTIONS, CRITICAL_GAP_FLOOR, TARGET } from '../../config/domain';
import { displayScore } from '../../utils/format';
import { scoreTone, TONE_BG, TONE_TEXT } from '../../utils/status';

// Canonical competency scorecard: one ledger row per competency — the numeral is
// the hero, with a hairline track carrying the fixed target notch. The fill and
// the numeral share one status tone, and the tone is also stated in words so the
// status is never conveyed by colour alone (WCAG 1.4.1). The track is shaded into
// its bands (below the gap floor / below the standard / at or above it) so a score
// reads against the scale instead of looking like a progress bar.
export default function ScoreLedger({ competencies = [] }) {
  return (
    <div className="sc-ledger">
      {competencies.map((comp) => {
        const score = Number(comp.score) || 0;
        const target = Number(comp.target) || 0;
        const tone = scoreTone(score, target);
        const status = tone === 'ok' ? 'meets' : tone === 'warn' ? 'below' : 'critical gap';
        return (
          <div key={comp.key} className="sc-ledger__row">
            <div className="sc-ledger__l">
              <div className="sc-ledger__n">{comp.label}</div>
              <div className="sc-ledger__d">
                {COMPETENCY_DESCRIPTIONS[comp.key] || 'Core competency'}
              </div>
              <div
                className="sc-ledger__track"
                role="meter"
                aria-valuenow={score}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-label={`${comp.label} score`}
                // Band edges come from the shared domain constants, never from CSS
                // literals, so the shading cannot drift from the thresholds.
                style={{
                  '--band-warn': `${CRITICAL_GAP_FLOOR}%`,
                  '--band-good': `${TARGET}%`,
                }}
              >
                <i style={{ left: `${target}%` }} title={`Target: ${displayScore(target)}`} />
                <b className={TONE_BG[tone]} style={{ width: `${score}%` }} />
              </div>
            </div>
            <span className="sc-ledger__v">
              <span className={TONE_TEXT[tone]}>{displayScore(score)}</span>
              <span className="sc-ledger__s">{status}</span>
            </span>
          </div>
        );
      })}
    </div>
  );
}
