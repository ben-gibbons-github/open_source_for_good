import { useEffect, useState } from 'react'
import { serverBaseUrl } from './socket'
import { useDismissed } from './dismissedWarnings'
import './OverrideBanner.css'

interface OverrideFailure { source: string; stage: string; summary: string; lines: string[] }
interface OverrideStatus { active: boolean; warnOnly?: boolean; pipelineVersion: string | null; shownEmployers: number; failures: OverrideFailure[] }

/**
 * Dev client only (the owner, 2026-10-29): while the server runs in override mode (`npm run override`), a red banner across
 * the top of the page says so, and lists every dev-start check still failing that override mode is running past. The data
 * comes from the dev-only GET /api/dev/override (server OverrideMode.ts), polled every 30 seconds; the banner can't be
 * dismissed and shows nothing when the server isn't in override mode. Never in a production build (import.meta.env.DEV).
 */
export default function OverrideBanner() {
  const [status, setStatus] = useState<OverrideStatus | null>(null)
  const [open, setOpen] = useState(false)
  const signature = (status?.failures ?? []).map((failure) => `${failure.source}|${failure.stage}|${failure.summary}`).join('\n') + (status?.active ? '|override' : '')
  const [closed, close] = useDismissed('override-banner', signature)
  useEffect(() => {
    if (!import.meta.env.DEV) return undefined
    let alive = true
    const load = () => {
      fetch(`${serverBaseUrl}/api/dev/override`)
        .then((response) => (response.ok ? response.json() : null))
        .then((value: OverrideStatus | null) => { if (alive) setStatus(value) })
        .catch(() => { /* the server is down or is the live site: no banner */ })
    }
    load()
    const timer = window.setInterval(load, 30_000)
    return () => { alive = false; window.clearInterval(timer) }
  }, [])
  if (!import.meta.env.DEV || !status || !(status.active || (status.warnOnly && status.failures.length > 0)) || closed) return null
  const failing = status.failures
  if (!status.active) {
    // Warn-only start (the owner, 2026-11-03): the checks that used to stop the server are warnings now.
    return (
      <div className="override-banner" role="alert" aria-live="assertive">
        <div className="override-banner__head">
          <strong>START-UP WARNINGS</strong>
          <span>{failing.length} check{failing.length === 1 ? ' that used' : 's that used'} to stop the server {failing.length === 1 ? 'is' : 'are'} failing:</span>
          <button type="button" className="override-banner__toggle" onClick={() => setOpen((value) => !value)}>
            {open ? 'Hide details' : 'Show details'}
          </button>
          <button type="button" className="override-banner__toggle" onClick={close} aria-label="Close this warning">Close ✕</button>
        </div>
        <ul className="override-banner__list">
          {failing.map((failure) => (
            <li key={`${failure.source}|${failure.stage}`}>
              <b>{failure.source}</b> ({failure.stage}): {failure.summary}
              {open && failure.lines.length > 0 && <pre>{failure.lines.join('\n')}</pre>}
            </li>
          ))}
        </ul>
      </div>
    )
  }
  return (
    <div className="override-banner" role="alert" aria-live="assertive">
      <div className="override-banner__head">
        <strong>OVERRIDE MODE</strong>
        <span>
          The server was started with <code>npm run override</code>: its start-up checks were overridden, and only the
          {' '}{status.shownEmployers.toLocaleString()} employers scored by pipeline {status.pipelineVersion ?? '(unknown)'} are shown.
          {' '}{failing.length === 0
            ? 'No check is failing right now (the re-score checks run about 30 seconds after start).'
            : `${failing.length} check${failing.length === 1 ? ' is' : 's are'} still failing:`}
        </span>
        {failing.length > 0 && (
          <button type="button" className="override-banner__toggle" onClick={() => setOpen((value) => !value)}>
            {open ? 'Hide details' : 'Show details'}
          </button>
        )}
        <button type="button" className="override-banner__toggle" onClick={close} aria-label="Close this warning">Close ✕</button>
      </div>
      {failing.length > 0 && (
        <ul className="override-banner__list">
          {failing.map((failure) => (
            <li key={`${failure.source}|${failure.stage}`}>
              <b>{failure.source}</b> ({failure.stage}): {failure.summary}
              {open && failure.lines.length > 0 && <pre>{failure.lines.join('\n')}</pre>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
