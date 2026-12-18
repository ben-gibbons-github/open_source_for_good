import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { gunzipSync } from 'node:zlib';
import { FILLER_TOKENS } from '../searching/FillerTokens.js';
import { lowerWords, queryWords } from './searchText.js';
import { resumeHeadline } from './resumeHeadline.js';
import { normalizedResume, storeWords } from './resumeNormalize.js';
import type { SearchIndexStore } from './SearchIndexStore.js';

// Each job-title word's keyword pool (python/experiments/2026-10-06_resume_matching.ipynb, the owner's idea: "add a keyword
// pool for each job title so 'C++' matches against 'software engineer' and 'react' matches against 'frontend engineer'"):
// the description words that ads with that word in their title use far more than ads in general, weighted by
// log2(lift) x sqrt(share), counted by employer and without each source's template. A résumé holding much of a title
// word's pool fits jobs with that word in their title even where the ad doesn't repeat the résumé's words.

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
export const TITLE_POOLS_FILE = process.env.RESUME_TITLE_POOLS_FILE || path.resolve(moduleDir, '../../data/resume/title-keyword-pools.json.gz');
/** A résumé holding a pool's strongest 30 terms covers it fully. */
const STRONGEST = 30;

export interface TitlePool {
  /** [description term (the index's stemmed form), weight], strongest first. */
  terms: ReadonlyArray<readonly [string, number]>;
  /** The strongest STRONGEST weights' sum. */
  norm: number;
}

export interface TitlePools {
  /** Which title words the pools are keyed by: as written (the index's exact-title terms) or stemmed. */
  keys: 'exact' | 'stemmed';
  pools: Map<string, TitlePool>;
}

let loaded: TitlePools | null | undefined;

/** The pools, read once; null when the file isn't there (résumé matching then scores without them). */
export function titlePools(): TitlePools | null {
  if (loaded !== undefined) return loaded;
  if (!existsSync(TITLE_POOLS_FILE)) return (loaded = null);
  const raw = JSON.parse(gunzipSync(readFileSync(TITLE_POOLS_FILE)).toString('utf8')) as {
    keys: 'exact' | 'stemmed';
    pools: Record<string, Array<[string, number]>>;
  };
  const pools = new Map<string, TitlePool>();
  for (const [title, terms] of Object.entries(raw.pools)) {
    const norm = terms.map(([, weight]) => weight).sort((a, b) => b - a).slice(0, STRONGEST).reduce((sum, weight) => sum + weight, 0);
    pools.set(title, { terms, norm: norm || 1 });
  }
  return (loaded = { keys: raw.keys, pools });
}

/** How much of a pool a résumé holds, 0 to 1: the weight of its terms the résumé has, over the pool's norm (at least
 *  `normFloor`: the scorer's POOL_NORM_FLOOR, 2026-10-17). */
export function poolCoverage(pool: TitlePool, resumeForms: ReadonlySet<string>, normFloor = 0): number {
  let held = 0;
  for (const [term, weight] of pool.terms) if (resumeForms.has(term)) held += weight;
  return Math.min(1, held / Math.max(pool.norm, normFloor));
}

/** A pool this deep or deeper can pick a résumé's titles: a small pool is easy to hold and says little. */
const PICKING_POOL_TERMS = 40;
const wordRarities = new WeakMap<SearchIndexStore, { total: number; at: number; rarity: Map<string, number> }>();
// The yardstick's switches: the rarity before 2026-10-06 (python/experiments/2026-10-06_resume_rarity.ipynb), and how much
// rarity counts in picking a résumé's title words (its power; python/experiments/2026-10-06_resume_pick_rarity.ipynb).
const EXACT_RARITY = process.env.RESUME_EXACT_RARITY === '1';
// 0: rarity doesn't count in picking (with it, rare acronyms won: "lvn, pmhnp" for a nurse, "bus" for a truck driver).
const PICK_RARITY_POWER = Number(process.env.RESUME_PICK_RARITY_POWER ?? 0);

