import { getCacheDb } from '../../../database/connection.js';
import { markJobsClosed, removeJobs } from '../../db/SourcePurge.js';
import { fillJobDescriptionFromPage, selectJobPagesAfter, selectJobPagesOnHosts, selectStoredComponentNames, type StoredJobPage } from '../../db/ScrapedJobsDb.js';
import { decodeEntities } from '../../ats/EmployerSitesAPI.js';
import { contentSignalsFor } from '../httpCache/RobotsPolicy.js';
import {
  getHostRateLimitRemainingMs,
  isRateLimitedScrapeError,
  isRobotsDisallowedError,
  scraperFetch,
} from '../httpCache/ScraperHttpCache.js';
import { runTreating403AsPerResource } from '../ScrapeRunContext.js';
import { EMPLOYER_SITE_SOURCES, getBlockedSource, getEmployerBlock, isLicensedSource } from '../SourceCompliance.js';
import { fetchTermsDocument } from '../terms/TermsDocuments.js';
import { aboutEmployerExcerpt, domainsInText, employerWebsite } from '../employerContext/EmployerAbout.js';
import { recordEmployerContext } from '../employerContext/EmployerContextStore.js';
import { classifyTermsText, employerKeyFor, extractTermsLinks, verdictFor, type TermsFinding } from './EmployerTerms.js';
import { readJobPostingData, readJobPostingMicrodata, readJobPostingNode } from './JobPostingData.js';
import { publishedEmployerKeys, stubPagesOfEmployers } from './PriorityPages.js';
import { jobPostingMarkupIndex, readPageDirectives } from './PageDirectives.js';
import {
  getBlockedEmployerKeys,
  getCursor,
  getEmployerTerms,
  getPageChecks,
  getState,
  getTermsLinkCheck,
  isRefusal,
  listEmployerTerms,
  recordEmployerTerms,
  recordPageCheck,
  recordTermsLinkCheck,
  resetCursors,
  setCursor,
  setState,
  type EmployerVerdict,
  type PageCheck,
  type PageOutcome,
  type TermsLinkRecord,
} from './PageSignalsStore.js';

// Reads the page each job links to, the way a search engine would, and acts on what the site says
// (ScrapingPolicy.md, "Page signals"):
//   - robots meta tag or X-Robots-Tag noindex (or none): the job is deleted and never saved again;
//   - robots.txt Content-Signal search=no: the same (scraperFetch refuses such pages outright);
//   - nosnippet / max-snippet, JobPosting markup: how much of the description we show (DescriptionDisplay.ts);
//   - Content-Signal ai-input=no: the description stays out of AI prompts.
// On employers' career sites (EMPLOYER_SITE_SOURCES) it also reads the terms each employer's job page
// links, and leaves out employers whose terms forbid bots or reuse (EmployerTerms.ts).
// Licensed sources (LICENSED_SOURCES) are skipped: their licence or API terms govern our use.
//
// It walks every stored job once a day (a cursor per source, kept in the DB so restarts resume), reads
// pages it hasn't read (or read a month ago), one request at a time per site and at least a second apart
// (plus the site's Crawl-delay), and reads no more of a page than it needs.

const DAY_MS = 24 * 60 * 60 * 1000;
// Sites read side by side; each one still gets one request at a time. At 12 a lane read a page every ~4 s (slow career
// sites), 2.9 pages a second in all (2026-10-06), and ~1.8M stub descriptions wait on these reads to be filled.
const CONCURRENCY = Math.max(1, Number(process.env.PAGE_SIGNALS_CONCURRENCY || 32));
const SITE_GAP_MS = 1_000;
const BATCH_ROWS = 300;
const QUEUE_LOW_WATER = 2_000;
const QUEUE_HIGH_WATER = 30_000;
// A lane (one site, or a shared front end's sites together) holding this many queued jobs per request it may have in
// flight makes the source that filled it wait its turn (2026-10-07: sources on one site each, like ADP's and CareerPlug's,
// had filled the queue to the high-water mark, 30,000 jobs on 28 sites read ~17 pages a minute, while sources spread over
// many sites, like Workday's thousands of tenants, got no turn).
const LANE_QUEUE_CAP = 200;
// Sites behind one shared front end, read at most this many at a time between them, and cooled down together: Workday's
// tenants (*.myworkdayjobs.com) are one service, which turns away bursts across tenants (WorkdayAPI.ts).
const SHARED_FRONT_ENDS: ReadonlyArray<readonly [suffix: string, inFlight: number]> = [['.myworkdayjobs.com', 4]];
// A shared front end's 403 is it turning us away for a while, not one page's bot wall: its sites wait this long.
const FRONT_END_COOLDOWN_MS = 10 * 60 * 1000;
// The pages of employers with published answers go first (PriorityPages.ts), this many employers at a time.
const PRIORITY_EMPLOYERS_PER_BATCH = 25;
const PRIORITY = '(employers with published answers)';
const REQUEST_TIMEOUT_MS = 30_000;
const MAX_REDIRECTS = 5;
/**
 * A job page is read to the end of its <head> (robots meta tags live there; Lever's heads run to 700KB
 * of inline styles), then up to this much further for JobPosting markup, or to the end when its
 * footer's terms links are wanted; never past READ_LIMIT_BYTES.
 */
