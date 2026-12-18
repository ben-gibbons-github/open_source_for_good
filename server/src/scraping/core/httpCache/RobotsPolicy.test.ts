import { afterEach, describe, expect, it, vi } from 'vitest';
import { checkRobots, contentSignalsFor, contentSignalsForPath, parseContentSignals, parseCrawlDelayMs, parseRobots, resetRobotsCache, robotsAllows, wildcardMatches } from './RobotsPolicy.js';
import { SCRAPER_USER_AGENT } from './ScraperIdentity.js';

const UKG = `User-agent: *
Disallow: /
Allow: */JobBoard/
Disallow: */JobBoardView
Disallow: */JobBoard/*/Styles`;

describe('robots rules', () => {
  it('lets the longest matching rule win', () => {
    const rules = parseRobots(UKG);
    expect(robotsAllows(rules, '/ABC1000/JobBoard/9f8e/').allowed).toBe(true);
    expect(robotsAllows(rules, '/ABC1000/JobBoard/9f8e/JobBoardView/LoadSearchResults')).toEqual({ allowed: false, rule: 'Disallow: */JobBoardView' });
    expect(robotsAllows(rules, '/robots-anything').allowed).toBe(false);
  });

  it('reads the group for our product token before "*"', () => {
    for (const token of ['OpenSourceForGoodBot']) {
      const rules = parseRobots(`User-agent: *\nDisallow: /\n\nUser-agent: ${token}\nAllow: /jobs/\nDisallow: /`);
      expect(robotsAllows(rules, '/jobs/search').allowed).toBe(true);
      expect(robotsAllows(rules, '/admin').allowed).toBe(false);
    }
  });

  it("reads our group's Crawl-delay, else the \"*\" group's", () => {
    expect(parseCrawlDelayMs('User-agent: *\nCrawl-delay: 10\nDisallow: /x')).toBe(10_000);
    expect(parseCrawlDelayMs('User-agent: *\nCrawl-delay: 10\n\nUser-agent: OpenSourceForGoodBot\nCrawl-delay: 2.5')).toBe(2_500);
    expect(parseCrawlDelayMs('User-agent: bingbot\nCrawl-delay: 30\n\nUser-agent: *\nDisallow: /private')).toBe(0);
    expect(parseCrawlDelayMs('User-agent: *\nCrawl-delay: soon')).toBe(0);
  });

  it('shares rules across user-agents grouped together, and ignores other bots', () => {
    const rules = parseRobots('User-agent: LinkedInBot\nAllow: /v1/companies/\n\nUser-agent: *\nUser-agent: bingbot\nDisallow: /api/\nDisallow: /*?directjob');
    expect(robotsAllows(rules, '/v1/companies/x').allowed).toBe(true);
    expect(robotsAllows(rules, '/api/1.0/search').allowed).toBe(false);
    expect(robotsAllows(rules, '/jobs?directjob=1').allowed).toBe(false);
  });

  it('reads Content-Signal lines from our group or before any group, path-limited ones overriding', () => {
    // Teamtailor's default, and a career site whose employer hid it from search engines.
    expect(parseContentSignals('User-agent: *\nContent-Signal: search=yes, ai-train=no, ai-input=yes\nAllow: /')).toEqual([
      { path: '', signals: { search: true, 'ai-train': false, 'ai-input': true } },
    ]);
    const rules = parseContentSignals('Content-Signal: search=yes,ai-input=no\nUser-agent: *\nContent-Signal: /private/ search=no\nUser-agent: GPTBot\nContent-Signal: ai-train=yes');
    expect(contentSignalsForPath(rules, '/jobs/1')).toEqual({ search: true, 'ai-input': false });
    expect(contentSignalsForPath(rules, '/private/1')).toEqual({ search: false, 'ai-input': false });
    expect(parseContentSignals('User-agent: *\nContent-Signal: search=maybe')).toEqual([]);
  });

  it('handles $ anchors, empty disallows and ties', () => {
    expect(robotsAllows(parseRobots('User-agent: *\nDisallow: /*.pdf$'), '/a/file.pdf').allowed).toBe(false);
    expect(robotsAllows(parseRobots('User-agent: *\nDisallow: /*.pdf$'), '/a/file.pdf?x=1').allowed).toBe(true);
    expect(robotsAllows(parseRobots('User-agent: *\nDisallow:'), '/anything').allowed).toBe(true);
    expect(robotsAllows(parseRobots('User-agent: *\nDisallow: /jobs\nAllow: /jobs'), '/jobs').allowed).toBe(true);
  });

  it('matches wildcards without backtracking for ever', () => {
    expect(wildcardMatches('/a*b*c', '/axxbyyc')).toBe(true);
    expect(wildcardMatches('/a*b*c', '/axxbyyd')).toBe(false);
    expect(wildcardMatches('/*?*sort=*', '/jobs?page=2&sort=new')).toBe(true);
    expect(wildcardMatches('*', '')).toBe(true);
    expect(robotsAllows(parseRobots('User-agent: *\nDisallow: /*/print'), '/news/2026/print/1').allowed).toBe(false);
    // Many wildcards against a long path that doesn't match: a regex per rule took hours on this.
    const rule = `Disallow: ${'/*'.repeat(30)}/never`;
    const started = Date.now();
    expect(robotsAllows(parseRobots(`User-agent: *\n${rule}`), `/${'a/'.repeat(500)}end`).allowed).toBe(true);
    expect(Date.now() - started).toBeLessThan(1000);
  });
});

