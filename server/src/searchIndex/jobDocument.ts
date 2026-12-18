import { jobSeniorityCode } from './seniority.js';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import type { ScrapedEmployer } from '../scraping/core/ScrapedEmployer.js';
import { canonicalEmployerName, employerHasAnyAiData } from '../scraping/core/EmployerNameAlias.js';
import { buildCrossSourceFingerprint } from '../scraping/core/CrossSourceDedupe.js';
import { compactDescriptionText, sanitizeJobDescription } from '../scraping/core/ScrapeDescriptionUtils.js';
import { stripContactDetails } from '../scraping/core/ContactDetails.js';
import { isClosedJobPage } from '../scraping/core/pageSignals/PageSignalsStore.js';
import { repairGenericCachedJobTitles } from '../scraping/miscScrapers/CacheJobTitleRepair.js';
import { getEffectiveUnifiedCompanyAiScores } from '../searching/SearchCompanyAiUnified.js';
import { FILLER_TOKENS } from '../searching/FillerTokens.js';
import { FLAG_CLOSED, FLAG_JOB_AUDIT, FLAG_JOB_IMPACT, FLAG_NO_DESCRIPTION } from './indexedJobInfo.js';
import { detectLanguage, documentTerms, lowerWords, type StemLanguage } from './searchText.js';

// What the search index stores about one job: its bucket (one for every job: software has no location to split them by),
// its AI score level (index order), filter flags, the few fields search ranks
// by (title, company, ...), and its terms. Full postings stay in the jobs DB; a search
// loads them only for the page it returns.

export const SCORE_LEVELS = 1024;
export const ALL_BUCKET = 'all';
// Same caps as the in-memory haystack (JobTokenRecord.ts): search terms from the first 800 characters
// of each field, resume-matching terms from up to 6,000.
const SEARCH_FIELD_CAP = 800;
const SEARCH_TOTAL_CAP = 4_000;
const RESUME_FIELD_CAP = 6_000;

const COMPONENT_LANGUAGE: Record<string, StemLanguage> = {
  Arbeitsagentur: 'german', Platsbanken: 'swedish', JobRoom: 'german', WorkforceAustralia: 'english', JobBank: 'english', EdJoin: 'english', SchoolSpring: 'english', CalCareers: 'english',
  MyCareersFuture: 'english', APEC: 'french', Idealist: 'english', K12JobSpot: 'english', ChileBNE: 'spanish', FranceTravail: 'french', NHSJobs: 'english', TeachingVacancies: 'english', Reed: 'english',
};
// Careerjet tags each job with its locale's language code.
const LANGUAGE_CODES: Record<string, StemLanguage> = {
  en: 'english', de: 'german', fr: 'french', nl: 'dutch', es: 'spanish', it: 'italian', pt: 'portuguese', sv: 'swedish', da: 'danish',
  no: 'norwegian', fi: 'finnish', cs: 'czech', ro: 'romanian', hu: 'hungarian',
};
// EURES tags each job with its country code.
const COUNTRY_LANGUAGE: Record<string, StemLanguage> = {
  FR: 'french', NL: 'dutch', AT: 'german', DE: 'german', SE: 'swedish', CZ: 'czech', ES: 'spanish', NO: 'norwegian',
  FI: 'finnish', RO: 'romanian', IT: 'italian', SI: 'slovene', LU: 'french', MT: 'english', IE: 'english', DK: 'danish',
  PT: 'portuguese', HU: 'hungarian',
};