const AFTER_HEAD_CHARS = 256 * 1024;
const READ_LIMIT_BYTES = 3 * 1024 * 1024;
const PASS_EVERY_MS = DAY_MS;
const SUMMARY_EVERY_MS = 10 * 60 * 1000;
/** How long a check stands before the page is read again. */
const RECHECK_AFTER_MS: Record<PageOutcome, number> = {
  ok: 30 * DAY_MS,
  noindex: 60 * DAY_MS,
  'search-no': 60 * DAY_MS,
  robots: 30 * DAY_MS,
  gone: 14 * DAY_MS,
  unreadable: 14 * DAY_MS,
  error: DAY_MS,
};
const TERMS_RECHECK_MS = 90 * DAY_MS;
const TERMS_RETRY_MS = 3 * DAY_MS;

interface FrontEnd {
  key: string;
  inFlight: number;
}

interface WorkItem extends StoredJobPage {
  componentName: string;
  origin: string;
  employerKey: string | null;
  host: string;
  /** The shared front end its site sits behind, if any (SHARED_FRONT_ENDS). */
  frontEnd: FrontEnd | null;
  /** Put back once already after its front end turned us away. */
  requeued?: boolean;
}

/** The shared front end a site sits behind (SHARED_FRONT_ENDS); null for a site of its own. */
export function sharedFrontEnd(host: string): FrontEnd | null {
  const found = SHARED_FRONT_ENDS.find(([suffix]) => host.endsWith(suffix));
  return found ? { key: found[0].slice(1), inFlight: found[1] } : null;
}

function laneOf(item: WorkItem): string {
  return item.frontEnd?.key ?? item.origin;
}

function laneWidth(lane: string): number {
  return SHARED_FRONT_ENDS.find(([suffix]) => suffix.slice(1) === lane)?.[1] ?? 1;
}

interface Totals {
  pages: Record<PageOutcome, number>;
  removedJobs: number;
  /** Stub descriptions filled from the page's JobPosting markup (fillJobDescriptionFromPage). */
  descriptions: number;
  employers: Partial<Record<EmployerVerdict, number>>;
  removedForEmployers: number;
}

