import { withFoldedWords } from './searchText.js';
import { SearchSuggestionIndex } from '../searching/searchSuggestions/SearchSuggestionIndex.js';
import { isUnnamedEmployer } from '../scraping/core/UnnamedEmployer.js';
import { hasGenericOrMissingLocation } from '../searching/searchDistance/locationParts.js';
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js';
import { FLAG_HYBRID, FLAG_REMOTE } from './indexedJobInfo.js';
import type { SearchIndexStore } from './SearchIndexStore.js';

// Data derived from every indexed job, rebuilt by each maintenance pass (maintenance.ts) and by a
// full index build, and stored in the index, so the server loads it instead of walking all jobs:
//   - company summaries for the Companies tab (job counts, sample titles, locations)
//   - search suggestions (job titles, phrases, companies) and spelling-correction words.

// Titles and locations kept per company: enough to match a search and label the company.
const MATCH_TITLES_PER_EMPLOYER = 25;
const SAMPLE_TITLES_PER_EMPLOYER = 3;
const LOCATIONS_PER_EMPLOYER = 30;
// Suggestion sizes: the builder drops rarely seen phrases beyond this many; the store keeps the most
// common job suggestions and spelling words (every company is kept).
const SUGGESTION_BUILD_CAP = 1_000_000;
const STORED_JOB_SUGGESTIONS = 300_000;
const STORED_SPELLING_WORDS = 200_000;
const WRITE_CHUNK = 10_000;

export interface DerivedDataRow {
  employer_key: string;
  company: string;
  title: string;
  location: string;
  flags: number;
}

interface EmployerAccumulator {
  name: string;
  jobCount: number;
  remoteCount: number;
  hybridCount: number;
  onsiteCount: number;
  titles: string[];
  titleSet: Set<string>;
  locations: Map<string, string>;
}

function normalizeLocationKey(location: string): string {
  return location.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim().replace(/\s+/g, ' ');
}

export interface DerivedDataSummary {
  employers: number;
  suggestions: number;
  spellingWords: number;
}

/** Collects company summaries and suggestions row by row; write() replaces the stored ones. */
export class DerivedDataBuilder {
  private readonly employers = new Map<string, EmployerAccumulator>();
  private readonly suggestions = new SearchSuggestionIndex();

  constructor() {
    this.suggestions.beginRebuild({ maxJobEntries: SUGGESTION_BUILD_CAP });
  }

  add(row: DerivedDataRow): void {
    this.suggestions.addJob({ name: row.title, company_name: row.company });
    // Postings naming no employer aren't a company to list.
    if (isUnnamedEmployer(row.company)) return;
    const key = row.employer_key || 'unknown employer';
    let employer = this.employers.get(key);
    if (!employer) {
      employer = {
        name: row.company.trim() || 'Unknown Employer',
        jobCount: 0,
        remoteCount: 0,
        hybridCount: 0,
        onsiteCount: 0,
        titles: [],
        titleSet: new Set(),
        locations: new Map(),
      };
      this.employers.set(key, employer);
    }
    employer.jobCount += 1;
    if (row.flags & FLAG_HYBRID) employer.hybridCount += 1;
    else if (row.flags & FLAG_REMOTE) employer.remoteCount += 1;
    else employer.onsiteCount += 1;
    const title = row.title.trim();
    if (title && employer.titles.length < MATCH_TITLES_PER_EMPLOYER && !employer.titleSet.has(title)) {
      employer.titleSet.add(title);
      employer.titles.push(title);
    }
    const location = row.location.trim().replace(/\s+/g, ' ');
    if (employer.locations.size < LOCATIONS_PER_EMPLOYER && !hasGenericOrMissingLocation({ location } as ScrapedJob)) {
      const locationKey = normalizeLocationKey(location);
      if (locationKey && !employer.locations.has(locationKey)) employer.locations.set(locationKey, location);
    }
  }