export interface IndexedJobDocument {
  jobKey: string;
  /** Hash of the fields the document is built from: an unchanged job only needs its last-seen time updated. */
  contentHash: number;
  bucket: string;
  level: number;
  flags: number;
  employerKey: string;
  employerAliasKey: string;
  postedMs: number | null;
  /** The ranking fields (see IndexedJobFields). */
  fields: IndexedJobFields;
  /** Cross-source re-listing fingerprint (company + title + city), hashed; null when too vague. */
  dupFingerprint: number | null;
  /** The job's level for the seniority filter (seniority.ts SENIORITY_CODE), 0 when the posting doesn't say. */
  seniority: number;
  language: StemLanguage | null;
  /** Unique terms of title, company, description (first 800 chars) and tags: what FTS matches. */
  searchTerms: string[];
  /** Terms with repeats, for resume matching: title (weighted), description, type. */
  titleTerms: string[];
  /** The title's words folded but not stemmed: exact matches rank above stem-only ones. */
  exactTitleTerms: string[];
  descriptionTerms: string[];
  typeTerms: string[];
}

/**
 * The posting fields search filters and ranks by. Values equal to what can be rebuilt from other
 * columns are left null: source when it is the component name, URL when the job key already has it
 * (most URLs are lower-case), posted when it parses to posted_ms (search only needs the instant).
 */
export interface IndexedJobFields {
  title: string;
  company: string;
  type: string;
  source: string | null;
  url: string | null;
  posted: string | null;
}

/**
 * The posting as the server shows and scores it: generic cached titles repaired, descriptions
 * compacted and stripped of HTML and of email addresses and phone numbers — the same steps a pool
 * load applies. Returns a copy.
 */
export function prepareIndexedJob(componentName: string, job: ScrapedJob): ScrapedJob {
  const [repaired] = repairGenericCachedJobTitles(componentName, [job]).jobs;
  const description = typeof repaired.description === 'string' ? compactDescriptionText(repaired.description) : repaired.description;
  return {
    ...repaired,
    name: sanitizeJobDescription(repaired.name),
    description: stripContactDetails(sanitizeJobDescription(description)),
  };
}

/** 32-bit FNV-1a over the fields a job's index document is built from. */
export function jobContentHash(job: ScrapedJob): number {
  const text = [job.name, job.company_name, job.type, job.posted, job.description, (job.tags ?? []).join('\u0001'),
    job.source, job.audit_number, job.impact_number, job.audit_text]
    .map((value) => String(value ?? '')).join('\u0000');
  let hash = 0x811c9dc5;
  for (let index = 0; index < text.length; index += 1) {
    hash ^= text.charCodeAt(index);
    hash = Math.imul(hash, 0x01000193);
  }
  return hash >>> 0;
}

/** 53-bit string hash (cyrb53): exact as a JS number, for fingerprints that must not collide in practice. */
export function hash53(text: string, seed = 0): number {
  let h1 = 0xdeadbeef ^ seed;
  let h2 = 0x41c6ce57 ^ seed;
  for (let index = 0; index < text.length; index += 1) {
    const code = text.charCodeAt(index);
    h1 = Math.imul(h1 ^ code, 2654435761);
    h2 = Math.imul(h2 ^ code, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507);
  h1 ^= Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507);
  h2 ^= Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return 4294967296 * (2097151 & h2) + (h1 >>> 0);
}

function cap(value: unknown, limit: number): string {
  const text = String(value ?? '');
  return text.length > limit ? text.slice(0, limit) : text;
}

function languageHint(componentName: string, job: ScrapedJob): StemLanguage | null {
  if (COMPONENT_LANGUAGE[componentName]) return COMPONENT_LANGUAGE[componentName];
  if (componentName === 'EURES') {
    const country = (job.tags ?? []).find((tag) => /^[A-Z]{2}$/.test(tag));
    return country ? COUNTRY_LANGUAGE[country] ?? null : null;
  }
  if (componentName === 'Careerjet') {
    const language = (job.tags ?? []).find((tag) => /^[a-z]{2}$/.test(tag));
    // Japanese, Chinese, Polish, ... aren't stemmed (CJK text is indexed in character pairs).
    return language ? LANGUAGE_CODES[language] ?? null : 'english';
  }
  // Most other sources (ATS boards, aggregators) are English; detection overrides this when the text says otherwise.
  return 'english';
}

