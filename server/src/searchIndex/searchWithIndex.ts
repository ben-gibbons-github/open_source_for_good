import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { lightJobFromRow, type EmployerMemo } from './indexedJobs.js';
import { SEARCH_CANDIDATE_LIMIT, type CandidateSearchResult, type SearchCandidate } from './SearchIndexQuery.js';
import type { SearchIndexStore } from './SearchIndexStore.js';
import { getSearchIndex } from './searchIndexRuntime.js';
import { SEARCH_INDEX_FILE } from './searchIndexPaths.js';
import { indexWorkerEnabled, selectInWorker } from './candidateWorkerClient.js';
import { FILLER_TOKENS } from '../searching/FillerTokens.js';
import { queryWords } from './searchText.js';
import { headlinePhrase, resumeTieBreak, resumeTitleWords } from './titlePools.js';
import { normalizedResume, storeWords } from './resumeNormalize.js';

// Candidate selection for SEARCH_BACKEND=index: the index picks which jobs a search considers (see
// SearchIndexQuery.ts; rows flagged as duplicates are skipped there) and they become light jobs for
// the usual filters and scoring.

export interface QueryMatchInfo {
  matchedTerms: number;
  matchedTitleTerms: number;
  matchedExactTitleTerms: number;
}

export interface IndexCandidates {
  /** Candidate jobs in index order, then matching jobs of rated companies not already included. */
  jobs: ScrapedJob[];
  matchInfo: Map<ScrapedJob, QueryMatchInfo>;
  /** How many jobs a search keeps (the candidate cap). */
  limit: number;
}

// Fetched beyond the cap so filters (remote/in-person, hidden jobs...) still leave a full set.
const OVERFETCH = 1.2;

/** Light jobs for candidates, with their query match counts. */
export function toLightJobs(store: SearchIndexStore, candidates: SearchCandidate[], memo: EmployerMemo = new Map()): {
  jobs: ScrapedJob[];
  matchInfo: Map<ScrapedJob, QueryMatchInfo>;
} {
  const jobs: ScrapedJob[] = [];
  const matchInfo = new Map<ScrapedJob, QueryMatchInfo>();
  for (const candidate of candidates) {
    const job = lightJobFromRow(store, candidate.row, memo, candidate.record);
    jobs.push(job);
    matchInfo.set(job, {
      matchedTerms: candidate.matchedTerms,
      matchedTitleTerms: candidate.matchedTitleTerms,
      matchedExactTitleTerms: candidate.matchedExactTitleTerms,
    });
  }
  return { jobs, matchInfo };
}

/** Null when no index is available. */
// The candidates a search's words, country and seniority levels select (2026-10-17: 2-3 s a search, redone for every
// change of weights, salary or résumé): the last few, for 5 minutes. Light jobs are built from them afresh each time, so
// no search's scoring leaks into another's.
const CANDIDATE_CACHE_MS = 5 * 60_000
// 2026-11-03: two (was four): each entry is ~60,000 candidate rows and the server's footprint reached 9.8 GB with the machine swapping.
const CANDIDATE_CACHE_ENTRIES = 2
const candidateCache = new Map<string, { at: number; store: unknown; result: CandidateSearchResult }>()

interface CandidatePlan {
  index: NonNullable<ReturnType<typeof getSearchIndex>>
  titles: string[]
  phrase: string[]
  cacheKey: string
  limit: number
}

function planCandidates(query: string, homeCountry: string | null, seniorityLevels: readonly number[], resumeText: string): CandidatePlan | null {
  const index = getSearchIndex();
  if (!index) return null;
  // With a résumé and no words, the résumé picks half the candidates: jobs titled as it fits best (titlePools.ts).
  const titles = query.trim() === '' && resumeText.trim() !== ''
    ? resumeTitleWords(index.store, new Set(queryWords(normalizedResume(resumeText, storeWords(index.store)), FILLER_TOKENS).flatMap((word) => word.forms)), 4,
      resumeTieBreak(normalizedResume(resumeText, storeWords(index.store))))
    : [];
  // The headline's occupation words: jobs holding all of them come first (titlePools.headlinePhrase, 2026-10-17).
  const phrase = titles.length > 0 ? headlinePhrase(index.store, resumeText) : [];
  const cacheKey = JSON.stringify([titles, phrase, titles.length > 0 ? '' : query, homeCountry, seniorityLevels])
  return { index, titles, phrase, cacheKey, limit: Math.round(SEARCH_CANDIDATE_LIMIT * OVERFETCH) }
}

function cachedResult(plan: CandidatePlan): CandidateSearchResult | null {
  const cached = candidateCache.get(plan.cacheKey)
  if (cached && Date.now() - cached.at < CANDIDATE_CACHE_MS && cached.store === plan.index.store) {
    // Most recently used last.
    candidateCache.delete(plan.cacheKey)
    candidateCache.set(plan.cacheKey, cached)
    return cached.result
  }
  return null
}

function rememberResult(plan: CandidatePlan, result: CandidateSearchResult): void {
  candidateCache.set(plan.cacheKey, { at: Date.now(), store: plan.index.store, result })
  while (candidateCache.size > CANDIDATE_CACHE_ENTRIES) candidateCache.delete(candidateCache.keys().next().value!)
}

