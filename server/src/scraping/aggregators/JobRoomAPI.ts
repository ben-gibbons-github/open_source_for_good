// DISABLED (JobRoom): do not scrape this source. Why: SECO holds the copyright in Job-Room/work.swiss
// job ads; reproducing them needs its prior written consent
// (https://www.arbeit.swiss/en/legal-information). Only re-enable with the source's written
// permission, or if its terms change. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts)
// since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, type JobMetaTag } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// job-room.ch is the Swiss public employment service's job portal (about 86,000 ads
// online in September 2026). Its search API refuses results past 10,000, so any query
// over that is split by canton, then permanent/temporary, then workload range.
const SEARCH_URL = 'https://www.job-room.ch/jobadservice/api/jobAdvertisements/_search';
const JOB_URL = 'https://www.job-room.ch/job-search/';
const PAGE_SIZE = 500;
const RESULT_CAP = 10_000;
const ONLINE_SINCE_DAYS = 60;
const REQUEST_DELAY_MS = 500;
const CANTONS = ['ZH', 'BE', 'LU', 'UR', 'SZ', 'OW', 'NW', 'GL', 'ZG', 'FR', 'SO', 'BS', 'BL', 'SH', 'AR', 'AI', 'SG', 'GR', 'AG', 'TG', 'TI', 'VD', 'VS', 'NE', 'GE', 'JU'];
const WORKLOAD_RANGES: Array<[number, number]> = [[0, 59], [60, 99], [100, 100]];

interface JobRoomDescription { languageIsoCode?: string; title?: string; description?: string }
interface JobRoomAd {
  id?: string;
  createdTime?: string;
  jobContent?: {
    jobDescriptions?: JobRoomDescription[];
    company?: { name?: string };
    employment?: { permanent?: boolean; immediately?: boolean; workloadPercentageMin?: string; workloadPercentageMax?: string };
    occupations?: Array<{ workExperience?: string | null }>;
    languageSkills?: Array<{ languageIsoCode?: string; spokenLevel?: string | null }>;
    numberOfJobs?: string;
    location?: { city?: string; cantonCode?: string; countryIsoCode?: string; coordinates?: { lat?: string; lon?: string } };
    externalUrl?: string | null;
  };
}

