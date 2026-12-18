import { LEGACY_ROBOTS_TOKENS, ROBOTS_PRODUCT_TOKEN } from '../httpCache/ScraperIdentity.js';

// What a job page tells search engines about itself: robots meta tags and the X-Robots-Tag header
// (https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag), and whether it
// carries JobPosting structured data. See PageSignalsCheck.ts for what we do with each.

export interface PageDirectives {
  /** noindex, none, or an unavailable_after date that has passed: keep the page out of search. */
  noindex: boolean;
  /** nosnippet, or max-snippet:0: show no text from the page. */
  nosnippet: boolean;
  /** max-snippet:N, the most text to show (null when unset). */
  maxSnippet: number | null;
  /** JobPosting structured data (JSON-LD or microdata): the posting offered to job search engines. */
  jobPosting: boolean;
}

// Directives for every crawler, for ours, or for the big search engines' crawlers: a page kept out of
// Google's and Bing's results shouldn't be in ours either.
const ADDRESSEES = new Set(['robots', ROBOTS_PRODUCT_TOKEN, ...LEGACY_ROBOTS_TOKENS, 'googlebot', 'bingbot'].map((name) => name.toLowerCase()));
// Directives that take a value after a colon (so "max-snippet: 50" isn't read as a crawler's name).
const VALUED = new Set(['max-snippet', 'max-image-preview', 'max-video-preview', 'unavailable_after']);

function emptyDirectives(): PageDirectives {
  return { noindex: false, nosnippet: false, maxSnippet: null, jobPosting: false };
}

function apply(directives: PageDirectives, directive: string, nowMs: number): void {
  const [rawName, ...rest] = directive.split(':');
  const name = rawName.trim().toLowerCase();
  const value = rest.join(':').trim();
  if (name === 'noindex' || name === 'none') directives.noindex = true;
  else if (name === 'nosnippet') directives.nosnippet = true;
  else if (name === 'max-snippet') {
    const limit = Number.parseInt(value, 10);
    if (limit === 0) directives.nosnippet = true;
    else if (limit > 0) directives.maxSnippet = Math.min(directives.maxSnippet ?? limit, limit);
  } else if (name === 'unavailable_after') {
    const at = Date.parse(value);
    if (Number.isFinite(at) && at <= nowMs) directives.noindex = true;
  }
}

/**
 * Splits a directive list on commas, keeping an unavailable_after date whole ("unavailable_after:
 * Sunday, 01-Sep-2024 15:00:00 PST" has a comma of its own).
 */
function splitDirectives(list: string): string[] {
  const parts = list.split(',');
  const directives: string[] = [];
  for (let index = 0; index < parts.length; index += 1) {
    let part = parts[index].trim();
    const date = part.match(/unavailable_after\s*:\s*(.*)$/i);
    if (date && Number.isNaN(Date.parse(date[1])) && index + 1 < parts.length) part = `${part},${parts[++index]}`;
    if (part) directives.push(part);
  }
  return directives;
}

/** Reads an X-Robots-Tag value ("noindex", "googlebot: noindex, nofollow", "otherbot: noarchive"). */
export function applyXRobotsTag(directives: PageDirectives, header: string, nowMs = Date.now()): void {
  let addressee: string | null = null;
  for (const part of splitDirectives(header)) {
    let directive = part;
    const named = part.match(/^([a-z0-9_.-]+)\s*:\s*(.*)$/i);
    if (named && !VALUED.has(named[1].toLowerCase())) {
      addressee = named[1].toLowerCase();
      directive = named[2];
    }
    if (addressee === null || ADDRESSEES.has(addressee)) apply(directives, directive, nowMs);
  }
}

function attribute(tag: string, name: string): string | null {
  const match = tag.match(new RegExp(`\\b${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s>]+))`, 'i'));
  return match ? (match[1] ?? match[2] ?? match[3] ?? '') : null;
}

const JSON_LD_JOB_POSTING = /"@type"\s*:\s*(?:\[[^\]]*?)?"(?:https?:\/\/schema\.org\/)?JobPosting"/;
const MICRODATA_JOB_POSTING = /itemtype\s*=\s*["']https?:\/\/schema\.org\/JobPosting["']/i;

export function hasJobPostingMarkup(html: string): boolean {
  return JSON_LD_JOB_POSTING.test(html) || MICRODATA_JOB_POSTING.test(html);
}

/** Where the page's JobPosting markup starts (its JSON-LD @type or microdata itemtype), or -1. */
export function jobPostingMarkupIndex(html: string): number {
  const indexes = [html.search(JSON_LD_JOB_POSTING), html.search(MICRODATA_JOB_POSTING)].filter((index) => index >= 0);
  return indexes.length > 0 ? Math.min(...indexes) : -1;
}

/** The directives a page's X-Robots-Tag header and robots meta tags give us, and its markup. */
export function readPageDirectives(xRobotsTag: string | null, html: string, nowMs = Date.now()): PageDirectives {
  const directives = emptyDirectives();
  if (xRobotsTag) applyXRobotsTag(directives, xRobotsTag, nowMs);
  for (const [tag] of html.matchAll(/<meta\b[^>]*>/gi)) {
    const name = attribute(tag, 'name')?.trim().toLowerCase();
    if (!name || !ADDRESSEES.has(name)) continue;
    for (const directive of splitDirectives(attribute(tag, 'content') ?? '')) apply(directives, directive, nowMs);
  }
  directives.jobPosting = hasJobPostingMarkup(html);
  return directives;
}
