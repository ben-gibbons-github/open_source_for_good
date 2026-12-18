import type { ScraperComponent } from '../ScrapeJobCacheNeedUpdating.js';
import { getBlockedSource, getPausedSource } from '../SourceCompliance.js';

/**
 * Per-source scheduling and cache settings, kept apart from the scraper list so
 * tooling (e.g. the http-cache CLI) can read them without loading every scraper.
 * refreshIntervalMs also sets how long each source's pages stay in the HTTP
 * cache unless httpCacheTtlMs is given (see ScraperHttpCachePolicy).
 */
const MINUTE_MS = 60_000;
const DAY_MS = 24 * 60 * MINUTE_MS;
export const DEFAULT_LANE_CONCURRENCY = 6;

// Full-board ATS scrapes re-read every company daily (closed roles drop out,
// new ones appear); they get long budgets because they cover thousands of boards.
// Budgeted aggregators refresh daily with date-filtered queries.
export const COMPONENT_OVERRIDES: Record<string, Partial<ScraperComponent>> = {
  Greenhouse: { refreshIntervalMs: DAY_MS, timeoutMs: 60 * MINUTE_MS },
  Lever: { refreshIntervalMs: DAY_MS, timeoutMs: 40 * MINUTE_MS },
  Ashby: { refreshIntervalMs: DAY_MS, timeoutMs: 40 * MINUTE_MS },
  Workable: { refreshIntervalMs: DAY_MS, timeoutMs: 60 * MINUTE_MS },
  // Whole-catalogue scan (~8,500 pages), cached per week so it re-reads the network weekly.
  WorkableSearch: { refreshIntervalMs: DAY_MS, timeoutMs: 180 * MINUTE_MS },
  Breezy: { refreshIntervalMs: DAY_MS, timeoutMs: 45 * MINUTE_MS },
  // Public career pages, 49 postings each (~5,000 companies): every few days keeps stored postings fresh.
  SmartRecruiters: { refreshIntervalMs: 3 * DAY_MS, timeoutMs: 150 * MINUTE_MS },
  Recruitee: { refreshIntervalMs: DAY_MS, timeoutMs: 45 * MINUTE_MS },
  Personio: { refreshIntervalMs: DAY_MS, timeoutMs: 45 * MINUTE_MS },
  Rippling: { refreshIntervalMs: DAY_MS, timeoutMs: 15 * MINUTE_MS },
  // Thousands of BambooHR boards, one detail request per job.
  Bamboo: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  Teamtailor: { refreshIntervalMs: DAY_MS, timeoutMs: 60 * MINUTE_MS },
  // ~4,800 pages of 20 for the full remote catalogue.
  Himalayas: { refreshIntervalMs: DAY_MS, timeoutMs: 90 * MINUTE_MS },
  // Sites over 10,000 postings are crawled facet by facet (Dollar General's ~90k take ~30 minutes).
  OracleRecruiting: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  Phenom: { refreshIntervalMs: DAY_MS, timeoutMs: 45 * MINUTE_MS },
  // ~3,800 pages of 10 (Starbucks ~2,200).
  Eightfold: { refreshIntervalMs: DAY_MS, timeoutMs: 75 * MINUTE_MS },
  SuccessFactors: { refreshIntervalMs: DAY_MS, timeoutMs: 60 * MINUTE_MS },
  Taleo: { refreshIntervalMs: DAY_MS, timeoutMs: 45 * MINUTE_MS },
  Paylocity: { refreshIntervalMs: DAY_MS, timeoutMs: 90 * MINUTE_MS },
  UKG: { refreshIntervalMs: DAY_MS, timeoutMs: 90 * MINUTE_MS },
  // iCIMS career sites (hosts from Common Crawl); search pages list 20 jobs each.
  iCIMS: { refreshIntervalMs: DAY_MS, timeoutMs: 180 * MINUTE_MS },
  // National job boards: Switzerland (job-room.ch, ~86k) and Sweden (Platsbanken snapshot, ~44k).
  JobRoom: { refreshIntervalMs: DAY_MS, timeoutMs: 45 * MINUTE_MS },
  Platsbanken: { refreshIntervalMs: DAY_MS, timeoutMs: 45 * MINUTE_MS },
  // EURES: other EU public employment services (Germany, France, Belgium, Netherlands, ...), ~1.93M jobs
  // (October 2026); a full crawl is ~40k requests, and its pages are cached per week. Countries go least
  // recently finished first (cache/eures-progress.json), so interrupted runs still cover them all in turn.
  EURES: { refreshIntervalMs: DAY_MS, timeoutMs: 480 * MINUTE_MS },
  // Workforce Australia (Australian Government job board, ~271k jobs; ~2,800 requests).
  WorkforceAustralia: { refreshIntervalMs: DAY_MS, timeoutMs: 180 * MINUTE_MS },
  // Job Bank (Government of Canada, ~68k postings; ~2,750 list pages).
  // ~2,700 pages read one at a time (Job Bank stalls faster clients): about two hours.
  JobBank: { refreshIntervalMs: DAY_MS, timeoutMs: 180 * MINUTE_MS },
  // California school jobs; the first run reads ~4-15k posting pages for descriptions.
  EdJoin: { refreshIntervalMs: DAY_MS, timeoutMs: 90 * MINUTE_MS },
  // US K-12 jobs; each run reads up to 25,000 new posting records (~63k to start with).
  SchoolSpring: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  // State of California jobs; the first run reads back ~6,000 postings, later runs only new ones.
  CalCareers: { refreshIntervalMs: DAY_MS, timeoutMs: 60 * MINUTE_MS },
  // Singapore's national portal: ~920 pages of 100 with descriptions.
  MyCareersFuture: { refreshIntervalMs: DAY_MS, timeoutMs: 60 * MINUTE_MS },
  // ~1,250 search pages of 10.
  NHSJobs: { refreshIntervalMs: DAY_MS, timeoutMs: 60 * MINUTE_MS },
  TeachingVacancies: { refreshIntervalMs: DAY_MS, timeoutMs: 20 * MINUTE_MS },
  // Japan's public employment service: ~1.1M postings, ~23,000 pages; runs resume where they stopped.
  HelloWork: { refreshIntervalMs: DAY_MS, timeoutMs: 300 * MINUTE_MS },
  // Taiwan's open data: ~880 postal-area queries.
  TaiwanJobs: { refreshIntervalMs: DAY_MS, timeoutMs: 45 * MINUTE_MS },
  // Cornerstone OnDemand career sites: page token + regional job-search API, 200 postings a request.
  Cornerstone: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  // APEC (France, managers and professionals): ~100k offers via its search web service, 100 a request.
  APEC: { refreshIntervalMs: DAY_MS, timeoutMs: 60 * MINUTE_MS },
  // JazzHR career sites: job sitemap + one page per company (~7,500), re-read only when its postings change.
  JazzHR: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  // Employers' own career sites (JobPosting pages, a page a second, up to 150 a site): the 5-minute default cut every pass
  // short at the same first sites, and passes now repeat (2026-10-07).
  EmployerSites: { refreshIntervalMs: DAY_MS, timeoutMs: 90 * MINUTE_MS },
  // Organisations' own volunteer pages (schema.org JobPosting VOLUNTEER / volunteer Events): a page a second per site.
  // Open issues welcoming newcomers, from GitHub's search API: 18 languages x 2 labels x 2 pages at 7 s a request (no token) is about 8 minutes.
  GitHubProjects: { refreshIntervalMs: DAY_MS, timeoutMs: 90 * MINUTE_MS },
  // CareerPlug franchise/local-business jobs: sitemap + JobPosting pages; reads new or changed pages only
  // (at most CAREERPLUG_MAX_PAGES_PER_RUN a run, so the ~400k-posting backlog spreads over days).
  // 10 hours: at one page each 1.5 s (its 429 limit) that's ~24,000 pages a run; 3 hours read only ~7,200 (2026-10-07).
  CareerPlug: { refreshIntervalMs: DAY_MS, timeoutMs: 600 * MINUTE_MS },
  // Idealist nonprofit jobs (Algolia search, split under 1,000 hits per query).
  Idealist: { refreshIntervalMs: DAY_MS, timeoutMs: 30 * MINUTE_MS },
  // ApplicantPro / isolved career sites: 300-posting lists, split by state then city for big sites.
  ApplicantPro: { refreshIntervalMs: DAY_MS, timeoutMs: 150 * MINUTE_MS },
  // symplr (HealthcareSource) hospital and care-home sites: 10 postings per API page.
  Symplr: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  HealthcareSource: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  AppliTrack: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  // BrassRing career sites: a session per site, then 50 postings per search page.
  BrassRing: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  // Hireology career sites (sitemaps + JobPosting pages): ~30k pages on a first run, then only changed ones.
  Hireology: { refreshIntervalMs: DAY_MS, timeoutMs: 150 * MINUTE_MS },
  // PageUp career sites (universities, hospitals, councils): 100 postings per page.
  PageUp: { refreshIntervalMs: DAY_MS, timeoutMs: 90 * MINUTE_MS },
  // Jobvite career sites: 50 postings per search page.
  Jobvite: { refreshIntervalMs: DAY_MS, timeoutMs: 90 * MINUTE_MS },
  // ADP MyJobs career sites of larger employers: 100 requisitions per page, then each new job's page
  // (~45k on a first run; descriptions are cached for a month after).
  AdpMyJobs: { refreshIntervalMs: DAY_MS, timeoutMs: 180 * MINUTE_MS },
  // Careerjet's partner API: newest postings per US state/country, then rotating title x region queries (8,000 requests a run).
  Careerjet: { refreshIntervalMs: DAY_MS, timeoutMs: 180 * MINUTE_MS },
  // ~5,800 ADP Workforce Now career centers (most small): one or two requests each, 20 postings per page.
  AdpWorkforceNow: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  // Avature portals list 6-10 postings per page (NVA alone is ~250 pages).
  Avature: { refreshIntervalMs: DAY_MS, timeoutMs: 60 * MINUTE_MS },
  // AppliTrack districts' postings via K12JobSpot: ~48k, one API request each on the first run, then only new ones.
  K12JobSpot: { refreshIntervalMs: DAY_MS, timeoutMs: 150 * MINUTE_MS },
  // Chile's national job board: ~85 pages of its own offers and ~125 pages of 500 partner offers.
  ChileBNE: { refreshIntervalMs: DAY_MS, timeoutMs: 45 * MINUTE_MS },
  // France's public employment service (~900k offers): each département, split into date windows when over 3,150.
  FranceTravail: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  // Boards over Workday's 2,000-result cap are crawled facet by facet (Walmart alone is ~1,100 pages).
  Workday: { refreshIntervalMs: DAY_MS, timeoutMs: 120 * MINUTE_MS },
  Adzuna: { refreshIntervalMs: DAY_MS, timeoutMs: 20 * MINUTE_MS },
  // Keyword x location grids larger than one run; they resume through the HTTP cache.
  // The whole UK listing (~85k jobs, ~1,500 requests when split).
  Reed: { refreshIntervalMs: DAY_MS, timeoutMs: 90 * MINUTE_MS },
  USAJobs: { timeoutMs: 20 * MINUTE_MS },
  Jooble: { refreshIntervalMs: DAY_MS, timeoutMs: 25 * MINUTE_MS },
  JoobleV2: { refreshIntervalMs: DAY_MS, timeoutMs: 10 * MINUTE_MS },
  // A weekly full crawl takes ~9k requests (about 90 minutes); other days take minutes.
  Arbeitsagentur: { refreshIntervalMs: DAY_MS, timeoutMs: 150 * MINUTE_MS },
  HackerNewsWhoIsHiring: { refreshIntervalMs: DAY_MS },
};

