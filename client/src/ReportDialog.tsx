import { useEffect, useState, useSyncExternalStore } from 'react'
import GenericPopover from './GenericPopover'
import { serverBaseUrl } from './socket'
import './ReportDialog.css'

/**
 * Report wrong information about a job or an employer, an issue with the site, or send the site's owner a message (the
 * owner, 2026-10-06). Reports go to the server's own database (POST /api/reports) and are read and acted on there.
 */
export type ReportKind = 'job' | 'employer' | 'site' | 'contact'

export interface ReportTarget {
  kind: ReportKind
  /** A job's source and key ("EURES|url:..."), or an employer's name. */
  targetKey?: string
  /** What the page shows for it: the job's title and employer, or the employer's name. */
  targetLabel?: string
  /** The job's posting, linked under "About" so the visitor sees which one the report is about (2026-10-08). */
  targetUrl?: string
}

const CATEGORIES: Record<ReportKind, Array<[string, string]>> = {
  job: [
    ['wrong_information', 'Something in this job is wrong'], ['job_closed', 'The job has closed or been filled'],
    ['wrong_pay', 'The pay is wrong'], ['wrong_employer', 'The employer is wrong'], ['wrong_location', 'The location is wrong'],
    ['scam_or_fake', 'It looks like a scam or a fake job'], ['offensive', 'It is offensive or discriminatory'], ['other', 'Something else'],
  ],
  employer: [
    ['wrong_information', 'Something about this employer is wrong'], ['privacy', 'It shows personal information about someone'],
    ['offensive', 'It is offensive or unfair'], ['other', 'Something else'],
  ],
  site: [
    ['bug', 'Something on the site is broken'], ['wrong_information', 'Some information is wrong'],
    ['privacy', 'A privacy concern'], ['feature_request', 'An idea or a feature request'], ['other', 'Something else'],
  ],
  contact: [['other', 'A message for the site’s owner']],
}

const TITLES: Record<ReportKind, string> = {
  job: 'Report a problem with this job',
  employer: 'Report wrong information about this employer',
  site: 'Give feedback',
  contact: 'Contact the site’s owner',
}

// One dialog for the whole page; anything can open it.
let current: ReportTarget | null = null
const listeners = new Set<() => void>()
export function openReport(target: ReportTarget): void {
  current = target
  listeners.forEach((listener) => listener())
}
function closeReport(): void {
  current = null
  listeners.forEach((listener) => listener())
}
const subscribe = (listener: () => void) => {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export default function ReportDialogHost() {
  const target = useSyncExternalStore(subscribe, () => current)
  const [category, setCategory] = useState('')
  const [message, setMessage] = useState('')
  const [contact, setContact] = useState('')
  const [website, setWebsite] = useState('')
  const [state, setState] = useState<'idle' | 'sending' | 'sent'>('idle')
  const [error, setError] = useState('')

  useEffect(() => {
    if (!target) return
    setCategory(CATEGORIES[target.kind][0][0])
    setMessage('')
    setContact('')
    setWebsite('')
    setState('idle')
    setError('')
  }, [target])

  if (!target) return null
  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setState('sending')
    setError('')
    try {
      const response = await fetch(`${serverBaseUrl}/api/reports`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...target, category, message, contact, website, pageUrl: window.location.href }),
      })
      const body = (await response.json().catch(() => ({}))) as { ok?: boolean; error?: string }
      if (!response.ok || !body.ok) throw new Error(body.error || 'The report could not be sent. Please try again.')
      setState('sent')
    } catch (failure) {
      setState('idle')
      setError(failure instanceof Error ? failure.message : String(failure))
    }
  }

  return (
    <GenericPopover isOpen onClose={closeReport} title={TITLES[target.kind]} className="report-dialog">
      {state === 'sent' ? (
        <div className="report-dialog__done">
          <p>Thank you. Each report is read and checked, and what it shows to be wrong is corrected.</p>
          <button type="button" className="report-dialog__button" onClick={closeReport}>Close</button>
        </div>
      ) : (
        <form className="report-dialog__form" onSubmit={submit}>
          {target.targetLabel && (
            <p className="report-dialog__about">
              About: <strong>{target.targetLabel}</strong>
              {target.targetUrl && <> (<a href={target.targetUrl} target="_blank" rel="noopener noreferrer">its posting</a>)</>}
            </p>
          )}
          {CATEGORIES[target.kind].length > 1 && (
            <label className="report-dialog__field">
              <span>What is it about?</span>
              <select value={category} onChange={(event) => setCategory(event.target.value)}>
                {CATEGORIES[target.kind].map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          )}
          <label className="report-dialog__field">
            <span>{target.kind === 'contact' ? 'Your message' : 'What is wrong, and how do you know?'}</span>
            <textarea value={message} onChange={(event) => setMessage(event.target.value)} rows={6} minLength={5} maxLength={4000} required
              placeholder={target.kind === 'contact' ? '' : 'For example: the job was filled on Oct 1 (link), or the employer is a different company with the same name.'} />
          </label>
          <label className="report-dialog__field">
            <span>Your email (optional, only if you would like a reply)</span>
            <input type="email" value={contact} onChange={(event) => setContact(event.target.value)} maxLength={200} autoComplete="email" />
          </label>
          {/* Hidden from people; a bot that fills it in is thanked and ignored. */}
          <input className="report-dialog__trap" type="text" name="website" tabIndex={-1} autoComplete="off" aria-hidden="true"
            value={website} onChange={(event) => setWebsite(event.target.value)} />
          <p className="report-dialog__note">
            Reports are kept on this site's server so they can be checked and acted on. Your network address is kept only in a
            scrambled form, to stop spam, and your email only if you give it.
          </p>
          {error && <p className="report-dialog__error" role="alert">{error}</p>}
          <button type="submit" className="report-dialog__button" disabled={state === 'sending' || message.trim().length < 5}>
            {state === 'sending' ? 'Sending…' : 'Send'}
          </button>
        </form>
      )}
    </GenericPopover>
  )
}
