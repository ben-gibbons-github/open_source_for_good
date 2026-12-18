import { createHash } from 'node:crypto';
import type { DatabaseSync } from 'node:sqlite';
import { getCacheDb } from '../../../database/connection.js';
import type { ScrapedJob } from '../ScrapedJob.js';
import { EMPLOYER_TERMS_OVERRIDES, getEmployerBlock, isLicensedSource } from '../SourceCompliance.js';
import { employerKeyFor, type TermsCategory } from './EmployerTerms.js';

// What the page checks (PageSignalsCheck.ts) found, kept in the jobs DB: one row per job page (keyed
// by a hash of its URL), one per employer's terms, one per terms page read.

export type PageOutcome =
  /** Read; nothing keeps it out of search. */
  | 'ok'
  /** Its robots meta tag or X-Robots-Tag says noindex. */
  | 'noindex'
  /** Its site's robots.txt says Content-Signal: search=no. */
  | 'search-no'
  /** Its robots.txt disallows fetching it: we can't read it (a Disallow isn't a noindex), so the job stays. */
  | 'robots'
  /** 404 or 410: the posting is gone. */
  | 'gone'
  /** The site refused us (401/403) or served something else: nothing to read. */
  | 'unreadable'
  /** Network trouble or a server error: tried again later. */
  | 'error';

/** Pages whose site doesn't want them in search: their jobs are deleted and not saved again. */
export const REFUSING_OUTCOMES: ReadonlySet<PageOutcome> = new Set(['noindex', 'search-no']);
/** A refusal is trusted this long; after that the job may be saved again and its page is read again. */
export const REFUSAL_TTL_MS = 60 * 24 * 60 * 60 * 1000;

export interface PageCheck {
  outcome: PageOutcome;
  checkedAtMs: number;
  attempts: number;
  nosnippet: boolean;
  maxSnippet: number | null;
  jobPosting: boolean;
  /** The site's Content-Signal says ai-input=no. */
  aiInputNo: boolean;
}

export type EmployerVerdict =
  /** Its terms forbid bots or reuse: its jobs are left out. */
  | 'block'
  /** Its terms ask permission only for uses beyond what copyright law allows: kept (decided 2026-09-28). */
  | 'within-law'
  /** Its terms say nothing against our use. */
  | 'clear'
  /** Its job page links no terms. */
  | 'none'
  /** Its terms pages turned us away. */
  | 'unreadable'
  /** Its job page couldn't be read yet. */
  | 'error';

export interface EmployerTermsRecord {
  employerKey: string;
  componentName: string;
  host: string;
  employer: string;
  checkedAtMs: number;
  verdict: EmployerVerdict;
  category: TermsCategory | null;
  termsUrl: string | null;
  clause: string | null;
}

export interface TermsLinkRecord {
  url: string;
  checkedAtMs: number;
  verdict: 'block' | 'within-law' | 'clear' | 'unreadable' | 'error';
  category: TermsCategory | null;
  clause: string | null;
  detail: string | null;
}

let tablesReady = false;

function db(): DatabaseSync {
  const database = getCacheDb();
  if (!tablesReady) {
    database.exec(`
      CREATE TABLE IF NOT EXISTS job_page_checks (
        url_hash INTEGER PRIMARY KEY,
        checked_at_ms INTEGER NOT NULL,
        outcome TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 1,
        nosnippet INTEGER NOT NULL DEFAULT 0,
        max_snippet INTEGER,
        job_posting INTEGER NOT NULL DEFAULT 0,
        ai_input_no INTEGER NOT NULL DEFAULT 0
      );
      CREATE TABLE IF NOT EXISTS employer_terms_checks (
        employer_key TEXT PRIMARY KEY,
        component_name TEXT NOT NULL,
        host TEXT NOT NULL,
        employer TEXT NOT NULL,
        checked_at_ms INTEGER NOT NULL,
        verdict TEXT NOT NULL,
        category TEXT,
        terms_url TEXT,
        clause TEXT
      );
      CREATE INDEX IF NOT EXISTS idx_employer_terms_checks_verdict ON employer_terms_checks(verdict);
      -- The closed pages (isClosedJobPage) without scanning every page check (45k of ~970k rows, 2026-10-06).
      CREATE INDEX IF NOT EXISTS idx_job_page_checks_gone ON job_page_checks(url_hash) WHERE outcome = 'gone';
      CREATE TABLE IF NOT EXISTS terms_link_checks (
        url TEXT PRIMARY KEY,
        checked_at_ms INTEGER NOT NULL,
        verdict TEXT NOT NULL,
        category TEXT,
        clause TEXT,
        detail TEXT
      );
      CREATE TABLE IF NOT EXISTS page_check_cursors (
        component_name TEXT PRIMARY KEY,
        last_rowid INTEGER NOT NULL
      );
      CREATE TABLE IF NOT EXISTS page_check_state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
      );
    `);
    // Verdicts saved before 'review' was renamed 'within-law' (2026-09-28).
    database.exec(`
      UPDATE employer_terms_checks SET verdict = 'within-law' WHERE verdict = 'review';
      UPDATE terms_link_checks SET verdict = 'within-law' WHERE verdict = 'review';
    `);
    tablesReady = true;
  }
  return database;
}

