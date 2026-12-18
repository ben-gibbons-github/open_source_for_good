import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import type { ScrapedEmployer } from '../scraping/core/ScrapedEmployer.js';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { FILLER_TOKENS } from '../searching/FillerTokens.js';
import { detectJobCountry } from '../searching/searchDistance/locationParts.js';
import { isHybridJob, isRemoteJob } from '../searching/searchDistance/remote.js';
import { getJobFreshnessScore } from '../searching/SearchFreshness.js';
import { readStoredSuggestions } from './derivedData.js';
import { decodeHaystack, encodeHaystack, haystackOffsets } from './haystack.js';
import { CorpusCollector, DerivedDataCollector, EmployerQueueCollector } from './indexCollectors.js';
import { EmployerDirectory } from './indexedEmployers.js';
import { FLAG_BELOW_MINIMUM_PAY, getIndexedJobInfo } from './indexedJobInfo.js';
import { lightJobFromRow } from './indexedJobs.js';
import { isEligibleJob } from '../searching/searchMain/filtering/predicates.js';
import { scoreIndexedResume } from './indexedResumeScore.js';
import { buildIndexedJobDocument, employerAiScore, jobContentHash, prepareIndexedJob, scoreLevel, storedJobBucket } from './jobDocument.js';
import { componentRanking, markDuplicates, rebucketJobs, scanIndex, type IndexScanContext, type IndexScanRow } from './maintenance.js';
import { SearchIndexQuery } from './SearchIndexQuery.js';
import { JOB_ROW_COLUMNS, SEEN_REFRESH_MS, SearchIndexStore, type IndexedJobRow } from './SearchIndexStore.js';
import { detectLanguage, foldAccents, lowerWords, queryTermGroups } from './searchText.js';

// These tests cover answers from prompts before 8.0: no minimum prompt version (PromptVersionGate.ts).
process.env.COMPANY_AI_MIN_PROMPT_VERSION = '0'

const dirs: string[] = [];
afterEach(() => {
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true });
});

function tempStore(): SearchIndexStore {
  const dir = mkdtempSync(path.join(tmpdir(), 'search-index-test-'));
  dirs.push(dir);
  return new SearchIndexStore(path.join(dir, 'index.sqlite'));
}

function job(overrides: Partial<ScrapedJob>): ScrapedJob {
  return {
    name: 'Job', company_name: 'Acme', location: 'Austin, TX', remote: 'Unknown', location_lon: 0, location_lat: 0,
    description: '', type: 'Full-time', source: 'Test', source_url: `https://example.com/${Math.random()}`, posted: '2026-09-20',
    impact_number: 0, audit_number: 0, audit_text: '', tags: [], ...overrides,
  };
}

function employer(name: string, score: number): ScrapedEmployer {
  return {
    name, ai_summary: 'summary', ai_red_flag_summary: '', ai_score: score, ai_red_flag_score: 0, ai_impact_summary: 'impact',
    ai_impact_score: score, employeeQualityOfLifeScore: score, employeeQualityOfLifeSummary: 'qol', promptVersion: '3.0',
  };
}

function jobKey(scraped: ScrapedJob): string {
  return `url:${scraped.source_url.trim().toLowerCase()}`;
}

function index(store: SearchIndexStore, jobs: Array<[ScrapedJob, ScrapedEmployer | null]>, seenMs = Date.now(), component = 'Test'): void {
  store.upsert(component, jobs.map(([scraped, owner]) => ({
    doc: buildIndexedJobDocument(component, prepareIndexedJob(component, scraped), jobKey(scraped), owner, jobContentHash(scraped)),
    seenMs,
  })));
  store.setMeta('built_at', new Date().toISOString());
}

function rows(store: SearchIndexStore): IndexedJobRow[] {
  return store.db.prepare(`SELECT ${JOB_ROW_COLUMNS} FROM jobs ORDER BY rid`).all() as IndexedJobRow[];
}

describe('search text normalization', () => {
  it('folds accents and matches word forms across languages', () => {
    expect(foldAccents('Pflegekräfte')).toBe('Pflegekrafte');
    expect(foldAccents('infirmière')).toBe('infirmiere');
    const [german] = queryTermGroups('Pflegekräfte', FILLER_TOKENS);
    const [singular] = queryTermGroups('Pflegekraft', FILLER_TOKENS);
    expect(german).toContain('pflegekraft');
    expect(singular).toContain('pflegekraft');
    const [french] = queryTermGroups('infirmière', FILLER_TOKENS);
    expect(french).toContain('infirmi');
    const [english] = queryTermGroups('nurses', FILLER_TOKENS);
    expect(english).toContain('nurs');
  });

  it('drops filler words and guesses the language from function words', () => {
    expect(queryTermGroups('the nurse and a doctor', FILLER_TOKENS)).toHaveLength(2);
    expect(detectLanguage(lowerWords('Wir suchen eine Pflegekraft für die Station und das Team'), 'english')).toBe('german');
    expect(detectLanguage(lowerWords('Senior Engineer'), 'english')).toBe('english');
    expect(detectLanguage(lowerWords('Senior Engineer'), null)).toBeNull();
  });
});

