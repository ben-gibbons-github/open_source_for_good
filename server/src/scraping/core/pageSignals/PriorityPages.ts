import Database from 'better-sqlite3';
import { getCacheDb } from '../../../database/connection.js';
import { SEARCH_INDEX_FILE } from '../../../searchIndex/searchIndexPaths.js';
import type { StoredJobPage } from '../../db/ScrapedJobsDb.js';

// The job pages read first (2026-10-07, the owner's go-ahead for "Workday job details", on condition that the data is
// ethically sourced and credited): the stub-described ads of each employer with a published answer, so its pay
// transparency can be measured (python/own_data.py) without waiting for the walk over every stored job, which takes days.
// Workday's list gives only a requisition ID; its jobs' own pages offer the whole posting to search engines as JobPosting
// markup, and the page checks read them the way a search engine does (our crawler's name, robots.txt, noindex,
// Content-Signal), so the description comes from the same public page each job links to as its source.

// Sources whose lists give no description or a teaser (the salaries yardstick, 2026-10-06): their jobs' own pages may fill it.
export const STUB_SOURCES = ['Workday', 'OracleRecruiting', 'JazzHR', 'AdpWorkforceNow', 'AdpMyJobs', 'ApplicantPro', 'Taleo', 'Eightfold',
  'SuccessFactors', 'Breezy', 'Jobvite', 'HealthcareSource', 'Personio', 'iCIMS', 'Phenom', 'PageUp', 'BrassRing'];
/** Ads read per employer: enough for own_data's measure (5 sampled Workday ads count, 10 for "hidden"). */
export const PRIORITY_PER_EMPLOYER = 20;
/** An ad whose stored description is this long is whole (own_data.py MIN_DESCRIPTION). */
const WHOLE_DESCRIPTION_CHARS = 800;
/** Shorter, a stub the page checks fill (PageSignalsCheck.ts STUB_CANDIDATE_CHARS). */
const STUB_CHARS = 600;
/** Ads looked at per employer to find its stubs. */
const LOOK_AT = 60;

export type PriorityPage = StoredJobPage & { componentName: string };

/** The employers with a published answer, in key order. */
export function publishedEmployerKeys(): string[] {
  return (getCacheDb().prepare(`SELECT DISTINCT key FROM ai_batch_items WHERE task = 'company-ai' AND applied_at_ms > 0 ORDER BY key`)
    .all() as Array<{ key: string }>).map((row) => row.key);
}

/**
 * Up to `perEmployer` stub-described ads from STUB_SOURCES for each of these employers, skipping an employer that already
 * has that many whole ones there; and how many employers had any to read.
 */
export function stubPagesOfEmployers(keys: readonly string[], perEmployer = PRIORITY_PER_EMPLOYER): { pages: PriorityPage[]; employers: number } {
  const jobsDb = getCacheDb();
  // better-sqlite3, the library the server's own index connection uses (SearchIndexStore.ts): a second SQLite library in
  // the same process doesn't see that connection's POSIX locks, takes itself for the first and truncates the index's -shm
  // file under it, and its close() drops the process's locks; the server died of SIGBUS in the WAL index 8 times on
  // 2026-10-07 until this used node:sqlite's DatabaseSync (SqliteLibraries.test.ts).
  const indexDb = new Database(SEARCH_INDEX_FILE, { readonly: true, fileMustExist: true });
  try {
    const sample = indexDb.prepare(`SELECT c.name AS component, j.job_key AS jobKey, j.url AS url, j.company AS company FROM jobs j
      JOIN components c ON c.id = j.component_id WHERE j.employer_key = ? AND j.dup = 0 AND c.name IN (${STUB_SOURCES.map(() => '?').join(',')}) LIMIT ${LOOK_AT}`);
    const length = jobsDb.prepare(`SELECT length(json_extract(payload_json, '$.description')) AS chars FROM scraped_jobs WHERE component_name = ? AND job_key = ?`);
    const pages: PriorityPage[] = [];
    let employers = 0;
    for (const key of keys) {
      const rows = sample.all(key, ...STUB_SOURCES) as Array<{ component: string; jobKey: string; url: string | null; company: string }>;
      const withChars = rows.map((row) => ({ ...row, chars: Number((length.get(row.component, row.jobKey) as { chars?: number } | undefined)?.chars ?? 0) }));
      if (withChars.filter((row) => row.chars >= WHOLE_DESCRIPTION_CHARS).length >= perEmployer) continue;
      const stubs = withChars.filter((row) => row.chars < STUB_CHARS && row.url).slice(0, perEmployer);
      if (stubs.length === 0) continue;
      employers += 1;
      for (const row of stubs) pages.push({ rowid: 0, jobKey: row.jobKey, url: String(row.url), company: row.company, descriptionChars: row.chars, componentName: row.component });
    }
    return { pages, employers };
  } finally {
    indexDb.close();   // referenced until here: a collected handle finalizes its statements mid-loop
  }
}
