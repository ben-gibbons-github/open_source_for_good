import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildScrapedJobKey } from './JobKey.js';
import type { JobMetaTag } from './JobMetaTags.js';
import type { ScrapedJob } from './ScrapedJob.js';
import { UNNAMED_EMPLOYER, isUnnamedEmployer } from './UnnamedEmployer.js';

// Job boards, ad platforms and staffing agencies named as the employer of jobs that are another organisation's. The
// middleman's name, and its AI scores, sat on every job it passed on: Jobgether's quality-of-life score on 5,900 remote
// jobs at other companies. data/middlemen.txt lists them, one per line:
//
//   Name | kind [| Source]   # why            e.g.  Jobgether | board         Randstad | agency | !Workday
//
// kind "board": a job board, aggregator or ad platform (every job is another organisation's); "agency": a recruitment or
// staffing agency (its jobs are its clients', apart from its own recruiting and sales roles); "feed": a name that isn't an
// organisation hiring (hiring software, a feed, a placeholder or a template: "Dynamics ATS", "Particulier Employeur").
// Source limits a line to one scraper component, "!Source" to every other (an agency's own career site lists its staff
// jobs). Name matches ignoring case, accents and punctuation. A name with a staffing word ("Staffing", "Recruitment",
// "Interim", "Uitzendbureau"...) counts as an agency without a line (AGENCY_NAME; NOT_AGENCY keeps "Navy Recruiting
// Command" and the like out). A job whose ad plainly names its employer is filed under that employer, with the middleman
// kept as the link and a ["posted_via", name] meta tag (not shown); one whose ad doesn't stays under the middleman's own
// name (the user's call, 2026-10-02), except a feed's, which has no name to show ("Employer not named"). Applied to every
// job as it's saved (ScrapedJobsDb.ts) and once to the jobs already stored whenever the file changes (unlinkStoredMiddlemanJobs).

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
export const MIDDLEMEN_FILE = process.env.MIDDLEMEN_FILE?.trim() || path.resolve(moduleDir, '../../../data/middlemen.txt');

export type MiddlemanKind = 'board' | 'agency' | 'feed';
export interface Middleman {
  name: string;
  kind: MiddlemanKind;
  source?: string;
}
/** Folded name -> its lines (one for any source, or one per source). */
export type Middlemen = Map<string, Middleman[]>;

export function foldMiddlemanName(name: unknown): string {
  return String(name ?? '')
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}

