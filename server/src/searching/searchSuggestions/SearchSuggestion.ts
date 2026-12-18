import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { SearchSuggestionIndex } from './SearchSuggestionIndex.js'
import { isRedFlagHidden, redFlagsOf } from '../scorecard/RedFlagHiding.js'

const searchSuggestionIndex = new SearchSuggestionIndex()

export function rebuildSearchSuggestions(jobs: ScrapedJob[]): void {
  searchSuggestionIndex.rebuildFromJobs(jobs)
}

export function getSearchSuggestions(query: string, limit = 8): string[] {
  return searchSuggestionIndex.suggest(query, limit)
}

export function getSearchSuggestionOptions(query: string, limit = 8): Array<{ value: string; type: 'company' | 'job' }> {
  // A hidden employer is never suggested, in development as on the live site (the owner, 2026-12-10: "hidden employers should not
  // offer auto-correct search results"; RedFlagHiding.ts): ask for a few more to fill in.
  return searchSuggestionIndex.suggestOptions(query, limit + 8)
    .filter((entry) => entry.type !== 'company' || (redFlagsOf(entry.value).length === 0 && !isRedFlagHidden(entry.value)))
    .slice(0, limit)
}

/** A job title the index holds, by its normalized text ("registered nurse"), with how many jobs carry it. */
export function getJobTitleSuggestion(normalized: string): { display: string; score: number } | undefined {
  return searchSuggestionIndex.jobTitle(normalized)
}

/** Replaces the suggestions with prebuilt ones (SEARCH_BACKEND=index loads them from the search index). */
export function loadSearchSuggestions(
  suggestions: Iterable<{ normalized: string; display: string; type: 'company' | 'job'; score: number }>,
  spelling: Iterable<{ word: string; score: number }>,
): void {
  searchSuggestionIndex.loadEntries(suggestions, spelling)
}

export function getSearchSuggestionCount(): number {
  return searchSuggestionIndex.getSuggestionCount()
}
