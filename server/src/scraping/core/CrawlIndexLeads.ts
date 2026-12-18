import { listedSlugs, parseCandidateFor } from './BoardValidation.js';
import { boardLeadsIn, type BoardLead } from './CareersFinder.js';
import { scraperFetch } from './httpCache/ScraperHttpCache.js';

// Board leads from the Common Crawl URL index (DISCOVERY_TERMS.CommonCrawlIndex): asks the index which
// URLs it holds on a platform's hosts and turns them into candidate lines for the board checks. Only
// URLs are read, never pages; every query goes through scraperFetch, one at a time (HOST_PACING_RULES
// keeps them 3 seconds apart). Run it with
//   npm run boards -- crawl <platform> [--pages 3] [--from-page 0]

const INDEX = 'https://index.commoncrawl.org';

/** URL patterns the index is asked for, per platform (pywb CDX: `host/*` for a prefix, `*.domain` for subdomains). */
export const CRAWL_PATTERNS: Record<string, string[]> = {
  greenhouse: ['job-boards.greenhouse.io/*', 'boards.greenhouse.io/*'],
  lever: ['jobs.lever.co/*'],
  ashby: ['jobs.ashbyhq.com/*'],
  workable: ['apply.workable.com/*'],
  breezy: ['*.breezy.hr'],
  recruitee: ['*.recruitee.com'],
  teamtailor: ['*.teamtailor.com'],
  personio: ['*.jobs.personio.de'],
  paylocity: ['recruiting.paylocity.com/recruiting/jobs/All/*'],
  workday: ['*.myworkdayjobs.com'],
  icims: ['*.icims.com'],
  // Per data centre (the ones our list uses most): narrower than *.oraclecloud.com, which is mostly not careers sites.
  oracle: ['ocs', 'us2', 'em2', 'us6', 'em3', 'ap1', 'ca2', 'us8', 'em8'].map((dc) => `*.fa.${dc}.oraclecloud.com`),
  healthcaresource: ['pm.healthcaresource.com/*'],
  applitrack: ['www.applitrack.com/*'],
  pageup: ['careers.pageuppeople.com/*'],
};

/** Every crawl's index id, newest first (e.g. CC-MAIN-2026-38), from collinfo.json. */
export async function crawlIds(): Promise<string[]> {
  const response = await scraperFetch(`${INDEX}/collinfo.json`, { headers: { Accept: 'application/json' } }, { quiet: true, cacheScope: new Date().toISOString().slice(0, 10) });
  if (!response.ok) throw new Error(`collinfo.json: HTTP ${response.status}`);
  const crawls = ((await response.json()) as Array<{ id?: unknown }>).map((crawl) => crawl.id).filter((id): id is string => typeof id === 'string');
  if (!crawls.length) throw new Error('collinfo.json lists no crawls');
  return crawls;
}

/** The newest crawl's index id. */
export async function latestCrawl(): Promise<string> {
  return (await crawlIds())[0];
}

export function indexQueryUrl(crawl: string, pattern: string, page: number | 'count'): string {
  const params = new URLSearchParams({ url: pattern, output: 'json', fl: 'url', filter: 'status:200' });
  if (page === 'count') params.set('showNumPages', 'true');
  else params.set('page', String(page));
  return `${INDEX}/${crawl}-index?${params}`;
}

/** URLs from one index page: JSON lines of `{"url": ...}`. */
export function urlsInIndexPage(body: string): string[] {
  const urls: string[] = [];
  for (const line of body.split('\n')) {
    if (!line.trim()) continue;
    try {
      const url = (JSON.parse(line) as { url?: unknown }).url;
      if (typeof url === 'string') urls.push(url);
    } catch {
      // A truncated last line: skip it.
    }
  }
  return urls;
}

/** The platform's candidate lines in a set of URLs, one per board, without boards already listed. */
export function leadsFromUrls(platform: string, urls: string[], listed: Set<string>): BoardLead[] {
  const seen = new Set<string>();
  return boardLeadsIn(urls.join('\n')).leads.filter((lead) => {
    if (lead.platform !== platform) return false;
    const candidate = parseCandidateFor(platform, lead.line);
    if (!candidate) return false;
    // Keyed like listedSlugs (the part before the first bar, so Workday boards by tenant).
    const key = candidate.slug.split('|', 1)[0].trim().toLowerCase();
    if (listed.has(key) || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

async function indexText(url: string): Promise<{ status: number; text: string }> {
  // The index server answers busy spells with 5xx: those aren't stored, so a rerun asks again.
  try {
    const response = await scraperFetch(url, { headers: { Accept: 'application/json' } }, { quiet: true, accept: (status) => status === 200 });
    return { status: response.status, text: await response.text() };
  } catch (error) {
    // Timeouts and host cooldowns: reported like an unanswered page (status 0).
    return { status: 0, text: String((error as Error)?.message ?? error).slice(0, 200) };
  }
}

export interface CrawlLeads {
  crawl: string;
  pagesRead: number;
  /** Count or page queries the index didn't answer (`pattern page: HTTP status`); rerun later for them. */
  failures: string[];
  pagesAvailable: Record<string, number>;
  urlsRead: number;
  leads: BoardLead[];
}

/**
 * Reads `pages` index pages per pattern (from `fromPage`) and returns the unlisted board leads they hold. `only` replaces the
 * platform's patterns with narrower ones (`www.applitrack.com/s*`) when a whole pattern's pages time out.
 */
export async function crawlIndexLeads(platform: string, pages = 1, fromPage = 0, crawl?: string, only?: string[]): Promise<CrawlLeads> {
  const patterns = only?.length ? only : CRAWL_PATTERNS[platform];
  if (!patterns) throw new Error(`no Common Crawl pattern for ${platform}`);
  const result: CrawlLeads = { crawl: crawl ?? (await latestCrawl()), pagesRead: 0, failures: [], pagesAvailable: {}, urlsRead: 0, leads: [] };
  const listed = listedSlugs(platform);
  const urls: string[] = [];
  for (const pattern of patterns) {
    const count = await indexText(indexQueryUrl(result.crawl, pattern, 'count'));
    if (count.status !== 200) {
      result.failures.push(`${pattern} count: HTTP ${count.status}`);
      continue;
    }
    const available = Number((JSON.parse(count.text) as { pages?: number }).pages ?? 0);
    result.pagesAvailable[pattern] = available;
    for (let page = fromPage; page < Math.min(available, fromPage + pages); page += 1) {
      const { status, text } = await indexText(indexQueryUrl(result.crawl, pattern, page));
      if (status !== 200) {
        result.failures.push(`${pattern} page ${page}: HTTP ${status}`);
        continue;
      }
      result.pagesRead += 1;
      urls.push(...urlsInIndexPage(text));
    }
  }
  result.urlsRead = urls.length;
  result.leads = leadsFromUrls(platform, urls, listed);
  return result;
}