describe('Chinese, Japanese and Korean text', () => {
  it('splits runs into overlapping two-character pieces, leaving other words alone', () => {
    expect(lowerWords('看護師（パート）Tokyo 2号館')).toEqual(['看護', '護師', 'パー', 'ート', 'tokyo', '2', '号館']);
    expect(lowerWords('Senior Nurse')).toEqual(['senior', 'nurse']);
  });

  it('finds a Japanese posting by a word inside a longer run', () => {
    const store = tempStore();
    index(store, [[job({ name: '正看護師（日勤）', company_name: '医療法人 さくら会', location: '東京都千代田区, Japan', description: '病棟での看護業務全般をお任せします。' }), null]]);
    const query = new SearchIndexQuery(store);
    expect(query.findCandidates('看護師', 'japan').candidates).toHaveLength(1);
    expect(query.findCandidates('病棟 日勤', 'japan').candidates).toHaveLength(1);
    expect(query.findCandidates('薬剤師', 'japan').candidates.filter((candidate) => candidate.matchedTerms === 2)).toHaveLength(0);
  });
});

describe('haystack encoding', () => {
  it('round-trips to the JobTokenRecord layout', () => {
    const bytes = encodeHaystack([3, 9, 70_000], { ids: [3, 9], freqs: [10, 1], docLength: 11 }, { ids: [3], freqs: [10], docLength: 1 }, [4, 9]);
    const record = decodeHaystack(bytes);
    expect(Array.from(record)).toEqual([3, 3, 9, 70_000, 2, 11, 3, 9, 10, 1, 1, 1, 3, 10, 2, 4, 9]);
    expect(haystackOffsets(record)).toEqual({ searchCount: 3, job: 4, title: 10, exactTitle: 14 });
    expect(bytes.byteLength).toBeLessThan(17 * 4);
  });
});

