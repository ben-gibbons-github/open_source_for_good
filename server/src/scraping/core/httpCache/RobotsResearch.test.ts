import { afterEach, describe, expect, it, vi } from 'vitest';
import { parseNamedAgentRules, researchRobotsRefusal, resetRobotsCache } from './RobotsPolicy.js';

// Glassdoor's robots.txt (2026-10-03, abridged): open to "*", closed to every AI crawler it names.
const GLASSDOOR = `User-agent: *
Disallow: /Reviews/*_P*.htm*
Allow: /Reviews/*-reviews-SRCH_*_IP2.htm*
User-agent: GPTBot
User-agent: Google-Extended
User-agent: ClaudeBot
Disallow: /
User-agent: Youbot
Disallow: /`;
// Indeed's (abridged): AI search bots may read company pages; training crawlers may not.
const INDEED = `User-agent: *
Allow: /
Disallow: /cmp/_rpc/
User-agent: OAI-SearchBot/1.0
Disallow: /cmp/_rpc/
User-agent: Bytespider
User-agent: ClaudeBot
Disallow: /cmp/`;

describe('named crawlers in robots.txt', () => {
  it('keeps each named crawler\'s rules, without versions or "*"', () => {
    const glassdoor = parseNamedAgentRules(GLASSDOOR);
    expect(glassdoor.gptbot).toEqual([{ allow: false, path: '/' }]);
    expect(glassdoor['google-extended']).toEqual([{ allow: false, path: '/' }]);
    expect(glassdoor['*']).toBeUndefined();
    expect(parseNamedAgentRules(INDEED)['oai-searchbot']).toEqual([{ allow: false, path: '/cmp/_rpc/' }]);
  });
});

describe('researchRobotsRefusal (the user\'s rule, 2026-10-03)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    resetRobotsCache();
    delete process.env.ROBOTS_CHECK_IN_TESTS;
  });

  it('refuses a page any named AI crawler is kept from, and one our crawler may not fetch', async () => {
    process.env.ROBOTS_CHECK_IN_TESTS = 'true';
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      if (input.startsWith('https://www.glassdoor.com')) return new Response(GLASSDOOR, { status: 200 });
      if (input.startsWith('https://www.indeed.com')) return new Response(INDEED, { status: 200 });
      if (input.startsWith('https://closed.example')) return new Response('User-agent: *\nDisallow: /', { status: 200 });
      if (input.startsWith('https://optout.example')) return new Response('User-agent: *\nContent-Signal: ai-input=no\nAllow: /', { status: 200 });
      return new Response('', { status: 404 });
    }));
    const ai = ['gptbot', 'claudebot', 'oai-searchbot', 'bytespider'];
    expect(await researchRobotsRefusal(new URL('https://www.glassdoor.com/Reviews/Acme-Reviews-E1.htm'), ai)).toBe('ai-crawlers');
    // Indeed keeps training crawlers from company pages: they're out too, whoever fetched them.
    expect(await researchRobotsRefusal(new URL('https://www.indeed.com/cmp/Acme/reviews'), ai)).toBe('ai-crawlers');
    expect(await researchRobotsRefusal(new URL('https://www.indeed.com/career-advice/x'), ai)).toBeNull();
    expect(await researchRobotsRefusal(new URL('https://closed.example/a'), ai)).toBe('robots');
    expect(await researchRobotsRefusal(new URL('https://optout.example/a'), ai)).toBe('content-signal');
    expect(await researchRobotsRefusal(new URL('https://open.example/a'), ai)).toBeNull();
    // With the site rules off, only the Content-Signal counts.
    expect(await researchRobotsRefusal(new URL('https://www.glassdoor.com/Reviews/Acme-Reviews-E1.htm'), ai, false)).toBeNull();
    expect(await researchRobotsRefusal(new URL('https://optout.example/a'), ai, false)).toBe('content-signal');
  });
});
