import { describe, expect, it } from 'vitest';
import { fetchAllGitHubProjects, mapRepo, paceMs, searchUrl, textExcerpt, type GitHubRepo } from './GitHubProjectsAPI.js';

const NOW = Date.parse('2026-12-17T12:00:00Z');
const repo = (extra: Partial<GitHubRepo> = {}): GitHubRepo => ({
  name: 'widgets',
  full_name: 'acme/widgets',
  html_url: 'https://github.com/acme/widgets',
  description: 'A widget toolkit. Ask @maintainer or mail dev@acme.org, docs at https://example.com/docs',
  language: 'TypeScript',
  topics: ['ui', 'components'],
  license: { spdx_id: 'MIT', name: 'MIT License' },
  stargazers_count: 1234,
  created_at: '2020-01-01T00:00:00Z',
  pushed_at: '2026-12-10T10:00:00Z',
  ...extra,
});

describe('GitHub projects source', () => {
  it('maps an active public repository to a project record', () => {
    const job = mapRepo(repo(), NOW)!;
    expect(job).toMatchObject({ title: 'widgets', company: 'acme/widgets', type: 'Open source', sourceUrl: 'https://github.com/acme/widgets' });
    expect(job.tags).toEqual(expect.arrayContaining(['Open source', 'GitHub', 'TypeScript', 'MIT', 'ui', 'components']));
    expect(job.posted).toBe('2026-12-10T10:00:00.000Z');
    expect(job.description).toContain('1.2k stars');
    expect(job.description).toContain('MIT licence');
  });

  it('keeps no e-mail address, @mention or link from the description', () => {
    const text = textExcerpt(repo().description);
    expect(text).not.toMatch(/@|https?:/);
    expect(text).toContain('A widget toolkit');
  });

  it('drops archived, disabled, private, forked, issue-less and stale projects', () => {
    expect(mapRepo(repo({ archived: true }), NOW)).toBeNull();
    expect(mapRepo(repo({ disabled: true }), NOW)).toBeNull();
    expect(mapRepo(repo({ private: true }), NOW)).toBeNull();
    expect(mapRepo(repo({ fork: true }), NOW)).toBeNull();
    expect(mapRepo(repo({ has_issues: false }), NOW)).toBeNull();
    expect(mapRepo(repo({ pushed_at: '2026-01-01T00:00:00Z' }), NOW)).toBeNull();
  });

  it('drops a repository with no github.com link or a malformed name', () => {
    expect(mapRepo(repo({ html_url: 'https://evil.example/x' }), NOW)).toBeNull();
    expect(mapRepo(repo({ full_name: 'nope' }), NOW)).toBeNull();
  });

  it('builds the repository search with the qualifier, stars, recent push and language', () => {
    const url = decodeURIComponent(searchUrl('https://api.github.com', 'good-first-issues', 'C++', 10, 2, NOW));
    expect(url).toContain('/search/repositories?q=good-first-issues:>=1 stars:>=10 pushed:>=2026-06-20 archived:false fork:false is:public language:C++');
    expect(url).toContain('page=2');
  });

  it('waits as long as the API says when it is rate limited', () => {
    const headers = (h: Record<string, string>) => ({ get: (n: string) => h[n.toLowerCase()] ?? null });
    expect(paceMs(headers({ 'retry-after': '30' }), 7000, NOW)).toBe(31_000);
    expect(paceMs(headers({ 'x-ratelimit-remaining': '0', 'x-ratelimit-reset': String(NOW / 1000 + 20) }), 7000, NOW)).toBe(21_000);
    expect(paceMs(headers({ 'x-ratelimit-remaining': '9' }), 7000, NOW)).toBe(7000);
  });

  it('refuses to run while the portal address is still the placeholder', async () => {
    await expect(fetchAllGitHubProjects()).rejects.toThrow(/OPEN_SOURCE_SITE_URL/);
  });
});
