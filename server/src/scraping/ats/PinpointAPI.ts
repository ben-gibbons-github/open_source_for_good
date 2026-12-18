import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, postedSalary, prettifyCompanySlug, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { salaryFromRange, salaryPeriodFromLabel } from '../core/SalaryText.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// Pinpoint career sites ({slug}.pinpointhq.com), used by UK and US charities, schools and firms. Each
// board publishes its open postings as JSON (/postings.json, allowed by robots.txt) with pay, place,
// type and closing date. Pinpoint's acceptable-use policy governs its customers' use of the service
// (terms/SourceTerms.ts). Boards: `slug|name` lines in data/ats-discovery/pinpoint.txt, or
// PINPOINT_SITES (which then replaces the list).

const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 500;

export interface PinpointSite {
  slug: string;
  name: string;
}

interface PinpointPosting {
  id?: string;
  title?: string;
  url?: string;
  description?: string;
  key_responsibilities?: string;
  skills_knowledge_expertise?: string;
  benefits?: string;
  compensation_minimum?: number | null;
  compensation_maximum?: number | null;
  compensation_currency?: string | null;
  compensation_frequency?: string | null;
  compensation_visible?: boolean;
  deadline_at?: string | null;
  employment_type_text?: string | null;
  workplace_type?: string | null;
  location?: { city?: string | null; name?: string | null; province?: string | null } | null;
  job?: { department?: { name?: string | null } | null } | null;
}

export function parsePinpointSiteLine(line: string): PinpointSite | null {
  const [slug, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return /^[a-z0-9-]+$/i.test(slug ?? '') && slug !== 'app' ? { slug: slug.toLowerCase(), name: name || prettifyCompanySlug(slug) } : null;
}

function getSites(): PinpointSite[] {
  const parse = (lines: string[]) => lines.map(parsePinpointSiteLine).filter((site): site is PinpointSite => site !== null);
  const only = parse(parseCsvEnv(process.env.PINPOINT_SITES));
  const sites = only.length > 0 ? only : parse(readPlatformDiscoveryLines('pinpoint'));
  return Array.from(new Map(sites.map((site) => [site.slug, site])).values());
}

function clean(value: string | null | undefined): string {
  return String(value ?? '').replace(/\s+/g, ' ').trim();
}

function employmentType(text: string): string {
  if (/part/i.test(text)) return 'Part-time';
  if (/contract|temp/i.test(text)) return 'Contract';
  if (/intern/i.test(text)) return 'Internship';
  return 'Full-time';
}

export function mapPinpointPosting(site: PinpointSite, posting: PinpointPosting, nowMs = Date.now()): NormalizedPortalJob | null {
  const title = clean(posting.title);
  const url = String(posting.url ?? '');
  if (!title || !/^https:\/\//.test(url)) return null;
  const deadlineMs = Date.parse(String(posting.deadline_at ?? ''));
  if (Number.isFinite(deadlineMs) && deadlineMs < nowMs) return null;
  const place = [clean(posting.location?.city) || clean(posting.location?.name), clean(posting.location?.province)].filter(Boolean);
  const remote = /remote/i.test(String(posting.workplace_type ?? '')) ? 'Remote' : /hybrid/i.test(String(posting.workplace_type ?? '')) ? 'Hybrid' : 'Unknown';
  const salary = posting.compensation_visible === false ? null
    : salaryFromRange(posting.compensation_minimum ?? undefined, posting.compensation_maximum ?? undefined, posting.compensation_currency ?? undefined, salaryPeriodFromLabel(posting.compensation_frequency ?? ''));
  // The posting's parts, each already HTML: the description, then what it asks for and offers.
  const description = [posting.description, posting.key_responsibilities, posting.skills_knowledge_expertise, posting.benefits]
    .map((part) => String(part ?? '').trim()).filter(Boolean).join('\n');
  return {
    title,
    company: site.name,
    location: [...new Set(place)].join(', ') || (remote === 'Remote' ? 'Remote' : 'Unknown'),
    remote,
    type: employmentType(String(posting.employment_type_text ?? '')),
    sourceUrl: url,
    description,
    tags: ['Pinpoint'],
    ...postedSalary(salary),
    meta: [
      ...metaPairs('department', clean(posting.job?.department?.name)),
      ...metaPairs('closes', Number.isFinite(deadlineMs) ? new Date(deadlineMs).toISOString().slice(0, 10) : ''),
    ],
  };
}

async function fetchSite(site: PinpointSite): Promise<NormalizedPortalJob[]> {
  const url = `https://${site.slug}.pinpointhq.com/postings.json`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/json' },
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const data = await response.json() as { data?: PinpointPosting[] };
  return (data.data ?? []).map((posting) => mapPinpointPosting(site, posting)).filter((job): job is NormalizedPortalJob => job !== null);
}

export async function fetchAllPinpointJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'Pinpoint',
    boards: getSites(),
    describeBoard: (site) => site.slug,
    concurrency: Number(process.env.PINPOINT_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.PINPOINT_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchSite,
  });
}
