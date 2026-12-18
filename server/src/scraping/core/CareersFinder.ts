import { parseAdpMyJobsCandidate, parseAdpWorkforceNowCandidate, parseAppliTrackCandidate, parseBrassRingCandidate, parseHealthcareSourceCandidate, parseIcimsCandidate, parseOracleCandidate, parsePageUpCandidate, parseSymplrCandidate } from './BoardValidation.js';
import { contentSignalsFor } from './httpCache/RobotsPolicy.js';
import { scraperFetch } from './httpCache/ScraperHttpCache.js';
import { RobotsDisallowedError } from './httpCache/ScraperHttpErrors.js';

// Finds the job boards an employer's own website links to, for the board checks (BoardValidation.ts):
// reads the home page, follows a few careers-looking links (and one more hop from those), and collects
// links to applicant-tracking systems. Everything goes through scraperFetch (robots.txt, pacing, our
// User-Agent); a site whose robots.txt says Content-Signal search=no is left alone. Run it with
//   npm run boards -- find <website[|Name]>... [--file sites.txt]

/** A board slug from a URL path, or null for the host's own robots.txt / sitemap files (URL lists, not boards). */
const pathSlug = (slug: string): string | null => (/^(?:robots(?:\.txt)?|sitemap(?:[_-]?index)?(?:\.xml)?)$/i.test(slug) ? null : slug);