describe('checkRobots', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    resetRobotsCache();
    delete process.env.ROBOTS_CHECK_IN_TESTS;
    delete process.env.ROBOTS_RETRY_PAUSE_MS;
  });

  it('fetches each site once and applies its rules; missing files allow everything; exempt APIs skip the check', async () => {
    process.env.ROBOTS_CHECK_IN_TESTS = 'true';
    process.env.ROBOTS_RETRY_PAUSE_MS = '0';
    const fetched: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      fetched.push(input);
      if (input.startsWith('https://blocked.example')) return new Response('User-agent: *\nDisallow: /', { status: 200 });
      if (input.startsWith('https://down.example')) return new Response('', { status: 503 });
      return new Response('not found', { status: 404 });
    }));
    expect((await checkRobots(new URL('https://blocked.example/jobs'))).allowed).toBe(false);
    expect((await checkRobots(new URL('https://blocked.example/other'))).allowed).toBe(false);
    expect((await checkRobots(new URL('https://open.example/jobs'))).allowed).toBe(true);
    expect(await checkRobots(new URL('https://down.example/jobs'))).toEqual({ allowed: false, rule: 'robots.txt unreachable' });
    expect((await checkRobots(new URL('https://www.reed.co.uk/api/1.0/search?keywords=nurse'))).allowed).toBe(true);
    // An unreachable robots.txt is asked twice before the site counts as unreachable.
    expect(fetched).toEqual(['https://blocked.example/robots.txt', 'https://open.example/robots.txt', 'https://down.example/robots.txt', 'https://down.example/robots.txt']);
  });

  it('asks an unreachable robots.txt once more, with longer to answer, before refusing the site; 429 counts as unreachable', async () => {
    process.env.ROBOTS_CHECK_IN_TESTS = 'true';
    process.env.ROBOTS_RETRY_PAUSE_MS = '0';
    const attempts = new Map<string, number>();
    const timeouts: number[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
      const host = new URL(input).host;
      const attempt = (attempts.get(host) ?? 0) + 1;
      attempts.set(host, attempt);
      if (host === 'slow.example') {
        timeouts.push(attempt);
        if (attempt === 1) throw new DOMException('The operation timed out.', 'TimeoutError');
        return new Response('User-agent: *\nDisallow: /private', { status: 200 });
      }
      if (host === 'busy.example') return new Response('slow down', { status: 429 });
      expect(init?.signal).toBeDefined();
      return new Response('', { status: 503 });
    }));
    try {
      expect(await checkRobots(new URL('https://slow.example/jobs'))).toEqual({ allowed: true, rule: null });
      expect((await checkRobots(new URL('https://slow.example/private/x'))).allowed).toBe(false);
      expect(await checkRobots(new URL('https://busy.example/jobs'))).toEqual({ allowed: false, rule: 'robots.txt unreachable' });
      expect(Object.fromEntries(attempts)).toEqual({ 'slow.example': 2, 'busy.example': 2 });
    } finally {
      delete process.env.ROBOTS_RETRY_PAUSE_MS;
    }
  });

  it('refuses paths whose Content-Signal says search=no, and remembers the other signals', async () => {
    process.env.ROBOTS_CHECK_IN_TESTS = 'true';
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      if (input.startsWith('https://hidden.example')) return new Response('User-agent: *\nContent-Signal: search=no, ai-train=no, ai-input=no\nAllow: /', { status: 200 });
      return new Response('User-agent: *\nContent-Signal: search=yes, ai-input=no\nAllow: /', { status: 200 });
    }));
    expect(await checkRobots(new URL('https://hidden.example/jobs/1'))).toEqual({ allowed: false, rule: 'Content-Signal: search=no' });
    expect(contentSignalsFor(new URL('https://unread.example/jobs/1'))).toBeNull();
    expect((await checkRobots(new URL('https://searchable.example/jobs/1'))).allowed).toBe(true);
    expect(contentSignalsFor(new URL('https://searchable.example/jobs/1'))).toEqual({ search: true, 'ai-input': false });
  });

  it('is skipped in tests unless asked for', async () => {
    const spy = vi.fn();
    vi.stubGlobal('fetch', spy);
    expect((await checkRobots(new URL('https://anything.example/'))).allowed).toBe(true);
    expect(spy).not.toHaveBeenCalled();
  });
});