/** A job page's key in job_page_checks: 53 bits of its URL's SHA-1 (a safe JavaScript integer). */
export function urlHash(url: string): number {
  const hex = createHash('sha1').update(url.trim()).digest('hex');
  return Number(BigInt(`0x${hex.slice(0, 14)}`) & ((1n << 53n) - 1n));
}

// Pages last found gone (404 or 410): closed postings, for building index documents. Read from the partial index every 15
// minutes at most (a full scan once a minute held the event loop 1-4 s while saves ran, 2026-10-06), and kept current
// in between by recordPageCheck.
const CLOSED_PAGES_TTL_MS = 15 * 60_000;
let closedPages: { hashes: Set<number>; atMs: number } | null = null;

/** Whether a job's page was gone (404 or 410) at its last page check: the posting has closed. */
export function isClosedJobPage(url: string): boolean {
  const trimmed = String(url ?? '').trim();
  if (!trimmed) return false;
  if (!closedPages || Date.now() - closedPages.atMs > CLOSED_PAGES_TTL_MS) {
    const rows = db().prepare("SELECT url_hash FROM job_page_checks INDEXED BY idx_job_page_checks_gone WHERE outcome = 'gone'").all() as Array<{ url_hash: number }>;
    closedPages = { hashes: new Set(rows.map((row) => Number(row.url_hash))), atMs: Date.now() };
  }
  return closedPages.hashes.has(urlHash(trimmed));
}

/** Forget the cached closed pages (after a page check changes one). */
export function forgetClosedPages(): void {
  closedPages = null;
}

interface PageCheckRow {
  url_hash: number;
  checked_at_ms: number;
  outcome: PageOutcome;
  attempts: number;
  nosnippet: number;
  max_snippet: number | null;
  job_posting: number;
  ai_input_no: number;
}

function toPageCheck(row: PageCheckRow): PageCheck {
  return {
    outcome: row.outcome,
    checkedAtMs: Number(row.checked_at_ms),
    attempts: Number(row.attempts),
    nosnippet: Boolean(row.nosnippet),
    maxSnippet: row.max_snippet === null ? null : Number(row.max_snippet),
    jobPosting: Boolean(row.job_posting),
    aiInputNo: Boolean(row.ai_input_no),
  };
}

const LOOKUP_CHUNK = 5_000;

/** Stored checks for these page URLs, by URL (pages never checked are missing). */
export function getPageChecks(urls: readonly string[]): Map<string, PageCheck> {
  const found = new Map<string, PageCheck>();
  const byHash = new Map<number, string[]>();
  for (const url of urls) {
    if (!url) continue;
    const hash = urlHash(url);
    const list = byHash.get(hash);
    if (list) list.push(url);
    else byHash.set(hash, [url]);
  }
  const hashes = [...byHash.keys()];
  const statement = db().prepare('SELECT * FROM job_page_checks WHERE url_hash IN (SELECT value FROM json_each(?))');
  for (let start = 0; start < hashes.length; start += LOOKUP_CHUNK) {
    for (const row of statement.all(JSON.stringify(hashes.slice(start, start + LOOKUP_CHUNK))) as unknown as PageCheckRow[]) {
      for (const url of byHash.get(Number(row.url_hash)) ?? []) found.set(url, toPageCheck(row));
    }
  }
  return found;
}

