import type { MouseEvent, ReactNode } from 'react'
import Icon from './Icon'
import HoverTip from './HoverTip'
import { openReport, type ReportTarget } from './ReportDialog'
import { SCORING_DISCLAIMER } from './scoringDisclaimer'
import './AiProvenance.css'

/** "1 Oct 2026" from YYYY-MM-DD (the date as given when it can't be read). */
function formatEvaluatedAt(date: string): string {
  const parsed = new Date(`${date.slice(0, 10)}T00:00:00`)
  return Number.isNaN(parsed.getTime()) ? date : parsed.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

/**
 * The small line that goes with every AI summary: that AI wrote it and it's an analytical evaluation rather than a
 * statement of fact (the full disclaimer on hover), when, and "Report an error", which opens the feedback form filled in
 * with what it's about (the owner, 2026-10-08): the job a job's summary describes, else the employer. It sits at the right
 * of the summary's sources row (SummaryFoot).
 */
export default function AiProvenance({ employerName, evaluatedAt, report, onReport }: {
  employerName?: string
  evaluatedAt?: string
  /** What a report is about: a job's summary passes the job; without it, the employer (or the site, with no name). */
  report?: ReportTarget
  /** Called as "Report an error" opens the feedback form (a popover holding the line closes itself). */
  onReport?: () => void
}) {
  const named = String(employerName ?? '').trim()
  const name = named || 'this employer'
  const target: ReportTarget = report ?? (named ? { kind: 'employer', targetKey: named, targetLabel: named } : { kind: 'site' })
  // Inside clickable tiles: the line's links work without opening the tile.
  const stop = (event: MouseEvent) => event.stopPropagation()
  return (
    // A div, not a p: cards style their paragraphs (the employer card's would make it 13px and dark).
    <div className="ai-provenance" onClick={stop}>
      <span className="ai-provenance__item">
        <Icon name="auto_awesome" />
        Written by AI: <HoverTip className="ai-provenance__disclaimer" tabIndex={0} tip={SCORING_DISCLAIMER} tipClassName="hover-tip--wide hover-tip--over-drawer">analytical evaluation, not fact</HoverTip>
      </span>
      {evaluatedAt && (
        <span className="ai-provenance__item">
          Evaluated {formatEvaluatedAt(evaluatedAt)}
        </span>
      )}
      <span className="ai-provenance__item">
        <a
          className="ai-provenance__report"
          href="/contact"
          title={`Report an error in what we say about ${target.targetLabel ?? name}`}
          onClick={(event) => {
            event.preventDefault()
            event.stopPropagation()
            onReport?.()
            openReport(target)
          }}
        >
          Report an error
        </a>
      </span>
    </div>
  )
}

/** A summary's sources dropdown and its AI line on one row: sources at the left, the line out of the way at the right. */
export function SummaryFoot({ children }: { children: ReactNode }) {
  return <div className="summary-foot">{children}</div>
}
