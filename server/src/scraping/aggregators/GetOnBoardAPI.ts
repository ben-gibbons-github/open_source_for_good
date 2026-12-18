import type { ScrapedJob } from '../core/ScrapedJob.js';
import { normalizeJobsWithCoordinates, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { salaryFromRange } from '../core/SalaryText.js';
import { scraperFetch } from "../core/httpCache/ScraperHttpCache.js";
import { scrapeLog } from '../core/ScrapeLog.js';

// Get on Board's public API (its terms invite displaying its jobs on other sites). Its /jobs list answers 401 without a
// key since 2026; the public API lists jobs per category (JSON:API, the company expanded), so every category is read.
const GET_ON_BOARD_API = 'https://www.getonbrd.com/api/v0';
const MAX_GET_ON_BOARD_PAGES = 20;
const GET_ON_BOARD_PAGE_SIZE = 100;

/** A job as the public API's category lists give it (JSON:API, `expand=["company"]`). */
export interface GetOnBoardApiJob {
  id?: string;
  links?: { public_url?: string };
  attributes?: {
    title?: string;
    description_headline?: string; description?: string;
    functions_headline?: string; functions?: string;
    benefits_headline?: string; benefits?: string;
    remote?: boolean;
    remote_modality?: string;
    countries?: string[];
    published_at?: number;
    min_salary?: number | null;
    max_salary?: number | null;
    category_name?: string;
    company?: { data?: { attributes?: { name?: string } } };
  };
}

function stripHtml(value: string): string {
  return String(value || '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

/** A job from the public API's category lists; pay is stated in US dollars a month. */
export function mapGetOnBoardApiJob(job: GetOnBoardApiJob): NormalizedPortalJob | null {
  const attributes = job.attributes ?? {};
  const title = String(attributes.title ?? '').trim();
  const sourceUrl = String(job.links?.public_url ?? '').trim();
  if (!title || !sourceUrl) return null;
  const company = String(attributes.company?.data?.attributes?.name ?? '').trim() || 'Unknown Company';
  const countries = (Array.isArray(attributes.countries) ? attributes.countries : []).map((country) => String(country).trim()).filter(Boolean);
  const location = countries.join('; ') || 'Remote';
  const description = stripHtml([attributes.description_headline, attributes.description, attributes.functions_headline, attributes.functions,
    attributes.benefits_headline, attributes.benefits].filter(Boolean).join(' '));
  const published = Number(attributes.published_at);
  const pay = salaryFromRange(attributes.min_salary, attributes.max_salary, 'USD', 'month');
  return {
    title,
    company,
    location,
    remote: attributes.remote === true || countries.includes('Remote') ? 'Remote' : 'Unknown',
    type: 'Full-time',
    sourceUrl,
    posted: Number.isFinite(published) && published > 0 ? new Date(published * 1000).toISOString() : undefined,
    description,
    tags: [attributes.category_name, 'GetOnBoard'].filter((tag): tag is string => Boolean(tag)),
    ...postedSalary(pay),
  };
}

async function getJson(url: string): Promise<unknown> {
  const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(30_000), headers: { Accept: 'application/json' } });
  if (!response.ok) throw new Error(`Fetch failed: ${response.status} ${response.statusText} (${url})`);
  return response.json();
}

export async function fetchAllGetOnBoardJobs(): Promise<ScrapedJob[]> {
  try {
    const normalized: NormalizedPortalJob[] = [];
    const categories = ((await getJson(`${GET_ON_BOARD_API}/categories`)) as { data?: Array<{ id?: string }> }).data ?? [];
    for (const category of categories) {
      if (!category.id) continue;
      for (let page = 1; page <= MAX_GET_ON_BOARD_PAGES; page += 1) {
        const payload = (await getJson(`${GET_ON_BOARD_API}/categories/${encodeURIComponent(category.id)}/jobs?per_page=${GET_ON_BOARD_PAGE_SIZE}`
          + `&page=${page}&expand=${encodeURIComponent('["company"]')}`)) as { data?: GetOnBoardApiJob[]; meta?: { total_pages?: number } };
        const jobs = payload.data ?? [];
        for (const job of jobs) {
          const mapped = mapGetOnBoardApiJob(job);
          if (mapped) normalized.push(mapped);
        }
        if (jobs.length === 0 || page >= Number(payload.meta?.total_pages ?? 0)) break;
      }
    }

    const dedup = new Map<string, NormalizedPortalJob>();
    for (const row of normalized) {
      dedup.set(row.sourceUrl, row);
    }

    return normalizeJobsWithCoordinates('GetOnBoard', Array.from(dedup.values()));
  } catch (error) {
    scrapeLog.warn('[GetOnBoardAPI] Failed to fetch jobs:', String(error));
    return [];
  }
}
