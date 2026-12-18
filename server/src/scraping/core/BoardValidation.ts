import { readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { fetchAshbyOrgJobs } from '../miscScrapers/AshbyAPI.js';
import { fetchGreenhouseBoard } from '../miscScrapers/GreenhouseAPI.js';
import { fetchLeverBoard } from '../miscScrapers/LeverAPI.js';
import { fetchBreezyBoard } from '../ats/BreezyAPI.js';
import { fetchPaylocityBoard } from '../ats/PaylocityAPI.js';
import { fetchPersonioBoard } from '../ats/PersonioAPI.js';
import { fetchRecruiteeBoard } from '../ats/RecruiteeAPI.js';
import { fetchTeamtailorBoard } from '../ats/TeamtailorAPI.js';
import { fetchIcimsFirstPage, isPublicIcimsHost, normalizeIcimsHost } from '../ats/ICimsAPI.js';
import { fetchOracleFirstPage, isProductionOracleHost, parseBoard as parseOracleBoardLine } from '../ats/OracleRecruitingAPI.js';
import { fetchWorkableBoard } from '../ats/WorkableAPI.js';
import { fetchBrassRingFirstPage } from '../ats/BrassRingAPI.js';
import { fetchCornerstoneFirstPage } from '../ats/CornerstoneAPI.js';
import { fetchAdpMyJobsFirstPage } from '../ats/AdpMyJobsAPI.js';
import { fetchAdpWorkforceNowFirstPage } from '../ats/AdpWorkforceNowAPI.js';
import { DEFAULT_PHENOM_SITES, fetchPhenomFirstPage } from '../ats/PhenomAPI.js';
import { fetchPageUpFirstPage, parsePageUpSiteLine } from '../ats/PageUpAPI.js';
import { DEFAULT_TALEO_SITES, fetchTaleoFirstPage, STANDARD_PORTAL } from '../ats/TaleoAPI.js';
import { fetchSymplrFirstPage } from '../ats/SymplrAPI.js';
import { fetchHealthcareSourceFirstPage } from '../ats/HealthcareSourceAPI.js';
import { fetchAppliTrackFirstPage } from '../ats/AppliTrackAPI.js';
import { fetchApplicantProFirstPage } from '../ats/ApplicantProAPI.js';
import { fetchSuccessFactorsFirstPage } from '../ats/SuccessFactorsAPI.js';
import { fetchWorkdayFirstPage, parseWorkdayBoardLine } from '../ats/WorkdayAPI.js';
import { readPlatformDiscoveryLines } from './CompanySlugDiscovery.js';
import { checkRobots, contentSignalsFor } from './httpCache/RobotsPolicy.js';
import { scraperFetch } from './httpCache/ScraperHttpCache.js';
import { isMiddlemanEmployer } from './MiddlemanEmployers.js';
import { classifyTermsText, extractTermsLinks, verdictFor } from './pageSignals/EmployerTerms.js';
import { readPageDirectives } from './pageSignals/PageDirectives.js';
import { readJobPage } from './pageSignals/PageSignalsCheck.js';
import { HttpStatusError, type NormalizedPortalJob } from './PortalIngestionUtils.js';
import { runTreating403AsPerResource } from './ScrapeRunContext.js';
import { getBlockedSource, getEmployerBlock, getPausedSource } from './SourceCompliance.js';
import { fetchTermsDocument } from './terms/TermsDocuments.js';
import { SOURCE_TERMS } from './terms/SourceTerms.js';

// Checks candidate boards before they go into server/data/ats-discovery/<platform>.txt: each is read
// through the platform's own scraper code (scraperFetch: robots.txt, pacing, our User-Agent), and one of
// its job pages through the page checks (noindex, Content-Signal, the employer's terms). See
// boardValidationCli.ts for how to run it.

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const DISCOVERY_DIR = process.env.ATS_DISCOVERY_DIR?.trim() || path.resolve(moduleDir, '../../../data/ats-discovery');

interface Platform {
  /** The component name in SourceTerms.ts / SourceCompliance.ts. */
  component: string;
  /** The board's jobs, or (for platforms read a page at a time) its first page and the total it reports. */
  fetchBoard: (slug: string, name?: string) => Promise<NormalizedPortalJob[] | { jobs: NormalizedPortalJob[]; total: number }>;
  /** Board names are case-sensitive (and keep dots): CompanySlugDiscovery's EXACT_SLUG_PLATFORMS. */
  exact?: boolean;
  /** Reads a candidate line when boards need more than a slug (Workday: tenant|wdN|site). */
  parse?: (line: string) => Candidate | null;
  /** The discovery file's lines need an employer name (the scraper skips lines without one). */
  named?: boolean;
  /** Why a board that reads fine adds nothing new (its jobs come through another board we scrape), else null. */
  coveredBy?: (slug: string) => Promise<string | null>;
}

/**
 * A Workday candidate: `tenant|wdN|site[|Name]` (workday.txt's format) or a myworkdayjobs.com job or board
 * URL. The slug is `tenant|wdN|site`, so a board line is `slug|Name`; boards are keyed by tenant.
 */
export function parseWorkdayCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const url = trimmed.match(/^(?:https?:\/\/)?([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com\/(?:[a-z]{2}-[A-Z]{2}\/)?([A-Za-z0-9_-]+)/i);
  if (url) return { slug: `${url[1].toLowerCase()}|${url[2].toLowerCase()}|${url[3]}` };
  const board = parseWorkdayBoardLine(trimmed);
  if (!board || !/^[a-z0-9-]{1,100}$/i.test(board.tenant) || !/^[A-Za-z0-9_-]{1,100}$/.test(board.site)) return null;
  const slug = `${board.tenant.toLowerCase()}|${board.wdN}|${board.site}`;
  return board.name ? { slug, name: board.name } : { slug };
}

/**
 * An iCIMS candidate: `host[|Name]` (icims.txt's format, host without .icims.com) or an icims.com URL.
 * Staff, new-hire and student portals are refused: the public can't apply there.
 */
export function parseIcimsCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const url = trimmed.match(/^(?:https?:\/\/)?([a-z0-9-]+)\.icims\.com(?:[/?#]|$)/i);
  const bar = trimmed.indexOf('|');
  const host = normalizeIcimsHost(url ? url[1] : bar < 0 ? trimmed : trimmed.slice(0, bar));
  if (!/^[a-z0-9][a-z0-9-]{0,99}$/.test(host) || !isPublicIcimsHost(host) || NOT_ICIMS_BOARDS.has(host) || /^www\d*$/.test(host)) return null;
  const name = url || bar < 0 ? '' : trimmed.slice(bar + 1).trim();
  return name ? { slug: host, name } : { slug: host };
}

/** iCIMS's own hosts, not a customer's career site. */
const NOT_ICIMS_BOARDS = new Set(['www', 'community', 'developer', 'help', 'support', 'status', 'login', 'api', 'cdn']);

/**
 * An Oracle Recruiting Cloud candidate: `host|dc|site[|Name]` (oracle.txt's format) or a CandidateExperience
 * URL ({host}.fa.{dc}.oraclecloud.com/hcmUI/CandidateExperience/en/sites/{site}; a host without a dc, like JPMorgan
 * Chase's jpmc.fa.oraclecloud.com, takes the dc "-"). Like Workday, boards are
 * keyed by tenant (host). Development, test and demo tenants are refused.
 */
export function parseOracleCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const url = trimmed.match(/^(?:https?:\/\/)?([a-z0-9-]+)\.fa\.(?:([a-z0-9]+)\.)?oraclecloud\.com\/hcmUI\/CandidateExperience\/(?:[a-z]{2}(?:-[a-z]{2})?\/)?sites\/([A-Za-z0-9_-]+)/i);
  const board = url ? { host: url[1].toLowerCase(), dc: (url[2] ?? '-').toLowerCase(), site: url[3] } : parseOracleBoardLine(trimmed);
  if (!board || !/^[a-z0-9-]{1,100}$/.test(board.host) || !/^(?:[a-z0-9]{1,20}|-)$/.test(board.dc) || !/^[A-Za-z0-9_-]{1,100}$/.test(board.site)) return null;
  if (!isProductionOracleHost(board.host)) return null;
  const slug = `${board.host}|${board.dc}|${board.site}`;
  return 'name' in board && board.name ? { slug, name: board.name } : { slug };
}

/**
 * A symplr (HealthcareSource) candidate: `client[|Name]` (symplr.txt's format) or a {client}.hcshiring.com URL.
 * symplr's own hosts are refused.
 */
export function parseSymplrCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const url = trimmed.match(/^(?:https?:\/\/)?([a-z0-9-]+)\.hcshiring\.com(?:[/?#]|$)/i);
  const bar = trimmed.indexOf('|');
  const client = (url ? url[1] : bar < 0 ? trimmed : trimmed.slice(0, bar)).trim().toLowerCase();
  if (!/^[a-z0-9][a-z0-9-]{0,99}$/.test(client) || NOT_SYMPLR_BOARDS.has(client)) return null;
  const name = url || bar < 0 ? '' : trimmed.slice(bar + 1).trim();
  return name ? { slug: client, name } : { slug: client };
}

const NOT_SYMPLR_BOARDS = new Set(['www', 'app', 'api', 'help', 'support', 'status', 'login', 'demo', 'test', 'cdn']);

/**
 * A HealthcareSource Position Manager site: `client[|Name]` (healthcaresource.txt's format) or a
 * pm.healthcaresource.com/CS/{client} URL; the site's own paths (Content, Onboarding) and a client's internal-candidate
 * portal ({client}_i: Bryan Health, Emerson, Northeastern Vermont) are refused.
 */
export function parseHealthcareSourceCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const url = /healthcaresource\.com/i.test(trimmed) ? trimmed.match(/pm\.healthcaresource\.com\/cs\/+([a-z0-9_-]+)/i) : null;
  if (/healthcaresource\.com/i.test(trimmed) && !url) return null;
  const bar = trimmed.indexOf('|');
  const client = (url ? url[1] : bar < 0 ? trimmed : trimmed.slice(0, bar)).trim().toLowerCase();
  if (!/^[a-z0-9_-]{2,60}$/.test(client) || /_i$/.test(client) || ['content', 'build', 'onboarding', 'api', 'scripts'].includes(client)) return null;
  const name = url || bar < 0 ? '' : trimmed.slice(bar + 1).trim();
  return name ? { slug: client, name } : { slug: client };
}

/**
 * A BrassRing candidate: `partnerid|siteid[|Name]` (brassring.txt's format) or a sjobs.brassring.com search URL
 * (…/TGnewUI/Search/Home/Home?partnerid=…&siteid=…). Only the default host: every listed site is on it, and the
 * scraper's lines carry another host after the name, which a checked line can't.
 */
export function parseBrassRingCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  if (/brassring\.com/i.test(trimmed)) {
    if (!/^(?:https?:\/\/)?sjobs\.brassring\.com\//i.test(trimmed)) return null;
    const partner = trimmed.match(/[?&](?:amp;)?partnerid=(\d+)/i)?.[1];
    const site = trimmed.match(/[?&](?:amp;)?siteid=(\d+)/i)?.[1];
    return partner && site ? { slug: `${partner}|${site}` } : null;
  }
  const [partner, site, ...rest] = trimmed.split('|').map((part) => part.trim());
  if (!/^\d{1,9}$/.test(partner ?? '') || !/^\d{1,9}$/.test(site ?? '')) return null;
  const name = rest.join(' ').trim();
  return name ? { slug: `${partner}|${site}`, name } : { slug: `${partner}|${site}` };
}

/** An ADP Workforce Now career center: `cid[|Name]` (adp-workforcenow.txt's format) or a recruitment.html?cid= URL. */
export function parseAdpWorkforceNowCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const url = /workforcenow\.adp\.com/i.test(trimmed) ? trimmed.match(/[?&](?:amp;)?cid=([0-9a-f-]{36})/i) : null;
  const bar = trimmed.indexOf('|');
  const cid = (url ? url[1] : bar < 0 ? trimmed : trimmed.slice(0, bar)).trim().toLowerCase();
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(cid)) return null;
  const name = url || bar < 0 ? '' : trimmed.slice(bar + 1).trim();
  return name ? { slug: cid, name } : { slug: cid };
}

/** An ADP MyJobs site: `site[|Name]` (adp-myjobs.txt's format) or a myjobs.adp.com/{site}/cx URL. */
export function parseAdpMyJobsCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const url = trimmed.match(/myjobs\.adp\.com\/([a-z0-9_-]+)(?:[/?#]|$)/i);
  if (/adp\.com/i.test(trimmed) && !url) return null;
  const bar = trimmed.indexOf('|');
  const site = (url ? url[1] : bar < 0 ? trimmed : trimmed.slice(0, bar)).trim().toLowerCase();
  if (!/^[a-z0-9_-]{2,100}$/.test(site) || ['cx', 'api', 'public', 'login'].includes(site)) return null;
  const name = url || bar < 0 ? '' : trimmed.slice(bar + 1).trim();
  return name ? { slug: site, name } : { slug: site };
}

/**
 * An AppliTrack school-district site: `district[|Name[|Place]]` (applitrack.txt's format: the place, "Ashland, Oregon", is
 * where its jobs are) or a www.applitrack.com/{district}/onlineapp URL. Frontline's test hosts (qa4...) are refused.
 */
export function parseAppliTrackCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  if (/applitrack\.com/i.test(trimmed)) {
    const url = trimmed.match(/^(?:https?:\/\/)?(?:www\.)?applitrack\.com\/([a-z0-9_-]+)\/onlineapp/i);
    return url ? { slug: url[1].toLowerCase() } : null;
  }
  const [district, ...rest] = trimmed.split('|').map((part) => part.trim());
  if (!/^[a-z0-9_-]{2,60}$/i.test(district)) return null;
  // Name and place stay together: the line written back is district|Name|Place.
  const name = rest.filter(Boolean).join('|');
  return name ? { slug: district.toLowerCase(), name } : { slug: district.toLowerCase() };
}

/**
 * An isolved career site (the ApplicantPro platform on isolved's domains): `host[|Name]` (isolvedhire.txt's format, the
 * host on isolvedhire.com, applicantpool.com or recruitpro.com) or a URL on one. The `feeds.` hosts are the sitemaps.
 */
export function parseIsolvedCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const bar = trimmed.indexOf('|');
  const head = (bar < 0 ? trimmed : trimmed.slice(0, bar)).trim();
  const host = head.match(/^(?:https?:\/\/)?([a-z0-9][a-z0-9-]*\.(?:isolvedhire|applicantpool|recruitpro)\.com)(?:[/?#]|$)/i)?.[1]?.toLowerCase();
  if (!host || /^(?:feeds|www|api|admin)\./.test(host)) return null;
  const name = bar < 0 || /^https?:/i.test(head) ? '' : trimmed.slice(bar + 1).trim();
  return name ? { slug: host, name } : { slug: host };
}

/**
 * A SuccessFactors career site ("Recruiting Marketing": its own host or *.jobs2web.com): `host|Name` (successfactors.txt's
 * format) or a URL on it. The classic portal (career*.successfactors.com) disallows crawling and is refused.
 */
export function parseSuccessFactorsCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const bar = trimmed.indexOf('|');
  const head = (bar < 0 ? trimmed : trimmed.slice(0, bar)).trim();
  const host = head.replace(/^https?:\/\//i, '').split(/[/?#]/)[0].toLowerCase();
  if (!/^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/.test(host) || /(?:^|\.)successfactors\.(?:com|eu)$/.test(host)) return null;
  const name = bar < 0 ? '' : trimmed.slice(bar + 1).trim();
  return name ? { slug: host, name } : { slug: host };
}

/** A PageUp portal: `id/portal/lang[|Name]` (pageup.txt's format) or a careers.pageuppeople.com URL; internal and test portals refused. */
export function parsePageUpCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const url = trimmed.match(/careers\.pageuppeople\.com\/(\d+\/[a-z]+\/[a-z]{2}(?:-[a-z]{2})?)(?:[/?#]|$)/i);
  const site = parsePageUpSiteLine(url ? url[1] : trimmed);
  return site ? (site.name && !url ? { slug: site.path, name: site.name } : { slug: site.path }) : null;
}

/**
 * A Taleo career section: `tenant|portal[|Name]` (taleo.txt's format), or a {tenant}.taleo.net URL, which takes the
 * standard portal number most tenants answer (TaleoAPI.ts).
 */
export function parseTaleoCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const url = trimmed.match(/^(?:https?:\/\/)?([a-z0-9-]+)\.taleo\.net(?:[/?#]|$)/i);
  if (url) return /^(?:www|tbe|chp|ch|tas)$/i.test(url[1]) ? null : { slug: `${url[1].toLowerCase()}|${STANDARD_PORTAL}` };
  const [tenant, portal, ...rest] = trimmed.split('|').map((part) => part.trim());
  if (!/^[a-z0-9-]{2,60}$/i.test(tenant ?? '') || !/^\d{3,12}$/.test(portal ?? '')) return null;
  const name = rest.join(' ').trim();
  return name ? { slug: `${tenant.toLowerCase()}|${portal}`, name } : { slug: `${tenant.toLowerCase()}|${portal}` };
}

function fetchTaleoCandidate(slug: string, name?: string) {
  const [tenant, portal] = slug.split('|');
  return fetchTaleoFirstPage(tenant, portal, name);
}

/**
 * A Cornerstone OnDemand career site: `tenant|siteId[|Name]` (cornerstone.txt's format), or a {tenant}.csod.com URL, which
 * takes the site its path names, else site 1 (most tenants' only public site). Cornerstone's own hosts are refused.
 */
export function parseCornerstoneCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const url = trimmed.match(/^(?:https?:\/\/)?([a-z0-9-]+)\.csod\.com(?:\/ux\/ats\/careersite\/(\d+))?(?:[/?#]|$)/i);
  if (url) return NOT_CORNERSTONE_BOARDS.has(url[1].toLowerCase()) ? null : { slug: `${url[1].toLowerCase()}|${url[2] ?? '1'}` };
  const [tenant, siteId, ...rest] = trimmed.split('|').map((part) => part.trim());
  if (!/^[a-z0-9-]{1,60}$/i.test(tenant ?? '') || !/^\d{1,6}$/.test(siteId ?? '') || NOT_CORNERSTONE_BOARDS.has(tenant.toLowerCase())) return null;
  const name = rest.join(' ').trim();
  const slug = `${tenant.toLowerCase()}|${siteId}`;
  return name ? { slug, name } : { slug };
}

const NOT_CORNERSTONE_BOARDS = new Set(['www', 'api', 'help', 'support', 'status', 'login', 'cdn', 'stage', 'pilot', 'demo', 'test']);

function fetchCornerstoneCandidate(slug: string, name?: string) {
  const [tenant, siteId] = slug.split('|');
  // Without a name the board check reads the site and asks for one (the platform is `named`).
  return fetchCornerstoneFirstPage({ tenant, siteId, name: name ?? '' });
}

/** A Phenom career site: `host|locale[|Name]` (phenom.txt's format), its locale the job pages' path ("us/en", "global/en"). */
export function parsePhenomCandidate(line: string): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const [host, locale, ...rest] = trimmed.split('|').map((part) => part.trim());
  if (!/^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/i.test(host ?? '') || !/^[a-z]{2,6}\/[a-z]{2}$/i.test(locale ?? '')) return null;
  const slug = `${host.toLowerCase()}|${locale.toLowerCase()}`;
  const name = rest.join(' ').trim();
  return name ? { slug, name } : { slug };
}

// The addresses each checked Phenom site's jobs apply through, for phenomCoveredBy.
const phenomApplies = new Map<string, string[]>();

async function fetchPhenomCandidate(slug: string, name?: string) {
  const [host, locale] = slug.split('|');
  const first = await fetchPhenomFirstPage(host, locale, name);
  // Some sites' search data carries no apply link, or mostly its own (Cigna's and Thermo Fisher's, 2026-10-10: both passed,
  // though their jobs apply through Workday sites we list): then the links on five of its job pages, spread over the list,
  // say where they apply.
  const spread = [0, 0.25, 0.5, 0.75, 1].map((at) => first.jobs[Math.min(first.jobs.length - 1, Math.floor(at * (first.jobs.length - 1)))]);
  const pages = [...new Set(spread.filter(Boolean).map((job) => job.sourceUrl))];
  const boardLinks = first.applyUrls.filter((url) => applyBoard(url) !== null).length;
  const decides = boardLinks > 0 && boardLinks >= first.applyUrls.length / 2;
  phenomApplies.set(slug, decides ? first.applyUrls : await applyLinksOnPages(pages));
  return { jobs: first.jobs, total: first.total };
}

/** Links on these pages into a platform we scrape (applyBoard knows it), each once. */
async function applyLinksOnPages(urls: string[]): Promise<string[]> {
  const found = new Set<string>();
  for (const url of urls) {
    try {
      const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(45_000) }, { noStore: true });
      if (!response.ok) continue;
      for (const link of applyLinksIn(await response.text())) found.add(link);
    } catch {
      // A page that can't be read says nothing.
    }
  }
  return [...found];
}

/** The page's links into a platform we scrape (Workday, Taleo, Oracle, iCIMS). */
export function applyLinksIn(html: string): string[] {
  const links = html.match(/https?:\/\/[a-z0-9.-]+\.(?:myworkdayjobs\.com|myworkdaysite\.com|taleo\.net|oraclecloud\.com|icims\.com)\/[^"'\s<>\\]*/gi) ?? [];
  return [...new Set(links.map((link) => link.replace(/&amp;/g, '&')))].filter((link) => applyBoard(link) !== null);
}

/** The board an apply link belongs to, on a platform we scrape: [platform, the slug its list keys it by]; null otherwise. */
export function applyBoard(url: string): [string, string] | null {
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  const host = parsed.hostname.toLowerCase();
  const workdayHost = host.match(/^([a-z0-9-]+)\.wd\d+\.myworkdayjobs\.com$/);
  if (workdayHost) return ['workday', workdayHost[1]];
  // Workday's other front end names the tenant in the path: wd5.myworkdaysite.com/recruiting/{tenant}/{site}/...
  const workdaySite = /^wd\d+\.myworkdaysite\.com$/.test(host) ? parsed.pathname.match(/^\/(?:[a-z]{2}-[A-Z]{2}\/)?recruiting\/([^/]+)\//) : null;
  if (workdaySite) return ['workday', workdaySite[1].toLowerCase().replace(/_/g, '-')];
  const taleo = host.match(/^([a-z0-9-]+)\.taleo\.net$/);
  if (taleo) return ['taleo', taleo[1]];
  const oracle = host.match(/^([a-z0-9-]+)\.fa\.(?:[a-z0-9]+\.)?oraclecloud\.com$/);
  if (oracle) return ['oracle', oracle[1]];
  const icims = host.match(/^([a-z0-9-]+)\.icims\.com$/);
  if (icims) return ['icims', icims[1]];
  return null;
}

/**
 * A Phenom site listed in the scraper's defaults, or whose jobs apply mostly through boards on a platform we scrape: not
 * a site to add (its jobs come through those boards, or should: Workday, Taleo, Oracle, iCIMS).
 */
export function phenomCoveredBy(slug: string, applyUrls = phenomApplies.get(slug) ?? [], listed: (platform: string) => Set<string> = listedSlugs): string | null {
  const host = slug.split('|')[0];
  if (DEFAULT_PHENOM_SITES.some((site) => site.host === host)) return 'listed in PhenomAPI.ts';
  const boards = applyUrls.map(applyBoard).filter((board): board is [string, string] => board !== null);
  if (boards.length === 0 || boards.length < applyUrls.length / 2) return null;
  const unique = [...new Map(boards.map(([platform, board]) => [`${platform}:${board}`, [platform, board] as const])).values()];
  const lists = new Map<string, Set<string>>();
  const unlisted = unique.filter(([platform, board]) => {
    if (!lists.has(platform)) lists.set(platform, listed(platform));
    return !lists.get(platform)!.has(board);
  });
  const named = unique.map(([platform, board]) => `${platform} ${board}`).join(', ');
  return unlisted.length === 0 ? `applies through ${named}, which we scrape`
    : `applies through ${named}: check ${unlisted.map(([platform, board]) => `${platform} ${board}`).join(', ')} there instead`;
}

/**
 * phenomCoveredBy, leaving out the Workday boards whose jobs API robots.txt disallows: there the Phenom site is how the
 * employer's jobs may be read (Bon Secours Mercy Health's easyservice sites, 2026-10-04).
 */
async function phenomCoveredByReadable(slug: string): Promise<string | null> {
  const applyUrls = phenomApplies.get(slug) ?? [];
  const readable: string[] = [];
  for (const url of applyUrls) {
    let parsed: URL;
    try {
      parsed = new URL(url);
    } catch {
      continue;
    }
    const site = /^wd\d+\.myworkdaysite\.com$/i.test(parsed.hostname) ? parsed.pathname.match(/recruiting\/([^/]+)\/([^/]+)\//) : null;
    // A myworkdaysite.com link's board is read on the tenant's myworkdayjobs.com host.
    const page = site ? new URL(`https://${site[1].replace(/_/g, '-')}.${parsed.hostname.split('.')[0]}.myworkdayjobs.com/${site[2]}/job/x`) : parsed;
    // What the Workday scraper reads is the board's jobs API (/wday/cxs/{tenant}/{site}/jobs), not its pages: that is the
    // address robots.txt has to allow. Thermo Fisher's disallows its career pages, not the API we read them through, so
    // its Phenom site passed as the way in while its Workday board was already listed (2026-10-10).
    const tenant = page.hostname.split('.')[0];
    const boardSite = page.pathname.split('/').filter(Boolean).find((part) => !/^[a-z]{2}-[A-Z]{2}$/.test(part));
    const api = boardSite ? new URL(`https://${page.hostname}/wday/cxs/${tenant.replace(/-/g, '_')}/${boardSite}/jobs`) : page;
    if (applyBoard(url)?.[0] !== 'workday' || (await checkRobots(api)).allowed) readable.push(url);
  }
  // Only blocked boards behind it: nothing covers the site.
  if (applyUrls.length > 0 && readable.length === 0) return null;
  return phenomCoveredBy(slug, readable.length > 0 ? readable : applyUrls);
}

function fetchBrassRingCandidate(slug: string, name?: string) {
  const [partner, site] = slug.split('|');
  return fetchBrassRingFirstPage(partner, site, name);
}

function fetchOracleCandidate(slug: string, name?: string) {
  const [host, dc, site] = slug.split('|');
  return fetchOracleFirstPage({ host, dc, site, ...(name ? { name } : {}) });
}

function fetchWorkdayCandidate(slug: string, name?: string) {
  const [tenant, wdN, site] = slug.split('|');
  return fetchWorkdayFirstPage({ tenant, wdN, site, name });
}

export const PLATFORMS: Record<string, Platform> = {
  greenhouse: { component: 'Greenhouse', fetchBoard: (slug, name) => fetchGreenhouseBoard(slug, name) },
  lever: { component: 'Lever', fetchBoard: fetchLeverBoard, exact: true },
  ashby: { component: 'Ashby', fetchBoard: fetchAshbyOrgJobs, exact: true },
  workable: { component: 'Workable', fetchBoard: fetchWorkableBoard },
  breezy: { component: 'Breezy', fetchBoard: fetchBreezyBoard },
  recruitee: { component: 'Recruitee', fetchBoard: fetchRecruiteeBoard },
  teamtailor: { component: 'Teamtailor', fetchBoard: fetchTeamtailorBoard },
  personio: { component: 'Personio', fetchBoard: fetchPersonioBoard },
  paylocity: { component: 'Paylocity', fetchBoard: fetchPaylocityBoard },
  workday: { component: 'Workday', fetchBoard: fetchWorkdayCandidate, exact: true, parse: parseWorkdayCandidate },
  icims: { component: 'iCIMS', fetchBoard: fetchIcimsFirstPage, parse: parseIcimsCandidate },
  oracle: { component: 'OracleRecruiting', fetchBoard: fetchOracleCandidate, exact: true, parse: parseOracleCandidate },
  symplr: { component: 'Symplr', fetchBoard: fetchSymplrFirstPage, parse: parseSymplrCandidate, named: true },
  healthcaresource: { component: 'HealthcareSource', fetchBoard: fetchHealthcareSourceFirstPage, parse: parseHealthcareSourceCandidate, named: true },
  brassring: { component: 'BrassRing', fetchBoard: fetchBrassRingCandidate, exact: true, parse: parseBrassRingCandidate, named: true },
  'adp-workforcenow': { component: 'AdpWorkforceNow', fetchBoard: fetchAdpWorkforceNowFirstPage, parse: parseAdpWorkforceNowCandidate },
  'adp-myjobs': { component: 'AdpMyJobs', fetchBoard: fetchAdpMyJobsFirstPage, parse: parseAdpMyJobsCandidate },
  pageup: { component: 'PageUp', fetchBoard: fetchPageUpFirstPage, parse: parsePageUpCandidate },
  applitrack: { component: 'AppliTrack', fetchBoard: fetchAppliTrackFirstPage, parse: parseAppliTrackCandidate, named: true },
  isolvedhire: { component: 'ApplicantPro', fetchBoard: fetchApplicantProFirstPage, parse: parseIsolvedCandidate, named: true },
  successfactors: { component: 'SuccessFactors', fetchBoard: fetchSuccessFactorsFirstPage, parse: parseSuccessFactorsCandidate, named: true },
  taleo: {
    component: 'Taleo', fetchBoard: fetchTaleoCandidate, parse: parseTaleoCandidate, named: true,
    coveredBy: async (slug) => (DEFAULT_TALEO_SITES.some((site) => site.tenant === slug.split('|')[0]) ? 'listed in TaleoAPI.ts' : null),
  },
  phenom: { component: 'Phenom', fetchBoard: fetchPhenomCandidate, parse: parsePhenomCandidate, named: true, coveredBy: phenomCoveredByReadable },
  cornerstone: { component: 'Cornerstone', fetchBoard: fetchCornerstoneCandidate, parse: parseCornerstoneCandidate, named: true },
};

/** A candidate line read the platform's way. */
export function parseCandidateFor(platform: string, line: string): Candidate | null {
  const entry = PLATFORMS[platform];
  return entry?.parse ? entry.parse(line) : parseCandidate(line, Boolean(entry?.exact));
}

export interface Candidate {
  slug: string;
  name?: string;
}

/** `slug` or `slug|Employer Name`; null for blank lines and comments. */
export function parseCandidate(line: string, exact = false): Candidate | null {
  const trimmed = line.trim();
  if (!trimmed || trimmed.startsWith('#')) return null;
  const bar = trimmed.indexOf('|');
  const rawSlug = (bar < 0 ? trimmed : trimmed.slice(0, bar)).trim();
  const slug = exact ? rawSlug : rawSlug.toLowerCase();
  // `eu:` marks a board in Lever's EU region (jobs.eu.lever.co).
  if (!/^(?:eu:)?[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/.test(slug)) return null;
  const name = bar < 0 ? '' : trimmed.slice(bar + 1).trim();
  return name ? { slug, name } : { slug };
}

function slugOfLine(line: string): string {
  return line.split('|', 1)[0].trim().toLowerCase();
}

/**
 * Inserts board lines into a discovery file's text, each under its provenance comment, at its place in
 * the file's (case-insensitive) sorted order. Boards already listed are left out.
 */
export function insertBoardLines(text: string, entries: Array<{ line: string; comment: string }>): string {
  const lines = text.split('\n');
  const trailingNewline = lines.length > 0 && lines[lines.length - 1] === '';
  if (trailingNewline) lines.pop();
  const listed = new Set(lines.filter((line) => line.trim() && !line.startsWith('#')).map(slugOfLine));
  for (const entry of entries) {
    const slug = slugOfLine(entry.line);
    if (listed.has(slug)) continue;
    listed.add(slug);
    let at = lines.findIndex((line) => line.trim() && !line.startsWith('#') && slugOfLine(line) > slug);
    if (at < 0) {
      at = lines.length;
    } else {
      // Above any comment lines that belong to the next board.
      while (at > 0 && lines[at - 1].startsWith('#')) at -= 1;
    }
    lines.splice(at, 0, entry.comment.startsWith('#') ? entry.comment : `# ${entry.comment}`, entry.line);
  }
  return lines.join('\n') + (trailingNewline ? '\n' : '');
}

export type Verdict = 'pass' | 'listed' | 'refused-platform' | 'missing' | 'empty' | 'error' | 'middleman' | 'employer-blocked' | 'page-failed';

export interface BoardCheck {
  candidate: Candidate;
  verdict: Verdict;
  jobs: number;
  employer: string;
  sampleUrl?: string;
  detail: string;
}

/** Why a platform can't take new boards, or null when it can. */
export function platformRefusal(platform: string): string | null {
  const entry = PLATFORMS[platform];
  if (!entry) return `no board check for "${platform}" (supported: ${Object.keys(PLATFORMS).join(', ')})`;
  const blocked = getBlockedSource(entry.component);
  if (blocked) return `${entry.component} is in BLOCKED_SOURCES: ${blocked.reason}`;
  const paused = getPausedSource(entry.component);
  if (paused) return `${entry.component} is paused (PAUSED_SOURCES)`;
  if (!Object.hasOwn(SOURCE_TERMS, entry.component)) return `${entry.component} has no terms review in SourceTerms.ts`;
  return null;
}

export function listedSlugs(platform: string): Set<string> {
  return new Set(readPlatformDiscoveryLines(platform).map(slugOfLine));
}

/** What one job page says: null when it may be listed, else why not. */
async function pageProblem(url: string): Promise<string | null> {
  const read = await runTreating403AsPerResource(() => readJobPage(url, true));
  if (read.outcome !== 'ok') return `job page ${read.outcome}${read.detail ? ` (${read.detail})` : ''}`;
  const directives = readPageDirectives(read.xRobotsTag, read.html);
  if (directives.noindex) return 'job page is noindex';
  const signals = contentSignalsFor(new URL(read.finalUrl));
  if (signals?.search === false) return 'Content-Signal search=no';
  for (const link of extractTermsLinks(read.html, read.finalUrl)) {
    try {
      const finding = classifyTermsText((await fetchTermsDocument(link.href, 'html', false, { quiet: true })).text);
      if (verdictFor(finding) === 'block') return `terms "${link.label}" ${link.href}: ${finding?.category} "${(finding?.clause ?? '').slice(0, 160)}"`;
    } catch {
      // An unreadable terms page isn't evidence against our use; the server's page checks retry it.
    }
  }
  return null;
}

export async function checkBoard(platform: string, candidate: Candidate, listed: Set<string>): Promise<BoardCheck> {
  const entry = PLATFORMS[platform];
  const result = (verdict: Verdict, detail: string, extra: Partial<BoardCheck> = {}): BoardCheck =>
    ({ candidate, verdict, jobs: 0, employer: candidate.name ?? '', detail, ...extra });
  const refusal = platformRefusal(platform);
  if (refusal) return result('refused-platform', refusal);
  if (listed.has(slugOfLine(candidate.slug))) return result('listed', 'already in the discovery file');

  let jobs: NormalizedPortalJob[];
  let total: number;
  try {
    const read = await runTreating403AsPerResource(() => entry.fetchBoard(candidate.slug, candidate.name));
    jobs = Array.isArray(read) ? read : read.jobs;
    total = Array.isArray(read) ? read.length : read.total;
  } catch (error) {
    // 422: Workday's answer for a tenant that isn't on this wdN host.
    if (error instanceof HttpStatusError && [401, 403, 404, 410, 422].includes(error.status)) return result('missing', `HTTP ${error.status}`);
    return result('error', String((error as Error)?.message ?? error).slice(0, 200));
  }
  const employer = candidate.name || jobs.find((job) => job.company)?.company || '';
  const sampleUrl = jobs.find((job) => job.sourceUrl)?.sourceUrl;
  const found = { jobs: total, employer, sampleUrl };
  if (jobs.length === 0) return result('empty', 'no open jobs', found);
  if (entry.named && !employer.trim()) return result('error', 'needs an employer name (slug|Name)', found);
  const covered = entry.coveredBy ? await entry.coveredBy(candidate.slug) : null;
  if (covered) return result('listed', covered, found);
  if (isMiddlemanEmployer(employer)) return result('middleman', `${employer} is in data/middlemen.txt`, found);
  const block = sampleUrl ? getEmployerBlock(entry.component, sampleUrl) : undefined;
  if (block) return result('employer-blocked', `EMPLOYER_BLOCKS: ${block.evidence}`, found);
  if (!sampleUrl) return result('page-failed', 'no job page to check', found);
  const problem = await pageProblem(sampleUrl);
  if (problem) return result('page-failed', problem, found);
  return result('pass', 'board read and job page checks passed', found);
}

/**
 * Appends passing boards to the platform's discovery file under a provenance comment. A name is written
 * only when the candidate gave one (`slug|Name`): a name in the file wins over the platform's own.
 */
export function addBoards(platform: string, checks: BoardCheck[], provenance: string, date: string): number {
  const passing = checks.filter((check) => check.verdict === 'pass');
  if (passing.length === 0) return 0;
  const filePath = path.join(DISCOVERY_DIR, `${platform}.txt`);
  const before = readFileSync(filePath, 'utf8');
  const after = insertBoardLines(before, passing.map((check) => ({
    line: [check.candidate.slug, check.candidate.name || (PLATFORMS[platform]?.named ? check.employer : '')].filter(Boolean).join('|'),
    comment: `# added ${date} by the agent: ${provenance}, ${check.jobs} jobs listed`,
  })));
  writeFileSync(filePath, after);
  return passing.length;
}
