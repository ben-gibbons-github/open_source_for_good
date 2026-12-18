import { describe, expect, it } from 'vitest';
import { pickCitedSources } from '../../searching/scorecard/EmployerScorecardStore.js';
import { readSourcesRequest } from './ioOnEmployerSources.js';
import { forClient } from './socketPage.js';

type Source = { n: number; domain: string; title: string; url: string; date: string };
// The client's own stand-in code (client/src/citationStandIns.ts, type imports only), loaded by path so this package's
// type-check (rootDir src) doesn't take it in.
const CLIENT_STAND_INS = '../../../../client/src/citationStandIns.ts';
const client = (await import(/* @vite-ignore */ CLIENT_STAND_INS)) as {
  citationSourcesOf: (payload: object) => Source[] | undefined;
  resolveStandIns: (sources: readonly Source[], answered: readonly Source[]) => Source[];
};
const { citationSourcesOf, resolveStandIns } = client;
// What the client does with a summary's sources (client citationText.tsx): a marker's sources by number (the last of a
// number wins), and the list under a summary (the cited ones, ordered by number).
const markerSources = (sources: readonly Source[], numbers: number[]) => {
  const byNumber = new Map(sources.map((source) => [source.n, source]));
  return numbers.map((n) => byNumber.get(n)).filter((source): source is Source => Boolean(source));
};
const listSources = (sources: readonly Source[], cited: Set<number>) => sources.filter((source) => cited.has(source.n)).sort((a, b) => a.n - b.n);

describe("an employer's cited sources on request (2026-10-17)", () => {
  it('reads only a named employer and whole numbers', () => {
    expect(readSourcesRequest({ employerName: ' Clinic Co ', numbers: [2, 5, 2] })).toEqual({ employerName: 'Clinic Co', numbers: new Set([2, 5]) });
    expect(readSourcesRequest({ employerName: '', numbers: [1] })).toBeNull();
    expect(readSourcesRequest({ employerName: 'Clinic Co', numbers: [] })).toBeNull();
    expect(readSourcesRequest({ employerName: 'Clinic Co', numbers: [1.5] })).toBeNull();
    expect(readSourcesRequest({ employerName: 'Clinic Co', numbers: '1' })).toBeNull();
    expect(readSourcesRequest({ employerName: 'Clinic Co', numbers: new Array(1_001).fill(1) })).toBeNull();
    expect(readSourcesRequest(undefined)).toBeNull();
  });

  it("gives, for the numbers a page sent, exactly the sources the page used to carry", () => {
    const all = [
      { n: 1, domain: 'a.example', title: 'A', url: 'https://a.example/1', date: '' },
      { n: 2, domain: 'b.example', title: 'B', url: 'ftp://b.example/2', date: '' },   // not a web page: never linked
      { n: 3, domain: 'c.example', title: 'C', url: 'https://c.example/3', date: '' },
      { n: 3, domain: 'c.example', title: 'C again', url: 'https://c.example/3b', date: '' },
      { n: 4, domain: 'd.example', title: 'D', url: 'https://d.example/4', date: '' },
    ];
    const cited = new Set([1, 2, 3, 7]);
    const inline = pickCitedSources(all, cited);
    const numbers = new Set(inline.map((source) => source.n));
    expect(pickCitedSources(all, numbers)).toEqual(inline);
    expect(inline.map((source) => source.title)).toEqual(['A', 'C', 'C again']);
  });

  it('shows, through the page and the request, exactly the sources every marker and list showed', () => {
    const all: Source[] = [
      { n: 1, domain: 'a.example', title: 'A', url: 'https://a.example/1', date: '2025-03-01' },
      { n: 3, domain: 'c.example', title: 'C', url: 'https://c.example/3', date: '' },
      { n: 3, domain: 'c.example', title: 'C again', url: 'https://c.example/3b', date: '' },
      { n: 4, domain: 'd.example', title: 'D', url: 'https://d.example/4', date: '' },
      { n: 9, domain: 'e.example', title: 'E', url: 'https://e.example/9', date: '' },
    ];
    const inline = pickCitedSources(all, new Set([1, 3, 4, 9]));
    const page = forClient({ results: [{ job: { scrapedEmployer: { name: 'Clinic Co' } }, aiPayload: { sources: inline } }] });
    const sent = page.aiPayloads!.p0 as { sourceNumbers: number[]; sourcesOf: string };
    const standIns = citationSourcesOf(sent)!;
    expect(standIns.map((source) => source.n)).toEqual(inline.map((source) => source.n));
    expect(citationSourcesOf(sent)).toBe(standIns);
    // The server's answer to the request the client makes.
    const request = readSourcesRequest({ employerName: sent.sourcesOf, numbers: sent.sourceNumbers })!;
    const answered = pickCitedSources(all, request.numbers);
    for (const numbers of [[1], [3], [4, 9], [9, 1, 3]]) {
      expect(resolveStandIns(markerSources(standIns, numbers), answered)).toEqual(markerSources(inline, numbers));
    }
    for (const cited of [new Set([1, 3]), new Set([3, 4, 9]), new Set([2])]) {
      expect(resolveStandIns(listSources(standIns, cited), answered)).toEqual(listSources(inline, cited));
    }
    // A payload with its sources inline (job pages, the companies tab) is used as it is.
    expect(citationSourcesOf({ sources: inline })).toBe(inline);
  });
});
