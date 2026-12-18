import type { ScrapedJob } from './ScrapedJob.js';
import { experienceYearsFromText, metaValue, normalizeJobMetaTags, seniorityFromTitle, type JobMetaTag } from './JobMetaTags.js';

// Metadata added to every saved job, behind a switch in server/.env:
//   JOB_META_TAGS_ENABLED          the `meta` tags, plus seniority from the title and years of
//                                  experience from the description
// Defaults to on. Turned off, nothing new is written and served jobs hide what was stored
// (`npm run job-enrichment -- strip` removes it from the jobs DB). Salary enrichment was removed (2026-12-17):
// open source projects have no salary.

export type SalarySource = 'posted' | 'description' | 'estimated' | 'ai_estimate';

// Experience requirements past this point of a long posting are boilerplate.
const DESCRIPTION_TEXT_CAP = 30_000;

function isSwitchOn(value: string | undefined): boolean {
  return !/^(?:false|0|off|no)$/i.test(String(value ?? '').trim());
}

export function isMetaTagsEnabled(): boolean {
  return isSwitchOn(process.env.JOB_META_TAGS_ENABLED);
}

/** Tags cleaned and capped, with seniority and experience worked out when the source gave none. */
function enrichMeta(job: ScrapedJob): void {
  const tags: JobMetaTag[] = normalizeJobMetaTags(job.meta);
  if (metaValue(tags, 'seniority') === undefined) {
    const level = seniorityFromTitle(job.name);
    if (level) tags.push(['seniority', level], ['seniority_from', 'title']);
  }
  if (metaValue(tags, 'experience_years') === undefined) {
    const years = experienceYearsFromText(String(job.description ?? '').slice(0, DESCRIPTION_TEXT_CAP));
    if (years) tags.push(['experience_years', years], ['experience_years_from', 'description']);
  }
  const normalized = normalizeJobMetaTags(tags);
  if (normalized.length > 0) job.meta = normalized;
  else delete job.meta;
}

/** Adds meta tags to a job about to be saved (in place; returns it). */
export function enrichScrapedJob(job: ScrapedJob): ScrapedJob {
  if (isMetaTagsEnabled()) enrichMeta(job);
  else delete job.meta;
  return job;
}

/** Tags without the ones worked out from the title or description (they carry a "<key>_from" pair). */
function withoutDerivedTags(tags: JobMetaTag[]): JobMetaTag[] {
  const derived = new Set(tags.flatMap((tag) => (Array.isArray(tag) && tag[0].endsWith('_from') ? [tag[0].slice(0, -'_from'.length), tag[0]] : [])));
  return tags.filter((tag) => !(Array.isArray(tag) && derived.has(tag[0])));
}

/**
 * A stored job enriched again under the current rules: tags that were worked out (not given
 * by the source) are dropped and recomputed. In place; returns the job.
 */
export function reenrichScrapedJob(job: ScrapedJob, parts: { meta?: boolean } = {}): ScrapedJob {
  if (parts.meta === false) return job;
  if (isMetaTagsEnabled() && Array.isArray(job.meta)) job.meta = withoutDerivedTags(job.meta);
  if (isMetaTagsEnabled()) enrichMeta(job);
  else delete job.meta;
  return job;
}

/** Removes what enrichment added: meta tags. */
export function stripJobEnrichment(job: ScrapedJob, parts: { meta: boolean }): boolean {
  if (parts.meta && job.meta !== undefined) {
    delete job.meta;
    return true;
  }
  return false;
}

/**
 * A stored job as the switches say to serve it: hidden when a switch is off, filled in when it is on
 * but the job was saved before enrichment existed.
 */
export function applyJobEnrichmentSwitches(job: ScrapedJob): ScrapedJob {
  const metaOn = isMetaTagsEnabled();
  stripJobEnrichment(job, { meta: !metaOn });
  if (metaOn && job.meta === undefined) enrichMeta(job);
  return job;
}
