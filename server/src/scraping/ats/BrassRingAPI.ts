import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { readBodyWithin, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { ALL_SCRAPE_COUNTRY_NAMES } from '../core/SharedCountries.js';
import { US_STATES } from '../aggregators/CareerjetMarkets.js';

// BrassRing (Infinite/Kenexa) career sites (sjobs.brassring.com/TGnewUI/Search/home/Home?partnerid=..&siteid=..):
// large employers in retail, food distribution, manufacturing, energy and healthcare. A site's page opens
// an anonymous session (cookies, a form token and an encrypted session value), then its own search call
// (/TgNewUI/Search/Ajax/ProcessSortAndShowMoreJobs) pages through every posting, 50 at a time. Each
// posting is a list of the site's fields; the site's settings say which of them its result cards show
// as the location line ("Position3") and the summary. Session-bound requests are never cached.
// Sites: `partnerid|siteid|name` (optionally `|host`) lines in data/ats-discovery/brassring.txt, or
// BRASSRING_SITES (which then replaces the list).
const DEFAULT_HOST = 'sjobs.brassring.com';
const MAX_PAGES = 800;
const DEFAULT_CONCURRENCY = 2;
const DEFAULT_REQUEST_DELAY_MS = 300;
const PAGE_DELAY_MS = 400;
// Pages sorted by title overlap where many postings share a title; stop only after this many pages in
// a row bring nothing new.
const MAX_REPEAT_PAGES = 5;

export const DEFAULT_BRASSRING_SITES: BrassRingSite[] = [
  { partnerId: '26281', siteId: '6657', name: 'Harbor Freight Tools', host: DEFAULT_HOST },
];

export interface BrassRingSite {
  partnerId: string;
  siteId: string;
  name: string;
  host: string;
}

interface Question {
  QuestionName?: string;
  Value?: unknown;
}

interface BrassRingJob {
  Questions?: Question[];
  Link?: string;
}

export interface BrassRingSettings {
  company: string;
  /** The fields the result cards show as the location line, in order. */
  locationFields: string[];
  /** The fields the site's location search looks in. */
  locationSearchFields: string[];
  summaryField: string;
}

export function parseBrassRingSiteLine(line: string): BrassRingSite | null {
  const [partnerId, siteId, name, host] = line.split('|').map((part) => part.trim());
  if (!/^\d+$/.test(partnerId ?? '') || !/^\d+$/.test(siteId ?? '') || !name) return null;
  return { partnerId, siteId, name, host: /^[a-z0-9.-]+\.brassring\.com$/i.test(host ?? '') ? host.toLowerCase() : DEFAULT_HOST };
}

function getSites(): BrassRingSite[] {
  const parse = (lines: string[]) => lines.map(parseBrassRingSiteLine).filter((site): site is BrassRingSite => site !== null);
  const only = parse(parseCsvEnv(process.env.BRASSRING_SITES));
  const sites = only.length > 0 ? only : [...DEFAULT_BRASSRING_SITES, ...parse(readPlatformDiscoveryLines('brassring'))];
  return Array.from(new Map(sites.map((site) => [`${site.partnerId}/${site.siteId}`, site])).values());
}

function decodeEntities(value: string): string {
  return value.replace(/&quot;/g, '"').replace(/&#39;|&#039;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
}

function text(value: unknown): string {
  return decodeEntities(String(value ?? '').replace(/<[^>]+>/g, ' ')).replace(/\s+/g, ' ').trim();
}

/** The JSON object that follows `"key":` in the page's settings. */
function settingsObject(html: string, key: string): Record<string, unknown> | null {
  const start = html.indexOf(`"${key}":{`);
  if (start < 0) return null;
  let depth = 0;
  for (let index = html.indexOf('{', start); index < html.length; index += 1) {
    if (html[index] === '{') depth += 1;
    else if (html[index] === '}' && (depth -= 1) === 0) {
      try {
        return JSON.parse(html.slice(html.indexOf('{', start), index + 1)) as Record<string, unknown>;
      } catch {
        return null;
      }
    }
  }
  return null;
}

/** The site's name and which fields its result cards show as the location line and the summary. */
export function parseBrassRingSettings(pageHtml: string): BrassRingSettings {
  const html = decodeEntities(pageHtml);
  const display = settingsObject(html, 'JobFieldsToDisplay') ?? {};
  const position3 = display.Position3;
  return {
    company: text(html.match(/"ClientNameForWindowTitle":"([^"]*)"/)?.[1] ?? html.match(/<title[^>]*>[^<|]*\|\s*([^<]+)<\/title>/i)?.[1] ?? ''),
    locationFields: (Array.isArray(position3) ? position3 : position3 ? [position3] : []).map((field) => String(field).toLowerCase()),
    locationSearchFields: String(html.match(/"LocationCustomSolrFields":"([^"]*)"/)?.[1] ?? '').split(',').map((field) => field.trim().toLowerCase()).filter(Boolean),
    summaryField: String(display.Summary ?? '').toLowerCase(),
  };
}

const US_STATE_CODES = new Set('AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR'.split(' '));
const CA_PROVINCES = ['Alberta', 'British Columbia', 'Manitoba', 'New Brunswick', 'Newfoundland and Labrador', 'Nova Scotia', 'Ontario', 'Prince Edward Island', 'Quebec', 'Saskatchewan'];
const REGION_NAMES = new Set([...US_STATES, ...CA_PROVINCES, ...ALL_SCRAPE_COUNTRY_NAMES, 'United States', 'USA', 'US', 'UK', 'Hong Kong', 'Macau', 'Puerto Rico'].map((name) => name.toLowerCase()));
// Values that sit in location-ish fields but name something else (a schedule, a status, a group).
const NOT_A_PLACE = /\b(?:time|shift|days?|nights?|evenings?|weekends?|permanent|temporary|seasonal|intermittent|regular|exempt|eligible|benefit|nursing|department|services?|corporate|other|various|multiple|remote|hybrid|college|office|group|inc\.?|llc)\b/i;

/** "DEERFIELD" -> "Deerfield"; two-letter words (states, "SW") stay upper case; mixed case is left alone. */
function titleCase(value: string): string {
  if (value !== value.toUpperCase()) return value;
  return value.split(/(\s+)/).map((word) => (word.length > 2 ? word.charAt(0) + word.slice(1).toLowerCase() : word)).join('');
}

/** "IL - Illinois" -> "IL"; "New York " -> "New York"; else null when it isn't a state, province or country. */
function asRegion(value: string): string | null {
  const code = value.match(/^([A-Z]{2})\s*-\s*[A-Za-z ]+$/)?.[1];
  if (code && US_STATE_CODES.has(code)) return code;
  if (US_STATE_CODES.has(value)) return value;
  return REGION_NAMES.has(value.toLowerCase()) ? titleCase(value) : null;
}

function isCityLike(value: string): boolean {
  return /^[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ .'-]{1,40}$/.test(value) && value.split(/\s+/).length <= 4 && !NOT_A_PLACE.test(value);
}

/** A single value that is already a whole place: an address, "City, ST", "Country - State - Base", "India-Bangalore". */
function asWholePlace(raw: string): string | null {
  const value = raw.replace(/\s*\([A-Z]{2}\)\s*$/, '').replace(/-\s*-/g, '-').trim();
  const dashed = value.split(/\s+-\s+/).map((part) => part.trim()).filter(Boolean);
  if (dashed.length >= 2 && asRegion(dashed[0]) && !asRegion(dashed[dashed.length - 1])) {
    return dashed.slice().reverse().map(titleCase).join(', ');
  }
  const hyphen = value.match(/^([A-Za-z ]+)-([A-Za-z ]+)$/);
  if (hyphen && asRegion(hyphen[1].trim()) && !asRegion(hyphen[2].trim()) && isCityLike(hyphen[2].trim())) return `${titleCase(hyphen[2].trim())}, ${titleCase(hyphen[1].trim())}`;
  if (!value.includes(',')) return null;
  // "104 WILMOT RD,DEERFIELD,IL 60015": drop the street, keep city and state.
  const parts = value.split(',').map((part) => part.trim()).filter(Boolean)
    .filter((part, index) => !(index === 0 && /^\d/.test(part)) && !/^\d{5}(?:-\d{4})?$/.test(part));
  const last = parts[parts.length - 1] ?? '';
  const lastRegion = asRegion(last.replace(/\s+\d{5}(?:-\d{4})?$/, '')) ?? (last.match(/^([A-Z]{2})\s+\d{5}/)?.[1] ?? null);
  if (parts.length >= 2 && (lastRegion || parts.some((part) => asRegion(part))) && parts.every((part) => part.length <= 40)) {
    return parts.map((part) => titleCase(part.replace(/\s+\d{5}(?:-\d{4})?$/, ''))).join(', ');
  }
  return null;
}

/**
 * A posting's place from its fields. BrassRing sites store it differently (one field with an address or
 * "City, ST", or a city field next to a state or country field), so the card's location fields and the
 * site's location-search fields are read in order; failing those, any field reading "City, ST".
 */
export function brassRingLocation(fields: Map<string, string>, settings: Pick<BrassRingSettings, 'locationFields' | 'locationSearchFields'>): string {
  const names = Array.from(new Set([...settings.locationFields, ...settings.locationSearchFields]));
  const values = names.map((name) => ({ name, value: text(fields.get(name) ?? '') })).filter((entry) => entry.value && !/^\d+[A-Z]*$/.test(entry.value));
  for (const { value } of values) {
    const whole = asWholePlace(value);
    if (whole) return whole;
  }
  const regionIndex = values.findIndex(({ value }) => asRegion(value));
  if (regionIndex >= 0) {
    const regions = values.slice(regionIndex).map(({ value }) => asRegion(value)).filter((region): region is string => Boolean(region));
    const before = values[regionIndex - 1]?.value;
    const after = values[regionIndex + 1]?.value;
    const city = before && isCityLike(before) ? before : after && isCityLike(after) && !asRegion(after) ? after : '';
    return [city ? titleCase(city) : '', ...Array.from(new Set(regions))].filter(Boolean).join(', ');
  }
  // The site's own location-search field, even without a state ("3507 - SW ALBUQUERQUE" -> "SW Albuquerque").
  const searched = values.find(({ name }) => settings.locationSearchFields.includes(name));
  if (searched) {
    const place = searched.value.replace(/^\d+\s*-\s*/, '').trim();
    if (place && !NOT_A_PLACE.test(place)) return asWholePlace(place) ?? titleCase(place);
  }
  for (const [name, value] of fields) {
    if (['jobdescription', 'jobtitle'].includes(name)) continue;
    const match = text(value).match(/\b([A-Z][A-Za-z.'-]+(?: [A-Z][A-Za-z.'-]+){0,2}), ([A-Z]{2})\b/);
    if (match && US_STATE_CODES.has(match[2])) return `${match[1]}, ${match[2]}`;
  }
  return '';
}

/** Coordinates in the US (lower 48, Alaska, Hawaii, Puerto Rico). */
function isInUnitedStates(lat: number, lon: number): boolean {
  return (lat >= 24 && lat <= 49.5 && lon >= -125 && lon <= -66.5) || (lat >= 51 && lat <= 71.5 && lon >= -170 && lon <= -129)
    || (lat >= 18.5 && lat <= 22.5 && lon >= -161 && lon <= -154) || (lat >= 17.8 && lat <= 18.6 && lon >= -67.5 && lon <= -65.2);
}

export function mapBrassRingJob(site: BrassRingSite, settings: BrassRingSettings, job: BrassRingJob): NormalizedPortalJob | null {
  const fields = new Map((job.Questions ?? []).map((question) => [String(question.QuestionName ?? '').toLowerCase(), text(question.Value)]));
  const title = fields.get('jobtitle') ?? '';
  const reqId = fields.get('reqid') ?? '';
  if (!title || !reqId) return null;
  const lat = Number(fields.get('latitude'));
  const lon = Number(fields.get('longitude'));
  const hasCoordinates = Number.isFinite(lat) && Number.isFinite(lon) && (lat !== 0 || lon !== 0);
  // Some postings carry only coordinates: name the country, and the coordinates place them.
  const location = brassRingLocation(fields, settings) || (hasCoordinates && isInUnitedStates(lat, lon) ? 'United States' : '');
  // "09/25/2026" or "25-Aug-2026".
  const updated = fields.get('lastupdated') ?? '';
  const [month, day, year] = updated.split('/').map(Number);
  const postedMs = year ? Date.UTC(year, month - 1, day) : Date.parse(updated.replace(/-/g, ' '));
  const context = `${title} ${location}`;
  return {
    title,
    company: site.name || settings.company || 'Employer not named',
    location: location || 'Unknown',
    remote: /\bremote\b/i.test(context) ? 'Remote' : /hybrid/i.test(context) ? 'Hybrid' : 'Unknown',
    type: /part[\s-]?time|\bPT\b|seasonal/i.test(title) ? 'Part-time' : 'Full-time',
    sourceUrl: job.Link || `https://${site.host}/TGnewUI/Search/home/HomeWithPreLoad?partnerid=${site.partnerId}&siteid=${site.siteId}&PageType=JobDetails&jobid=${reqId}`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: settings.summaryField ? fields.get(settings.summaryField) ?? '' : '',
    tags: ['BrassRing'],
    ...(hasCoordinates ? { lat, lon } : {}),
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

interface Session {
  cookie: string;
  token: string;
  sessionValue: string;
  settings: BrassRingSettings;
}

const BODY_LIMIT_MS = 60_000;

async function openSession(site: BrassRingSite): Promise<Session> {
  const url = `https://${site.host}/TGnewUI/Search/home/Home?partnerid=${site.partnerId}&siteid=${site.siteId}`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'text/html' },
  // Every visit opens a new session, so the page is never replayed.
  }, { noStore: true });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  // Read under a deadline of its own: in the busy server a body could stall past the request's time limit (2026-10-10:
  // Home Depot's and Walgreens' boards sat "still running" with no request for minutes).
  const html = new TextDecoder().decode(await readBodyWithin(response, BODY_LIMIT_MS));
  const token = html.match(/name="__RequestVerificationToken" type="hidden" value="([^"]+)"/)?.[1];
  const sessionValue = html.match(/id="CookieValue"[^>]*value="([^"]*)"/)?.[1] ?? html.match(/value="([^"]*)"[^>]*id="CookieValue"/)?.[1];
  // A retired site answers with an error page that has no search form.
  if (!token || sessionValue === undefined) throw new HttpStatusError(404, url, 'no job search on this site');
  const cookie = response.headers.getSetCookie().map((line) => line.split(';')[0]).join('; ');
  return { cookie, token, sessionValue, settings: parseBrassRingSettings(html) };
}

