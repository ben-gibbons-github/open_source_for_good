import type { ScrapedJob } from './ScrapedJob.js';
import { experienceYearsFromText, metaValue, normalizeJobMetaTags, seniorityFromTitle, type JobMetaTag } from './JobMetaTags.js';
import { parseSalaryFromText, plausiblePostedPay } from './SalaryText.js';

// Salary and metadata added to every saved job, each behind its own switch in server/.env:
//   JOB_SALARY_ENRICHMENT_ENABLED  salary_source, and pay parsed from the description when the source
//                                  gives none (salaries a source provides are kept either way)
//   JOB_META_TAGS_ENABLED          the `meta` tags, plus seniority from the title and years of
//                                  experience from the description
// Both default to on. Turned off, nothing new is written and served jobs hide what was stored
// (`npm run job-enrichment -- strip` removes it from the jobs DB).

export type SalarySource = 'posted' | 'description' | 'estimated' | 'ai_estimate';

// Pay usually sits near the end of long postings, but past this it's boilerplate.
const SALARY_TEXT_CAP = 30_000;

function isSwitchOn(value: string | undefined): boolean {
  return !/^(?:false|0|off|no)$/i.test(String(value ?? '').trim());
}

export function isSalaryEnrichmentEnabled(): boolean {
  return isSwitchOn(process.env.JOB_SALARY_ENRICHMENT_ENABLED);
}

export function isMetaTagsEnabled(): boolean {
  return isSwitchOn(process.env.JOB_META_TAGS_ENABLED);
}

function positive(value: unknown): number | undefined {
  const number = typeof value === 'string' ? Number(value) : value;
  return typeof number === 'number' && Number.isFinite(number) && number > 0 ? number : undefined;
}

function hasSalary(job: ScrapedJob): boolean {
  return positive(job.salary_min) !== undefined || positive(job.salary_max) !== undefined;
}

/**
 * Salary fields as numbers, low before high, checked for plausibility (plausiblePostedPay: a yearly amount labelled weekly
 * becomes yearly; one no period fits is dropped, and the description is read instead); a source's own salary is marked
 * posted or estimated.
 */
function enrichSalary(job: ScrapedJob): void {
  if (hasSalary(job)) {
    let min = positive(job.salary_min);
    let max = positive(job.salary_max);
    if (min !== undefined && max !== undefined && min > max) [min, max] = [max, min];
    // Pay read from the description was checked as it was read.
    const checked = job.salary_source === 'description' ? { min, max } : plausiblePostedPay(min, max, job.salary_currency, job.salary_period);
    if (checked) {
      job.salary_min = checked.min;
      job.salary_max = checked.max;
      if (checked.period) job.salary_period = checked.period;
      if (!job.salary_source) job.salary_source = job.salary_is_estimated ? 'estimated' : 'posted';
      if (job.salary_source === 'estimated' || job.salary_source === 'ai_estimate') job.salary_is_estimated = true;
      return;
    }
    delete job.salary_min;
    delete job.salary_max;
    delete job.salary_currency;
    delete job.salary_period;
    delete job.salary_source;
    delete job.salary_is_estimated;
  }
  const text = `${job.name ?? ''}\n${String(job.description ?? '').slice(0, SALARY_TEXT_CAP)}`;
  const parsed = parseSalaryFromText(text, { location: job.location });
  if (!parsed) return;
  job.salary_min = parsed.min;
  job.salary_max = parsed.max;
  job.salary_currency = parsed.currency;
  job.salary_period = parsed.period;
  job.salary_source = 'description';
  delete job.salary_is_estimated;
}

/** Tags cleaned and capped, with seniority and experience worked out when the source gave none. */
function enrichMeta(job: ScrapedJob): void {
  const tags: JobMetaTag[] = normalizeJobMetaTags(job.meta);
  if (metaValue(tags, 'seniority') === undefined) {
    const level = seniorityFromTitle(job.name);
    if (level) tags.push(['seniority', level], ['seniority_from', 'title']);
  }
  if (metaValue(tags, 'experience_years') === undefined) {
    const years = experienceYearsFromText(String(job.description ?? '').slice(0, SALARY_TEXT_CAP));
    if (years) tags.push(['experience_years', years], ['experience_years_from', 'description']);
  }
  const normalized = normalizeJobMetaTags(tags);
  if (normalized.length > 0) job.meta = normalized;
  else delete job.meta;
}

/** Adds salary and meta tags to a job about to be saved (in place; returns it). */
export function enrichScrapedJob(job: ScrapedJob): ScrapedJob {
  if (isSalaryEnrichmentEnabled()) enrichSalary(job);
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
 * A stored job enriched again under the current rules: pay and tags that were worked out (not given
 * by the source) are dropped and recomputed. In place; returns the job.
 */
export function reenrichScrapedJob(job: ScrapedJob, parts: { salary?: boolean; meta?: boolean } = {}): ScrapedJob {
  // Only the parts asked for: a salary-only backfill leaves the meta tags as stored (it once ran with the meta switch
  // turned off, which strips them, 2026-10-06's dry run: 74% of jobs would have lost theirs).
  const salary = parts.salary !== false;
  const meta = parts.meta !== false;
  if (salary && isSalaryEnrichmentEnabled() && job.salary_source === 'description') {
    delete job.salary_min;
    delete job.salary_max;
    delete job.salary_currency;
    delete job.salary_period;
    delete job.salary_source;
  }
  if (meta && isMetaTagsEnabled() && Array.isArray(job.meta)) job.meta = withoutDerivedTags(job.meta);
  if (salary && meta) return enrichScrapedJob(job);
  if (salary && isSalaryEnrichmentEnabled()) enrichSalary(job);
  if (meta) {
    if (isMetaTagsEnabled()) enrichMeta(job);
    else delete job.meta;
  }
  return job;
}

/** Removes what enrichment added: meta tags, salary_source, and pay parsed from the description. */
export function stripJobEnrichment(job: ScrapedJob, parts: { salary: boolean; meta: boolean }): boolean {
  let changed = false;
  if (parts.meta && job.meta !== undefined) {
    delete job.meta;
    changed = true;
  }
  if (parts.salary && job.salary_source !== undefined) {
    if (job.salary_source === 'description') {
      delete job.salary_min;
      delete job.salary_max;
      delete job.salary_currency;
      delete job.salary_period;
    }
    delete job.salary_source;
    changed = true;
  }
  return changed;
}

/**
 * A stored job as the switches say to serve it: hidden when a switch is off, filled in when it is on
 * but the job was saved before enrichment existed.
 */
export function applyJobEnrichmentSwitches(job: ScrapedJob): ScrapedJob {
  const salaryOn = isSalaryEnrichmentEnabled();
  const metaOn = isMetaTagsEnabled();
  stripJobEnrichment(job, { salary: !salaryOn, meta: !metaOn });
  if (salaryOn && !job.salary_source) enrichSalary(job);
  if (metaOn && job.meta === undefined) enrichMeta(job);
  return job;
}
