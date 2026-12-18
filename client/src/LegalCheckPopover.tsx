import { useEffect, useState } from 'react'
import { serverBaseUrl } from './socket'
import { useDismissed } from './dismissedWarnings'
import './LegalCheckPopover.css'

interface LegalSummary { total: number; current: number; behind: number; examples: string[]; command: string }

/**
 * Dev client only (the owner, 2026-10-25): a strong warning, hovering over the page and closeable for the browser session (2026-11-03), while
 * evidence-scored employers lack a legal double check on or after their evidence score date. The release server will not
 * launch in that state (server LegalChecks.ts). The numbers come from the dev-only GET /api/dev/legal-check, polled every
 * minute; it vanishes when no employer is behind, or when it is closed. Never in a production build (import.meta.env.DEV).
 */
export default function LegalCheckPopover() {
  const [summary, setSummary] = useState<LegalSummary | null>(null)
  const [closed, close] = useDismissed('legal-check', 'legal')
  useEffect(() => {
    if (!import.meta.env.DEV) return undefined
    let alive = true
    const load = () => {
      fetch(`${serverBaseUrl}/api/dev/legal-check`)
        .then((response) => (response.ok ? response.json() : null))
        .then((value: LegalSummary | null) => { if (alive) setSummary(value) })
        .catch(() => { /* the server is down or is the live site: no warning to show */ })
    }
    load()
    const timer = window.setInterval(load, 60_000)
    return () => { alive = false; window.clearInterval(timer) }
  }, [])
  if (!import.meta.env.DEV || !summary || summary.behind <= 0 || closed) return null
  return (
    <div className="legal-check-popover" role="alert" aria-live="assertive">
      <button type="button" className="legal-check-popover__close" onClick={close} aria-label="Close this warning">✕</button>
      <strong>Release blocked: legal double check missing</strong>
      <p>
        {summary.behind.toLocaleString()} of {summary.total.toLocaleString()} evidence-scored employers have no legal double check dated on or after their evidence score.
        The release server will refuse to start until every one has.
      </p>
      {summary.examples.length > 0 && <p className="legal-check-popover__examples">For example: {summary.examples.join(', ')}</p>}
      <code>{summary.command}</code>
    </div>
  )
}