/**
 * How rare a title word is in the index, log((jobs + 1) / (jobs holding it + 1)): as rare as its commonest search form.
 * The vocabulary counts documents for search terms (stems) only, so a title word's own entry ("abuse", "stabilization")
 * counts none: read that way (until 2026-10-06), every word whose stem differs looked as rare as a word can be, and a word
 * that is its own stem ("social", "case") looked common, so a social worker's résumé picked "stabilization" and "abuse".
 */
export function wordRarity(store: SearchIndexStore, word: string): number {
  let cache = wordRarities.get(store);
  if (!cache || Date.now() - cache.at > 3_600_000) wordRarities.set(store, (cache = { total: store.jobsTotal(), at: Date.now(), rarity: new Map() }));
  let value = cache.rarity.get(word);
  if (value === undefined) {
    const forms = EXACT_RARITY ? [word] : queryWords(word, FILLER_TOKENS)[0]?.forms ?? [word];
    let docCount = 0;
    for (const form of forms) {
      const id = store.termId(form, false);
      docCount = Math.max(docCount, id === undefined ? 0 : store.termStats(id)?.docCount ?? 0);
    }
    value = Math.log((cache.total + 1) / (docCount + 1));
    if (cache.rarity.size >= 200_000) cache.rarity.clear();
    cache.rarity.set(word, value);
  }
  return value;
}

/**
 * The title words a résumé fits best, at most `max`, best first (python/experiments/2026-10-06_resume_candidates.ipynb):
 * among pools of 40+ terms, by the share of the pool the résumé holds, times the pool's depth (log of its terms). The
 * word's rarity counted too until 2026-10-06 (python/experiments/2026-10-06_resume_pick_rarity.ipynb: mean P@20 0.925 with
 * it read right, 0.946 without). A nurse's résumé gives "prn, nurse, rn, infusion"; a plumber's "plumber, plumbing, hvac,
 * installer".
 */
export function resumeTitleWords(store: SearchIndexStore, resumeForms: ReadonlySet<string>, max = 4, tieBreak?: (title: string) => number): string[] {
  const pools = titlePools();
  if (!pools || resumeForms.size === 0) return [];
  const ranked: Array<[string, number, number]> = [];
  for (const [title, pool] of pools.pools) {
    if (pool.terms.length < PICKING_POOL_TERMS) continue;
    const coverage = poolCoverage(pool, resumeForms);
    if (coverage > 0) ranked.push([title, coverage * Math.log(pool.terms.length) * (PICK_RARITY_POWER ? wordRarity(store, title) ** PICK_RARITY_POWER : 1), 0]);
  }
  if (PICK_TIEBREAK && tieBreak) for (const entry of ranked) entry[2] = tieBreak(entry[0]);
  return ranked.sort((a, b) => b[1] - a[1] || b[2] - a[2]).slice(0, max).map(([title]) => title);
}

// 2026-10-17 night (agent/resume-improver-log.md round 7): a long résumé holds the whole of many deep pools, every one at
// coverage 1, and pools are as deep as each other (their terms are capped), so they tied and the sort kept the pools'
// order: alphabetical ("12th, 9th, adults, american" for a labour and delivery nurse, "001, advisory, africa" for a
// sourcing manager). Ties now go to a title word in the headline, then to the title word the résumé says most often.
// Held, off by default (dev: concat +0.005 / +0.014, concat8 -0.025 / -0.053 p 0.006; agent/resume-improver-log.md
// round 7): RESUME_PICK_TIEBREAK=true turns it on for the yardsticks.
const PICK_TIEBREAK = String(process.env.RESUME_PICK_TIEBREAK ?? 'false').toLowerCase() !== 'false';

/** The pick's tie-break for a résumé: a title word's count in it, plus 1,000 when its headline holds the word. */
export function resumeTieBreak(text: string): (title: string) => number {
  if (!PICK_TIEBREAK) return () => 0;
  const pools = titlePools();
  const isJobWord = (word: string) => Boolean(pools && word && pools.pools.has(word));
  const head = new Set<string>();
  for (const word of queryWords(resumeHeadline(text, isJobWord), FILLER_TOKENS).slice(0, 12)) for (const form of word.forms) head.add(form);
  const counts = new Map<string, number>();
  const formsOf = new Map<string, string[]>();
  for (const token of lowerWords(text)) {
    let forms = formsOf.get(token);
    if (!forms) formsOf.set(token, (forms = queryWords(token, FILLER_TOKENS)[0]?.forms ?? []));
    for (const form of forms) counts.set(form, (counts.get(form) ?? 0) + 1);
  }
  return (title) => (counts.get(title) ?? 0) + (head.has(title) ? 1000 : 0);
}

