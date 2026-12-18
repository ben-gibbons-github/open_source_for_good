import snowball from 'snowball-stemmers';

// Text normalization shared by indexing and querying: lower-case, split into letter/digit runs,
// drop filler words, stem in the document's language, then fold accents ("Pflegekräfte" ->
// "pflegekraft", "infirmières" -> "infirmi"). A query's language isn't known, so each query word
// becomes a group of forms (its stem in every supported language plus the plain folded word, for
// languages we don't stem); a document matches the word if it contains any form of the group.

export type StemLanguage =
  | 'english' | 'german' | 'french' | 'dutch' | 'spanish' | 'italian' | 'portuguese'
  | 'swedish' | 'danish' | 'norwegian' | 'finnish' | 'czech' | 'romanian' | 'hungarian' | 'slovene';

export const QUERY_STEM_LANGUAGES: readonly StemLanguage[] = [
  'english', 'german', 'french', 'dutch', 'spanish', 'italian', 'portuguese', 'swedish', 'danish', 'norwegian', 'finnish',
];

// Function words: used to guess a document's language and dropped as filler (folded forms).
const STOPWORDS: Partial<Record<StemLanguage, readonly string[]>> = {
  english: ['the', 'and', 'of', 'to', 'in', 'for', 'with', 'on', 'at', 'by', 'from', 'is', 'are', 'be', 'as', 'you', 'your', 'we', 'our', 'will', 'this', 'that', 'an', 'or', 'it', 'who', 'have', 'has', 'all', 'can'],
  german: ['der', 'die', 'das', 'und', 'mit', 'fur', 'von', 'zu', 'im', 'den', 'ist', 'ein', 'eine', 'sie', 'wir', 'auf', 'bei', 'des', 'dem', 'sich', 'auch', 'oder', 'als', 'nicht', 'ihre', 'unsere', 'wird', 'sind', 'einen', 'einer'],
  french: ['le', 'la', 'les', 'et', 'des', 'du', 'de', 'pour', 'avec', 'en', 'un', 'une', 'vous', 'nous', 'au', 'aux', 'dans', 'sur', 'est', 'par', 'sont', 'votre', 'vos', 'nos', 'qui', 'que', 'ce', 'cette', 'il', 'sera'],
  dutch: ['de', 'het', 'een', 'en', 'van', 'voor', 'met', 'op', 'je', 'jij', 'wij', 'zijn', 'is', 'te', 'bij', 'in', 'naar', 'ook', 'of', 'die', 'dat', 'jouw', 'onze', 'wordt', 'als', 'aan', 'om', 'er', 'we', 'hebt'],
  spanish: ['el', 'la', 'los', 'las', 'y', 'de', 'del', 'para', 'con', 'en', 'un', 'una', 'por', 'que', 'se', 'es', 'su', 'sus', 'al', 'como', 'o', 'lo'],
  italian: ['il', 'lo', 'la', 'le', 'gli', 'e', 'di', 'del', 'della', 'per', 'con', 'un', 'una', 'che', 'in', 'sono', 'al', 'alla', 'dei', 'delle', 'nel', 'nella', 'si'],
  portuguese: ['o', 'a', 'os', 'as', 'e', 'de', 'do', 'da', 'dos', 'das', 'para', 'com', 'em', 'um', 'uma', 'que', 'por', 'no', 'na', 'se', 'ao'],
  swedish: ['och', 'att', 'det', 'som', 'en', 'ett', 'av', 'for', 'med', 'till', 'pa', 'i', 'har', 'ar', 'vi', 'du', 'dig', 'din', 'om', 'kommer'],
  danish: ['og', 'at', 'det', 'som', 'en', 'et', 'af', 'for', 'med', 'til', 'pa', 'i', 'har', 'er', 'vi', 'du', 'din', 'dig', 'os', 'vil'],
  norwegian: ['og', 'at', 'det', 'som', 'en', 'et', 'av', 'for', 'med', 'til', 'pa', 'i', 'har', 'er', 'vi', 'du', 'din', 'deg', 'oss', 'vil'],
  finnish: ['ja', 'on', 'ei', 'se', 'etta', 'kanssa', 'tai', 'kun', 'joka', 'olla', 'sinun', 'meidan', 'myos', 'ovat'],
};
const STOPWORD_SETS = new Map<StemLanguage, Set<string>>(
  Object.entries(STOPWORDS).map(([language, words]) => [language as StemLanguage, new Set(words)]),
);
const ANY_STOPWORD = new Set(Object.values(STOPWORDS).flat());

