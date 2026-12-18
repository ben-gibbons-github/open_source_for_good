import { useEffect, useState } from 'react'
import { serverBaseUrl } from './socket'
import { useDismissed } from './dismissedWarnings'
import './ScoredCoveragePopover.css'

interface Coverage { employers: number; scoredEmployers: number; employersPct: number; jobs: number; scoredJobs: number; jobsPct: number; at: number }

/**
 * Dev client only (the owner, 2026-11-07): a closeable popover with how many employers and jobs have a rubric score, and what
 * share of all they are. The numbers come from the dev-only GET /api/dev/scored-coverage (refreshed by the server every 5 minutes
 * from python/rubric/scored_coverage.py), polled once a minute. Closing it keeps it closed for the browser session. Never in a
 * production build (import.meta.env.DEV), and the endpoint exists only when the server is not the live site.
 */
export default function ScoredCoveragePopover() {
  const [data, setData] = useState<Coverage | null>(null)
  const [closed, close] = useDismissed('scored-coverage', 'v1')
  useEffect(() => {
    if (!import.meta.env.DEV) return undefined
    let alive = true
    const load = () => {
      fetch(`${serverBaseUrl}/api/dev/scored-coverage`)
        .then((response) => (response.ok ? response.json() : null))
        .then((value: Coverage | null) => { if (alive) setData(value) })
        .catch(() => { /* server down or the live site: nothing to show */ })
    }
    load()
    const timer = window.setInterval(load, 60_000)
    return () => { alive = false; window.clearInterval(timer) }
  }, [])
  if (!import.meta.env.DEV || !data || closed) return null
  const fmt = (n: number) => n.toLocaleString()
  const ageMin = Math.max(0, Math.round((Date.now() / 1000 - data.at) / 60))
  return (
    <aside className="scored-coverage" role="status" aria-label="Scored coverage (dev only)">
      <div className="scored-coverage__head">
        <strong>Scored (dev)</strong>
        <button type="button" className="scored-coverage__close" onClick={close} aria-label="Close this popover">✕</button>
      </div>
      <div className="scored-coverage__row"><span>Employers scored</span><b>{fmt(data.scoredEmployers)}</b><em>{data.employersPct}% of {fmt(data.employers)}</em></div>
      <div className="scored-coverage__row"><span>Issues scored</span><b>{fmt(data.scoredJobs)}</b><em>{data.jobsPct}% of {fmt(data.jobs)}</em></div>
      <div className="scored-coverage__foot">rubric grades; updated {ageMin} min ago</div>
    </aside>
  )
}