async function fetchPage(site: BrassRingSite, session: Session, pageNumber: number): Promise<{ jobs: BrassRingJob[]; total: number }> {
  const url = `https://${site.host}/TgNewUI/Search/Ajax/ProcessSortAndShowMoreJobs`;
  const response = await scraperFetch(url, {
    method: 'POST',
    signal: AbortSignal.timeout(60_000),
    headers: {
      Accept: 'application/json', 'Content-Type': 'application/json; charset=utf-8',
      Cookie: session.cookie, RFT: session.token,
    },
    body: JSON.stringify({
      partnerId: site.partnerId, siteId: site.siteId, keyword: '', location: '', keywordCustomSolrFields: 'JobTitle', locationCustomSolrFields: '',
      linkId: '', Latitude: 0, Longitude: 0, facetfilterfields: { Facet: [] }, powersearchoptions: { PowerSearchOption: [] },
      // A fixed order, so pages don't shift under each other.
      SortType: 'JobTitle', pageNumber, encryptedSessionValue: session.sessionValue,
    }),
  }, { noStore: true });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const data = JSON.parse(new TextDecoder().decode(await readBodyWithin(response, BODY_LIMIT_MS))) as { Jobs?: { Job?: BrassRingJob[] }; JobsCount?: number };
  return { jobs: data.Jobs?.Job ?? [], total: Number(data.JobsCount ?? 0) };
}