/** Board links per platform the board CLI checks; the line is that platform's candidate line. */
// A host pattern starts only where a run of host characters starts (the lookbehinds): otherwise a page holding one long
// run of letters and digits (inwoodacademy.org: an inline blob of 638k characters) is scanned again from every
// position in it, and the finder spins for hours.
const BOARD_PATTERNS: Array<{ platform: string; pattern: RegExp; line: (match: RegExpMatchArray) => string | null }> = [
  { platform: 'greenhouse', pattern: /(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io\/(?:embed\/job_board\?for=)?([A-Za-z0-9_-]+)/g, line: (m) => pathSlug(m[1]) },
  // Lever's EU boards are written `eu:slug` (LeverAPI.ts reads them from its EU API).
  { platform: 'lever', pattern: /jobs\.(eu\.)?lever\.co\/([A-Za-z0-9._-]+)/g, line: (m) => { const slug = pathSlug(m[2]); return slug && m[1] ? `eu:${slug}` : slug; } },
  { platform: 'ashby', pattern: /jobs\.ashbyhq\.com\/([A-Za-z0-9._%-]+)/g, line: (m) => pathSlug(decodeURIComponent(m[1])) },
  { platform: 'workable', pattern: /apply\.workable\.com\/(?!j\/|api\/)([A-Za-z0-9_-]+)/g, line: (m) => pathSlug(m[1]) },
  { platform: 'breezy', pattern: /(?<![A-Za-z0-9-])([A-Za-z0-9-]+)\.breezy\.hr/g, line: (m) => m[1] },
  { platform: 'recruitee', pattern: /(?<![A-Za-z0-9-])([A-Za-z0-9-]+)\.recruitee\.com/g, line: (m) => m[1] },
  // North America boards are {slug}.na.teamtailor.com, written `slug.na`.
  { platform: 'teamtailor', pattern: /(?<![A-Za-z0-9.-])([A-Za-z0-9-]+(?:\.na)?)\.teamtailor\.com/g,
    line: (m) => (NOT_BOARDS.has(m[1].split('.')[0].toLowerCase()) ? null : m[1].toLowerCase()) },
  { platform: 'personio', pattern: /(?<![A-Za-z0-9-])([A-Za-z0-9-]+)\.jobs\.personio\.(?:de|com)/g, line: (m) => m[1] },
  { platform: 'paylocity', pattern: /recruiting\.paylocity\.com\/recruiting\/jobs\/All\/([0-9a-f-]{36})/gi, line: (m) => m[1].toLowerCase() },
  { platform: 'workday', pattern: /(?<![a-z0-9-])([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com\/(?:[a-z]{2}-[A-Z]{2}\/)?([A-Za-z0-9_-]+)/gi,
    // wday: Workday's own paths; robots: a tenant's robots.txt (URL lists), not a site.
    line: (m) => (['wday', 'robots'].includes(m[3].toLowerCase()) ? null : `${m[1].toLowerCase()}|${m[2].toLowerCase()}|${m[3]}`) },
  { platform: 'icims', pattern: /(?<![a-z0-9.-])([a-z0-9-]+)\.icims\.com/gi, line: (m) => parseIcimsCandidate(m[1])?.slug ?? null },
  { platform: 'symplr', pattern: /(?<![a-z0-9.-])([a-z0-9-]+)\.hcshiring\.com/gi, line: (m) => parseSymplrCandidate(m[1])?.slug ?? null },
  { platform: 'brassring', pattern: /sjobs\.brassring\.com\/TGnewUI\/Search\/Home\/Home(?:WithPreLoad)?\?[^"'\s<>]*/gi,
    line: (m) => parseBrassRingCandidate(m[0])?.slug ?? null },
  { platform: 'applitrack', pattern: /(?<![a-z0-9.-])(?:www\.)?applitrack\.com\/[a-z0-9_-]+\/onlineapp/gi, line: (m) => parseAppliTrackCandidate(m[0])?.slug ?? null },
  { platform: 'healthcaresource', pattern: /pm\.healthcaresource\.com\/cs\/+[a-z0-9_-]+/gi, line: (m) => parseHealthcareSourceCandidate(m[0])?.slug ?? null },
  { platform: 'adp-workforcenow', pattern: /workforcenow\.adp\.com\/[^"'\s<>]*?[?&](?:amp;)?cid=[0-9a-f-]{36}/gi,
    line: (m) => parseAdpWorkforceNowCandidate(m[0])?.slug ?? null },
  { platform: 'adp-myjobs', pattern: /myjobs\.adp\.com\/[a-z0-9_-]+\/cx/gi, line: (m) => parseAdpMyJobsCandidate(m[0])?.slug ?? null },
  { platform: 'pageup', pattern: /careers\.pageuppeople\.com\/\d+\/[a-z]+\/[a-z]{2}(?:-[a-z]{2})?(?=[/?#"'\s]|$)/gi,
    line: (m) => parsePageUpCandidate(m[0])?.slug ?? null },
  { platform: 'oracle', pattern: /(?<![a-z0-9-])([a-z0-9-]+)\.fa\.(?:([a-z0-9]+)\.)?oraclecloud\.com\/hcmUI\/CandidateExperience\/(?:[a-z]{2}(?:-[a-z]{2})?\/)?sites\/([A-Za-z0-9_-]+)/gi,
    line: (m) => parseOracleCandidate(m[0])?.slug ?? null },
];

/** Subdomains that are the platform's own pages, not a customer's board. */
const NOT_BOARDS = new Set(['www', 'app', 'api', 'help', 'support', 'status', 'blog', 'career', 'careers', 'jobs', 'assets', 'cdn']);

/** Other recruiting hosts, reported (not checked) so they can be weighed for a later check. */
const OTHER_ATS = /(?<![a-z0-9.-])((?:[a-z0-9-]+\.)*(?:jobvite\.com|taleo\.net|successfactors\.(?:com|eu)|oraclecloud\.com|smartrecruiters\.com|bamboohr\.com|ukg\.com|ultipro\.com|adp\.com|applytojob\.com|jobtrain\.co\.uk|eploy\.net|webrecruit\.co\.uk|networxrecruitment\.com|tal\.net|pageuppeople\.com|avature\.net|eightfold\.ai|phenompeople\.com|cornerstoneondemand\.com|csod\.com|hirebridge\.com|applicantpro\.com|isolvedhire\.com|pinpointhq\.com|rippling\.com|dayforcehcm\.com|hibob\.com|jobs\.net|clearcompany\.com|paycomonline\.net|brassring\.com|hcshiring\.com|healthcaresource\.com|hireology\.com|careerplug\.com|peopleadmin\.com|governmentjobs\.com|schooljobs\.com|applitrack\.com|vacancy-filler\.co\.uk|harbourats\.com|recruitive\.com|ciphr\.com|engageats\.co\.uk|kallidus-suite\.com|occupop\.com|staffsavvy\.com))\b/gi;

const CAREERS_WORDS = /\b(careers?|jobs?|vacanc(?:y|ies)|work(?:ing)?[\s_-]*(?:for|with|at)[\s_-]*us|join[\s_-]*(?:us|our[\s_-]*team)|recruitment|current[\s_-]*opportunities)\b/i;

export interface BoardLead {
  platform: string;
  line: string;
}

export interface SiteFinding {
  site: string;
  name?: string;
  outcome: 'ok' | 'robots' | 'search-no' | 'error';
  detail: string;
  pagesRead: number;
  leads: BoardLead[];
  otherAts: string[];
}

/** Board leads and other recruiting hosts linked from a page's HTML. */
export function boardLeadsIn(rawHtml: string): { leads: BoardLead[]; otherAts: string[] } {
  // Links inside encoded redirect URLs (?url=https%3A%2F%2F...) count too.
  const html = rawHtml.replace(/%3A/gi, ':').replace(/%2F/gi, '/');
  const seen = new Set<string>();
  const leads: BoardLead[] = [];
  for (const { platform, pattern, line } of BOARD_PATTERNS) {
    for (const match of html.matchAll(pattern)) {
      const value = line(match);
      if (!value || (platform !== 'workday' && NOT_BOARDS.has(value.toLowerCase()))) continue;
      const key = `${platform}\t${value.toLowerCase()}`;
      if (seen.has(key)) continue;
      seen.add(key);
      leads.push({ platform, line: value });
    }
  }
  const otherAts = [...new Set([...html.matchAll(OTHER_ATS)].map((match) => match[1].toLowerCase()))];
  return { leads, otherAts };
}

/** The registrable part of a host, near enough for "same site": barnardos.org.uk, nhs.uk, example.com. */
export function siteRoot(host: string): string {
  const labels = host.toLowerCase().split('.');
  const twoLevel = /^(?:co|org|ac|gov|nhs|sch|ltd|plc|me|net|com|edu)\.[a-z]{2}$/.test(labels.slice(-2).join('.'));
  return labels.slice(twoLevel ? -3 : -2).join('.');
}

/** A URI component decoded, or as it is when its percent-encoding is malformed ("100%-online"). */
function safeDecode(text: string): string {
  try {
    return decodeURIComponent(text);
  } catch {
    return text;
  }
}

/**
 * Careers-looking links on a page (by their address or their text), same site first, at most `limit`.
 * Links to other sites count too: careers pages often sit on a jobs subdomain or a recruiting host.
 */
export function careersLinksIn(html: string, pageUrl: string, limit = 4): string[] {
  const base = new URL(pageUrl);
  const found: Array<{ url: string; sameSite: boolean }> = [];
  const seen = new Set<string>([base.href.replace(/#.*$/, '')]);
  // Link text is bounded: an anchor never closed would otherwise be read to the page's end, for each such anchor.
  for (const match of html.matchAll(/<a\b[^>]{0,2000}?\bhref\s*=\s*["']([^"'#][^"']{0,2000})["'][^>]{0,2000}>([\s\S]{0,2000}?)<\/a>/gi)) {
    const text = match[2].replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
    let url: URL;
    try {
      url = new URL(match[1].replace(/&amp;/g, '&'), base);
    } catch {
      continue;
    }
    if (!/^https?:$/.test(url.protocol)) continue;
    const pathWords = safeDecode(url.pathname + url.hostname.split('.')[0]).replace(/[/_.-]+/g, ' ');
    if (!CAREERS_WORDS.test(text) && !CAREERS_WORDS.test(pathWords)) continue;
    // Not a single job ad, a document or a social profile.
    if (/\.(pdf|docx?|jpe?g|png)$/i.test(url.pathname) || /(facebook|linkedin|twitter|x|instagram|youtube|indeed|glassdoor)\.com$/i.test(url.hostname)) continue;
    url.hash = '';
    if (seen.has(url.href)) continue;
    seen.add(url.href);
    found.push({ url: url.href, sameSite: siteRoot(url.hostname) === siteRoot(base.hostname) });
  }
  return [...found.filter((link) => link.sameSite), ...found.filter((link) => !link.sameSite)].slice(0, limit).map((link) => link.url);
}

async function readPage(url: string): Promise<{ html: string; finalUrl: string }> {
  // A site that takes the connection and never answers would hold the whole run.
  const response = await scraperFetch(url, { headers: { Accept: 'text/html' }, signal: AbortSignal.timeout(30_000) }, { quiet: true });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const type = response.headers.get('content-type') ?? '';
  if (type && !/html|xml/i.test(type)) throw new Error(`not a page (${type})`);
  return { html: (await response.text()).slice(0, 2_000_000), finalUrl: response.url || url };
}

/**
 * A careers page served by Phenom (its assets come from phenompeople.com): `host|locale`, the locale from the page's path
 * ("/us/en/...") or its settings ("locale":"en_us"); null for other pages.
 */
export function phenomLead(html: string, pageUrl: string): string | null {
  if (!/phenompeople\.com/i.test(html)) return null;
  const url = new URL(pageUrl);
  const path = url.pathname.match(/^\/([a-z]{2,6})\/([a-z]{2})(?:\/|$)/i);
  const setting = html.match(/"locale"\s*:\s*"([a-z]{2})_([a-z]{2})"/i);
  const locale = path ? `${path[1]}/${path[2]}` : setting ? `${setting[2]}/${setting[1]}` : null;
  return locale ? `${url.hostname.toLowerCase()}|${locale.toLowerCase()}` : null;
}

/**
 * A SuccessFactors Recruiting Marketing ("RMK") career site on the employer's own domain (careers.cintas.com): its assets
 * come from rmkcdn.successfactors.com (or *.jobs2web.com) and it searches at /search/?q= on its own host. The host, a
 * successfactors.txt line; null for other pages. Without this the finder saw such sites only as "other ATS" (2026-10-07).
 */
export function rmkLead(html: string, pageUrl: string): string | null {
  if (!/rmkcdn\.successfactors\.(?:com|eu)|[a-z0-9-]\.jobs2web\.com/i.test(html)) return null;
  const host = new URL(pageUrl).hostname.toLowerCase();
  const ownSearch = new RegExp(`href=["'](?:https?://${host.replace(/[.-]/g, (char) => `\\${char}`)})?/search/\\?`, 'i');
  return ownSearch.test(html) ? host : null;
}

/** Reads a site's home page and up to `maxPages` careers pages for board leads. */
export async function findBoards(site: string, name?: string, maxPages = 8): Promise<SiteFinding> {
  const start = /^https?:\/\//i.test(site) ? site : `https://${site}`;
  const finding: SiteFinding = { site: start, name, outcome: 'ok', detail: '', pagesRead: 0, leads: [], otherAts: [] };
  const add = (html: string, pageUrl?: string) => {
    const phenom = pageUrl ? phenomLead(html, pageUrl) : null;
    if (phenom && !finding.leads.some((known) => known.platform === 'phenom' && known.line === phenom)) finding.leads.push({ platform: 'phenom', line: phenom });
    const rmk = pageUrl ? rmkLead(html, pageUrl) : null;
    if (rmk && !finding.leads.some((known) => known.platform === 'successfactors' && known.line === rmk)) finding.leads.push({ platform: 'successfactors', line: rmk });
    const found = boardLeadsIn(html);
    for (const lead of found.leads) {
      if (!finding.leads.some((known) => known.platform === lead.platform && known.line.toLowerCase() === lead.line.toLowerCase())) finding.leads.push(lead);
    }
    finding.otherAts = [...new Set([...finding.otherAts, ...found.otherAts])];
  };
  let home: { html: string; finalUrl: string };
  try {
    home = await readPage(start);
  } catch (error) {
    finding.outcome = error instanceof RobotsDisallowedError ? 'robots' : 'error';
    finding.detail = String((error as Error)?.message ?? error).slice(0, 160);
    return finding;
  }
  if (contentSignalsFor(new URL(home.finalUrl))?.search === false) {
    return { ...finding, outcome: 'search-no', detail: 'robots.txt Content-Signal search=no' };
  }
  finding.pagesRead = 1;
  add(home.html, home.finalUrl);
  const queue = careersLinksIn(home.html, home.finalUrl).map((url) => ({ url, hop: 1 }));
  const visited = new Set<string>([start, home.finalUrl]);
  while (queue.length > 0 && finding.pagesRead <= maxPages) {
    const { url, hop } = queue.shift()!;
    if (visited.has(url)) continue;
    visited.add(url);
    // A link straight to a board is a lead already; there's no need to read the board here.
    if (boardLeadsIn(url).leads.length > 0) {
      add(url);
      continue;
    }
    try {
      const page = await readPage(url);
      finding.pagesRead += 1;
      if (contentSignalsFor(new URL(page.finalUrl))?.search === false) continue;
      add(page.html, page.finalUrl);
      add(page.finalUrl);
      if (hop < 2) queue.push(...careersLinksIn(page.html, page.finalUrl, 3).map((next) => ({ url: next, hop: hop + 1 })));
    } catch {
      // One unreadable careers link (robots, 404) doesn't end the site's search.
    }
  }
  return finding;
}
