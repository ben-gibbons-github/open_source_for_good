import type { ReactNode } from 'react'
import type { ScorecardScoreName } from './employerScorecard'
import { openScoreMatrix } from './scoreMatrixRoute'
import { ORG_HEALTH } from './scoreNames'
import './ScoreMatrixLink.css'

const TITLES: Record<ScorecardScoreName, string> = { impact: 'Impact', qualityOfLife: 'Quality of life', audit: ORG_HEALTH }

/**
 * Wraps an employer score (a badge in the job drawer or a pill on the employer's page): clicking or tapping it opens its rubric grades in a
 * tray (ScoreMatrixPanel.tsx). The "How was this score calculated?" text is gone (the owner, 2026-11-07: no score justification).
 */
export default function ScoreMatrixLink({ companyName, score, children, scored = true }: {
  companyName?: string
  score: ScorecardScoreName
  children: ReactNode
  /** False when the score is not given yet: the badge is shown as it is and clicking it does nothing (the owner, 2026-11-07). */
  scored?: boolean
}) {
  const name = String(companyName ?? '').trim()
  if (!name || !scored) return <>{children}</>
  const open = () => openScoreMatrix(name, score)
  return (
    <span
      className="score-link"
      role="link"
      tabIndex={0}
      aria-label={`${TITLES[score]} score: see its grades`}
      onClick={(event) => {
        event.stopPropagation()
        open()
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          open()
        }
      }}
    >
            {children}
    </span>
  )
}
