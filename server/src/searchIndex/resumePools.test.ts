import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { gzipSync } from 'node:zlib';
import { afterAll, describe, expect, it } from 'vitest';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';

// The pooled résumé score (indexedResumeScore.ts, titlePools.ts): a résumé fits a job whose title's keyword pool it holds,
// even where the ad doesn't repeat its words, and rarer words count more than common ones. Writes only temp files.

const dir = mkdtempSync(path.join(tmpdir(), 'resume-pools-test-'));
afterAll(() => rmSync(dir, { recursive: true, force: true }));
const poolsFile = path.join(dir, 'pools.json.gz');
writeFileSync(poolsFile, gzipSync(JSON.stringify({
  keys: 'exact',
  pools: {
    software: [['cplusplus', 3], ['python', 2.5], ['backend', 2], ['api', 1.5]],
    cook: [['kitchen', 3], ['grill', 2.5], ['menu', 2]],
  },
})));
process.env.RESUME_TITLE_POOLS_FILE = poolsFile;

const { JOB_ROW_COLUMNS, SearchIndexStore } = await import('./SearchIndexStore.js');
const { buildIndexedJobDocument, jobContentHash, prepareIndexedJob } = await import('./jobDocument.js');
const { lightJobFromRow } = await import('./indexedJobs.js');
const { scoreIndexedResume } = await import('./indexedResumeScore.js');

function job(name: string, description: string): ScrapedJob {
  return {
    name, company_name: 'Acme', location: 'Austin, TX', remote: 'Unknown', location_lon: 0, location_lat: 0, description, type: 'Full-time',
    source: 'Test', source_url: `https://example.com/${encodeURIComponent(name)}`, posted: '2026-09-20', impact_number: 0, audit_number: 0,
    audit_text: '', tags: [],
  };
}

function lightJobs(jobs: ScrapedJob[]) {
  const store = new SearchIndexStore(path.join(dir, `index-${Math.random()}.sqlite`));
  store.upsert('Test', jobs.map((scraped) => ({
    doc: buildIndexedJobDocument('Test', prepareIndexedJob('Test', scraped), `url:${scraped.source_url.toLowerCase()}`, null, jobContentHash(scraped)),
    seenMs: Date.now(),
  })));
  // A few hundred other jobs, so the common words ("team", "customers") are common and the rare ones rare.
  store.upsert('Filler', Array.from({ length: 300 }, (_, i) => job(`Assistant ${i}`, 'Team work with our team, serving customers and the team.')).map((scraped) => ({
    doc: buildIndexedJobDocument('Filler', prepareIndexedJob('Filler', scraped), `url:${scraped.source_url.toLowerCase()}`, null, jobContentHash(scraped)),
    seenMs: Date.now(),
  })));
  store.setMeta('jobs', String(jobs.length + 300));
  const memo = new Map();
  const rows = store.db.prepare(`SELECT ${JOB_ROW_COLUMNS} FROM jobs`).all() as Parameters<typeof lightJobFromRow>[1][];
  return { store, byTitle: Object.fromEntries(rows.map((row) => [row.title, lightJobFromRow(store, row, memo)])) };
}

describe('pooled résumé score', () => {
  it("fits a résumé to a title whose pool it holds, though the ad doesn't name its skills", () => {
    const { store, byTitle } = lightJobs([
      job('Software Engineer', 'Join our team building great products for customers.'),
      job('Line Cook', 'Join our team serving great food to customers.'),
    ]);
    const resume = 'C++ and Python developer: backend services, REST APIs.';
    const engineer = scoreIndexedResume(store, byTitle['Software Engineer'], resume)!;
    const cook = scoreIndexedResume(store, byTitle['Line Cook'], resume)!;
    expect(engineer).toBeGreaterThan(0.3);
    expect(cook).toBeLessThan(engineer / 3);
  });

  it('weighs the title first, and rare words over common ones', () => {
    const { store, byTitle } = lightJobs([
      job('Registered Nurse', 'Patient care in the intensive care unit. Nursing licence required. Team work.'),
      job('Team Coordinator', 'Coordinate the team. Team meetings, team schedules, team work and team communication.'),
    ]);
    const resume = 'Registered nurse, intensive care, team player who loves team work.';
    expect(scoreIndexedResume(store, byTitle['Registered Nurse'], resume)!).toBeGreaterThan(scoreIndexedResume(store, byTitle['Team Coordinator'], resume)! * 2);
  });
});
