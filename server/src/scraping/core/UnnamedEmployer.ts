// Postings that name no employer (EURES passes on ~500k from employment services that keep the
// employer private) stay searchable under a placeholder, but there is no company behind them:
// they never get an employer AI audit, aren't counted or listed as a company, and aren't matched
// across sources by employer.

/** The company name given to postings that name no employer. */
export const UNNAMED_EMPLOYER = 'Employer not named';

// Placeholders scrapers use, after folding (see foldEmployerName).
const PLACEHOLDER_NAMES = new Set([
  '', 'employer not named', 'unknown', 'unknown company', 'unknown employer', 'adzuna employer', 'jooble employer',
  'reed employer', 'usajobs employer', 'confidential', 'confidential company', 'company confidential', 'anonymous',
  'private', 'n a', 'na', 'tbd', 'null', 'undefined',
]);

function foldEmployerName(name: unknown): string {
  return String(name ?? '')
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}

// A career site's default title where its employer never set a name ("Candidate Experience site", Oracle's;
// "All Jobs" or "DO NOT USE - ALL JOBS", Paylocity's), or an error page's ("Page not found": an Oracle site whose
// landing page no longer opens, 2026-10-06). As a company name it filed thousands of jobs from unrelated employers
// under one made-up company with one AI summary, so it counts as no name at all.
const SITE_TITLE_NAMES = new Set([
  'candidate experience site', 'all jobs', 'all positions', 'all openings', 'career', 'careers', 'career site', 'career portal',
  'careers portal', 'career opportunities', 'employment opportunities', 'job opportunities', 'job openings', 'jobs', 'open positions',
  'current openings', 'opportunities', 'external site', 'external career site', 'global career site', 'home page', 'default',
  'join', 'join our team', 'select where to post',
  'page not found', 'not found', '404', '404 not found', 'error', 'access denied', 'forbidden',
  'apply', 'talent acquisition', 'human resources', 'join us', 'open roles',
]);

// Each name's answer, kept (2026-10-17, the server optimizer: index scans ask twice for each of ~8.5 million rows, ~6 s of
// folding a scan, and the same few hundred thousand names recur). The answer depends on the text alone, and the lists
// above are fixed, so a kept answer can't go stale; the map is emptied when it reaches its limit.
const unnamedByName = new Map<string, boolean>();
const UNNAMED_BY_NAME_LIMIT = 200_000;

export function isUnnamedEmployer(name: unknown): boolean {
  const text = String(name ?? '');
  const known = unnamedByName.get(text);
  if (known !== undefined) return known;
  const folded = foldEmployerName(text);
  const unnamed = PLACEHOLDER_NAMES.has(folded) || SITE_TITLE_NAMES.has(folded) || /^(?:z )?do not use\b|\bdo not use$/.test(folded);
  if (unnamedByName.size >= UNNAMED_BY_NAME_LIMIT) unnamedByName.clear();
  unnamedByName.set(text, unnamed);
  return unnamed;
}

/** The name, or the unnamed-employer placeholder when it's no name at all (a placeholder or a site's default title). */
export function employerNameOrUnnamed(name: unknown): string {
  const text = String(name ?? '').trim();
  return isUnnamedEmployer(text) ? UNNAMED_EMPLOYER : text;
}
