import { HttpStatusError, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';

// NAV's job vacancy feed (pam-stilling-feed.nav.no): the ads in Norway's national job database, shown on
// arbeidsplassen.nav.no, except Finn.no's. NAV's API terms (terms/SourceTerms.ts) let anyone republish
// the ads, on conditions: an ad NAV marks inactive leaves our results at once, a changed ad is updated
// at once, and its apply link goes straight to the application of the system the ad came from.
// NavFeedSync.ts keeps the ads current; this file reads the feed and maps an ad to our fields.
//
// The feed needs a token NAV issues to each registered consumer: NAV_FEED_TOKEN in server/.env. (The
// public token NAV publishes is for experiments only.) Without one, nothing is read.

export const NAV_COMPONENT = 'NAV';
const FEED_ORIGIN = 'https://pam-stilling-feed.nav.no';
const NAV_AD_PAGE = 'https://arbeidsplassen.nav.no/stillinger/stilling/';

export interface NavFeedItem {
  /** This change's id: each change to an ad adds an item to the feed. */
  id: string;
  url: string;
  date_modified: string;
  _feed_entry: { uuid: string; status: string };
}

export interface NavFeedPage {
  id: string;
  feed_url?: string;
  next_url: string | null;
  items: NavFeedItem[];
}

interface NavWorkLocation {
  country?: string | null;
  city?: string | null;
  municipal?: string | null;
  county?: string | null;
}

export interface NavAd {
  uuid: string;
  published?: string | null;
  expires?: string | null;
  title?: string | null;
  jobtitle?: string | null;
  description?: string | null;
  applicationUrl?: string | null;
  applicationDue?: string | null;
  link?: string | null;
  workLocations?: NavWorkLocation[] | null;
  occupationCategories?: Array<{ level1?: string | null; level2?: string | null }> | null;
  employer?: { name?: string | null } | null;
  engagementtype?: string | null;
  extent?: string | null;
  positioncount?: string | null;
  sector?: string | null;
}

export interface NavAdEntry {
  uuid: string;
  status: string;
  /** Missing once the ad is inactive. */
  ad_content?: NavAd;
}

export type NavFeedResponse =
  | { status: 200; page: NavFeedPage; etag: string | null; lastModified: string | null }
  /** The page hasn't changed since the ETag and date we sent. */
  | { status: 304 };

/** The token NAV issued us, or null when there is none. */
export function navFeedToken(): string | null {
  const token = String(process.env.NAV_FEED_TOKEN ?? '').trim().replace(/^Bearer\s+/i, '');
  return token || null;
}

function headers(token: string, extra: Record<string, string> = {}): Record<string, string> {
  return { Authorization: `Bearer ${token}`, Accept: 'application/json', ...extra };
}

/**
 * A feed page. On the feed's start (/api/v1/feed), If-Modified-Since picks the page to start from; on a
 * page already read, the ETag and date make the request conditional, so an unchanged page answers 304.
 */
export async function fetchNavFeedPage(
  token: string,
  path: string,
  options: { since?: string | null; etag?: string | null } = {},
): Promise<NavFeedResponse> {
  const url = `${FEED_ORIGIN}${path}`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(120_000),
    headers: headers(token, {
      ...(options.since ? { 'If-Modified-Since': options.since } : {}),
      ...(options.etag ? { 'If-None-Match': options.etag } : {}),
    }),
  }, { noStore: true, quiet: true });
  if (response.status === 304) {
    await response.body?.cancel();
    return { status: 304 };
  }
  if (!response.ok) {
    await response.body?.cancel();
    throw new HttpStatusError(response.status, url, response.statusText);
  }
  return {
    status: 200,
    page: await response.json() as NavFeedPage,
    etag: response.headers.get('etag'),
    lastModified: response.headers.get('last-modified'),
  };
}

/** An ad's current state, or null when NAV no longer has it. */
export async function fetchNavAd(token: string, uuid: string): Promise<NavAdEntry | null> {
  const url = `${FEED_ORIGIN}/api/v1/feedentry/${encodeURIComponent(uuid)}`;
  const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(60_000), headers: headers(token) }, { noStore: true, quiet: true });
  if (response.status === 404 || response.status === 410) {
    await response.body?.cancel();
    return null;
  }
  if (!response.ok) {
    await response.body?.cancel();
    throw new HttpStatusError(response.status, url, response.statusText);
  }
  return await response.json() as NavAdEntry;
}

const SMALL_WORDS = new Set(['og', 'i', 'på', 'av']);

