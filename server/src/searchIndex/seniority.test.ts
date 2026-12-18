import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import Database from 'better-sqlite3';
import { afterEach, describe, expect, it } from 'vitest';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { seniorityFromTitle } from '../scraping/core/JobMetaTags.js';
import { buildIndexedJobDocument, jobContentHash, prepareIndexedJob } from './jobDocument.js';
import { SearchIndexQuery } from './SearchIndexQuery.js';
import { SearchIndexStore } from './SearchIndexStore.js';
import { jobSeniorityLevel, levelFromExperience, SENIORITY_CODE, seniorityCodesFromPayload } from './seniority.js';

process.env.COMPANY_AI_MIN_PROMPT_VERSION = '0';

const dirs: string[] = [];
afterEach(() => {
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true });
});

function tempPath(): string {
  const dir = mkdtempSync(path.join(tmpdir(), 'seniority-test-'));
  dirs.push(dir);
  return path.join(dir, 'index.sqlite');
}

function job(name: string, overrides: Partial<ScrapedJob> = {}): ScrapedJob {
  return {
    name, company_name: 'Acme', location: 'Austin, TX', remote: 'Unknown', location_lon: 0, location_lat: 0, description: '', type: 'Full-time',
    source: 'Test', source_url: `https://example.com/${encodeURIComponent(name)}/${Math.random()}`, posted: '2026-09-20', impact_number: 0,
    audit_number: 0, audit_text: '', tags: [], ...overrides,
  };
}

function index(store: SearchIndexStore, jobs: ScrapedJob[]): void {
  store.upsert('Test', jobs.map((scraped) => ({
    doc: buildIndexedJobDocument('Test', prepareIndexedJob('Test', scraped), `url:${scraped.source_url.toLowerCase()}`, null, jobContentHash(scraped)),
    seenMs: Date.now(),
  })));
}

describe('a job\'s seniority', () => {
  it('reads the posting\'s own tag first, then the title, then the experience asked for', () => {
    expect(jobSeniorityLevel({ name: 'Analyst', meta: [['seniority', 'senior']] })).toBe('senior');
    expect(jobSeniorityLevel({ name: 'Junior Analyst' })).toBe('entry');
    expect(jobSeniorityLevel({ name: 'Analyst' }, 'We ask for 0-1 years of experience.')).toBe('entry');
    expect(jobSeniorityLevel({ name: 'Analyst' }, 'At least 7+ years of relevant experience.')).toBe('senior');
    expect(jobSeniorityLevel({ name: 'Cashier' })).toBeNull();
  });

  it('turns experience into a level', () => {
    expect([levelFromExperience('0+'), levelFromExperience('1+'), levelFromExperience('1-3'), levelFromExperience('2-4'), levelFromExperience('5+'), levelFromExperience(null)])
      .toEqual(['entry', 'entry', 'entry', 'mid', 'senior', null]);
  });

  it('keeps academic and legal "associate" ranks out of entry level', () => {
    expect(seniorityFromTitle('Sales Associate')).toBe('entry');
    expect(seniorityFromTitle('Associate Professor of Biology')).toBe('senior');
    // A faculty post isn't entry level (2026-10-04: "Faculty Nurse Anesthesia Associate" came up in an entry-level search).
    expect(seniorityFromTitle('Faculty Nurse Anesthesia Associate AHU')).toBeNull()
    expect(seniorityFromTitle('Sales Associate')).toBe('entry')
    expect(seniorityFromTitle('Associate Director, Finance')).toBe('director');
  });

  it('reads the filter from a search payload', () => {
    expect(seniorityCodesFromPayload(['entry', 'intern', 'entry', 'nonsense'])).toEqual([SENIORITY_CODE.intern, SENIORITY_CODE.entry]);
    expect(seniorityCodesFromPayload('Senior')).toEqual([SENIORITY_CODE.senior]);
    expect(seniorityCodesFromPayload(undefined)).toEqual([]);
  });
});

describe('the seniority filter in the search index', () => {
  it('finds only jobs at the levels asked for, with or without words, and through company names', () => {
    const store = new SearchIndexStore(tempPath());
    index(store, [
      job('Junior Accountant'), job('Accountant'), job('Senior Accountant'), job('Accounting Intern'),
      job('Accountant', { description: 'Open to graduates: 0-1 years of experience needed.' }),
    ]);
    const query = new SearchIndexQuery(store);
    const titles = (levels: number[], text = 'accountant') =>
      query.findCandidates(text, 'united states', 100, false, levels).candidates.map((candidate) => candidate.row.title).sort();
    expect(titles([SENIORITY_CODE.entry])).toEqual(['Accountant', 'Junior Accountant']);
    expect(titles([SENIORITY_CODE.senior])).toEqual(['Senior Accountant']);
    expect(titles([SENIORITY_CODE.intern, SENIORITY_CODE.entry], '')).toEqual(['Accountant', 'Accounting Intern', 'Junior Accountant']);
    expect(titles([])).toHaveLength(5);
    expect(titles([SENIORITY_CODE.entry], 'acme')).toEqual(['Accountant', 'Junior Accountant']);
    expect(query.findEmployerCandidates('accountant', ['acme'], [SENIORITY_CODE.senior]).map((candidate) => candidate.row.title)).toEqual(['Senior Accountant']);
    store.close();
  });

  it('adds the column to an index built before it, and fills it from titles in the background', () => {
    const file = tempPath();
    const before = new SearchIndexStore(file);
    index(before, [job('Senior Nurse'), job('Nurse'), job('Nurse Intern')]);
    before.close();
    // An index from before the filter: no column, no partial index.
    const raw = new Database(file);
    raw.exec('DROP INDEX jobs_by_seniority; ALTER TABLE jobs DROP COLUMN seniority');
    raw.close();

    const store = new SearchIndexStore(file);
    expect(store.seniorityBackfilled()).toBe(false);
    const levels = () => (store.db.prepare('SELECT title, seniority FROM jobs ORDER BY title').all() as Array<{ title: string; seniority: number }>)
      .map((row) => [row.title, row.seniority]);
    expect(levels()).toEqual([['Nurse', 0], ['Nurse Intern', 0], ['Senior Nurse', 0]]);
    let read = 0;
    for (let batch = store.backfillSeniority(2); batch > 0; batch = store.backfillSeniority(2)) read += batch;
    expect(read).toBe(3);
    expect(store.seniorityBackfilled()).toBe(true);
    expect(levels()).toEqual([['Nurse', 0], ['Nurse Intern', SENIORITY_CODE.intern], ['Senior Nurse', SENIORITY_CODE.senior]]);
    expect(store.backfillSeniority()).toBe(0);
    store.close();
  });
});
