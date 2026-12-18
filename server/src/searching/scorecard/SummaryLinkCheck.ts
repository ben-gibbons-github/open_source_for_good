import { getCacheDb } from '../../database/connection.js'
import { readJobPage, type PageRead } from '../../scraping/core/pageSignals/PageSignalsCheck.js'
import { getEmployerScorecard, listEmployerScorecardKeys } from './EmployerScorecardStore.js'
import { siteBlocked } from './ResearchSites.js'

// Link rot in the AI summaries (the owner's ask, 2026-10-04): "whenever the server starts, I want it to check all the
// links to pages we haven't checked in 45 days in the AI summaries. If the link doesn't work anymore or the page has
// changed significantly, then mark the AI summary for a rewrite."
//
// At each start, in the background, every source a stored employer's summaries cite ([n] in its Org Health, Impact or
// quality-of-life summary) that wasn't read in the last 45 days is read once more: the way a search engine would, our
// crawler's name and robots.txt at every redirect (PageSignalsCheck.readJobPage), one page at a time per site. A page that
// is gone (404 or 410, a "page not found" page, or a redirect to the site's front page), a site unreachable on three
// days, or a page that no longer holds what research read there (most of the words of its research snippet and of its
// title missing from a full page) marks the employer's summaries for a rewrite (`summary_rewrite_marks`). A site that
// refuses us (robots.txt, 401/403/429) leaves the link unverified, and nothing is marked. `python3 python/ai_batch.py send
// --link-rot` asks the marked employers again with fresh research; a mark clears once a newer answer is saved.

const DAY_MS = 24 * 60 * 60 * 1000
/** A link is read again 45 days after its last reading (the owner's number). */
export const RECHECK_AFTER_MS = 45 * DAY_MS
/** A site that couldn't be reached is tried again a day later, and counted dead after this many failed days. */
const ERROR_RETRY_MS = DAY_MS
const DEAD_AFTER_FAILURES = 3
const CONCURRENCY = Math.max(1, Number(process.env.SUMMARY_LINK_CHECK_CONCURRENCY || 6))
/** A page shorter than this (once its scripts and tags are gone) may be built by scripts: its words aren't compared. */
const FULL_PAGE_CHARS = 1_500
/** Changed: under this share of the snippet's words and under TITLE_SHARE of its title's words are still on the page. */
const SNIPPET_SHARE = 0.3
const TITLE_SHARE = 0.5

export type LinkOutcome = 'ok' | 'broken' | 'changed' | 'unverified' | 'error'

export interface LinkCheck {
  url: string
  checkedAtMs: number
  outcome: LinkOutcome
  /** Failed readings in a row (network errors, 5xx), on separate days. */
  failures: number
  detail: string
}

/** One summary citation of a source: which employer, which [n], in which summary, and what research read there. */
export interface CitedLink {
  employerKey: string
  employerName: string
  n: number
  summary: 'audit' | 'impact' | 'qualityOfLife'
  url: string
  title: string
  snippet: string
}

const CITATION = /\[(\d+(?:\s*,\s*\d+)*)\]/g
const EVIDENCE_LINE = /^\[(\d+)\]\s+(\S+?)(?:,\s*(\d{4}-\d{2}-\d{2}))?:\s*(.*?)(?:\s+<(https?:\/\/[^>\s]+)>)?$/

/** The evidence numbers a summary cites. */
export function citedNumbers(summary: string | null | undefined): number[] {
  const out = new Set<number>()
  for (const match of String(summary ?? '').matchAll(CITATION)) {
    for (const part of match[1].split(',')) out.add(Number(part.trim()))
  }
  return [...out].filter((n) => Number.isInteger(n) && n > 0).sort((a, b) => a - b)
}

/** What research read at each numbered source of a prompt's evidence: {n: {title, snippet}}. */
export function researchSnippets(prompt: string | null | undefined): Map<number, { title: string; snippet: string }> {
  const out = new Map<number, { title: string; snippet: string }>()
  const text = String(prompt ?? '')
  const start = text.indexOf('## Research evidence')
  if (start === -1) return out
  for (const line of text.slice(start).split('\n')) {
    const match = EVIDENCE_LINE.exec(line)
    if (!match) continue
    const [title, ...rest] = match[4].split(' — ')
    out.set(Number(match[1]), { title: title.trim(), snippet: rest.join(' — ').trim() })
  }
  return out
}