// Components that hit the same site share a lane so they never run concurrently.
const SHARED_HOST_LANE_PREFIXES = [
  'RemoteOK', 'WeWorkRemotely', 'BioSpace', 'Pharmiweb', 'DevNetJobs', 'Idealist', 'CharityJob', 'BuiltIn', 'Jooble', 'GlobalJobs', 'Workable',
];

export function getComponentLane(name: string): string {
  return SHARED_HOST_LANE_PREFIXES.find((prefix) => name.startsWith(prefix)) ?? name;
}

// Sources switched off for technical reasons (the upstream stopped serving jobs); delete an entry to
// scrape again. Sources we may not use at all are in BLOCKED_SOURCES (SourceCompliance.ts) instead.
export const DISABLED_COMPONENTS: Record<string, string> = {};

// Open Source for Good scrapes ONLY GitHubProjects by default: the job-board scrapers copied from Job Search for Good stay off.
// SCRAPE_ONLY_COMPONENTS=Greenhouse,Workday scrapes just those; everything else loads from cache.
export const SCRAPE_ONLY_COMPONENTS = new Set(
  String(process.env.SCRAPE_ONLY_COMPONENTS ?? 'GitHubProjects').split(',').map((name) => name.trim()).filter(Boolean),
);

export function getDisabledReason(name: string): string | undefined {
  const blocked = getBlockedSource(name);
  if (blocked) return `blocked (${blocked.kind}): ${blocked.reason}`;
  const paused = getPausedSource(name);
  if (paused) return `paused while its terms are checked: ${paused.reason}`;
  if (DISABLED_COMPONENTS[name]) return DISABLED_COMPONENTS[name];
  if (SCRAPE_ONLY_COMPONENTS.size > 0 && !SCRAPE_ONLY_COMPONENTS.has(name)) return 'not listed in SCRAPE_ONLY_COMPONENTS';
  return undefined;
}