function finishCandidates(plan: CandidatePlan, query: string, homeCountry: string | null, ratedCompanyKeys: ReadonlySet<string>,
  seniorityLevels: readonly number[], result: CandidateSearchResult, started: number): IndexCandidates {
  const { index, titles, phrase } = plan
  const rated = ratedCompanyKeys.size > 0 ? index.query.findEmployerCandidates(query, [...ratedCompanyKeys], seniorityLevels) : [];
  const seen = new Set(result.candidates.map((candidate) => candidate.row.rid));
  const all = [...result.candidates, ...rated.filter((candidate) => !seen.has(candidate.row.rid))];
  const selectedMs = performance.now() - started;
  const { jobs, matchInfo } = toLightJobs(index.store, all);

  console.log(
    `[SearchIndex] query="${query}"${titles.length > 0 ? ` résumé titles=${titles.join(',')}${phrase.length > 0 ? ` headline=${phrase.join(' ')}` : ''}` : ''} country=${homeCountry ?? '-'}${seniorityLevels.length > 0 ? ` seniority=${seniorityLevels.join(',')}` : ''} words=${result.words.length} candidates=${result.candidates.length} ` +
    `rated=${rated.length} select=${selectedMs.toFixed(0)}ms total=${(performance.now() - started).toFixed(0)}ms stages=${JSON.stringify(result.stages)}`,
  );
  return { jobs, matchInfo, limit: SEARCH_CANDIDATE_LIMIT };
}

function selectOnMainThread(plan: CandidatePlan, query: string, homeCountry: string | null, seniorityLevels: readonly number[]): CandidateSearchResult {
  return plan.titles.length > 0
    ? plan.index.query.findResumeCandidates(plan.titles, homeCountry, plan.limit, seniorityLevels, plan.phrase)
    : plan.index.query.findCandidates(query, homeCountry, plan.limit, false, seniorityLevels);
}

export function collectIndexCandidates(
  query: string,
  homeCountry: string | null,
  ratedCompanyKeys: ReadonlySet<string>,
  seniorityLevels: readonly number[] = [],
  resumeText = '',
): IndexCandidates | null {
  const started = performance.now();
  const plan = planCandidates(query, homeCountry, seniorityLevels, resumeText)
  if (!plan) return null;
  let result = cachedResult(plan)
  if (!result) {
    result = selectOnMainThread(plan, query, homeCountry, seniorityLevels)
    rememberResult(plan, result)
  }
  return finishCandidates(plan, query, homeCountry, ratedCompanyKeys, seniorityLevels, result, started);
}

// The store handles seen so far, numbered: the worker reopens its connection when the number changes (a rebuilt index file).
const storeGenerations = new WeakMap<object, number>()
let nextStoreGeneration = 1
function generationOf(store: object): number {
  let generation = storeGenerations.get(store)
  if (generation === undefined) { generation = nextStoreGeneration++; storeGenerations.set(store, generation) }
  return generation
}
// Searches asking for the same candidates at once share one selection.
const inFlight = new Map<string, Promise<CandidateSearchResult>>()

/**
 * collectIndexCandidates with the full-text selection run in a worker thread (candidateWorker.ts), so a cold search no longer
 * freezes the server for its 3-9 s of SQLite (the owner, 2026-11-03). Same answer; falls back to the main thread when the
 * worker is off or fails.
 */
export async function collectIndexCandidatesAsync(
  query: string,
  homeCountry: string | null,
  ratedCompanyKeys: ReadonlySet<string>,
  seniorityLevels: readonly number[] = [],
  resumeText = '',
): Promise<IndexCandidates | null> {
  if (!indexWorkerEnabled()) return collectIndexCandidates(query, homeCountry, ratedCompanyKeys, seniorityLevels, resumeText)
  const started = performance.now();
  const plan = planCandidates(query, homeCountry, seniorityLevels, resumeText)
  if (!plan) return null;
  let result = cachedResult(plan)
  if (!result) {
    let selecting = inFlight.get(plan.cacheKey)
    if (!selecting) {
      const gen = generationOf(plan.index.store)
      const file = SEARCH_INDEX_FILE
      selecting = (plan.titles.length > 0
        ? selectInWorker({ op: 'resume', file, gen, titles: plan.titles, homeCountry, limit: plan.limit, seniorityLevels, phrase: plan.phrase })
        : selectInWorker({ op: 'find', file, gen, query, homeCountry, limit: plan.limit, seniorityLevels }))
        .catch((error) => {
          console.warn('[SearchIndex] The candidate worker failed for this search; using the main thread:', error instanceof Error ? error.message : error)
          return selectOnMainThread(plan, query, homeCountry, seniorityLevels)
        })
        .finally(() => { inFlight.delete(plan.cacheKey) })
      inFlight.set(plan.cacheKey, selecting)
    }
    result = await selecting
    rememberResult(plan, result)
  }
  return finishCandidates(plan, query, homeCountry, ratedCompanyKeys, seniorityLevels, result, started);
}
