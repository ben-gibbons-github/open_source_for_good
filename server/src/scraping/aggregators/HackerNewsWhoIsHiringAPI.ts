// DISABLED (HackerNewsWhoIsHiring): do not scrape this source. Why: Y Combinator's terms cover Hacker
// News (all ycombinator.com subdomains) and forbid scraping, copying or distributing its content
// except as expressly authorized; its API gives access, not a licence to republish
// (https://www.ycombinator.com/legal). Only re-enable with the source's written permission, or if its
// terms change. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { fetchJson, normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// Monthly "Ask HN: Who is hiring?" threads, via the public HN Algolia API.
// Posts follow a loose "Company | Role | Location | ..." header convention.
const THREAD_SEARCH_URL = 'https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=12';
const ITEM_URL = 'https://hn.algolia.com/api/v1/items/';
const DEFAULT_THREAD_COUNT = 1;

const ROLE_PATTERN = /\b(engineer|engineering|developer|swe|sre|devops|designer|design|manager|scientist|analyst|lead|head of|director|architect|researcher|founding|intern|recruiter|marketing|sales|product|data|ml|ai|writer|specialist|consultant|operations|support|account executive|cto|vp|full[- ]?stack|frontend|front-end|backend|back-end|mobile|ios|android)\b/i;
const LOCATION_PATTERN = /\b(remote|on-?site|onsite|hybrid|in[- ]office|usa|us only|europe|emea|worldwide|anywhere)\b|,\s*[A-Z]{2}\b|\b(san francisco|sf|bay area|new york|nyc|london|berlin|paris|amsterdam|toronto|seattle|boston|austin|los angeles|chicago|denver|singapore|tokyo|sydney|munich|zurich|dublin|stockholm|barcelona|lisbon|bangalore|tel aviv)\b/i;
const EMPLOYMENT_PATTERN = /\b(full[- ]?time|part[- ]?time|contract(or)?|freelance|internship|intern)\b/i;
const SALARY_PATTERN = /[$€£]\s?\d|\d+\s?k\b/i;
const URL_ONLY_PATTERN = /^(https?:\/\/|www\.)\S+$/i;

interface HnThreadHit {
  objectID: string;
  title?: string;
  created_at?: string;
}

interface HnItem {
  id: number;
  created_at?: string;
  author?: string | null;
  text?: string | null;
  children?: HnItem[];
}

export interface ParsedHiringPost {
  company: string;
  title: string;
  location: string;
  type: string;
  salary: string;
  remote: boolean;
}

/** Splits a post's first line on "|" and classifies the segments. Returns null for free-form posts. */
export function parseHiringPostHeader(text: string): ParsedHiringPost | null {
  const firstLine = sanitizeJobDescription(String(text ?? '').split(/<p>|\n/i)[0] ?? '');
  const segments = firstLine.split(/\s+\|\s+|\s*\|\s*/).map((segment) => segment.trim()).filter(Boolean);
  if (segments.length < 2) {
    return null;
  }

  const [company, ...rest] = segments;
  const unused = rest.filter((segment) => !URL_ONLY_PATTERN.test(segment));
  const take = (predicate: (segment: string) => boolean): string => {
    const index = unused.findIndex(predicate);
    return index === -1 ? '' : unused.splice(index, 1)[0];
  };

  const title = take((segment) => ROLE_PATTERN.test(segment) && !SALARY_PATTERN.test(segment));
  const location = take((segment) => LOCATION_PATTERN.test(segment));
  const type = take((segment) => EMPLOYMENT_PATTERN.test(segment));
  const salary = take((segment) => SALARY_PATTERN.test(segment));
  const fallbackTitle = title || unused.find((segment) => segment.length <= 80) || '';

  if (!company || company.length > 80 || !fallbackTitle) {
    return null;
  }

  return {
    company,
    title: fallbackTitle,
    location: location || 'Unknown',
    type: type || 'Full-time',
    salary,
    remote: /\bremote\b/i.test(firstLine),
  };
}

async function findLatestHiringThreads(count: number): Promise<HnThreadHit[]> {
  const payload = await fetchJson(THREAD_SEARCH_URL) as { hits?: HnThreadHit[] };
  return (payload.hits ?? [])
    .filter((hit) => /^Ask HN: Who is hiring\?/i.test(String(hit.title ?? '')))
    .slice(0, count);
}

export async function fetchAllHackerNewsWhoIsHiringJobs(): Promise<ScrapedJob[]> {
  const threadCount = Math.max(1, Number(process.env.HN_WHOISHIRING_THREADS || DEFAULT_THREAD_COUNT));
  const threads = await findLatestHiringThreads(threadCount);
  const jobs: NormalizedPortalJob[] = [];
  let skippedFreeForm = 0;

  for (const thread of threads) {
    const item = await fetchJson(`${ITEM_URL}${encodeURIComponent(thread.objectID)}`) as HnItem;
    for (const post of item.children ?? []) {
      // Deleted posts come back without author or text.
      if (!post.author || !post.text) continue;
      const header = parseHiringPostHeader(post.text);
      if (!header) {
        skippedFreeForm += 1;
        continue;
      }
      jobs.push({
        title: header.title,
        company: header.company,
        location: header.location,
        remote: header.remote ? 'Remote' : 'Unknown',
        type: header.type,
        sourceUrl: `https://news.ycombinator.com/item?id=${post.id}`,
        posted: post.created_at,
        description: sanitizeJobDescription(post.text.replace(/<p>/gi, '\n\n')),
        tags: ['HackerNews', 'Who is hiring', header.salary].filter(Boolean),
      });
    }
  }

  scrapeLog.info(`[HackerNewsWhoIsHiring] Parsed ${jobs.length} post(s) from ${threads.length} thread(s); skipped ${skippedFreeForm} free-form post(s).`);
  return normalizeJobsWithCoordinates('HackerNewsWhoIsHiring', jobs);
}
