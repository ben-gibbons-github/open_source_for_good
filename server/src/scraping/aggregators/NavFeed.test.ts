import { describe, expect, it } from 'vitest';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { mapNavAd, navJobType, navLocation, norwegianTitleCase, type NavAd, type NavAdEntry, type NavFeedItem, type NavFeedResponse } from './NavFeedAPI.js';
import { fetchQueuedNavAds, readNavFeed, withdrawIfOutOfSync, type NavSyncDeps, type NavSyncStore } from './NavFeedSync.js';

const NOW = Date.parse('2026-09-29T00:00:00Z');

const AD: NavAd = {
  uuid: '8a46f373-08ab-4ef3-a805-b44bd5d203b8',
  published: '2026-09-28T21:07:04+02:00',
  expires: '2027-01-08T00:00:00+01:00',
  title: 'Production worker, with English or Norwegian language skills.',
  jobtitle: 'Produksjonsarbeider fiskeindustri',
  description: '<p>Production workers for seafood processing.</p>',
  applicationUrl: '',
  applicationDue: 'Snarest',
  link: 'https://arbeidsplassen.nav.no/stillinger/stilling/8a46f373-08ab-4ef3-a805-b44bd5d203b8',
  workLocations: [{ country: 'NORGE', city: 'MOLTUSTRANDA', municipal: 'HERØY (MØRE OG ROMSDAL)', county: 'MØRE OG ROMSDAL' }],
  occupationCategories: [{ level1: 'Industri og produksjon', level2: 'Matproduksjon og næringsmiddelarbeid' }],
  employer: { name: 'Frost Seafood AS' },
  engagementtype: 'Fast',
  extent: 'Heltid',
  positioncount: '20',
  sector: 'Privat',
};

describe('NAV ads', () => {
  it('maps an ad, linking to the ad on arbeidsplassen.nav.no when it names no application', () => {
    const job = mapNavAd(AD, NOW)!;
    expect(job).toMatchObject({
      title: AD.title,
      company: 'Frost Seafood AS',
      location: 'Moltustranda, Møre og Romsdal, Norway',
      type: 'Full-time',
      sourceUrl: AD.link,
      sourceJobId: AD.uuid,
      posted: '2026-09-28T19:07:04.000Z',
    });
    expect(job.meta).toEqual(expect.arrayContaining([['sector', 'Private'], ['positions', '20'], ['expires', '2027-01-07']]));
    // "Snarest" (as soon as possible) isn't a date.
    expect(job.meta?.some(([key]) => key === 'closes')).toBe(false);
  });

  it('links straight to the application the ad names', () => {
    const apply = 'https://burgerkingno.teamtailor.com/no/jobs/8468490/applications/new';
    const job = mapNavAd({ ...AD, applicationUrl: apply, applicationDue: '15.10.2026' }, NOW)!;
    expect(job.sourceUrl).toBe(apply);
    expect(job.meta).toEqual(expect.arrayContaining([['closes', '2026-10-15']]));
  });

  it('keeps no contact list, and skips expired or anonymised ads', () => {
    const withContacts = { ...AD, contactList: [{ name: 'Toma', email: 'work@frostseafood.eu', phone: '+47 703 30 770' }] } as NavAd;
    expect(JSON.stringify(mapNavAd(withContacts, NOW))).not.toMatch(/Toma|frostseafood\.eu|703 30/);
    expect(mapNavAd({ ...AD, expires: '2026-09-01T00:00:00Z' }, NOW)).toBeNull();
    expect(mapNavAd({ ...AD, employer: { name: '' } }, NOW)).toBeNull();
  });

  it('writes places and job types in English', () => {
    expect(norwegianTitleCase('MO I RANA')).toBe('Mo i Rana');
    expect(navLocation([{ country: 'NORGE', city: '', municipal: 'HERØY (NORDLAND)', county: 'NORDLAND' }])).toBe('Herøy, Nordland, Norway');
    expect(navLocation([])).toBe('Norway');
    expect(navJobType('Deltid', 'Fast')).toBe('Part-time');
    expect(navJobType('Heltid', 'Vikariat')).toBe('Temporary');
    expect(navJobType('Heltid', 'Engasjement')).toBe('Contract');
    expect(navJobType('Heltid', 'Lærling')).toBe('Apprenticeship');
  });
});

// ── The sync, against an in-memory store and a fake feed ─────────────────────

function memoryStore(): NavSyncStore & { ads: Map<string, { active: boolean; modifiedMs: number; queued: boolean; saved: boolean }> } {
  const state = new Map<string, string>();
  const ads = new Map<string, { active: boolean; modifiedMs: number; queued: boolean; saved: boolean }>();
  return {
    ads,
    get: (key) => state.get(key) || null,
    set: (key, value) => { state.set(key, value); },
    queue: (uuid, modifiedMs) => { ads.set(uuid, { active: true, modifiedMs, queued: true, saved: ads.get(uuid)?.saved ?? false }); },
    retire: (uuid, modifiedMs) => {
      const had = ads.get(uuid)?.saved ?? false;
      ads.set(uuid, { active: false, modifiedMs, queued: false, saved: false });
      return had;
    },
    queued: (limit) => [...ads.entries()].filter(([, ad]) => ad.queued).sort((a, b) => b[1].modifiedMs - a[1].modifiedMs).slice(0, limit).map(([uuid]) => uuid),
    queuedCount: () => [...ads.values()].filter((ad) => ad.queued).length,
    markSaved: (uuid) => { Object.assign(ads.get(uuid)!, { queued: false, saved: true }); },
    savedUuids: () => [...ads.entries()].filter(([, ad]) => ad.saved).map(([uuid]) => uuid),
    requeueSaved: () => { for (const ad of ads.values()) if (ad.saved) Object.assign(ad, { saved: false, queued: true }); },
    forgetInactiveBefore: () => undefined,
  };
}

