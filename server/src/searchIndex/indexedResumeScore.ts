import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { FILLER_TOKENS } from '../searching/FillerTokens.js';
import {
  DEFAULT_FIELD_WEIGHT,
  JOB_NAME_WEIGHT,
  capTargetField,
  findSegmentToken,
  jobSegmentOffset,
  segmentCount,
  segmentDocLength,
  segmentFrequency,
  segmentTokenId,
  titleSegmentOffset,
} from '../searching/JobTokenRecord.js';
import { getEmployerSummaryLengths } from '../scraping/core/EmployerNameAlias.js';
import scrapedEmployerCache from '../scraping/core/ScrapedEmployerCache.js';
import { haystackOffsets } from './haystack.js';
import { getIndexedJobInfo } from './indexedJobInfo.js';
import { documentTerms, lowerWords, queryWords } from './searchText.js';
import { levelSiblings } from './resumeNormalize.js';
import type { SearchIndexStore } from './SearchIndexStore.js';
import { headlinePhrase, poolCoverage, titlePools, wordRarity, type TitlePools } from './titlePools.js';
import { resumeHeadline } from './resumeHeadline.js';
import { normalizedResume, storeWords } from './resumeNormalize.js';

// Resume matching for light jobs (SEARCH_BACKEND=index): the same scoring as SearchResumeMatch.ts,
// but over the job's index haystack. A resume word counts as present when any of its forms (its
// stem in each language, or the word itself) is among the job's terms, like search query words.

const RESUME_MATCH_BM25_ENABLED = String(process.env.RESUME_MATCH_BM25_ENABLED ?? '').toLowerCase() === 'true';
// 2026-10-06 (python/experiments/2026-10-06_resume_matching.ipynb): rarer words count more, the job title leads, and the
// title words' keyword pools (titlePools.ts) let a résumé fit a title its ad doesn't spell out. 'overlap' is the
// matcher before it; RESUME_MATCH_BM25_ENABLED=true still picks BM25.
const RESUME_MATCH_MODE = String(process.env.RESUME_MATCH_MODE ?? 'pools').toLowerCase();
/** The pooled score's parts: how much of the title's rarity the résumé holds, its rarity-weighted hits, the pools. */
const POOLED_MIX = { cover: 0.25, hits: 0.15, pool: 0.6 };
/** Rarity-weighted hits at which the hits part is half full. */
const HIT_HALF = 40;
/** A résumé word found in the title counts this many times its rarity. */
const TITLE_HIT_WEIGHT = 3;
const TERM_INFO_CACHE_LIMIT = 300_000;
const BM25_K1 = 1.2;
const BM25_B = 0.75;
const BM25_AVG_DOC_LENGTH = 400;
const EMPLOYER_TERMS_CACHE_LIMIT = 100_000;

interface ResumeWord {
  forms: string[];
  /** Vocabulary ids of the forms that exist in the index. */
  ids: number[];
  /** Its rarity: log of jobs over jobs holding its commonest form. */
  idf: number;
}

interface ResumeContext {
  store: SearchIndexStore;
  text: string;
  words: ResumeWord[];
  allIds: Set<number>;
  /** Every form of every word (what a title pool's terms are matched against). */
  forms: Set<string>;
  /** Each pooled title word's coverage by this résumé, worked out once per résumé. */
  coverage: Map<number, number>;
  /** The vocabulary ids of the résumé's headline (resumeHeadline.ts: its first sentence past the name, contact lines and
   *  headings), at most HEADLINE_WORDS words (its own occupation). */
  headIds: Set<number>;
  /** The length calibration (LENGTH_REF): the pools part's multiplier and the hits part's half point for this résumé. */
  poolScale: number;
  hitHalf: number;
  /** Whether the résumé, and its headline, say "IT" (a title word the index drops as a stopword). */
  it: boolean;
  headIt: boolean;
  /** The index ids of "cplusplus", "csharp" and "dotnet", with their rarity (unindexedTitle). */
  symbols: Array<{ pattern: RegExp; id: number; idf: number }>;
  /** The vocabulary ids of the headline phrase's head word (its last: "principal", "driver"), [] when none. */
  headNoun: number[];
}

