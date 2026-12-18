// DISABLED (ACCCareerCenter): do not scrape this source. Why: the ACC career center is a job board
// that doesn't offer its listings for reuse; needs its written permission. Only re-enable with the
// board's written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since
// 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { collectPaginatedHtmlJobs, stripHtmlTags } from '../core/PaginatedHtmlScrapeUtils.js';
import { deriveDescriptionFromContext } from '../core/ScrapeDescriptionUtils.js';
import { scrapeLog } from '../core/ScrapeLog.js';

const ACC_CAREER_CENTER_BASE_URL = 'https://careers.acc.org/jobs/';
const MAX_ACC_PAGES = 500;

function pageUrl(page: number): string {
  const url = new URL(ACC_CAREER_CENTER_BASE_URL);
  if (page > 1) {
    url.searchParams.set('page', String(page));
  }
  return url.toString();
}

function titleFromPath(path: string): string {
  const slug = path.split('/').filter(Boolean).pop() || '';
  return slug
    .split('-')
    .filter(Boolean)
    .slice(0, 16)
    .join(' ')
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .trim();
}

function parseAccJobs(html: string): NormalizedPortalJob[] {
  const jobs: NormalizedPortalJob[] = [];
  const decodedHtml = html.replace(/\\\//g, '/');
  const jobsPattern = /<a[^>]+href="((?:https:\/\/careers\.acc\.org)?\/jobs\/\d+\/[^"]+)"[^>]*>([\s\S]*?)<\/a>/gi;
  const jobPattern = /<a[^>]+href="((?:https:\/\/careers\.acc\.org)?\/job\/[^"]+\/\d+\/?(?:\?[^"\s]*)?)"[^>]*>([\s\S]*?)<\/a>/gi;

  for (const pattern of [jobsPattern, jobPattern]) {
    for (const match of decodedHtml.matchAll(pattern)) {
      const rawUrl = (match[1] || '').trim();
      const sourceUrl = rawUrl.startsWith('http') ? rawUrl : `https://careers.acc.org${rawUrl}`;
      const anchorText = stripHtmlTags(match[2] || '');
      const title = anchorText || titleFromPath(rawUrl);

      if (!sourceUrl || !title) {
        continue;
      }

      if (/browse jobs|view all jobs|job alerts|saved jobs|sign in/i.test(title)) {
        continue;
      }

      const from = match.index ?? 0;
      const context = decodedHtml.slice(Math.max(0, from - 350), from + 1600);
      const description = deriveDescriptionFromContext(context, title);

      jobs.push({
        title,
        company: 'ACC Employer',
        location: 'Unknown',
        remote: /\bremote\b|\bhybrid\b|work from home/i.test(context) ? 'Remote' : 'Unknown',
        type: 'Unknown',
        sourceUrl,
        description,
        tags: ['Medical', 'Cardiology', 'Healthcare'],
      });
    }
  }

  return jobs;
}

export async function fetchAllAccCareerCenterJobs(): Promise<ScrapedJob[]> {
  try {
    const normalized = await collectPaginatedHtmlJobs({
      sourceName: 'ACCCareerCenter',
      maxPages: MAX_ACC_PAGES,
      pageUrl,
      parseJobs: (html) => parseAccJobs(html),
      hasNextPage: (html, page) => new RegExp(`(?:\\?|&)page=${page + 1}(?:["'&]|$)`, 'i').test(html.replace(/\\\//g, '/')),
    });

    return normalizeJobsWithCoordinates('ACCCareerCenter', normalized);
  } catch (error) {
    scrapeLog.warn('[ACCCareerCenterAPI] Failed to fetch jobs:', String(error));
    return [];
  }
}
