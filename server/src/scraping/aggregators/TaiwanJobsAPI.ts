import type { ScrapedJob } from '../core/ScrapedJob.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { UNNAMED_EMPLOYER } from '../core/UnnamedEmployer.js';

// Taiwan Jobs (台灣就業通) is the Ministry of Labor's job service. Its openings are published as open
// data (data.gov.tw dataset 44062): an XML web service returning up to 1,000 postings per query,
// with title, employer, district, pay, hours, requirements and the posting's page. A run asks for
// each three-digit postal area (100-983) in turn, and splits an area that reaches the 1,000 cap by
// occupation group.
const API_URL = 'https://free.taiwanjobs.gov.tw/webservice_taipei/Webservice.ashx';
const QUERY_CAP = 1_000;
const REQUEST_DELAY_MS = 200;
const OCCUPATION_GROUPS = Array.from({ length: 30 }, (_, index) => String(index + 1).padStart(2, '0'));
const PAY_PERIODS: Record<string, string> = { 月薪: 'month', 時薪: 'hour', 日薪: 'day', 年薪: 'year', 週薪: 'week' };

/** The value of a record field: tags carry the Chinese label too ("<COMPNAME（公司名稱）>"). */
function field(record: string, name: string): string {
  return record.match(new RegExp(`<${name}[^>]*><!\\[CDATA\\[([\\s\\S]*?)\\]\\]>`))?.[1]?.trim() ?? '';
}

function isoDate(value: string): string | undefined {
  const match = value.match(/^(\d{4})(\d{2})(\d{2})$/);
  return match ? `${match[1]}-${match[2]}-${match[3]}` : undefined;
}

export function parseTaiwanJobs(xml: string): NormalizedPortalJob[] {
  const jobs: NormalizedPortalJob[] = [];
  for (const record of xml.split('<Data>').slice(1)) {
    const title = field(record, 'OCCU_DESC');
    const sourceUrl = field(record, 'URL_QUERY');
    if (!title || !sourceUrl) continue;
    const company = field(record, 'COMPNAME');
    const place = field(record, 'CITYNAME');
    const low = Number(field(record, 'NT_L'));
    const high = Number(field(record, 'NT_U'));
    const payType = field(record, 'SALARYCD');
    const hasPay = Number.isFinite(low) && low > 0;
    jobs.push({
      title,
      company: company || UNNAMED_EMPLOYER,
      location: place ? `${place}, Taiwan` : 'Taiwan',
      remote: 'Unknown',
      type: /兼職|部分工時/.test(field(record, 'WK_TYPE')) ? 'Part-time' : 'Full-time',
      sourceUrl,
      posted: isoDate(field(record, 'TRANDATE')),
      salaryMin: hasPay ? low : undefined,
      salaryMax: hasPay && Number.isFinite(high) && high >= low ? high : hasPay ? low : undefined,
      salaryCurrency: hasPay ? 'TWD' : undefined,
      salaryPeriod: hasPay ? PAY_PERIODS[payType] : undefined,
      description: sanitizeJobDescription([
        field(record, 'JOB_DETAIL'),
        field(record, 'WKTIME') ? `工作時間: ${field(record, 'WKTIME')}` : '',
        field(record, 'EXPERIENCE') ? `工作經驗: ${field(record, 'EXPERIENCE')}` : '',
        field(record, 'EDGRDESC') ? `學歷: ${field(record, 'EDGRDESC')}` : '',
      ].filter(Boolean).join('\n')),
      tags: ['TaiwanJobs', 'TW', field(record, 'CJOB_NAME1'), field(record, 'CJOB_NAME2')].filter(Boolean),
    });
  }
  return jobs;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchQuery(params: Record<string, string>): Promise<NormalizedPortalJob[]> {
  const query = new URLSearchParams({ ...params, count: String(QUERY_CAP) });
  const response = await scraperFetch(`${process.env.TAIWAN_JOBS_API_URL || API_URL}?${query}`, {
    method: 'GET',
    signal: AbortSignal.timeout(90_000),
    headers: { Accept: 'application/xml' },
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new Error(`Taiwan Jobs returned ${response.status} ${response.statusText}`);
  const jobs = parseTaiwanJobs(await response.text());
  if (!response.fromCache) await sleep(Number(process.env.TAIWAN_JOBS_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
  return jobs;
}

export async function fetchAllTaiwanJobs(): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let stopReason: string | null = null;
  let requests = 0;
  let capped = 0;
  const keep = async (jobs: NormalizedPortalJob[], query: string) => {
    const fresh = jobs.filter((job) => !byUrl.has(job.sourceUrl));
    for (const job of jobs) byUrl.set(job.sourceUrl, job);
    recordPageJobCount({ sourceName: 'TaiwanJobs', query, page: 1, jobsFound: jobs.length, sourceUrls: jobs.map((job) => job.sourceUrl) });
    await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('TaiwanJobs', fresh));
  };
  const read = async (params: Record<string, string>): Promise<NormalizedPortalJob[] | null> => {
    if (stopReason) return null;
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      return null;
    }
    try {
      requests += 1;
      return await fetchQuery(params);
    } catch (error) {
      if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
      else scrapeLog.warn(`[TaiwanJobs] Failed ${JSON.stringify(params)}: ${String(error)}`);
      return null;
    }
  };

  const firstArea = Number(process.env.TAIWAN_JOBS_FIRST_AREA ?? 100);
  const lastArea = Number(process.env.TAIWAN_JOBS_LAST_AREA ?? 983);
  for (let area = firstArea; area <= lastArea && !stopReason; area += 1) {
    const zipno = String(area);
    const jobs = await read({ zipno });
    if (!jobs) continue;
    await keep(jobs, `zipno=${zipno}`);
    if (jobs.length < QUERY_CAP) continue;
    capped += 1;
    for (const jobno of OCCUPATION_GROUPS) {
      const slice = await read({ zipno, jobno });
      if (slice) await keep(slice, `zipno=${zipno}&jobno=${jobno}`);
    }
  }

  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[TaiwanJobs] ${byUrl.size} job(s) from ${requests} request(s)${capped > 0 ? `, ${capped} area(s) split by occupation` : ''}${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('TaiwanJobs', Array.from(byUrl.values()));
}
