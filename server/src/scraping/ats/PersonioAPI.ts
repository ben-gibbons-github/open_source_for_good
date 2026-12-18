import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, seniorityPairs, type JobMetaTag } from '../core/JobMetaTags.js';
import { getDiscoveredBoardNames, getDiscoveredCompanySlugs } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, prettifyCompanySlug, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';

const DEFAULT_PERSONIO_CONCURRENCY = 3;
const DEFAULT_PERSONIO_REQUEST_DELAY_MS = 250;
// Standing "send us your CV" postings aren't openings.
const SPECULATIVE_APPLICATION_TITLE = /initiativbewerbung|unsolicited application|open application|spontaneous application|candidature spontan/i;

interface PersonioJob {
  title: string;
  company: string;
  location: string;
  department: string;
  employmentType: string;
  description: string;
  sourceUrl: string;
  posted?: string;
  meta: JobMetaTag[];
}

const readable = (code: string): string => code.replace(/_/g, ' ');

/** Personio's structured fields: level, years of experience, occupation, keywords (skills), schedule. */
function personioMeta(position: string): JobMetaTag[] {
  const years = getXmlTag(position, 'yearsOfExperience');
  return [
    ...seniorityPairs(getXmlTag(position, 'seniority')),
    ...metaPairs('experience_years', /^\d+(?:-\d+|\+)?$/.test(years) ? years : ''),
    ...metaPairs('employment_type', [getXmlTag(position, 'schedule'), getXmlTag(position, 'employmentType')].map(readable)),
    ...metaPairs('contract_type', getXmlTag(position, 'recruitingCategory')),
    ...metaPairs('department', getXmlTag(position, 'department')),
    ...metaPairs('category', readable(getXmlTag(position, 'occupationCategory'))),
    ...metaPairs('occupation', readable(getXmlTag(position, 'occupation'))),
    ...metaPairs('skill', getXmlTag(position, 'keywords').split(',').map((keyword) => keyword.trim()).slice(0, 30)),
  ];
}

function decodeXml(value: string): string {
  return value.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, '$1').replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/\s+/g, ' ').trim();
}

function getXmlTag(block: string, tag: string): string {
  const match = block.match(new RegExp(`<${tag}[^>]*>([\\s\\S]*?)<\\/${tag}>`, 'i'));
  return decodeXml(match?.[1] ?? '');
}

function getJobDescription(position: string): string {
  const sections = position.match(/<jobDescription>[\s\S]*?<\/jobDescription>/gi) ?? [];
  return sections
    .map((section) => {
      const heading = getXmlTag(section, 'name');
      const body = getXmlTag(section, 'value');
      return body ? (heading ? `${heading}: ${body}` : body) : '';
    })
    .filter(Boolean)
    .join('\n\n');
}

function parsePersonioJobs(xml: string, board: string): PersonioJob[] {
  const positions = xml.match(/<position\b[\s\S]*?<\/position>/gi) ?? [];
  return positions.flatMap((position) => {
    const id = getXmlTag(position, 'id');
    // The position's own <name> comes before any <jobDescription><name>.
    const title = getXmlTag(position.replace(/<jobDescriptions>[\s\S]*?<\/jobDescriptions>/i, ''), 'name');
    if (!id || !title || SPECULATIVE_APPLICATION_TITLE.test(title)) return [];
    return [{
      title,
      company: getXmlTag(position, 'subcompany'),
      location: getXmlTag(position, 'office') || getXmlTag(position, 'location') || 'Unknown',
      department: getXmlTag(position, 'department'),
      employmentType: [getXmlTag(position, 'schedule'), getXmlTag(position, 'employmentType')].filter(Boolean).join(' / ') || 'Unknown',
      description: getJobDescription(position) || getXmlTag(position, 'description'),
      sourceUrl: `https://${board}.jobs.personio.de/job/${encodeURIComponent(id)}`,
      posted: getXmlTag(position, 'createdAt') || undefined,
      meta: personioMeta(position),
    }];
  });
}

// Some boards give only the legal form as the subcompany ("GmbH" for ACCURE Battery Intelligence GmbH).
const LEGAL_FORM_ONLY = /^(?:g?gmbh(?:\s*&\s*co\.?\s*kg)?|ag|se|kg|ug|e\.?\s?v|eg|inc|llc|ltd|limited|corp|plc|b\.?\s?v|n\.?\s?v|s\.?\s?a\.?(?:\s?s)?|s\.?\s?r\.?\s?l|s\.?\s?l|s\.?\s?p\.?\s?a|a\/?s|ab|oy|aps|oü|kft|s\.?\s?r\.?\s?o|sp\.?\s?z\s?o\.?\s?o|pty\.?\s?ltd)\.?$/i;

