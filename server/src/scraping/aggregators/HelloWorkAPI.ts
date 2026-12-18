// DISABLED (HelloWork): do not scrape this source. Why: Hello Work allows reposting only if the site
// shows its operator's business name, address and phone number and names the operator on the pages
// that list its jobs; the site owner chose not to publish those
// (https://www.hellowork.mhlw.go.jp/info/sitepolicy.html). Only re-enable once those conditions are
// met (see SourceTerms.ts for all of them). It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { readScrapeCursor, writeScrapeCursor } from '../core/ScrapeCursorStore.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { UNNAMED_EMPLOYER } from '../core/UnnamedEmployer.js';

// Hello Work (ハローワーク) is Japan's public employment service: ~1.1 million openings in
// September 2026, nearly all of them care, food, retail, factory, driving and office work. Its search
// is a form with a server session: a run searches each prefecture (three at a time), then reads
// its result pages, 50 postings each, jumping straight to a page by number. Result cards carry the
// title, employer, workplace, pay, hours, dates and the start of the description; a card links to
// the posting's public page. The pages (~250 KB) skip the HTTP cache; instead the last page read
// for each prefecture is remembered for the day, so a run cut short picks up where it stopped.
const BASE_URL = 'https://www.hellowork.mhlw.go.jp/kensaku/';
const SEARCH_PATH = 'GECA110010.do';
const PAGE_SIZE = 50;
const CONCURRENCY = 3;
const REQUEST_DELAY_MS = 400;
const MAX_ERRORS_PER_PREFECTURE = 5;
const PREFECTURES = Array.from({ length: 47 }, (_, index) => String(index + 1).padStart(2, '0'));
const DAY_MS = 24 * 60 * 60 * 1000;
const LABELS = new Set(['職種', '職種解説', '仕事の内容', '事業所名', '就業場所', '賃金', '就業時間', '休日', '求人番号', '公開範囲', '二次元', 'バーコード']);

function baseUrl(): string {
  return process.env.HELLOWORK_BASE_URL || BASE_URL;
}