const FOLDS: Record<string, string> = { ß: 'ss', æ: 'ae', œ: 'oe', ø: 'o', ł: 'l', đ: 'd', ð: 'd', þ: 'th', ı: 'i' };
const NEEDS_FOLD_MAP = /[ßæœøłđðþı]/;
const HAS_NON_ASCII = /[^\x00-\x7f]/;
const WORD = /[\p{L}\p{N}]+/gu;
const DIGITS = /^\d+$/;

/** "Pflegekräfte" -> "pflegekrafte": NFKD splits accented letters, then the marks are dropped. */
export function foldAccents(word: string): string {
  if (!HAS_NON_ASCII.test(word)) return word;
  let folded = word.normalize('NFKD').replace(/\p{M}+/gu, '');
  if (NEEDS_FOLD_MAP.test(folded)) folded = folded.replace(/[ßæœøłđðþı]/g, (ch) => FOLDS[ch]);
  return folded;
}

/**
 * The words of a company-name query, as the names index holds them (2026-11-04): lower case, accents folded, only a-z and 0-9.
 * "Jönköpings kommun" -> ["jonkopings", "kommun"]. The employer search used to strip every non-ASCII letter instead, so
 * "jönköpings" became "jnkpings" and found nothing (the unaccented spelling did).
 */
export function employerQueryTerms(query: string): string[] {
  // Split at every character that is not a letter or digit, as the names index's tokenizer (unicode61) does: "i-mens" is "i" and
  // "mens", "Gutenberg-Universität" is "gutenberg" and "universitat", "alzheimer's" is "alzheimer" and "s". Gluing them
  // ("imens") found nothing, although the same words with spaces did (2026-11-04).
  return foldAccents(query.trim().toLowerCase())
    .split(/[^a-z0-9]+/)
    .filter((term) => term.length > 0);
}

// SQLite's remove_diacritics leaves ø, æ, ß, ł and the like as they are (they are letters, not accented ones), while a query's
// words are folded: "østre toten" asked the names index for "ostre" and found nothing (2026-12-11).

/** The names index's text, with the folded spelling of each such word beside it, so either spelling finds it. */
export function withFoldedWords(text: string): string {
  const folded = (text.toLowerCase().match(WORD) ?? []).filter((word) => NEEDS_FOLD_MAP.test(word)).map(foldAccents);
  return folded.length > 0 ? `${text} ${[...new Set(folded)].join(' ')}` : text;
}

/** The names index's MATCH expression: every word as a prefix, a word with such a letter in either spelling. */
export function employerMatchExpression(query: string, maxTerms: number): string {
  const words = query.trim().toLowerCase().normalize('NFC').match(WORD) ?? [];
  const terms = words.flatMap((word) => {
    const folded = employerQueryTerms(word);
    // A word the folding leaves in one piece, and that had such a letter, is also looked for as typed.
    return folded.length === 1 && NEEDS_FOLD_MAP.test(word) ? [`(${folded[0]}* OR "${word}"*)`] : folded.map((term) => `${term}*`);
  });
  return [...new Set(terms)].slice(0, maxTerms).join(' AND ');
}

// Chinese, Japanese and Korean aren't written with spaces between words. Their runs are indexed as
// overlapping two-character pieces ("看護師" -> "看護", "護師"), the usual dictionary-free approach:
// a query is split the same way and must contain every piece, so it matches the same run.
const CJK = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}ー々〆]/u;
const CJK_RUNS = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}ー々〆]+|[^\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}ー々〆]+/gu;

function pushWord(words: string[], word: string): void {
  if (!CJK.test(word)) {
    words.push(word);
    return;
  }
  for (const run of word.match(CJK_RUNS) ?? []) {
    if (!CJK.test(run) || run.length === 1) {
      words.push(run);
      continue;
    }
    const chars = Array.from(run);
    for (let index = 0; index + 1 < chars.length; index += 1) words.push(chars[index] + chars[index + 1]);
  }
}

// Tech names written with symbols ("C++", "C#", ".NET") would split into one-letter words and vanish, so
// they're written out as words first, in job text and queries alike ("asp.net" -> "asp dotnet").
const SYMBOL_NAME = /c\+\+|[cf]#|\.net\b/;
const SYMBOL_NAMES = /(^|[^\p{L}\p{N}])c\+\+|(^|[^\p{L}\p{N}])([cf])#|(^|[\s,;:(/]|asp)\.net\b/gu;

function spellSymbolNames(lower: string): string {
  if (!SYMBOL_NAME.test(lower)) return lower;
  return lower.replace(SYMBOL_NAMES, (match, beforeCpp, beforeSharp, letter, beforeNet) =>
    beforeCpp !== undefined ? `${beforeCpp} cplusplus `
      : beforeSharp !== undefined ? `${beforeSharp} ${letter}sharp `
        : `${beforeNet} dotnet `);
}

