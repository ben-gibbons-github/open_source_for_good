import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { SITE_URL_IS_PLACEHOLDER } from '../core/httpCache/ScraperIdentity.js';

// Open Source for Good's own source: git PROJECTS (repositories) that welcome new contributors, i.e. public, active repositories that
// have open issues their maintainers labelled "good first issue" or "help wanted". Read through GitHub's official REST search API
// (https://docs.github.com/en/rest/search/search#search-repositories) with its `good-first-issues:` and `help-wanted-issues:`
// qualifiers. An API built for tools like this one; not a scrape of github.com pages. What is kept: the repository's name and link,
// its description, language, topics, licence, star count and last push date. What is NOT kept: issues, who opened or commented on
// them, e-mail addresses and @mentions (stripped from the description). The project, not the individual issue, is the unit here.
//
// Politeness: our own User-Agent through scraperFetch (robots.txt, request log), the API's rate limit read from its headers
// (x-ratelimit-remaining, x-ratelimit-reset, retry-after) with a pause between requests, and an optional token
// (OPEN_SOURCE_GITHUB_TOKEN, never committed, never logged) which raises the limit from 10 to 30 search requests a minute.
// Nothing runs while OPEN_SOURCE_SITE_URL is the placeholder: the User-Agent must link to a page that explains the crawler.

const DEFAULT_API_BASE = 'https://api.github.com';
/** The repository-search qualifiers that count a project's newcomer-friendly open issues. */
const DEFAULT_QUALIFIERS = ['good-first-issues', 'help-wanted-issues'] as const;
const DEFAULT_LANGUAGES = ['JavaScript', 'TypeScript', 'Python', 'Java', 'Go', 'Rust', 'C++', 'C#', 'PHP', 'Ruby', 'Kotlin', 'Swift', 'C', 'Dart', 'Scala', 'Elixir', 'Haskell', 'Shell'];
const PER_PAGE = 100;
const DEFAULT_PAGES_PER_QUERY = 2;
const DEFAULT_MIN_STARS = 10;
const DAY_MS = 24 * 60 * 60 * 1000;
/** A project nobody has pushed to for this long is probably dead. */
const MAX_STALE_DAYS = 180;
const EXCERPT_CHARS = 600;
const TIMEOUT_MS = 30_000;

export interface GitHubRepo {
  name?: string;
  full_name?: string;
  html_url?: string;
  description?: string | null;
  language?: string | null;
  topics?: string[];
  license?: { spdx_id?: string | null; name?: string | null } | null;
  stargazers_count?: number;
  open_issues_count?: number;
  created_at?: string;
  pushed_at?: string;
  archived?: boolean;
  disabled?: boolean;
  fork?: boolean;
  private?: boolean;
  has_issues?: boolean;
}

