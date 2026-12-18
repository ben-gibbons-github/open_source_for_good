import { fitCurve, fitCurveEnds } from '../../searchIndex/indexedResumeScore.js'
import { normalizeResumeText } from '../../searchIndex/resumeNormalize.js'
import { queryWords } from '../../searchIndex/searchText.js'
import { FILLER_TOKENS } from '../FillerTokens.js'

// Résumé scores relative to the search (2026-10-17, the owner: "there needs to be some kind of resume score scaling during
// the search ... It's ok that the resume scores are relative, not absolute"). A résumé's scores sit on a scale that
// depends on the résumé (its length, its wording, a PDF's extraction): a long PDF's best match showed 33% while a short
// résumé's showed 100%, and a résumé on a low scale was outvoted by the employer scores in every total. Now each search
// lifts its résumé scores so its best match reaches the top of the scale: every score is multiplied by the same factor
// before the fit curve (indexedResumeScore.fitCurve), so the order of the jobs by résumé never changes, only how much
// the résumé part weighs in the total.
// - Up only: a search whose best match already reaches the full fit is unchanged.
// - At most MAX_STRETCH: a résumé with no real fit in the index doesn't see a weak match shown as a full one.
// - A job the curve put at 0 stays at 0: a mismatch is never lifted.
// The factor is remembered per résumé, so the job tray and a single job's lookup show the score the search did.
// RESUME_STRETCH=false turns it off; RESUME_STRETCH_MAX sets the ceiling.

const ENABLED = String(process.env.RESUME_STRETCH ?? 'true').toLowerCase() !== 'false'
const MAX_STRETCH = Number(process.env.RESUME_STRETCH_MAX ?? 2)
const REMEMBERED = 64
// 2026-10-17 night (agent/resume-improver-log.md round 7; python/experiments/2026-10-17_resume_weird_shapes.ipynb): a
// near-empty extraction ("Page 1 of 2") showed an 88% best match after the stretch. resumeNormalize.ts now drops page
// lines, so it scores 0 and isn't stretched. A guard on short résumés was tried and is off: RESUME_STRETCH_MIN_WORDS=25
// (no stretch under 25 meaningful words) cut a title-only résumé's top 20 in the total from 0.92 fitting to 0.43 and a
// one-line one's from 0.95 to 0.80, and changed nothing else (no yardstick résumé has fewer than 31). Off by default.
const minWords = () => Number(process.env.RESUME_STRETCH_MIN_WORDS ?? 0)

const remembered = new Map<string, number>()

function keyOf(resumeText: string): string {
  // Cheap and stable: the length and three slices, as SearchResumeMatch's score cache does.
  const text = resumeText.trim()
  return `${text.length}|${text.slice(0, 64)}|${text.slice(text.length >> 1, (text.length >> 1) + 64)}|${text.slice(-64)}`
}

/** The score before the fit curve, for a curved score strictly between 0 and 1 (the curve is linear there). */
function beforeCurve(curved: number): number {
  const ends = fitCurveEnds()
  return ends.on ? ends.floor + curved * (ends.full - ends.floor) : curved
}

/** Whether a résumé has words enough for its scores to be stretched (RESUME_STRETCH_MIN_WORDS meaningful words after tidying; a
 *  letter-spaced run counts as one word here, as the index's vocabulary isn't at hand). */
export function stretchAllowed(resumeText: string): boolean {
  const min = minWords()
  return min <= 0 || queryWords(normalizeResumeText(resumeText), FILLER_TOKENS).length >= min
}

/** The factor that lifts a search's best résumé score (curved) to the full fit: 1 when it already reaches it. */
export function stretchFor(bestCurved: number): number {
  if (!ENABLED || !(bestCurved > 0) || bestCurved >= 1) return 1
  const ends = fitCurveEnds()
  const target = ends.on ? ends.full : 1
  return Math.max(1, Math.min(MAX_STRETCH, target / beforeCurve(bestCurved)))
}

/** One curved résumé score under a search's factor. */
export function stretchScore(curved: number, factor: number): number {
  if (factor === 1 || !(curved > 0) || curved >= 1) return curved
  return fitCurveEnds().on ? fitCurve(beforeCurve(curved) * factor) : Math.min(1, curved * factor)
}

/**
 * A search's résumé scores lifted in place, its totals moved by the difference (the résumé part times its weight),
 * and the factor remembered for the résumé. Returns the factor.
 */
export function stretchResumeScores(
  wrappers: Array<{ scores: { resume?: number }; totalScore: number }>,
  resumeText: string,
  resumeWeight: number,
): number {
  if (!ENABLED || resumeText.trim() === '' || wrappers.length === 0) return 1
  if (!stretchAllowed(resumeText)) {
    remember(resumeText, 1)
    return 1
  }
  let best = 0
  for (const wrapper of wrappers) best = Math.max(best, wrapper.scores.resume ?? 0)
  const factor = stretchFor(best)
  remember(resumeText, factor)
  applyResumeStretch(wrappers, factor, resumeWeight)
  return factor
}

/** A known factor (a single job's lookup, an employer's jobs: rememberedStretch) applied as stretchResumeScores does. */
export function applyResumeStretch(
  wrappers: Array<{ scores: { resume?: number }; totalScore: number }>,
  factor: number,
  resumeWeight: number,
): void {
  if (factor === 1) return
  for (const wrapper of wrappers) {
    const before = wrapper.scores.resume ?? 0
    const after = stretchScore(before, factor)
    if (after !== before) {
      wrapper.scores.resume = after
      wrapper.totalScore += (after - before) * resumeWeight
    }
  }
}

function remember(resumeText: string, factor: number): void {
  const key = keyOf(resumeText)
  remembered.delete(key)
  remembered.set(key, factor)
  while (remembered.size > REMEMBERED) remembered.delete(remembered.keys().next().value!)
}

/** The factor the last search with this résumé used (1 before any search with it). */
export function rememberedStretch(resumeText: string): number {
  if (!ENABLED || resumeText.trim() === '') return 1
  return remembered.get(keyOf(resumeText)) ?? 1
}

/** For tests. */
export function resetResumeStretchForTesting(): void {
  remembered.clear()
}
