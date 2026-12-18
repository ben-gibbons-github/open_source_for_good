import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { getSourceTier } from '../scraping/core/CrossSourceDedupe.js';
import { isUnnamedEmployer } from '../scraping/core/UnnamedEmployer.js';
import { DerivedDataBuilder } from './derivedData.js';
import { FLAG_JOB_AUDIT, FLAG_JOB_IMPACT, FLAG_NO_DESCRIPTION } from './indexedJobInfo.js';
import { resolveEmployer, type EmployerMemo } from './indexedJobs.js';
import type { ComponentRanking, IndexScanCollector, IndexScanContext, IndexScanRow } from './maintenance.js';

// What each index maintenance scan collects (see maintenance.ts scanIndex).

export class DerivedDataCollector implements IndexScanCollector {
  readonly builder = new DerivedDataBuilder();

  add(row: IndexScanRow): void {
    this.builder.add(row);
  }
}

export interface IndexCorpusSummary {
  totalJobs: number;
  totalEmployers: number;
  totalSources: number;
  /** Jobs no scrape has returned in 45 days (searchable, shown as stale). */
  staleJobs: number;
}

/** The counts the client shows (server:config): jobs, companies and sources. */
export class CorpusCollector implements IndexScanCollector {
  private readonly employers = new Set<string>();
  private readonly sources = new Set<string>();
  private total = 0;
  private stale = 0;

  add(row: IndexScanRow, context: IndexScanContext): void {
    this.total += 1;
    if (context.unseen) this.stale += 1;
    const employer = row.company.trim().toLowerCase();
    if (employer && !isUnnamedEmployer(employer)) this.employers.add(employer);
    const source = String(row.source ?? context.componentName).trim().toLowerCase();
    if (source) this.sources.add(source);
  }

  summary(): IndexCorpusSummary {
    return { totalJobs: this.total, totalEmployers: this.employers.size, totalSources: this.sources.size, staleJobs: this.stale };
  }
}

export interface EmployerQueueEntry {
  /** Lower-cased company name, as AI data is keyed. */
  employerKey: string;
  employerName: string;
  jobCount: number;
  /** Title of the representative job. */
  title: string;
  representative: { componentName: string; jobKey: string };
}

/**
 * Companies with current (non-stale) jobs, with their job counts and one representative job each
 * (from the earliest-declared component, as the pool's first job was): what the background AI and
 * classification queues order and prompt by. Stale-only companies are left out, as before.
 */
interface QueueSource { count: number; rank: number; rid: number; jobKey: string; title: string; employerName: string }

/**
 * Each employer's open roles and the job its AI prompt is built from (the representative): one from its most direct
 * source (its own platform account before job boards, job boards before aggregators) holding the most of its jobs, so a
 * few stray jobs of a same-named organisation elsewhere don't steer the research (Target's prompt came from Target
 * Group's 3 Workable jobs, not Target Corporation's 15,616 on Workday). Ties go to the source declared first.
 */
export class EmployerQueueCollector implements IndexScanCollector {
  private readonly entries = new Map<string, { jobCount: number; sources: Map<string, QueueSource> }>();

  constructor(private readonly ranking: ComponentRanking) {}

  add(row: IndexScanRow, context: IndexScanContext): void {
    if (context.stale || isUnnamedEmployer(row.company)) return;
    const key = row.employer_key || 'unknown employer';
    let entry = this.entries.get(key);
    if (!entry) {
      entry = { jobCount: 0, sources: new Map() };
      this.entries.set(key, entry);
    }
    entry.jobCount += 1;
    const source = entry.sources.get(context.componentName);
    if (!source) {
      entry.sources.set(context.componentName, {
        count: 1, rank: this.ranking.declarationRank(context.componentName), rid: row.rid, jobKey: row.job_key, title: row.title,
        employerName: row.company.trim() || 'Unknown Employer',
      });
      return;
    }
    source.count += 1;
    if (row.rid < source.rid) {
      Object.assign(source, { rid: row.rid, jobKey: row.job_key, title: row.title, employerName: row.company.trim() || 'Unknown Employer' });
    }
  }

  result(): EmployerQueueEntry[] {
    return [...this.entries].map(([employerKey, { jobCount, sources }]) => {
      const [componentName, best] = [...sources].sort(([a, x], [b, y]) => getSourceTier(a) - getSourceTier(b) || y.count - x.count || x.rank - y.rank)[0];
      return { employerKey, employerName: best.employerName, jobCount, title: best.title, representative: { componentName, jobKey: best.jobKey } };
    });
  }
}

function scanRowAsJob(row: IndexScanRow, employer: ScrapedJob['scrapedEmployer']): ScrapedJob {
  return {
    name: row.title,
    company_name: row.company,
    location: '',
    remote: '',
    type: row.type,
    source: row.source ?? '',
    source_url: '',
    posted: '',
    description: '',
    location_lat: 0,
    location_lon: 0,
    impact_number: 0,
    audit_number: 0,
    audit_text: '',
    tags: [],
    scrapedEmployer: employer,
  };
}

/**
 * Debug coverage (SEARCH_DEBUG_ENABLED): jobs grouped by what the coverage stats read — company and
 * its employer record, source, description presence, legacy per-job AI fields.
 */
export class CoverageCollector implements IndexScanCollector {
  private readonly groups = new Map<string, { job: ScrapedJob; count: number }>();

  constructor(private readonly memo: EmployerMemo) {}

  add(row: IndexScanRow, context: IndexScanContext): void {
    const source = String(row.source ?? context.componentName);
    const hasDescription = (row.flags & FLAG_NO_DESCRIPTION) === 0;
    const jobAudit = (row.flags & FLAG_JOB_AUDIT) !== 0;
    const jobImpact = (row.flags & FLAG_JOB_IMPACT) !== 0;
    const employer = resolveEmployer(row.company, this.memo);
    const key = `${row.company.trim().toLowerCase()}\u0000${source}\u0000${hasDescription ? 1 : 0}${jobAudit ? 1 : 0}${jobImpact ? 1 : 0}`;
    const group = this.groups.get(key);
    if (group) {
      group.count += 1;
      return;
    }
    const job = scanRowAsJob(row, employer);
    job.source = source;
    job.description = hasDescription ? '-' : '';
    job.audit_number = jobAudit ? 1 : 0;
    job.impact_number = jobImpact ? 1 : 0;
    this.groups.set(key, { job, count: 1 });
  }

  forEach(callback: (job: ScrapedJob, count: number) => void): void {
    for (const { job, count } of this.groups.values()) callback(job, count);
  }
}