/** The excerpt kept from a project's description: markdown marks and links dropped, e-mail addresses and @mentions removed, trimmed. */
export function textExcerpt(body: string | null | undefined): string {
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

function starsLabel(stars: number): string {
  return stars >= 1000 ? `${(stars / 1000).toFixed(stars >= 10_000 ? 0 : 1).replace(/\.0$/, '')}k stars` : `${stars} stars`;
}

/** A job-shaped record from one repository; null for an archived, disabled, private, forked or stale project, or one without a name or link. */
export function mapRepo(repo: GitHubRepo, nowMs = Date.now()): NormalizedPortalJob | null {
  const fullName = String(repo.full_name ?? '').trim();
  const url = String(repo.html_url ?? '').trim();
  if (!/^[^/\s]+\/[^/\s]+$/.test(fullName) || !/^https:\/\/github\.com\//.test(url)) return null;
  if (repo.archived || repo.disabled || repo.private || repo.fork || repo.has_issues === false) return null;
  const pushedMs = Date.parse(String(repo.pushed_at ?? ''));
  if (Number.isFinite(pushedMs) && pushedMs < nowMs - MAX_STALE_DAYS * DAY_MS) return null;
  const name = String(repo.name ?? fullName.split('/')[1]).trim() || fullName;
  const stars = Number(repo.stargazers_count) || 0;
  const license = String(repo.license?.spdx_id && repo.license.spdx_id !== 'NOASSERTION' ? repo.license.spdx_id : '').trim();
  const topics = (repo.topics ?? []).map((topic) => String(topic).trim()).filter(Boolean);
  const facts = [starsLabel(stars), license ? `${license} licence` : '', repo.language ? String(repo.language) : ''].filter(Boolean).join(' · ');
  const description = [textExcerpt(repo.description), facts].filter(Boolean).join(' — ');
  return {
    title: name,
    company: fullName,
    type: 'Open source',
    sourceUrl: url,
    posted: Number.isFinite(pushedMs) ? new Date(pushedMs).toISOString() : undefined,
    description,
    tags: ['Open source', 'GitHub', ...(repo.language ? [String(repo.language)] : []), ...(license ? [license] : []), ...topics.slice(0, 8)],
  };
}

export function searchUrl(base: string, qualifier: string, language: string | undefined, minStars: number, page: number, nowMs = Date.now()): string {
  const pushedSince = new Date(nowMs - MAX_STALE_DAYS * DAY_MS).toISOString().slice(0, 10);
  const q = [`${qualifier}:>=1`, `stars:>=${minStars}`, `pushed:>=${pushedSince}`, 'archived:false', 'fork:false', 'is:public', ...(language ? [`language:${language.includes(' ') ? `"${language}"` : language}`] : [])].join(' ');
  return `${base}/search/repositories?q=${encodeURIComponent(q)}&sort=stars&order=desc&per_page=${PER_PAGE}&page=${page}`;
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

export async function fetchAllGitHubProjects(): Promise<ScrapedJob[]> {
  if (SITE_URL_IS_PLACEHOLDER) {
    throw new Error('GitHubProjects will not run: set OPEN_SOURCE_SITE_URL to the portal\'s real address first (the crawler\'s User-Agent must link to a page that explains it).');
  }
  const base = (process.env.GITHUB_API_BASE || DEFAULT_API_BASE).replace(/\/$/, '');
  const token = process.env.OPEN_SOURCE_GITHUB_TOKEN || '';
  const qualifiers = (process.env.OPEN_SOURCE_QUALIFIERS || '').split(',').map((x) => x.trim()).filter(Boolean);
  const minStars = Math.max(0, Number(process.env.OPEN_SOURCE_MIN_STARS ?? DEFAULT_MIN_STARS) || 0);
  const languages = (process.env.OPEN_SOURCE_LANGUAGES || '').split(',').map((x) => x.trim()).filter(Boolean);
  const pages = Math.max(1, Math.min(Number(process.env.OPEN_SOURCE_PAGES_PER_QUERY) || DEFAULT_PAGES_PER_QUERY, 10));      // the API serves at most 1,000 results a query
  const basePace = Number(process.env.OPEN_SOURCE_PACE_MS) || (token ? 2_500 : 7_000);      // 30 search requests a minute with a token, 10 without
  const found = new Map<string, NormalizedPortalJob>();
  let requests = 0;
  for (const qualifier of qualifiers.length ? qualifiers : DEFAULT_QUALIFIERS) {
    for (const language of languages.length ? languages : DEFAULT_LANGUAGES) {
      for (let page = 1; page <= pages; page += 1) {
        const url = searchUrl(base, qualifier, language, minStars, page);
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
        const payload = (await res.json()) as { items?: GitHubRepo[]; total_count?: number };
        const items = Array.isArray(payload.items) ? payload.items : [];
        for (const repo of items) {
          const job = mapRepo(repo);
          if (job && !found.has(job.sourceUrl)) found.set(job.sourceUrl, job);
        }
        const wait = paceMs(res.headers, 0);
        if (wait > basePace) await sleep(Math.min(wait, 120_000));
        if (items.length < PER_PAGE) break;
      }
    }
  }
  return normalizeJobsWithCoordinates('GitHubProjects', [...found.values()]);
}
