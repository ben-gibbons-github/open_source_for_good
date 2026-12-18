import type { JobSalaryEstimate } from '../../salary/SalaryEstimates.js';
import { ScrapedEmployer } from "./ScrapedEmployer.js";
import type { SalarySource } from "./JobEnrichment.js";
import type { JobMetaTag } from "./JobMetaTags.js";

export interface JobLocationCoordinate {
  label: string;
  lat: number;
  lon: number;
}

export interface ScrapedJob {
  name: string;
  company_name: string;
  location: string;
  remote: string;
  location_lon: number;
  location_lat: number;
  location_coordinates?: JobLocationCoordinate[];
  description: string;
  /**
   * Set on jobs sent to the browser when `description` is only part of the posting (or none of it):
   * its page doesn't offer the text to job search engines (pageSignals/DescriptionDisplay.ts).
   */
  description_excerpt?: boolean;
  type: string;
  source: string;
  source_url: string;
  /**
   * The source's own id for the posting, for sources whose links change between requests (Careerjet
   * tracking links): when set, it identifies the job instead of source_url.
   */
  source_job_id?: string;
  posted: string | Date;
  salary_min?: number;
  salary_max?: number;
  salary_currency?: string;
  salary_period?: string;
  salary_is_estimated?: boolean;
  /** Where the salary came from: the source's own field, the description, or an estimate. */
  salary_source?: SalarySource;
  /** 'job page': the description came from the job's own page (its JobPosting markup) or its source's own details call (Oracle's
   * requisition details), the source's list giving only a stub; a later list's stub doesn't replace it. */
  description_source?: 'job page';
  /** Our estimate from public wage data, added to jobs a search returns when they post no pay; never stored. */
  salary_estimate?: JobSalaryEstimate;
  /** ISO timestamp of the most recent scrape that produced this record. */
  last_scraped_at?: string;
  impact_number: number;
  audit_number: number;
  audit_text: string;
  /** Memoized freshness score, recomputed when absent. */
  freshness_number?: number;
  /** ISO time a scrape last returned this job (set on jobs served from the search index). */
  last_seen_at?: string;
  /** No scrape has returned it in SCRAPED_JOB_UNSEEN_DAYS (45) days: zero freshness, shown as stale. */
  is_stale?: boolean;
  /** Its page is gone (404 or 410 at the last page check): the posting has closed. Left out of searches unless asked for. */
  is_closed?: boolean;
  tags: string[];
  /** Metadata tags: strings or [key, value] pairs, at most 100 (see JobMetaTags.ts). */
  meta?: JobMetaTag[];
  /**
   * Set on jobs sent to the browser when the employer shown is a staffing agency or a job board (MiddlemanEmployers.ts):
   * the job tile says so, as the scores shown are the agency's or the board's own.
   */
  middleman?: 'agency' | 'board';

  scrapedEmployer?: ScrapedEmployer;
}
