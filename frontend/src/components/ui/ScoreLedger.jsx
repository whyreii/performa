import React from 'react';
import { COMPETENCY_DESCRIPTIONS } from '../../config/domain';
import { displayScore } from '../../utils/format';
import { scoreTone, TONE_BG, TONE_TEXT } from '../../utils/status';

// Canonical competency scorecard: one ledger row per competency — the numeral is
// the hero, with a hairline track carrying the fixed target notch. The fill and
// the numeral share one status tone (>= target ok · >= 3.0 warn · else bad), so
// the score is encoded once, consistently. Exposes role="meter" for AT.
export default function ScoreLedger({ competencies = [] }) {
  return (
    <div className="sc-ledger">
      {competencies.map((comp) => {
        const score = Number(comp.score) || 0;
        const target = Number(comp.target) || 0;
        const tone = scoreTone(score, target);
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
              >
                <i style={{ left: `${target}%` }} title={`Target: ${displayScore(target)}`} />
                <b className={TONE_BG[tone]} style={{ width: `${score}%` }} />
              </div>
            </div>
            <span className={`sc-ledger__v ${TONE_TEXT[tone]}`}>{displayScore(score)}</span>
          </div>
        );
      })}
    </div>
  );
}