// ...or a kind of contract instead of a company ("Contractor").
const NOT_A_COMPANY = /^(?:contractor|freelancer?|intern(?:ship)?|working student|werkstudent|employee|external)$/i;

export function isLegalFormOnly(name: string): boolean {
  return LEGAL_FORM_ONLY.test(name.trim());
}

function needsPageName(subcompany: string): boolean {
  return isLegalFormOnly(subcompany) || NOT_A_COMPANY.test(subcompany.trim());
}

const ENTITIES: Record<string, string> = { amp: '&', quot: '"', apos: "'", lt: '<', gt: '>', nbsp: ' ' };

/** The company in a board page's title: "Jobs at VMRay GmbH", "Jobs bei Deutsche Gesellschaft für Nachhaltiges Bauen - DGNB e.V.". */
export function personioPageCompany(html: string): string {
  const title = (html.match(/<title>([^<]*)<\/title>/i)?.[1] ?? '')
    .replace(/&(#\d+|[a-z]+);/gi, (entity, code: string) => (code.startsWith('#') ? String.fromCodePoint(Number(code.slice(1))) : ENTITIES[code.toLowerCase()] ?? entity))
    .replace(/\s+/g, ' ').trim();
  const match = title.match(/^(?:jobs|stellenangebote|karriere|offres d'emploi|empleos|ofertas de empleo|vacatures|lavora con noi|careers?)\s+(?:at|bei|chez|en|in|bij|presso|hos|på|w)\s+(.+)$/i);
  return match ? match[1].trim() : '';
}

/** The company's name from its board page (read at most monthly), or '' when the page doesn't give it. */
async function fetchPersonioPageCompany(board: string): Promise<string> {
  const response = await scraperFetch(`https://${encodeURIComponent(board)}.jobs.personio.de/?language=en`, {
    method: 'GET', redirect: 'manual', signal: AbortSignal.timeout(25_000), headers: { Accept: 'text/html' },
  }, { cacheScope: cacheScopeForDays(30) });
  if (!response.ok) {
    await response.body?.cancel();
    return '';
  }
  return personioPageCompany(await response.text());
}

export async function fetchPersonioBoard(board: string, boardName?: string): Promise<NormalizedPortalJob[]> {
  const url = `https://${encodeURIComponent(board)}.jobs.personio.de/xml?language=en`;
  // Closed accounts redirect to personio.com, which always answers bots with 429. Following it
  // would look like a rate limit and stop the whole run, so a redirect means a missing board.
  const response = await scraperFetch(url, {
    method: 'GET', redirect: 'manual', signal: AbortSignal.timeout(25_000), headers: { Accept: 'application/xml,text/xml;q=0.9,*/*;q=0.8' },
  });
  if (response.status >= 300 && response.status < 400) {
    throw new HttpStatusError(404, url, 'redirected (no such Personio company)');
  }
  if (!response.ok) {
    throw new HttpStatusError(response.status, response.url || board, response.statusText);
  }
  const jobs = parsePersonioJobs(await response.text(), board);
  // A subcompany that is only a legal form or a kind of contract gets the company named on the board's
  // page, and so do that board's jobs without one. Other boards' unnamed jobs keep the board's name.
  if (jobs.some((job) => job.company && needsPageName(job.company))) {
    const pageName = await fetchPersonioPageCompany(board).catch(() => '') || prettifyCompanySlug(board);
    for (const job of jobs) if (!job.company || needsPageName(job.company)) job.company = pageName;
  }
  for (const job of jobs) job.company ||= prettifyCompanySlug(board);
  // A name given in the board file wins: it tells apart employers whose own names are shared with another company.
  if (boardName) for (const job of jobs) job.company = boardName;
  return jobs.map((job) => ({
    title: job.title,
    company: job.company,
    location: job.location,
    remote: /remote|hybrid/i.test(job.location) ? 'Remote' : 'Unknown',
    type: job.employmentType,
    sourceUrl: job.sourceUrl,
    posted: job.posted,
    description: job.description,
    tags: ['Personio', job.department].filter(Boolean),
    meta: job.meta,
  }));
}

export async function fetchAllPersonioJobs(): Promise<ScrapedJob[]> {
  const boards = Array.from(new Set([
    ...parseCsvEnv(process.env.PERSONIO_BOARDS),
    ...getDiscoveredCompanySlugs('personio'),
  ]));

  const names = getDiscoveredBoardNames('personio');
  return scrapeBoards({
    source: 'Personio',
    boards,
    concurrency: Number(process.env.PERSONIO_CONCURRENCY || DEFAULT_PERSONIO_CONCURRENCY),
    requestDelayMs: Number(process.env.PERSONIO_REQUEST_DELAY_MS || DEFAULT_PERSONIO_REQUEST_DELAY_MS),
    fetchBoard: (board) => fetchPersonioBoard(board, names.get(board)),
  });
}