/** `claimed`: "partner:req" ids already taken this run (an employer's sites can list the same postings). */
async function fetchSite(site: BrassRingSite, claimed: Set<string>): Promise<NormalizedPortalJob[]> {
  const session = await openSession(site);
  const byUrl = new Map<string, NormalizedPortalJob>();
  const seen = new Set<string>();
  let total = Infinity;
  let repeatPages = 0;
  for (let page = 1; page <= MAX_PAGES && seen.size < total && !(page > 1 && isScrapeDeadlineReached()); page += 1) {
    let result: { jobs: BrassRingJob[]; total: number };
    try {
      result = await fetchPage(site, session, page);
    } catch (error) {
      if (page === 1) throw error;
      break;
    }
    total = result.total;
    const before = seen.size;
    for (const raw of result.jobs) {
      const reqId = String((raw.Questions ?? []).find((question) => String(question.QuestionName).toLowerCase() === 'reqid')?.Value ?? '');
      const key = `${site.partnerId}:${reqId}`;
      if (seen.has(key)) continue;
      seen.add(key);
      if (claimed.has(key)) continue;
      const job = mapBrassRingJob(site, session.settings, raw);
      if (job) {
        byUrl.set(job.sourceUrl, job);
        claimed.add(key);
      }
    }
    if (result.jobs.length === 0) break;
    repeatPages = seen.size === before ? repeatPages + 1 : 0;
    if (repeatPages >= MAX_REPEAT_PAGES) break;
    await sleep(Number(process.env.BRASSRING_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
  }
  return Array.from(byUrl.values());
}

/** One site's first page and the total it reports, for `boards -- check brassring`. */
export async function fetchBrassRingFirstPage(partnerId: string, siteId: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  // No name: the site's own (settings.company), as mapBrassRingJob falls back to.
  const site = { partnerId, siteId, name: name ?? '', host: DEFAULT_HOST };
  const session = await openSession(site);
  const page = await fetchPage(site, session, 1);
  const jobs = page.jobs.map((raw) => mapBrassRingJob(site, session.settings, raw)).filter((job): job is NormalizedPortalJob => job !== null);
  return { jobs, total: page.total };
}

export async function fetchAllBrassRingJobs(): Promise<ScrapedJob[]> {
  const claimed = new Set<string>();
  return scrapeBoards({
    source: 'BrassRing',
    boards: getSites(),
    describeBoard: (site) => `${site.partnerId}/${site.siteId}`,
    concurrency: Number(process.env.BRASSRING_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.BRASSRING_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: (site) => fetchSite(site, claimed),
  });
}
