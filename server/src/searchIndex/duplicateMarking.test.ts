import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { buildIndexedJobDocument, jobContentHash, prepareIndexedJob, type IndexedJobDocument } from './jobDocument.js';
import { componentRanking, markDuplicates } from './maintenance.js';
import { DUPLICATE_STATE_META, SearchIndexStore } from './SearchIndexStore.js';

// Incremental duplicate marking (2026-10-17): after any mix of writes, an incremental pass leaves every row with the flag
// a full pass gives it (a full pass after it changes nothing) and reports the same counts.

process.env.COMPANY_AI_MIN_PROMPT_VERSION = '0';

const dirs: string[] = [];
const savedEnv = { ...process.env };
beforeEach(() => {
  delete process.env.SEARCH_INDEX_FULL_DUPLICATES;
  delete process.env.SEARCH_INDEX_FULL_DUPLICATES_HOURS;
});
afterEach(() => {
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true });
  process.env = { ...savedEnv };
});

function tempFile(): string {
  const dir = mkdtempSync(path.join(tmpdir(), 'dup-marking-test-'));
  dirs.push(dir);
  return path.join(dir, 'index.sqlite');
}

const COMPONENTS = ['Lever', 'Greenhouse', 'Workday', 'Adzuna', 'Reed'];
const RANKING = componentRanking(COMPONENTS);

const TEMPLATE: IndexedJobDocument = (() => {
  const scraped: ScrapedJob = {
    name: 'Registered Nurse', company_name: 'Clinic', location: 'Denver, CO', remote: 'Unknown', location_lon: 0, location_lat: 0,
    description: 'Ward shifts.', type: 'Full-time', source: 'Test', source_url: 'https://example.com/0', posted: '2026-09-20',
    impact_number: 0, audit_number: 0, audit_text: '', tags: [],
  };
  return buildIndexedJobDocument('Test', prepareIndexedJob('Test', scraped), 'url:https://example.com/0', null, jobContentHash(scraped));
})();

/** A seeded generator, so a failure repeats. */
function random(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state * 1664525 + 1013904223) >>> 0;
    return state / 2 ** 32;
  };
}

interface Rig {
  store: SearchIndexStore;
  rand: () => number;
  pick<T>(items: readonly T[]): T;
  write(component: string, key: number, fingerprint: number | null, level?: number): void;
  remove(component: string, key: number): void;
  /** A random mix of new rows, re-saves with a new fingerprint or score level (a move), removals and direct edits. */
  churn(count: number): void;
}

function rig(seed: number, keys = 120, fingerprints = 40): Rig {
  const store = new SearchIndexStore(tempFile());
  const rand = random(seed);
  const pick = <T,>(items: readonly T[]) => items[Math.floor(rand() * items.length)];
  const write = (component: string, key: number, fingerprint: number | null, level = TEMPLATE.level) => {
    store.upsert(component, [{ doc: { ...TEMPLATE, jobKey: `url:https://jobs.example.com/${key}`, dupFingerprint: fingerprint, level }, seenMs: Date.now() }]);
  };
  const remove = (component: string, key: number) => {
    store.remove(component, [`url:https://jobs.example.com/${key}`]);
  };
  const someFingerprint = () => (rand() < 0.2 ? null : Math.floor(rand() * fingerprints));
  const churn = (count: number) => {
    for (let i = 0; i < count; i += 1) {
      const roll = rand();
      const component = pick(COMPONENTS);
      const key = Math.floor(rand() * keys);
      if (roll < 0.45) write(component, key, someFingerprint());
      else if (roll < 0.6) write(component, key, someFingerprint(), Math.floor(rand() * 5));
      else if (roll < 0.8) remove(component, key);
      else {
        const count = Number(store.db.prepare('SELECT count(*) FROM jobs').pluck().get());
        const row = store.db.prepare('SELECT rid FROM jobs ORDER BY rid LIMIT 1 OFFSET ?').get(Math.floor(rand() * count)) as { rid: number } | undefined;
        if (row) store.db.prepare('UPDATE jobs SET dup_fp = ? WHERE rid = ?').run(someFingerprint(), row.rid);
      }
    }
  };
  return { store, rand, pick, write, remove, churn };
}

function flags(store: SearchIndexStore): string {
  return JSON.stringify(store.db.prepare('SELECT component_id, job_key, dup FROM jobs ORDER BY job_key, component_id').all());
}

