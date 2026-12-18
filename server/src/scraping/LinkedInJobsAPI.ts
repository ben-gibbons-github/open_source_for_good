// DISABLED (LinkedInJobs): do not scrape this source. Why: robots.txt disallows the guest jobs API.
// Only re-enable if its robots.txt comes to allow the pages it needs. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from './ScrapedJob.js';
import { normalizeJobsWithCoordinates, parseCsvEnv, type NormalizedPortalJob } from './PortalIngestionUtils.js';
import { isRateLimitedScrapeError } from './ScraperHttpCache.js';
import { capKeywords, getSharedJobTitleKeywords } from './SharedJobTitleKeywords.js';
import { capLocations, getGlobalLocationCatalog } from './SharedJobLocations.js';

// LinkedIn exposes public RSS feeds for job searches.
// URL format: https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={kw}&location={loc}&start={offset}
// The guest API returns JSON with job cards without requiring authentication.

const LINKEDIN_JOBS_GUEST_API = 'https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search';

const DEFAULT_LINKEDIN_KEYWORDS = getSharedJobTitleKeywords([
  'software engineer',
  'data scientist',
  'product manager',
]);
const DEFAULT_LINKEDIN_MAX_KEYWORDS = 100;
const DEFAULT_LINKEDIN_LOCATIONS = getGlobalLocationCatalog();
const DEFAULT_LINKEDIN_MAX_LOCATIONS = 80;
const DEFAULT_LINKEDIN_PAGES_PER_COMBO = 6; // 25 results per page
const DEFAULT_LINKEDIN_DELAY_MS = 600;

interface LinkedInJobCard {
  entityUrn?: string;
  title?: string;
  companyName?: string;
  formattedLocation?: string;
  listedAt?: number;
  jobUrl?: string;
  workplaceTypes?: string[];
}

interface LinkedInJobsResponse {
  elements?: LinkedInJobCard[];
}

function parseLinkedInJobCard(card: LinkedInJobCard): NormalizedPortalJob | null {
  const title = String(card.title ?? '').trim();
  const sourceUrl = String(card.jobUrl ?? '').trim();
  if (!title || !sourceUrl) return null;

  const isRemote = (card.workplaceTypes ?? []).some(
    (t) => String(t).toLowerCase().includes('remote'),
  );

  return {
    title,
    company: String(card.companyName ?? '').trim() || 'Unknown',
    location: String(card.formattedLocation ?? (isRemote ? 'Remote' : 'Unknown')).trim(),
    remote: isRemote ? 'Remote' : 'Unknown',
    type: 'Full-time',
    sourceUrl,
    posted: card.listedAt ? new Date(card.listedAt).toISOString() : undefined,
    description: '',
    tags: ['LinkedIn'],
  };
}

async function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function fetchAllLinkedInJobs(): Promise<ScrapedJob[]> {
  const envKeywords = parseCsvEnv(process.env.LINKEDIN_KEYWORDS);
  const keywords = capKeywords(
    envKeywords.length > 0 ? envKeywords : DEFAULT_LINKEDIN_KEYWORDS,
    Math.max(1, Number(process.env.LINKEDIN_MAX_KEYWORDS || DEFAULT_LINKEDIN_MAX_KEYWORDS)),
  );

  const envLocations = parseCsvEnv(process.env.LINKEDIN_LOCATIONS);
  const locations = capLocations(
    envLocations.length > 0 ? envLocations : DEFAULT_LINKEDIN_LOCATIONS,
    Math.max(1, Number(process.env.LINKEDIN_MAX_LOCATIONS || DEFAULT_LINKEDIN_MAX_LOCATIONS)),
  );

  const pagesPerCombo = Math.max(1, Number(process.env.LINKEDIN_PAGES_PER_COMBO || DEFAULT_LINKEDIN_PAGES_PER_COMBO));
  const delayMs = Math.max(100, Number(process.env.LINKEDIN_DELAY_MS || DEFAULT_LINKEDIN_DELAY_MS));

  const normalized: NormalizedPortalJob[] = [];
  const seen = new Set<string>();
  let shouldStopScraping = false;

  for (const keyword of keywords) {
    if (shouldStopScraping) {
      break;
    }

    for (const location of locations) {
      if (shouldStopScraping) {
        break;
      }

      for (let page = 0; page < pagesPerCombo; page++) {
        const start = page * 25;
        try {
          const url = new URL(LINKEDIN_JOBS_GUEST_API);
          url.searchParams.set('keywords', keyword);
          url.searchParams.set('location', location);
          url.searchParams.set('start', String(start));
          url.searchParams.set('f_TPR', 'r2592000'); // last 30 days

          const response = await fetch(url.toString(), {
            headers: {
              'User-Agent': 'OpenSourceForGoodBot/1.0 (+https://opensourceforgood.example/sources)',
              'Accept': 'application/json',
            },
          });

          if (!response.ok) {
            if (response.status === 429 || response.status === 403) {
              console.warn(`[LinkedInJobsAPI] Rate limited (${response.status}) — stopping the entire LinkedIn scrape.`);
              shouldStopScraping = true;
              break;
            }
            break;
          }

          const data = await response.json() as LinkedInJobsResponse;
          const elements = Array.isArray(data?.elements) ? data.elements : [];
          if (elements.length === 0) break;

          for (const card of elements) {
            const mapped = parseLinkedInJobCard(card);
            if (!mapped) continue;
            if (seen.has(mapped.sourceUrl)) continue;
            seen.add(mapped.sourceUrl);
            normalized.push(mapped);
          }

          if (elements.length < 25) break;
          await delay(delayMs);
        } catch (error) {
          if (isRateLimitedScrapeError(error)) {
            console.warn('[LinkedInJobsAPI] Rate limited (429) — stopping the entire LinkedIn scrape.');
            shouldStopScraping = true;
            break;
          }

          console.warn(`[LinkedInJobsAPI] Error for "${keyword}"/"${location}" page ${page}:`, String(error));
          break;
        }

        if (shouldStopScraping) {
          break;
        }
      }
    }
  }

  console.log(`[LinkedInJobsAPI] Fetched ${normalized.length} jobs.`);
  return normalizeJobsWithCoordinates('LinkedIn', normalized);
}