function unescapeHtml(text: string): string {
  return text
    .replace(/&#(\d+);/g, (_match, code: string) => String.fromCodePoint(Number(code)))
    .replace(/&#x([0-9a-f]+);/gi, (_match, code: string) => String.fromCodePoint(parseInt(code, 16)))
    .replace(/&nbsp;/g, ' ')
    .replace(/&quot;/g, '"')
    .replace(/&#39;|&apos;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&');
}

/** The form's fields as a browser would submit them (no buttons; checked boxes only). */
export function formFields(html: string): Array<[string, string]> {
  const start = html.indexOf('<form name="form_1"');
  const form = start >= 0 ? html.slice(start, html.indexOf('</form>', start)) : '';
  const fields: Array<[string, string]> = [];
  for (const match of form.matchAll(/<input([^>]*)>/g)) {
    const attributes = match[1];
    const name = attributes.match(/name="([^"]+)"/)?.[1];
    if (!name) continue;
    const type = attributes.match(/type="([^"]+)"/)?.[1] ?? 'text';
    if (['button', 'submit', 'image'].includes(type)) continue;
    if (['checkbox', 'radio'].includes(type) && !/\bchecked\b/.test(attributes)) continue;
    fields.push([name, unescapeHtml(attributes.match(/value="([^"]*)"/)?.[1] ?? '')]);
  }
  for (const match of form.matchAll(/<select[^>]*name="([^"]+)"[^>]*>([\s\S]*?)<\/select>/g)) {
    const option = match[2].match(/<option[^>]*selected[^>]*value="([^"]*)"/) ?? match[2].match(/<option[^>]*value="([^"]*)"/);
    fields.push([match[1], option?.[1] ?? '']);
  }
  return fields;
}

export function parseHelloWorkTotal(html: string): number {
  return Number(unescapeHtml(html.replace(/<[^>]+>/g, ' ')).match(/検索結果\s*([\d,]+)\s*件/)?.[1]?.replace(/,/g, '') ?? 0);
}

function parseYen(text: string): number | undefined {
  const value = Number(text.replace(/[,，]/g, ''));
  return Number.isFinite(value) && value > 0 ? value : undefined;
}

/** Result cards: each starts at its 受付年月日 (date received). */
export function parseHelloWorkCards(html: string): NormalizedPortalJob[] {
  const jobs: NormalizedPortalJob[] = [];
  for (const card of html.split('受付年月日').slice(1)) {
    const link = card.match(/href="\.\/(GECA110010\.do\?[^"]*action=dispDetailBtn[^"]*)"/)?.[1];
    const segments = unescapeHtml(card.replace(/<[^>]+>/g, '|')).split('|').map((part) => part.replace(/\s+/g, ' ').trim()).filter(Boolean);
    const after = (label: string): string[] => {
      const index = segments.indexOf(label);
      if (index < 0) return [];
      const values: string[] = [];
      for (let next = index + 1; next < segments.length && !LABELS.has(segments[next]); next += 1) values.push(segments[next]);
      return values;
    };
    const title = after('職種')[0];
    if (!link || !title) continue;
    const company = after('事業所名')[0];
    const place = after('就業場所')[0];
    const [, year, month, day] = segments[0]?.match(/(\d{4})年(\d{1,2})月(\d{1,2})日/) ?? [];
    const wage = after('賃金').find((part) => /円/.test(part)) ?? '';
    const [low, high] = [...wage.matchAll(/([\d,，]+)円/g)].map((match) => parseYen(match[1]));
    const top = high ?? low;
    const hours = after('就業時間');
    const holidays = after('休日');
    const jobNumber = after('求人番号')[0] ?? '';
    const partTime = segments.includes('パート');
    jobs.push({
      title,
      company: company && !/非公開/.test(company) ? company : UNNAMED_EMPLOYER,
      location: place ? `${place}, Japan` : 'Japan',
      remote: 'Unknown',
      type: partTime ? 'Part-time' : 'Full-time',
      sourceUrl: `${baseUrl()}${unescapeHtml(link)}`,
      posted: year ? `${year}-${month.padStart(2, '0')}-${day.padStart(2, '0')}` : undefined,
      salaryMin: low,
      salaryMax: high ?? low,
      salaryCurrency: low ? 'JPY' : undefined,
      salaryPeriod: top === undefined ? undefined : top < 10_000 ? 'hour' : top < 1_500_000 ? 'month' : 'year',
      description: [
        ...after('仕事の内容'),
        wage ? `賃金: ${wage}` : '',
        hours.length > 0 ? `就業時間: ${hours.join(' ')}` : '',
        holidays.length > 0 ? `休日: ${holidays.join(' ')}` : '',
      ].filter(Boolean).join(' '),
      tags: ['HelloWork', 'JP', ...(segments.includes('有期雇用') ? ['有期雇用'] : []), ...(jobNumber ? [jobNumber] : [])],
    });
  }
  return jobs;
}

/** One browser-like session: cookies kept between the search and its result pages. */
class HelloWorkSession {
  private readonly cookies = new Map<string, string>();

  async request(path: string, body?: URLSearchParams): Promise<string> {
    const response = await scraperFetch(`${baseUrl()}${path}`, {
      method: body ? 'POST' : 'GET',
      signal: AbortSignal.timeout(90_000),
      headers: {
        Accept: 'text/html',
        ...(body ? { 'Content-Type': 'application/x-www-form-urlencoded', Referer: `${baseUrl()}${SEARCH_PATH}` } : {}),
        ...(this.cookies.size > 0 ? { Cookie: [...this.cookies].map(([name, value]) => `${name}=${value}`).join('; ') } : {}),
      },
      body: body?.toString(),
    }, { noStore: true });
    for (const header of response.headers.getSetCookie?.() ?? []) {
      const [pair] = header.split(';');
      const index = pair.indexOf('=');
      if (index > 0) this.cookies.set(pair.slice(0, index).trim(), pair.slice(index + 1).trim());
    }
    if (!response.ok) throw new Error(`Hello Work returned ${response.status} ${response.statusText}`);
    return response.text();
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function fetchAllHelloWorkJobs(): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  const today = Math.floor(Date.now() / DAY_MS);
  const delayMs = Number(process.env.HELLOWORK_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS);
  const prefectures = (process.env.HELLOWORK_PREFECTURES ?? '').split(',').map((code) => code.trim()).filter(Boolean);
  const queue = prefectures.length > 0 ? prefectures : [...PREFECTURES];
  let stopReason: string | null = null;
  let requests = 0;

  const keep = async (jobs: NormalizedPortalJob[], code: string, page: number) => {
    const fresh = jobs.filter((job) => !byUrl.has(job.sourceUrl));
    for (const job of jobs) byUrl.set(job.sourceUrl, job);
    recordPageJobCount({ sourceName: 'HelloWork', query: `prefecture=${code}`, page, jobsFound: jobs.length, sourceUrls: jobs.map((job) => job.sourceUrl) });
    await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('HelloWork', fresh));
  };

  const crawlPrefecture = async (code: string): Promise<void> => {
    const cursorName = `hellowork-${code}`;
    const cursor = await readScrapeCursor(cursorName);
    // The cursor is day * 100000 + the last page read that day.
    let lastPage = Math.floor(cursor / 100_000) === today ? cursor % 100_000 : 0;
    const session = new HelloWorkSession();
    const start = await session.request(`${SEARCH_PATH}?action=initDisp&screenId=GECA110010`);
    const search = new URLSearchParams(formFields(start));
    search.set('searchBtn', ' 検索する');
    search.set('todohukenHidden', code);
    search.set('fwListNaviDisp', String(PAGE_SIZE));
    let html = await session.request(SEARCH_PATH, search);
    requests += 2;
    const pages = Math.ceil(parseHelloWorkTotal(html) / PAGE_SIZE);
    if (lastPage === 0) {
      await keep(parseHelloWorkCards(html), code, 1);
      lastPage = 1;
      await writeScrapeCursor(cursorName, today * 100_000 + lastPage);
    }
    let errors = 0;
    while (!stopReason && lastPage < pages) {
      if (isScrapeDeadlineReached()) {
        stopReason = 'deadline';
        return;
      }
      await sleep(delayMs);
      // Page N is "next" from page N-1: the form keeps the search, the number picks the page.
      const next = new URLSearchParams(formFields(html).filter(([name]) => name !== 'fwListNowPage'));
      next.set('fwListNowPage', String(lastPage));
      next.set('fwListNaviDisp', String(PAGE_SIZE));
      next.set('fwListNaviBtnNext', '次へ＞');
      try {
        html = await session.request(SEARCH_PATH, next);
        requests += 1;
      } catch (error) {
        if (isRateLimitedScrapeError(error)) {
          stopReason = 'rate-limited';
          return;
        }
        if (++errors >= MAX_ERRORS_PER_PREFECTURE) {
          scrapeLog.warn(`[HelloWork] Giving up on prefecture ${code} at page ${lastPage + 1}: ${String(error)}`);
          return;
        }
        continue;
      }
      const jobs = parseHelloWorkCards(html);
      if (jobs.length === 0) break;
      lastPage += 1;
      await keep(jobs, code, lastPage);
      await writeScrapeCursor(cursorName, today * 100_000 + lastPage);
    }
  };

  let next = 0;
  await Promise.all(Array.from({ length: CONCURRENCY }, async () => {
    while (!stopReason && next < queue.length) {
      const code = queue[next++];
      try {
        await crawlPrefecture(code);
      } catch (error) {
        if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
        else scrapeLog.warn(`[HelloWork] Prefecture ${code} failed: ${String(error)}`);
      }
    }
  }));

  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[HelloWork] ${byUrl.size} job(s) from ${queue.length} prefecture(s), ${requests} request(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('HelloWork', Array.from(byUrl.values()));
}
