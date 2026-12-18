/**
 * scoreColors.ts
 *
 * Universal score-to-colour mapping shared by JobTile and JobTileStatsPopover.
 * Returns inline-style properties so both components stay visually identical
 * without needing to synchronise CSS class names.
 *
 * Usage:
 *   const colors = getScoreColors(0.85)
 *   <div style={colors}>…</div>
 *
 * @param score  0–1 fraction (e.g. 0.85 = 85%). Values > 1 are clamped to the
 *               top tier. Pass undefined/null/NaN to get the "no data" grey.
 */
export interface ScoreColors {
  background: string
  borderColor: string
  color: string
  boxShadow?: string
}

// The colours themselves are CSS variables (redesign.css :root), so the dark theme (scripts/darkTheme.ts) reaches them.
const band = (name: string, glow = false): ScoreColors => ({
  background: `var(--score-${name}-bg)`,
  borderColor: `var(--score-${name}-border)`,
  color: `var(--score-${name}-fg)`,
  ...(glow ? { boxShadow: `var(--score-${name}-shadow)` } : {}),
})

export function getScoreColors(score: number | undefined | null): ScoreColors {
  if (score == null || !Number.isFinite(score)) return band('none')
  // ≥ 90% as shown (the owner's ask, 2026-10-10: green from 90, not 100) — soft mint, bright teal border with glow
  if (Math.round(score * 100) >= 90) return band('top', true)
  // Below 90% the blue and green bands reach about 25% further down before fading to grey (the owner's ask, 2026-10-10).
  // 60–90% — soft blue, teal-green border
  if (score >= 0.6) return band('high')
  // 45–60% — lighter blue, teal-green border
  if (score >= 0.45) return band('good')
  // 30–45% — soft blue, soft blue border
  if (score >= 0.3) return band('mid')
  // 15–30% — grey, soft blue border
  if (score >= 0.15) return band('low')
  // < 15% — grey, grey border
  return band('none')
}
