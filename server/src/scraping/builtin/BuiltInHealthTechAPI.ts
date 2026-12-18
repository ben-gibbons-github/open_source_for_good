// DISABLED (BuiltInHealthTech): do not scrape this source. Why: Built In is a job board that doesn't
// offer its listings for reuse; needs its written permission. Only re-enable with the board's written
// permission. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { fetchHtml } from '../core/PaginatedHtmlScrapeUtils.js';
import { extractDescriptionFromHtml } from '../core/ScrapeDescriptionUtils.js';
import { scraperFetch } from "../core/httpCache/ScraperHttpCache.js";
import { scrapeLog } from '../core/ScrapeLog.js';

const BUILTIN_HEALTHTECH_JOBS_URL = 'https://www.builtin.com/jobs/healthtech';
const MAX_BUILTIN_HEALTHTECH_PAGES = 50;

function extractBuiltInCompanyName(obj: Record<string, unknown>, fallback = 'BuiltIn HealthTech'): string {
  const directCompany =
    typeof obj.company === 'string'
      ? obj.company
      : typeof obj.companyName === 'string'
        ? obj.companyName
        : typeof obj.company_name === 'string'
          ? obj.company_name
          : '';
  if (directCompany.trim()) {
    return directCompany.trim();
  }

  const org = obj.hiringOrganization ?? obj.organization;
  if (typeof org === 'string' && org.trim()) {
    return org.trim();
  }

  if (org && typeof org === 'object') {
    const orgObj = org as Record<string, unknown>;
    const orgName =
      typeof orgObj.name === 'string'
        ? orgObj.name
        : typeof orgObj.legalName === 'string'
          ? orgObj.legalName
          : typeof orgObj.alternateName === 'string'
            ? orgObj.alternateName
            : '';
    if (orgName.trim()) {
      return orgName.trim();
    }
  }

  return fallback;
}

function isGenericBuiltInCompany(company: string): boolean {
  return /^BuiltIn(?:\b|\s)/i.test(company.trim());
}

function collectBuiltInEntries(value: unknown): NormalizedPortalJob[] {
  if (Array.isArray(value)) {
    return value.flatMap((item) => collectBuiltInEntries(item));
  }

  if (!value || typeof value !== 'object') {
    return [];
  }

  const obj = value as Record<string, unknown>;
  const entries: NormalizedPortalJob[] = [];
  const url = typeof obj.url === 'string' ? obj.url : '';
  const title =
    typeof obj.name === 'string'
      ? obj.name
      : typeof obj.title === 'string'
        ? obj.title
        : '';

  if (url.includes('builtin.com') && title) {
    entries.push({
      title: title.trim(),
      company: extractBuiltInCompanyName(obj, 'BuiltIn HealthTech'),
      location: 'Remote',
      remote: 'Unknown',
      type: 'Full-time',
      sourceUrl: url,
      description: '',
      tags: ['BuiltIn', 'HealthTech', 'TechForGood', 'Medical Tech'],
    });
  }

  for (const nested of Object.values(obj)) {
    entries.push(...collectBuiltInEntries(nested));
  }

  return entries;
}

export async function fetchAllBuiltInHealthTechJobs(): Promise<ScrapedJob[]> {
  try {
    const normalized: NormalizedPortalJob[] = [];

    for (let page = 1; page <= MAX_BUILTIN_HEALTHTECH_PAGES; page += 1) {
      const url = page === 1 ? BUILTIN_HEALTHTECH_JOBS_URL : `${BUILTIN_HEALTHTECH_JOBS_URL}?page=${page}`;
      const response = await scraperFetch(url, {
        method: 'GET',
        signal: AbortSignal.timeout(30_000),
        headers: {
          Accept: 'text/html,application/xhtml+xml',
        },
      });

      if (!response.ok) {
        if (page === 1) {
          return [];
        }
        break;
      }

      const html = await response.text();
      const pageRows: NormalizedPortalJob[] = [];

      const scriptPattern = /<script[^>]*type="application\/ld\+json"[^>]*>([\s\S]*?)<\/script>/gi;
      for (const match of html.matchAll(scriptPattern)) {
        const raw = (match[1] || '').trim();
        if (!raw) {
          continue;
        }
        try {
          pageRows.push(...collectBuiltInEntries(JSON.parse(raw)));
        } catch {
          // Ignore malformed blocks.
        }
      }

      const urlPattern = /https:\/\/builtin\.com\/job\/[^"<\s]+/gi;
      for (const match of html.matchAll(urlPattern)) {
        const sourceUrl = (match[0] || '').trim();
        if (!sourceUrl) {
          continue;
        }

        const slugPart = sourceUrl.split('/job/')[1] || '';
        const slugTitle = slugPart.split('/')[0]?.replace(/[-_]+/g, ' ').trim() || 'BuiltIn Job';

        pageRows.push({
          title: slugTitle,
          company: 'BuiltIn HealthTech',
          location: 'Remote',
          remote: 'Unknown',
          type: 'Full-time',
          sourceUrl,
          description: '',
          tags: ['BuiltIn', 'HealthTech', 'TechForGood', 'Medical Tech'],
        });
      }

      const cardPattern =
        /<a[^>]*data-id="company-title"[^>]*>\s*<span>([^<]+)<\/span>[\s\S]*?<a[^>]*data-id="job-card-title"[^>]*data-alias="([^"]+)"[^>]*>([^<]+)<\/a>/gi;
      for (const match of html.matchAll(cardPattern)) {
        const company = (match[1] || '').trim();
        const alias = (match[2] || '').trim();
        const titleFromCard = (match[3] || '').trim();
        if (!company || !alias) {
          continue;
        }

        const sourceUrl = alias.startsWith('http') ? alias : `https://builtin.com${alias}`;
        pageRows.push({
          title: titleFromCard || 'BuiltIn Job',
          company,
          location: 'Remote',
          remote: 'Unknown',
          type: 'Full-time',
          sourceUrl,
          description: '',
          tags: ['BuiltIn', 'HealthTech', 'TechForGood', 'Medical Tech'],
        });
      }

      if (pageRows.length === 0) {
        break;
      }

      const before = normalized.length;
      normalized.push(...pageRows);
      if (normalized.length === before) {
        break;
      }

      const hasNextPage = new RegExp(`[?&]page=${page + 1}(?:[^0-9]|$)`, 'i').test(html) || /next page|rel="next"/i.test(html);
      if (!hasNextPage) {
        break;
      }
    }

    const dedup = new Map<string, NormalizedPortalJob>();
    for (const row of normalized) {
      const existing = dedup.get(row.sourceUrl);
      if (!existing) {
        dedup.set(row.sourceUrl, row);
        continue;
      }

      const mergedCompany =
        isGenericBuiltInCompany(existing.company) && !isGenericBuiltInCompany(row.company)
          ? row.company
          : existing.company;

      dedup.set(row.sourceUrl, {
        ...existing,
        ...row,
        company: mergedCompany,
      });
    }

    const hydrated: NormalizedPortalJob[] = [];
    for (const job of Array.from(dedup.values())) {
      let description = job.description?.trim() || '';
      if (!description) {
        const detailHtml = await fetchHtml(job.sourceUrl);
        if (detailHtml) {
          description = extractDescriptionFromHtml(detailHtml, job.title, 2000);
        }
      }
      hydrated.push({ ...job, description });
    }

    return normalizeJobsWithCoordinates('BuiltInHealthTech', hydrated);
  } catch (error) {
    scrapeLog.warn('[BuiltInHealthTechAPI] Failed to fetch jobs:', String(error));
    return [];
  }
}
