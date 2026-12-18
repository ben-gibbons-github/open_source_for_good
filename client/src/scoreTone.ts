export type ScoreTone = 'emerald' | 'pale' | 'none'

/**
 * Tone for a 0-1 score pill: green from 90% as shown (the owner's ask, 2026-10-10, matching getScoreColors' top band),
 * everything else is pale.
 */
export function getScoreTone(score: number | undefined | null): ScoreTone {
  if (score == null || !Number.isFinite(score)) return 'none'
  if (Math.round(score * 100) >= 90) return 'emerald'
  return 'pale'
}
