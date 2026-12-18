import type { ScrapedJob } from '../ScrapedJob.js';
import { stripContactDetails } from '../ContactDetails.js';
import { isLicensedSource } from '../SourceCompliance.js';
import { getPageChecks, type PageCheck } from './PageSignalsStore.js';

// How much of a job's description the site shows (ScrapingPolicy.md, "Descriptions"). The whole text
// only where it's offered to us: licensed sources (their licence or API gives it) and pages carrying
// JobPosting markup (the employer offering the posting to job search engines). Elsewhere, and for pages
// not read yet, an excerpt and a link to the posting. A page's nosnippet means no text at all and
// max-snippet caps it. Search, matching and scoring still read the whole description on the server.

export const EXCERPT_CHARS = 300;

/** The text cut at a word boundary within `limit` characters, with an ellipsis when cut. */
export function excerptOf(text: string, limit: number): string {
  const trimmed = text.trim();
  if (trimmed.length <= limit) return trimmed;
  const cut = trimmed.slice(0, limit);
  const lastSpace = cut.search(/\s\S*$/);
  return `${(lastSpace > limit * 0.6 ? cut.slice(0, lastSpace) : cut).trimEnd()}…`;
}

/** The description the browser gets for a job, and whether it's only part of the posting. */
export function displayedDescription(componentName: string, description: string, check: PageCheck | undefined): { text: string; excerpt: boolean } {
  if (isLicensedSource(componentName)) return { text: description, excerpt: false };
  if (check?.nosnippet) return { text: '', excerpt: description.trim().length > 0 };
  const limit = check?.maxSnippet ?? (check?.jobPosting ? Number.POSITIVE_INFINITY : EXCERPT_CHARS);
  const text = Number.isFinite(limit) ? excerptOf(description, limit) : description;
  return { text, excerpt: text.length < description.trim().length };
}

/**
 * Applies displayedDescription to full postings about to go to the browser (changes them in place). Every posting,
 * licensed or not, also loses contact details first: rows stored before descriptions were cleaned on saving still have
 * them (ScrapingPolicy.md rule 9: "when jobs are saved and when they're shown").
 */
export function applyDescriptionRules(entries: ReadonlyArray<{ job: ScrapedJob; componentName: string | undefined }>): void {
  for (const { job } of entries) {
    if (job.description) job.description = stripContactDetails(String(job.description));
  }
  const checked = entries.filter((entry) => entry.componentName && !isLicensedSource(entry.componentName));
  const checks = getPageChecks(checked.map((entry) => String(entry.job.source_url ?? '').trim()));
  for (const { job, componentName } of checked) {
    const { text, excerpt } = displayedDescription(componentName!, String(job.description ?? ''), checks.get(String(job.source_url ?? '').trim()));
    job.description = text;
    if (excerpt) job.description_excerpt = true;
  }
}
