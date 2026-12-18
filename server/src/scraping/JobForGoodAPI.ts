// DISABLED (JobForGood): do not scrape this source. Why: reads idealist.org, whose terms forbid bots
// and scraping or republishing its listings (https://www.idealist.org/en/terms-of-service). Only
// re-enable with the source's written permission, or if its terms change. It is blocked in
// BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from './ScrapedJob.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from './PortalIngestionUtils.js';
import { collectPaginatedHtmlJobs, stripHtmlTags } from './PaginatedHtmlScrapeUtils.js';

const IDEALIST_JOBS_URL = 'https://www.idealist.org/en/jobs';
const MAX_IDEALIST_PAGES = 250;

function pageUrl(page: number): string {
  const url = new URL(IDEALIST_JOBS_URL);
  if (page > 1) {
    url.searchParams.set('page', String(page));
  }
  return url.toString();
}

function parseIdealistJobs(html: string): NormalizedPortalJob[] {
  const jobs: NormalizedPortalJob[] = [];
  const linkPattern =
    /<a[^>]+href="((?:https:\/\/www\.idealist\.org)?\/en\/(?:nonprofit-job|business-job|job)\/[^"\s]+)"[^>]*>([\s\S]*?)<\/a>/gi;

  for (const match of html.matchAll(linkPattern)) {
    const rawUrl = (match[1] || '').trim();
    const sourceUrl = rawUrl.startsWith('http') ? rawUrl : `https://www.idealist.org${rawUrl}`;
    const title = stripHtmlTags(match[2] || '');

    if (!sourceUrl || !title) {
      continue;
    }

    if (/post a job|take salary survey|salary explorer|next page|previous page/i.test(title)) {
      continue;
    }

    const from = match.index ?? 0;
    const context = html.slice(from, from + 500);
    const locationMatch = context.match(/(?:On-site|Hybrid|Remote)\s+([^<\n\r]{2,80})/i);
    const location = locationMatch?.[1]?.trim() || 'Unknown';

    jobs.push({
      title,
      company: 'Idealist',
      location,
      remote: /remote/i.test(context) ? 'Remote' : 'Unknown',
      type: 'Unknown',
      sourceUrl,
      description: '',
      tags: ['JobForGood', 'Social Impact', 'Idealist'],
    });
  }

  return jobs;
}

export async function fetchAllJobForGoodJobs(): Promise<ScrapedJob[]> {
  try {
    const normalized = await collectPaginatedHtmlJobs({
      sourceName: 'JobForGood',
      maxPages: MAX_IDEALIST_PAGES,
      pageUrl,
      parseJobs: (html) => parseIdealistJobs(html),
      hasNextPage: (html, page) =>
        new RegExp(`/en/jobs\\?page=${page + 1}(?:[^0-9]|$)`, 'i').test(html) || /next page/i.test(html),
    });

    return normalizeJobsWithCoordinates('JobForGood', normalized);
  } catch (error) {
    console.warn('[JobForGoodAPI] Failed to fetch jobs:', String(error));
    return [];
  }
}
