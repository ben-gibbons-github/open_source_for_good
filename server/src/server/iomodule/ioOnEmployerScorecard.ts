import type { Socket } from 'socket.io';

import scrapedEmployerCache from '../../scraping/core/ScrapedEmployerCache.js';
import { explainScorecard, scorecardCategory, scorecardConfigFor, scorecardMatrix, type ScoreExplanation, type ScorecardCategory, type ScorecardMatrix, type ScoreName } from '../../searching/scorecard/CompanyScorecard.js';
import { claimQuotes, researchDay, withCitationContext, withPassages } from '../../searching/scorecard/Citations.js';
import { getEmployerScorecard } from '../../searching/scorecard/EmployerScorecardStore.js';
import { scoredWith, type ScoredWith } from '../../searching/scorecard/ScoredWith.js';
import { displayScore, isDisplayLayerEnabled } from '../../searching/scorecard/DisplayLayer.js';
import { getTypeQuestions } from '../../searching/scorecard/ScoreLayer.js';
import { balanceFor, categoryBalance, categoryBalanceNote, isCategoryBalanceEnabled } from '../../searching/scorecard/CategoryBalanceLayer.js';
import { getEffectiveUnifiedCompanyAiScores } from '../../searching/SearchCompanyAiUnified.js';
import { rubricGradeOfSpelling } from '../../searching/scorecard/RubricGrades.js';
import { callbackRateLimitError, consumeLeakyBucket, emitRateLimitError } from '../rateLimit/RateLimit.js';

interface EmployerScorecardResponse {
  /** How each score came from the employer's scorecard; null when its scores don't come from one (older prompts). */
  explanation: Record<ScoreName, ScoreExplanation> | null;
  limited?: { audit: boolean; qualityOfLife: boolean };
  /** Asked with matrix: every question's possible answers and the rules (the scorecard tray), the employer's name and when it was scored. */
  matrix?: Record<ScoreName, ScorecardMatrix>;
  employerName?: string;
  /**
   * With matrix (9.101.0): the category the employer is evaluated as (its organisation type's name and group) and how many
   * questions its tray lists: the same questions for every employer of the type (the owner, 2026-10-22).
   */
  category?: ScorecardCategory;
  evaluatedAt?: string;
  /** With matrix: what scored it (the medals view's debug block): the answer's pipeline, model and date, the scoring's weights. */
  scoredWith?: ScoredWith;
  /**
   * 2026-11-05 (the owner: the rubric grades replace the medal-based scores): the employer's rubric grade, which the scoring window
   * shows in place of the medal tray. When it is there the response carries no explanation or matrix.
   */
  rubric?: RubricPayload;
  error?: string;
}

/** What the scoring window shows of a rubric grade (rubricGrading.md): the three scores, the overall and the rubric's version (no justification: the owner, 2026-11-07). */
export interface RubricPayload {
  impact: number;
  qualityOfLife: number;
  orgHealth: number;
  overall: number;
  /** The rubric's own view that the employer should not be listed (overall under 50 or Impact 40 or below). */
  hide: boolean;
  version: string;
  gradedAt: number;
  /** The employer's three category types (rubricCategories.md), `none` padding last; empty until categorised. */
  categories: string[];
}

/** The step that takes a score from its scorecard's sum to the score visitors see (DisplayLayer.ts). */
const LEVELLED = 'Put on the same scale as Impact';

/**
 * A breakdown as visitors see the score (2026-10-17, the owner: "the old unweighted org health + QoL scores are shown on
 * the 'more info' medals tab"): Org Health and QoL pass through the display layer like the tiles' scores, so the sum ends
 * with a step from the scorecard's own score to the shown one (the tile's own figure, `target`), and every "score if
 * changed" is shown the same way. The points stay the scorecard's own (they're what each answer earns).
 */
export function shown<T extends ScoreExplanation & { rows?: ScorecardMatrix['rows'] }>(explanations: Record<ScoreName, T>, target: { audit: number; qualityOfLife: number }): Record<ScoreName, T> {
  if (!isDisplayLayerEnabled()) return explanations;
  const out = { ...explanations };
  for (const name of ['audit', 'qualityOfLife'] as const) {
    const ex = explanations[name];
    if (!ex) continue;
    const final = target[name];
    const step = final - ex.final;
    out[name] = {
      ...ex,
      final,
      added: Math.abs(step) >= 0.5 ? [...ex.added, { label: LEVELLED, points: step }] : ex.added,
      ...(ex.rows ? {
        rows: ex.rows.map((row) => ({
          ...row,
          options: row.options.map((option) => (option.score === undefined ? option : { ...option, score: displayScore(name, option.score) })),
        })),
      } : {}),
    };
  }
  return out;
}

/**
 * 9.107.0, the category balance (CategoryBalanceLayer.ts): Impact as the tiles show it, the stored breakdown ending with a last
 * "Balanced across impact categories" step (its points, the same for every employer of the type or purpose category), and
 * every "score if changed" moved by the same points, so the tray adds up to the shown score.
 */
export function balanced<T extends ScoreExplanation & { rows?: ScorecardMatrix['rows'] }>(explanations: Record<ScoreName, T>, impactAnswers: Record<string, unknown> | undefined, plural: string): Record<ScoreName, T> {
  const ex = explanations.impact;
  if (!ex || !isCategoryBalanceEnabled()) return explanations;
  const balance = categoryBalance();
  const { points, category } = balanceFor(impactAnswers, balance);
  if (!balance || Math.abs(points) < 0.005 || !(ex.final > 0)) return explanations;
  const clamp = (value: number) => Math.max(0, Math.min(100, value));
  const final = clamp(ex.final + points);
  return {
    ...explanations,
    impact: {
      ...ex,
      final,
      added: [...ex.added, { label: categoryBalanceNote(plural, points, balance.target, category), points: final - ex.final }],
      ...(ex.rows ? {
        rows: ex.rows.map((row) => ({ ...row, options: row.options.map((option) => (option.score === undefined ? option : { ...option, score: clamp(option.score + points) })) })),
      } : {}),
    },
  };
}

