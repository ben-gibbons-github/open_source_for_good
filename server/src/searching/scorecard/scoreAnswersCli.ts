// Scores answers exactly as the server publishes them: the citation gate with each prompt's evidence, then the live
// scorecard (prompts/company_ai_v8/scorecard.json). For python/ai_batch.py's review report under scorecard v11, whose
// medals Python's v10 scorer can't read. Read-only: reads {id: {answer, prompt, agency}} from the file given, writes
// {id: {audit, qualityOfLife, impact, penalties, dropped}} beside it (<file>.scores.json).
//
//   npx tsx src/searching/scorecard/scoreAnswersCli.ts <answers.json>
import { readFileSync, writeFileSync } from 'node:fs'
import { evidenceSources, gateAnswers, loadScorecardConfig, scoreScorecard, type ScorecardAnswers } from './CompanyScorecard.js'

const file = process.argv[2]
if (!file) throw new Error('usage: scoreAnswersCli.ts <answers.json>')
const config = loadScorecardConfig()
const given = JSON.parse(readFileSync(file, 'utf8')) as Record<string, { answer: ScorecardAnswers; prompt: string; agency?: boolean }>
const out: Record<string, unknown> = {}
for (const [id, { answer, prompt, agency }] of Object.entries(given)) {
  const evidence = evidenceSources(prompt ?? '')
  const count = evidence.reduce((max, source) => Math.max(max, source.n), 0)
  const { answers, dropped } = gateAnswers(config, answer, count, evidence, new Date(), { agency: Boolean(agency) })
  const scores = scoreScorecard(config, answers)
  out[id] = { audit: scores.audit, qualityOfLife: scores.qualityOfLife, impact: scores.impact, penalties: scores.penalties, dropped }
}
writeFileSync(file.replace(/\.json$/, '') + '.scores.json', JSON.stringify(out))
console.log(`${Object.keys(out).length} scored (scorecard ${config.scorecardVersion})`)
