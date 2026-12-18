import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { gzipSync } from 'node:zlib';
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';

// The résumé improver's changes of 2026-10-17 (agent/resume-improver-log.md, python/experiments/2026-10-17_resume_improver.ipynb):
// the length calibration and the title words the index drops (indexedResumeScore.ts), and the headline's occupation words
// in the candidate pick (titlePools.headlinePhrase), each with the switch that turns it off. Writes only temp files.

const dir = mkdtempSync(path.join(tmpdir(), 'resume-improver-test-'));
afterAll(() => rmSync(dir, { recursive: true, force: true }));
const poolsFile = path.join(dir, 'pools.json.gz');
writeFileSync(poolsFile, gzipSync(JSON.stringify({
  keys: 'exact',
  pools: {
    systems: [['mbse', 3], ['sysml', 2.5], ['requirements', 2], ['verification', 1.5]],
    engineer: [['design', 2], ['requirements', 1.5], ['verification', 1.5]],
    ramp: [['aircraft', 3], ['baggage', 2.5], ['pushback', 2]],
    agent: [['customers', 2], ['phone', 1.5]],
    senior: [['lead', 1]],
  },
})));
process.env.RESUME_TITLE_POOLS_FILE = poolsFile;
// The pooled score before the fit curve, so scores near the top don't tie at 1.
process.env.RESUME_FIT_CURVE = 'false';
const SWITCHES = ['RESUME_LENGTH_CALIBRATION', 'RESUME_LENGTH_REF', 'RESUME_UNINDEXED_TITLE', 'RESUME_PICK_PHRASE', 'RESUME_TITLE_RARITY_FLOOR', 'RESUME_HEAD_NOUN_MISS'];
afterEach(() => { for (const name of SWITCHES) delete process.env[name]; });

function job(name: string, description: string): ScrapedJob {
  return {
    name, company_name: 'Acme', location: 'Austin, TX', remote: 'Unknown', location_lon: 0, location_lat: 0, description, type: 'Full-time',
    source: 'Test', source_url: `https://example.com/${encodeURIComponent(name)}`, posted: '2026-09-20', impact_number: 0, audit_number: 0,
    audit_text: '', tags: [],
  };
}

/** Fresh modules (the switches are read when they load) and a temp index holding `jobs` and 300 filler jobs. */
async function load(jobs: ScrapedJob[]) {
  vi.resetModules();
  const { JOB_ROW_COLUMNS, SearchIndexStore } = await import('./SearchIndexStore.js');
  const { buildIndexedJobDocument, jobContentHash, prepareIndexedJob } = await import('./jobDocument.js');
  const { lightJobFromRow } = await import('./indexedJobs.js');
  const score = await import('./indexedResumeScore.js');
  const pools = await import('./titlePools.js');
  const store = new SearchIndexStore(path.join(dir, `index-${Math.random()}.sqlite`));
  const docs = (source: string, list: ScrapedJob[]) => list.map((scraped) => ({
    doc: buildIndexedJobDocument(source, prepareIndexedJob(source, scraped), `url:${scraped.source_url.toLowerCase()}`, null, jobContentHash(scraped)),
    seenMs: Date.now(),
  }));
  store.upsert('Test', docs('Test', jobs));
  store.upsert('Filler', docs('Filler', Array.from({ length: 300 }, (_, i) => job(`Assistant ${i}`, 'Team work with our team, serving customers.'))));
  store.setMeta('jobs', String(jobs.length + 300));
  const memo = new Map();
  const rows = store.db.prepare(`SELECT ${JOB_ROW_COLUMNS} FROM jobs`).all() as Parameters<typeof lightJobFromRow>[1][];
  const byTitle = Object.fromEntries(rows.map((row) => [row.title, lightJobFromRow(store, row, memo)]));
  return { store, byTitle, score: (title: string, resume: string) => score.scoreIndexedResume(store, byTitle[title], resume)!, pools };
}

const SYSTEMS_JOBS = [
  job('Systems Engineer', 'MBSE and SysML: requirements and verification for aircraft programs.'),
  job('IT Systems Engineer', 'Windows servers, Active Directory, VMware and the help desk queue.'),
];
const SYSTEMS_RESUME = 'MBSE systems engineer with eight years of SysML models, requirements and verification on aircraft programs.';