function item(id: string, uuid: string, status: 'ACTIVE' | 'INACTIVE', minute: number): NavFeedItem {
  return { id, url: `/api/v1/feedentry/${uuid}`, date_modified: new Date(NOW + minute * 60_000).toISOString(), _feed_entry: { uuid, status } };
}

function harness(pages: Record<string, { items: NavFeedItem[]; next: string | null }>, ads: Record<string, NavAdEntry | null | Error> = {}) {
  const store = memoryStore();
  const requests: Array<{ path: string; since?: string | null; etag?: string | null }> = [];
  const saved: ScrapedJob[] = [];
  const removed: string[] = [];
  let clock = NOW;
  const deps: NavSyncDeps = {
    store,
    fetchPage: async (path, options): Promise<NavFeedResponse> => {
      requests.push({ path, ...options });
      const id = path === '/api/v1/feed' ? 'p1' : path.split('/').pop()!;
      const page = pages[id];
      if (options.etag === `etag-${id}-${page.items.length}` && !page.next) return { status: 304 };
      return { status: 200, page: { id, next_url: page.next ? `/api/v1/feed/${page.next}` : null, items: page.items }, etag: `etag-${id}-${page.items.length}`, lastModified: 'Tue, 29 Sep 2026 00:00:00 GMT' };
    },
    fetchAd: async (uuid) => {
      const entry = ads[uuid];
      if (entry instanceof Error) throw entry;
      return entry === undefined ? { uuid, status: 'ACTIVE', ad_content: { ...AD, uuid } } : entry;
    },
    save: async (jobs) => { saved.push(...jobs); },
    remove: async (uuids) => { removed.push(...uuids); },
    now: () => clock,
    sleep: async (ms) => { clock += ms; },
  };
  return { deps, store, requests, saved, removed, advance: (ms: number) => { clock += ms; } };
}

describe('NAV feed sync', () => {
  it('starts 6 months back, queues active ads and fetches them newest first', async () => {
    const { deps, store, requests, saved } = harness({
      p1: { items: [item('e1', 'a', 'ACTIVE', 1), item('e2', 'b', 'ACTIVE', 2)], next: 'p2' },
      p2: { items: [item('e3', 'c', 'ACTIVE', 3), item('e4', 'a', 'INACTIVE', 4)], next: null },
    });
    await readNavFeed(deps);
    expect(requests[0].since).toBe(new Date(NOW - 183 * 24 * 60 * 60 * 1000).toUTCString());
    expect(store.queued(10)).toEqual(['c', 'b']);
    await fetchQueuedNavAds(deps, 60_000);
    expect(saved.map((job) => job.source_job_id)).toEqual(['c', 'b']);
    expect(saved[0].source).toBe('NAV');
    expect(store.savedUuids().sort()).toEqual(['b', 'c']);
  });

  it('takes a saved ad down as soon as the feed marks it inactive, and polls the last page with its ETag', async () => {
    const pages = { p1: { items: [item('e1', 'a', 'ACTIVE', 1)], next: null as string | null } };
    const { deps, requests, removed } = harness(pages);
    await readNavFeed(deps);
    await fetchQueuedNavAds(deps, 60_000);
    // Nothing new: the conditional request answers 304.
    await readNavFeed(deps);
    expect(requests.at(-1)).toMatchObject({ path: '/api/v1/feed/p1', etag: 'etag-p1-1' });
    expect(removed).toEqual([]);
    // The ad closes: only the new item is handled.
    pages.p1.items.push(item('e2', 'a', 'INACTIVE', 2));
    expect(await readNavFeed(deps)).toBe(1);
    expect(removed).toEqual(['a']);
  });

  it('takes down an ad whose details say it is no longer active', async () => {
    const { deps, store, removed } = harness(
      { p1: { items: [item('e1', 'a', 'ACTIVE', 1)], next: null } },
      { a: { uuid: 'a', status: 'INACTIVE' } },
    );
    await readNavFeed(deps);
    await fetchQueuedNavAds(deps, 60_000);
    expect(removed).toEqual(['a']);
    expect(store.queuedCount()).toBe(0);
  });

  it('lets one failing ad wait without holding up the rest, but stops when nothing can be read', async () => {
    const one = harness({ p1: { items: [item('e1', 'a', 'ACTIVE', 1), item('e2', 'b', 'ACTIVE', 2)], next: null } }, { b: new Error('500') });
    await readNavFeed(one.deps);
    await fetchQueuedNavAds(one.deps, 60_000);
    expect(one.saved.map((job) => job.source_job_id)).toEqual(['a']);
    expect(one.store.queued(10)).toEqual(['b']);

    const all = harness({ p1: { items: [item('e1', 'a', 'ACTIVE', 1)], next: null } }, { a: new Error('401') });
    await readNavFeed(all.deps);
    await expect(fetchQueuedNavAds(all.deps, 60_000)).rejects.toThrow('401');
  });

  it('takes every ad down when the feed has not been read for a day, and queues them again', async () => {
    const { deps, store, removed, advance } = harness({ p1: { items: [item('e1', 'a', 'ACTIVE', 1)], next: null } });
    await readNavFeed(deps);
    await fetchQueuedNavAds(deps, 60_000);
    expect(await withdrawIfOutOfSync(deps)).toBe(false);
    advance(25 * 60 * 60 * 1000);
    expect(await withdrawIfOutOfSync(deps)).toBe(true);
    expect(removed).toEqual(['a']);
    expect(store.queued(10)).toEqual(['a']);
  });
});