// 2026-10-17 (python/experiments/2026-10-17_resume_improver.ipynb; agent/resume-improver-log.md): the title words above
// come from the pools the résumé holds most of, and for many occupations those are other fields' generic pools: an airline
// ramp agent's résumé picked "duty, passenger, day, wood", a massage therapist's "autism, aba, 1099, rbt", an optician's
// "day, schools, counter, century", and the candidates held 2, 5 and 11 jobs fitting them. The headline names the
// occupation ("Airline ramp agent with five years ..."): its words up to "with", "who", "of" or a comma, qualifiers
// ("senior", "licensed") and numbers out, last three kept, must all be in a job for it to fill the first quarter of a
// résumé search's candidates (SearchIndexQuery.findResumeCandidates). RESUME_PICK_PHRASE=false: none.
const PICK_PHRASE = String(process.env.RESUME_PICK_PHRASE ?? 'true').toLowerCase() !== 'false';
const PHRASE_STOP = /^(?:with|who|of|for|in|at|on|from|by|to|and|specializing|specialising|turning|helping|focused|aiming|seeking|looking|working|building|running|serving|since|over|across|having)$/i;
const QUALIFIERS = new Set(['senior', 'sr', 'junior', 'jr', 'lead', 'licensed', 'certified', 'experienced', 'registered', 'former', 'board', 'accomplished', 'seasoned', 'dedicated', 'motivated', 'professional', 'entry', 'level', 'year', 'third', 'second', 'first', 'fourth', 'final', 'new', 'aspiring', 'skilled', 'qualified', 'chartered', 'bilingual', 'remote', 'freelance', 'independent', 'self', 'employed', 'full', 'part', 'time', 'staff', 'ii', 'iii', 'iv']);

/** The headline's occupation phrase as written (qualifiers and numbers out), its last three words: the words a résumé
 *  search's first candidates must all hold. Empty when RESUME_PICK_PHRASE is off. */
export function headlinePhrase(store: SearchIndexStore, rawText: string): string[] {
  // The text tidied first (resumeNormalize.ts, 2026-10-17 night); the search's other readers share the result.
  const resumeText = normalizedResume(rawText, storeWords(store));
  if (!PICK_PHRASE || !resumeText.trim()) return [];
  const pools = titlePools();
  const isJobWord = (word: string) => Boolean(pools && word && (pools.pools.has(word)
    || (queryWords(word, FILLER_TOKENS)[0]?.forms ?? []).some((form) => pools.pools.has(form))));
  const phrase: string[] = [];
  for (const token of resumeHeadline(resumeText, isJobWord).split(/\s+/)) {
    if (!token || PHRASE_STOP.test(token) || /^[(\-–—|:]/.test(token)) break;
    phrase.push(token);
    if (/[,;:)]$/.test(token) || phrase.length >= 5) break;
  }
  // A rank before another word is a qualifier ("Principal Engineer"); alone it's the occupation ("Principal").
  const spoken = queryWords(phrase.join(' '), FILLER_TOKENS)
  return spoken.filter((word, at) => !QUALIFIERS.has(word.exact) && !(RANKS.has(word.exact) && at < spoken.length - 1) && !/\d/.test(word.exact)
    && !NUMBER_WORDS.has(word.exact) && word.forms.some((form) => store.termId(form, false) !== undefined))
    .slice(-3).map((word) => word.exact);
}
// Ranks that are a qualifier before another word (2026-10-19; resumeNormalize.withLevelSiblings).
const RANKS = new Set(['principal', 'distinguished']);
const NUMBER_WORDS = new Set(['one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve', 'years', 'year', 'months']);
