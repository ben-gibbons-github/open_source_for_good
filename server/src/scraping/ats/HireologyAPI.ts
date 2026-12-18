// DISABLED (Hireology): do not scrape this source. Why: Hireology's job pages link its Terms of Use,
// which make them part of its Site and forbid copying, distributing or republishing the Site's content
// without Hireology's written consent (https://www.hireology.com/terms). Only re-enable with the
// source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { schemaOrgMeta, schemaOrgSalary } from '../core/SchemaOrgJobPosting.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// Hireology career sites (careers.hireology.com/{company}): car dealerships, senior living, healthcare
// and other local employers. The site's sitemap index lists one sitemap per company, each naming the
// company's job pages with the date they last changed; a job page carries a schema.org JobPosting
// (title, employer, address, pay, dates, description). The sitemaps keep closed postings, so only
// pages changed in the last HIREOLOGY_MAX_AGE_DAYS are read, and postings past their validThrough
// date are dropped. Pages are cached per lastmod, so later runs only read new or changed postings.
const SITEMAP_INDEX_URL = 'https://careers.hireology.com/sitemap.xml';
const DEFAULT_MAX_AGE_DAYS = 35;
const DEFAULT_CONCURRENCY = 4;
const DEFAULT_REQUEST_DELAY_MS = 200;
const PAGE_DELAY_MS = 150;
const DAY_MS = 24 * 60 * 60 * 1000;

export interface SitemapEntry {
  loc: string;
  lastmod: string;
}

interface PostalAddress {
  addressLocality?: string;
  addressRegion?: string;
  addressCountry?: string | { name?: string };
}

interface JobPosting {
  '@type'?: string;
  title?: string;
  datePosted?: string;
  validThrough?: string;
  description?: string;
  employmentType?: string | string[];
  jobLocationType?: string;
  hiringOrganization?: { name?: string };
  jobLocation?: { address?: PostalAddress } | Array<{ address?: PostalAddress }>;
  baseSalary?: unknown;
}

/** `<loc>`/`<lastmod>` pairs from a sitemap index (`<sitemap>`) or urlset (`<url>`). */
export function parseSitemapEntries(xml: string): SitemapEntry[] {
  return Array.from(xml.matchAll(/<(?:sitemap|url)>\s*<loc>([^<]+)<\/loc>\s*(?:<lastmod>([^<]+)<\/lastmod>)?/g), (match) => ({
    loc: match[1].trim().replace(/&amp;/g, '&'),
    lastmod: (match[2] ?? '').trim(),
  }));
}

function maxAgeDays(): number {
  const days = Number(process.env.HIREOLOGY_MAX_AGE_DAYS);
  return Number.isFinite(days) && days > 0 ? days : DEFAULT_MAX_AGE_DAYS;
}

function isRecent(lastmod: string, nowMs: number): boolean {
  const ms = Date.parse(lastmod);
  return Number.isFinite(ms) && nowMs - ms <= maxAgeDays() * DAY_MS;
}

/** The JobPosting in a page's JSON-LD (a single object, a list, or an @graph). */
export function extractJobPosting(html: string): JobPosting | null {
  for (const match of html.matchAll(/<script[^>]*type="application\/ld\+json"[^>]*>([\s\S]*?)<\/script>/gi)) {
    let data: unknown;
    try {
      data = JSON.parse(match[1]);
    } catch {
      continue;
    }
    const nodes = (Array.isArray(data) ? data : [data]).flatMap((node) =>
      node && typeof node === 'object' && Array.isArray((node as { '@graph'?: unknown[] })['@graph']) ? (node as { '@graph': unknown[] })['@graph'] : [node]);
    const posting = nodes.find((node) => node && typeof node === 'object' && (node as JobPosting)['@type'] === 'JobPosting');
    if (posting) return posting as JobPosting;
  }
  return null;
}

function formatAddress(address: PostalAddress | undefined): string {
  if (!address) return '';
  const country = typeof address.addressCountry === 'object' ? address.addressCountry?.name : address.addressCountry;
  return [address.addressLocality, address.addressRegion, country].map((part) => String(part ?? '').trim()).filter(Boolean).join(', ');
}

