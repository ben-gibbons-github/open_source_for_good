// Reports from visitors (the owner, 2026-10-06: "Each job and employer should have a mechanism to report wrong information
// (alongside the ability to contact me) & the site should have a general report issue feature. Any job or employer that gets
// reported, or any site wide feedback gets saved into a database on the prod server"). Kept in a file of their own,
// cache/reports.sqlite: a data upload swaps the jobs and index databases (scripts/start.sh) and never touches it. Rollback
// journal, not WAL, so the one file a pull copies (python/report_triage.py pull) always holds every report.
import { createHash, randomBytes } from 'node:crypto'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { DatabaseSync } from 'node:sqlite'
import { refuseLiveDatabase } from '../database/liveDatabaseGuard.js'

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const LIVE_REPORTS_FILE = path.resolve(moduleDir, '../../cache/reports.sqlite')
export const REPORTS_FILE = process.env.REPORTS_DB_FILE || LIVE_REPORTS_FILE

export const REPORT_KINDS = ['job', 'employer', 'site', 'contact'] as const
export const REPORT_CATEGORIES = [
  'wrong_information', 'job_closed', 'scam_or_fake', 'wrong_pay', 'wrong_employer', 'wrong_location', 'privacy',
  'offensive', 'bug', 'feature_request', 'other',
] as const
export type ReportKind = typeof REPORT_KINDS[number]
export type ReportCategory = typeof REPORT_CATEGORIES[number]

export interface NewReport {
  kind: ReportKind
  category: ReportCategory
  message: string
  /** What it's about: a job's source and key ("EURES|url:..."), an employer's name, or empty for the site. */
  targetKey?: string
  /** The job's title or the employer's name as the page showed it. */
  targetLabel?: string
  /** How to reach the reporter, only if they gave it. */
  contact?: string
  pageUrl?: string
  userAgent?: string
  /** The visitor's address, which is stored only as a salted hash (rate limits, repeats). */
  clientAddress?: string
}

export const LIMITS = { message: 4000, contact: 200, targetKey: 600, targetLabel: 300, pageUrl: 1000, userAgent: 300 }

export class ReportStore {
  private readonly db: DatabaseSync
  private readonly salt: string

  constructor(file = REPORTS_FILE) {
    refuseLiveDatabase(file, LIVE_REPORTS_FILE)
    this.db = new DatabaseSync(file)
    this.db.exec(`PRAGMA journal_mode = DELETE;
      CREATE TABLE IF NOT EXISTS reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,   -- never reused: the triage mirror keys on it
        created_at_ms INTEGER NOT NULL,
        kind TEXT NOT NULL,
        category TEXT NOT NULL,
        target_key TEXT NOT NULL DEFAULT '',
        target_label TEXT NOT NULL DEFAULT '',
        message TEXT NOT NULL,
        contact TEXT NOT NULL DEFAULT '',
        page_url TEXT NOT NULL DEFAULT '',
        user_agent TEXT NOT NULL DEFAULT '',
        client_hash TEXT NOT NULL DEFAULT ''
      );
      CREATE INDEX IF NOT EXISTS reports_by_client ON reports (client_hash, created_at_ms);
      CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);`)
    const stored = this.db.prepare("SELECT value FROM meta WHERE key = 'salt'").get() as { value: string } | undefined
    this.salt = stored?.value ?? randomBytes(16).toString('hex')
    if (!stored) this.db.prepare("INSERT INTO meta (key, value) VALUES ('salt', ?)").run(this.salt)
  }

  clientHash(address: string | undefined): string {
    return address ? createHash('sha256').update(`${this.salt}:${address}`).digest('hex').slice(0, 24) : ''
  }

  /** How many reports a visitor has sent since a time. */
  countSince(clientHash: string, sinceMs: number): number {
    if (!clientHash) return 0
    return (this.db.prepare('SELECT COUNT(*) AS n FROM reports WHERE client_hash = ? AND created_at_ms >= ?').get(clientHash, sinceMs) as { n: number }).n
  }

  add(report: NewReport, nowMs = Date.now()): number {
    const clip = (value: string | undefined, max: number) => String(value ?? '').replace(/\u0000/g, '').trim().slice(0, max)
    const result = this.db.prepare(`INSERT INTO reports (created_at_ms, kind, category, target_key, target_label, message, contact, page_url, user_agent, client_hash)
      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`).run(
      nowMs, report.kind, report.category, clip(report.targetKey, LIMITS.targetKey), clip(report.targetLabel, LIMITS.targetLabel),
      clip(report.message, LIMITS.message), clip(report.contact, LIMITS.contact), clip(report.pageUrl, LIMITS.pageUrl),
      clip(report.userAgent, LIMITS.userAgent), this.clientHash(report.clientAddress),
    )
    return Number(result.lastInsertRowid)
  }

  /** Reports after an id, oldest first (python/report_triage.py reads the file itself; this is for tests and tools). */
  since(afterId = 0): Array<Record<string, unknown>> {
    return this.db.prepare('SELECT * FROM reports WHERE id > ? ORDER BY id').all(afterId) as Array<Record<string, unknown>>
  }

  close(): void {
    this.db.close()
  }
}

let store: ReportStore | null = null
export function reportStore(): ReportStore {
  return (store ??= new ReportStore())
}

/** Closes the store after a failure (its file moved or locked), so the next report opens it again. */
export function resetReportStore(): void {
  try {
    store?.close()
  } catch {
    // already unusable
  }
  store = null
}
