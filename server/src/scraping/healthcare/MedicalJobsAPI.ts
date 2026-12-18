// DISABLED (MedicalJobs): do not scrape this source. Why: Indeed is a job board that doesn't offer its
// listings for reuse; needs its written permission. Only re-enable with the board's written
// permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scraperFetch } from "../core/httpCache/ScraperHttpCache.js";
import { scrapeLog } from '../core/ScrapeLog.js';

const MEDICAL_JOBS_RSS_URLS = [
  'https://www.indeed.com/rss?q=medical+assistant&l=United+States',
  'https://www.indeed.com/rss?q=registered+nurse&l=United+States',
  'https://www.indeed.com/rss?q=phlebotomist&l=United+States',
  'https://www.indeed.com/rss?q=medical+records&l=United+States',
];

function decodeXmlEntities(value: string): string {
  return value
    .replace(/&amp;/g, '&')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>');
}

function stripHtml(value: string): string {
  return decodeXmlEntities(String(value || '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim());
}

function splitTitleParts(title: string): { role: string; company: string } {
  const parts = title.split(/\s+-\s+/).map((part) => part.trim()).filter(Boolean);
  if (parts.length >= 2) {
    return { role: parts[0], company: parts[1] };
  }
  return { role: title, company: 'Medical Employer' };
}

function parseMedicalJobsFromRss(xml: string): NormalizedPortalJob[] {
  const jobs: NormalizedPortalJob[] = [];
  const itemPattern = /<item>([\s\S]*?)<\/item>/gi;

  for (const match of xml.matchAll(itemPattern)) {
    const item = match[1] || '';
    const rawTitle = stripHtml(item.match(/<title>([\s\S]*?)<\/title>/i)?.[1] || '');
    const sourceUrl = stripHtml(item.match(/<link>([\s\S]*?)<\/link>/i)?.[1] || '');
    const description = stripHtml(item.match(/<description>([\s\S]*?)<\/description>/i)?.[1] || '');
    const posted = stripHtml(item.match(/<pubDate>([\s\S]*?)<\/pubDate>/i)?.[1] || '');

    if (!rawTitle || !sourceUrl) {
      continue;
    }

    const { role, company } = splitTitleParts(rawTitle);
    const isRemote = /remote|telehealth|work from home|wfh/i.test(`${rawTitle} ${description}`);

    jobs.push({
      title: role,
      company,
      location: isRemote ? 'Remote' : 'Unknown',
      remote: isRemote ? 'Remote' : 'Unknown',
      type: 'Full-time',
      sourceUrl,
      posted: posted || undefined,
      description,
      tags: ['MedicalJobs', 'Healthcare', 'Clinical', 'Medical'],
    });
  }

  return jobs;
}

export async function fetchAllMedicalJobs(): Promise<ScrapedJob[]> {
  try {
    const normalized: NormalizedPortalJob[] = [];

    for (const url of MEDICAL_JOBS_RSS_URLS) {
      const response = await scraperFetch(url, {
        method: 'GET',
        signal: AbortSignal.timeout(20_000),
        headers: {
          Accept: 'application/rss+xml,application/xml,text/xml',
        },
      });

      if (!response.ok) {
        continue;
      }

      const xml = await response.text();
      const rows = parseMedicalJobsFromRss(xml);
      normalized.push(...rows);
    }

    const dedup = new Map<string, NormalizedPortalJob>();
    for (const row of normalized) {
      dedup.set(row.sourceUrl, row);
    }

    return normalizeJobsWithCoordinates('MedicalJobs', Array.from(dedup.values()));
  } catch (error) {
    scrapeLog.warn('[MedicalJobsAPI] Failed to fetch jobs:', String(error));
    return [];
  }
}
