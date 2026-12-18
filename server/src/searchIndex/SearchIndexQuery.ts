import type Database from 'better-sqlite3';
import { FILLER_TOKENS } from '../searching/FillerTokens.js';
import { decodeHaystack, haystackOffsets } from './haystack.js';
import { REMOTE_BUCKET } from './jobDocument.js';
import { foldAccents, lowerWords, queryWords } from './searchText.js';
import { compactName, matchingCompanies, type CompanyNameMatch } from './companyNameMatch.js';
import { bucketRidRange, JOB_ROW_COLUMNS, levelRidRange, ridBucketId, ridScoreRank, type IndexedJobRow, type SearchIndexStore } from './SearchIndexStore.js';
import { getHiddenComponents } from '../scraping/core/SourceCompliance.js';

// Candidate search over the index. Candidates come in this order until the limit is reached:
//   1. the user's country + remote jobs with no country, stepping down by how many query words match
//      (all words, then at least N-1, ..., then any word), best AI score first within each step;
//   2. every other bucket, the same way.
// Each candidate carries how many query words it matches overall, in its title, and exactly (unstemmed)
// in its title; final ranking orders by exact title matches, title matches, total matches, then the
// usual scores.
//
// Names written as one word are found by their parts: when a 2-4 word query run together ("zero homes"
// -> "zerohomes") is itself an indexed word, a job containing it matches every query word. And a search
// that finds nothing at all is tried once more with its spaces removed, then with its run-together words
// split into words the index knows ("koboldmetals" -> "kobold metals").
//
// Company names match however they're spaced (companyNameMatch.ts): "code org", "codeorg" and "code.org"
// all find both "Code.org" and "codeorg". Their jobs are taken first and rank like exact title matches.

/** How many candidates a search considers. */
export const SEARCH_CANDIDATE_LIMIT = 50_000;
// Queries longer than this keep their rarest words (the most selective); combinations grow fast.
const MAX_QUERY_WORDS = 6;
// Each full-text query pays a fixed cost (~8 ms) however few rows a bucket has, while walking every
// match costs ~0.3 µs a row: past a few buckets, one walk over all matches beats a query per bucket.
const PER_BUCKET_QUERY_MAX_BUCKETS = 3;
// A one-word query in at least this many jobs is a common word: it matches company names exactly, not by
// their first word ("health" shouldn't lift every Health... company; "kobold" should lift KoBold Metals).
const COMMON_WORD_DOCS = 1_000;
// Jobs taken per search from companies named like the query.
const COMPANY_JOBS_LIMIT = 5_000;
// Small words a run-together name can contain ("bankofamerica") that the index leaves out.
const SPLIT_CONNECTORS = new Set(['of', 'and', 'the', 'for', 'de', 'la', 'le', 'du', 'des', 'et', 'und', 'van', 'von']);

export interface SearchCandidate {
  row: IndexedJobRow;
  /** The row's decoded haystack. */
  record: Uint32Array;
  componentName: string;
  matchedTerms: number;
  matchedTitleTerms: number;
  matchedExactTitleTerms: number;
}

export interface CandidateSearchStage {
  stage: string;
  found: number;
  ms: number;
}

export interface CandidateSearchResult {
  /** Query words (each as its group of index forms) that the search used. */
  words: string[][];
  candidates: SearchCandidate[];
  stages: CandidateSearchStage[];
}

// The share of a résumé search's candidates that jobs holding all of its headline's occupation words may fill first
// (titlePools.headlinePhrase, 2026-10-17).
const PHRASE_SHARE = Number(process.env.RESUME_PICK_PHRASE_SHARE ?? 0.25);

function ftsGroup(forms: readonly string[]): string {
  return `(${forms.map((form) => `"${form}"`).join(' OR ')})`;
}

