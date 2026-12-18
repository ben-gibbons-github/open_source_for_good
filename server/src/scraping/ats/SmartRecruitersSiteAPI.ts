// DISABLED (SmartRecruiters): do not scrape this source. Why: SmartRecruiters' Candidate Terms of Use
// forbid using "automatic means to access content or data from other users", and its postings API
// admits only LinkedIn's bot (robots.txt), so it controls who takes job postings by machine; reading
// the same postings from career pages would sidestep that
// (https://www.smartrecruiters.com/legal/terms-of-use/). Only re-enable with SmartRecruiters' written
// permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, prettifyCompanySlug, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { buildScrapedJobKey } from '../core/JobKey.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { getScrapeHttpCacheSettings, isScrapeDeadlineReached, scrapedJobCount } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { readComponentJobKeys, touchScrapedJobKeys } from '../db/ScrapedJobsDb.js';
import { DEFAULT_SR_COMPANIES } from './SmartRecruitersAPI.js';

// SmartRecruiters career sites (careers.smartrecruiters.com/{company}): the public pages list 49
// postings a page (?search=&page=N) with title, place and job type. (The JSON API on
// api.smartrecruiters.com is closed to crawlers by its robots.txt.) Postings already stored keep
// their fuller API-era record and are only marked as seen; new ones are saved from the page. Pages
// skip the HTTP cache (~120 KB each, and they change daily).
const SITE_URL = 'https://careers.smartrecruiters.com/';
const JOB_URL = 'https://jobs.smartrecruiters.com/';
const COMPONENT = 'SmartRecruiters';
const MAX_PAGES = 600;
const DEFAULT_MAX_COMPANIES = 5_000;
const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 300;
const PAGE_DELAY_MS = 300;
const TOUCH_BATCH = 2_000;

export interface SmartRecruitersCard {
  id: string;
  title: string;
  location: string;
  type: string;
  /** "hybrid" or "remote" when the card says so. */
  workplace?: string;
}