describe('incremental duplicate marking (2026-10-17)', () => {
  it('gives every row the flag and the counts a full pass gives, over many rounds of mixed writes', async () => {
    for (const seed of [1, 2, 3, 4, 5]) {
      const { store, churn } = rig(seed);
      churn(400);
      const first = await markDuplicates(store, RANKING);
      expect(first).toMatchObject({ mode: 'full', fullBecause: 'no earlier pass' });
      for (let round = 0; round < 12; round += 1) {
        churn(1 + Math.floor(round * 7));
        const incremental = await markDuplicates(store, RANKING);
        expect(incremental.mode).toBe('incremental');
        const after = flags(store);
        const full = await markDuplicates(store, RANKING, { full: true });
        expect(full.changed, `seed ${seed} round ${round}`).toBe(0);
        expect(flags(store)).toBe(after);
        expect({ url: incremental.urlDuplicates, relistings: incremental.relistings }).toEqual({ url: full.urlDuplicates, relistings: full.relistings });
      }
      // With no change since, nothing to do.
      expect(await markDuplicates(store, RANKING)).toMatchObject({ mode: 'incremental', changed: 0 });
      store.close();
    }
  });

  it('changes the same rows as a full pass would', async () => {
    const a = rig(11);
    const b = rig(11);
    for (const { churn } of [a, b]) churn(300);
    await markDuplicates(a.store, RANKING);
    await markDuplicates(b.store, RANKING);
    for (let round = 0; round < 8; round += 1) {
      a.churn(25);
      b.churn(25);
      const incremental = await markDuplicates(a.store, RANKING);
      const full = await markDuplicates(b.store, RANKING, { full: true });
      expect(incremental.mode).toBe('incremental');
      expect(flags(a.store)).toBe(flags(b.store));
      expect({ changed: incremental.changed, url: incremental.urlDuplicates, relistings: incremental.relistings })
        .toEqual({ changed: full.changed, url: full.urlDuplicates, relistings: full.relistings });
    }
  });

  it('keeps writes made while a pass runs for the next one', async () => {
    const { store, churn } = rig(21, 3_000, 600);
    churn(4_000);
    await markDuplicates(store, RANKING);
    for (let round = 0; round < 4; round += 1) {
      churn(1_500);
      let running = true;
      let writesDuringPass = 0;
      const writes = (async () => {
        while (running) {
          churn(3);
          writesDuringPass += 1;
          await new Promise<void>((resolve) => setImmediate(resolve));
        }
      })();
      const pass = round % 2 === 0 ? markDuplicates(store, RANKING) : markDuplicates(store, RANKING, { full: true });
      await pass;
      running = false;
      await writes;
      expect(writesDuringPass).toBeGreaterThan(1);
      // The next pass covers what was written meanwhile.
      const incremental = await markDuplicates(store, RANKING);
      expect(incremental.mode).toBe('incremental');
      const full = await markDuplicates(store, RANKING, { full: true });
      expect(full.changed).toBe(0);
      expect({ url: incremental.urlDuplicates, relistings: incremental.relistings }).toEqual({ url: full.urlDuplicates, relistings: full.relistings });
    }
  });

  it('runs a full pass when asked, when the ranking changes, after the set hours, and on a file a build wrote', async () => {
    const { store, churn } = rig(31);
    churn(200);
    await markDuplicates(store, RANKING);
    churn(10);
    process.env.SEARCH_INDEX_FULL_DUPLICATES = 'true';
    expect(await markDuplicates(store, RANKING)).toMatchObject({ mode: 'full', fullBecause: 'SEARCH_INDEX_FULL_DUPLICATES' });
    delete process.env.SEARCH_INDEX_FULL_DUPLICATES;
    expect((await markDuplicates(store, RANKING)).mode).toBe('incremental');
    expect(await markDuplicates(store, componentRanking([...COMPONENTS].reverse()))).toMatchObject({ mode: 'full', fullBecause: 'ranking changed' });
    // The state the last full pass left, a day old.
    const state = JSON.parse(String(store.getMeta(DUPLICATE_STATE_META)));
    store.setMeta(DUPLICATE_STATE_META, JSON.stringify({ ...state, fullAtMs: Date.now() - 25 * 3_600_000 }));
    expect(await markDuplicates(store, componentRanking([...COMPONENTS].reverse()))).toMatchObject({ mode: 'full', fullBecause: 'last full pass over 24 h ago' });
    process.env.SEARCH_INDEX_FULL_DUPLICATES_HOURS = '0';
    store.setMeta(DUPLICATE_STATE_META, JSON.stringify({ ...state, ranking: JSON.parse(String(store.getMeta(DUPLICATE_STATE_META))).ranking, fullAtMs: 0 }));
    expect((await markDuplicates(store, componentRanking([...COMPONENTS].reverse()))).mode).toBe('incremental');
    store.close();

    // A build writes without the triggers and keeps no state: its own pass and the server's first are full ones.
    const file = tempFile();
    const bulk = new SearchIndexStore(file, { bulk: true });
    expect(bulk.tracksDuplicateChanges()).toBe(false);
    bulk.upsert('Lever', [{ doc: { ...TEMPLATE, jobKey: 'url:a', dupFingerprint: 1 }, seenMs: Date.now() }]);
    bulk.upsert('Adzuna', [{ doc: { ...TEMPLATE, jobKey: 'url:a', dupFingerprint: 1 }, seenMs: Date.now() }]);
    bulk.upsert('Greenhouse', [{ doc: { ...TEMPLATE, jobKey: 'url:b', dupFingerprint: 2 }, seenMs: Date.now() }]);
    expect(await markDuplicates(bulk, RANKING)).toMatchObject({ mode: 'full', fullBecause: 'changes not tracked', urlDuplicates: 1 });
    expect(bulk.getMeta(DUPLICATE_STATE_META)).toBeUndefined();
    expect(bulk.db.prepare('SELECT count(*) FROM dup_dirty').pluck().get()).toBe(0);
    bulk.close();
    const server = new SearchIndexStore(file);
    expect(server.tracksDuplicateChanges()).toBe(true);
    expect(await markDuplicates(server, RANKING)).toMatchObject({ mode: 'full', fullBecause: 'no earlier pass', urlDuplicates: 1, changed: 0 });
    server.upsert('Greenhouse', [{ doc: { ...TEMPLATE, jobKey: 'url:a', dupFingerprint: 1 }, seenMs: Date.now() }]);
    expect(await markDuplicates(server, RANKING)).toMatchObject({ mode: 'incremental', urlDuplicates: 2, relistings: 0, changed: 1 });
    server.close();
  });
});