/** FTS expression for "at least `required` of these words". */
function atLeastExpression(words: readonly string[][], required: number): string {
  if (required >= words.length) return words.map(ftsGroup).join(' AND ');
  if (required <= 1) return words.map(ftsGroup).join(' OR ');
  const combos: string[] = [];
  const pick = (start: number, chosen: string[][]) => {
    if (chosen.length === required) {
      combos.push(`(${chosen.map(ftsGroup).join(' AND ')})`);
      return;
    }
    for (let index = start; index < words.length; index += 1) pick(index + 1, [...chosen, words[index]]);
  };
  pick(0, []);
  return combos.join(' OR ');
}

/** The query's words run together, lower-cased and accent-folded ("Zero Homes" -> "zerohomes"), or ''. */
export function joinedQueryWords(query: string): string {
  const parts = lowerWords(query);
  if (parts.length < 2 || parts.length > 4) return '';
  const joined = foldAccents(parts.join(''));
  return /^[a-z0-9]{4,40}$/.test(joined) ? joined : '';
}

interface JoinedWord {
  /** Its index forms ("zerohomes", and stems such as "zerohom") and their vocab ids. */
  forms: string[];
  ids: number[];
  /** How many words it stands for: every word typed, fillers included ("zero homes" -> 2). */
  credit: number;
}

interface ResolvedWord {
  /** Vocab ids of the word's index forms. */
  ids: number[];
  /** Vocab id of its exact (unstemmed) form, when any job has it. */
  exactId: number | undefined;
}

function countMatches(record: Uint32Array, words: readonly ResolvedWord[], joined: JoinedWord | null = null): { matchedTerms: number; matchedTitleTerms: number; matchedExactTitleTerms: number } {
  const { searchCount, title: titleOffset, exactTitle } = haystackOffsets(record);
  const titleCount = record[titleOffset];
  const exactCount = record[exactTitle];
  const contains = (start: number, count: number, id: number): boolean => {
    let low = start;
    let high = start + count - 1;
    while (low <= high) {
      const middle = (low + high) >> 1;
      if (record[middle] === id) return true;
      if (record[middle] < id) low = middle + 1;
      else high = middle - 1;
    }
    return false;
  };
  let matchedTerms = 0;
  let matchedTitleTerms = 0;
  let matchedExactTitleTerms = 0;
  for (const word of words) {
    if (word.ids.some((id) => contains(1, searchCount, id))) matchedTerms += 1;
    if (word.ids.some((id) => contains(titleOffset + 2, titleCount, id))) matchedTitleTerms += 1;
    if (word.exactId !== undefined && contains(exactTitle + 1, exactCount, word.exactId)) matchedExactTitleTerms += 1;
  }
  // The query run together counts as all of its words.
  if (joined) {
    const all = Math.max(words.length, joined.credit);
    if (joined.ids.some((id) => contains(1, searchCount, id))) matchedTerms = Math.max(matchedTerms, all);
    if (joined.ids.some((id) => contains(titleOffset + 2, titleCount, id))) matchedTitleTerms = Math.max(matchedTitleTerms, all);
    if (joined.ids.some((id) => contains(exactTitle + 1, exactCount, id))) matchedExactTitleTerms = Math.max(matchedExactTitleTerms, all);
  }
  return { matchedTerms, matchedTitleTerms, matchedExactTitleTerms };
}

/**
 * 2026-11-05 (server health): a cold search reads ~57,000 scattered rows one after the other, 4-10 s of disk waits (the same rows
 * warm: 0.5 s). The candidate worker sets this to a function that has helper threads read the rows at the same time first (measured
 * 2.5x faster cold with 4 threads); the load below then finds its pages cached. Nothing else sets it; without it the load is as before.
 */
export const candidatePrefetch: { run: ((rids: readonly number[]) => void) | null } = { run: null };

