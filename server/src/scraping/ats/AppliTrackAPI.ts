import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// AppliTrack (Frontline Recruiting & Hiring) sites of US school districts: www.applitrack.com/{district}/onlineapp.
// Each district's site lists every open posting in one script response (/onlineapp/jobpostings/Output.asp?all=1):
// title, job id, position type, date posted, school and the full description. Job pages are the site's own
// (default.aspx?AppliTrackJobId=...). robots.txt disallows only /*/onlineapp/admin; Frontline publishes no terms for
// these sites (only a privacy policy) and the pages link none. Frontline's K12JobSpot job board is a different site,
// blocked by its own terms. Postings name a school, not a town, so each district's line carries its place:
// `district|name|place` lines in data/ats-discovery/applitrack.txt ("Ashland, Oregon"; from Wikidata), or
// APPLITRACK_SITES (which then replaces the list).
// A consortium site (a regional office's or a state's: Join Delaware Schools, Will County ROE) lists its member
// districts' postings, each with a District (or County) field and a `job_district` id: those are filed under that district, in
// the consortium's place. It also repeats postings from districts' own AppliTrack sites (their Apply button applies
// "outside district"): those are left to the district's own site.
const BASE_URL = 'https://www.applitrack.com';
const DEFAULT_CONCURRENCY = 2;
const DEFAULT_REQUEST_DELAY_MS = 1_000;

export interface AppliTrackSite {
  district: string;
  name: string;
  /** "Ashland, Oregon": where the district is. */
  place?: string;
}

export interface AppliTrackPosting {
  id: string;
  title: string;
  fields: Record<string, string>;
  description: string;
  /** On a consortium site: the member district the posting belongs to (its District field). */
  district?: string;
  /** A posting repeated from a district's own AppliTrack site (its code there, as the Apply button names it). */
  outsideDistrict?: string;
}

export function parseAppliTrackSiteLine(line: string): AppliTrackSite | null {
  const [district, name, place] = line.split('|').map((part) => part.trim());
  if (!/^[a-z0-9_-]{2,60}$/i.test(district ?? '') || !name) return null;
  return { district: district.toLowerCase(), name, ...(place ? { place } : {}) };
}

function getSites(): AppliTrackSite[] {
  const parse = (lines: string[]) => lines.map(parseAppliTrackSiteLine).filter((site): site is AppliTrackSite => site !== null);
  const only = parse(parseCsvEnv(process.env.APPLITRACK_SITES));
  const sites = only.length > 0 ? only : parse(readPlatformDiscoveryLines('applitrack'));
  return Array.from(new Map(sites.map((site) => [site.district, site])).values());
}

function text(html: string): string {
  return html.replace(/<br\s*\/?>/gi, ' ').replace(/<[^>]+>/g, ' ').replace(/&nbsp;?/gi, ' ').replace(/&amp;/g, '&')
    .replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ').trim();
}

