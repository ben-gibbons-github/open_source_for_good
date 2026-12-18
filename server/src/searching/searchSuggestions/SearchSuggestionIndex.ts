import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { GENERIC_COMPANY_NAMES, STOP_WORDS, type SuggestionStats } from './model.js'
import { compactText, normalizeText, splitTitleWords, titleCaseWord } from './text.js'

const MAX_CORRECTED_WORDS = 6

export class SearchSuggestionIndex {
  private suggestionByNormalized = new Map<string, SuggestionStats>()
  private sortedSuggestions: Array<{
    normalized: string
    /** Letters and digits only ("code.org" -> "codeorg"): matched however the query is spaced. */
    compact: string
    stats: SuggestionStats
    wordCount: number
    length: number
  }> = []
  private spellingCandidateScore = new Map<string, number>()

  private indexedCompanies = new Set<string>()
  private jobEntryCount = 0
  private maxJobEntries = Number.POSITIVE_INFINITY

  rebuildFromJobs(jobs: Iterable<Pick<ScrapedJob, 'name' | 'company_name'>>): void {
    this.beginRebuild()
    for (const job of jobs) {
      this.addJob(job)
    }
    this.finishRebuild()
  }

  /**
   * Starts an incremental rebuild (addJob per job, then finishRebuild). With maxJobEntries, rarely
   * seen job titles and phrases are dropped whenever the job suggestions outgrow it, so a rebuild
   * over millions of postings stays bounded; companies are always kept.
   */
  beginRebuild(options: { maxJobEntries?: number } = {}): void {
    this.suggestionByNormalized.clear()
    this.spellingCandidateScore.clear()
    this.indexedCompanies = new Set<string>()
    this.jobEntryCount = 0
    this.maxJobEntries = options.maxJobEntries ?? Number.POSITIVE_INFINITY
  }

  addJob(job: Pick<ScrapedJob, 'name' | 'company_name'>): void {
    const companyRaw = String(job?.company_name ?? '').trim().replace(/\s+/g, ' ')
    const companyNormalized = normalizeText(companyRaw)
    if (
      companyNormalized.length >= 2
      && !GENERIC_COMPANY_NAMES.has(companyNormalized)
      && !this.indexedCompanies.has(companyNormalized)
    ) {
      this.indexedCompanies.add(companyNormalized)
      this.upsert(companyNormalized, companyRaw, 8, 'company')
      this.addSpellingCandidates(splitTitleWords(companyRaw), 8)
    }

    const titleRaw = String(job?.name ?? '').trim()
    if (!titleRaw) {
      return
    }

    const phraseNormalized = normalizeText(titleRaw)
    if (phraseNormalized.length >= 2) {
      this.upsert(phraseNormalized, titleRaw.replace(/\s+/g, ' '), 6, 'job')
    }

    const words = splitTitleWords(titleRaw)
    this.addSpellingCandidates(words, 1)
    for (let phraseLength = 2; phraseLength < words.length; phraseLength += 1) {
      for (let start = 0; start + phraseLength <= words.length; start += 1) {
        const phraseWords = words.slice(start, start + phraseLength)
        const phraseDisplay = phraseWords.join(' ')
        const phraseNormalized = normalizeText(phraseDisplay)
        if (phraseNormalized.length >= 2) {
          this.upsert(phraseNormalized, phraseDisplay, 2, 'job')
        }
      }
    }

    for (const word of words) {
      const normalizedWord = normalizeText(word)
      if (normalizedWord.length < 2 || STOP_WORDS.has(normalizedWord)) {
        continue
      }

      this.upsert(normalizedWord, titleCaseWord(normalizedWord), 1, 'job')
    }

    if (this.jobEntryCount > this.maxJobEntries) {
      this.pruneRareJobEntries()
    }
  }