describe('scraperFetch and robots.txt', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    resetRobotsCache();
    delete process.env.ROBOTS_CHECK_IN_TESTS;
  });

  it('refuses disallowed pages without requesting them', async () => {
    process.env.ROBOTS_CHECK_IN_TESTS = 'true';
    const { scraperFetch, isRobotsDisallowedError } = await import('./ScraperHttpCache.js');
    const fetched: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      fetched.push(String(input));
      if (String(input).endsWith('/robots.txt')) return new Response('User-agent: *\nDisallow: /private/', { status: 200 });
      return new Response('{"ok":true}', { status: 200, headers: { 'Content-Type': 'application/json' } });
    }));
    const host = `https://robots-test-${Date.now()}.example`;
    const error = await scraperFetch(`${host}/private/jobs`, { method: 'GET' }).catch((caught: unknown) => caught);
    expect(isRobotsDisallowedError(error)).toBe(true);
    const response = await scraperFetch(`${host}/public/jobs`, { method: 'GET' });
    expect(response.ok).toBe(true);
    expect(fetched).toEqual([`${host}/robots.txt`, `${host}/public/jobs`]);
  });
});

describe('scraperFetch identity and pacing', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    resetRobotsCache();
    delete process.env.ROBOTS_CHECK_IN_TESTS;
  });

  it("sends our crawler's User-Agent, never a browser's", async () => {
    const { scraperFetch } = await import('./ScraperHttpCache.js');
    const agents: Array<string | null> = [];
    vi.stubGlobal('fetch', vi.fn(async (_input: string, init?: RequestInit) => {
      agents.push(new Headers(init?.headers).get('User-Agent'));
      return new Response('{}', { status: 200 });
    }));
    const host = `https://identity-${Date.now()}.example`;
    await scraperFetch(`${host}/a`, { headers: { 'User-Agent': 'Mozilla/5.0 (Macintosh) Chrome/136.0 Safari/537.36' } });
    await scraperFetch(`${host}/b`, {}, { userAgent: 'someone@example.org' });
    await scraperFetch(`${host}/c`, {}, { userAgent: 'Mozilla/5.0 Chrome/1' });
    expect(agents).toEqual([SCRAPER_USER_AGENT, 'someone@example.org', SCRAPER_USER_AGENT]);
  });

  it("spaces requests to a site by its Crawl-delay, without counting the wait against a request's timeout", async () => {
    process.env.ROBOTS_CHECK_IN_TESTS = 'true';
    const { scraperFetch } = await import('./ScraperHttpCache.js');
    const times: number[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
      if (String(input).endsWith('/robots.txt')) return new Response('User-agent: *\nCrawl-delay: 0.3', { status: 200 });
      if (init?.signal?.aborted) throw init.signal.reason;
      times.push(Date.now());
      return new Response('{}', { status: 200 });
    }));
    const host = `https://pacing-${Date.now()}.example`;
    await Promise.all([
      scraperFetch(`${host}/1`, { signal: AbortSignal.timeout(100) }),
      scraperFetch(`${host}/2`, { signal: AbortSignal.timeout(100) }),
      scraperFetch(`${host}/3`, { signal: AbortSignal.timeout(100) }),
    ]);
    expect(times).toHaveLength(3);
    expect(times[1] - times[0]).toBeGreaterThanOrEqual(280);
    expect(times[2] - times[1]).toBeGreaterThanOrEqual(280);
  });
});