export class SearchIndexQuery {
  private readonly matchInRange: Database.Statement;
  private readonly matchAll: Database.Statement;
  private readonly topInRange: Database.Statement;
  private readonly bucketSizesQuery: Database.Statement;
  private readonly loadCandidates: Database.Statement;
  private readonly docCount: Database.Statement;
  private readonly employerJobs: Database.Statement;
  private readonly companyJobRids: Database.Statement;
  // The same with the seniority filter (jobs.seniority among the levels asked for, a JSON list of codes).
  private readonly matchInRangeAt: Database.Statement;
  private readonly matchAllAt: Database.Statement;
  private readonly topInRangeOfLevel: Database.Statement;
  private readonly companyJobRidsAt: Database.Statement;
  private readonly levelsOfBuckets: Database.Statement;
  private bucketSizes: { atMs: number; sizes: Map<number, number> } | null = null;

  private loadRows(order: readonly number[]): IndexedJobRow[] {
    if (candidatePrefetch.run && order.length >= 5_000) {
      try { candidatePrefetch.run(order) } catch { /* the load below works without it */ }
    }
    return this.loadCandidates.all(JSON.stringify(order)) as IndexedJobRow[];
  }

  constructor(private readonly store: SearchIndexStore) {
    const db = store.db;
    this.matchInRange = db.prepare('SELECT rowid FROM jobs_fts WHERE jobs_fts MATCH ? AND rowid >= ? AND rowid < ? ORDER BY rowid LIMIT ?').pluck();
    this.matchAll = db.prepare('SELECT rowid FROM jobs_fts WHERE jobs_fts MATCH ? ORDER BY rowid').pluck();
    this.topInRange = db.prepare('SELECT rid FROM jobs WHERE rid >= ? AND rid < ? AND dup = 0 ORDER BY rid LIMIT ?').pluck();
    // Jobs ever placed per bucket (moves count twice): only used to order buckets, so close is enough.
    this.bucketSizesQuery = db.prepare('SELECT bucket_id AS id, sum(used) AS size FROM level_seq GROUP BY bucket_id');
    this.loadCandidates = db.prepare(`SELECT ${JOB_ROW_COLUMNS} FROM jobs WHERE rid IN (SELECT value FROM json_each(?)) AND dup = 0`);
    this.docCount = db.prepare('SELECT doc_count FROM vocab WHERE term = ?').pluck();
    this.employerJobs = db.prepare(`SELECT ${JOB_ROW_COLUMNS} FROM jobs WHERE employer_key IN (SELECT value FROM json_each(?)) AND dup = 0`);
    this.companyJobRids = db.prepare('SELECT rid FROM jobs WHERE employer_key IN (SELECT value FROM json_each(?)) AND dup = 0 ORDER BY rid LIMIT ?').pluck();
    const atLevels = 'jobs.seniority IN (SELECT value FROM json_each(?))';
    this.matchInRangeAt = db.prepare(`SELECT jobs_fts.rowid FROM jobs_fts JOIN jobs ON jobs.rid = jobs_fts.rowid
      WHERE jobs_fts MATCH ? AND jobs_fts.rowid >= ? AND jobs_fts.rowid < ? AND ${atLevels} ORDER BY jobs_fts.rowid LIMIT ?`).pluck();
    this.matchAllAt = db.prepare(`SELECT jobs_fts.rowid FROM jobs_fts JOIN jobs ON jobs.rid = jobs_fts.rowid
      WHERE jobs_fts MATCH ? AND ${atLevels} ORDER BY jobs_fts.rowid`).pluck();
    // One seniority level: stating `seniority > 0` lets SQLite use the partial index jobs_by_seniority (seniority, rid), where
    // `seniority IN (...)` scanned the whole bucket (2026-10-06: an entry-level search with no words took 45 s or more).
    this.topInRangeOfLevel = db.prepare('SELECT rid FROM jobs WHERE seniority = ? AND seniority > 0 AND rid >= ? AND rid < ? AND dup = 0 ORDER BY rid').pluck();
    this.companyJobRidsAt = db.prepare(`SELECT rid FROM jobs WHERE employer_key IN (SELECT value FROM json_each(?)) AND dup = 0 AND ${atLevels}
      ORDER BY rid LIMIT ?`).pluck();
    this.levelsOfBuckets = db.prepare('SELECT bucket_id AS bucketId, level FROM level_seq WHERE used > 0 AND bucket_id IN (SELECT value FROM json_each(?))');
  }