function formatEmploymentType(value: string | string[] | undefined): string {
  const raw = String((Array.isArray(value) ? value[0] : value) ?? '').replace(/_/g, '-').toLowerCase();
  if (!raw) return 'Full-time';
  return raw.charAt(0).toUpperCase() + raw.slice(1);
}

/** A job page's posting; null when it has none or is past its validThrough date. */
export function mapHireologyPosting(sourceUrl: string, posting: JobPosting | null, nowMs = Date.now()): NormalizedPortalJob | null {
  const title = String(posting?.title ?? '').trim();
  if (!posting || !title) return null;
  const validThroughMs = Date.parse(String(posting.validThrough ?? ''));
  if (Number.isFinite(validThroughMs) && validThroughMs < nowMs - DAY_MS) return null;
  const locations = (Array.isArray(posting.jobLocation) ? posting.jobLocation : posting.jobLocation ? [posting.jobLocation] : [])
    .map((location) => formatAddress(location.address)).filter(Boolean);
  const isRemote = /telecommute/i.test(String(posting.jobLocationType ?? ''));
  const postedMs = Date.parse(String(posting.datePosted ?? ''));
  return {
    title,
    company: String(posting.hiringOrganization?.name ?? '').trim() || 'Employer not named',
    location: Array.from(new Set(locations)).slice(0, 3).join('; ') || (isRemote ? 'Remote' : 'Unknown'),
    remote: isRemote ? 'Remote' : 'Unknown',
    type: formatEmploymentType(posting.employmentType),
    sourceUrl,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: String(posting.description ?? ''),
    tags: ['Hireology'],
    ...postedSalary(schemaOrgSalary(posting.baseSalary)),
    meta: schemaOrgMeta(posting as Record<string, unknown>),
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** A page keyed to its lastmod: unchanged pages come from the cache, changed ones are read again. */
async function getText(url: string, lastmod: string): Promise<{ text: string; fromCache: boolean }> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'text/html,application/xml' },
  }, { cacheScope: lastmod ? `lastmod-${lastmod}` : cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  return { text: await response.text(), fromCache: Boolean(response.fromCache) };
}

async function fetchCompany(sitemap: SitemapEntry): Promise<NormalizedPortalJob[]> {
  const nowMs = Date.now();
  const pages = parseSitemapEntries((await getText(sitemap.loc, sitemap.lastmod)).text)
    .filter((entry) => /\/\d+\/description$/.test(entry.loc) && isRecent(entry.lastmod, nowMs));
  const jobs: NormalizedPortalJob[] = [];
  for (const page of pages) {
    if (isScrapeDeadlineReached()) break;
    let html: string;
    try {
      const result = await getText(page.loc, page.lastmod);
      html = result.text;
      if (!result.fromCache) await sleep(Number(process.env.HIREOLOGY_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
    } catch (error) {
      // A closed posting's page can be gone before the sitemap drops it.
      if (error instanceof HttpStatusError && [404, 410].includes(error.status)) continue;
      throw error;
    }
    const job = mapHireologyPosting(page.loc, extractJobPosting(html), nowMs);
    if (job) jobs.push(job);
  }
  return jobs;
}

export async function fetchAllHireologyJobs(): Promise<ScrapedJob[]> {
  const nowMs = Date.now();
  const index = parseSitemapEntries((await getText(process.env.HIREOLOGY_SITEMAP_URL || SITEMAP_INDEX_URL, '')).text);
  // Companies whose sitemap changed recently, most recent first (a run cut short covers them first).
  const limit = Number(process.env.HIREOLOGY_MAX_COMPANIES || 0);
  const recent = index.filter((entry) => isRecent(entry.lastmod, nowMs)).sort((a, b) => b.lastmod.localeCompare(a.lastmod));
  const companies = limit > 0 ? recent.slice(0, limit) : recent;
  return scrapeBoards({
    source: 'Hireology',
    boards: companies,
    describeBoard: (entry) => entry.loc.replace(/^.*\/sitemaps\//, ''),
    concurrency: Number(process.env.HIREOLOGY_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.HIREOLOGY_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchCompany,
  });
}
