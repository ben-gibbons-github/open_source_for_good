import { describe, expect, it } from 'vitest';
import { fetchAllGitHubIssues, issueExcerpt, mapIssue, paceMs, repoFullName, searchUrl, type GitHubIssue } from './GitHubIssuesAPI.js';

const NOW = Date.parse('2026-12-17T12:00:00Z');
const issue = (extra: Partial<GitHubIssue> = {}): GitHubIssue => ({
  title: 'Add dark mode to the settings page',
  html_url: 'https://github.com/acme/widgets/issues/42',
  repository_url: 'https://api.github.com/repos/acme/widgets',
  state: 'open',
  body: 'We would like a dark theme. See https://example.com/spec and ask @maintainer or mail dev@acme.org.\n\n```js\nconsole.log(1)\n```\nThanks!',
  labels: [{ name: 'good first issue' }, { name: 'ui' }],
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-10T10:00:00Z',
  ...extra,
});

describe('GitHub issues source', () => {
  it('maps an open, unassigned issue to a record with the repository as its organisation', () => {
    const job = mapIssue(issue(), 'TypeScript', NOW)!;
    expect(job).toMatchObject({ title: 'Add dark mode to the settings page', company: 'acme/widgets', type: 'Open source', remote: 'Remote', sourceUrl: 'https://github.com/acme/widgets/issues/42' });
    expect(job.tags).toEqual(expect.arrayContaining(['Open source', 'GitHub', 'TypeScript', 'good first issue', 'ui']));
    expect(job.posted).toBe('2026-12-01T10:00:00.000Z');
  });

  it('keeps no personal details: no e-mail address, @mention, link or code block in the excerpt, and nothing about who wrote it', () => {
    const text = issueExcerpt(issue().body);
    expect(text).not.toMatch(/@|https?:|console\.log/);
    expect(text).toContain('We would like a dark theme');
    const job = mapIssue({ ...issue(), user: { login: 'someone' } } as GitHubIssue, undefined, NOW)!;
    expect(JSON.stringify(job)).not.toContain('someone');
  });

  it('drops pull requests, closed, locked, assigned and stale issues', () => {
    expect(mapIssue(issue({ pull_request: {} }), undefined, NOW)).toBeNull();
    expect(mapIssue(issue({ state: 'closed' }), undefined, NOW)).toBeNull();
    expect(mapIssue(issue({ locked: true }), undefined, NOW)).toBeNull();
    expect(mapIssue(issue({ assignee: { login: 'x' } }), undefined, NOW)).toBeNull();
    expect(mapIssue(issue({ updated_at: '2026-01-01T00:00:00Z' }), undefined, NOW)).toBeNull();
  });

  it('drops an issue with no title, no github.com link or no repository', () => {
    expect(mapIssue(issue({ title: '  ' }), undefined, NOW)).toBeNull();
    expect(mapIssue(issue({ html_url: 'https://evil.example/x' }), undefined, NOW)).toBeNull();
    expect(mapIssue(issue({ repository_url: 'nope' }), undefined, NOW)).toBeNull();
  });

  it('reads the repository from its API address', () => {
    expect(repoFullName('https://api.github.com/repos/acme/widgets')).toBe('acme/widgets');
    expect(repoFullName(undefined)).toBeNull();
  });

  it('builds the search query with the label, state, no assignee and the language', () => {
    const url = decodeURIComponent(searchUrl('https://api.github.com', 'good first issue', 'C++', 2));
    expect(url).toContain('label:"good first issue" state:open is:issue no:assignee archived:false language:C++');
    expect(url).toContain('page=2');
  });

  it('waits as long as the API says when it is rate limited', () => {
    const headers = (h: Record<string, string>) => ({ get: (n: string) => h[n.toLowerCase()] ?? null });
    expect(paceMs(headers({ 'retry-after': '30' }), 7000, NOW)).toBe(31_000);
    expect(paceMs(headers({ 'x-ratelimit-remaining': '0', 'x-ratelimit-reset': String(NOW / 1000 + 20) }), 7000, NOW)).toBe(21_000);
    expect(paceMs(headers({ 'x-ratelimit-remaining': '9' }), 7000, NOW)).toBe(7000);
  });

  it('refuses to run while the portal address is still the placeholder', async () => {
    await expect(fetchAllGitHubIssues()).rejects.toThrow(/OPEN_SOURCE_SITE_URL/);
  });
});