  /** Companies named like the query, by employer key: by first words only when the query isn't a common word. */
  companyMatches(query: string): Map<string, CompanyNameMatch> {
    const compact = compactName(query);
    if (compact.length < 3) return new Map();
    const common = lowerWords(query).length === 1 && this.wordCount(compact) >= COMMON_WORD_DOCS;
    return new Map(matchingCompanies(this.store.db, query, { prefix: !common }).map((company) => [company.key, company.match]));
  }

  /** Query words that exist in the index: their forms (for FTS) and vocab ids (for counting matches). */
  private resolveWords(query: string): { words: string[][]; resolved: ResolvedWord[]; joined: JoinedWord | null } {
    const known = queryWords(query, FILLER_TOKENS)
      .map((word) => ({ exact: word.exact, forms: word.forms.filter((form) => this.store.termId(form, false) !== undefined) }))
      .filter((word) => word.forms.length > 0);
    let kept = known;
    if (known.length > MAX_QUERY_WORDS) {
      const frequency = (forms: string[]) => forms.reduce((sum, form) => sum + Number(this.docCount.get(form) ?? 0), 0);
      const rarest = new Set([...known].sort((a, b) => frequency(a.forms) - frequency(b.forms)).slice(0, MAX_QUERY_WORDS));
      kept = known.filter((word) => rarest.has(word));
    }
    const joinedForm = joinedQueryWords(query);
    const joinedForms = joinedForm && !kept.some((word) => word.forms.includes(joinedForm))
      ? (queryWords(joinedForm, new Set())[0]?.forms ?? []).filter((form) => this.store.termId(form, false) !== undefined)
      : [];
    return {
      words: kept.map((word) => word.forms),
      resolved: kept.map((word) => ({
        ids: word.forms.map((form) => this.store.termId(form, false)!),
        exactId: this.store.termId(word.exact, false),
      })),
      joined: joinedForms.length === 0 ? null : {
        forms: joinedForms,
        ids: joinedForms.map((form) => this.store.termId(form, false)!),
        credit: lowerWords(query).length,
      },
    };
  }

  /** How many jobs contain the word (in any of its forms); 0 when the index doesn't know it. */
  private wordCount(word: string): number {
    let count = 0;
    for (const form of queryWords(word, new Set())[0]?.forms ?? []) count = Math.max(count, Number(this.docCount.get(form) ?? 0));
    return count;
  }

  /**
   * A word the index doesn't know, split into 2 (else 3) words it does, preferring the split whose rarest
   * part is most common; connectors ("of", "and") may sit between. Null when no split works.
   */
  private splitWord(word: string, maxParts: number): { parts: string[]; score: number } | null {
    const found: { best: { parts: string[]; score: number } | null } = { best: null };
    const consider = (parts: string[], counts: number[]) => {
      const known = counts.filter((count) => count >= 0);
      if (known.length === 0) return;
      const score = Math.min(...known);
      if (!found.best || score > found.best.score) found.best = { parts, score };
    };
    const countOf = (part: string) => (SPLIT_CONNECTORS.has(part) ? -1 : this.wordCount(part));
    for (let at = 2; at <= word.length - 2; at += 1) {
      const leftCount = countOf(word.slice(0, at));
      const rightCount = countOf(word.slice(at));
      if (leftCount !== 0 && rightCount !== 0) consider([word.slice(0, at), word.slice(at)], [leftCount, rightCount]);
    }
    if (found.best || maxParts < 3) return found.best;
    for (let at = 2; at <= word.length - 4; at += 1) {
      const leftCount = countOf(word.slice(0, at));
      if (leftCount === 0) continue;
      const rest = this.splitWord(word.slice(at), 2);
      if (rest) consider([word.slice(0, at), ...rest.parts], [leftCount, rest.score]);
    }
    return found.best;
  }