/** The postings in a district's Output.asp script: its document.write strings joined and unescaped, then each posting. */
export function parseAppliTrackOutput(script: string): AppliTrackPosting[] {
  const html = script
    .replace(/'\);\s*document\.write\('/g, '')
    .replace(/"\);\s*document\.write\("/g, '')
    .replace(/\\'/g, "'").replace(/\\"/g, '"').replace(/\\\//g, '/').replace(/\\n/g, '\n').replace(/\\r/g, '');
  const out: AppliTrackPosting[] = [];
  // p{job}_ on a district's site; p{job}_{member district} on a consortium's.
  const starts = [...html.matchAll(/<ul class=['"]postingsList['"] id=['"]p(\d+)_(\d*)['"]/g)];
  for (const [index, start] of starts.entries()) {
    const block = html.slice(start.index, starts[index + 1]?.index ?? html.length);
    const id = start[2] ? `${start[1]}_${start[2]}` : start[1];
    const title = text(block.match(/<td id=['"]wrapword['"][^>]*>([\s\S]*?)<\/td>/)?.[1] ?? '');
    if (!title) continue;
    const fields: Record<string, string> = {};
    for (const item of block.matchAll(/<li>\s*<span class=["']label["'][^>]*>\s*([^<]+?)\s*:?\s*<\/span>([\s\S]*?)<\/li>/g)) {
      fields[item[1].replace(/:$/, '').trim().toLowerCase()] = text(item[2]);
    }
    const description = text(block.split(new RegExp(`id=['"]DescriptionText${start[1]}_${start[2]}['"][^>]*>`))[1] ?? '');
    const outsideDistrict = block.match(/applyForOutsideDistrict\(\s*['"]([^'"]+)['"]/)?.[1];
    // The member's name: its District field, or County where the members are county school systems (West Virginia's).
    const member = fields.district || fields.county;
    out.push({ id, title, fields, description, ...(start[2] && member ? { district: member } : {}),
      ...(outsideDistrict ? { outsideDistrict } : {}) });
  }
  return Array.from(new Map(out.map((posting) => [posting.id, posting])).values());
}

function postedIso(value: string | undefined): string | undefined {
  const match = String(value ?? '').match(/^(\d{1,2})\/(\d{1,2})\/(\d{2,4})$/);
  if (!match) return undefined;
  const year = Number(match[3].length === 2 ? `20${match[3]}` : match[3]);
  const ms = Date.UTC(year, Number(match[1]) - 1, Number(match[2]));
  return Number.isFinite(ms) ? new Date(ms).toISOString() : undefined;
}

function employmentType(title: string, positionType: string): string {
  const raw = `${title} ${positionType}`;
  if (/\bsubstitute|\btemporary|\btemp\b|\bseasonal|\bsummer\b/i.test(raw)) return 'Temporary';
  if (/part[\s-]?time/i.test(raw)) return 'Part-time';
  return 'Full-time';
}

export function mapAppliTrackPosting(site: AppliTrackSite, posting: AppliTrackPosting): NormalizedPortalJob {
  const positionType = posting.fields['position type'] ?? '';
  return {
    title: posting.title,
    company: posting.district || site.name,
    location: site.place ? `${site.place}, US` : 'United States',
    remote: 'Unknown',
    type: employmentType(posting.title, positionType),
    sourceUrl: `${BASE_URL}/${site.district}/onlineapp/default.aspx?AppliTrackJobId=${posting.id}&AppliTrackLayoutMode=detail&AppliTrackViewPosting=1`,
    posted: postedIso(posting.fields['date posted']),
    description: posting.description,
    tags: ['AppliTrack', 'Education'],
    meta: [
      ...metaPairs('facility', posting.fields.location ?? ''),
      ...metaPairs('category', positionType.replace(/\/$/, '')),
      ...metaPairs('closing', posting.fields['closing date'] ?? ''),
    ],
  };
}

async function fetchOutput(district: string): Promise<AppliTrackPosting[]> {
  const url = `${BASE_URL}/${encodeURIComponent(district)}/onlineapp/jobpostings/Output.asp?all=1`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(120_000),
    headers: { Accept: 'text/javascript,text/html,*/*' },
  // The postings change daily.
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  return parseAppliTrackOutput(await response.text());
}

async function fetchSite(site: AppliTrackSite): Promise<NormalizedPortalJob[]> {
  // A posting repeated from a district's own site is that site's.
  return (await fetchOutput(site.district)).filter((posting) => !posting.outsideDistrict).map((posting) => mapAppliTrackPosting(site, posting));
}

/** A district's postings (one request holds them all), for `boards -- check applitrack`. `name` may carry `|place`. */
export async function fetchAppliTrackFirstPage(district: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const [siteName, place] = String(name ?? '').split('|').map((part) => part.trim());
  const jobs = await fetchSite({ district, name: siteName || district, ...(place ? { place } : {}) });
  return { jobs, total: jobs.length };
}

export async function fetchAllAppliTrackJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'AppliTrack',
    boards: getSites(),
    describeBoard: (site) => site.district,
    concurrency: Number(process.env.APPLITRACK_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.APPLITRACK_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchSite,
  });
}
