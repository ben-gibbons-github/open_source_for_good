import type { ScrapedJob } from './ScrapedJob.js';
import { isUnnamedEmployer } from './UnnamedEmployer.js';

// First-party sources: the employer's own ATS or a government job service.
const PRIMARY_SOURCES = new Set([
  'Greenhouse', 'Lever', 'Ashby', 'Workable', 'WorkableSearch', 'Breezy', 'SmartRecruiters', 'Recruitee', 'Personio',
  'Rippling', 'Workday', 'iCIMS', 'Bamboo', 'Teamtailor', 'OracleRecruiting', 'Paylocity', 'UKG', 'Terra', 'USAJobs', 'Arbeitsagentur', 'JobRoom', 'Platsbanken',
  'Phenom', 'Eightfold', 'SuccessFactors', 'Taleo', 'EdJoin', 'SchoolSpring', 'CalCareers', 'MyCareersFuture', 'NHSJobs', 'TeachingVacancies', 'HelloWork', 'TaiwanJobs', 'Cornerstone', 'APEC', 'JazzHR', 'CareerPlug', 'Idealist', 'ApplicantPro', 'Symplr', 'HealthcareSource', 'AppliTrack', 'BrassRing', 'Hireology', 'PageUp', 'Jobvite', 'AdpMyJobs', 'AdpWorkforceNow', 'Avature', 'K12JobSpot', 'ChileBNE', 'FranceTravail',
]);

// Broad aggregators that mostly re-list jobs found elsewhere.
const AGGREGATOR_SOURCES = new Set([
  'Jooble', 'JoobleV2', 'Adzuna', 'LinkedInJobs', 'JSearch', 'TheirStack', 'TheMuse', 'Himalayas',
  'Remotive', 'WorkingNomads', 'JobicyRSS', 'RemoteCoRSS', 'DynamiteJobsRSS', 'ArbeitNow',
  'GeneralistIndeedRSS', 'GeneralistCraigslistRSS', 'Reed', 'Careerjet',
]);

const LEGAL_SUFFIX_PATTERN = /\b(?:incorporated|inc|llc|ltd|limited|corp|corporation|co|company|plc|gmbh|mbh|ag|sa|sas|bv|nv|pty|pte|oy|ab|srl|spa|kg|se|group|holding|holdings)\b/g;
const GENDER_MARKER_PATTERN = /\((?:m|w|f|d|x|h|mwd|fmd|all genders?)(?:\s*\/\s*(?:m|w|f|d|x|h|div))*\)|\b(?:m|f|w)\s*\/\s*(?:w|m|f)\s*\/\s*(?:d|x)\b|\(all genders\)/g;

function foldText(value: unknown): string {
  return String(value ?? '')
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/&/g, ' and ');
}

export function normalizeCompanyForDedupe(value: unknown): string {
  const folded = foldText(value).replace(/[^a-z0-9]+/g, ' ').trim();
  if (isUnnamedEmployer(folded)) {
    return '';
  }
  return folded.replace(LEGAL_SUFFIX_PATTERN, ' ').replace(/\s+/g, '');
}

export function normalizeTitleForDedupe(value: unknown): string {
  return foldText(value)
    .replace(GENDER_MARKER_PATTERN, ' ')
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}

export function normalizeCityForDedupe(value: unknown): string {
  const folded = foldText(value);
  if (/\bremote\b/.test(folded)) {
    return 'remote';
  }
  const firstSegment = folded.split(/[,/|;()–—]| - /)[0] ?? '';
  return firstSegment.replace(/[^a-z0-9]+/g, '');
}

export function buildCrossSourceFingerprint(job: ScrapedJob): string | null {
  const company = normalizeCompanyForDedupe(job.company_name);
  const title = normalizeTitleForDedupe(job.name);
  if (!company || title.length < 3) {
    return null;
  }
  return `${company}|${title}|${normalizeCityForDedupe(job.location)}`;
}

/** 0 for first-party sources (the employer's ATS, government services), 2 for broad aggregators, 1 otherwise. */
export function getSourceTier(componentName: string): number {
  if (PRIMARY_SOURCES.has(componentName)) return 0;
  if (AGGREGATOR_SOURCES.has(componentName)) return 2;
  return 1;
}

export interface CrossSourceDedupeResult {
  jobs: ScrapedJob[];
  removedCount: number;
  removedByComponent: Map<string, number>;
}

/**
 * Drops re-listings of the same role found by a less authoritative source
 * (company + title + city match). The employer's own ATS wins over niche boards,
 * which win over broad aggregators; ties go to the earlier component. Jobs from
 * the same component are never collapsed: one employer can post identical
 * titles as separate requisitions.
 */
export function dedupeJobsAcrossSources(componentJobs: Array<[componentName: string, jobs: ScrapedJob[]]>): CrossSourceDedupeResult {
  const bestByFingerprint = new Map<string, { rank: number; componentName: string }>();
  const fingerprintsByComponent = componentJobs.map(([componentName, jobs], componentOrder) => {
    const rank = getSourceTier(componentName) * 100_000 + componentOrder;
    return jobs.map((job) => {
      const fingerprint = buildCrossSourceFingerprint(job);
      if (fingerprint) {
        const best = bestByFingerprint.get(fingerprint);
        if (!best || rank < best.rank) {
          bestByFingerprint.set(fingerprint, { rank, componentName });
        }
      }
      return fingerprint;
    });
  });

  const kept: ScrapedJob[] = [];
  const removedByComponent = new Map<string, number>();
  componentJobs.forEach(([componentName, jobs], componentIndex) => {
    const fingerprints = fingerprintsByComponent[componentIndex];
    jobs.forEach((job, jobIndex) => {
      const fingerprint = fingerprints[jobIndex];
      if (!fingerprint || bestByFingerprint.get(fingerprint)?.componentName === componentName) {
        kept.push(job);
        return;
      }
      removedByComponent.set(componentName, (removedByComponent.get(componentName) ?? 0) + 1);
    });
  });

  let removedCount = 0;
  for (const count of removedByComponent.values()) removedCount += count;
  return { jobs: kept, removedCount, removedByComponent };
}