  /** The query with its unknown run-together words split ("koboldmetals" -> "kobold metals"), or ''. */
  splitRunTogether(query: string): string {
    let changed = false;
    const words = lowerWords(query).map((word) => {
      const folded = foldAccents(word);
      if (folded.length < 5 || folded.length > 40 || !/^[a-z0-9]+$/.test(folded) || this.wordCount(folded) > 0) return word;
      const split = this.splitWord(folded, 3);
      if (!split) return word;
      changed = true;
      return split.parts.join(' ');
    });
    return changed ? words.join(' ') : '';
  }

  /** Buckets in search order: the user's country and country-less remote, then the rest by size. */
  private bucketOrder(homeCountry: string | null): { home: number[]; elsewhere: number[] } {
    const now = Date.now();
    if (!this.bucketSizes || now - this.bucketSizes.atMs > 10 * 60_000) {
      const sizes = new Map<number, number>();
      for (const { id, size } of this.bucketSizesQuery.all() as Array<{ id: number; size: number }>) sizes.set(id, Number(size));
      this.bucketSizes = { atMs: now, sizes };
    }
    const home = [homeCountry ? this.store.bucketIdOf(homeCountry) : undefined, this.store.bucketIdOf(REMOTE_BUCKET)]
      .filter((id): id is number => id !== undefined);
    const elsewhere = [...this.bucketSizes.sizes]
      .filter(([id, size]) => size > 0 && !home.includes(id))
      .sort((a, b) => b[1] - a[1])
      .map(([id]) => id);
    return { home, elsewhere };
  }

  /** Best-scored rids from several buckets (merged by score level), skipping ones already taken. */
  private collect(expression: string | null, bucketIds: readonly number[], limit: number, taken: ReadonlySet<number>,
    levels: readonly number[] = []): number[] {
    if (expression === null) return this.collectTop(bucketIds, limit, taken, levels);
    if (bucketIds.length > PER_BUCKET_QUERY_MAX_BUCKETS) {
      return this.collectFromAllMatches(expression, bucketIds, limit, taken, levels);
    }
    const found: number[] = [];
    const at = levels.length > 0 ? JSON.stringify(levels) : null;
    for (const bucketId of bucketIds) {
      const [low, high] = bucketRidRange(bucketId);
      const rids = (at ? this.matchInRangeAt.all(expression, low, high, at, limit + taken.size)
        : this.matchInRange.all(expression, low, high, limit + taken.size)) as number[];
      for (const rid of rids) if (!taken.has(rid)) found.push(rid);
    }
    found.sort((a, b) => ridScoreRank(a) - ridScoreRank(b) || a - b);
    return found.slice(0, limit);
  }

  /**
   * The best-scored rids of several buckets with no words to match: score level by score level (best first), each level's
   * buckets in rid order, stopping once `limit` are found. The same rids, in the same order, as reading `limit` from every
   * bucket and merging by score level (2026-10-06: that read up to 60,000 rows from each of 160 buckets, and a search with
   * no words and no country took 2 to 20 s to pick its candidates).
   */
  private collectTop(bucketIds: readonly number[], limit: number, taken: ReadonlySet<number>, levels: readonly number[] = []): number[] {
    const found: number[] = [];
    if (limit <= 0 || bucketIds.length === 0) return found;
    const ranges = (this.levelsOfBuckets.all(JSON.stringify(bucketIds)) as Array<{ bucketId: number; level: number }>)
      .map(({ bucketId, level }) => levelRidRange(bucketId, level))
      .sort((a, b) => ridScoreRank(a[0]) - ridScoreRank(b[0]) || a[0] - b[0]);
    // The first `need` rids of a range not taken yet, from one iterator (rids ascend).
    const firstOf = (rids: IterableIterator<number>, need: number) => {
      const out: number[] = [];
      for (const rid of rids) {
        if (taken.has(rid)) continue;
        out.push(rid);
        if (out.length >= need) break;
      }
      return out;
    };
    for (const [low, high] of ranges) {
      const need = limit - found.length;
      // Seniority levels: each level's first `need`, merged by rid.
      const rids = levels.length === 0 ? firstOf(this.topInRange.iterate(low, high, -1) as IterableIterator<number>, need)
        : levels.flatMap((level) => firstOf(this.topInRangeOfLevel.iterate(level, low, high) as IterableIterator<number>, need))
          .sort((a, b) => a - b).slice(0, need);
      for (const rid of rids) found.push(rid);
      if (found.length >= limit) break;
    }
    return found;
  }

