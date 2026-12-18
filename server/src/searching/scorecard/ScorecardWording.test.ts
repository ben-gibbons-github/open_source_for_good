import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { explainScorecard, loadScorecardConfig, SCORE_NAMES, scorecardMatrix, type ScorecardAnswers } from './CompanyScorecard.js'

// The scorecard's words as people see them (the tray, the breakdown) follow the additive, non-punitive model: a neutral
// start, then what each answer earns. No accusation, no verdict, no "lacking": a finding in the sources is named only
// vaguely ("findings noted in research") and the cited source has the details. Checked over every answer the tray can
// show, for every stored employer and edge case in the scoring lock.

const BANNED = new RegExp('\\b(' + [
  'fraud\\w*', 'exploit\\w*', 'harm to children', 'severe cost', 'toxic', 'abus\\w*', 'issues? found', 'lack\\w*', 'fail\\w*',
  'missing', 'unsupported', 'not supported', 'scam\\w*', 'misconduct', 'penalt\\w*', 'red flags?', 'violation\\w*', 'harass\\w*',
  'retaliat\\w*', 'bully\\w*', 'deceptive', 'predatory', 'criminal', 'burnout', 'deaths?', 'negative', 'poor', 'unsafe', 'withheld',
  'unpaid', 'hostile', 'misclassification',
].join('|') + ')\\b', 'i')

// A pure absence statement ("No criminal cases found in web search") accuses no one, whatever it names.
const ABSENCE = /^(?:(?:Bronze|Silver|Gold|Platinum|Titanium) · )?No\b[^.]*\bfound(?: in (?:its job ads or )?web search(?: or the public records checked)?(?: as of [A-Z][a-z]{2} \d{1,2}, \d{4})?)?\.?$/i
const flaggedText = (text: string) => BANNED.test(text) && !ABSENCE.test(text.trim())

const lock = JSON.parse(readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'scoring_lock.json'), 'utf8')) as {
  reference: ScorecardAnswers
  employers: Array<{ name: string; changes: Array<[string, string, unknown]> }>
  generated: Array<{ name: string; changes: Array<[string, string, unknown]> }>
}
const answersOf = (changes: Array<[string, string, unknown]>) => {
  const out: ScorecardAnswers = JSON.parse(JSON.stringify(lock.reference))
  for (const [owner, key, value] of changes) {
    if (owner === 'tags') out.tags = value
    else out[owner] = { ...(out[owner] ?? {}), [key]: value }
  }
  return out
}

describe('Scorecard wording', () => {
  const config = loadScorecardConfig()

  it('names every question and answer without accusations or verdicts', () => {
    const labels = config.labels!
    const words: string[] = [labels.unknown]
    // Scorecard v11's hiding-only questions (kind `context`: a harmful business) are never shown: their words are the model's.
    const hidden = new Set(SCORE_NAMES.flatMap((score) => config.questions[score].filter((question) => question.kind === 'context').map((question) => question.key)))
    for (const [key, question] of Object.entries(labels.questions)) {
      if (hidden.has(key)) continue
      words.push(question.label, question.ask, ...Object.values(question.levels), ...Object.values(question.names ?? {}))
    }
    for (const list of Object.values(labels.lists)) words.push(list.label, list.ask, ...Object.values(list.items))
    for (const number of Object.values(labels.numbers)) words.push(number.label)
    words.push(...Object.values(labels.tags), ...Object.values(config.checks?.sections ?? {}).map((section) => section.label))
    const flagged = words.filter(flaggedText)
    expect(flagged).toEqual([])
  })

  it('says nothing punitive in the tray or the breakdown, and shows no negative numbers', () => {
    const flagged = new Set<string>()
    for (const testCase of [...lock.employers, ...lock.generated]) {
      const answers = answersOf(testCase.changes)
      const matrix = scorecardMatrix(config, answers)
      const explained = explainScorecard(config, answers)
      for (const score of SCORE_NAMES) {
        const m = matrix[score]
        const texts = [...m.notes, ...m.added.map((step) => step.label), ...m.rules.flatMap((rule) => [rule.label, rule.detail]),
          ...explained[score].answers.flatMap((step) => [step.label, step.ask, step.answer, step.checked ?? ''])]
        for (const row of m.rows) {
          texts.push(row.label, row.ask, row.note ?? '')
          for (const option of row.options) {
            texts.push(option.name, option.detail, option.threshold ?? '', option.checked ?? '')
            expect(option.points, `${testCase.name} ${score} ${row.key}`).toBeGreaterThanOrEqual(0)
          }
        }
        expect(m.base, `${testCase.name} ${score}`).toBeGreaterThanOrEqual(0)
        for (const text of texts) if (flaggedText(text)) flagged.add(text)
      }
    }
    expect([...flagged]).toEqual([])
  }, 1_800_000)
})