// 2026-10-17 (the same notebook): "IT" is a stopword, and jobs indexed before C++, C# and .NET were spelled out
// (searchText.spellSymbolNames) hold none of them in their title, so "IT Systems Engineer", "IT Technician" and "C#
// Developer" looked fully held by an MBSE systems engineer's, a nail technician's or a Magento developer's headline (221
// of half A's top-20 places). Those words now count in the title's rarity, held when the résumé holds them ("IT" or
// "information technology"). Half A: P@20 by the résumé score +0.015, technical +0.029. RESUME_UNINDEXED_TITLE=false: off.
const UNINDEXED_TITLE = String(process.env.RESUME_UNINDEXED_TITLE ?? 'true').toLowerCase() !== 'false';
const UNINDEXED_HINT = /IT|\+|#|\.[Nn][Ee][Tt]/;
const IT_WORD = /\bIT\b|information technology/i;
const IT_TITLE = /\bIT\b/;
const IT_RARITY = Number(process.env.RESUME_IT_RARITY ?? 3);
const SYMBOL_WORDS: Array<[RegExp, string]> = [[/c\+\+/i, 'cplusplus'], [/c#/i, 'csharp'], [/\.net\b/i, 'dotnet']];
const unindexed = { rarity: 0, held: 0, head: 0 };

// 2026-10-17, round 2 (python/experiments/2026-10-17_resume_improver_r2.ipynb; agent/resume-improver-log.md): a bare
// one-word title ("Driver", "Engineer") was fully held by any driver's or engineer's résumé and topped a truck driver's
// and a performance engineer's lists; and "Elementary School Teacher" topped an elementary school principal's (the
// headline holds two of its three words). Now a title's rarity counts at least TITLE_RARITY_FLOOR in its cover (a
// specific two-word title's), and the cover is HEAD_NOUN_MISS times as much when the title lacks the last word of the
// headline's occupation phrase (titlePools.headlinePhrase: "principal", "driver"). Half A: P@20 by the résumé score
// 0.858 -> 0.905, in the total 0.744 -> 0.786 (floors 4-16 and misses 0.5-0.85 tried); half B 0.851 -> 0.895 and
// 0.709 -> 0.742; v4 0.711 -> 0.751 and 0.575 -> 0.604. RESUME_TITLE_RARITY_FLOOR=0 and RESUME_HEAD_NOUN_MISS=1: off.
const TITLE_RARITY_FLOOR = Number(process.env.RESUME_TITLE_RARITY_FLOOR ?? 8);
const HEAD_NOUN_MISS = Number(process.env.RESUME_HEAD_NOUN_MISS ?? 0.7);
// 2026-10-17, round 3 (agent/resume-improver-log.md): a pool's coverage is over at least POOL_NORM_FLOOR of weight, so a
// one-term pool isn't held in full by any résumé with its word: "postpartum"'s pool is just "care" (0.56), and a data
// entry clerk who handles data "carefully" scored "Postpartum Doula (California)" 0.86, its whole top 20. 5 is about the
// 5th percentile of the pools' norms. Half A (quick candidate file) P@20 0.905 -> 0.913 by the résumé score, 0.786 -> 0.793
// in the total (10, 20, 30 no better); half B +0.004 / +0.003; v4 0.751 -> 0.773 and 0.604 -> 0.618. RESUME_POOL_NORM_FLOOR=0: off.
const POOL_NORM_FLOOR = Number(process.env.RESUME_POOL_NORM_FLOOR ?? 5);

/** The rarity of the job title's words the index doesn't hold, and how much of it the résumé (and its headline) holds. */
function unindexedTitle(record: Uint32Array, titleOffset: number, title: string, context: ResumeContext): typeof unindexed {
  unindexed.rarity = 0; unindexed.held = 0; unindexed.head = 0;
  if (!UNINDEXED_TITLE || !UNINDEXED_HINT.test(title)) return unindexed;
  if (IT_TITLE.test(title)) {
    unindexed.rarity += IT_RARITY;
    if (context.it) unindexed.held += IT_RARITY;
    if (context.headIt) unindexed.head += IT_RARITY;
  }
  for (const symbol of context.symbols) {
    if (!symbol.pattern.test(title) || findSegmentToken(record, titleOffset, symbol.id) >= 0) continue;
    unindexed.rarity += symbol.idf;
    if (context.allIds.has(symbol.id)) unindexed.held += symbol.idf;
    if (context.headIds.has(symbol.id)) unindexed.head += symbol.idf;
  }
  return unindexed;
}

// 2026-10-17 (python/experiments/2026-10-17_resume_improver.ipynb; agent/resume-improver-log.md): a long résumé holds more
// of every title word's pool and more of every job's words, so every job scores higher: on the yardstick's real-format
// résumés (median 132 distinct words, against 55 for the plain ones) the pools part of a job that doesn't fit averaged
// 0.23 (plain 0.11), about 960 candidates scored past 0.8 (plain 145) and tied at 1 after the fit curve, and the
// employer parts picked the top 20 among them: P@20 0.32 in the site's total against 0.69 by the résumé score alone.
// Past LENGTH_REF distinct words, the pools part is scaled by (words / LENGTH_REF)^-0.7 and the hits part's half point
// moved out by (words / LENGTH_REF)^0.85 (each about evens out the not-fitting jobs' parts). Half B: P@20 in the total
// 0.504 -> 0.616 (real-format 0.33 -> 0.57), by the résumé score 0.738 -> 0.742. RESUME_LENGTH_REF=0: off.
const LENGTH_REF = Number(process.env.RESUME_LENGTH_REF ?? 55);
// 2026-10-17 evening (the owner: a real PDF résumé's best match on the site was 33%; agent/resume-improver-log.md round
// 5): (words / LENGTH_REF) has no ceiling, so a résumé's best score fell with its length: past ~300 distinct words (a
// full CV; PDF extraction adds headers, footers and broken words) no job reached 0.8. The excess is now
// 1 + 1.6 ln(words / LENGTH_REF): the same at the yardstick's real-format median (2.4), and 5.5 rather than 16 at 900
// distinct words. On 48 long résumés made of a field's yardstick résumés (149-575 distinct words) the best score went
// 0.78 -> 0.83 (400-700 words: 0.74 -> 0.82), and on 40 longer ones with PDF page headers and footers (375-801) 0.71 ->
// 0.81, with a median 68 candidates at 0.8+ (90% of them fitting) rather than none; half B unchanged (+0.000 / +0.000),
// v4 +0.008 in the total. RESUME_LENGTH_CALIBRATION=power: the round-1 power of the plain ratio.
const LENGTH_LOG = String(process.env.RESUME_LENGTH_CALIBRATION ?? 'log').toLowerCase() !== 'power';
const LENGTH_LOG_K = 1.6;
const LENGTH_POWER_POOL = Number(process.env.RESUME_LENGTH_POWER_POOL ?? 0.7);
const LENGTH_POWER_HITS = Number(process.env.RESUME_LENGTH_POWER_HITS ?? 0.85);

// How much a job title held by the résumé's headline counts against one held anywhere in it (python/experiments/
// 2026-10-06_resume_headline.ipynb): a résumé names the person's occupation first, and others it worked with later
// ("samarbete med sjuksköterskor och arbetsterapeuter").
const HEADLINE_WEIGHT = Number(process.env.RESUME_HEADLINE_WEIGHT ?? 0.75);
const HEADLINE_WORDS = 12;

interface EmployerTerms {
  freqs: Map<string, number>;
  docLength: number;
}

let resumeContext: ResumeContext | null = null;
const employerTermsCache = new Map<string, EmployerTerms>();

// Each vocabulary id's term and rarity, as the pooled score reads them for every job's title words (per store: ids are
// the store's own).
const termInfoCaches = new WeakMap<SearchIndexStore, { terms: Map<number, { term: string; idf: number }>; total: number; at: number }>();

function termInfo(store: SearchIndexStore, id: number): { term: string; idf: number } {
  let cache = termInfoCaches.get(store);
  if (!cache || Date.now() - cache.at > 3_600_000) termInfoCaches.set(store, (cache = { terms: new Map(), total: store.jobsTotal(), at: Date.now() }));
  const cached = cache.terms.get(id);
  if (cached) return cached;
  const stats = store.termStats(id);
  const info = { term: stats?.term ?? '', idf: Math.max(0, Math.log((cache.total + 1) / ((stats?.docCount ?? 0) + 1))) };
  if (cache.terms.size >= TERM_INFO_CACHE_LIMIT) cache.terms.clear();
  cache.terms.set(id, info);
  return info;
}

function contextFor(store: SearchIndexStore, resumeText: string): ResumeContext {
  if (resumeContext?.text === resumeText && resumeContext.store === store) return resumeContext;
  // The text tidied first: odd PDF and copy-paste shapes (resumeNormalize.ts, 2026-10-17 night).
  const text = normalizedResume(resumeText, storeWords(store));
  // A rank's sibling levels count as the rank ("principal" in a staff engineer's job; resumeNormalize.levelSiblings).
  const siblings = levelSiblings(text);
  const withSiblings = (word: { exact: string; forms: string[] }) => {
    const extra = siblings.get(word.exact);
    return extra ? [...new Set([...word.forms, ...extra.flatMap((sibling) => queryWords(sibling, new Set())[0]?.forms ?? [sibling])])] : word.forms;
  };
  const words = queryWords(text, FILLER_TOKENS).map((spoken) => {
    const word = { ...spoken, forms: withSiblings(spoken) };
    const ids = word.forms.map((form) => store.termId(form, false)).filter((id): id is number => id !== undefined);
    // A word is as rare as its commonest form.
    return { forms: word.forms, ids, idf: ids.length > 0 ? Math.min(...ids.map((id) => termInfo(store, id).idf)) : 0 };
  });
  // The occupation line, past the name, contact block and headings (resumeHeadline.ts, 2026-10-17).
  const pools = titlePools();
  const isJobWord = (word: string) => Boolean(pools && word && (pools.pools.has(word)
    || (queryWords(word, FILLER_TOKENS)[0]?.forms ?? []).some((form) => pools.pools.has(form))));
  const headlineText = resumeHeadline(text, isJobWord)
  const headline = queryWords(headlineText, FILLER_TOKENS).slice(0, HEADLINE_WORDS)
  const headIds = new Set(headline.flatMap((word) => withSiblings(word).map((form) => store.termId(form, false)).filter((id): id is number => id !== undefined)))
  const ratio = LENGTH_REF > 0 ? Math.max(1, words.length / LENGTH_REF) : 1;
  const excess = LENGTH_LOG ? 1 + LENGTH_LOG_K * Math.log(ratio) : ratio;
  resumeContext = {
    store, text: resumeText, words, allIds: new Set(words.flatMap((word) => word.ids)),
    forms: new Set(words.flatMap((word) => word.forms)), coverage: new Map(), headIds,
    poolScale: excess ** -LENGTH_POWER_POOL, hitHalf: HIT_HALF * excess ** LENGTH_POWER_HITS,
    it: IT_WORD.test(text), headIt: IT_WORD.test(headlineText),
    headNoun: HEAD_NOUN_MISS < 1 ? (() => {
      const head = headlinePhrase(store, text).at(-1);
      return head ? (queryWords(head, FILLER_TOKENS)[0]?.forms ?? []).map((form) => store.termId(form, false)).filter((id): id is number => id !== undefined) : [];
    })() : [],
    symbols: SYMBOL_WORDS.flatMap(([pattern, term]) => {
      const id = store.termId(term, false);
      return id === undefined ? [] : [{ pattern, id, idf: termInfo(store, id).idf }];
    }),
  };
  return resumeContext;
}

// Employer name and AI summaries count as job text, as in SearchResumeMatch.ts. The summaries are
// English; keyed by name plus summary lengths, so new AI data replaces the entry. Light jobs carry
// score-only employer records: their texts are read (once per employer) only when not cached here.
function employerTermsFor(job: ScrapedJob): EmployerTerms {
  let employer = job.scrapedEmployer;
  const name = String(employer?.name || job.company_name || '');
  const recordedLengths = employer ? getEmployerSummaryLengths(employer) : undefined;
  const lengths = recordedLengths
    ? [recordedLengths.ai_impact_summary, recordedLengths.ai_summary, recordedLengths.ai_red_flag_summary, recordedLengths.employeeQualityOfLifeSummary]
    : [employer?.ai_impact_summary, employer?.ai_summary, employer?.ai_red_flag_summary, employer?.employeeQualityOfLifeSummary]
      .map((text) => String(text ?? '').trim().length);
  const key = `${name.trim().toLowerCase()}|${lengths.join(',')}`;
  const cached = employerTermsCache.get(key);
  if (cached) return cached;
  if (recordedLengths) employer = scrapedEmployerCache.getEmployerWithAiDataByName(name) ?? employer;
  const texts = [
    name,
    employer?.ai_impact_summary ?? '',
    employer?.ai_summary ?? '',
    employer?.ai_red_flag_summary ?? '',
    employer?.employeeQualityOfLifeSummary ?? '',
  ];
  const freqs = new Map<string, number>();
  let docLength = 0;
  for (const text of texts) {
    for (const term of documentTerms(lowerWords(capTargetField(text)), 'english', FILLER_TOKENS)) {
      freqs.set(term, (freqs.get(term) ?? 0) + DEFAULT_FIELD_WEIGHT);
      docLength += 1;
    }
  }
  const terms = { freqs, docLength };
  if (employerTermsCache.size >= EMPLOYER_TERMS_CACHE_LIMIT) employerTermsCache.clear();
  employerTermsCache.set(key, terms);
  return terms;
}

function firstIdIn(record: Uint32Array, offset: number, ids: readonly number[]): number {
  for (const id of ids) {
    const index = findSegmentToken(record, offset, id);
    if (index >= 0) return index;
  }
  return -1;
}

function titlePenaltyMultiplier(record: Uint32Array, titleOffset: number, context: ResumeContext): number {
  const titleCount = segmentCount(record, titleOffset);
  if (titleCount === 0) return 1;
  let missPenalty = 0;
  for (let index = 0; index < titleCount; index += 1) {
    if (!context.allIds.has(segmentTokenId(record, titleOffset, index))) missPenalty += JOB_NAME_WEIGHT;
  }
  return Math.max(0, 1 - missPenalty / (titleCount * JOB_NAME_WEIGHT));
}

function overlapScore(record: Uint32Array, employer: EmployerTerms, context: ResumeContext): number {
  const jobOffset = jobSegmentOffset(record);
  const titleOffset = titleSegmentOffset(record);
  let weightedHits = 0;
  for (const word of context.words) {
    const inJob = firstIdIn(record, jobOffset, word.ids) >= 0;
    if (!inJob && !word.forms.some((form) => employer.freqs.has(form))) continue;
    weightedHits += firstIdIn(record, titleOffset, word.ids) >= 0 ? JOB_NAME_WEIGHT : DEFAULT_FIELD_WEIGHT;
  }
  const coverage = weightedHits / Math.max(1, weightedHits + segmentCount(record, titleOffset) * JOB_NAME_WEIGHT);
  const hitSaturation = weightedHits / (weightedHits + 5);
  const raw = Math.min(1, coverage * 0.35 + hitSaturation * 0.65) * 2;
  return Math.min(1, raw * 0.74 * titlePenaltyMultiplier(record, titleOffset, context));
}

function bm25Score(record: Uint32Array, employer: EmployerTerms, context: ResumeContext): number {
  const jobOffset = jobSegmentOffset(record);
  const titleOffset = titleSegmentOffset(record);
  const docLengthNorm = 1 - BM25_B + BM25_B * ((segmentDocLength(record, jobOffset) + employer.docLength) / BM25_AVG_DOC_LENGTH);
  let matchedTerms = 0;
  let bm25Sum = 0;
  for (const word of context.words) {
    const jobIndex = firstIdIn(record, jobOffset, word.ids);
    const employerForm = word.forms.find((form) => employer.freqs.has(form));
    const termFrequency = (jobIndex >= 0 ? segmentFrequency(record, jobOffset, jobIndex) : 0)
      + (employerForm ? employer.freqs.get(employerForm)! : 0);
    if (termFrequency <= 0) continue;
    matchedTerms += 1;
    const weight = firstIdIn(record, titleOffset, word.ids) >= 0 ? JOB_NAME_WEIGHT : DEFAULT_FIELD_WEIGHT;
    const adjusted = termFrequency * weight;
    bm25Sum += (adjusted * (BM25_K1 + 1)) / (adjusted + BM25_K1 * docLengthNorm);
  }
  if (matchedTerms === 0) return 0;
  const coverage = matchedTerms / context.words.length;
  const normalizedBm25 = Math.min(1, bm25Sum / (context.words.length * (BM25_K1 + 1)));
  return Math.min(1, (coverage * 0.45 + normalizedBm25 * 0.55) * 1.35 * titlePenaltyMultiplier(record, titleOffset, context));
}

/**
 * The pooled score, 0 to 1: how much of the job title's rarity the résumé holds (its title words, weighted by rarity),
 * the résumé's rarity-weighted words in the job's text (in its title three times over), and how much of the title words'
 * keyword pools the résumé holds (each word's pool coverage, weighted by its rarity). The job's employer summaries don't
 * count: they describe the employer, not the job.
 */
function pooledScore(store: SearchIndexStore, record: Uint32Array, context: ResumeContext, pools: TitlePools | null, title: string): number {
  const titleOffset = titleSegmentOffset(record);
  const titleCount = segmentCount(record, titleOffset);
  let titleRarity = 0;
  let heldRarity = 0;
  let headRarity = 0;
  for (let index = 0; index < titleCount; index += 1) {
    const id = segmentTokenId(record, titleOffset, index);
    const { idf } = termInfo(store, id);
    titleRarity += idf;
    if (context.allIds.has(id)) heldRarity += idf;
    if (context.headIds.has(id)) headRarity += idf;
  }
  const missing = unindexedTitle(record, titleOffset, title, context);
  titleRarity += missing.rarity;
  heldRarity += missing.held;
  headRarity += missing.head;
  const coverBase = Math.max(titleRarity, TITLE_RARITY_FLOOR);
  const headMiss = context.headNoun.length > 0 && firstIdIn(record, titleOffset, context.headNoun) < 0 ? HEAD_NOUN_MISS : 1;
  const cover = headMiss * (titleRarity > 0 ? (1 - HEADLINE_WEIGHT) * (heldRarity / coverBase) + HEADLINE_WEIGHT * (headRarity / coverBase) : 0);

  const jobOffset = jobSegmentOffset(record);
  let hits = 0;
  for (const word of context.words) {
    if (firstIdIn(record, titleOffset, word.ids) >= 0) hits += TITLE_HIT_WEIGHT * word.idf;
    else if (firstIdIn(record, jobOffset, word.ids) >= 0) hits += word.idf;
  }

  let pooled = 0;
  if (pools) {
    let weight = 0;
    let sum = 0;
    const visit = (id: number) => {
      const info = termInfo(store, id);
      const pool = pools.pools.get(info.term);
      if (!pool) return;
      let coverage = context.coverage.get(id);
      if (coverage === undefined) context.coverage.set(id, (coverage = poolCoverage(pool, context.forms, POOL_NORM_FLOOR)));
      // Exact title words: their rarity is their search forms' (titlePools.wordRarity), not their own entry's.
      const idf = pools.keys === 'exact' ? wordRarity(store, info.term) : info.idf;
      weight += idf;
      sum += idf * coverage;
    };
    if (pools.keys === 'exact') {
      const at = haystackOffsets(record).exactTitle;
      for (let index = 0; index < record[at]; index += 1) visit(record[at + 1 + index]);
    } else {
      for (let index = 0; index < titleCount; index += 1) visit(segmentTokenId(record, titleOffset, index));
    }
    pooled = weight > 0 ? (sum / weight) * context.poolScale : -1;
  }
  const unpooled = POOLED_MIX.cover * cover + POOLED_MIX.hits * (hits / (hits + context.hitHalf));
  // No title word with a pool (a rare title, or no pools file): the other parts on the same 0-1 scale.
  return stretched(pooled < 0 || !pools ? unpooled / (POOLED_MIX.cover + POOLED_MIX.hits) : unpooled + POOLED_MIX.pool * pooled);
}

/**
 * The pooled score on the old matcher's scale, so a résumé weighs as much in a job's total as it did: the old matcher's
 * best 20 matches averaged about 0.9, the pooled score's about 0.55 (the notebook's yardstick). x1.6 up to 0.5, then
 * gently to 1: the order is kept and the best matches don't tie at 1.
 */
function stretched(score: number): number {
  return score <= 0.5 ? score * 1.6 : 0.8 + (Math.min(1, score) - 0.5) * 0.4;
}

// 2026-10-17 (the owner: "after I put in my resume, I get a bunch of really great jobs that aren't actually good fits for
// me ... reduce resume score more harshly for bad fits, and then make the default weight 2x"): the pooled score is cut
// to 0 at FIT_FLOOR and reaches 100% at FIT_FULL, linear between (python/experiments/2026-10-17_resume_mismatch.ipynb: a
// job scored 0.5-0.6 fitted the résumé's title rule 6% of the time, yet counted 55% in its total). With the résumé
// weighed 2x, the top 20 of a résumé-only search went from 18% fitting to 65%. RESUME_FIT_CURVE=false keeps the old scale.
const FIT_CURVE = String(process.env.RESUME_FIT_CURVE ?? 'true').toLowerCase() !== 'false';
const FIT_FLOOR = Number(process.env.RESUME_FIT_FLOOR ?? 0.3);
const FIT_FULL = Number(process.env.RESUME_FIT_FULL ?? 0.8);

/** The fit curve's ends, for the per-search stretch (searchMain/resumeStretch.ts), which works on the scale before it. */
export function fitCurveEnds(): { on: boolean; floor: number; full: number } {
  return { on: FIT_CURVE && FIT_FULL > FIT_FLOOR, floor: FIT_FLOOR, full: FIT_FULL };
}

/** The pooled score on the harsher fit scale (0 under FIT_FLOOR, 1 from FIT_FULL). */
export function fitCurve(score: number): number {
  if (!FIT_CURVE || !(FIT_FULL > FIT_FLOOR)) return score;
  return Math.max(0, Math.min(1, (score - FIT_FLOOR) / (FIT_FULL - FIT_FLOOR)));
}

/** Resume score of a light job; undefined for jobs that aren't from the index. */
export function scoreIndexedResume(store: SearchIndexStore, job: ScrapedJob, resumeText: string): number | undefined {
  const info = getIndexedJobInfo(job);
  if (!info) return undefined;
  const context = contextFor(store, resumeText);
  if (context.words.length === 0) return 0;
  if (!RESUME_MATCH_BM25_ENABLED && RESUME_MATCH_MODE !== 'overlap') return fitCurve(pooledScore(store, info.record, context, titlePools(), String(job.name ?? '')));
  const employer = employerTermsFor(job);
  if (segmentCount(info.record, jobSegmentOffset(info.record)) === 0 && employer.freqs.size === 0) return 0;
  return RESUME_MATCH_BM25_ENABLED ? bm25Score(info.record, employer, context) : overlapScore(info.record, employer, context);
}

/** The résumé score's workings, for the job tray (2026-10-17, the owner: a tray "that show how that score was calculated
 *  with breakdowns"): the pooled score's three parts with their weights, the title words the résumé holds, and its words
 *  found in the job. The same sums as pooledScore; undefined for jobs outside the index or another matcher. */
export interface ResumeScoreExplanation {
  score: number;
  /** The stretched score before the fit curve (fitCurve), and the curve's ends; absent when the curve is off. */
  beforeCurve?: number;
  curve?: { floor: number; full: number };
  /** 0-1 parts and the share each counts in the raw score (before stretched()). */
  titleCover: number;
  textHits: number;
  keywordPools: number | null;
  mix: { cover: number; hits: number; pool: number };
  raw: number;
  titleWords: Array<{ word: string; held: boolean; inHeadline: boolean }>;
  /** The résumé's words found in the job, rarest first: in its title, else its text. */
  matchedWords: Array<{ word: string; inTitle: boolean }>;
  /** Title words with a keyword pool, and how much of each pool the résumé holds. */
  pools: Array<{ word: string; coverage: number }>;
}

/** The index holds stems ("nurs"): a stem shown as the first word of `text` that has it as a search form ("nurse"). */
function spellerFor(text: string): (stem: string) => string {
  const byForm = new Map<string, string>();
  for (const word of queryWords(text, new Set())) {
    for (const form of word.forms) if (!byForm.has(form)) byForm.set(form, word.forms[word.forms.length - 1] ?? form);
  }
  for (const word of lowerWords(text)) {
    for (const form of queryWords(word, new Set())[0]?.forms ?? []) if (!byForm.has(form) || byForm.get(form) === form) byForm.set(form, word);
  }
  return (stem) => byForm.get(stem) ?? stem;
}

export function explainIndexedResume(store: SearchIndexStore, job: ScrapedJob, resumeText: string): ResumeScoreExplanation | undefined {
  const info = getIndexedJobInfo(job);
  if (!info) return undefined;
  if (RESUME_MATCH_BM25_ENABLED || RESUME_MATCH_MODE === 'overlap') return undefined;
  const context = contextFor(store, resumeText);
  const record = info.record;
  const pools = titlePools();
  const titleOffset = titleSegmentOffset(record);
  const titleCount = segmentCount(record, titleOffset);
  let titleRarity = 0;
  let heldRarity = 0;
  let headRarity = 0;
  const titleWords: ResumeScoreExplanation['titleWords'] = [];
  const spellTitle = spellerFor(String(job.name ?? ''));
  const spellResume = spellerFor(resumeText.slice(0, 20_000));
  for (let index = 0; index < titleCount; index += 1) {
    const id = segmentTokenId(record, titleOffset, index);
    const term = termInfo(store, id);
    titleRarity += term.idf;
    const held = context.allIds.has(id);
    const inHeadline = context.headIds.has(id);
    if (held) heldRarity += term.idf;
    if (inHeadline) headRarity += term.idf;
    titleWords.push({ word: spellTitle(term.term), held, inHeadline });
  }
  const missing = unindexedTitle(record, titleOffset, String(job.name ?? ''), context);
  titleRarity += missing.rarity;
  heldRarity += missing.held;
  headRarity += missing.head;
  const coverBase = Math.max(titleRarity, TITLE_RARITY_FLOOR);
  const headMiss = context.headNoun.length > 0 && firstIdIn(record, titleOffset, context.headNoun) < 0 ? HEAD_NOUN_MISS : 1;
  const cover = headMiss * (titleRarity > 0 ? (1 - HEADLINE_WEIGHT) * (heldRarity / coverBase) + HEADLINE_WEIGHT * (headRarity / coverBase) : 0);

  const jobOffset = jobSegmentOffset(record);
  let hits = 0;
  const matched: Array<{ word: string; inTitle: boolean; idf: number }> = [];
  for (const word of context.words) {
    if (firstIdIn(record, titleOffset, word.ids) >= 0) {
      hits += TITLE_HIT_WEIGHT * word.idf;
      matched.push({ word: spellResume(word.forms[0] ?? ''), inTitle: true, idf: word.idf });
    } else if (firstIdIn(record, jobOffset, word.ids) >= 0) {
      hits += word.idf;
      matched.push({ word: spellResume(word.forms[0] ?? ''), inTitle: false, idf: word.idf });
    }
  }

  let pooled = -1;
  const poolRows: ResumeScoreExplanation['pools'] = [];
  if (pools) {
    let weight = 0;
    let sum = 0;
    const visit = (id: number) => {
      const term = termInfo(store, id);
      const pool = pools.pools.get(term.term);
      if (!pool) return;
      let coverage = context.coverage.get(id);
      if (coverage === undefined) context.coverage.set(id, (coverage = poolCoverage(pool, context.forms, POOL_NORM_FLOOR)));
      const idf = pools.keys === 'exact' ? wordRarity(store, term.term) : term.idf;
      weight += idf;
      sum += idf * coverage;
      poolRows.push({ word: spellTitle(term.term), coverage });
    };
    if (pools.keys === 'exact') {
      const at = haystackOffsets(record).exactTitle;
      for (let index = 0; index < record[at]; index += 1) visit(record[at + 1 + index]);
    } else {
      for (let index = 0; index < titleCount; index += 1) visit(segmentTokenId(record, titleOffset, index));
    }
    pooled = weight > 0 ? (sum / weight) * context.poolScale : -1;
  }
  const hitsPart = hits / (hits + context.hitHalf);
  const unpooled = POOLED_MIX.cover * cover + POOLED_MIX.hits * hitsPart;
  const noPools = pooled < 0 || !pools;
  const raw = noPools ? unpooled / (POOLED_MIX.cover + POOLED_MIX.hits) : unpooled + POOLED_MIX.pool * pooled;
  const mix = noPools
    ? { cover: POOLED_MIX.cover / (POOLED_MIX.cover + POOLED_MIX.hits), hits: POOLED_MIX.hits / (POOLED_MIX.cover + POOLED_MIX.hits), pool: 0 }
    : { ...POOLED_MIX };
  const before = context.words.length === 0 ? 0 : stretched(raw);
  return {
    score: fitCurve(before),
    ...(FIT_CURVE && FIT_FULL > FIT_FLOOR ? { beforeCurve: before, curve: { floor: FIT_FLOOR, full: FIT_FULL } } : {}),
    titleCover: cover,
    textHits: hitsPart,
    keywordPools: noPools ? null : pooled,
    mix,
    raw,
    titleWords,
    matchedWords: matched.sort((a, b) => Number(b.inTitle) - Number(a.inTitle) || b.idf - a.idf).slice(0, 14).map(({ word, inTitle }) => ({ word, inTitle })),
    pools: poolRows,
  };
}