  /** Same result as collect, from one walk over every match (rids ascend: bucket by bucket, best first). */
  private collectFromAllMatches(expression: string, bucketIds: readonly number[], limit: number, taken: ReadonlySet<number>,
    levels: readonly number[] = []): number[] {
    const wanted = new Set(bucketIds);
    const perBucket = new Map<number, number>();
    const found: number[] = [];
    const matches = levels.length > 0 ? this.matchAllAt.iterate(expression, JSON.stringify(levels)) : this.matchAll.iterate(expression);
    for (const rid of matches as IterableIterator<number>) {
      const bucketId = ridBucketId(rid);
      if (!wanted.has(bucketId) || taken.has(rid)) continue;
      const count = perBucket.get(bucketId) ?? 0;
      if (count >= limit) continue;
      perBucket.set(bucketId, count + 1);
      found.push(rid);
    }
    found.sort((a, b) => ridScoreRank(a) - ridScoreRank(b) || a - b);
    return found.slice(0, limit);
  }

  private toCandidates(
    rows: IndexedJobRow[],
    order: readonly number[],
    words: readonly ResolvedWord[],
    joined: JoinedWord | null = null,
    companies: { keys: ReadonlyMap<string, CompanyNameMatch>; credit: number } | null = null,
  ): SearchCandidate[] {
    const byRid = new Map(rows.map((row) => [row.rid, row]));
    // Sources whose display conditions aren't met yet (SourceCompliance.getHiddenComponents) stay out.
    const hidden = getHiddenComponents();
    const candidates: SearchCandidate[] = [];
    for (const rid of order) {
      const row = byRid.get(rid);
      if (!row) continue;
      if (hidden.size > 0 && hidden.has(this.store.componentNameOf(row.component_id) ?? '')) continue;
      const record = decodeHaystack(row.haystack);
      const matches = words.length > 0 || joined
        ? countMatches(record, words, joined)
        : { matchedTerms: 0, matchedTitleTerms: 0, matchedExactTitleTerms: 0 };
      // A job at a company named like the query matches every word, as if its title were the query.
      if (companies?.keys.has(row.employer_key)) {
        matches.matchedTerms = Math.max(matches.matchedTerms, companies.credit);
        matches.matchedTitleTerms = Math.max(matches.matchedTitleTerms, companies.credit);
        matches.matchedExactTitleTerms = Math.max(matches.matchedExactTitleTerms, companies.credit);
      }
      candidates.push({ row, record, componentName: this.store.componentNameOf(row.component_id) ?? '', ...matches });
    }
    return candidates;
  }

  /**
   * The rows (one company's jobs) that match every word of the query, as the main search reads words (stems, accents;
   * filler words left out; the words run together count as all of them). A word no job has matches nothing.
   */
  rowsMatchingEveryWord(query: string, rows: IndexedJobRow[]): IndexedJobRow[] {
    const typed = queryWords(query, FILLER_TOKENS).length;
    if (typed === 0) return rows;
    const { words, resolved, joined } = this.resolveWords(query);
    const needed = Math.min(typed, MAX_QUERY_WORDS);
    if (words.length < needed && !joined) return [];
    return this.toCandidates(rows, rows.map((row) => row.rid), resolved, joined)
      .filter((candidate) => candidate.matchedTerms >= needed)
      .map((candidate) => candidate.row);
  }

