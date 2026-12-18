import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { SITE_URL_IS_PLACEHOLDER } from '../core/httpCache/ScraperIdentity.js';

// Open Source for Good's own source: open issues that maintainers have marked as welcoming newcomers ("good first issue",
// "help wanted"), read through GitHub's official REST search API (https://docs.github.com/en/rest/search/search#search-issues-and-pull-requests).
// An API built for tools like this one; not a scrape of github.com pages. What is kept: the issue's title and link, the repository it
// belongs to, its labels, the language and a short trimmed excerpt of the text. What is NOT kept: who opened or commented on it (a private
// person's details), assignees, e-mail addresses and @mentions (stripped from the excerpt).
//
// Politeness: our own User-Agent through scraperFetch (robots.txt, request log), the API's rate limit read from its headers
// (x-ratelimit-remaining, x-ratelimit-reset, retry-after) with a pause between requests, and an optional token
// (OPEN_SOURCE_GITHUB_TOKEN, never committed, never logged) which raises the limit from 10 to 30 search requests a minute.
// Nothing runs while OPEN_SOURCE_SITE_URL is the placeholder: the User-Agent must link to a page that explains the crawler.

const DEFAULT_API_BASE = 'https://api.github.com';
const DEFAULT_LABELS = ['good first issue', 'help wanted'];
const DEFAULT_LANGUAGES = ['JavaScript', 'TypeScript', 'Python', 'Java', 'Go', 'Rust', 'C++', 'C#', 'PHP', 'Ruby', 'Kotlin', 'Swift', 'C', 'Dart', 'Scala', 'Elixir', 'Haskell', 'Shell'];
const PER_PAGE = 100;
const DEFAULT_PAGES_PER_QUERY = 2;
const DAY_MS = 24 * 60 * 60 * 1000;
/** An issue nobody has touched for this long is probably dead. */
const MAX_STALE_DAYS = 180;
const EXCERPT_CHARS = 600;
const TIMEOUT_MS = 30_000;

interface GitHubLabel { name?: string }
export interface GitHubIssue {
  title?: string;
  html_url?: string;
  repository_url?: string;
  state?: string;
  body?: string | null;
  labels?: Array<GitHubLabel | string>;
  created_at?: string;
  updated_at?: string;
  pull_request?: unknown;
  assignee?: unknown;
  assignees?: unknown[];
  locked?: boolean;
}

/** "https://api.github.com/repos/owner/repo" -> "owner/repo"; null for anything else. */
export function repoFullName(repositoryUrl: string | undefined): string | null {
  const match = /\/repos\/([^/\s]+\/[^/\s]+)\/?$/.exec(repositoryUrl ?? '');
  return match ? match[1] : null;
}

