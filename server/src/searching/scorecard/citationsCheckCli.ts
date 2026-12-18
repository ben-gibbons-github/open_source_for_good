// Checks the scorecard tray's citations for one employer, read-only: its latest published answer is gated and laid out as
// the tray serves it (CompanyScorecard.scorecardMatrix, Citations.withCitationContext), with the sources saved as they are
// since 2026-10-05 (withExcerpts), and every answered category's citations must carry a link, an excerpt, the search
// behind it and the research's day. Nothing is written.
//
//   npx tsx src/searching/scorecard/citationsCheckCli.ts clickhouse
import { DatabaseSync } from 'node:sqlite'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { citationPassages, claimQuotes, researchDay, withCitationContext, withPassages } from './Citations.js'
import { evidenceSources, gateAnswers, loadScorecardConfig, SCORE_NAMES, scorecardMatrix, withExcerpts, type ScorecardAnswers } from './CompanyScorecard.js'

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const DB_FILE = process.env.SCRAPED_JOBS_DB ?? path.join(moduleDir, '..', '..', '..', 'cache', 'scraped_jobs.sqlite')
const key = (process.argv[2] ?? '').trim().toLowerCase()
if (!key) {
  console.log('usage: npx tsx src/searching/scorecard/citationsCheckCli.ts <employer key>')
  process.exit(1)
}

const db = new DatabaseSync(DB_FILE, { readOnly: true })
const row = db.prepare(`SELECT employer_name, prompt, answer, answered_at_ms FROM ai_batch_items
  WHERE task = 'company-ai' AND key = ? AND answer IS NOT NULL AND applied_at_ms > 0 ORDER BY answered_at_ms DESC LIMIT 1`).get(key) as
  { employer_name: string; prompt: string; answer: string; answered_at_ms: number } | undefined
if (!row) {
  console.log(`No published answer for "${key}".`)
  process.exit(1)
}
const config = loadScorecardConfig()
const sources = withExcerpts(evidenceSources(row.prompt), row.prompt)
const rubric = (JSON.parse(row.answer) as { rubric?: ScorecardAnswers }).rubric ?? {}
const evidenceCount = sources.reduce((max, source) => Math.max(max, source.n), 0)
const { answers } = gateAnswers(config, rubric, evidenceCount, sources)
const day = researchDay(key, db) ?? new Date(row.answered_at_ms).toISOString().slice(0, 10)
const passages = citationPassages(config, answers, row.prompt)
const matrix = withCitationContext(withPassages(scorecardMatrix(config, answers, sources), passages, claimQuotes(key)), row.employer_name, day)

let cited = 0
const problems: string[] = []
const kinds: Record<string, number> = { checked: 0, matched: 0, opening: 0 }
for (const score of SCORE_NAMES) {
  for (const question of matrix[score].rows) {
    for (const option of question.options.filter((option) => option.chosen && option.sources?.length)) {
      cited += 1
      for (const source of option.sources ?? []) {
        const missing = [!/^https?:\/\//.test(source.url) && 'link', !source.excerpt && 'excerpt', !source.search?.length && 'search', !source.retrieved && 'retrieved']
          .filter(Boolean)
        if (missing.length) problems.push(`${score} ${question.key}: [${source.n}] ${source.domain} without ${missing.join(', ')}`)
        kinds[source.passageKind ?? 'opening'] += 1
      }
      const first = option.sources![0]
      console.log(`${score} ${question.label}: ${option.name}\n  [${first.n}] ${first.domain} (${first.retrieved}; search: ${first.search?.[0] ?? '-'})\n` +
        `  ${first.passageKind ?? 'opening'} > ${first.passage ?? first.excerpt}`)
    }
  }
}
console.log(`\nPassages: ${kinds.checked} checked by the claim checker, ${kinds.matched} matched to the answer, ${kinds.opening} the source's opening only.`)
console.log(`${row.employer_name}: ${cited} answered categories with citations; ${problems.length ? `${problems.length} citation(s) incomplete:\n${problems.join('\n')}` : 'every citation has a link, an excerpt, its search and the research day.'}`)
process.exit(problems.length ? 1 : 0)