interface SearchFilters {
  cantonCodes: string[];
  permanent: boolean | null;
  workloadPercentageMin: number;
  workloadPercentageMax: number;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function pickDescription(descriptions: JobRoomDescription[] = []): JobRoomDescription | undefined {
  // Prefer English, then German, French, Italian: whichever the employer wrote.
  for (const language of ['en', 'de', 'fr', 'it']) {
    const match = descriptions.find((description) => description.languageIsoCode === language && description.title);
    if (match) return match;
  }
  return descriptions.find((description) => description.title);
}

const EXPERIENCE_YEARS: Record<string, string> = { NO_EXPERIENCE: '0', LESS_THAN_1_YEAR: '0-1', MORE_THAN_1_YEAR: '1+', MORE_THAN_3_YEARS: '3+' };

function jobRoomMeta(content: NonNullable<JobRoomAd['jobContent']>): JobMetaTag[] {
  const { workloadPercentageMin: min, workloadPercentageMax: max, permanent, immediately } = content.employment ?? {};
  const experience = (content.occupations ?? []).map((occupation) => EXPERIENCE_YEARS[String(occupation.workExperience ?? '')]).find(Boolean);
  const openings = Number(content.numberOfJobs);
  return [
    ...(experience ? metaPairs('experience_years', experience) : []),
    ...metaPairs('workload', min || max ? `${min ?? '?'}-${max ?? '?'}%` : ''),
    ...metaPairs('contract_type', permanent === true ? 'permanent' : permanent === false ? 'temporary' : ''),
    ...(content.languageSkills ?? []).flatMap((skill) => metaPairs('language', [skill.languageIsoCode, skill.spokenLevel?.toLowerCase()].filter(Boolean).join(' '))),
    ...(Number.isFinite(openings) && openings > 1 ? metaPairs('openings', String(openings)) : []),
    ...(immediately ? ['immediate start'] : []),
  ];
}

function mapJobRoomAd(item: { jobAdvertisement?: JobRoomAd } | JobRoomAd): NormalizedPortalJob | null {
  const ad = ('jobAdvertisement' in item ? item.jobAdvertisement : item) as JobRoomAd | undefined;
  const content = ad?.jobContent;
  const description = pickDescription(content?.jobDescriptions);
  const title = String(description?.title ?? '').trim();
  const company = String(content?.company?.name ?? '').trim();
  if (!ad?.id || !title || !company) return null;

  const { workloadPercentageMin: min, workloadPercentageMax: max, permanent } = content?.employment ?? {};
  const location = content?.location;
  const lat = Number(location?.coordinates?.lat);
  const lon = Number(location?.coordinates?.lon);
  return {
    title,
    company,
    location: [location?.city, location?.cantonCode, 'Switzerland'].filter(Boolean).join(', '),
    remote: 'Unknown',
    type: Number(max) > 0 && Number(max) < 90 ? 'Part-time' : permanent === false ? 'Temporary' : 'Full-time',
    sourceUrl: `${JOB_URL}${ad.id}`,
    posted: ad.createdTime,
    description: sanitizeJobDescription(description?.description ?? ''),
    tags: ['JobRoom', 'CH', ...(min || max ? [`${min ?? '?'}-${max ?? '?'}%`] : [])],
    meta: content ? jobRoomMeta(content) : [],
    lat: Number.isFinite(lat) ? lat : undefined,
    lon: Number.isFinite(lon) ? lon : undefined,
  };
}

async function fetchSearchPage(filters: SearchFilters, page: number): Promise<{ ads: Array<{ jobAdvertisement?: JobRoomAd } | JobRoomAd>; total: number; fromCache: boolean }> {
  const url = `${SEARCH_URL}?page=${page}&size=${PAGE_SIZE}&sort=date_desc`;
  const response = await scraperFetch(url, {
    method: 'POST',
    signal: AbortSignal.timeout(60_000),
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({
      keywords: [], professionCodes: [], communalCodes: [], cantonCodes: filters.cantonCodes,
      workloadPercentageMin: filters.workloadPercentageMin, workloadPercentageMax: filters.workloadPercentageMax,
      permanent: filters.permanent, companyName: null, onlineSince: ONLINE_SINCE_DAYS, displayRestricted: false,
    }),
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) {
    throw new Error(`job-room search returned ${response.status} ${response.statusText}`);
  }
  const ads = await response.json() as Array<{ jobAdvertisement?: JobRoomAd } | JobRoomAd>;
  return { ads: Array.isArray(ads) ? ads : [], total: Number(response.headers.get('x-total-count') ?? 0), fromCache: response.fromCache };
}

/** Every ad online in the last 60 days; the search is cached per day. */
export async function fetchAllJobRoomJobs(): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let requests = 0;
  let stopReason: string | null = null;

  const fetchCounted = async (filters: SearchFilters, page: number) => {
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      return null;
    }
    try {
      const result = await fetchSearchPage(filters, page);
      if (!result.fromCache) {
        requests += 1;
        await sleep(REQUEST_DELAY_MS);
      }
      return result;
    } catch (error) {
      if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
      else scrapeLog.warn(`[JobRoom] Failed ${JSON.stringify(filters)} page=${page}: ${String(error)}`);
      return null;
    }
  };

  const crawl = async (filters: SearchFilters, level: number): Promise<void> => {
    if (stopReason) return;
    const first = await fetchCounted(filters, 0);
    if (!first || first.total === 0) return;
    if (first.total > RESULT_CAP && level < 3) {
      const splits: SearchFilters[] = level === 0 ? CANTONS.map((canton) => ({ ...filters, cantonCodes: [canton] }))
        : level === 1 ? [true, false].map((permanent) => ({ ...filters, permanent }))
          : WORKLOAD_RANGES.map(([min, max]) => ({ ...filters, workloadPercentageMin: min, workloadPercentageMax: max }));
      for (const split of splits) {
        await crawl(split, level + 1);
        if (stopReason) return;
      }
      return;
    }
    let result: typeof first | null = first;
    for (let page = 0; result; page += 1) {
      const pageJobs = result.ads.map(mapJobRoomAd).filter((job): job is NormalizedPortalJob => job !== null);
      const newJobs = pageJobs.filter((job) => !byUrl.has(job.sourceUrl));
      for (const job of pageJobs) byUrl.set(job.sourceUrl, job);
      recordPageJobCount({
        sourceName: 'JobRoom',
        query: JSON.stringify(filters),
        page: page + 1,
        jobsFound: pageJobs.length,
        sourceUrls: pageJobs.map((job) => job.sourceUrl),
        httpCache: result.fromCache ? 'hit' : 'miss',
      });
      await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('JobRoom', newJobs));
      if (result.ads.length < PAGE_SIZE || (page + 1) * PAGE_SIZE >= Math.min(first.total, RESULT_CAP)) break;
      result = await fetchCounted(filters, page + 1);
    }
  };

  await crawl({ cantonCodes: [], permanent: null, workloadPercentageMin: 0, workloadPercentageMax: 100 }, 0);
  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[JobRoom] ${byUrl.size} job(s) from ${requests} request(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('JobRoom', Array.from(byUrl.values()));
}