  finishRebuild(): void {
    this.indexedCompanies = new Set<string>()
    this.sortedSuggestions = Array.from(this.suggestionByNormalized.entries())
      .map(([key, stats]) => {
        const normalized = key.slice(key.indexOf(':') + 1)
        return {
          normalized,
          compact: compactText(normalized),
          stats,
          wordCount: normalized.split(/\s+/).filter(Boolean).length,
          length: normalized.length,
        }
      })
      .sort((a, b) => (
        a.wordCount - b.wordCount
        || b.stats.score - a.stats.score
        || a.length - b.length
        || a.normalized.localeCompare(b.normalized)
      ))
  }

  // Lossy counting: drop job suggestions (and spelling words) below a score floor that doubles until
  // the job suggestions are back under half the cap. Frequent titles keep accumulating afterwards.
  private pruneRareJobEntries(): void {
    let floor = 12
    while (this.jobEntryCount > this.maxJobEntries / 2) {
      for (const [key, stats] of this.suggestionByNormalized) {
        if (stats.type === 'job' && stats.score < floor) {
          this.suggestionByNormalized.delete(key)
          this.jobEntryCount -= 1
        }
      }
      for (const [word, score] of this.spellingCandidateScore) {
        if (score < floor) {
          this.spellingCandidateScore.delete(word)
        }
      }
      floor *= 2
    }
  }

  /** Every suggestion and spelling word with its score (to store the index and load it elsewhere). */
  exportEntries(): {
    suggestions: Array<{ normalized: string; display: string; type: 'company' | 'job'; score: number }>
    spelling: Array<{ word: string; score: number }>
  } {
    return {
      suggestions: Array.from(this.suggestionByNormalized.entries(), ([key, stats]) => ({
        normalized: key.slice(key.indexOf(':') + 1),
        display: stats.display,
        type: stats.type,
        score: stats.score,
      })),
      spelling: Array.from(this.spellingCandidateScore.entries(), ([word, score]) => ({ word, score })),
    }
  }

  /** Replaces the index with stored entries (see exportEntries). */
  loadEntries(
    suggestions: Iterable<{ normalized: string; display: string; type: 'company' | 'job'; score: number }>,
    spelling: Iterable<{ word: string; score: number }>,
  ): void {
    this.beginRebuild()
    for (const entry of suggestions) {
      this.suggestionByNormalized.set(`${entry.type}:${entry.normalized}`, { display: entry.display, score: entry.score, type: entry.type })
    }
    for (const entry of spelling) {
      this.spellingCandidateScore.set(entry.word, entry.score)
    }
    this.finishRebuild()
  }

  /** A job title exactly as the index holds it (normalizeText of the title), or undefined. */
  jobTitle(normalized: string): { display: string; score: number } | undefined {
    const stats = this.suggestionByNormalized.get(`job:${normalized}`)
    return stats ? { display: stats.display, score: stats.score } : undefined
  }

  suggest(query: string, limit = 8): string[] {
    return this.suggestOptions(query, limit).map((entry) => entry.value)
  }

  suggestOptions(query: string, limit = 8): Array<{ value: string; type: 'company' | 'job' }> {
    const normalizedQuery = normalizeText(query)
    if (normalizedQuery.length < 2) {
      return []
    }

    const directMatches = this.rankSuggestions(normalizedQuery, limit)
    if (directMatches.length > 0) {
      return directMatches
    }

    // Each word corrected is a pass over every spelling candidate: the first few words only (2026-10-06 security audit).
    const correctedQuery = normalizedQuery
      .split(' ')
      .map((word, index) => (index < MAX_CORRECTED_WORDS ? this.correctWord(word) : word))
      .join(' ')
    if (correctedQuery === normalizedQuery) {
      return []
    }

    return this.rankSuggestions(correctedQuery, limit)
  }