describe('search index store and candidates', () => {
  it('returns all-word matches first, home country first, best AI score first', () => {
    const store = tempStore();
    const strong = employer('Strong Co', 90);
    const weak = employer('Weak Co', 20);
    index(store, [
      [job({ name: 'Registered Nurse', company_name: 'Weak Co', location: 'Austin, TX' }), weak],
      [job({ name: 'Registered Nurse', company_name: 'Strong Co', location: 'Denver, CO' }), strong],
      [job({ name: 'Nurse Assistant', company_name: 'Strong Co', location: 'Boston, MA' }), strong],
      [job({ name: 'Registered Nurse', company_name: 'Strong Co', location: 'Berlin, Germany' }), strong],
      [job({ name: 'Registered Nurse', company_name: 'Nobody Yet', location: 'Remote', remote: 'Remote' }), null],
    ]);
    const query = new SearchIndexQuery(store);
    const result = query.findCandidates('registered nurse', 'united states');

    expect(result.words).toHaveLength(2);
    expect(result.candidates.map((candidate) => [candidate.matchedTerms, store.bucketNameOf(candidate.row.bucket_id)])).toEqual([
      [2, 'united states'],
      [2, 'united states'],
      [2, 'remote'],
      [1, 'united states'],
      [2, 'germany'],
    ]);
    const [first, second] = result.candidates;
    expect(first.row.rid).toBeLessThan(second.row.rid);
    expect(first.row.company).toBe('Strong Co');
    expect(first.matchedTitleTerms).toBe(2);
    expect(result.stages.map((stage) => stage.stage)).toEqual(['home: 2/2 words', 'home: 1/2 words', 'elsewhere: 2/2 words', 'elsewhere: 1/2 words']);
  });

  it('finds a name written as one word from its parts, and retries a search that finds nothing without spaces', () => {
    const store = tempStore();
    index(store, [
      [job({ name: 'System Designer', company_name: 'Zerohomes', location: 'Denver, CO' }), null],
      [job({ name: 'Zero Waste Coordinator', company_name: 'City Works', location: 'Denver, CO' }), null],
      [job({ name: 'Homes Inspector', company_name: 'Build Right', location: 'Denver, CO' }), null],
      [job({ name: 'Data Engineer', company_name: 'Datalake', location: 'Denver, CO' }), null],
    ]);
    const query = new SearchIndexQuery(store);

    // "zero homes": the one-word company counts as both words typed ("zero" alone is a filler), ahead of
    // a job matching "homes".
    // (Candidates within a step come in score order; the final ranking sorts by words matched.)
    const result = query.findCandidates('Zero Homes', 'united states');
    expect(result.candidates.map((candidate) => [candidate.row.company, candidate.matchedTerms])
      .sort((left, right) => Number(right[1]) - Number(left[1]))).toEqual([
      ['Zerohomes', 2],
      ['Build Right', 1],
    ]);

    // Neither word is indexed on its own, but together they are: found through the joined word.
    expect(query.findCandidates('data lake', 'united states').candidates.map((candidate) => candidate.row.company)).toEqual(['Datalake']);
    // Nothing matches as typed ("zer ohomes"): retried without the space.
    expect(query.findCandidates('zer ohomes', 'united states').candidates.map((candidate) => candidate.row.company)).toEqual(['Zerohomes']);
    // A single word is never joined with anything.
    expect(query.findCandidates('homes', 'united states').candidates.map((candidate) => candidate.row.company)).toEqual(['Build Right']);
  });

  it('finds a company however its name is spaced, first, and splits unknown run-together words when nothing matches', async () => {
    const store = tempStore();
    index(store, [
      [job({ name: 'Curriculum Designer', company_name: 'codeorg' }), null],
      [job({ name: 'Curriculum Writer', company_name: 'Code.org' }), null],
      // Matches "code" and "org" as words, but isn't the company.
      [job({ name: 'Code Reviewer', company_name: 'Acme Org Services' }), null],
      [job({ name: 'Field Geologist', company_name: 'KoBold Metals', location: 'Denver, CO' }), null],
      [job({ name: 'Metals Buyer', company_name: 'Scrap Yard', location: 'Denver, CO' }), null],
      [job({ name: 'Teller', company_name: 'Bank of America', location: 'Charlotte, NC' }), null],
      [job({ name: 'Registered Nurse', company_name: 'Mercy Health' }), null],
    ]);
    const derived = new DerivedDataCollector();
    await scanIndex(store, [derived]);
    await derived.builder.write(store);
    const query = new SearchIndexQuery(store);
    // The companies ranked first: the most exact-title-level matches (a company named like the query counts as all).
    const top = (text: string) => {
      const candidates = query.findCandidates(text, 'united states').candidates;
      const best = Math.max(...candidates.map((candidate) => candidate.matchedExactTitleTerms));
      return candidates.filter((candidate) => candidate.matchedExactTitleTerms === best).map((candidate) => candidate.row.company).sort();
    };

    for (const text of ['code org', 'codeorg', 'code.org', 'Code Org']) expect(top(text), text).toEqual(['Code.org', 'codeorg']);
    for (const text of ['kobold metals', 'koboldmetals', 'kobold']) expect(top(text), text).toEqual(['KoBold Metals']);
    for (const text of ['bank of america', 'bankofamerica']) expect(top(text), text).toEqual(['Bank of America']);

    // A word the index doesn't know, run together: split when nothing matches it.
    expect(query.splitRunTogether('registerednurse')).toBe('registered nurse');
    expect(top('registerednurse')).toEqual(['Mercy Health']);
    // Known words and short ones are left alone, and nonsense still finds nothing.
    expect(query.splitRunTogether('metals')).toBe('');
    expect(query.splitRunTogether('kobol')).toBe('');
    expect(query.findCandidates('zzqxwvut', 'united states').candidates).toEqual([]);

    // The Companies tab: companies named like the query first, however it's spaced.
    const directory = new EmployerDirectory(store);
    for (const text of ['code org', 'codeorg', 'code.org']) {
      expect((await directory.search({ query: text })).matched.slice(0, 2).map((wrapper) => wrapper.employer.name).sort(), text).toEqual(['Code.org', 'codeorg']);
    }
    expect((await directory.search({ query: 'koboldmetals' })).matched.map((wrapper) => wrapper.employer.name)).toEqual(['KoBold Metals']);
  });

  it('matches across languages and returns top jobs for an empty query', () => {
    const store = tempStore();
    const owner = employer('Klinik', 60);
    index(store, [
      [job({ name: 'Pflegekräfte (m/w/d) gesucht', company_name: 'Klinik', location: 'Berlin, Germany', description: 'Wir suchen Pflegekräfte für unser Team und die Station.' }), owner],
      [job({ name: 'Infirmière de nuit', company_name: 'Klinik', location: 'Lyon, France', description: 'Nous recherchons une infirmière pour le service de nuit avec votre équipe.' }), owner],
    ]);
    const query = new SearchIndexQuery(store);
    expect(query.findCandidates('Pflegekraft', 'germany').candidates).toHaveLength(1);
    expect(query.findCandidates('infirmier', 'france').candidates).toHaveLength(1);
    expect(query.findCandidates('glaciologist', 'germany').candidates).toHaveLength(0);
    expect(query.findCandidates('', 'germany').candidates.map((candidate) => candidate.matchedTerms)).toEqual([0, 0]);
  });

  it('updates in place, moves on score changes, rescores employers and removes jobs', () => {
    const store = tempStore();
    const posting = job({ name: 'Data Analyst', company_name: 'Late Scored Inc', location: 'Austin, TX', posted: '2026-09-20' });
    index(store, [[posting, null]]);
    const query = new SearchIndexQuery(store);
    const [unscored] = query.findCandidates('analyst', 'united states').candidates;

    index(store, [[{ ...posting, description: 'SQL and dashboards' }, null]]);
    const [updated] = query.findCandidates('dashboards', 'united states').candidates;
    expect(updated.row.rid).toBe(unscored.row.rid);
    expect(query.findCandidates('analyst', 'united states').candidates).toHaveLength(1);

    const scored = employer('Late Scored Inc', 80);
    const moved = store.rescoreEmployer('late scored inc', '', () => scoreLevel(employerAiScore(scored)));
    expect(moved).toBe(1);
    const [rescored] = query.findCandidates('analyst', 'united states').candidates;
    expect(rescored.row.rid).toBeLessThan(unscored.row.rid);
    expect(rescored.row.title).toBe('Data Analyst');
    expect(query.findCandidates('dashboards', 'united states').candidates).toHaveLength(1);

    expect(store.remove('Test', [jobKey(posting)])).toBe(1);
    expect(query.findCandidates('analyst', 'united states').candidates).toHaveLength(0);
    expect(store.countJobs()).toBe(0);
  });

  it('marks a job closed when its page is gone, leaves it out of searches unless asked for, and opens it again', () => {
    const store = tempStore();
    const open = job({ name: 'Nurse', source_url: 'https://example.com/open' });
    const closing = job({ name: 'Nurse', source_url: 'https://example.com/closing' });
    index(store, [[open, null], [closing, null]]);
    const key = rows(store).find((row) => lightJobFromRow(store, row, new Map()).source_url === 'https://example.com/closing')!.job_key;
    expect(store.markClosed('Test', [key], true)).toBe(1);
    const light = rows(store).map((row) => lightJobFromRow(store, row, new Map()));
    expect(light.filter((j) => j.is_closed).map((j) => j.source_url)).toEqual(['https://example.com/closing']);
    const context = { includeRemoteJobs: true, includeInPersonJobs: true, includeHybridJobs: true, includeClosedJobs: false, hiddenJobUrls: new Set<string>(), hiddenCompanies: new Set<string>() } as never;
    expect(light.filter((j) => isEligibleJob(j, context)).map((j) => j.source_url)).toEqual(['https://example.com/open']);
    expect(light.filter((j) => isEligibleJob(j, { ...(context as object), includeClosedJobs: true } as never))).toHaveLength(2);
    expect(store.markClosed('Test', [key], false)).toBe(1);
    expect(rows(store).every((row) => !lightJobFromRow(store, row, new Map()).is_closed)).toBe(true);
  });

  it('marks a full-time job whose posted pay is far below the minimum wage, leaves it out of searches, and hashes it apart', () => {
    const store = tempStore();
    const pay = { salary_min: 400, salary_period: 'month', salary_currency: 'USD' } as const;
    const fair = job({ name: 'Driver', source_url: 'https://example.com/fair', salary_min: 4000, salary_period: 'month', salary_currency: 'USD', salary_source: 'posted' });
    const low = job({ name: 'Driver', source_url: 'https://example.com/low', ...pay, salary_source: 'posted' });
    const misread = job({ name: 'Driver', source_url: 'https://example.com/misread', ...pay, salary_source: 'description' });
    index(store, [[fair, null], [low, null], [misread, null]]);
    const light = rows(store).map((row) => lightJobFromRow(store, row, new Map()));
    const context = { includeRemoteJobs: true, includeInPersonJobs: true, includeHybridJobs: true, includeClosedJobs: false, hiddenJobUrls: new Set<string>(), hiddenCompanies: new Set<string>() } as never;
    expect(light.filter((j) => isEligibleJob(j, context)).map((j) => j.source_url).sort())
      .toEqual(['https://example.com/fair', 'https://example.com/misread']);
    // Pay isn't part of the hash, but whether it hides the job is: a change either way indexes the job again.
    expect(jobContentHash(misread)).toBe(jobContentHash(fair));
    expect(jobContentHash(low)).not.toBe(jobContentHash(fair));
    // Its pay put right: indexed again (the hash changed), and found again.
    const stored = rows(store).find((row) => lightJobFromRow(store, row, new Map()).source_url === 'https://example.com/low')!;
    expect(stored.flags & FLAG_BELOW_MINIMUM_PAY).not.toBe(0);
    const corrected = { ...low, salary_min: 4000 };
    const entry = { jobKey: stored.job_key, contentHash: jobContentHash(corrected), level: stored.level, seenMs: stored.seen_ms };
    expect(store.touchUnchanged('Test', [entry]).has(stored.job_key)).toBe(true);
    index(store, [[corrected, null]]);
    expect(rows(store).map((row) => lightJobFromRow(store, row, new Map())).filter((j) => isEligibleJob(j, context))).toHaveLength(3);
  });

  it('leaves FTS merging to mergeStep, reporting each write', () => {
    const store = tempStore();
    let writes = 0;
    store.onFtsWrite = () => { writes += 1; };
    for (let n = 0; n < 6; n += 1) index(store, [[job({ name: `Welder ${n}`, company_name: 'Forge Co' }), null]]);
    expect(writes).toBe(6);
    const query = new SearchIndexQuery(store);
    const before = query.findCandidates('welder', 'united states').candidates.map((candidate) => candidate.row.rid);

    // Six one-job writes leave six b-trees; merging combines them, then has nothing left to do.
    expect(store.mergeStep()).toBe(true);
    let steps = 1;
    while (store.mergeStep()) steps += 1;
    expect(steps).toBeLessThan(10);
    expect(query.findCandidates('welder', 'united states').candidates.map((candidate) => candidate.row.rid)).toEqual(before);
    expect(before).toHaveLength(6);
  });

  it('refuses an index from another schema version without changing it', () => {
    const dir = mkdtempSync(path.join(tmpdir(), 'search-index-test-'));
    dirs.push(dir);
    const file = path.join(dir, 'old.sqlite');
    const old = new SearchIndexStore(file);
    old.setMeta('schema_version', '3');
    const tables = () => old.db.prepare("SELECT count(*) FROM sqlite_master").pluck().get();
    old.db.exec('DROP TABLE employers');
    const before = tables();
    old.close();
    expect(() => new SearchIndexStore(file)).toThrow(/schema 3 doesn't match/);
    const reopened = new SearchIndexStore(file, { readonly: true });
    expect(reopened.db.prepare("SELECT count(*) FROM sqlite_master").pluck().get()).toBe(before);
    reopened.close();
  });

  it('only re-tokenizes re-saved jobs whose content or score changed', () => {
    const store = tempStore();
    const posting = job({ name: 'Line Cook', company_name: 'Diner Co', location: 'Austin, TX' });
    index(store, [[posting, null]], 1_000);
    const entry = (saved: ScrapedJob, level: number, seenMs = 1_000 + SEEN_REFRESH_MS) => ({ jobKey: jobKey(saved), contentHash: jobContentHash(saved), level, seenMs });

    // Seen again within SEEN_REFRESH_MS: nothing rewritten; later: its last-seen time moves.
    expect(store.touchUnchanged('Test', [entry(posting, 0, 2_000)]).size).toBe(0);
    expect(store.db.prepare('SELECT seen_ms FROM jobs').pluck().get()).toBe(1_000);
    expect(store.touchUnchanged('Test', [entry(posting, 0)]).size).toBe(0);
    expect(store.db.prepare('SELECT seen_ms FROM jobs').pluck().get()).toBe(1_000 + SEEN_REFRESH_MS);
    const edited = { ...posting, description: 'Grill and prep' };
    expect([...store.touchUnchanged('Test', [entry(edited, 0)])]).toEqual([jobKey(posting)]);
    expect([...store.touchUnchanged('Test', [entry(posting, 700)])]).toEqual([jobKey(posting)]);
    const newPosting = job({ name: 'Server', source_url: 'https://example.com/server' });
    expect([...store.touchUnchanged('Test', [entry(newPosting, 0)])]).toEqual([jobKey(newPosting)]);
    expect([...store.touchUnchanged('Other', [entry(posting, 0)])]).toEqual([jobKey(posting)]);
  });

  it('counts exact title matches separately from stem-only ones ("accountant" vs "account")', () => {
    const store = tempStore();
    const owner = employer('Books Co', 50);
    index(store, [
      [job({ name: 'Account Executive', company_name: 'Books Co' }), owner],
      [job({ name: 'Project Accountant', company_name: 'Books Co' }), owner],
    ]);
    const candidates = new SearchIndexQuery(store).findCandidates('accountant', 'united states').candidates;
    expect(candidates).toHaveLength(2);
    const exact = Object.fromEntries(candidates.map((candidate) => [candidate.matchedExactTitleTerms, candidate.matchedTitleTerms]));
    expect(exact).toEqual({ 0: 1, 1: 1 });
  });

  it('finds matching jobs of specific employers (rated companies) outside the candidate cap', () => {
    const store = tempStore();
    index(store, [
      [job({ name: 'Warehouse Associate', company_name: 'Rated Co' }), null],
      [job({ name: 'Office Manager', company_name: 'Rated Co' }), null],
    ]);
    const query = new SearchIndexQuery(store);
    const rated = query.findEmployerCandidates('warehouse', ['rated co']);
    expect(rated).toHaveLength(1);
    expect(rated[0].matchedTitleTerms).toBe(1);
  });
});

describe('light jobs', () => {
  it('rebuild the ranking fields and read description signals from the index', () => {
    const store = tempStore();
    const posting = job({
      name: '<b>Nurse</b> &amp; Carer', company_name: 'Qwzx Vorpal Care', location: 'Unknown', remote: 'Unknown', type: 'Full-time',
      source_url: 'https://Example.com/Jobs/1', posted: '2026-09-20T10:00:00.000Z',
      description: 'A hybrid role based in Germany, partly remote.', location_lat: 52.5, location_lon: 13.4,
    });
    index(store, [[posting, null]]);
    const [row] = rows(store);
    const light = lightJobFromRow(store, row, new Map());

    expect(light.name).toBe('Nurse & Carer');
    expect(light.source_url).toBe('https://Example.com/Jobs/1');
    expect(light.source).toBe('Test');
    expect(light.posted).toBe('2026-09-20T10:00:00.000Z');
    expect(light.description).toBe('');
    expect([light.location_lat, light.location_lon]).toEqual([52.5, 13.4]);
    expect(light.scrapedEmployer?.name).toBe('Qwzx Vorpal Care');
    expect(isHybridJob(light)).toBe(true);
    expect(isRemoteJob(light)).toBe(false);
    expect(detectJobCountry(light)).toBe('germany');
    expect(getIndexedJobInfo(light)?.jobKey).toBe('url:https://example.com/jobs/1');
  });

  it('flags jobs no scrape has returned in 45 days as stale, with zero freshness', () => {
    const store = tempStore();
    const dayMs = 86_400_000;
    const recent = new Date(Date.now() - 2 * dayMs).toISOString();
    index(store, [[job({ name: 'Fresh Role', posted: recent }), null]], Date.now() - dayMs);
    index(store, [[job({ name: 'Stale Role', posted: recent }), null]], Date.now() - 50 * dayMs);
    const memo = new Map();
    const byTitle = Object.fromEntries(rows(store).map((row) => [row.title, lightJobFromRow(store, row, memo)]));
    expect(byTitle['Fresh Role'].is_stale).toBe(false);
    expect(getJobFreshnessScore(byTitle['Fresh Role'])).toBeGreaterThan(0.5);
    expect(byTitle['Stale Role'].is_stale).toBe(true);
    expect(getJobFreshnessScore(byTitle['Stale Role'])).toBe(0);
    expect(Date.parse(byTitle['Stale Role'].last_seen_at!)).toBeLessThan(Date.now() - 49 * dayMs);
  });

  it('scores resumes against the index haystack, title words weighing most', () => {
    const store = tempStore();
    index(store, [
      [job({ name: 'Registered Nurse', company_name: 'Care Co', description: 'Patient care in the intensive care unit. Nursing licence required.' }), null],
      [job({ name: 'Software Engineer', company_name: 'Code Co', description: 'Build web services in TypeScript and Postgres.' }), null],
    ]);
    const memo = new Map();
    const [nurse, engineer] = rows(store)
      .map((row) => lightJobFromRow(store, row, memo))
      .sort((a, b) => a.name.localeCompare(b.name));
    const resume = 'Registered nurse with eight years of intensive care experience. Nursing licence, patient care.';
    const nurseScore = scoreIndexedResume(store, nurse, resume)!;
    const engineerScore = scoreIndexedResume(store, engineer, resume)!;
    expect(nurseScore).toBeGreaterThan(0.2);
    expect(engineerScore).toBeLessThan(nurseScore / 3);
    expect(scoreIndexedResume(store, job({}), resume)).toBeUndefined();
  });
});

describe('maintenance', () => {
  it('moves jobs indexed under older location rules to the bucket they get now, keeping their score level', async () => {
    const store = tempStore();
    const owner = employer('Hopital Co', 70);
    const lyon = job({ name: 'Registered Nurse', company_name: 'Hopital Co', location: 'Lyon', description: 'Night shifts on the ward.' });
    const doc = buildIndexedJobDocument('Test', prepareIndexedJob('Test', lyon), jobKey(lyon), owner, jobContentHash(lyon));
    // Indexed before "Lyon" was known to be in France.
    store.upsert('Test', [{ doc: { ...doc, bucket: 'unknown' }, seenMs: Date.now() }]);
    index(store, [[job({ name: 'Registered Nurse', company_name: 'Hopital Co', location: 'Austin, TX' }), owner]]);
    const query = new SearchIndexQuery(store);
    expect(query.findCandidates('nurse', 'france').candidates.map((candidate) => store.bucketNameOf(candidate.row.bucket_id))).toEqual(['unknown', 'united states']);

    const summary = await rebucketJobs(store, (row) => storedJobBucket(row, null));
    expect(summary).toMatchObject({ checked: 2, moved: 1 });
    const [moved, other] = query.findCandidates('nurse', 'france').candidates;
    expect(store.bucketNameOf(moved.row.bucket_id)).toBe('france');
    expect(moved.row).toMatchObject({ title: 'Registered Nurse', location: 'Lyon', level: doc.level });
    expect(store.bucketNameOf(other.row.bucket_id)).toBe('united states');
    // Its search terms moved with it.
    expect(query.findCandidates('ward', 'france').candidates.map((candidate) => candidate.row.rid)).toEqual([moved.row.rid]);
    expect((await rebucketJobs(store, (row) => storedJobBucket(row, null))).moved).toBe(0);
  });

  it('flags same-URL copies and cross-source re-listings, never jobs of one component', async () => {
    const store = tempStore();
    const shared = 'https://jobs.example.com/42';
    index(store, [[job({ name: 'Data Engineer', company_name: 'Big Co', location: 'Austin, TX', source_url: shared }), null]], Date.now(), 'Lever');
    index(store, [[job({ name: 'Data Engineer', company_name: 'Big Co', location: 'Austin, TX', source_url: shared }), null]], Date.now(), 'Greenhouse');
    index(store, [
      [job({ name: 'Nurse Practitioner', company_name: 'Clinic LLC', location: 'Denver, CO', source_url: 'https://agg.example.com/1' }), null],
    ], Date.now(), 'Adzuna');
    index(store, [
      [job({ name: 'Nurse Practitioner', company_name: 'Clinic', location: 'Denver, CO', source_url: 'https://clinic.example.com/1' }), null],
      [job({ name: 'Nurse Practitioner', company_name: 'Clinic', location: 'Denver, CO', source_url: 'https://clinic.example.com/2' }), null],
    ], Date.now(), 'Workday');

    const summary = await markDuplicates(store, componentRanking(['Lever', 'Greenhouse', 'Workday', 'Adzuna']));
    expect(summary).toMatchObject({ urlDuplicates: 1, relistings: 1 });
    const flagged = store.db.prepare('SELECT c.name, j.job_key FROM jobs j JOIN components c ON c.id = j.component_id WHERE dup = 1 ORDER BY c.name').all();
    expect(flagged).toEqual([
      { name: 'Adzuna', job_key: 'url:https://agg.example.com/1' },
      { name: 'Greenhouse', job_key: `url:${shared}` },
    ]);
    const query = new SearchIndexQuery(store);
    expect(query.findCandidates('nurse practitioner', 'united states').candidates.map((candidate) => candidate.componentName)).toEqual(['Workday', 'Workday']);
    expect(query.findCandidates('data engineer', 'united states').candidates.map((candidate) => candidate.componentName)).toEqual(['Lever']);

    // A second pass changes nothing.
    expect((await markDuplicates(store, componentRanking(['Lever', 'Greenhouse', 'Workday', 'Adzuna']))).changed).toBe(0);
  });

  it('collects counts, fresh-job company queues, suggestions and company summaries', async () => {
    const store = tempStore();
    const dayMs = 86_400_000;
    index(store, [
      [job({ name: 'Senior Software Engineer', company_name: 'Acme Robotics', location: 'Austin, TX', source: 'Greenhouse' }), null],
      [job({ name: 'Software Engineer II', company_name: 'Acme Robotics', location: 'Remote', remote: 'Remote' }), null],
      // Searchable, but no company: not counted, queued for AI or listed.
      [job({ name: 'Aide-soignant', company_name: 'Employer not named', location: 'Lyon, France' }), null],
    ]);
    index(store, [
      [job({ name: 'Barista', company_name: 'Old Cafe', location: 'Seattle, WA', posted: '2025-01-01' }), null],
    ], Date.now() - 90 * dayMs);

    const corpus = new CorpusCollector();
    const queue = new EmployerQueueCollector(componentRanking(['Test']));
    const derived = new DerivedDataCollector();
    const scan = await scanIndex(store, [corpus, queue, derived]);
    expect(scan.rows).toBe(4);
    expect(corpus.summary()).toEqual({ totalJobs: 4, totalEmployers: 2, totalSources: 2, staleJobs: 1 });
    expect(queue.result().map((entry) => [entry.employerName, entry.jobCount])).toEqual([['Acme Robotics', 2]]);

    expect(await derived.builder.write(store)).toMatchObject({ employers: 2 });
    const suggestions = readStoredSuggestions(store).suggestions.map((entry) => entry.display);
    expect(suggestions).toEqual(expect.arrayContaining(['Acme Robotics', 'Senior Software Engineer', 'Software Engineer']));

    const directory = new EmployerDirectory(store);
    const found = await directory.search({ query: 'robot' });
    expect(found.matched.map((wrapper) => [wrapper.employer.name, wrapper.employer.jobCount, wrapper.employer.hasRemoteJobs])).toEqual([['Acme Robotics', 2, true]]);
    expect((await directory.search({ query: '' })).size).toBe(2);
    expect((await directory.search({ query: '', includeInPersonJobs: false, includeHybridJobs: false })).matched.map((wrapper) => wrapper.employer.name)).toEqual(['Acme Robotics']);
  });
});

describe('index writes under pressure', () => {
  it('merges segments inside a commit well before FTS5 fails writes at 2,000 segments', () => {
    const store = tempStore();
    const config = Object.fromEntries(store.db.prepare('SELECT k, v FROM jobs_fts_config').raw().all() as Array<[string, number]>);
    expect(config).toMatchObject({ automerge: 0, crisismerge: 64 });
    for (let i = 0; i < 200; i += 1) index(store, [[job({ name: `Welder ${i}` }), null]]);
    const segments = store.db.prepare('SELECT count(DISTINCT segid) FROM jobs_fts_idx').pluck().get() as number;
    expect(segments).toBeLessThan(80);
  });

  it('drops cached term ids when a write rolls back', () => {
    const store = tempStore();
    index(store, [[job({ name: 'Nurse' }), null]]);
    store.db.exec("CREATE TRIGGER boom BEFORE INSERT ON jobs WHEN NEW.title = 'Boom zorblaxword' BEGIN SELECT RAISE(ABORT, 'boom'); END;");
    expect(() => index(store, [[job({ name: 'Boom zorblaxword' }), null]])).toThrow(/boom/);
    index(store, [[job({ name: 'Quuxterm' }), null]]);
    index(store, [[job({ name: 'Zorblaxword' }), null]]);
    const terms = store.db.prepare("SELECT term FROM vocab WHERE term IN ('zorblaxword', 'quuxterm') ORDER BY term").pluck().all();
    expect(terms).toEqual(['quuxterm', 'zorblaxword']);
  });
});

describe('the AI queue', () => {
  it("builds an employer's prompt from its most direct source holding the most of its jobs", () => {
    const queue = new EmployerQueueCollector(componentRanking(['Workable', 'Jooble', 'Workday']));
    let rid = 0;
    const add = (componentName: string, company: string, title: string) => queue.add(
      { rid: ++rid, employer_key: company.toLowerCase(), company, title, job_key: `${componentName}-${rid}` } as unknown as IndexScanRow,
      { componentName, stale: false } as unknown as IndexScanContext,
    );
    add('Workable', 'Target', 'Financial Crime Executive');
    for (let i = 0; i < 3; i += 1) add('Jooble', 'Target', 'Cashier');
    add('Workday', 'Target', 'Store Team Member');
    add('Workday', 'Target', 'Guest Advocate');
    add('Jooble', 'Acme', 'Welder');
    const byName = new Map(queue.result().map((entry) => [entry.employerName, entry]));
    // Workable is declared first, but Workday (also first-party) holds more of Target's jobs; Jooble is an aggregator.
    expect(byName.get('Target')).toMatchObject({ jobCount: 6, title: 'Store Team Member', representative: { componentName: 'Workday' } });
    expect(byName.get('Acme')).toMatchObject({ jobCount: 1, representative: { componentName: 'Jooble' } });
  });
});

describe('searching within one employer', () => {
  it('keeps the jobs that match every word, as the main search reads them', () => {
    const store = tempStore();
    const target = employer('Target', 60);
    index(store, [
      [job({ name: 'Registered Nurse', company_name: 'Target', description: 'Night shifts at our clinic.' }), target],
      [job({ name: 'Store Team Member', company_name: 'Target', description: 'Cashier and nursing room cover.' }), target],
      [job({ name: 'Cashier', company_name: 'Target', description: 'Front of store.' }), target],
    ]);
    const query = new SearchIndexQuery(store);
    const all = rows(store);
    const titles = (found: IndexedJobRow[]) => found.map((row) => row.title).sort();
    expect(titles(query.rowsMatchingEveryWord('nurse', all))).toEqual(['Registered Nurse', 'Store Team Member']);
    expect(titles(query.rowsMatchingEveryWord('nurse night', all))).toEqual(['Registered Nurse']);
    expect(titles(query.rowsMatchingEveryWord('the cashier', all))).toEqual(['Cashier', 'Store Team Member']);
    expect(query.rowsMatchingEveryWord('cashier zeppelin', all)).toEqual([]);
    expect(query.rowsMatchingEveryWord('', all)).toHaveLength(3);
  });
});