function text(html: string | undefined): string {
  return String(html ?? '').replace(/<[^>]+>/g, ' ')
    .replace(/&#(\d+);/g, (_, code: string) => String.fromCodePoint(Number(code)))
    .replace(/&amp;/g, '&').replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim();
}

/** The company's name ("Careers at Domino's") and the postings on one page. */
export function parseSmartRecruitersPage(company: string, html: string): { name: string; cards: SmartRecruitersCard[] } {
  const name = text(html.match(/<title[^>]*>([\s\S]*?)<\/title>/i)?.[1]).replace(/^Careers at\s+/i, '').trim();
  const escaped = company.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  // Some sites group postings under a place heading instead of naming it on each card.
  const groups = Array.from(html.matchAll(/<h3 class="opening-title[^"]*"[^>]*>([\s\S]*?)<\/h3>/gi), (match) => ({ index: match.index ?? 0, place: text(match[1]) }));
  const cards: SmartRecruitersCard[] = [];
  const seen = new Set<string>();
  for (const match of html.matchAll(new RegExp(`<a href="${JOB_URL.replace(/[./]/g, '\\$&')}${escaped}/(\\d+)[^"]*"[^>]*>([\\s\\S]*?)</a>`, 'gi'))) {
    if (seen.has(match[1])) continue;
    seen.add(match[1]);
    const title = text(match[2].match(/<h4[^>]*>([\s\S]*?)<\/h4>/i)?.[1]);
    const details = Array.from(match[2].matchAll(/<li class="job-desc">([\s\S]*?)<\/li>/gi), (detail) => text(detail[1]));
    const grouped = details.length === 0;
    const group = groups.filter((heading) => heading.index < (match.index ?? 0)).at(-1)?.place ?? '';
    const type = grouped ? text(match[2].match(/<p class="details-desc[^"]*">\s*<span[^>]*>([\s\S]*?)<\/span>/i)?.[1]) : details[1] ?? '';
    const workplace = /hybrid mode/i.test(match[2]) ? 'hybrid' : /remote/i.test(match[2].match(/<spl-tooltip content="([^"]*)"/i)?.[1] ?? '') ? 'remote' : undefined;
    if (title) cards.push({ id: match[1], title, location: grouped ? group : details[0] ?? '', type, ...(workplace ? { workplace } : {}) });
  }
  return { name, cards };
}

export function smartRecruitersJobUrl(company: string, id: string): string {
  // The form stored postings were saved under, so known ones keep their keys.
  return `${JOB_URL}${encodeURIComponent(company)}/${encodeURIComponent(id)}`;
}

export function mapSmartRecruitersCard(company: string, name: string, card: SmartRecruitersCard): NormalizedPortalJob {
  const context = `${card.title} ${card.location}`;
  return {
    title: card.title,
    company: name || prettifyCompanySlug(company),
    location: card.location || 'Unknown',
    remote: card.workplace === 'remote' || /\bremote\b/i.test(context) ? 'Remote' : card.workplace === 'hybrid' || /hybrid/i.test(context) ? 'Hybrid' : 'Unknown',
    type: /part/i.test(card.type) ? 'Part-time' : /intern/i.test(card.type) ? 'Internship' : /contract|temporary/i.test(card.type) ? 'Contract' : 'Full-time',
    sourceUrl: smartRecruitersJobUrl(company, card.id),
    description: '',
    tags: ['SmartRecruiters'],
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchPage(company: string, page: number): Promise<string> {
  const url = `${SITE_URL}${encodeURIComponent(company)}?search=&page=${page}`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'text/html' },
  }, { noStore: true });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  return response.text();
}

export async function fetchAllSmartRecruitersSiteJobs(): Promise<ScrapedJob[]> {
  const componentName = getScrapeHttpCacheSettings()?.componentName ?? COMPONENT;
  const known = new Set(readComponentJobKeys(componentName));
  const envCompanies = parseCsvEnv(process.env.SR_COMPANIES);
  const companies = Array.from(new Set([
    ...(envCompanies.length > 0 ? envCompanies : DEFAULT_SR_COMPANIES),
    ...(envCompanies.length > 0 ? [] : getDiscoveredCompanySlugs('smartrecruiters')),
  ])).slice(0, Number(process.env.SR_MAX_COMPANIES) || DEFAULT_MAX_COMPANIES);
  let touched = 0;

  const fetchCompany = async (company: string): Promise<NormalizedPortalJob[]> => {
    const jobs: NormalizedPortalJob[] = [];
    const stillListed: string[] = [];
    const seen = new Set<string>();
    let name = '';
    for (let page = 0; page < MAX_PAGES && !(page > 0 && isScrapeDeadlineReached()); page += 1) {
      const parsed = parseSmartRecruitersPage(company, await fetchPage(company, page));
      name ||= parsed.name;
      const fresh = parsed.cards.filter((card) => !seen.has(card.id));
      if (fresh.length === 0) break;
      for (const card of fresh) {
        seen.add(card.id);
        const job = mapSmartRecruitersCard(company, name, card);
        const key = buildScrapedJobKey({ source: COMPONENT, source_url: job.sourceUrl } as ScrapedJob);
        if (known.has(key)) stillListed.push(key);
        else jobs.push(job);
      }
      await sleep(Number(process.env.SR_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
    }
    // Stored postings still listed: keep their fuller record, just note they're still open.
    for (let start = 0; start < stillListed.length; start += TOUCH_BATCH) {
      touched += touchScrapedJobKeys(componentName, stillListed.slice(start, start + TOUCH_BATCH));
    }
    return jobs;
  };

  const jobs = await scrapeBoards({
    source: COMPONENT,
    boards: companies,
    concurrency: Number(process.env.SR_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.SR_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchCompany,
  });
  scrapeLog.info(`[SmartRecruiters] ${scrapedJobCount(jobs)} new posting(s); ${touched} stored posting(s) still listed.`);
  return jobs;
}