/** "HERØY (MØRE OG ROMSDAL)" -> "Herøy (Møre og Romsdal)"; "MO I RANA" -> "Mo i Rana". */
export function norwegianTitleCase(value: string): string {
  return value.toLowerCase().replace(/\s+/g, ' ').trim().split(' ')
    .map((word, index) => (index > 0 && SMALL_WORDS.has(word) ? word
      : word.replace(/(^|[-(/])(\p{L})/gu, (_, before: string, letter: string) => before + letter.toUpperCase())))
    .join(' ');
}

/** The first work location: "Moltustranda, Møre og Romsdal, Norway". */
export function navLocation(locations: NavWorkLocation[] | null | undefined): string {
  const first = (locations ?? []).find((location) => location.city || location.municipal || location.county);
  if (!first) return 'Norway';
  // A municipality is written with its county in brackets when its name is shared: "HERØY (MØRE OG ROMSDAL)".
  const place = norwegianTitleCase(String(first.city || first.municipal || '').replace(/\s*\(.*\)\s*$/, ''));
  const county = norwegianTitleCase(String(first.county ?? ''));
  const country = !first.country || /^norge$/i.test(first.country) ? 'Norway' : norwegianTitleCase(first.country);
  return [...new Set([place, county].filter(Boolean))].concat(country).join(', ');
}

/** From the ad's extent (Heltid, Deltid) and kind of engagement (Fast, Vikariat, Lærling...). */
export function navJobType(extent: string | null | undefined, engagement: string | null | undefined): string {
  const kind = String(engagement ?? '').toLowerCase();
  if (kind.includes('lærling')) return 'Apprenticeship';
  if (/vikariat|sesong|sommerjobb/.test(kind)) return 'Temporary';
  if (/engasjement|prosjekt|selvstendig|frilans/.test(kind)) return 'Contract';
  return /deltid/i.test(String(extent ?? '')) ? 'Part-time' : 'Full-time';
}

/** "15.10.2026" or an ISO date -> "2026-10-15"; "Snarest" (as soon as possible) and the like -> "". */
function isoDate(value: string | null | undefined): string {
  const text = String(value ?? '').trim();
  const norwegian = text.match(/^(\d{1,2})\.(\d{1,2})\.(\d{4})$/);
  if (norwegian) return `${norwegian[3]}-${norwegian[2].padStart(2, '0')}-${norwegian[1].padStart(2, '0')}`;
  const ms = Date.parse(text);
  return /^\d{4}-\d{2}-\d{2}/.test(text) && Number.isFinite(ms) ? new Date(ms).toISOString().slice(0, 10) : '';
}

const SECTORS: Record<string, string> = { offentlig: 'Public', privat: 'Private' };

/**
 * Our job for an active ad, or null when it has no title or employer, or has expired. The ad's contact
 * list (names, emails, phone numbers) isn't kept. The link goes to the application the ad names (NAV's
 * terms: the apply link must go straight to it), or to the ad on arbeidsplassen.nav.no when it names none.
 */
export function mapNavAd(ad: NavAd, nowMs = Date.now()): NormalizedPortalJob | null {
  const title = String(ad.title || ad.jobtitle || '').replace(/\s+/g, ' ').trim();
  const company = String(ad.employer?.name ?? '').replace(/\s+/g, ' ').trim();
  if (!ad.uuid || !title || !company) return null;
  const expiresMs = Date.parse(String(ad.expires ?? ''));
  if (Number.isFinite(expiresMs) && expiresMs < nowMs) return null;
  const applyUrl = /^https?:\/\//i.test(String(ad.applicationUrl ?? '')) ? String(ad.applicationUrl) : '';
  const adPage = /^https:\/\/arbeidsplassen\.nav\.no\//.test(String(ad.link ?? '')) ? String(ad.link) : `${NAV_AD_PAGE}${ad.uuid}`;
  const publishedMs = Date.parse(String(ad.published ?? ''));
  const occupations = (ad.occupationCategories ?? []).map((category) => String(category.level2 ?? '').trim()).filter(Boolean);
  const positions = Number(ad.positioncount);
  return {
    title,
    company,
    location: navLocation(ad.workLocations),
    remote: 'Unknown',
    type: navJobType(ad.extent, ad.engagementtype),
    sourceUrl: applyUrl || adPage,
    sourceJobId: ad.uuid,
    posted: Number.isFinite(publishedMs) ? new Date(publishedMs).toISOString() : undefined,
    description: String(ad.description ?? ''),
    tags: ['NAV'],
    meta: [
      ...metaPairs('occupation', [...new Set(occupations)]),
      ...metaPairs('sector', SECTORS[String(ad.sector ?? '').toLowerCase()] ?? ''),
      ...metaPairs('positions', Number.isFinite(positions) && positions > 1 ? String(positions) : ''),
      ...metaPairs('closes', isoDate(ad.applicationDue)),
      ...metaPairs('expires', Number.isFinite(expiresMs) ? new Date(expiresMs).toISOString().slice(0, 10) : ''),
    ],
  };
}
