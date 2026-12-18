import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, readBodyWithin, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// CalCareers is the State of California's job board (~6,000 open postings from ~200 departments).
// Its search runs on ASP.NET postbacks, but every posting has a print page keyed by a sequential job
// control number (~115 new numbers a day). Each run reads the numbers after the newest it has seen
// (a first run reads back ~6,000), keeps what it parsed in cache/calcareers-postings.json, and
// returns the postings whose final filing date hasn't passed; "until filled" ones are re-read every
// two weeks. The pages are ~420 KB, mostly ASP.NET page state, so they skip the HTTP cache. The pages
// carry no posting date: numbers are handed out in order, so a posting's date is estimated from how
// far it is behind the newest number (or the day it was first read, if earlier).
const PRINT_URL = 'https://calcareers.ca.gov/CalHrPublic/Jobs/JobPostingPrint.aspx?jcid=';
const JOB_URL = 'https://calcareers.ca.gov/CalHrPublic/Jobs/JobPosting.aspx?JobControlId=';
const DEFAULT_START_ID = 534_000;
const FIRST_RUN_BACKFILL = 6_000;
// Numbers are handed out to drafts too: this many missing in a row means we're past the newest.
const MISS_STREAK_END = 150;
// Missing numbers this close to the newest are retried (drafts get published later).
const RECHECK_MISSING_WINDOW = 1_500;
const RECHECK_UNTIL_FILLED_MS = 14 * 24 * 60 * 60 * 1000;
// A posting whose filing date couldn't be read counts as open this long after it was read.
const UNKNOWN_FILING_OPEN_MS = 30 * 24 * 60 * 60 * 1000;
const MAX_ERROR_STREAK = 30;
const IDS_PER_DAY = 115;
const DAY_MS = 24 * 60 * 60 * 1000;
const CONCURRENCY = 3;
const REQUEST_DELAY_MS = 250;
const SAVE_EVERY = 200;

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_STATE_FILE = path.resolve(moduleDir, '../../../cache/calcareers-postings.json');

export interface CalCareersPosting {
  title: string;
  company: string;
  location: string;
  remote: string;
  type: string;
  salaryMin?: number;
  salaryMax?: number;
  salaryPeriod?: string;
  description: string;
  /** YYYY-MM-DD, or "until-filled". */
  filing: string;
  seenAt: number;
  checkedAt: number;
}

interface CalCareersState {
  scannedThrough: number;
  missing: number[];
  postings: Record<string, CalCareersPosting>;
}

function stateFile(): string {
  return process.env.CALCAREERS_STATE_FILE || DEFAULT_STATE_FILE;
}

async function loadState(): Promise<CalCareersState> {
  try {
    const parsed = JSON.parse(await readFile(stateFile(), 'utf8')) as Partial<CalCareersState>;
    return { scannedThrough: Number(parsed.scannedThrough ?? 0), missing: parsed.missing ?? [], postings: parsed.postings ?? {} };
  } catch {
    return { scannedThrough: 0, missing: [], postings: {} };
  }
}

async function saveState(state: CalCareersState): Promise<void> {
  const file = stateFile();
  await mkdir(path.dirname(file), { recursive: true });
  await writeFile(`${file}.tmp`, JSON.stringify(state), 'utf8');
  await rename(`${file}.tmp`, file);
}

function pageLines(html: string): string[] {
  return html
    .replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<[^>]+>/g, '\n')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&#39;|&#x27;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .split('\n')
    .map((line) => line.replace(/\s+/g, ' ').trim())
    .filter(Boolean);
}

const PERIODS: Record<string, string> = { month: 'month', year: 'year', hour: 'hour', day: 'day', week: 'week' };

/** A posting from its print page; null when the number isn't a published posting. */
export function parseCalCareersPosting(html: string, id: number, nowMs = Date.now()): CalCareersPosting | null {
  const lines = pageLines(html);
  const codeIndex = lines.indexOf(`JC-${id}`);
  if (codeIndex < 2) return null;
  const after = (label: string) => {
    const index = lines.indexOf(label);
    return index >= 0 ? lines[index + 1] ?? '' : '';
  };
  const title = after('Working Title:') || lines[codeIndex - 2];
  const company = lines[codeIndex - 1];
  if (!title || !company) return null;
  const salary = lines.find((line) => /^\$[\d,.]+\s*-\s*\$[\d,.]+ per (month|year|hour|day|week)/i.test(line)) ?? '';
  const [, low, high, period] = salary.match(/^\$([\d,.]+)\s*-\s*\$([\d,.]+) per (\w+)/i) ?? [];
  const filingText = after('Final Filing Date:');
  const filingDate = filingText.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  const place = after('Work Location:');
  const telework = after('Telework:');
  const jobType = after('Job Type:');
  const start = lines.indexOf('Job Description and Duties');
  const end = lines.indexOf('Position Details');
  const duties = start >= 0 ? lines.slice(start + 1, end > start ? end : start + 40) : [];
  return {
    title,
    company,
    location: place ? `${place}, California` : 'California',
    remote: /telework/i.test(telework) ? 'Remote' : /hybrid/i.test(telework) ? 'Hybrid' : 'Unknown',
    type: /part/i.test(jobType) ? 'Part-time' : 'Full-time',
    salaryMin: low ? Number(low.replace(/,/g, '')) : undefined,
    salaryMax: high ? Number(high.replace(/,/g, '')) : undefined,
    salaryPeriod: period ? PERIODS[period.toLowerCase()] : undefined,
    description: sanitizeJobDescription([jobType, telework ? `Telework: ${telework}` : '', ...duties].filter(Boolean).join('\n')).slice(0, 8_000),
    filing: filingDate
      ? `${filingDate[3]}-${filingDate[1].padStart(2, '0')}-${filingDate[2].padStart(2, '0')}`
      : /until filled/i.test(filingText) ? 'until-filled' : '',
    seenAt: nowMs,
    checkedAt: nowMs,
  };
}