export function lowerWords(text: string): string[] {
  const words = spellSymbolNames(text.toLowerCase()).match(WORD) ?? [];
  if (!HAS_NON_ASCII.test(text) || !CJK.test(text)) return words;
  const out: string[] = [];
  for (const word of words) pushWord(out, word);
  return out;
}

const stemmers = new Map<StemLanguage, { stem(word: string): string }>();
const stemCache = new Map<StemLanguage, Map<string, string>>();
// Snowball in JS is slow (~80k words/s); job text repeats words constantly, so cache per language.
const STEM_CACHE_LIMIT = 1_500_000;

export function stemWord(word: string, language: StemLanguage): string {
  if (DIGITS.test(word)) return word;
  let cache = stemCache.get(language);
  if (!cache) {
    cache = new Map();
    stemCache.set(language, cache);
  }
  const cached = cache.get(word);
  if (cached !== undefined) return cached;
  let stemmer = stemmers.get(language);
  if (!stemmer) {
    stemmer = snowball.newStemmer(language);
    stemmers.set(language, stemmer);
  }
  const stem = stemmer.stem(word);
  if (cache.size >= STEM_CACHE_LIMIT) cache.clear();
  cache.set(word, stem);
  return stem;
}

/** Guesses a language from function-word counts; falls back to the hint (source/country), or null. */
export function detectLanguage(words: readonly string[], hint: StemLanguage | null): StemLanguage | null {
  const counts = new Map<StemLanguage, number>();
  const limit = Math.min(words.length, 200);
  for (let index = 0; index < limit; index += 1) {
    const word = foldAccents(words[index]);
    if (!ANY_STOPWORD.has(word)) continue;
    for (const [language, set] of STOPWORD_SETS) {
      if (set.has(word)) counts.set(language, (counts.get(language) ?? 0) + 1);
    }
  }
  let best: StemLanguage | null = null;
  let bestCount = 0;
  let secondCount = 0;
  for (const [language, count] of counts) {
    if (count > bestCount) {
      secondCount = bestCount;
      best = language;
      bestCount = count;
    } else if (count > secondCount) {
      secondCount = count;
    }
  }
  if (best && bestCount >= 3 && bestCount > secondCount) return best;
  return hint ?? (best && bestCount > secondCount ? best : null);
}

// Numbers longer than 4 digits (phone numbers, reference ids) and very long tokens only bloat the index.
function isIndexable(term: string): boolean {
  return term.length >= 2 && term.length <= 40 && !(term.length > 4 && DIGITS.test(term));
}

/** Index terms (in order, with repeats) for lower-case words of a document in `language`. */
export function documentTerms(words: readonly string[], language: StemLanguage | null, fillers: ReadonlySet<string>): string[] {
  const stopwords = language ? STOPWORD_SETS.get(language) : undefined;
  const terms: string[] = [];
  for (const word of words) {
    if (word.length < 2) continue;
    const folded = foldAccents(word);
    if (fillers.has(folded) || stopwords?.has(folded)) continue;
    const term = language ? foldAccents(stemWord(word, language)) : folded;
    if (isIndexable(term)) terms.push(term);
  }
  return terms;
}

export interface QueryWord {
  /** The word as typed, lower-cased and accent-folded (matched against exact title words). */
  exact: string;
  /** Every form the word can take in the index: its stem in each language, plus `exact`. */
  forms: string[];
}

/** The query's meaningful words, each with the forms it can take in the index. */
export function queryWords(query: string, fillers: ReadonlySet<string>): QueryWord[] {
  const words: QueryWord[] = [];
  const seen = new Set<string>();
  for (const word of lowerWords(query)) {
    if (word.length < 2) continue;
    const folded = foldAccents(word);
    if (fillers.has(folded) || ANY_STOPWORD.has(folded)) continue;
    const forms = new Set<string>([folded]);
    for (const language of QUERY_STEM_LANGUAGES) forms.add(foldAccents(stemWord(word, language)));
    const group = [...forms].filter(isIndexable).sort();
    const key = group.join(' ');
    if (group.length > 0 && !seen.has(key)) {
      seen.add(key);
      words.push({ exact: folded, forms: group });
    }
  }
  return words;
}

/** Just the forms of each query word. */
export function queryTermGroups(query: string, fillers: ReadonlySet<string>): string[][] {
  return queryWords(query, fillers).map((word) => word.forms);
}
