import type { Express, Request } from 'express'
import { LIMITS, REPORT_CATEGORIES, REPORT_KINDS, reportStore, resetReportStore, type ReportCategory, type ReportKind } from '../../reports/ReportStore.js'

// A visitor's report about a job, an employer or the site, or a message for the owner (reports/ReportStore.ts). Read and acted
// on by python/report_triage.py (agent/REPORTS.md). A visitor may send 5 in ten minutes and 30 a day; a filled-in honeypot
// field (hidden from people) is thanked and dropped.
const PER_TEN_MINUTES = 5
const PER_DAY = 30

function clientAddress(req: Request): string {
  const header = (name: string) => {
    const value = req.headers[name]
    return (Array.isArray(value) ? value[0] : value)?.trim()
  }
  return header('fly-client-ip') || header('x-forwarded-for')?.split(',')[0]?.trim() || req.socket.remoteAddress || ''
}

export function registerReportsApi(app: Express): void {
  app.post('/api/reports', (req, res) => {
    const body = (req.body ?? {}) as Record<string, unknown>
    const text = (key: string) => (typeof body[key] === 'string' ? (body[key] as string) : '')
    if (text('website')) {
      res.json({ ok: true })
      return
    }
    const kind = text('kind') as ReportKind
    const category = text('category') as ReportCategory
    const message = text('message').trim()
    if (!REPORT_KINDS.includes(kind) || !REPORT_CATEGORIES.includes(category)) {
      res.status(400).json({ ok: false, error: 'Choose what the report is about.' })
      return
    }
    if (message.length < 5 || message.length > LIMITS.message) {
      res.status(400).json({ ok: false, error: `Say what's wrong in 5 to ${LIMITS.message.toLocaleString()} characters.` })
      return
    }
    try {
      const store = reportStore()
      const address = clientAddress(req)
      const hash = store.clientHash(address)
      const now = Date.now()
      if (store.countSince(hash, now - 10 * 60_000) >= PER_TEN_MINUTES || store.countSince(hash, now - 24 * 3_600_000) >= PER_DAY) {
        res.status(429).json({ ok: false, error: 'Too many reports from here for now. Please try again later.' })
        return
      }
      const id = store.add({
        kind, category, message,
        targetKey: text('targetKey'), targetLabel: text('targetLabel'), contact: text('contact'), pageUrl: text('pageUrl'),
        userAgent: String(req.headers['user-agent'] ?? ''), clientAddress: address,
      }, now)
      res.json({ ok: true, id })
    } catch (error) {
      console.error(`[Reports] Could not save a report: ${error instanceof Error ? error.message : String(error)}`)
      resetReportStore()
      res.status(503).json({ ok: false, error: 'The report could not be saved just now. Please try again in a minute.' })
    }
  })
}