describe('résumé improver (2026-10-17)', () => {
  it('a long résumé no longer lifts every job: its pools and hits parts are calibrated to its length', async () => {
    const padding = Array.from({ length: 150 }, (_, i) => `word${String.fromCharCode(97 + (i % 26))}${String.fromCharCode(97 + Math.floor(i / 26))}`).join(' ');
    const long = `${SYSTEMS_RESUME} ${padding} requirements verification design customers phone`;
    const on = await load(SYSTEMS_JOBS);
    const calibrated = on.score('Systems Engineer', long);
    process.env.RESUME_LENGTH_REF = '0';
    const off = await load(SYSTEMS_JOBS);
    expect(calibrated).toBeLessThan(off.score('Systems Engineer', long));
    // A short résumé scores as before.
    expect(on.score('Systems Engineer', SYSTEMS_RESUME)).toBeCloseTo(off.score('Systems Engineer', SYSTEMS_RESUME), 6);
  }, 120_000);

  it('counts "IT" in a job title though the index drops it, unless the résumé says IT', async () => {
    process.env.RESUME_LENGTH_REF = '0';
    const on = await load(SYSTEMS_JOBS);
    expect(on.score('IT Systems Engineer', SYSTEMS_RESUME)).toBeLessThan(on.score('Systems Engineer', SYSTEMS_RESUME));
    const itResume = 'IT systems engineer with eight years of Windows servers, Active Directory and VMware.';
    const withIt = on.score('IT Systems Engineer', itResume);
    process.env.RESUME_UNINDEXED_TITLE = 'false';
    const off = await load(SYSTEMS_JOBS);
    expect(off.score('IT Systems Engineer', SYSTEMS_RESUME)).toBeGreaterThan(on.score('IT Systems Engineer', SYSTEMS_RESUME));
    expect(withIt).toBeCloseTo(off.score('IT Systems Engineer', itResume), 6);
  }, 120_000);

  it('round 2: a bare one-word title and a title without the headline\'s occupation word score lower', async () => {
    process.env.RESUME_LENGTH_REF = '0';
    const jobs = [
      job('Driver', 'Deliver parcels around town in a company van.'),
      job('Truck Driver', 'Class A CDL tractor trailer routes, regional.'),
      job('Ramp Supervisor', 'Supervise the airline ramp crew, baggage and aircraft pushback.'),
      job('Ramp Agent', 'Airline ramp work: baggage and aircraft pushback.'),
    ];
    const truck = 'Truck driver with six years of Class A CDL tractor trailer routes; before that a delivery driver.';
    const ramp = 'Airline ramp agent with five years of baggage, aircraft pushback and ramp safety.';
    const on = await load(jobs);
    const offEnv = () => { process.env.RESUME_LENGTH_REF = '0'; process.env.RESUME_TITLE_RARITY_FLOOR = '0'; process.env.RESUME_HEAD_NOUN_MISS = '1'; };
    const bareOn = on.score('Driver', truck) / on.score('Truck Driver', truck);
    const supervisorOn = on.score('Ramp Supervisor', ramp);
    offEnv();
    const off = await load(jobs);
    expect(bareOn).toBeLessThan(off.score('Driver', truck) / off.score('Truck Driver', truck));
    expect(supervisorOn).toBeLessThan(off.score('Ramp Supervisor', ramp));
  }, 120_000);

  it('round 5: a very long résumé still scores its own job high (the length excess grows with its log)', async () => {
    const padding = Array.from({ length: 700 }, (_, i) => `word${String.fromCharCode(97 + (i % 26))}${String.fromCharCode(97 + Math.floor(i / 26) % 26)}${Math.floor(i / 676) ? 'x' : ''}`).join(' ');
    const long = `${SYSTEMS_RESUME} ${padding}`;
    const log = (await load(SYSTEMS_JOBS)).score('Systems Engineer', long);
    process.env.RESUME_LENGTH_CALIBRATION = 'power';
    const power = (await load(SYSTEMS_JOBS)).score('Systems Engineer', long);
    expect(log).toBeGreaterThan(power);
  }, 120_000);

  it('round 3: a one-term pool is not held in full', async () => {
    const { poolCoverage } = await import('./titlePools.js');
    const pool = { terms: [['care', 0.563]] as const, norm: 0.563 };
    expect(poolCoverage(pool, new Set(['care']))).toBe(1);
    expect(poolCoverage(pool, new Set(['care']), 5)).toBeCloseTo(0.1126, 3);
  });

  it("reads the headline's occupation words for the candidate pick", async () => {
    const jobs = [job('Ramp Agent', 'Load baggage and aircraft pushback for an airline.')];
    const on = await load(jobs);
    const resume = 'Jordan Smith\nDenver, CO | jordan@example.com\nSUMMARY\nLicensed airline ramp agent with five years loading aircraft.';
    expect(on.pools.headlinePhrase(on.store, resume)).toEqual(['airline', 'ramp', 'agent']);
    expect(on.pools.headlinePhrase(on.store, 'Senior Ramp Agent, Denver International (2020 - present)\nLoading aircraft.')).toEqual(['ramp', 'agent']);
    process.env.RESUME_PICK_PHRASE = 'false';
    const off = await load(jobs);
    expect(off.pools.headlinePhrase(off.store, resume)).toEqual([]);
  }, 120_000);
});