  /**
   * Replaces the stored summaries and suggestions. Rows go into staging tables a chunk at a time
   * (yielding in between, so a server stays responsive), then one short transaction swaps them in.
   */
  async write(store: SearchIndexStore, options: { yieldBetweenChunks?: boolean } = {}): Promise<DerivedDataSummary> {
    this.suggestions.finishRebuild();
    const exported = this.suggestions.exportEntries();
    const companySuggestions = exported.suggestions.filter((entry) => entry.type === 'company');
    const jobSuggestions = exported.suggestions.filter((entry) => entry.type === 'job')
      .sort((a, b) => b.score - a.score)
      .slice(0, STORED_JOB_SUGGESTIONS);
    const spelling = exported.spelling.sort((a, b) => b.score - a.score).slice(0, STORED_SPELLING_WORDS);
    const pause = () => (options.yieldBetweenChunks === false ? Promise.resolve() : new Promise<void>((resolve) => setImmediate(resolve)));

    store.db.exec(`
      DROP TABLE IF EXISTS employers_next; DROP TABLE IF EXISTS employers_fts_next;
      DROP TABLE IF EXISTS suggestions_next; DROP TABLE IF EXISTS spelling_next;
      CREATE TABLE employers_next (
        id INTEGER PRIMARY KEY,
        employer_key TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        job_count INTEGER NOT NULL,
        remote_count INTEGER NOT NULL,
        hybrid_count INTEGER NOT NULL,
        onsite_count INTEGER NOT NULL,
        sample_titles TEXT NOT NULL,
        locations TEXT NOT NULL
      );
      CREATE VIRTUAL TABLE employers_fts_next USING fts5(body, content='', contentless_delete=1, tokenize='unicode61 remove_diacritics 2');
      CREATE TABLE suggestions_next (normalized TEXT NOT NULL, display TEXT NOT NULL, type TEXT NOT NULL, score INTEGER NOT NULL);
      CREATE TABLE spelling_next (word TEXT PRIMARY KEY, score INTEGER NOT NULL) WITHOUT ROWID;
    `);
    const insertEmployer = store.db.prepare(`INSERT INTO employers_next (employer_key, name, job_count, remote_count, hybrid_count, onsite_count, sample_titles, locations)
      VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id`).pluck();
    const insertEmployerText = store.db.prepare('INSERT INTO employers_fts_next (rowid, body) VALUES (?, ?)');
    const insertSuggestion = store.db.prepare('INSERT INTO suggestions_next (normalized, display, type, score) VALUES (?, ?, ?, ?)');
    const insertSpelling = store.db.prepare('INSERT INTO spelling_next (word, score) VALUES (?, ?)');

    const inChunks = async <T>(items: T[], insert: (item: T) => void) => {
      for (let start = 0; start < items.length; start += WRITE_CHUNK) {
        store.db.transaction(() => {
          for (const item of items.slice(start, start + WRITE_CHUNK)) insert(item);
        })();
        await pause();
      }
    };
    await inChunks([...this.employers], ([key, employer]) => {
      const id = insertEmployer.get(
        key,
        employer.name,
        employer.jobCount,
        employer.remoteCount,
        employer.hybridCount,
        employer.onsiteCount,
        JSON.stringify(employer.titles.slice(0, SAMPLE_TITLES_PER_EMPLOYER)),
        JSON.stringify([...employer.locations.values()]),
      ) as number;
      insertEmployerText.run(id, withFoldedWords([employer.name, ...employer.titles].join(' ')));
    });
    await inChunks([...companySuggestions, ...jobSuggestions], (entry) => insertSuggestion.run(entry.normalized, entry.display, entry.type, entry.score));
    await inChunks(spelling, (entry) => insertSpelling.run(entry.word, entry.score));

    store.db.transaction(() => {
      store.db.exec(`
        DROP TABLE employers; DROP TABLE employers_fts; DROP TABLE suggestions; DROP TABLE spelling;
        ALTER TABLE employers_next RENAME TO employers;
        ALTER TABLE employers_fts_next RENAME TO employers_fts;
        ALTER TABLE suggestions_next RENAME TO suggestions;
        ALTER TABLE spelling_next RENAME TO spelling;
      `);
      store.setMeta('derived_built_at', new Date().toISOString());
    })();

    return { employers: this.employers.size, suggestions: companySuggestions.length + jobSuggestions.length, spellingWords: spelling.length };
  }
}

export interface StoredSuggestions {
  suggestions: Array<{ normalized: string; display: string; type: 'company' | 'job'; score: number }>;
  spelling: Array<{ word: string; score: number }>;
}

export function readStoredSuggestions(store: SearchIndexStore): StoredSuggestions {
  return {
    suggestions: store.db.prepare('SELECT normalized, display, type, score FROM suggestions').all() as StoredSuggestions['suggestions'],
    spelling: store.db.prepare('SELECT word, score FROM spelling').all() as StoredSuggestions['spelling'],
  };
}