function isOpen(posting: CalCareersPosting, nowMs: number): boolean {
  if (posting.filing === 'until-filled') return true;
  if (!posting.filing) return nowMs - posting.checkedAt < UNKNOWN_FILING_OPEN_MS;
  const filingMs = Date.parse(`${posting.filing}T23:59:59-08:00`);
  return Number.isFinite(filingMs) && filingMs >= nowMs;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchPosting(id: number): Promise<CalCareersPosting | null> {
  const response = await scraperFetch(`${process.env.CALCAREERS_PRINT_URL || PRINT_URL}${id}`, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'text/html' },
  }, { noStore: true });
  if (!response.ok) throw new Error(`CalCareers returned ${response.status} ${response.statusText} for ${id}`);
  // Pages are ~420 KB: read under a deadline of their own, as a body can stall past the request's time limit.
  return parseCalCareersPosting(new TextDecoder().decode(await readBodyWithin(response, 90_000)), id);
}

export async function fetchAllCalCareersJobs(): Promise<ScrapedJob[]> {
  const state = await loadState();
  const nowMs = Date.now();
  const delayMs = Number(process.env.CALCAREERS_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS);
  let stopReason: string | null = null;
  let requests = 0;
  let found = 0;
  let errorStreak = 0;

  const read = async (id: number): Promise<CalCareersPosting | null | undefined> => {
    if (stopReason) return undefined;
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      return undefined;
    }
    try {
      const posting = await fetchPosting(id);
      requests += 1;
      errorStreak = 0;
      await sleep(delayMs);
      return posting;
    } catch (error) {
      if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
      else scrapeLog.warn(`[CalCareers] Failed JC-${id}: ${String(error)}`);
      if (++errorStreak >= MAX_ERROR_STREAK) stopReason = 'errors';
      return undefined;
    }
  };
  const record = (id: number, posting: CalCareersPosting) => {
    const previous = state.postings[id];
    state.postings[id] = { ...posting, seenAt: previous?.seenAt ?? posting.seenAt };
    found += 1;
  };

  // 1. New numbers, in batches, until a long run of missing ones.
  const missing = new Set(state.missing);
  let next = state.scannedThrough > 0 ? state.scannedThrough + 1 : Number(process.env.CALCAREERS_START_ID || DEFAULT_START_ID) - FIRST_RUN_BACKFILL;
  let streak = 0;
  let sinceSave = 0;
  while (!stopReason && streak < MISS_STREAK_END) {
    const batch = Array.from({ length: CONCURRENCY }, (_, index) => next + index);
    next += CONCURRENCY;
    const results = await Promise.all(batch.map(read));
    for (const [index, result] of results.entries()) {
      const id = batch[index];
      if (result === undefined) continue;
      if (result) {
        record(id, result);
        missing.delete(id);
        streak = 0;
        state.scannedThrough = Math.max(state.scannedThrough, id);
      } else {
        missing.add(id);
        streak += 1;
      }
    }
    if ((sinceSave += CONCURRENCY) >= SAVE_EVERY) {
      sinceSave = 0;
      state.missing = [...missing].filter((id) => id < state.scannedThrough);
      await saveState(state);
    }
  }

  // 2. Numbers that were missing just below the newest (drafts published since), and until-filled
  // postings not read for two weeks.
  const recheck = [
    ...[...missing].filter((id) => id < state.scannedThrough && id > state.scannedThrough - RECHECK_MISSING_WINDOW),
    ...Object.entries(state.postings)
      .filter(([, posting]) => posting.filing === 'until-filled' && nowMs - posting.checkedAt > RECHECK_UNTIL_FILLED_MS)
      .map(([id]) => Number(id)),
  ];
  for (const id of recheck) {
    const result = await read(id);
    if (result === undefined) continue;
    if (result) {
      record(id, result);
      missing.delete(id);
    } else if (state.postings[id]) {
      delete state.postings[id];
    }
  }

  // 3. Forget closed postings and old missing numbers; return the open ones.
  for (const [id, posting] of Object.entries(state.postings)) if (!isOpen(posting, nowMs)) delete state.postings[id];
  state.missing = [...missing].filter((id) => id < state.scannedThrough && id > state.scannedThrough - RECHECK_MISSING_WINDOW);
  await saveState(state);

  const jobs: NormalizedPortalJob[] = Object.entries(state.postings).map(([id, posting]) => {
    const postedMs = Math.min(posting.seenAt, nowMs - (Math.max(0, state.scannedThrough - Number(id)) / IDS_PER_DAY) * DAY_MS);
    return {
      title: posting.title,
      company: posting.company,
      location: posting.location,
      remote: posting.remote,
      type: posting.type,
      sourceUrl: `${JOB_URL}${id}`,
      posted: new Date(postedMs).toISOString(),
      salaryMin: posting.salaryMin,
      salaryMax: posting.salaryMax,
      salaryCurrency: posting.salaryMin || posting.salaryMax ? 'USD' : undefined,
      salaryPeriod: posting.salaryPeriod,
      description: posting.description,
      tags: ['CalCareers', 'Government', 'California'],
    };
  });
  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[CalCareers] ${jobs.length} open posting(s); read ${found} posting(s) in ${requests} request(s), newest JC-${state.scannedThrough}${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('CalCareers', jobs);
}