export function getPageCheck(url: string): PageCheck | undefined {
  return getPageChecks([url]).get(url);
}

export function recordPageCheck(url: string, check: Omit<PageCheck, 'attempts'>): void {
  db().prepare(`
    INSERT INTO job_page_checks (url_hash, checked_at_ms, outcome, attempts, nosnippet, max_snippet, job_posting, ai_input_no)
    VALUES (?, ?, ?, 1, ?, ?, ?, ?)
    ON CONFLICT(url_hash) DO UPDATE SET
      checked_at_ms = excluded.checked_at_ms,
      outcome = excluded.outcome,
      attempts = CASE WHEN job_page_checks.outcome = excluded.outcome THEN job_page_checks.attempts + 1 ELSE 1 END,
      nosnippet = excluded.nosnippet,
      max_snippet = excluded.max_snippet,
      job_posting = excluded.job_posting,
      ai_input_no = excluded.ai_input_no
  `).run(urlHash(url), check.checkedAtMs, check.outcome, Number(check.nosnippet), check.maxSnippet, Number(check.jobPosting), Number(check.aiInputNo));
  if (closedPages) {
    if (check.outcome === 'gone') closedPages.hashes.add(urlHash(url));
    else closedPages.hashes.delete(urlHash(url));
  }
}

export function isRefusal(check: PageCheck | undefined, nowMs = Date.now()): boolean {
  return Boolean(check && REFUSING_OUTCOMES.has(check.outcome) && nowMs - check.checkedAtMs < REFUSAL_TTL_MS);
}

// ── Employers ───────────────────────────────────────────────────────────────

interface EmployerRow {
  employer_key: string;
  component_name: string;
  host: string;
  employer: string;
  checked_at_ms: number;
  verdict: EmployerVerdict;
  category: TermsCategory | null;
  terms_url: string | null;
  clause: string | null;
}

function toEmployerRecord(row: EmployerRow): EmployerTermsRecord {
  return {
    employerKey: row.employer_key,
    componentName: row.component_name,
    host: row.host,
    employer: row.employer,
    checkedAtMs: Number(row.checked_at_ms),
    verdict: row.verdict,
    category: row.category,
    termsUrl: row.terms_url,
    clause: row.clause,
  };
}

export function getEmployerTerms(employerKey: string): EmployerTermsRecord | undefined {
  const row = db().prepare('SELECT * FROM employer_terms_checks WHERE employer_key = ?').get(employerKey) as unknown as EmployerRow | undefined;
  return row ? toEmployerRecord(row) : undefined;
}

export function listEmployerTerms(verdicts: readonly EmployerVerdict[]): EmployerTermsRecord[] {
  const rows = db().prepare('SELECT * FROM employer_terms_checks WHERE verdict IN (SELECT value FROM json_each(?)) ORDER BY component_name, host')
    .all(JSON.stringify(verdicts)) as unknown as EmployerRow[];
  return rows.map(toEmployerRecord);
}

export function countEmployerVerdicts(): Record<string, number> {
  const rows = db().prepare('SELECT verdict, COUNT(*) AS count FROM employer_terms_checks GROUP BY verdict').all() as Array<{ verdict: string; count: number }>;
  return Object.fromEntries(rows.map((row) => [row.verdict, Number(row.count)]));
}

export function countPageOutcomes(): Record<string, number> {
  const rows = db().prepare('SELECT outcome, COUNT(*) AS count FROM job_page_checks GROUP BY outcome').all() as Array<{ outcome: string; count: number }>;
  return Object.fromEntries(rows.map((row) => [row.outcome, Number(row.count)]));
}

let blockedKeys: Set<string> | null = null;

function isOverridden(componentName: string, host: string): boolean {
  return EMPLOYER_TERMS_OVERRIDES.some((override) => override.component === componentName && override.host === host);
}

