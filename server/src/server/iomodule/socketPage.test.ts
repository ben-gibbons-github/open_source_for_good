import { describe, expect, it } from 'vitest';
import { forClient, MAX_SOCKET_PAGE, withBoundedPage } from './socketPage.js';

describe('one page of results per message (2026-10-06 security audit)', () => {
  it("keeps the client's pages of 100", () => {
    expect(withBoundedPage({ query: 'nurse', start: 300, end: 400 })).toEqual({ query: 'nurse', start: 300, end: 400 });
  });

  it('gives the first page instead of the whole set', () => {
    expect(withBoundedPage({ query: '', start: undefined })).toMatchObject({ start: 0, end: MAX_SOCKET_PAGE });
    expect(withBoundedPage({ start: 0, end: 0 })).toMatchObject({ start: 0, end: MAX_SOCKET_PAGE });
    expect(withBoundedPage({ start: -1, end: -1 })).toMatchObject({ start: 0, end: MAX_SOCKET_PAGE });
    expect(withBoundedPage({ start: 1.5, end: 'x' as unknown as number })).toMatchObject({ start: 0, end: MAX_SOCKET_PAGE });
  });

  it('cuts a page longer than the limit', () => {
    expect(withBoundedPage({ start: 1_000, end: 1_000_000 })).toMatchObject({ start: 1_000, end: 1_000 + MAX_SOCKET_PAGE });
  });
});

describe('a page of results as the client gets it (2026-10-06, first search time)', () => {
  it("leaves out each job's copy of its employer's summaries, and sends each employer's payload once", () => {
    const shared = { audit: { summary: 'long' } };
    const page = { total: 3, results: [
      { job: { name: 'Nurse', scrapedEmployer: { ai_summary: 'long' } }, aiPayload: shared },
      { job: { name: 'Aide' }, aiPayload: shared },
      { job: { name: 'Driver' }, aiPayload: { audit: { summary: 'long' } } },
      { job: { name: 'Clerk' } },
    ] };
    const sent = forClient(page);
    expect(sent.results).toEqual([
      { job: { name: 'Nurse' }, aiPayloadRef: 'p0' },
      { job: { name: 'Aide' }, aiPayloadRef: 'p0' },
      { job: { name: 'Driver' }, aiPayloadRef: 'p0' },   // the same content is one payload too
      { job: { name: 'Clerk' } },
    ]);
    expect(sent.aiPayloads).toEqual({ p0: { audit: { summary: 'long' } } });
    expect(page.results[0].job).toHaveProperty('scrapedEmployer');   // the cached page itself is untouched
    expect(page.results[0]).toHaveProperty('aiPayload');
    // What the client rebuilds (App.tsx onSearchResults).
    const rebuilt = sent.results.map((w: Record<string, unknown>) => (w.aiPayloadRef ? { ...w, aiPayload: sent.aiPayloads![w.aiPayloadRef as string] } : w));
    expect(rebuilt[2]).toMatchObject({ job: { name: 'Driver' }, aiPayload: { audit: { summary: 'long' } } });
  });
});

describe("an employer's cited sources by reference (2026-10-17)", () => {
  const sources = [
    { n: 2, domain: 'example.org', title: 'Annual report', url: 'https://example.org/report', excerpt: 'long excerpt' },
    { n: 5, domain: 'news.example', title: 'Story', url: 'https://news.example/story' },
  ];

  it("sends the numbers and the employer, not the sources, and the rest of the payload as it was", () => {
    const payload = { sources, audit: { summary: 'Fine [2].' }, impact: { summary: 'Good [5].' } };
    const sent = forClient({ results: [
      { job: { name: 'Nurse', scrapedEmployer: { name: 'Clinic Co' } }, aiPayload: payload },
      { job: { name: 'Aide', scrapedEmployer: { name: 'Clinic Co' } }, aiPayload: payload },
    ] });
    expect(sent.results).toEqual([{ job: { name: 'Nurse' }, aiPayloadRef: 'p0' }, { job: { name: 'Aide' }, aiPayloadRef: 'p0' }]);
    expect(sent.aiPayloads).toEqual({ p0: { audit: { summary: 'Fine [2].' }, impact: { summary: 'Good [5].' }, sourceNumbers: [2, 5], sourcesOf: 'Clinic Co' } });
    expect(payload.sources).toBe(sources);   // the cached page keeps them
  });

  it('keeps them inline without an employer name, or with INLINE_CITATION_SOURCES=true', () => {
    expect(forClient({ results: [{ job: { name: 'Nurse' }, aiPayload: { sources } }] }).aiPayloads).toEqual({ p0: { sources } });
    process.env.INLINE_CITATION_SOURCES = 'true';
    try {
      expect(forClient({ results: [{ job: { scrapedEmployer: { name: 'Clinic Co' } }, aiPayload: { sources } }] }).aiPayloads).toEqual({ p0: { sources } });
    } finally {
      delete process.env.INLINE_CITATION_SOURCES;
    }
  });
});