  private rankSuggestions(normalizedQuery: string, limit: number): Array<{ value: string; type: 'company' | 'job' }> {
    const matches: Array<{ value: string; type: 'company' | 'job' }> = []
    const resultLimit = Math.max(1, limit)

    // "code org", "codeorg" and "code.org" all find "Code.org" (and "codeorg"): spaces and punctuation aside.
    const compactQuery = compactText(normalizedQuery)
    for (const { normalized, compact, stats } of this.sortedSuggestions) {
      if (
        !normalized.startsWith(normalizedQuery)
        && !normalized.includes(` ${normalizedQuery}`)
        && !(compactQuery.length >= 3 && compact.startsWith(compactQuery))
      ) {
        continue
      }

      matches.push({ value: stats.display, type: stats.type })
      if (matches.length >= resultLimit) {
        break
      }
    }

    return matches
  }

  private addSpellingCandidates(words: string[], scoreDelta: number): void {
    for (const word of words) {
      const normalizedWord = normalizeText(word)
      if (normalizedWord.length < 3 || STOP_WORDS.has(normalizedWord)) {
        continue
      }
      this.spellingCandidateScore.set(
        normalizedWord,
        (this.spellingCandidateScore.get(normalizedWord) ?? 0) + scoreDelta,
      )
    }
  }

  private correctWord(word: string): string {
    if (word.length < 3 || this.spellingCandidateScore.has(word)) {
      return word
    }

    const maxDistance = word.length >= 9 ? 3 : word.length >= 5 ? 2 : 1
    let bestWord = word
    let bestDistance = maxDistance + 1
    let bestScore = -1

    for (const [candidate, score] of this.spellingCandidateScore) {
      if (Math.abs(candidate.length - word.length) > maxDistance) {
        continue
      }
      const distance = damerauLevenshteinDistance(word, candidate, maxDistance)
      if (distance < bestDistance || (distance === bestDistance && score > bestScore)) {
        bestWord = candidate
        bestDistance = distance
        bestScore = score
      }
    }

    return bestDistance <= maxDistance ? bestWord : word
  }

  getSuggestionCount(): number {
    return this.suggestionByNormalized.size
  }

  private upsert(normalized: string, display: string, scoreDelta: number, type: 'company' | 'job'): void {
    const key = `${type}:${normalized}`
    const existing = this.suggestionByNormalized.get(key)
    if (existing) {
      existing.score += scoreDelta
      return
    }

    this.suggestionByNormalized.set(key, {
      display,
      score: scoreDelta,
      type,
    })
    if (type === 'job') {
      this.jobEntryCount += 1
    }
  }
}

function damerauLevenshteinDistance(left: string, right: string, maxDistance: number): number {
  const previousPrevious = new Array<number>(right.length + 1).fill(0)
  let previous = Array.from({ length: right.length + 1 }, (_, index) => index)

  for (let leftIndex = 1; leftIndex <= left.length; leftIndex += 1) {
    const current = new Array<number>(right.length + 1).fill(0)
    current[0] = leftIndex
    let rowMinimum = current[0]

    for (let rightIndex = 1; rightIndex <= right.length; rightIndex += 1) {
      const substitutionCost = left[leftIndex - 1] === right[rightIndex - 1] ? 0 : 1
      current[rightIndex] = Math.min(
        current[rightIndex - 1] + 1,
        previous[rightIndex] + 1,
        previous[rightIndex - 1] + substitutionCost,
      )

      if (
        leftIndex > 1
        && rightIndex > 1
        && left[leftIndex - 1] === right[rightIndex - 2]
        && left[leftIndex - 2] === right[rightIndex - 1]
      ) {
        current[rightIndex] = Math.min(current[rightIndex], previousPrevious[rightIndex - 2] + 1)
      }
      rowMinimum = Math.min(rowMinimum, current[rightIndex])
    }

    if (rowMinimum > maxDistance) {
      return maxDistance + 1
    }
    previousPrevious.splice(0, previousPrevious.length, ...previous)
    previous = current
  }

  return previous[right.length]
}
