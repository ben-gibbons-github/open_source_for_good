import type Database from 'better-sqlite3';
import { foldAccents, lowerWords } from './searchText.js';

// Company names typed with or without their spaces and punctuation: "code org", "codeorg" and "Code.org"
// all compact to "codeorg", so each finds both the company written "Code.org" and one written "codeorg";
// "kobold" is the start of "KoBold Metals" at a word boundary. Job search (SearchIndexQuery.ts) and the
// Companies tab (indexedEmployers.ts) both match names this way.

/** A name or query as lower-case letters and digits only ("Code.org" -> "codeorg"), accents folded. */
export function compactName(text: string): string {
  return foldAccents(lowerWords(text).join(''));
}

/** 'exact' when the name's compact form is the query's; 'prefix' when the query is the name's first words. */
export type CompanyNameMatch = 'exact' | 'prefix';

export function companyNameMatch(companyName: string, compactQuery: string, minLength = 3): CompanyNameMatch | null {
  if (compactQuery.length < minLength) return null;
  const words = lowerWords(companyName).map(foldAccents);
  let joined = '';
  for (let index = 0; index < words.length; index += 1) {
    joined += words[index];
    if (joined === compactQuery) return index === words.length - 1 ? 'exact' : 'prefix';
    if (joined.length >= compactQuery.length || !compactQuery.startsWith(joined)) return null;
  }
  return null;
}

// Names read per first word at most: a common first word ("health") starts many company names.
const MAX_NAMES_PER_FIRST_WORD = 2_000;

export interface MatchedCompany {
  id: number;
  key: string;
  name: string;
  match: CompanyNameMatch;
}

/**
 * Companies whose name matches the query however it's spaced. A matching name's first word is a prefix of
 * the compact query, so for each prefix the employers table's key index gives the names that start with
 * exactly that word (the key is the lower-cased name: the word, then the end, a space or punctuation).
 */
export function matchingCompanies(db: Database.Database, query: string, options: { prefix: boolean; shortExact?: boolean }): MatchedCompany[] {
  const compact = compactName(query);
  // A one- or two-letter query matches a company of exactly that name only when the caller asks (the Companies tab, so a
  // search for "Vi" lists Vi); job search keeps its three-letter floor.
  const minLength = options.shortExact ? 1 : 3;
  if (compact.length < minLength || compact.length > 60) return [];
  // Keys from the first word up to (not including) the word followed by a digit: space and punctuation sort before '0'.
  const startingWith = db.prepare('SELECT id, employer_key AS key, name FROM employers WHERE employer_key >= ? AND employer_key < ? LIMIT ?');
  const matched: MatchedCompany[] = [];
  // From one character: a company whose first word is one character ("5 Legal", "A Place for Mom") must match too.
  for (let length = 1; length <= compact.length; length += 1) {
    const firstWord = compact.slice(0, length);
    for (const row of startingWith.all(firstWord, `${firstWord}0`, MAX_NAMES_PER_FIRST_WORD) as Array<{ id: number; key: string; name: string }>) {
      const match = companyNameMatch(row.name, compact, minLength);
      const short = compact.length < 3;
      if (match === 'exact' || (match === 'prefix' && options.prefix && !short)) matched.push({ ...row, match });
    }
  }
  return matched.sort((a, b) => Number(b.match === 'exact') - Number(a.match === 'exact') || a.name.localeCompare(b.name));
}
