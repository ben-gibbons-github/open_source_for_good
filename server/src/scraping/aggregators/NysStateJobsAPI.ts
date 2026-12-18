import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, normalizeJobsWithCoordinates, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// New York State's own jobs site (StateJobsNY, statejobs.ny.gov, run by the Department of Civil Service): every open
// vacancy in state agencies, listed on one public table (vacancyTable.cfm) with a page per vacancy. The site has no
// robots.txt rules and its pages link no terms of use (only a privacy policy). The table is read once an hour at most;
// a vacancy's page is read once (it keeps its id while open), a second apart. The pages' "How to Apply" contacts (a
// person's name, phone and email) are left out.

const COMPONENT = 'NYSStateJobs';
const BASE = 'https://statejobs.ny.gov/public/';
const TABLE_URL = `${BASE}vacancyTable.cfm`;
const REQUEST_DELAY_MS = 1_000;
const EMIT_EVERY = 100;
const DAY_MS = 24 * 60 * 60 * 1000;

export interface NysVacancyRow {
  id: string;
  title: string;
  posted: string;
  deadline: string;
  agency: string;
  county: string;
}

function decodeEntities(value: string): string {
  return value.replace(/&#x([0-9a-f]+);/gi, (_, code: string) => String.fromCodePoint(parseInt(code, 16)))
    .replace(/&#(\d+);/g, (_, code: string) => String.fromCodePoint(Number(code)))
    .replace(/&nbsp;/g, ' ').replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
}

function cellText(html: string): string {
  return decodeEntities(html.replace(/<[^>]+>/g, ' ')).replace(/\s+/g, ' ').trim();
}

/** The vacancy table's rows: Item #, Title, Grade, Posted, Deadline, Agency, County. */
export function parseNysVacancyTable(html: string): NysVacancyRow[] {
  const rows: NysVacancyRow[] = [];
  for (const [, row] of html.matchAll(/<tr class="(?:odd|even)">([\s\S]*?)<\/tr>/g)) {
    const cells = Array.from(row.matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g), (match) => cellText(match[1]));
    const id = row.match(/vacancyDetailsView\.cfm\?id=(\d+)/)?.[1];
    if (!id || cells.length < 7) continue;
    rows.push({ id, title: cells[1], posted: cells[3], deadline: cells[4], agency: cells[5], county: cells[6] });
  }
  return rows;
}

/** A vacancy page's fields, label -> inner HTML of its value; a label's first appearance wins (the job's, not the contact's). */
export function parseNysVacancyFields(html: string): Map<string, string> {
  const fields = new Map<string, string>();
  for (const block of html.split('<p class="row">').slice(1)) {
    const match = block.match(/<span class="leftCol">([\s\S]*?)<\/span>\s*<span class="rightCol">([\s\S]*?)<\/span>\s*<\/p>/);
    if (!match) continue;
    const label = cellText(match[1]);
    if (label && !fields.has(label)) fields.set(label, match[2].trim());
  }
  return fields;
}

const SPECIAL_NAMES: Record<string, string> = {
  'Education Department, State': 'New York State Education Department',
  'Taxation & Finance, State': 'New York State Department of Taxation and Finance',
  'Insurance Fund, State': 'New York State Insurance Fund',
  'Empire State Development, NYS': 'Empire State Development',
  'Senate, NYS': 'New York State Senate',
  'Medicaid Inspector General, NYS Office of the': 'New York State Office of the Medicaid Inspector General',
  'Thruway Authority': 'New York State Thruway Authority',
  'Canal Corporation': 'New York State Canal Corporation',
  'Board of Elections': 'New York State Board of Elections',
  'Alcoholic Beverage Control': 'New York State Division of Alcoholic Beverage Control',
  'NYS Gaming Commission': 'New York State Gaming Commission',
  'Workers\' Compensation Board': 'New York State Workers\' Compensation Board',
  'Public Employment Relations Board': 'New York State Public Employment Relations Board',
  'Deferred Compensation Board': 'New York State Deferred Compensation Board',
  'Teachers\' Retirement System': 'New York State Teachers\' Retirement System',
  'Environmental Facilities Corporation': 'New York State Environmental Facilities Corporation',
  'Justice Center For The Protection Of People With Special Needs': 'New York State Justice Center for the Protection of People with Special Needs',
  'College of Optometry': 'SUNY College of Optometry',
};

/**
 * The employer in the style agencies use themselves: "Mental Health, Office of" -> "New York State Office of Mental Health";
 * "Health, Department of - Veterans Home at Oxford" -> "New York State Department of Health" (the home goes in the job's
 * details). SUNY campuses and authorities keep their own names.
 */
export function nysEmployer(agency: string): { name: string; facility?: string } {
  const [main, ...rest] = agency.split(/\s+-\s+/);
  const raw = main.replace(/\s+/g, ' ').trim();
  const facility = rest.join(' - ').trim() || undefined;
  if (SPECIAL_NAMES[raw]) return { name: SPECIAL_NAMES[raw], facility };
  const inverted = raw.match(/^(.+?),\s*((?:Department|Office|Division|Commission|Council)(?:\s+(?:of|for|on))?(?:\s+the)?(?:\s+Prevention\s+of)?)$/i);
  if (inverted) return { name: `New York State ${inverted[2]} ${inverted[1]}`, facility };
  return { name: raw, facility };
}

/** MM/DD/YY -> epoch ms (UTC midnight), or NaN. */
function parseShortDate(value: string): number {
  const match = value.match(/^(\d{1,2})\/(\d{1,2})\/(\d{2,4})$/);
  if (!match) return Number.NaN;
  const year = match[3].length === 2 ? 2000 + Number(match[3]) : Number(match[3]);
  return Date.UTC(year, Number(match[1]) - 1, Number(match[2]));
}

export function mapNysVacancy(row: NysVacancyRow, pageHtml: string, nowMs = Date.now()): NormalizedPortalJob | null {
  const deadlineMs = parseShortDate(row.deadline);
  if (Number.isFinite(deadlineMs) && deadlineMs < nowMs - DAY_MS) return null;
  const fields = parseNysVacancyFields(pageHtml);
  const text = (label: string) => cellText(fields.get(label) ?? '');
  const title = row.title.replace(/\s*-?\s*Vacancy ID#?\s*\d+\s*$/i, '').trim();
  if (!title) return null;
  const { name, facility } = nysEmployer(row.agency);
  // A city given as "TBD" (or "Various", "Statewide") says nothing: the county does, then the state.
  const vague = /^(?:tbd|to be determined|various|statewide|multiple|n\/?a)?$/i;
  const place = [text('City'), text('County'), row.county].find((value) => !vague.test(value.trim()));
  const location = place ? `${place}, NY, United States` : 'New York, United States';
  const sections: Array<[string, string]> = [['Duties', 'Duties Description'], ['Minimum qualifications', 'Minimum Qualifications'], ['Additional comments', 'Additional Comments']];
  const description = sections
    .map(([heading, label]) => (fields.get(label) ? `<h3>${heading}</h3><p>${fields.get(label)}</p>` : ''))
    .join('');
  const postedMs = parseShortDate(row.posted);
  const meta: Array<[string, string]> = [
    ['Agency', row.agency.trim()],
    ...(facility ? [['Facility', facility] as [string, string]] : []),
    ...(text('Salary Grade') ? [['Salary grade', text('Salary Grade')] as [string, string]] : []),
    ...(text('Occupational Category') ? [['Occupational category', text('Occupational Category')] as [string, string]] : []),
    ...(text('Bargaining Unit') ? [['Bargaining unit', text('Bargaining Unit')] as [string, string]] : []),
    ...(row.deadline ? [['Applications due', row.deadline] as [string, string]] : []),
  ];
  return {
    title,
    company: name,
    location,
    remote: /^yes/i.test(text('Telecommuting allowed?')) ? 'Hybrid' : 'Unknown',
    type: /part/i.test(text('Employment Type')) ? 'Part-time' : 'Full-time',
    sourceUrl: `${BASE}vacancyDetailsView.cfm?id=${row.id}`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: sanitizeJobDescription(description),
    tags: ['NYS Jobs', 'Government'],
    ...postedSalaryFromText(text('Salary Range'), location),
    meta,
  };
}

export async function fetchAllNysStateJobs(nowMs = Date.now()): Promise<ScrapedJob[]> {
  const table = await scraperFetch(TABLE_URL, { method: 'GET', signal: AbortSignal.timeout(120_000), headers: { Accept: 'text/html' } },
    { cacheScope: `table-${new Date(nowMs).toISOString().slice(0, 13)}` });
  if (!table.ok) throw new HttpStatusError(table.status, TABLE_URL, 'vacancy table');
  const rows = parseNysVacancyTable(await table.text());
  const found: ScrapedJob[] = [];
  let pending: NormalizedPortalJob[] = [];
  let failed = 0;
  const flush = async () => {
    if (pending.length === 0) return;
    const batch = await normalizeJobsWithCoordinates(COMPONENT, pending);
    pending = [];
    found.push(...batch);
    await emitPartialScrapedJobs(batch);
  };
  for (const row of rows) {
    if (isScrapeDeadlineReached()) break;
    let fromCache = false;
    try {
      // A vacancy keeps its page while open, so the cached copy serves until the cache lets it go.
      const url = `${BASE}vacancyDetailsView.cfm?id=${row.id}`;
      const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(60_000), headers: { Accept: 'text/html' } });
      fromCache = Boolean((response as Response & { fromCache?: boolean }).fromCache);
      const job = response.ok ? mapNysVacancy(row, await response.text(), nowMs) : null;
      if (job) pending.push(job);
    } catch (error) {
      failed += 1;
      if (failed <= 5) scrapeLog.warn(`[NYSStateJobs] vacancy ${row.id}: ${String(error)}`);
    }
    if (pending.length >= EMIT_EVERY) await flush();
    if (!fromCache) await new Promise((resolve) => setTimeout(resolve, REQUEST_DELAY_MS));
  }
  await flush();
  scrapeLog.info(`[NYSStateJobs] ${found.length} jobs from ${rows.length} vacancies (${failed} failed).`);
  return found;
}