function emptyTotals(): Totals {
  return { pages: { ok: 0, noindex: 0, 'search-no': 0, robots: 0, gone: 0, unreadable: 0, error: 0 }, removedJobs: 0, descriptions: 0, employers: {}, removedForEmployers: 0 };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

// A stored description this short (HTML included) may be a stub, filled from the page's JobPosting markup when it offers
// one (ScrapedJobsDb.fillJobDescriptionFromPage). Pages read with markup before that began are read once more for it.
const STUB_CANDIDATE_CHARS = 600;
const DESCRIPTION_FILL_SINCE_MS = Date.parse('2026-10-06T04:00:00Z');

function wantsDescription(item: WorkItem, check: PageCheck | undefined): boolean {
  return item.descriptionChars < STUB_CANDIDATE_CHARS && check?.outcome === 'ok' && check.jobPosting && check.checkedAtMs < DESCRIPTION_FILL_SINCE_MS;
}

function needsCheck(check: PageCheck | undefined, nowMs: number): boolean {
  if (!check) return true;
  const wait = check.outcome === 'error' ? RECHECK_AFTER_MS.error * Math.min(check.attempts, 7) : RECHECK_AFTER_MS[check.outcome];
  return nowMs - check.checkedAtMs >= wait;
}

function needsTerms(item: WorkItem, inFlight: ReadonlySet<string>, nowMs: number): boolean {
  if (!item.employerKey || !EMPLOYER_SITE_SOURCES.has(item.componentName) || inFlight.has(item.employerKey)) return false;
  const record = getEmployerTerms(item.employerKey);
  if (!record) return true;
  const wait = record.verdict === 'error' ? TERMS_RETRY_MS : TERMS_RECHECK_MS;
  return nowMs - record.checkedAtMs >= wait;
}

/** Reads a body up to `limit` bytes, or until `enough` says the text so far suffices; then hangs up. */
async function readSome(response: Response, limit: number, enough: (text: string, added: string) => boolean): Promise<string> {
  const reader = response.body?.getReader();
  if (!reader) return '';
  const decoder = new TextDecoder();
  let text = '';
  let bytes = 0;
  try {
    while (bytes < limit) {
      const { done, value } = await reader.read();
      if (done) break;
      bytes += value.byteLength;
      const added = decoder.decode(value, { stream: true });
      // The new text plus a little of the old, so a tag split across chunks is still seen.
      const window = text.slice(-200) + added;
      text += added;
      if (enough(text, window)) break;
    }
  } finally {
    await reader.cancel().catch(() => undefined);
  }
  return text;
}

export interface PageRead {
  outcome: PageOutcome;
  finalUrl: string;
  html: string;
  xRobotsTag: string | null;
  detail?: string;
  /** Rate-limited: try again once the site's cooldown ends. */
  retryAfterMs?: number;
}

/** Fetches a job page, a redirect at a time so each hop's robots.txt is asked. */
export async function readJobPage(url: string, wantFooter: boolean): Promise<PageRead> {
  let current = url;
  for (let hop = 0; hop <= MAX_REDIRECTS; hop += 1) {
    let response: Response;
    try {
      response = await scraperFetch(current, {
        redirect: 'manual',
        headers: { Accept: 'text/html,application/xhtml+xml;q=0.9,*/*;q=0.5' },
        signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      }, { noStore: true, quiet: true });
    } catch (error) {
      if (isRobotsDisallowedError(error)) {
        if (error.rule === 'Content-Signal: search=no') return { outcome: 'search-no', finalUrl: current, html: '', xRobotsTag: null };
        if (error.rule === 'robots.txt unreachable') return { outcome: 'error', finalUrl: current, html: '', xRobotsTag: null, detail: error.rule };
        return { outcome: 'robots', finalUrl: current, html: '', xRobotsTag: null, detail: error.rule ?? undefined };
      }
      if (isRateLimitedScrapeError(error)) {
        return { outcome: 'error', finalUrl: current, html: '', xRobotsTag: null, retryAfterMs: Math.max(60_000, getHostRateLimitRemainingMs(current)) };
      }
      return { outcome: 'error', finalUrl: current, html: '', xRobotsTag: null, detail: String((error as Error)?.message ?? error).slice(0, 160) };
    }
    const location = response.headers.get('location');
    if (response.status >= 300 && response.status < 400 && location) {
      await response.body?.cancel().catch(() => undefined);
      try {
        current = new URL(location, current).href;
      } catch {
        return { outcome: 'error', finalUrl: current, html: '', xRobotsTag: null, detail: `bad redirect ${location.slice(0, 80)}` };
      }
      continue;
    }
    const xRobotsTag = response.headers.get('x-robots-tag');
    if (response.status === 404 || response.status === 410) {
      await response.body?.cancel().catch(() => undefined);
      return { outcome: 'gone', finalUrl: current, html: '', xRobotsTag };
    }
    if (!response.ok) {
      await response.body?.cancel().catch(() => undefined);
      return { outcome: response.status >= 500 ? 'error' : 'unreadable', finalUrl: current, html: '', xRobotsTag, detail: String(response.status) };
    }
    const contentType = response.headers.get('content-type') ?? '';
    if (contentType && !/html|xml/i.test(contentType)) {
      await response.body?.cancel().catch(() => undefined);
      return { outcome: 'ok', finalUrl: current, html: '', xRobotsTag };
    }
    let headClosedAt = -1;
    let markupAt = -1;
    let markupRead = false;
    const html = await readSome(response, READ_LIMIT_BYTES, (text, window) => {
      if (headClosedAt < 0 && /<\/head\s*>/i.test(window)) headClosedAt = text.length;
      const windowStart = text.length - window.length;
      if (markupAt < 0) {
        const index = jobPostingMarkupIndex(window);
        if (index >= 0) markupAt = windowStart + index;
      }
      // Read to the end of the JobPosting's script block: the employer's name and website come after its @type.
      markupRead ||= markupAt >= 0 && /<\/script\s*>/i.test(text.slice(Math.max(markupAt, windowStart)));
      if (wantFooter || headClosedAt < 0) return false;
      return markupRead || text.length - headClosedAt > AFTER_HEAD_CHARS;
    }).catch(() => '');
    return { outcome: 'ok', finalUrl: current, html, xRobotsTag };
  }
  return { outcome: 'error', finalUrl: current, html: '', xRobotsTag: null, detail: 'too many redirects' };
}

/** Reads one terms page (or recalls the last reading, unless `fresh`) and classifies it. */
async function readTermsLink(url: string, nowMs: number, fresh = false): Promise<TermsLinkRecord> {
  const known = getTermsLinkCheck(url);
  if (!fresh && known && nowMs - known.checkedAtMs < (known.verdict === 'error' ? TERMS_RETRY_MS : TERMS_RECHECK_MS)) return known;
  let record: TermsLinkRecord;
  try {
    const { text } = await fetchTermsDocument(url, 'html', false, { quiet: true });
    const finding: TermsFinding | null = classifyTermsText(text);
    // A reading too short to hold terms says nothing about them: unreadable, never clear (until 2026-10-10 an empty
    // reading counted as "nothing against our use", for 164 employers).
    const verdict = !finding && text.length < MIN_TERMS_TEXT ? 'unreadable' : verdictFor(finding);
    record = { url, checkedAtMs: nowMs, verdict, category: finding?.category ?? null, clause: finding?.clause ?? null, detail: `${text.length} chars` };
  } catch (error) {
    const message = String((error as Error)?.message ?? error);
    const refused = isRobotsDisallowedError(error) || /^40[13]\b/.test(message);
    record = { url, checkedAtMs: nowMs, verdict: refused ? 'unreadable' : 'error', category: null, clause: null, detail: message.slice(0, 200) };
  }
  recordTermsLinkCheck(record);
  return record;
}

const VERDICT_RANK: Record<TermsLinkRecord['verdict'], number> = { block: 0, 'within-law': 1, clear: 2, unreadable: 3, error: 4 };

/** Fewer characters than this can't be a page of terms (an empty <main>, a page that renders its text by script). */
const MIN_TERMS_TEXT = 300;

/**
 * Bumped when the terms classifier changes in a way that can lift a block. 2026-09-28: "unless expressly
 * permitted by law" read as permission only beyond the law, and "et seq." no longer ends a sentence.
 */
const TERMS_CLASSIFIER_VERSION = '2026-10-10-short-readings';
/**
 * Readings made since this version's reader went live count as read again: the pass is set done only when it completes,
 * and restarts every 20-60 minutes had it start over each time (2026-10-10).
 */
const TERMS_CLASSIFIER_SINCE_MS = Date.parse('2026-10-10T08:30:00Z');

function readTermsLinkSinceClassifier(url: string, nowMs: number): Promise<TermsLinkRecord> {
  const known = getTermsLinkCheck(url);
  if (known && known.checkedAtMs >= TERMS_CLASSIFIER_SINCE_MS) return Promise.resolve(known);
  return runTreating403AsPerResource(() => readTermsLink(url, nowMs, true));
}

/**
 * After a classifier change, reads again the terms of the employers left out for their copying rules
 * (the only verdicts such a change can lift). A lifted block stands at once, so the employer's jobs are
 * saved again at the next scrape, and its terms are checked in full at its next job page. Blocks for
 * bots or non-commercial use are left alone. Since 2026-10-10 it also reads again every terms page that was
 * cleared on a reading too short to hold terms (an empty <main> read as no terms at all), and has the employers
 * cleared on one checked again at their next job page.
 */
export async function reclassifyStoredTerms(log: (line: string) => void = console.log): Promise<string[]> {
  if (getState('terms_classifier_version') === TERMS_CLASSIFIER_VERSION) return [];
  const nowMs = Date.now();
  const lifted: string[] = [];
  let failed = 0;
  for (const record of listEmployerTerms(['block']).filter((row) => row.category === 'reproduction' && row.termsUrl)) {
    const reading = await readTermsLinkSinceClassifier(record.termsUrl!, nowMs);
    if (reading.verdict === 'error' || reading.verdict === 'unreadable') {
      failed += 1;
      continue;
    }
    if (reading.verdict === 'block') continue;
    // Checked at time zero: the next job page reads all of the employer's terms links again.
    recordEmployerTerms({ ...record, checkedAtMs: 0, verdict: reading.verdict, category: reading.category, clause: reading.clause });
    lifted.push(`${record.employer} (${record.host}): ${reading.verdict}`);
  }
  // Every terms page an employer was cleared on is read again with today's reader and classifier (2026-10-10: an empty
  // <main> read as no terms at all for 164 employers, and "are not allowed to ... copy" and "scripts designed to scrape"
  // went unnoticed). An employer whose page now forbids our use, or had read as (nearly) empty, is checked again in full
  // (all its terms links) at its next job page, where a block leaves its jobs out.
  const before = new Map<string, TermsLinkRecord | undefined>();
  const after = new Map<string, TermsLinkRecord>();
  let rechecked = 0;
  for (const record of listEmployerTerms(['clear']).filter((row) => row.termsUrl)) {
    const url = record.termsUrl!;
    if (!after.has(url)) {
      before.set(url, getTermsLinkCheck(url));
      after.set(url, await readTermsLinkSinceClassifier(url, nowMs));
    }
    const was = before.get(url);
    const wasShort = was?.verdict === 'clear' && Number.parseInt(was.detail ?? '', 10) < MIN_TERMS_TEXT;
    const now = after.get(url)!.verdict;
    if (now === 'block' || now === 'within-law' || wasShort) {
      recordEmployerTerms({ ...record, checkedAtMs: 0 });
      rechecked += 1;
    }
  }
  const nowForbid = [...after.values()].filter((reading) => reading.verdict === 'block').length;
  if (after.size > 0) log(`[PageSignals] ${after.size} terms page(s) employers were cleared on read again: ${nowForbid} now forbid our use; ${rechecked} employer(s) checked again at their next job page.`);
  // Done once a full attempt is made: a terms page that couldn't be read keeps its employer left out (the careful side) and
  // is read again at its usual recheck (TERMS_RECHECK_MS). Until 2026-10-05 an unreadable page made every start read all
  // ~220 pages again, one at a time, before any job page was checked: the checks stalled for a day and a half.
  setState('terms_classifier_version', TERMS_CLASSIFIER_VERSION);
  log(`[PageSignals] Terms classifier changed: ${lifted.length} employer(s) no longer left out${lifted.length ? `: ${lifted.join('; ')}` : ''}${failed ? `; ${failed} terms page(s) unreadable, tried again at the next start` : ''}.`);
  return lifted;
}

export class PageSignalsChecker {
  private readonly queues = new Map<string, WorkItem[]>();
  private readonly siteReadyAt = new Map<string, number>();
  private readonly busySites = new Set<string>();
  private readonly termsInFlight = new Set<string>();
  /** Queued jobs per lane: a site, or a shared front end's sites together. */
  private readonly laneQueued = new Map<string, number>();
  private readonly frontEndInFlight = new Map<string, number>();
  private readonly frontEndReadyAt = new Map<string, number>();
  /** The lanes each source's last batch went to: while every one is full, the source waits. */
  private readonly lastLanes = new Map<string, string[]>();
  /** Employers with published answers whose stub-described ads are read first, and how far through them. */
  private priorityKeys: string[] = [];
  private priorityAt = 0;
  private priorityEmployers = 0;
  private queued = 0;
  private inFlight = 0;
  private componentIndex = 0;
  private components: string[] = [];
  private exhausted = new Set<string>();
  private running = false;
  private checksDone = 0;
  /** Errors by site (or shared front end) and reason, for the summary: which sites a run's errors come from. */
  private errorsBy = new Map<string, number>();
  totals: Totals = emptyTotals();

  constructor(private readonly options: {
    maxChecks?: number; components?: string[]; log?: (line: string) => void;
    /** These jobs only, instead of walking every source (pageSignalsCli fill-sample). */
    items?: Array<StoredJobPage & { componentName: string }>;
    /** Before the walk, the stub-described ads of employers with published answers (PriorityPages.ts). */
    priorityFirst?: boolean;
  } = {}) {}

  private log(line: string): void {
    (this.options.log ?? console.log)(`[PageSignals] ${line}`);
  }

  private loadComponents(): void {
    const stored = selectStoredComponentNames();
    const wanted = this.options.components ? new Set(this.options.components) : null;
    this.components = stored.filter((name) => !isLicensedSource(name) && !getBlockedSource(name) && (!wanted || wanted.has(name))).sort();
  }

  /** Jobs to delete without reading their page again (a standing refusal, or an employer left out). */
  private async removeKnownRefusals(componentName: string, keys: string[]): Promise<void> {
    if (keys.length === 0) return;
    this.totals.removedJobs += await removeJobs(componentName, keys);
  }

  /** Queues the next batch of one source's jobs whose pages need reading; false when it has none left. */
  private async refillFrom(componentName: string, nowMs: number): Promise<boolean> {
    if (componentName === PRIORITY) return this.refillPriority(nowMs);
    const cursor = getCursor(componentName);
    const pages = selectJobPagesAfter(componentName, cursor, BATCH_ROWS);
    if (pages.length === 0) return false;
    setCursor(componentName, pages[pages.length - 1].rowid);
    await this.enqueue(componentName, pages, nowMs);
    return true;
  }

  /** Queues the next employers' stub-described ads (PriorityPages.ts); false when every one has been queued. */
  private async refillPriority(nowMs: number): Promise<boolean> {
    if (this.priorityAt >= this.priorityKeys.length) return false;
    const keys = this.priorityKeys.slice(this.priorityAt, this.priorityAt + PRIORITY_EMPLOYERS_PER_BATCH);
    this.priorityAt += keys.length;
    const { pages, employers } = stubPagesOfEmployers(keys);
    this.priorityEmployers += employers;
    const byComponent = new Map<string, StoredJobPage[]>();
    for (const page of pages) byComponent.set(page.componentName, [...(byComponent.get(page.componentName) ?? []), page]);
    const lanes = new Set<string>();
    for (const [componentName, componentPages] of byComponent) {
      if (!this.components.includes(componentName)) continue;   // licensed or blocked
      await this.enqueue(componentName, componentPages, nowMs);
      for (const lane of this.lastLanes.get(componentName) ?? []) lanes.add(lane);
    }
    this.lastLanes.set(PRIORITY, [...lanes]);
    return true;
  }

  private push(item: WorkItem, front = false): void {
    const queue = this.queues.get(item.origin);
    if (!queue) this.queues.set(item.origin, [item]);
    else if (front) queue.unshift(item);
    else queue.push(item);
    this.queued += 1;
    this.laneQueued.set(laneOf(item), (this.laneQueued.get(laneOf(item)) ?? 0) + 1);
  }

  private unqueue(lane: string, count: number): void {
    const left = (this.laneQueued.get(lane) ?? 0) - count;
    if (left > 0) this.laneQueued.set(lane, left);
    else this.laneQueued.delete(lane);
  }

  private laneFull(lane: string): boolean {
    return (this.laneQueued.get(lane) ?? 0) >= LANE_QUEUE_CAP * laneWidth(lane);
  }

  /** Whether every lane a source's last batch went to is full: it waits for them to drain. */
  private waiting(componentName: string): boolean {
    const lanes = this.lastLanes.get(componentName);
    return !!lanes && lanes.length > 0 && lanes.every((lane) => this.laneFull(lane));
  }

  /** Requests the queued jobs could have in flight now: one a site, a shared front end's width for its sites. */
  private openLanes(): number {
    let open = 0;
    for (const lane of this.laneQueued.keys()) open += laneWidth(lane);
    return open;
  }

  /** Queues the jobs among these whose pages need reading, and deletes those a standing refusal covers. */
  private async enqueue(componentName: string, pages: StoredJobPage[], nowMs: number): Promise<void> {
    const checks = getPageChecks(pages.map((page) => page.url));
    const blockedEmployers = getBlockedEmployerKeys();
    const refusedKeys: string[] = [];
    const lanes = new Set<string>();
    for (const page of pages) {
      let url: URL;
      try {
        url = new URL(page.url);
      } catch {
        continue;
      }
      if (!/^https?:$/.test(url.protocol)) continue;
      const employer = employerKeyFor(componentName, page.url, page.company);
      const check = checks.get(page.url);
      if (isRefusal(check, nowMs) || getEmployerBlock(componentName, page.url) || (employer && blockedEmployers.has(employer.key))) {
        refusedKeys.push(page.jobKey);
        continue;
      }
      const host = url.hostname.toLowerCase();
      const item: WorkItem = { ...page, componentName, origin: url.origin, employerKey: employer?.key ?? null, host, frontEnd: sharedFrontEnd(host) };
      if (!needsCheck(check, nowMs) && !needsTerms(item, this.termsInFlight, nowMs) && !wantsDescription(item, check)) continue;
      this.push(item);
      lanes.add(laneOf(item));
    }
    this.lastLanes.set(componentName, [...lanes]);
    await this.removeKnownRefusals(componentName, refusedKeys);
  }

  private async refill(nowMs: number): Promise<void> {
    let attempts = 0;
    // Enough queued, and spread over enough sites to keep every lane busy (one request at a time per site): a batch of one
    // source's rows often covers a handful of sites, and 2,188 queued jobs on 6 sites had left half the lanes idle. A
    // source whose sites are all full waits its turn (LANE_QUEUE_CAP).
    const wantMore = () => this.queued < QUEUE_LOW_WATER || (this.openLanes() < CONCURRENCY * 2 && this.queued < QUEUE_HIGH_WATER);
    while (wantMore() && this.exhausted.size < this.components.length && attempts < this.components.length * 2) {
      const componentName = this.components[this.componentIndex % this.components.length];
      this.componentIndex += 1;
      attempts += 1;
      if (this.exhausted.has(componentName) || this.waiting(componentName)) continue;
      if (!(await this.refillFrom(componentName, nowMs))) this.exhausted.add(componentName);
      // The event loop free between batches (2026-10-17: filling up to QUEUE_HIGH_WATER at a start, batch after batch with
      // no real yield, held searches for ~30 s).
      await new Promise<void>((resolve) => setImmediate(resolve));
    }
  }

  private async leaveOutEmployer(item: WorkItem): Promise<void> {
    if (!item.employerKey) return;
    const keys = selectJobPagesOnHosts(item.componentName, [item.host])
      .filter((page) => employerKeyFor(item.componentName, page.url, page.company)?.key === item.employerKey)
      .map((page) => page.jobKey);
    const removed = await removeJobs(item.componentName, keys);
    this.totals.removedForEmployers += removed;
    this.totals.removedJobs += removed;
    // Anything still queued for this employer has nothing left to check.
    const queue = this.queues.get(item.origin);
    if (queue) {
      const kept = queue.filter((queuedItem) => queuedItem.employerKey !== item.employerKey);
      this.queued -= queue.length - kept.length;
      this.unqueue(laneOf(item), queue.length - kept.length);
      this.queues.set(item.origin, kept);
    }
  }

  private async checkEmployerTerms(item: WorkItem, html: string, pageUrl: string, nowMs: number): Promise<void> {
    if (!item.employerKey) return;
    const links = html ? extractTermsLinks(html, pageUrl) : [];
    let verdict: EmployerVerdict = 'none';
    let best: TermsLinkRecord | null = null;
    for (const link of links) {
      const record = await runTreating403AsPerResource(() => readTermsLink(link.href, nowMs));
      if (!best || VERDICT_RANK[record.verdict] < VERDICT_RANK[best.verdict]) best = record;
      if (record.verdict === 'block') break;
    }
    if (best) verdict = best.verdict === 'error' ? 'error' : best.verdict;
    recordEmployerTerms({
      employerKey: item.employerKey,
      componentName: item.componentName,
      host: item.host,
      employer: item.company,
      checkedAtMs: nowMs,
      verdict,
      category: best?.category ?? null,
      termsUrl: best?.url ?? null,
      clause: best?.clause ?? null,
    });
    this.totals.employers[verdict] = (this.totals.employers[verdict] ?? 0) + 1;
    if (verdict === 'block' && !getBlockedEmployerKeys().has(item.employerKey)) return; // overridden by hand
    if (verdict === 'block') await this.leaveOutEmployer(item);
  }

  /**
   * Keeps what the page's JobPosting data says about the employer (its name, website and a short
   * excerpt of its description) for the employer AI prompt; not when the site says ai-input=no.
   */
  private noteEmployerContext(item: WorkItem, html: string, pageUrl: string, nowMs: number): void {
    const posting = readJobPostingData(html);
    if (!posting || !item.company) return;
    const links = [...html.matchAll(/\bhref\s*=\s*["'](https?:\/\/[^"'#?\s]+)/gi)].map((match) => match[1]);
    recordEmployerContext(item.company, {
      website: employerWebsite([...posting.organizationUrls, ...domainsInText(posting.description), pageUrl, ...links], item.company),
      about: aboutEmployerExcerpt(posting.description, item.company),
      organizationName: posting.organizationName,
      sourceUrl: pageUrl,
    }, nowMs);
  }

  /** A stub description filled from the page's JobPosting markup, and the job indexed again with it. */
  private async fillDescription(item: WorkItem, html: string): Promise<void> {
    const posting = readJobPostingData(html);
    const node = readJobPostingNode(html);
    // JSON-LD first; else the posting's microdata (SuccessFactors career sites).
    const micro = posting?.description && node ? null : readJobPostingMicrodata(html);
    const description = posting?.description && node ? posting.description : micro?.description ?? '';
    if (!description) return;
    const title = decodeEntities(node && posting?.description ? (typeof node.title === 'string' ? node.title : '') : micro?.title ?? '');
    const filled = fillJobDescriptionFromPage(item.componentName, item.jobKey, decodeEntities(description), title);
    if (!filled) return;
    this.totals.descriptions += 1;
    const { indexSavedJobs } = await import('../../../searchIndex/searchIndexRuntime.js');
    await indexSavedJobs(item.componentName, [filled.job], filled.seenMs);
  }

  /** Its job page turned us away, so its footer links can't be read (tried again in a few months). */
  private recordUnreadableEmployer(item: WorkItem, nowMs: number, detail?: string): void {
    if (!item.employerKey) return;
    recordEmployerTerms({
      employerKey: item.employerKey, componentName: item.componentName, host: item.host, employer: item.company,
      checkedAtMs: nowMs, verdict: 'unreadable', category: null, termsUrl: null, clause: detail ? `job page: ${detail}` : null,
    });
    this.totals.employers.unreadable = (this.totals.employers.unreadable ?? 0) + 1;
  }

  private async process(item: WorkItem): Promise<void> {
    const nowMs = Date.now();
    const checks = getPageChecks([item.url]);
    const wantPage = needsCheck(checks.get(item.url), nowMs) || wantsDescription(item, checks.get(item.url));
    const wantTerms = needsTerms(item, this.termsInFlight, nowMs);
    if (!wantPage && !wantTerms) return;
    if (wantTerms && item.employerKey) this.termsInFlight.add(item.employerKey);
    try {
      // A 403 is one page refusing us (a bot wall), not the platform throttling: don't cool the whole host down.
      const page = await runTreating403AsPerResource(() => readJobPage(item.url, wantTerms));
      if (page.retryAfterMs) {
        // The site is cooling down: put the job back and wait (with the other sites behind its front end).
        this.siteReadyAt.set(item.origin, Date.now() + page.retryAfterMs);
        if (item.frontEnd) this.frontEndReadyAt.set(item.frontEnd.key, Date.now() + page.retryAfterMs);
        this.push(item, true);
        return;
      }
      if (item.frontEnd && page.outcome === 'unreadable' && page.detail === '403' && !item.requeued) {
        this.log(`${item.frontEnd.key} answered 403: its sites wait ${FRONT_END_COOLDOWN_MS / 60_000} minutes.`);
        this.frontEndReadyAt.set(item.frontEnd.key, Date.now() + FRONT_END_COOLDOWN_MS);
        this.push({ ...item, requeued: true });
        return;
      }
      const directives = readPageDirectives(page.xRobotsTag, page.html);
      const outcome: PageOutcome = page.outcome === 'ok' && directives.noindex ? 'noindex' : page.outcome;
      let signals: Record<string, boolean> | null = null;
      try {
        signals = contentSignalsFor(new URL(page.finalUrl));
      } catch {
        signals = null;
      }
      if (wantPage || outcome !== 'ok') {
        recordPageCheck(item.url, {
          outcome,
          checkedAtMs: nowMs,
          nosnippet: directives.nosnippet,
          maxSnippet: directives.maxSnippet,
          jobPosting: directives.jobPosting,
          aiInputNo: signals?.['ai-input'] === false,
        });
        this.totals.pages[outcome] += 1;
        this.checksDone += 1;
        if (outcome === 'error') {
          const reason = `${laneOf(item).replace(/^https?:\/\//, '')} (${(page.detail ?? 'retry later').slice(0, 40)})`;
          this.errorsBy.set(reason, (this.errorsBy.get(reason) ?? 0) + 1);
        }
      }
      if (outcome === 'noindex' || outcome === 'search-no') {
        this.totals.removedJobs += await removeJobs(item.componentName, [item.jobKey]);
        return;
      }
      // A gone page means the posting has closed: searches leave it out (unless asked for closed jobs). Back again: open.
      if (outcome === 'gone' || outcome === 'ok') await markJobsClosed(item.componentName, [item.jobKey], outcome === 'gone');
      if (outcome === 'ok' && page.html && signals?.['ai-input'] !== false) {
        try {
          this.noteEmployerContext(item, page.html, page.finalUrl, nowMs);
        } catch (error) {
          this.log(`employer context not kept for ${item.url.slice(0, 120)}: ${String(error)}`);
        }
      }
      if (outcome === 'ok' && page.html && item.descriptionChars < STUB_CANDIDATE_CHARS) {
        try {
          await this.fillDescription(item, page.html);
        } catch (error) {
          this.log(`description not filled for ${item.url.slice(0, 120)}: ${String(error)}`);
        }
      }
      if (wantTerms && page.outcome === 'ok') await this.checkEmployerTerms(item, page.html, page.finalUrl, nowMs);
      else if (wantTerms && (page.outcome === 'robots' || page.outcome === 'unreadable')) this.recordUnreadableEmployer(item, nowMs, page.detail);
    } finally {
      if (wantTerms && item.employerKey) this.termsInFlight.delete(item.employerKey);
    }
  }

  private nextItem(nowMs: number): WorkItem | null {
    for (const [origin, queue] of this.queues) {
      if (queue.length === 0) {
        this.queues.delete(origin);
        continue;
      }
      if (this.busySites.has(origin) || (this.siteReadyAt.get(origin) ?? 0) > nowMs) continue;
      const frontEnd = queue[0].frontEnd;
      if (frontEnd && ((this.frontEndInFlight.get(frontEnd.key) ?? 0) >= frontEnd.inFlight || (this.frontEndReadyAt.get(frontEnd.key) ?? 0) > nowMs)) continue;
      this.queued -= 1;
      const item = queue.shift()!;
      this.unqueue(laneOf(item), 1);
      return item;
    }
    return null;
  }

  private dispatch(): void {
    const nowMs = Date.now();
    while (this.inFlight < CONCURRENCY) {
      if (this.options.maxChecks !== undefined && this.checksDone + this.inFlight >= this.options.maxChecks) return;
      const item = this.nextItem(nowMs);
      if (!item) return;
      this.inFlight += 1;
      this.busySites.add(item.origin);
      const frontEnd = item.frontEnd?.key;
      if (frontEnd) this.frontEndInFlight.set(frontEnd, (this.frontEndInFlight.get(frontEnd) ?? 0) + 1);
      void this.process(item)
        .catch((error) => this.log(`check failed for ${item.componentName} ${item.url.slice(0, 120)}: ${String(error)}`))
        .finally(() => {
          this.inFlight -= 1;
          this.busySites.delete(item.origin);
          if (frontEnd) this.frontEndInFlight.set(frontEnd, Math.max(0, (this.frontEndInFlight.get(frontEnd) ?? 0) - 1));
          this.siteReadyAt.set(item.origin, Math.max(this.siteReadyAt.get(item.origin) ?? 0, Date.now() + SITE_GAP_MS));
        });
    }
  }

  private summary(): string {
    const pages = Object.entries(this.totals.pages).filter(([, count]) => count > 0).map(([outcome, count]) => `${outcome} ${count}`).join(', ') || 'none';
    const employers = Object.entries(this.totals.employers).map(([verdict, count]) => `${verdict} ${count}`).join(', ') || 'none';
    const priority = this.priorityKeys.length > 0
      ? `; published employers' ads: ${Math.min(this.priorityAt, this.priorityKeys.length)} of ${this.priorityKeys.length} employers looked at, ${this.priorityEmployers} with stubs queued`
      : '';
    const errors = [...this.errorsBy.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([reason, count]) => `${reason} ${count}`).join(', ');
    return `pages read: ${pages}${errors ? ` (most errors: ${errors})` : ''}; descriptions filled: ${this.totals.descriptions}; employers' terms: ${employers}; jobs removed: ${this.totals.removedJobs} (${this.totals.removedForEmployers} for employers' terms); queued ${this.queued} across ${this.queues.size} site(s)${priority}`;
  }

  /** One walk over every stored job (or until maxChecks pages have been read). */
  async runPass(): Promise<Totals> {
    this.loadComponents();
    this.exhausted = new Set();
    if (this.options.priorityFirst && !this.options.items) {
      this.priorityKeys = publishedEmployerKeys();
      this.priorityAt = 0;
      this.components = [PRIORITY, ...this.components];
    }
    if (this.options.items) {
      this.components = [];
      const byComponent = new Map<string, StoredJobPage[]>();
      for (const item of this.options.items) byComponent.set(item.componentName, [...(byComponent.get(item.componentName) ?? []), item]);
      for (const [componentName, pages] of byComponent) await this.enqueue(componentName, pages, Date.now());
    }
    this.running = true;
    let lastSummaryAt = Date.now();
    while (this.running) {
      const nowMs = Date.now();
      await this.refill(nowMs);
      this.dispatch();
      const capped = this.options.maxChecks !== undefined && this.checksDone >= this.options.maxChecks;
      if ((this.queued === 0 && this.exhausted.size >= this.components.length) || capped) {
        if (this.inFlight === 0) break;
      }
      if (nowMs - lastSummaryAt >= SUMMARY_EVERY_MS) {
        this.log(this.summary());
        lastSummaryAt = nowMs;
      }
      await sleep(this.inFlight >= CONCURRENCY || this.queued === 0 ? 250 : 50);
    }
    if (this.checksDone > 0 || this.totals.removedJobs > 0) this.log(`pass done: ${this.summary()}`);
    return this.totals;
  }

  stop(): void {
    this.running = false;
  }
}

let started = false;

/**
 * Runs the checks in the background for as long as the server runs: one pass, then new jobs as they
 * arrive, and a full pass again each day. PAGE_SIGNALS_CHECK=false turns it off.
 */
export function startPageSignalsCheck(): void {
  if (started || process.env.PAGE_SIGNALS_CHECK === 'false' || process.env.VITEST) return;
  started = true;
  // Beside the checks, not before them (it reads its terms pages one at a time).
  void reclassifyStoredTerms().catch((error) => console.error('[PageSignals] Re-reading terms failed:', error));
  void (async () => {
    for (;;) {
      const lastPass = Number(getState('last_pass_started_ms') ?? 0);
      if (Date.now() - lastPass >= PASS_EVERY_MS) {
        resetCursors();
        setState('last_pass_started_ms', String(Date.now()));
        console.log(`[PageSignals] Starting a daily pass over stored jobs (${CONCURRENCY} sites at a time).`);
      }
      // Walks from each source's cursor: after a full pass, only the jobs saved since. Published employers' stubs first.
      await new PageSignalsChecker({ priorityFirst: true }).runPass();
      await sleep(10 * 60 * 1000);
    }
  })().catch((error) => console.error('[PageSignals] Stopped:', error));
}