export function parseMiddlemen(text: string): Middlemen {
  const middlemen: Middlemen = new Map();
  for (const raw of text.split('\n')) {
    const line = raw.replace(/\s+#.*$/, '').trim();
    if (!line || line.startsWith('#')) continue;
    const [name, kind, source] = line.split('|').map((part) => part.trim());
    const key = foldMiddlemanName(name);
    if (!key || (kind !== 'board' && kind !== 'agency' && kind !== 'feed')) continue;
    middlemen.set(key, [...(middlemen.get(key) ?? []), { name, kind, ...(source ? { source } : {}) }]);
  }
  return middlemen;
}

let loaded: { mtimeMs: number; middlemen: Middlemen; hash: string } | null = null;

function current(): { middlemen: Middlemen; hash: string } {
  let mtimeMs = -1;
  try {
    mtimeMs = statSync(MIDDLEMEN_FILE).mtimeMs;
  } catch {
    // No file: no middlemen.
  }
  if (!loaded || loaded.mtimeMs !== mtimeMs) {
    const text = mtimeMs >= 0 ? readFileSync(MIDDLEMEN_FILE, 'utf8') : '';
    loaded = { mtimeMs, middlemen: parseMiddlemen(text), hash: createHash('sha1').update(text).digest('hex').slice(0, 12) };
  }
  return loaded;
}

// Staffing words in an agency's name, in the languages our sources carry.
const AGENCY_NAME = /\b(?:staffing|recruitment|recruiting|recruiters?|personnel|interim|intérim|uitzend\w*|zeitarbeit|personaldienst\w*|personalvermittlung|personalservice|headhunt\w*|executive search|bemanning|henkilöstöpalvelu\w*|travail temporaire|temporary services|temp agency|manpower|workforce solutions|talent solutions)\b/i;
// ...unless the name is a public body's or an institution's own ("U.S. Army Recruiting Battalion", "Division of Personnel").
const NOT_AGENCY = /\b(?:navy|army|marine corps|air force|office of personnel management|department|division|county|city of|state of|university|college|school|hospital)\b/i;

function appliesTo(line: Middleman, componentName: string): boolean {
  if (!line.source) return true;
  return line.source.startsWith('!') ? line.source.slice(1) !== componentName : line.source === componentName;
}

export function middlemanFor(componentName: string, companyName: unknown, middlemen: Middlemen = current().middlemen): Middleman | null {
  const lines = middlemen.get(foldMiddlemanName(companyName));
  if (lines) return lines.find((line) => appliesTo(line, componentName)) ?? null;
  const name = String(companyName ?? '');
  return AGENCY_NAME.test(name) && !NOT_AGENCY.test(name) ? { name: name.trim(), kind: 'agency' } : null;
}

/**
 * Whether an employer is a staffing agency, job board or feed by its name (any line of middlemen.txt, whatever its source,
 * or a staffing word in the name): the scorecard gives it no social mission of its own (scorecard v6 AGENCY). The same test
 * as python/pay_level.is_middleman.
 */
export function isMiddlemanEmployer(companyName: unknown, middlemen: Middlemen = current().middlemen): boolean {
  if (middlemen.has(foldMiddlemanName(companyName))) return true;
  const name = String(companyName ?? '');
  return AGENCY_NAME.test(name) && !NOT_AGENCY.test(name);
}

function plainText(description: unknown): string {
  return String(description ?? '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&#39;|&rsquo;/g, "'")
    .replace(/[ \t]+/g, ' ')
    // "At <b>Sky</b>, we" reads "At Sky , we" once the tags are gone.
    .replace(/ ([,.;:!?])/g, '$1');
}

// An organisation's name as ads write it: up to five capitalised words ("BAE Systems", "Thames Water", "Marks & Spencer").
const NAME_WORD = String.raw`[A-Z0-9][\p{L}\p{N}&'’.-]*`;
const NAME = String.raw`${NAME_WORD}(?: (?:& )?${NAME_WORD}){0,4}`;
// Plain statements, in the ad's own words, of whom the job is with. A labelled field counts on its own; a phrase in the
// text only when the ad names the organisation again elsewhere.
const NAMED_EMPLOYER_PATTERNS: Array<{ pattern: RegExp; labelled: boolean }> = [
  { pattern: new RegExp(String.raw`(?:^|\n|\. )(?:Company|Employer|Hiring company|Organi[sz]ation) ?: ?(${NAME})`, 'gu'), labelled: true },
  { pattern: new RegExp(String.raw`\b[Jj]oin (?:the )?(${NAME})(?=,|\.|!|'s |’s | and | as | in | to | where | today| team)`, 'gu'), labelled: false },
  { pattern: new RegExp(String.raw`\b[Aa]t (${NAME}),? (?:we|our|you)\b`, 'gu'), labelled: false },
  { pattern: new RegExp(String.raw`\b(${NAME}) is (?:an?|proud to be an?) (?:[Ee]qual [Oo]pportunit|EEO\b|[Aa]ffirmative)`, 'gu'), labelled: false },
];
// Words that start a phrase, not a name ("Join Our Team", "At This Time, we").
const NOT_A_NAME = new Set([
  'our', 'us', 'we', 'you', 'your', 'a', 'an', 'this', 'that', 'these', 'their', 'its', 'it', 'team', 'company', 'client', 'clients',
  'employer', 'job', 'jobs', 'role', 'position', 'location', 'salary', 'description', 'about', 'overview', 'summary',
  'responsibilities', 'requirements', 'benefits', 'join', 'apply', 'today', 'now', 'hiring', 'remote', 'hybrid', 'full', 'part',
  'contract', 'temporary', 'permanent', 'all', 'every', 'each', 'some', 'many', 'one', 'my', 'them', 'they', 'what', 'who', 'where',
  'when', 'why', 'how', 'if', 'as', 'in', 'on', 'for', 'with', 'by', 'times', 'time', 'least', 'present', 'first', 'last', 'home', 'work',
]);
// Words that are a name only with others ("Worldwide Clinical Trials", "United Utilities"), never alone ("Join Worldwide").
const NOT_A_NAME_ALONE = new Set([
  'inc', 'finance', 'children', 'central', 'worldwide', 'global', 'international', 'group', 'national', 'american', 'united', 'north',
  'south', 'east', 'west', 'new', 'senior', 'junior', 'lead', 'head', 'chief', 'manager', 'director', 'engineer', 'nurse', 'locations',
  'operations', 'healthcare', 'health', 'services', 'solutions', 'partners', 'consulting', 'recruitment', 'staffing',
]);
// Hiring software, job boards and feeds: an ad mentions them ("apply on Lever", "Join ATOMS") but they aren't the employer.
const PLATFORM_NAMES = new Set([
  'lever', 'greenhouse', 'workday', 'workable', 'icims', 'indeed', 'linkedin', 'glassdoor', 'jooble', 'adzuna', 'reed', 'appcast', 'atoms',
  'jobgether', 'ziprecruiter', 'monster', 'careerbuilder', 'handshake', 'ashby', 'smartrecruiters', 'teamtailor', 'personio', 'recruitee',
  'bamboohr', 'jazzhr', 'breezy', 'paylocity', 'adp', 'ukg', 'taleo', 'successfactors', 'phenom', 'eightfold', 'avature', 'jobvite',
  'applicantpro', 'careerplug', 'pinpoint', 'hireology', 'rippling', 'workstream', 'fountain',
]);
// A field label the name runs into ("Company: Uptalent.io Location: Remote").
const TRAILING_LABEL = / (?:Location|Locations|Job|Jobs|Salary|Title|Type|Category|Department|Industry|Date|Posted|Reference|Ref|Contract|Hours|Pay|Duration|Start|Closing|Apply)$/;

/**
 * Whether a name an ad gives is the middleman's own: its leading word ("Pulse" for Pulse Healthcare, "Aya" for Aya Healthcare)
 * or a phrase holding its whole name ("Chez AGO JOBS & HR"). A client named after the agency's own words isn't ("Royal Mail" in
 * "Pertemps Royal Mail": Pertemps recruiting for Royal Mail).
 */
function isMiddlemansOwn(name: string, middleman: Middleman): boolean {
  const own = foldMiddlemanName(middleman.name).split(' ').filter(Boolean);
  const found = foldMiddlemanName(name).split(' ').filter(Boolean);
  if (own.length === 0 || found.length === 0) return false;
  if (found[0] === own[0]) return true;
  return ` ${found.join(' ')} `.includes(` ${own.join(' ')} `);
}

function occurrences(text: string, phrase: string): number {
  let count = 0;
  for (let at = text.indexOf(phrase); at >= 0; at = text.indexOf(phrase, at + phrase.length)) count += 1;
  return count;
}

/** The employer an ad passed on by a middleman plainly names (twice or more), or ''. */
export function namedEmployer(description: unknown, middleman: Middleman, middlemen: Middlemen): string {
  const text = plainText(description).slice(0, 8000);
  for (const { pattern, labelled } of NAMED_EMPLOYER_PATTERNS) {
    for (const match of text.matchAll(pattern)) {
      let name = match[1].replace(/[.’'-]+$/, '').trim();
      while (TRAILING_LABEL.test(name)) name = name.replace(TRAILING_LABEL, '').trim();
      const words = name.split(' ');
      const first = (words[0] === 'The' && words.length > 1 ? words[1] : words[0]).toLowerCase();
      const folded = foldMiddlemanName(name);
      if (NOT_A_NAME.has(first) || (words.length === 1 && NOT_A_NAME_ALONE.has(first)) || folded.length < 2 || /^\d+$/.test(folded)) continue;
      if (PLATFORM_NAMES.has(folded) || PLATFORM_NAMES.has(foldMiddlemanName(words[0]))) continue;
      if (isMiddlemansOwn(name, middleman) || middlemen.has(folded) || isUnnamedEmployer(name)) continue;
      // One passing phrase isn't enough to file the job under a name: the ad names it again.
      if (!labelled && occurrences(text, name) < 2) continue;
      return name;
    }
  }
  return '';
}

// An agency's own staff roles stay its own: a recruiting or sales title, in an ad that doesn't say it's for a client.
const OWN_ROLE_TITLE = /\b(?:recruit(?:er|ers|ment consultant|ment manager|ing (?:manager|consultant|coordinator|lead|specialist|partner))|talent acquisition|resourcer|sourcer|account (?:manager|executive|director)|branch manager|business development|business manager|staffing (?:specialist|manager|consultant|coordinator)|sales (?:executive|manager|consultant))\b/i;
const FOR_A_CLIENT = /\b(?:our|a|one of our|for (?:our|a)) (?:\w+ ){0,2}client\b|\bclient(?:'s)? (?:company|site)\b|\bon behalf of\b|\bnotre client|\bonze (?:klant|partner|opdrachtgever)\b|\bunser(?:em|en)? (?:Kunde|Kunden|Mandant)|\bnuestro cliente\b|\bil nostro cliente\b/i;

export function isAgencysOwnRole(job: Pick<ScrapedJob, 'name' | 'description'>): boolean {
  return OWN_ROLE_TITLE.test(String(job.name ?? '')) && !FOR_A_CLIENT.test(plainText(job.description));
}

/**
 * The job filed under the employer its ad names when a middleman passed it on; when the ad names none, the same job (still
 * under the middleman), or for a feed's job "Employer not named". The same job when no middleman passed it on.
 */
export function middlemanFreeJob(componentName: string, job: ScrapedJob, middlemen: Middlemen = current().middlemen): ScrapedJob {
  const middleman = middlemanFor(componentName, job.company_name, middlemen);
  if (!middleman) return job;
  if (middleman.kind === 'agency' && isAgencysOwnRole(job)) return job;
  const named = namedEmployer(job.description, middleman, middlemen);
  if (!named && middleman.kind !== 'feed') return job;
  const meta: JobMetaTag[] = [
    ...(job.meta ?? []).filter((tag) => !(Array.isArray(tag) && tag[0] === 'posted_via')),
    ['posted_via', middleman.name],
  ];
  return { ...job, company_name: named || UNNAMED_EMPLOYER, meta, scrapedEmployer: undefined };
}

/**
 * Marks the postings going to the browser whose employer shown is a staffing agency or a job board (the job tile's badge):
 * their ads named no other employer, or they're an agency's own roles. A feed's jobs show "Employer not named" instead.
 */
export function markMiddlemanEmployers(entries: ReadonlyArray<{ job: ScrapedJob; componentName: string | undefined }>, middlemen: Middlemen = current().middlemen): void {
  for (const { job, componentName } of entries) {
    const middleman = componentName ? middlemanFor(componentName, job.company_name, middlemen) : null;
    if (middleman && middleman.kind !== 'feed') job.middleman = middleman.kind;
  }
}

const MARKER_DIR = path.resolve(moduleDir, '../../../cache/source-purge');
// Bumped when the rules change, so the stored jobs are gone over again once: 2 (2026-10-02) keeps an agency's own name and
// hiring software out of what an ad is taken to name, and checks the jobs earlier runs moved; 3 (2026-10-02) leaves a job
// whose ad names no employer under its middleman (feeds aside), so the jobs moved to "Employer not named" go back.
const RULES_VERSION = 3;
let inFlight: Promise<number> | null = null;

function postedVia(job: ScrapedJob): string {
  const tag = (job.meta ?? []).find((entry) => Array.isArray(entry) && entry[0] === 'posted_via');
  return Array.isArray(tag) ? tag[1] : '';
}

/**
 * The job as the current list and rules file it, from the middleman that passed it on: under the employer its ad names, or
 * "Employer not named", or back under the middleman's name (without the tag) when it's no longer listed.
 */
export function refiledMiddlemanJob(componentName: string, job: ScrapedJob, middlemen: Middlemen = current().middlemen): ScrapedJob {
  const via = postedVia(job);
  if (!via) return job;
  const original = { ...job, company_name: via, meta: (job.meta ?? []).filter((entry) => !(Array.isArray(entry) && entry[0] === 'posted_via')) };
  const refiled = middlemanFreeJob(componentName, original, middlemen);
  return refiled.company_name === job.company_name ? job : refiled;
}

/**
 * Files the stored jobs of listed middlemen under the employers their ads name (else "Employer not named"), in the jobs
 * DB and the search index, keeping when each was last seen. Runs once per version of the file. The middleman's own AI
 * answer stays: it still describes the middleman, for its own staff roles.
 */
export function unlinkStoredMiddlemanJobs(): Promise<number> {
  // The startup run and the watch never overlap: a second call waits for the one under way.
  inFlight ??= unlinkStoredMiddlemanJobsOnce().finally(() => { inFlight = null; });
  return inFlight;
}

async function unlinkStoredMiddlemanJobsOnce(): Promise<number> {
  const { middlemen, hash } = current();
  const marker = path.join(MARKER_DIR, `middlemen-${hash}-v${RULES_VERSION}`);
  if (middlemen.size === 0 || existsSync(marker)) return 0;
  const { getSearchIndex } = await import('../../searchIndex/searchIndexRuntime.js');
  const store = getSearchIndex()?.store;
  if (!store) return 0;
  const { readStoredJobs, rewriteStoredJobPayloads } = await import('../db/ScrapedJobsDb.js');
  // Every spelling of a listed name the index holds (employer keys are lowercased names).
  const employers = store.db.prepare('SELECT employer_key, name FROM employers').all() as Array<{ employer_key: string; name: string }>;
  const listed = employers.filter(({ name }) => middlemen.has(foldMiddlemanName(name)) || (AGENCY_NAME.test(name) && !NOT_AGENCY.test(name)));
  const jobsOf = store.db.prepare('SELECT component_id, job_key FROM jobs WHERE employer_key = ?');
  let moved = 0;
  let named = 0;
  let kept = 0;
  for (const { employer_key: employerKey } of listed) {
    const byComponent = new Map<string, string[]>();
    for (const row of jobsOf.all(employerKey) as Array<{ component_id: number; job_key: string }>) {
      const componentName = store.componentNameOf(row.component_id);
      if (componentName) byComponent.set(componentName, [...(byComponent.get(componentName) ?? []), row.job_key]);
    }
    for (const [componentName, keys] of byComponent) {
      for (let start = 0; start < keys.length; start += 500) {
        const changed = readStoredJobs(componentName, keys.slice(start, start + 500))
          .map(({ jobKey, job, lastSeenMs }) => ({ jobKey, before: job, job: middlemanFreeJob(componentName, job, middlemen), lastSeenMs }))
          // A job without an ID or address is keyed by its employer name too: moving it would orphan its row, so it's left.
          .filter(({ jobKey, before, job }) => job !== before && buildScrapedJobKey(job) === jobKey);
        kept += Math.min(500, keys.length - start) - changed.length;
        named += changed.filter(({ job }) => job.company_name !== UNNAMED_EMPLOYER).length;
        moved += await rewriteStoredJobPayloads(componentName, changed);
        await new Promise<void>((resolve) => setImmediate(resolve));
      }
    }
  }
  // Jobs earlier runs moved (they carry a posted_via tag): filed again under the current list and rules, a few thousand rows at a time.
  const { getCacheDb } = await import('../../database/connection.js');
  const page = getCacheDb().prepare('SELECT rowid, component_name, job_key, payload_json, COALESCE(last_seen_at_ms, updated_at_ms) AS seen FROM scraped_jobs WHERE rowid > ? ORDER BY rowid LIMIT 5000');
  let refiled = 0;
  for (let after = 0; ;) {
    const rows = page.all(after) as Array<{ rowid: number; component_name: string; job_key: string; payload_json: string; seen: number }>;
    if (rows.length === 0) break;
    after = rows[rows.length - 1].rowid;
    const byComponent = new Map<string, Array<{ job: ScrapedJob; lastSeenMs: number }>>();
    for (const row of rows) {
      if (!row.payload_json.includes('"posted_via"')) continue;
      const job = JSON.parse(row.payload_json) as ScrapedJob;
      const again = refiledMiddlemanJob(row.component_name, job, middlemen);
      if (again === job || buildScrapedJobKey(again) !== row.job_key) continue;
      byComponent.set(row.component_name, [...(byComponent.get(row.component_name) ?? []), { job: again, lastSeenMs: Number(row.seen) }]);
    }
    for (const [componentName, changed] of byComponent) refiled += await rewriteStoredJobPayloads(componentName, changed);
    await new Promise<void>((resolve) => setImmediate(resolve));
  }
  mkdirSync(MARKER_DIR, { recursive: true });
  writeFileSync(marker, `${new Date().toISOString()} moved ${moved} job(s) (${named} to the employer their ad names); ${kept} kept; ${refiled} moved earlier filed again\n`);
  console.log(`[Middlemen] ${moved} stored job(s) passed on by ${listed.length} listed middleman name(s) are no longer filed under them ` +
    `(${named} under the employer their ad names, the rest "${UNNAMED_EMPLOYER}"); ${kept} kept (the agencies' own roles, or keyed by name); ` +
    `${refiled} moved by an earlier run filed again under the current rules.`);
  return moved + refiled;
}

const WATCH_MS = 5 * 60_000;
let watchTimer: NodeJS.Timeout | null = null;

/** Applies the file to the stored jobs whenever it changes while the server runs (checked every 5 minutes). */
export function startMiddlemenWatch(): void {
  if (watchTimer) return;
  let running = false;
  watchTimer = setInterval(() => {
    if (running) return;
    running = true;
    unlinkStoredMiddlemanJobs()
      .catch((error) => console.error('[Middlemen] Unlinking stored jobs failed:', error))
      .finally(() => { running = false; });
  }, WATCH_MS);
  watchTimer.unref();
}
