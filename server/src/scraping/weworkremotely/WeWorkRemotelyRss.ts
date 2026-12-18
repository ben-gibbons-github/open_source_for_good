// DISABLED (the WeWorkRemotely* scrapers): do not scrape this source. Why: We Work Remotely is a job
// board that doesn't offer its listings for reuse; needs its written permission. Only re-enable with
// the board's written permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since
// 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// WWR serves each category as an RSS feed listing every live posting in it.
// (The old HTML category pages now return RSS, and two slugs were renamed.)
const WWR_CATEGORY_FEED_URL = 'https://weworkremotely.com/categories/';

function readTag(item: string, tag: string): string {
  const match = item.match(new RegExp(`<${tag}>([\\s\\S]*?)<\\/${tag}>`, 'i'));
  return (match?.[1] ?? '').replace(/^<!\[CDATA\[|\]\]>$/g, '').trim();
}

export function parseWeWorkRemotelyRss(xml: string, label: string): NormalizedPortalJob[] {
  const items = xml.match(/<item>[\s\S]*?<\/item>/gi) ?? [];
  return items.flatMap((item) => {
    const sourceUrl = readTag(item, 'link') || readTag(item, 'guid');
    const rawTitle = sanitizeJobDescription(readTag(item, 'title'));
    if (!sourceUrl || !rawTitle) return [];

    // Titles are "Company: Role".
    const separatorIndex = rawTitle.indexOf(': ');
    const company = separatorIndex > 0 ? rawTitle.slice(0, separatorIndex).trim() : 'Unknown Company';
    const title = separatorIndex > 0 ? rawTitle.slice(separatorIndex + 2).trim() : rawTitle;
    const region = sanitizeJobDescription(readTag(item, 'region'));
    const country = sanitizeJobDescription(readTag(item, 'country'));
    const pubDate = Date.parse(readTag(item, 'pubDate'));

    return [{
      title,
      company,
      location: [region, country].filter(Boolean).join(', ') || 'Remote',
      remote: 'Remote',
      type: sanitizeJobDescription(readTag(item, 'type')) || 'Full-time',
      sourceUrl,
      posted: Number.isFinite(pubDate) ? new Date(pubDate).toISOString() : undefined,
      description: sanitizeJobDescription(readTag(item, 'description')),
      tags: ['WeWorkRemotely', label, sanitizeJobDescription(readTag(item, 'category')), 'Remote'].filter(Boolean),
    }];
  });
}

export async function fetchWeWorkRemotelyCategories(source: string, label: string, categorySlugs: string[]): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  for (const slug of categorySlugs) {
    try {
      const response = await scraperFetch(`${WWR_CATEGORY_FEED_URL}${slug}.rss`, {
        method: 'GET',
        signal: AbortSignal.timeout(30_000),
        headers: { Accept: 'application/rss+xml, application/xml;q=0.9, */*;q=0.8' },
      });
      if (!response.ok) {
        scrapeLog.warn(`[WeWorkRemotely] ${slug}.rss returned ${response.status}`);
        continue;
      }
      for (const job of parseWeWorkRemotelyRss(await response.text(), label)) {
        byUrl.set(job.sourceUrl, job);
      }
    } catch (error) {
      scrapeLog.warn(`[WeWorkRemotely] Failed ${slug}.rss:`, String(error));
    }
  }
  return normalizeJobsWithCoordinates(source, Array.from(byUrl.values()));
}
