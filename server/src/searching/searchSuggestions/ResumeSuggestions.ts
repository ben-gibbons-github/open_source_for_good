// Searches to start from, built from the visitor's résumé (the owner, 2026-10-16: "starting suggestions for the search
// popover ... built off of the user's uploaded resume"; 2026-10-17: "improve resume based suggestions"). Until 2026-10-17
// they were the résumé's best title words and the commonest titles starting with each ("prn", "nurse", "rn", "nurse
// practitioner" for a staff nurse). Now, first: job titles the résumé itself names ("Registered Nurse", "Charge Nurse"),
// found by looking up its 2- to 4-word runs among the job titles the index holds, kept only when they hold one of the
// résumé's title words, never starting or ending on a joining word, and ranked up when they end on one ("Charge Nurse");
// then the commonest titles starting with a title word, kept only when every word of them is in the résumé; then the best
// three title words (4+ letters). Measured on the résumé yardstick (python/experiments/tools/resume_eval_resumes.json)
// by tools/resume_suggestions_eval.mts.

export type TitleLookup = (normalized: string) => { display: string; score: number } | undefined
export type Completions = (word: string) => string[]

/** Titles held by fewer jobs than this are too rare to start a search from. */
const MIN_JOBS = 20
const MAX_LINES = 400

// Words a résumé's runs can't stand on: a title needs a word of the résumé's own trade.
// A run can't start or end on a joining word ("Engineer with", "and Receiving").
const JOINERS = new Set(['and', 'with', 'for', 'in', 'on', 'of', 'the', 'a', 'an', 'to', 'at', 'or', 'by', 'as', 'from', '&', 'und', 'et', 'de'])
const SPLIT = /[\s,;:|•·▪●◦–—()[\]{}"“”]+/u
const trimToken = (token: string) => token.toLowerCase().replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}+#]+$/gu, '')

interface Candidate { display: string; jobs: number; hits: number; firstLine: number; shortLine: boolean; endsOnTitle: boolean }

/** The job titles the résumé names, best first. */
export function resumeTitlePhrases(text: string, lookup: TitleLookup, titleWords: ReadonlySet<string>, limit = 8): string[] {
  const lines = text.split(/\r?\n|(?<=[.!?])\s+/).slice(0, MAX_LINES)
  const found = new Map<string, Candidate>()
  lines.forEach((line, lineIndex) => {
    const tokens = line.split(SPLIT).map(trimToken).filter(Boolean)
    const shortLine = tokens.length <= 8
    for (let size = 4; size >= 2; size--) {
      for (let at = 0; at + size <= tokens.length; at++) {
        const words = tokens.slice(at, at + size)
        if (!words.some((word) => titleWords.has(word)) || JOINERS.has(words[0]) || JOINERS.has(words[size - 1])) continue
        const key = words.join(' ')
        const hit = lookup(key)
        if (!hit || hit.score < MIN_JOBS) continue
        const seen = found.get(key)
        if (seen) {
          seen.hits++
          seen.shortLine ||= shortLine
        } else {
          found.set(key, { display: hit.display, jobs: hit.score, hits: 1, firstLine: lineIndex, shortLine, endsOnTitle: titleWords.has(words[size - 1]) })
        }
      }
    }
  })
  const early = Math.max(3, lines.length * 0.15)
  const ranked = [...found.entries()]
    .map(([key, c]) => [key, c, Math.min(c.hits, 3) * Math.log(1 + c.jobs) * (c.shortLine ? 1.5 : 1) * (c.firstLine < early ? 1.3 : 1) * (c.endsOnTitle ? 2.5 : 1)] as const)
    .sort((a, b) => b[2] - a[2])
  const out: string[] = []
  const chosen: string[] = []
  for (const [key, c] of ranked) {
    if (out.length >= limit) break
    // One of "registered nurse" and "registered nurse rn": the better ranked.
    if (chosen.some((other) => other.includes(key) || key.includes(other))) continue
    chosen.push(key)
    out.push(c.display)
  }
  return out
}

/** The suggestions: titles the résumé names, titles starting with its title words that it fully holds, then those words. */
export function buildResumeSuggestions(
  text: string,
  titleWords: string[],
  lookup: TitleLookup,
  completions: Completions,
  limit = 8,
): string[] {
  const resumeTokens = new Set(text.split(SPLIT).map(trimToken).filter(Boolean))
  const out: string[] = []
  const seen = new Set<string>()
  // One title a set of words: "Journeyman Electrician" and "Electrician Journeyman" are the same search.
  const add = (value: string) => {
    const key = value.split(SPLIT).map(trimToken).filter(Boolean).sort().join(' ')
    if (key === '' || seen.has(key) || out.length >= limit) return
    seen.add(key)
    out.push(value.trim())
  }
  for (const phrase of resumeTitlePhrases(text, lookup, new Set(titleWords), limit)) add(phrase)
  for (const word of titleWords) {
    for (const title of completions(word)) {
      const words = title.split(SPLIT).map(trimToken).filter(Boolean)
      if (words.length >= 2 && words.every((w) => resumeTokens.has(w)) && !JOINERS.has(words[0]) && !JOINERS.has(words[words.length - 1])) add(title)
    }
  }
  // Then the best title words themselves, at most three ("rn", "prn": under 4 letters, too short to read as a search).
  for (const word of titleWords.slice(0, 3)) {
    if (word.length >= 4) add(lookup(word)?.display ?? word.charAt(0).toUpperCase() + word.slice(1))
  }
  return out
}