/** The scorecard breakdown behind an employer's scores (the score popovers, on first hover), or its whole scorecard (the tray). */
export function registerEmployerScorecardSocketOn(options: { socket: Socket }): void {
  const { socket } = options;
  socket.on('employer:scorecard', (payload: { companyName?: string; matrix?: boolean }, callback?: (response: EmployerScorecardResponse) => void) => {
    if (typeof callback !== 'function') return;
    if (!consumeLeakyBucket(socket.id, 'employer:scorecard')) {
      emitRateLimitError(socket, 'employer:scorecard');
      callbackRateLimitError(callback, { explanation: null, error: 'Rate limit exceeded for the scorecard breakdown' });
      return;
    }
    try {
      const name = String(payload?.companyName ?? '').trim();
      const rubric = rubricGradeOfSpelling(name);
      if (rubric) {
        const named = name ? scrapedEmployerCache.getCachedEmployerByName(name) : null;
        callback({
          explanation: null,
          employerName: String(named?.name ?? name),
          rubric: {
            impact: rubric.impact, qualityOfLife: rubric.qol, orgHealth: rubric.org, overall: rubric.overall, hide: rubric.hide === 1,
            version: rubric.version, gradedAt: rubric.gradedAt, categories: rubric.categories ?? [],
          },
        });
        return;
      }
      // The owner, 2026-11-07: "no score justification is required and none should be sent to the client". The medal-era breakdown (explanation, matrix,
      // sources behind each answer, how the score was fitted) is a justification: it is sent only when the server is started with MEDAL_VIEWER=1, which
      // is the pair of the client's VITE_MEDAL_VIEWER=1 build (client/src/legacy/MedalViewer.tsx).
      if (process.env.MEDAL_VIEWER !== '1') {
        callback({ explanation: null });
        return;
      }
      const employer = name ? scrapedEmployerCache.getCachedEmployerByName(name) : null;
      const scorecard = employer ? getEmployerScorecard(String(employer.name ?? name).trim().toLowerCase()) : null;
      // The scoring that reads its answers: the live one, or (an employer not yet asked again since v11's adoption) the
      // frozen one they were written under, whose scores it keeps (scorecardConfigFor).
      const config = scorecard ? scorecardConfigFor(scorecard.scorecardVersion) : null;
      // Asked again with another prompt since (its scores aren't the scorecard's), or answers no scoring here can read.
      if (!employer || !scorecard || !config || String(employer.promptVersion ?? '') !== scorecard.promptVersion) {
        callback({ explanation: null });
        return;
      }
      const employerName = String(employer.name ?? name);
      const evaluatedAt = scorecard.savedAtMs > 0 ? new Date(scorecard.savedAtMs).toISOString().slice(0, 10) : undefined;
      // Each cited source with the passage its answer rests on (the checker's quote, else the matched one), the search
      // behind it and the research's day; the wording dated (Citations.ts, 2026-10-05).
      const employerKey = String(employer.name ?? name).trim().toLowerCase();
      const quotes = claimQuotes(employerKey);
      // The day the research ran, not the day the scorecard was last saved (a reapply or the tier call saves it again).
      const researchedAt = researchDay(employerKey) ?? evaluatedAt;
      // The scores the tiles show (display layer applied), which the breakdown's sums end at.
      const effective = getEffectiveUnifiedCompanyAiScores(employer);
      const tile = { audit: effective.auditScore, qualityOfLife: effective.qualityOfLifeScore };
      const served = <T,>(value: T) => withCitationContext(withPassages(value, scorecard.passages, quotes), employerName, researchedAt);
      const matrix = payload?.matrix ? scorecardMatrix(config, scorecard.answers, scorecard.sources, scorecard.checked) : null;
      // 9.107.0: the category balance's last step on Impact (CategoryBalanceLayer.ts).
      const impactAnswers = scorecard.answers?.impact as Record<string, unknown> | undefined;
      const balanceType = String(impactAnswers?.organisation_type ?? '');
      const plural = getTypeQuestions()?.types[balanceType]?.plural ?? `${balanceType.replace(/_/g, ' ')} employers`;
      const onTop = <T extends ScoreExplanation & { rows?: ScorecardMatrix['rows'] }>(value: Record<ScoreName, T>) => balanced(shown(value, tile), impactAnswers, plural);
      callback({
        explanation: served(onTop(explainScorecard(config, scorecard.answers, scorecard.sources, scorecard.checked))),
        limited: { audit: scorecard.scores.auditLimited, qualityOfLife: scorecard.scores.qualityOfLifeLimited },
        ...(matrix ? {
          matrix: served(onTop(matrix)),
          employerName,
          category: scorecardCategory(scorecard.answers, matrix),
          ...(evaluatedAt ? { evaluatedAt } : {}),
          scoredWith: scoredWith(employerKey, scorecard, config),
        } : {}),
      });
    } catch (error) {
      console.warn('[EmployerScorecard] Breakdown failed:', error);
      callback({ explanation: null, error: 'The scorecard breakdown is unavailable' });
    }
  });
}