export function recordEmployerTerms(record: EmployerTermsRecord): void {
  db().prepare(`
    INSERT INTO employer_terms_checks (employer_key, component_name, host, employer, checked_at_ms, verdict, category, terms_url, clause)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(employer_key) DO UPDATE SET
      employer = excluded.employer, checked_at_ms = excluded.checked_at_ms, verdict = excluded.verdict,
      category = excluded.category, terms_url = excluded.terms_url, clause = excluded.clause
  `).run(record.employerKey, record.componentName, record.host, record.employer, record.checkedAtMs, record.verdict, record.category, record.termsUrl, record.clause);
  blockedKeys = null;
}

/** Employers the terms check left out (less any EMPLOYER_TERMS_OVERRIDES). */
export function getBlockedEmployerKeys(): ReadonlySet<string> {
  if (!blockedKeys) {
    blockedKeys = new Set(
      listEmployerTerms(['block'])
        .filter((record) => !isOverridden(record.componentName, record.host))
        .map((record) => record.employerKey),
    );
  }
  return blockedKeys;
}

export function getTermsLinkCheck(url: string): TermsLinkRecord | undefined {
  const row = db().prepare('SELECT * FROM terms_link_checks WHERE url = ?').get(url) as
    | { url: string; checked_at_ms: number; verdict: TermsLinkRecord['verdict']; category: TermsCategory | null; clause: string | null; detail: string | null }
    | undefined;
  return row ? { url: row.url, checkedAtMs: Number(row.checked_at_ms), verdict: row.verdict, category: row.category, clause: row.clause, detail: row.detail } : undefined;
}

export function recordTermsLinkCheck(record: TermsLinkRecord): void {
  db().prepare(`
    INSERT INTO terms_link_checks (url, checked_at_ms, verdict, category, clause, detail) VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT(url) DO UPDATE SET checked_at_ms = excluded.checked_at_ms, verdict = excluded.verdict,
      category = excluded.category, clause = excluded.clause, detail = excluded.detail
  `).run(record.url, record.checkedAtMs, record.verdict, record.category, record.clause, record.detail);
}

// ── Cursors ─────────────────────────────────────────────────────────────────

export function getCursor(componentName: string): number {
  const row = db().prepare('SELECT last_rowid FROM page_check_cursors WHERE component_name = ?').get(componentName) as { last_rowid?: number } | undefined;
  return Number(row?.last_rowid ?? 0);
}

export function setCursor(componentName: string, lastRowid: number): void {
  db().prepare(`INSERT INTO page_check_cursors (component_name, last_rowid) VALUES (?, ?)
    ON CONFLICT(component_name) DO UPDATE SET last_rowid = excluded.last_rowid`).run(componentName, lastRowid);
}

export function resetCursors(): void {
  db().exec('DELETE FROM page_check_cursors;');
}

export function getState(key: string): string | null {
  const row = db().prepare('SELECT value FROM page_check_state WHERE key = ?').get(key) as { value?: string } | undefined;
  return row?.value ?? null;
}

export function setState(key: string, value: string): void {
  db().prepare('INSERT INTO page_check_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value').run(key, value);
}

// ── Saving ──────────────────────────────────────────────────────────────────

/**
 * Why a job may not be saved: its employer is left out (by hand or by the terms check), or its page
 * asked not to be in search when we last read it. Licensed sources' jobs are never refused here.
 */
export function refusalReasons(componentName: string, jobs: readonly ScrapedJob[]): Map<ScrapedJob, 'employer' | 'page'> {
  const refused = new Map<ScrapedJob, 'employer' | 'page'>();
  if (isLicensedSource(componentName) || jobs.length === 0) return refused;
  const blocked = getBlockedEmployerKeys();
  const urls = jobs.map((job) => String(job.source_url ?? '').trim());
  const checks = getPageChecks(urls);
  const now = Date.now();
  jobs.forEach((job, index) => {
    const url = urls[index];
    if (!url) return;
    const employer = employerKeyFor(componentName, url, String(job.company_name ?? ''));
    if (getEmployerBlock(componentName, url) || (employer && blocked.has(employer.key))) refused.set(job, 'employer');
    else if (isRefusal(checks.get(url), now)) refused.set(job, 'page');
  });
  return refused;
}
