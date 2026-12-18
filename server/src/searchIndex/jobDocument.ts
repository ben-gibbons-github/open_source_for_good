import { jobSeniorityCode } from './seniority.js';
import { indexedPayOf } from '../salary/IndexedPay.js';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import type { ScrapedEmployer } from '../scraping/core/ScrapedEmployer.js';
import { canonicalEmployerName, employerHasAnyAiData } from '../scraping/core/EmployerNameAlias.js';
import { buildCrossSourceFingerprint } from '../scraping/core/CrossSourceDedupe.js';
import { compactDescriptionText, sanitizeJobDescription } from '../scraping/core/ScrapeDescriptionUtils.js';
import { stripContactDetails } from '../scraping/core/ContactDetails.js';
import { isClosedJobPage } from '../scraping/core/pageSignals/PageSignalsStore.js';
import { hidesForMinimumWage } from '../salary/MinimumWage.js';
import { repairGenericCachedJobTitles } from '../scraping/miscScrapers/CacheJobTitleRepair.js';
import { getEffectiveUnifiedCompanyAiScores } from '../searching/SearchCompanyAiUnified.js';
import { FILLER_TOKENS } from '../searching/FillerTokens.js';
import { detectCountryFromLocation, getJobLocations, isHybridJob, isRemoteJob } from '../searching/searchDistance/SearchDistance.js';
import { detectCountryFromTextValue } from '../searching/searchDistance/country.js';
import { isPurelyRemoteJob } from '../searching/searchDistance/remote.js';
import {
  FLAG_BELOW_MINIMUM_PAY, FLAG_CLOSED, FLAG_DESCRIPTION_HYBRID, FLAG_DESCRIPTION_REMOTE, FLAG_HYBRID, FLAG_JOB_AUDIT, FLAG_JOB_IMPACT, FLAG_NO_DESCRIPTION, FLAG_REMOTE,
} from './indexedJobInfo.js';
import { detectLanguage, documentTerms, lowerWords, type StemLanguage } from './searchText.js';
import { descriptionSaysHybrid, descriptionSaysRemote } from '../scraping/core/remoteFromText.js';

export { FLAG_HYBRID, FLAG_REMOTE } from './indexedJobInfo.js';

// What the search index stores about one job: where it lives (bucket = its country, or 'remote' /
// 'multi' / 'unknown'), its AI score level (index order), filter flags, the few fields search ranks
// by (title, company, location, ...), and its terms. Full postings stay in the jobs DB; a search
// loads them only for the page it returns.

export const SCORE_LEVELS = 1024;
export const REMOTE_BUCKET = 'remote';
export const MULTI_BUCKET = 'multi';
export const UNKNOWN_BUCKET = 'unknown';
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
  country: string | null;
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
  location: string;
  remote: string;
  type: string;
  source: string | null;
  url: string | null;
  posted: string | null;
  /** Coordinates the source itself provided (geocoded ones come from the location cache). */
  lat: number | null;
  lon: number | null;
  /** Country named in the description, kept only when the job's own location names none. */
  descriptionCountry: string | null;
  /** The posting's pay (salary/IndexedPay.ts), so the ranking scores the pay the tile shows (2026-10-17). */
  payMin: number | null;
  payMax: number | null;
  payCurrency: string | null;
  payPeriod: string | null;
  paySource: string | null;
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
  const text = [job.name, job.company_name, job.location, job.remote, job.type, job.posted, job.description, (job.tags ?? []).join('\u0001'),
    job.source, job.location_lat, job.location_lon, job.audit_number, job.impact_number, job.audit_text]
    .map((value) => String(value ?? '')).join('\u0000')
    // Pay isn't in the document, but whether it hides the job is (FLAG_BELOW_MINIMUM_PAY): a job it hides hashes apart,
    // so a change either way re-indexes the job, and every other job keeps the hash it had.
    + (hidesForMinimumWage(job) ? '\u0000below-minimum-pay' : '');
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