  /** Candidates for known rows (a company's jobs, a linked job), with their match counts for the query. */
  candidatesForRows(query: string, rows: IndexedJobRow[]): SearchCandidate[] {
    const { resolved, joined } = this.resolveWords(query);
    return this.toCandidates(rows, rows.map((row) => row.rid), resolved, joined);
  }

  /**
   * Candidates for a search with a résumé and no words (2026-10-06, python/experiments/2026-10-06_resume_candidates.ipynb):
   * up to half the limit from jobs holding any of `titleWords` (the title words whose keyword pools the résumé holds most
   * of: titlePools.resumeTitleWords), in the home country first, then the top jobs as a search with no words has them.
   * Without it, a résumé-only search ranked only the top jobs, and an occupation they hold few of (a plumber's, a bus
   * driver's) had little to find. `phrase` (2026-10-17, titlePools.headlinePhrase): the headline's occupation words; jobs
   * holding all of them come first, up to a quarter of the limit.
   */
  findResumeCandidates(titleWords: readonly string[], homeCountry: string | null, limit = SEARCH_CANDIDATE_LIMIT,
    levels: readonly number[] = [], phrase: readonly string[] = []): CandidateSearchResult {
    const formsOf = (word: string) => (queryWords(word, FILLER_TOKENS)[0]?.forms ?? []).filter((form) => this.store.termId(form, false) !== undefined)
    const groups = titleWords.map(formsOf).filter((forms) => forms.length > 0);
    const phraseGroups = phrase.map(formsOf).filter((forms) => forms.length > 0);
    const allPhrase = phraseGroups.length > 0 ? phraseGroups.map(ftsGroup).join(' AND ') : null;
    const { home, elsewhere } = this.bucketOrder(homeCountry);
    const order: number[] = [];
    const taken = new Set<number>();
    const stages: CandidateSearchStage[] = [];
    const run = (stage: string, expression: string | null, bucketIds: readonly number[], upTo: number) => {
      if (order.length >= upTo || bucketIds.length === 0) return;
      const started = performance.now();
      const rids = this.collect(expression, bucketIds, upTo - order.length, taken, levels);
      for (const rid of rids) {
        taken.add(rid);
        order.push(rid);
      }
      stages.push({ stage, found: rids.length, ms: Number((performance.now() - started).toFixed(1)) });
    };
    const anyTitle = groups.length > 0 ? groups.map(ftsGroup).join(' OR ') : null;
    for (const [scope, bucketIds] of [['home', home], ['elsewhere', elsewhere]] as const) {
      if (allPhrase) run(`${scope}: résumé's headline`, allPhrase, bucketIds, Math.max(order.length, Math.floor(limit * PHRASE_SHARE)));
      if (anyTitle) run(`${scope}: résumé's titles`, anyTitle, bucketIds, Math.max(order.length, Math.floor(limit / 2)));
      run(`${scope}: top jobs`, null, bucketIds, limit);
    }
    const rows = order.length > 0 ? this.loadRows(order) : [];
    return { words: groups, candidates: this.toCandidates(rows, order, []), stages };
  }