/** The excerpt kept from an issue's text: markdown marks and links dropped, e-mail addresses and @mentions removed, trimmed. */
export function issueExcerpt(body: string | null | undefined): string {
  const text = String(body ?? '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/<!--[\s\S]*?-->/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g, ' ')
    .replace(/(^|[^\w`])@[A-Za-z0-9][A-Za-z0-9-]*(?:\/[\w.-]+)?/g, '$1')
    .replace(/https?:\/\/\S+/g, ' ')
    .replace(/[#*_>`|~-]{1,}/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  return text.length > EXCERPT_CHARS ? `${text.slice(0, EXCERPT_CHARS).replace(/\s\S*$/, '')}…` : text;
}

/** A job-shaped record from one issue; null for a pull request, an assigned, locked or stale issue, or one without a title or link. */
export function mapIssue(issue: GitHubIssue, language: string | undefined, nowMs = Date.now()): NormalizedPortalJob | null {
  const title = String(issue.title ?? '').replace(/\s+/g, ' ').trim();
  const url = String(issue.html_url ?? '').trim();
  const repo = repoFullName(issue.repository_url);
  if (!title || !/^https:\/\/github\.com\//.test(url) || !repo) return null;
  if (issue.pull_request || issue.state === 'closed' || issue.locked) return null;
  if (issue.assignee || (Array.isArray(issue.assignees) && issue.assignees.length > 0)) return null;
  const updatedMs = Date.parse(String(issue.updated_at ?? ''));
  if (Number.isFinite(updatedMs) && updatedMs < nowMs - MAX_STALE_DAYS * DAY_MS) return null;
  const labels = (issue.labels ?? []).map((label) => (typeof label === 'string' ? label : String(label?.name ?? '')).trim()).filter(Boolean);
  const createdMs = Date.parse(String(issue.created_at ?? ''));
  return {
    title,
    company: repo,
    location: 'Remote',
    remote: 'Remote',
    type: 'Open source',
    sourceUrl: url,
    posted: Number.isFinite(createdMs) ? new Date(createdMs).toISOString() : undefined,
    description: issueExcerpt(issue.body),
    tags: ['Open source', 'GitHub', ...(language ? [language] : []), ...labels.slice(0, 8)],
  };
}

export function searchUrl(base: string, label: string, language: string | undefined, page: number): string {
  const q = [`label:"${label}"`, 'state:open', 'is:issue', 'no:assignee', 'archived:false', ...(language ? [`language:${language.includes(' ') ? `"${language}"` : language}`] : [])].join(' ');
  return `${base}/search/issues?q=${encodeURIComponent(q)}&sort=updated&order=desc&per_page=${PER_PAGE}&page=${page}`;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** How long to wait before the next request, from the API's own headers (never less than the base pace). */
export function paceMs(headers: { get(name: string): string | null }, basePaceMs: number, nowMs = Date.now()): number {
  const retryAfter = Number(headers.get('retry-after'));
  if (Number.isFinite(retryAfter) && retryAfter > 0) return Math.max(basePaceMs, retryAfter * 1000 + 1000);
  const remaining = Number(headers.get('x-ratelimit-remaining'));
  const reset = Number(headers.get('x-ratelimit-reset'));
  if (headers.get('x-ratelimit-remaining') !== null && Number.isFinite(remaining) && remaining <= 1 && Number.isFinite(reset)) {
    return Math.max(basePaceMs, reset * 1000 - nowMs + 1000);
  }
  return basePaceMs;
}

export async function fetchAllGitHubIssues(): Promise<ScrapedJob[]> {
  if (SITE_URL_IS_PLACEHOLDER) {
    throw new Error('GitHubIssues will not run: set OPEN_SOURCE_SITE_URL to the portal\'s real address first (the crawler\'s User-Agent must link to a page that explains it).');
  }
  const base = (process.env.GITHUB_API_BASE || DEFAULT_API_BASE).replace(/\/$/, '');
  const token = process.env.OPEN_SOURCE_GITHUB_TOKEN || '';
  const labels = (process.env.OPEN_SOURCE_LABELS || '').split(',').map((x) => x.trim()).filter(Boolean);
  const languages = (process.env.OPEN_SOURCE_LANGUAGES || '').split(',').map((x) => x.trim()).filter(Boolean);
  const pages = Math.max(1, Math.min(Number(process.env.OPEN_SOURCE_PAGES_PER_QUERY) || DEFAULT_PAGES_PER_QUERY, 10));      // the API serves at most 1,000 results a query
  const basePace = Number(process.env.OPEN_SOURCE_PACE_MS) || (token ? 2_500 : 7_000);      // 30 search requests a minute with a token, 10 without
  const found = new Map<string, NormalizedPortalJob>();
  let requests = 0;
  for (const label of labels.length ? labels : DEFAULT_LABELS) {
    for (const language of languages.length ? languages : DEFAULT_LANGUAGES) {
      for (let page = 1; page <= pages; page += 1) {
        const url = searchUrl(base, label, language, page);
        if (requests > 0) await sleep(basePace);
        requests += 1;
        const res = await scraperFetch(url, {
          method: 'GET',
          signal: AbortSignal.timeout(TIMEOUT_MS),
          headers: { Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        }, { noStore: true });
        if (res.status === 403 || res.status === 429) {      // rate limited: wait as long as the API says, then stop this run (the next run continues)
          await sleep(Math.min(paceMs(res.headers, basePace), 120_000));
          if (found.size === 0) throw new HttpStatusError(res.status, url, res.statusText);
          break;
        }
        if (!res.ok) throw new HttpStatusError(res.status, url, res.statusText);
        const payload = (await res.json()) as { items?: GitHubIssue[]; total_count?: number };
        const items = Array.isArray(payload.items) ? payload.items : [];
        for (const issue of items) {
          const job = mapIssue(issue, language);
          if (job && !found.has(job.sourceUrl)) found.set(job.sourceUrl, job);
        }
        const wait = paceMs(res.headers, 0);
        if (wait > basePace) await sleep(Math.min(wait, 120_000));
        if (items.length < PER_PAGE) break;
      }
    }
  }
  return normalizeJobsWithCoordinates('GitHubIssues', [...found.values()]);
}