const countryByLocation = new Map<string, string | null>();
function countryOf(location: string): string | null {
  let country = countryByLocation.get(location);
  if (country === undefined) {
    country = detectCountryFromLocation(location);
    if (countryByLocation.size >= 500_000) countryByLocation.clear();
    countryByLocation.set(location, country);
  }
  return country;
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

function validCoordinate(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/** Meta key: the location rules (LOCATION_SCORING_VERSION) the index's buckets were assigned under. */
export const BUCKET_RULES_META = 'bucket_rules';

/** A job's bucket and (with one country) its country; `located` carries its employer, for the location fallback. */
function jobBucket(located: ScrapedJob): { bucket: string; country: string | null } {
  const countries = new Set<string>();
  for (const location of getJobLocations(located)) {
    const country = countryOf(location);
    if (country) countries.add(country);
  }
  const [onlyCountry] = countries;
  if (countries.size === 1) return { bucket: onlyCountry, country: onlyCountry };
  return { bucket: countries.size > 1 ? MULTI_BUCKET : isPurelyRemoteJob(located) ? REMOTE_BUCKET : UNKNOWN_BUCKET, country: null };
}

/** The bucket an indexed job belongs in under the current location rules (see maintenance.ts rebucketJobs). */
export function storedJobBucket(row: { company: string; location: string; remote: string; type: string }, employer: ScrapedEmployer | null): string {
  const job = { company_name: row.company, location: row.location, remote: row.remote, type: row.type, scrapedEmployer: employer ?? undefined };
  return jobBucket(job as ScrapedJob).bucket;
}

/** `job` must already be prepared (prepareIndexedJob). */
export function buildIndexedJobDocument(
  componentName: string,
  job: ScrapedJob,
  jobKey: string,
  employer: ScrapedEmployer | null | undefined,
  contentHash = jobContentHash(job),
): IndexedJobDocument {
  // Location fallback comes from the employer record, as in search scoring.
  const located: ScrapedJob = employer && job.scrapedEmployer !== employer ? { ...job, scrapedEmployer: employer } : job;
  const { bucket, country } = jobBucket(located);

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
  const lat = validCoordinate(job.location_lat);
  const lon = validCoordinate(job.location_lon);
  const hasSourceCoordinates = lat !== null && lon !== null && !(lat === 0 && lon === 0);
  // The job's own locations name no country: search falls back to the description (detectJobCountry).
  const ownLocationCountry = getJobLocations({ ...job, scrapedEmployer: undefined }).some((location) => countryOf(location) !== null);
  const fingerprint = buildCrossSourceFingerprint(job);

  const flags = (isRemoteJob(located) ? FLAG_REMOTE : 0)
    | (isHybridJob(located) ? FLAG_HYBRID : 0)
    | (descriptionSaysRemote(description) ? FLAG_DESCRIPTION_REMOTE : 0)
    | (descriptionSaysHybrid(description) ? FLAG_DESCRIPTION_HYBRID : 0)
    | (description.trim().length === 0 ? FLAG_NO_DESCRIPTION : 0)
    | (Number(job.audit_number ?? 0) > 0 || String(job.audit_text ?? '').trim().length > 0 ? FLAG_JOB_AUDIT : 0)
    | (Number(job.impact_number ?? 0) > 0 ? FLAG_JOB_IMPACT : 0)
    | (isClosedJobPage(String(job.source_url ?? '')) ? FLAG_CLOSED : 0)
    | (hidesForMinimumWage(job) ? FLAG_BELOW_MINIMUM_PAY : 0);

  return {
    jobKey,
    contentHash,
    bucket,
    country,
    level: scoreLevel(employerAiScore(employer)),
    flags,
    employerKey: company.toLowerCase(),
    employerAliasKey: canonicalEmployerName(company),
    postedMs: hasPostedMs ? postedMs : null,
    fields: {
      title,
      company: String(job.company_name ?? ''),
      location: String(job.location ?? ''),
      remote: String(job.remote ?? ''),
      type: String(job.type ?? ''),
      source: String(job.source ?? '') === componentName ? null : String(job.source ?? ''),
      url: jobKey === `url:${sourceUrl.trim().toLowerCase()}` && sourceUrl === sourceUrl.trim().toLowerCase() ? null : sourceUrl,
      posted: hasPostedMs ? null : postedText,
      lat: hasSourceCoordinates ? lat : null,
      lon: hasSourceCoordinates ? lon : null,
      descriptionCountry: ownLocationCountry ? null : detectCountryFromTextValue(`${description} ${job.type}`),
      ...indexedPayOf(job),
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