  /**
   * `levels`: the seniority filter (seniority.ts codes; [] for any level). Only jobs at those levels are candidates: the
   * index answers it (jobs.seniority), so a search for entry-level jobs still fills its candidate set.
   */
  findCandidates(query: string, homeCountry: string | null, limit = SEARCH_CANDIDATE_LIMIT, retried = false,
    levels: readonly number[] = []): CandidateSearchResult {
    const { words, resolved, joined } = this.resolveWords(query);
    const { home, elsewhere } = this.bucketOrder(homeCountry);
    const order: number[] = [];
    const taken = new Set<number>();
    const stages: CandidateSearchStage[] = [];
    const run = (stage: string, expression: string | null, bucketIds: readonly number[]) => {
      if (order.length >= limit || bucketIds.length === 0) return;
      const started = performance.now();
      const rids = this.collect(expression, bucketIds, limit - order.length, taken, levels);
      for (const rid of rids) {
        taken.add(rid);
        order.push(rid);
      }
      stages.push({ stage, found: rids.length, ms: Number((performance.now() - started).toFixed(1)) });
    };

    const hasText = query.trim().length > 0;
    const companyKeys = hasText ? this.companyMatches(query) : new Map<string, CompanyNameMatch>();
    const companies = { keys: companyKeys, credit: Math.max(words.length, lowerWords(query).length, 1) };
    // Nothing found at all: once more with the spaces taken out ("zero homes" -> "zerohomes"), then with
    // run-together words split ("koboldmetals" -> "kobold metals").
    const retryCompact = (): CandidateSearchResult | null => {
      if (retried) return null;
      const compact = query.replace(/\s+/g, '');
      if (compact !== query.trim()) {
        const result = this.findCandidates(compact, homeCountry, limit, true, levels);
        if (result.candidates.length > 0) return result;
      }
      const split = this.splitRunTogether(query);
      return split ? this.findCandidates(split, homeCountry, limit, true, levels) : null;
    };
    if (hasText && words.length === 0 && !joined && companyKeys.size === 0) return retryCompact() ?? { words, candidates: [], stages };
    // Jobs of companies named like the query, however it's spaced, before any word match.
    if (companyKeys.size > 0) {
      const started = performance.now();
      const keys = JSON.stringify([...companyKeys.keys()]);
      const cap = Math.min(limit, COMPANY_JOBS_LIMIT);
      const rids = (levels.length > 0 ? this.companyJobRidsAt.all(keys, JSON.stringify(levels), cap) : this.companyJobRids.all(keys, cap)) as number[];
      for (const rid of rids) {
        taken.add(rid);
        order.push(rid);
      }
      stages.push({ stage: `company name (${companyKeys.size})`, found: rids.length, ms: Number((performance.now() - started).toFixed(1)) });
    }
    for (const [scope, bucketIds] of [['home', home], ['elsewhere', elsewhere]] as const) {
      if (!hasText) {
        run(`${scope}: top jobs`, null, bucketIds);
        continue;
      }
      if (words.length === 0 && joined) {
        run(`${scope}: joined words`, ftsGroup(joined.forms), bucketIds);
        continue;
      }
      if (words.length === 0) continue;
      for (let required = words.length; required >= 1; required -= 1) {
        const expression = atLeastExpression(words, required);
        run(`${scope}: ${required}/${words.length} words`, required === words.length && joined ? `(${expression}) OR ${ftsGroup(joined.forms)}` : expression, bucketIds);
      }
    }

    if (hasText && order.length === 0) {
      const retried = retryCompact();
      if (retried) return retried;
    }
    const rows = order.length > 0 ? this.loadRows(order) : [];
    return { words, candidates: this.toCandidates(rows, order, resolved, joined, companies), stages };
  }

  /** Jobs of specific employers (e.g. ones the user rated) that match the query, any number of words. */
  findEmployerCandidates(query: string, employerKeys: readonly string[], levels: readonly number[] = []): SearchCandidate[] {
    if (employerKeys.length === 0) return [];
    const { words, resolved, joined } = this.resolveWords(query);
    const hasText = query.trim().length > 0;
    if (hasText && words.length === 0 && !joined) return [];
    const wanted = new Set(levels);
    const rows = (this.employerJobs.all(JSON.stringify(employerKeys)) as IndexedJobRow[])
      .filter((row) => wanted.size === 0 || wanted.has(row.seniority));
    return this.toCandidates(rows, rows.map((row) => row.rid), resolved, joined)
      .filter((candidate) => !hasText || candidate.matchedTerms > 0);
  }
}