/** 0..1: mean of the employer's impact, quality-of-life and audit scores; 0 until it has AI data. */
export function employerAiScore(employer: ScrapedEmployer | null | undefined): number {
  if (!employer || !employerHasAnyAiData(employer)) return 0;
  // 2026-10-26 (the owner: every surface shows the same scores): the index orders by the user-facing scores, so a display
  // layer or balance change moves the jobs (searchIndexRuntime.repositionScoredEmployers does the one-off move).
  const scores = getEffectiveUnifiedCompanyAiScores(employer);
  return (Math.min(scores.impactScore, 100) + Math.min(scores.qualityOfLifeScore, 100) + Math.min(scores.auditScore, 100)) / 300;
}

export function scoreLevel(aiScore: number): number {
  return Math.max(0, Math.min(SCORE_LEVELS - 1, Math.round(aiScore * (SCORE_LEVELS - 1))));
}

/** `job` must already be prepared (prepareIndexedJob). */
export function buildIndexedJobDocument(
  componentName: string,
  job: ScrapedJob,
  jobKey: string,
  employer: ScrapedEmployer | null | undefined,
  contentHash = jobContentHash(job),
): IndexedJobDocument {
  const company = String(job.company_name ?? '').trim();
  const title = String(job.name ?? '');
  const description = String(job.description ?? '');
  const titleWords = lowerWords(title);
  const descriptionWords = lowerWords(cap(description, RESUME_FIELD_CAP));
  const language = detectLanguage([...titleWords, ...descriptionWords], languageHint(componentName, job));
  const searchText = [
    cap(title, SEARCH_FIELD_CAP),
    cap(company, SEARCH_FIELD_CAP),
    cap(description, SEARCH_FIELD_CAP),
    (job.tags ?? []).map((tag) => cap(tag, SEARCH_FIELD_CAP)).join(' '),
  ].join(' ').slice(0, SEARCH_TOTAL_CAP);
  const postedText = job.posted instanceof Date ? job.posted.toISOString() : String(job.posted ?? '');
  const postedMs = Date.parse(postedText);
  const hasPostedMs = Number.isFinite(postedMs);
  const sourceUrl = String(job.source_url ?? '');
  const fingerprint = buildCrossSourceFingerprint(job);

  const flags = (description.trim().length === 0 ? FLAG_NO_DESCRIPTION : 0)
    | (Number(job.audit_number ?? 0) > 0 || String(job.audit_text ?? '').trim().length > 0 ? FLAG_JOB_AUDIT : 0)
    | (Number(job.impact_number ?? 0) > 0 ? FLAG_JOB_IMPACT : 0)
    | (isClosedJobPage(String(job.source_url ?? '')) ? FLAG_CLOSED : 0);

  return {
    jobKey,
    contentHash,
    bucket: ALL_BUCKET,
    level: scoreLevel(employerAiScore(employer)),
    flags,
    employerKey: company.toLowerCase(),
    employerAliasKey: canonicalEmployerName(company),
    postedMs: hasPostedMs ? postedMs : null,
    fields: {
      title,
      company: String(job.company_name ?? ''),
      type: String(job.type ?? ''),
      source: String(job.source ?? '') === componentName ? null : String(job.source ?? ''),
      url: jobKey === `url:${sourceUrl.trim().toLowerCase()}` && sourceUrl === sourceUrl.trim().toLowerCase() ? null : sourceUrl,
      posted: hasPostedMs ? null : postedText,
    },
    dupFingerprint: fingerprint ? hash53(fingerprint) : null,
    seniority: jobSeniorityCode(job, description),
    language,
    searchTerms: [...new Set(documentTerms(lowerWords(searchText), language, FILLER_TOKENS))],
    titleTerms: documentTerms(titleWords, language, FILLER_TOKENS),
    exactTitleTerms: [...new Set(documentTerms(titleWords, null, FILLER_TOKENS))],
    descriptionTerms: documentTerms(descriptionWords, language, FILLER_TOKENS),
    typeTerms: documentTerms(lowerWords(String(job.type ?? '')), language, FILLER_TOKENS),
  };
}