const STOPWORDS = new Set(('about after again also among and another any are because been before being between both but can could did does ' +
  'during each even every from further had has have having here into its itself just more most much must near never none nor not now ' +
  'off once only other our out over own same should since some such than that the their them then there these they this those through ' +
  'too under until upon very was were what when where which while who whom why will with within without would your news home page ' +
  'read more share click view menu search skip content main sign login').split(' '))

/** A text's distinctive words: lower case, four letters or more, no stopwords and no bare numbers (counts change). */
export function distinctiveWords(text: string): Set<string> {
  const out = new Set<string>()
  for (const word of String(text ?? '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').match(/[\p{L}\p{N}]+/gu) ?? []) {
    if (word.length >= 4 && !STOPWORDS.has(word) && !/^\d+$/.test(word)) out.add(word)
  }
  return out
}

function share(of: ReadonlySet<string>, within: ReadonlySet<string>): number {
  if (of.size === 0) return 1
  let found = 0
  for (const word of of) if (within.has(word)) found += 1
  return found / of.size
}

const ENTITIES: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', '#39': "'" }

/** A page's readable text: no scripts, styles or tags. */
export function pageText(html: string): string {
  return String(html ?? '')
    .replace(/<(script|style|noscript|template|svg)\b[\s\S]*?<\/\1\s*>/gi, ' ')
    .replace(/<!--[\s\S]*?-->/g, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&(#39|[a-z]+);/gi, (entity, name: string) => ENTITIES[name.toLowerCase()] ?? ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

/** A page's own headings: its <title>, og:title and first <h1>. */
export function pageHeadings(html: string): string {
  const text = String(html ?? '')
  const title = /<title[^>]*>([\s\S]*?)<\/title\s*>/i.exec(text)?.[1] ?? ''
  const og = /<meta[^>]+property=["']og:title["'][^>]*content=["']([^"']*)["']/i.exec(text)?.[1] ??
    /<meta[^>]+content=["']([^"']*)["'][^>]*property=["']og:title["']/i.exec(text)?.[1] ?? ''
  const h1 = /<h1\b[^>]*>([\s\S]*?)<\/h1\s*>/i.exec(text)?.[1] ?? ''
  return pageText(`${title} ${og} ${h1}`)
}

const NOT_FOUND = /\b(?:page (?:was )?not found|error\s*404|404\s*(?:error|not found|page)|^\s*404\b|not be found|no longer (?:available|exists?)|has been (?:removed|deleted)|does not exist|doesn['’]t exist|page (?:is )?unavailable|content (?:is )?(?:no longer )?unavailable|article (?:is )?(?:no longer )?available)\b/i

/**
 * Judges one reading of a cited page against what research read there (pure, for tests): broken, changed, ok or
 * unverified (an error is counted by the caller).
 */
export function judgeReading(url: string, read: Pick<PageRead, 'outcome' | 'finalUrl' | 'html' | 'detail' | 'retryAfterMs'>, research: { title: string; snippet: string }): { outcome: LinkOutcome; detail: string } {
  if (read.outcome === 'gone') return { outcome: 'broken', detail: 'gone (404 or 410)' }
  if (read.outcome === 'robots' || read.outcome === 'search-no' || read.outcome === 'noindex') return { outcome: 'unverified', detail: `refused: ${read.detail ?? read.outcome}` }
  if (read.outcome === 'unreadable') return { outcome: 'unverified', detail: `unreadable: ${read.detail ?? ''}`.trim() }
  // A site that rate-limits us or answers with a server error (bot protection often answers 503) can't say: unverified.
  // Only a failure to reach it at all (no such host, refused, timed out) counts toward a dead link.
  if (read.outcome === 'error' && (read.retryAfterMs || /^\d{3}$/.test(read.detail ?? ''))) return { outcome: 'unverified', detail: `answered ${read.detail ?? 'rate-limited'}` }
  if (read.outcome === 'error') return { outcome: 'error', detail: read.detail ?? 'error' }
  // A redirect from a page to its site's front page (or another site's): the page is gone.
  try {
    const from = new URL(url)
    const to = new URL(read.finalUrl || url)
    if (from.pathname.replace(/\/+$/, '').length > 1 && to.pathname.replace(/\/+$/, '') === '' && !to.search) {
      return { outcome: 'broken', detail: `redirected to ${to.host}'s front page` }
    }
  } catch {
    // An unparsable address is read as given.
  }
  if (!read.html) return { outcome: 'ok', detail: 'not a web page (a PDF or file): its address answers' }
  const headings = pageHeadings(read.html)
  if (NOT_FOUND.test(headings)) return { outcome: 'broken', detail: `a "not found" page: ${headings.slice(0, 80)}` }
  const text = pageText(read.html)
  if (text.length < FULL_PAGE_CHARS) return { outcome: 'ok', detail: 'a short page (built by scripts?): not compared' }
  const pageWords = distinctiveWords(`${headings} ${text}`)
  const titleWords = distinctiveWords(research.title)
  const snippetWords = distinctiveWords(research.snippet)
  for (const word of titleWords) snippetWords.delete(word)
  if (snippetWords.size < 8) return { outcome: 'ok', detail: 'too little research text to compare' }
  const snippetShare = share(snippetWords, pageWords)
  const titleShare = share(titleWords, pageWords)
  if (snippetShare < SNIPPET_SHARE && titleShare < TITLE_SHARE) {
    return { outcome: 'changed', detail: `${Math.round(snippetShare * 100)}% of the research snippet's words and ${Math.round(titleShare * 100)}% of its title's are still on the page` }
  }
  return { outcome: 'ok', detail: `${Math.round(snippetShare * 100)}% of the snippet's words still there` }
}

let tablesReady = false

function ensureTables(): void {
  if (tablesReady) return
  const db = getCacheDb()
  db.exec(`CREATE TABLE IF NOT EXISTS summary_link_checks (
    url TEXT PRIMARY KEY,
    checked_at_ms INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT ''
  )`)
  db.exec(`CREATE TABLE IF NOT EXISTS summary_rewrite_marks (
    employer_key TEXT PRIMARY KEY,
    employer_name TEXT NOT NULL,
    marked_at_ms INTEGER NOT NULL,
    reasons_json TEXT NOT NULL
  )`)
  tablesReady = true
}

function getLinkCheck(url: string): LinkCheck | undefined {
  const row = getCacheDb().prepare('SELECT url, checked_at_ms, outcome, failures, detail FROM summary_link_checks WHERE url = ?').get(url) as
    { url: string; checked_at_ms: number; outcome: LinkOutcome; failures: number; detail: string } | undefined
  return row ? { url: row.url, checkedAtMs: row.checked_at_ms, outcome: row.outcome, failures: row.failures, detail: row.detail } : undefined
}

function recordLinkCheck(check: LinkCheck): void {
  getCacheDb()
    .prepare(`INSERT INTO summary_link_checks (url, checked_at_ms, outcome, failures, detail) VALUES (?, ?, ?, ?, ?)
      ON CONFLICT(url) DO UPDATE SET checked_at_ms = excluded.checked_at_ms, outcome = excluded.outcome, failures = excluded.failures, detail = excluded.detail`)
    .run(check.url, check.checkedAtMs, check.outcome, check.failures, check.detail)
}

/** Whether a link is due a reading: never read, read 45 days ago, or a failed reading a day ago. */
export function linkDue(check: LinkCheck | undefined, nowMs: number): boolean {
  if (!check) return true
  const wait = check.outcome === 'error' ? ERROR_RETRY_MS : RECHECK_AFTER_MS
  return nowMs - check.checkedAtMs >= wait
}

const yieldToEventLoop = () => new Promise<void>((resolve) => setImmediate(resolve))
// Employers read between yields, and links looked up between yields (2026-10-17, the server optimizer: the pass read every
// scorecard and prompt in one go, 26.6 s with the event loop blocked at each start, in a start-up profile).
const EMPLOYERS_PER_STEP = 20
const LINKS_PER_STEP = 500

/**
 * The same text in a string of its own (2026-10-17, the server optimizer): a title or snippet cut from a prompt with
 * split or slice can be a view of the whole prompt in V8, so the pass's links held every employer's prompt, ~1.7 GB of
 * heap after a full collection (sampled heap profile), for as long as it read pages. A JSON round trip keeps every code
 * unit, lone surrogates included.
 */
function ownCopy<T extends string | undefined>(text: T): T {
  return (typeof text === 'string' && text.length > 12 ? JSON.parse(JSON.stringify(text)) : text) as T
}

/** Every source a stored employer's summaries cite, with what research read there (the event loop free every few employers). */
export async function citedLinks(): Promise<CitedLink[]> {
  const db = getCacheDb()
  const read = db.prepare('SELECT name, ai_summary, ai_impact_summary, employee_qol_summary, ai_prompt FROM scraped_employer_cache WHERE employer_key = ?')
  const out: CitedLink[] = []
  let seen = 0
  for (const key of listEmployerScorecardKeys()) {
    if (++seen % EMPLOYERS_PER_STEP === 0) await yieldToEventLoop()
    const scorecard = getEmployerScorecard(key)
    const row = read.get(key) as { name?: string; ai_summary?: string; ai_impact_summary?: string; employee_qol_summary?: string; ai_prompt?: string } | undefined
    if (!scorecard || !row) continue
    const sources = new Map(scorecard.sources.map((source) => [source.n, source]))
    const snippets = researchSnippets(row.ai_prompt)
    const parts: Array<[CitedLink['summary'], string | undefined]> = [['audit', row.ai_summary], ['impact', row.ai_impact_summary], ['qualityOfLife', row.employee_qol_summary]]
    for (const [summary, text] of parts) {
      for (const n of citedNumbers(text)) {
        const source = sources.get(n)
        if (!source?.url || source.blocked || siteBlocked(source.url || source.domain)) continue
        const research = snippets.get(n)
        out.push({ employerKey: key, employerName: row.name || key, n, summary, url: ownCopy(source.url), title: ownCopy(research?.title || source.title), snippet: ownCopy(research?.snippet ?? '') })
      }
    }
  }
  return out
}

/** Marks an employer's summaries for a rewrite, with why (each dead or changed link they cite). */
function markForRewrite(employerKey: string, employerName: string, reasons: Array<{ n: number; summary: string; url: string; outcome: LinkOutcome; detail: string }>, nowMs: number): void {
  getCacheDb()
    .prepare(`INSERT INTO summary_rewrite_marks (employer_key, employer_name, marked_at_ms, reasons_json) VALUES (?, ?, ?, ?)
      ON CONFLICT(employer_key) DO UPDATE SET employer_name = excluded.employer_name, marked_at_ms = excluded.marked_at_ms, reasons_json = excluded.reasons_json`)
    .run(employerKey, employerName, nowMs, JSON.stringify(reasons))
}

/** Drops the marks of employers answered again since (their scorecard was saved after the mark). */
function clearAnsweredMarks(): number {
  const db = getCacheDb()
  let cleared = 0
  for (const row of db.prepare('SELECT employer_key, marked_at_ms FROM summary_rewrite_marks').all() as Array<{ employer_key: string; marked_at_ms: number }>) {
    const scorecard = getEmployerScorecard(row.employer_key)
    if (!scorecard || Number(scorecard.savedAtMs) > row.marked_at_ms) {
      db.prepare('DELETE FROM summary_rewrite_marks WHERE employer_key = ?').run(row.employer_key)
      cleared += 1
    }
  }
  return cleared
}

/** The employers whose summaries are marked for a rewrite, and why (for `npm run linkRot` and the batch runner). */
export function listRewriteMarks(): Array<{ employerKey: string; employerName: string; markedAtMs: number; reasons: unknown[] }> {
  ensureTables()
  return (getCacheDb().prepare('SELECT employer_key, employer_name, marked_at_ms, reasons_json FROM summary_rewrite_marks ORDER BY marked_at_ms DESC').all() as
    Array<{ employer_key: string; employer_name: string; marked_at_ms: number; reasons_json: string }>)
    .map((row) => ({ employerKey: row.employer_key, employerName: row.employer_name, markedAtMs: row.marked_at_ms, reasons: JSON.parse(row.reasons_json) as unknown[] }))
}

/** One pass: reads every due link (a few sites at a time), then marks the employers whose summaries cite a dead or changed one. */
export async function checkSummaryLinks(log: (line: string) => void = console.log): Promise<{ read: number; marked: number }> {
  ensureTables()
  const cleared = clearAnsweredMarks()
  const nowMs = Date.now()
  const links = await citedLinks()
  const byUrl = new Map<string, CitedLink[]>()
  for (const link of links) byUrl.set(link.url, [...(byUrl.get(link.url) ?? []), link])
  const due: string[] = []
  let looked = 0
  for (const url of byUrl.keys()) {
    if (++looked % LINKS_PER_STEP === 0) await yieldToEventLoop()
    if (linkDue(getLinkCheck(url), nowMs)) due.push(url)
  }
  // One queue per site, so a slow site never holds up the rest (scraperFetch also paces each site).
  const queues = new Map<string, string[]>()
  for (const url of due) {
    let host = ''
    try {
      host = new URL(url).host
    } catch {
      continue
    }
    queues.set(host, [...(queues.get(host) ?? []), url])
  }
  const totals: Record<LinkOutcome, number> = { ok: 0, broken: 0, changed: 0, unverified: 0, error: 0 }
  const hosts = [...queues.keys()]
  async function worker(): Promise<void> {
    for (let host = hosts.shift(); host !== undefined; host = hosts.shift()) {
      for (const url of queues.get(host) ?? []) {
        const previous = getLinkCheck(url)
        const research = byUrl.get(url)!.find((link) => link.snippet) ?? byUrl.get(url)![0]
        let judged: { outcome: LinkOutcome; detail: string }
        try {
          judged = judgeReading(url, await readJobPage(url, true), research)
        } catch (error) {
          const message = String((error as Error)?.message ?? error)
          // the owner, 2026-11-27: a robots.txt we could not read is a refusal we respect, not a dead page (Wikipedia and The Guardian were thrown out as 'broken' after three such days): unverified, never invalid
          judged = /robots\.txt unreachable/i.test(message) ? { outcome: 'unverified', detail: message.slice(0, 160) } : { outcome: 'error', detail: message.slice(0, 160) }
        }
        let failures = 0
        if (judged.outcome === 'error') {
          failures = (previous?.outcome === 'error' ? previous.failures : 0) + 1
          if (failures >= DEAD_AFTER_FAILURES) judged = { outcome: 'broken', detail: `unreachable on ${failures} days: ${judged.detail}` }
        }
        recordLinkCheck({ url, checkedAtMs: Date.now(), outcome: judged.outcome, failures, detail: judged.detail.slice(0, 300) })
        totals[judged.outcome] += 1
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(CONCURRENCY, hosts.length) }, () => worker()))
  // Every employer whose summaries cite a link standing as dead or changed, whenever it was read.
  const reasons = new Map<string, { name: string; items: Array<{ n: number; summary: string; url: string; outcome: LinkOutcome; detail: string }> }>()
  looked = 0
  for (const [url, citing] of byUrl) {
    if (++looked % LINKS_PER_STEP === 0) await yieldToEventLoop()
    const check = getLinkCheck(url)
    if (!check || (check.outcome !== 'broken' && check.outcome !== 'changed')) continue
    for (const link of citing) {
      const entry = reasons.get(link.employerKey) ?? { name: link.employerName, items: [] }
      entry.items.push({ n: link.n, summary: link.summary, url, outcome: check.outcome, detail: check.detail })
      reasons.set(link.employerKey, entry)
    }
  }
  const marked = new Set(listRewriteMarks().map((mark) => mark.employerKey))
  let newlyMarked = 0
  for (const [key, entry] of reasons) {
    if (!marked.has(key)) newlyMarked += 1
    markForRewrite(key, entry.name, entry.items, nowMs)
  }
  log(`[LinkRot] Read ${due.length} of ${byUrl.size} cited links (${Object.entries(totals).map(([k, v]) => `${k} ${v}`).join(', ')}); ` +
    `${reasons.size} employers' summaries marked for a rewrite (${newlyMarked} new), ${cleared} marks cleared by newer answers.`)
  return { read: due.length, marked: reasons.size }
}

let started = false

/** At each start, in the background: one pass over the summaries' links (SUMMARY_LINK_CHECK=false turns it off). */
export function startSummaryLinkCheck(): void {
  if (started || process.env.SUMMARY_LINK_CHECK === 'false' || process.env.VITEST || process.env.CACHE_ONLY_SCRAPING === '1') return
  started = true
  void checkSummaryLinks().catch((error) => console.error('[LinkRot] Stopped:', error))
}
