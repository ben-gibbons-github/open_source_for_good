import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { cleanCitations, evidenceSources, explainScorecard, gateAnswers, loadScorecardConfig, MEDALS, normalizeAnswers, readsAnswers, referenceAnswers, researchChecks, SCORE_NAMES, scoreScorecard, scorecardConfigFor, scorecardMatrix } from './CompanyScorecard.js'

// Scorecard v10's rules, on its config and golden fixture as they were when v11 replaced it (2026-10-07: prompts/company_ai_v10/,
// v10_parity.json); Org Health and Quality of Life keep them under v11. The live scorecard's golden answers: the last test.
const here = path.dirname(fileURLToPath(import.meta.url))
const fixture = JSON.parse(readFileSync(path.join(here, 'v10_parity.json'), 'utf8')) as {
  cases: Array<{ employer: string; evidenceCount: number; rubric: Record<string, unknown>; expected: Record<string, any> }>
  /** Scorecard v6: published answers with their (trimmed) evidence and whether the employer is an agency, scored on evidenceToday. */
  evidenceToday?: string
  evidenceCases?: Array<{ employer: string; prompt: string; rubric: Record<string, unknown>; context: { agency: boolean }; expected: Record<string, any> }>
}

describe('CompanyScorecard', () => {
  const config = scorecardConfigFor('v10')!

  it('scores golden answers exactly as the Python scorecard does', () => {
    expect(fixture.cases.length).toBeGreaterThan(20)
    for (const testCase of fixture.cases) {
      const { answers, dropped } = gateAnswers(config, testCase.rubric, testCase.evidenceCount)
      const scores = scoreScorecard(config, answers)
      const label = testCase.employer
      expect(dropped, label).toBe(testCase.expected.dropped)
      expect(scores.audit, label).toBeCloseTo(testCase.expected.audit, 6)
      expect(scores.impact, label).toBeCloseTo(testCase.expected.impact, 6)
      expect(scores.qualityOfLife, label).toBeCloseTo(testCase.expected.qualityOfLife, 6)
      expect(scores.auditLimited, label).toBe(testCase.expected.auditLimited)
      expect(scores.qualityOfLifeLimited, label).toBe(testCase.expected.qualityOfLifeLimited)
      expect(scores.penalties, label).toEqual(testCase.expected.penalties)
    }
  })

  it('scores answers with their evidence exactly as Python does: review pages and counts, own sites, registers, agencies', () => {
    if (!config.reviewEvidence) return
    const cases = fixture.evidenceCases ?? []
    expect(cases.length).toBeGreaterThan(10)
    const today = new Date(`${fixture.evidenceToday}T12:00:00Z`)
    for (const testCase of cases) {
      const sources = evidenceSources(testCase.prompt, today)
      const count = sources.reduce((max, source) => Math.max(max, source.n), 0)
      const { answers, dropped } = gateAnswers(config, testCase.rubric, count, sources, today, testCase.context)
      const scores = scoreScorecard(config, answers)
      const label = testCase.employer
      expect(dropped, label).toBe(testCase.expected.dropped)
      expect(answers.qualityOfLife.review_counts ?? null, label).toEqual(testCase.expected.reviewCounts ?? null)
      expect(answers.impact.impact_area, label).toBe(testCase.expected.impactArea)
      expect(scores.audit, label).toBeCloseTo(testCase.expected.audit, 6)
      expect(scores.impact, label).toBeCloseTo(testCase.expected.impact, 6)
      expect(scores.qualityOfLife, label).toBeCloseTo(testCase.expected.qualityOfLife, 6)
      expect(scores.penalties, label).toEqual(testCase.expected.penalties)
    }
  })

  it("explains each score as a sum that adds up to it: the starting score, each question's share, then a floor's lift", () => {
    for (const testCase of fixture.cases) {
      const { answers } = gateAnswers(config, testCase.rubric, testCase.evidenceCount)
      const explained = explainScorecard(config, answers)
      for (const score of SCORE_NAMES) {
        const e = explained[score]
        const total = e.base + e.answers.reduce((sum, step) => sum + step.points, 0) + e.added.reduce((sum, step) => sum + step.points, 0)
        expect(Math.abs(total - e.final), `${testCase.employer} ${score}`).toBeLessThan(1e-9)
        expect(e.final).toBeCloseTo(testCase.expected[score], 6)
        expect(e.answers.every((step) => step.label && step.answer)).toBe(true)
      }
    }
    // Answers read as words, not keys.
    const { answers } = gateAnswers(config, fixture.cases[0].rubric, fixture.cases[0].evidenceCount)
    const quality = explainScorecard(config, answers).qualityOfLife.answers
    expect(quality.find((step) => step.key === 'compensation_transparency')?.label).toBe('Pay Transparency')
  })

  it("lays out every answer each question could have had: this employer's gives its points and its score", () => {
    for (const testCase of fixture.cases) {
      const { answers } = gateAnswers(config, testCase.rubric, testCase.evidenceCount)
      const scored = scoreScorecard(config, answers)
      const matrix = scorecardMatrix(config, answers)
      for (const score of SCORE_NAMES) {
        const label = `${testCase.employer} ${score}`
        const m = matrix[score]
        // Every step of the breakdown has its row (a list with nothing found and nothing that counts may have none).
        const rowKeys = new Set(m.rows.map((row) => row.key))
        for (const step of m.answers) {
          if (!rowKeys.has(step.key)) expect(Math.abs(step.points), `${label} ${step.key}`).toBeLessThan(0.05)
        }
        for (const row of m.rows) {
          if (row.kind === 'list') {
            // The items found add up to the row's points (the rest are absent, a little below the typical employer).
            expect(row.options.every((option) => option.score === undefined || Number.isFinite(option.score)), label).toBe(true)
            continue
          }
          const chosen = row.options.filter((option) => option.chosen)
          expect(chosen.length, `${label} ${row.key}`).toBe(1)
          expect(chosen[0].points, `${label} ${row.key}`).toBeCloseTo(row.points, 6)
          if (chosen[0].score !== undefined) expect(chosen[0].score, `${label} ${row.key}`).toBeCloseTo(scored[score], 6)
        }
        // Each full-credit bonus that's not yet complete is marked, one per question (or pair of questions).
        const applied = m.rules.filter((rule) => rule.kind === 'flag' && rule.applied)
        // A red flag the seriousness lightened carries it in its label: 'serious legal matter reported ... (a paperwork or procedural matter)'.
        const own = config.penalties.filter((p) => p.score === score && scored.penalties.some((shown) => shown === p.label || shown.startsWith(`${p.label} (`)))
        expect(applied.length, label).toBe(new Set(own.map((p) => Object.keys(p.when).join('+'))).size)
        for (const rule of applied) expect(rule.label, label).toMatch(/^Full-credit bonus: /)
      }
    }
  }, 60_000)   // 9.101.1: the tray scores every answer of every question; under a parallel suite it passed 5 s

  it('shows what a rating is worth across its scale, and says when overall sentiment follows the review rating', () => {
    const testCase = fixture.cases.find((c) => typeof (c.rubric as any).qualityOfLife?.review_rating === 'number')!
    const { answers } = gateAnswers(config, testCase.rubric, testCase.evidenceCount)
    const qol = scorecardMatrix(config, answers).qualityOfLife
    const rating = qol.rows.find((row) => row.key === 'review_rating')!
    expect(rating.kind).toBe('number')
    // Highest level first, not covered last; each level shown once, by name.
    expect(rating.options[rating.options.length - 1].value).toBe(config.unknown)
    expect(rating.options[0].name).toBe('Platinum')
    expect(rating.options[0].detail).toBe('Signals of exceptionally positive reviews found in web search')
    expect(rating.options.map((option) => option.name)).toContain('Baseline')
    const names = rating.options.map((option) => option.name)
    expect(new Set(names).size).toBe(names.length)
    expect(rating.options.find((option) => option.chosen)?.value).toBe(String(answers.qualityOfLife.review_rating))
    // A better overall rating never lowers the score.
    const known = rating.options.slice(0, -1)
    for (let i = 1; i < known.length; i++) expect(known[i].score!).toBeLessThanOrEqual(known[i - 1].score! + 1e-9)
    const sentiment = qol.rows.find((row) => row.key === 'overall_sentiment')
    if (sentiment) {
      expect(sentiment.note).toMatch(/review rating/)
      expect(sentiment.options.every((option) => option.score === undefined)).toBe(true)
    }
  })

  it("counts every answer up from its question's lowest answer: the lowest earns 0 and nothing is negative", () => {
    const ordinary = referenceAnswers(config)!
    expect(ordinary).not.toBeNull()
    // The ordinary employer starts where its rules put an employer with the lowest answers (the lift), and an ordinary
    // business doing no harm is lifted to its floor by a line of its own.
    const explained = explainScorecard(config, ordinary)
    expect(explained.audit.base).toBeCloseTo(config.lift.audit ?? 0, 9)
    expect(explained.qualityOfLife.base).toBeCloseTo(config.lift.qualityOfLife ?? 0, 9)
    expect(explained.impact.base).toBeCloseTo(config.lift.impact ?? 0, 9)
    expect(explained.impact.answers.some((step) => step.points > 1)).toBe(true)
    // Then the re-balance (scorecard v10, 2026-10-06) lifts it from 50 to 65 by a line of its own; the sum still adds up.
    expect(explained.impact.added.map((step) => step.label)).toEqual([expect.stringMatching(/^Floor: .* scores at least 50$/), expect.stringMatching(/^Re-balanced: /)])
    expect(explained.impact.final).toBeCloseTo(65, 6)
    const parts = explained.impact.base + explained.impact.answers.reduce((sum, step) => sum + step.points, 0) + explained.impact.added.reduce((sum, step) => sum + step.points, 0)
    expect(parts).toBeCloseTo(explained.impact.final, 9)
    const testCase = fixture.cases[0]
    const matrix = scorecardMatrix(config, gateAnswers(config, testCase.rubric, testCase.evidenceCount).answers)
    for (const score of SCORE_NAMES) {
      for (const row of matrix[score].rows.filter((r) => r.kind === 'choice')) {
        const points = row.options.map((option) => option.points)
        expect(Math.min(...points), `${score} ${row.key}`).toBeGreaterThanOrEqual(0)
        if (matrix[score].final > matrix[score].base + 1e-9) expect(Math.min(...points), `${score} ${row.key}`).toBeLessThan(1e-9)
        // Each question's ordinary answer is still marked in the tray.
        if (config.reference!.questions[row.key] !== undefined) expect(row.options.filter((option) => option.reference).length, `${score} ${row.key}`).toBe(1)
      }
    }
  })

  it('awards medals in order down every row (Platinum to Baseline), and counts what the employer earned', () => {
    for (const testCase of fixture.cases) {
      const matrix = scorecardMatrix(config, gateAnswers(config, testCase.rubric, testCase.evidenceCount).answers)
      for (const score of SCORE_NAMES) {
        const m = matrix[score]
        let earned = 0
        let max = 0
        for (const row of m.rows.filter((r) => r.kind !== 'list' && r.options.some((o) => o.medal !== undefined))) {
          const medals = row.options.filter((o) => o.medal !== undefined).map((o) => o.medal!)
          for (let i = 1; i < medals.length; i++) expect(medals[i], `${testCase.employer} ${row.key}`).toBeLessThanOrEqual(medals[i - 1])
          expect(Math.min(...medals), `${testCase.employer} ${row.key}`).toBe(0)
          for (const option of row.options.filter((o) => o.medal !== undefined)) expect(option.name).toBe(MEDALS[option.medal!])
          const chosen = row.options.find((o) => o.chosen)
          if (chosen?.medal !== undefined) { earned += chosen.medal; max += Math.max(...medals) }
        }
        expect(m.medals, `${testCase.employer} ${score}`).toMatchObject({ earned, max })
        expect(m.medals.earned).toBeLessThanOrEqual(m.medals.max)
      }
    }
 }, 180_000)

  it('gives a not-found answer the same points as the ordinary one, when it gives the same score', () => {
    const { answers } = gateAnswers(config, fixture.cases[0].rubric, fixture.cases[0].evidenceCount)
    const matrix = scorecardMatrix(config, answers)
    let compared = 0
    for (const score of SCORE_NAMES) {
      for (const row of matrix[score].rows.filter((r) => r.kind !== 'list')) {
        const notFound = row.options.find((option) => option.value === config.unknown)
        const ordinary = row.options.find((option) => option.reference)
        // Not found can still change the score (a missing review rating leaves overall sentiment to the model).
        if (!notFound || !ordinary || Math.abs((notFound.score ?? 0) - (ordinary.score ?? 0)) > 1e-9) continue
        expect(notFound.points, `${score} ${row.key}`).toBeCloseTo(ordinary.points, 9)
        compared += 1
      }
    }
    expect(compared).toBeGreaterThan(10)
  })

  it("counts a mission's reach only as far as the mission is central", () => {
    const ordinary = referenceAnswers(config)!
    const withImpact = (changes: Record<string, string>) => ({ ...ordinary, impact: { ...ordinary.impact, ...changes } })
    const noMission = (reach: string) => scoreScorecard(config, withImpact({ scale_of_reach: reach })).impact
    expect(noMission('very_large')).toBeCloseTo(noMission('none'), 9)
    const mission = { impact_area: 'health_and_medical', mission_first: 'mission_first' }
    const withCentrality = (centrality: string, reach: string) =>
      scoreScorecard(config, withImpact({ ...mission, mission_centrality: centrality, scale_of_reach: reach })).impact
    const gain = (centrality: string) => withCentrality(centrality, 'very_large') - withCentrality(centrality, 'none')
    expect(gain('core_mission')).toBeGreaterThan(gain('side_program'))
    expect(gain('side_program')).toBeGreaterThan(0)
  })

  it("counts a question the answers predate as its ordinary answer, so answers stored before it keep their floor", () => {
    const ordinary = referenceAnswers(config)!
    const key = 'harm_to_people_served'
    const stored = { ...ordinary, impact: Object.fromEntries(Object.entries(ordinary.impact ?? {}).filter(([k]) => k !== key)) }
    expect(scoreScorecard(config, stored).impact).toBeCloseTo(scoreScorecard(config, ordinary).impact, 9)
    expect(scoreScorecard(config, ordinary).impact).toBeGreaterThanOrEqual(50)
    // Serious harm to the people it serves lifts the floor and takes its share.
    const serious = { ...ordinary, impact: { ...ordinary.impact, [key]: 'serious' } }
    expect(scoreScorecard(config, serious).impact).toBeLessThan(50)
    expect(scoreScorecard(config, serious).penalties).toContain('serious safety matters involving people served reported')
  })

  it('links every answer to its cited source, findings included, and an uncited answer to the source of the answer it builds on', () => {
    let own = 0
    let via = 0
    let findings = 0
    for (const testCase of fixture.cases) {
      const { answers } = gateAnswers(config, testCase.rubric, testCase.evidenceCount)
      const evidence = Array.from({ length: testCase.evidenceCount }, (_, i) => ({ n: i + 1, domain: `source${i + 1}.org`, date: '', title: `Source ${i + 1}`, url: `https://source${i + 1}.org/` }))
      const matrix = scorecardMatrix(config, answers, evidence)
      for (const score of SCORE_NAMES) {
        for (const row of matrix[score].rows.filter((r) => r.kind === 'choice')) {
          const chosen = row.options.find((o) => o.chosen)
          if (!chosen || chosen.value === config.unknown) continue
          const owner = SCORE_NAMES.find((name) => config.questions[name].some((q) => q.key === row.key))!
          const cited = answers[owner]?.[`${row.key}${config.sourceSuffix}`]
          if (typeof cited === 'number' && cited >= 1 && cited <= testCase.evidenceCount) {
            // Its own source, whatever it earns.
            expect(chosen.sources?.map((source) => source.n), `${testCase.employer} ${row.key}`).toEqual([cited])
            own += 1
            const ordinary = row.options.find((o) => o.reference)
            if (ordinary && chosen.points < ordinary.points - 1e-9) findings += 1
          } else if (chosen.sources?.length) {
            // No source of its own: the source of the answer it builds on, named.
            expect(config.relatedSources?.[row.key], `${testCase.employer} ${row.key}`).toBeDefined()
            expect(chosen.sources.every((source) => source.via), `${testCase.employer} ${row.key}`).toBe(true)
            via += 1
          }
        }
        // A full-credit bonus that applies points at the sources of the answers behind it.
        for (const rule of matrix[score].rules) if (rule.kind === 'flag' && !rule.applied) expect(rule.sources, `${testCase.employer} ${rule.label}`).toBeUndefined()
      }
    }
    expect(own).toBeGreaterThan(10)
    expect(via).toBeGreaterThan(5)
    expect(findings).toBeGreaterThan(0)
  }, 180_000)

  it('never lets a serious finding raise a score: it takes its share of the score above the floor', () => {
    for (const testCase of fixture.cases) {
      const { answers } = gateAnswers(config, testCase.rubric, testCase.evidenceCount)
      const withFindings = scoreScorecard(config, answers)
      const without = scoreScorecard({ ...config, penalties: [] }, answers)
      for (const score of SCORE_NAMES) {
        expect(withFindings[score], `${testCase.employer} ${score}`).toBeLessThanOrEqual(without[score] + 1e-9)
        if (without[score] >= config.scoreFloor) expect(withFindings[score]).toBeGreaterThanOrEqual(config.scoreFloor - 1e-9)
      }
    }
  })

  it('says what the research checked behind an answer that found nothing, and lists every source behind a score', () => {
    const prompt = ['## Research evidence', 'intro', '### Public records (government and nonprofit data)', '(nothing found under this name in the public records checked)',
      '### Lawsuits, layoffs and controversies', '[4] news.org: A suit <https://news.org/a>', '[5] court.gov: Filing <https://court.gov/b>', '### Mission and real-world impact',
      '(no relevant public results found)', '', '## Output'].join('\n')
    const counts = researchChecks(prompt)
    expect(counts).toEqual({ 'Public records (government and nonprofit data)': 0, 'Lawsuits, layoffs and controversies': 2, 'Mission and real-world impact': 0 })
    const ordinary = referenceAnswers(config)!
    const step = explainScorecard(config, ordinary, [], counts).audit.answers.find((s) => s.key === 'legal_severity')!
    expect(step.checked).toMatch(/^Checked web search for its legal, regulatory.* \(2 results\) and SEC EDGAR.* \(0 results\): nothing found\.$/)
    const testCase = fixture.cases.find((c) => (c.rubric as any).audit?.legal_severity_source)!
    const { answers } = gateAnswers(config, testCase.rubric, testCase.evidenceCount)
    const evidence = Array.from({ length: testCase.evidenceCount }, (_, i) => ({ n: i + 1, domain: `s${i + 1}.org`, date: '', title: `S${i + 1}`, url: `https://s${i + 1}.org/` }))
    const audit = explainScorecard(config, answers, evidence).audit
    const fromSteps = new Set(audit.answers.flatMap((s) => s.sources ?? []).map((source) => source.n))
    expect(new Set(audit.sources?.map((source) => source.n))).toEqual(fromSteps)
  })

  it("drops an ownership change whose cited source is older than its window, counts issues however old, and reads public records as sources", () => {
    const answers = {
      audit: { ownership_changes: 'private_equity_rollup', ownership_changes_source: 2, layoffs: 'significant', layoffs_source: 2, legal_severity: 'none_found' },
      qualityOfLife: {}, impact: {},
    }
    const evidence = (date: string) => [{ n: 1, domain: 'a.org', date: '', title: 'A', url: '' }, { n: 2, domain: 'news.org', date, title: 'Bought and cut', url: 'https://news.org/' }]
    const today = new Date(Date.UTC(2026, 9, 1))
    expect(config.dateWindows).toEqual({ ownership_changes: 3 })
    expect(gateAnswers(config, answers, 2, evidence('2019-05-01'), today).answers.audit.ownership_changes).toBe('unknown')
    expect(gateAnswers(config, answers, 2, evidence('2025-05-01'), today).answers.audit.ownership_changes).toBe('private_equity_rollup')
    // Undated sources are taken as they are.
    expect(gateAnswers(config, answers, 2, evidence(''), today).answers.audit.ownership_changes).toBe('private_equity_rollup')
    // v6 (the user's call, 2026-10-03): an issue counts if it happened, whenever it happened.
    expect(gateAnswers(config, answers, 2, evidence('2019-05-01'), today).answers.audit.layoffs).toBe('significant')
    // Numbered public records are evidence items like any search result.
    const prompt = ['## Research evidence', '### Public records (government and nonprofit data)',
      '[3] sec.gov: SEC: Acme (CIK 123) filed 5 report(s) since 2021. <https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000000123>',
      '### What the employer is', '[1] acme.com: Acme <https://acme.com/>', '[2] news.org, 2025-05-01: Layoffs <https://news.org/>'].join('\n')
    expect(evidenceSources(prompt).map((source) => [source.n, source.domain])).toEqual([[3, 'sec.gov'], [1, 'acme.com'], [2, 'news.org']])
  })

  it('reads older answers through v7\'s folds, and moves tenure into the themes (python/tests/test_scorecard_v7.py)', () => {
    const qol = (answers: Record<string, unknown>) => normalizeAnswers(config, { qualityOfLife: answers }).qualityOfLife!
    const folded = qol({ culture: 'respectful', culture_source: 3, management: 'poor', management_source: 4 })
    expect([folded.treatment, folded.treatment_source]).toEqual(['poor', 4])
    // A level above the ordinary one needs a sub-rating behind it (unratedCaps), folded or not.
    expect(qol({ culture: 'very_respectful', culture_source: 3, management: 'supportive', management_source: 4 }).treatment).toBe('mixed')
    expect(qol({ culture: 'very_respectful', culture_source: 3, management: 'supportive', management_source: 4,
      review_numbers_source: 9, rating_culture: 4.3, rating_management: 4.2 }).treatment).toBe('respectful')
    expect(qol({ culture: 'toxic', culture_source: 3 }).treatment).toBe('hostile')
    // Career growth too (2026-10-04 evening): strong only with a career rating behind it.
    expect(qol({ leadership_opportunity: 'strong', leadership_opportunity_source: 6, growth_and_training: 'strong' }).career_growth).toBe('some')
    expect(qol({ leadership_opportunity: 'strong', leadership_opportunity_source: 6, growth_and_training: 'strong',
      review_numbers_source: 9, rating_career: 4.1 }).career_growth).toBe('strong')
    expect(qol({ treatment: 'mixed', treatment_source: 2, culture: 'toxic', culture_source: 3 }).treatment).toBe('mixed')
    expect(qol({ employment_duration: 'high_turnover', employment_duration_source: 5 }).complaint_themes).toEqual([{ item: 'high_turnover', source: 5 }])
    expect(qol({ employment_duration: 'long_tenure', employment_duration_source: 5 }).praise_themes).toEqual([{ item: 'long_tenure', source: 5 }])
  })

  it('sets v7\'s review levels from the page\'s sub-ratings, keeping what a rating can\'t show', () => {
    const qol = (answers: Record<string, unknown>) => normalizeAnswers(config, { qualityOfLife: answers }).qualityOfLife!
    const banded = qol({ review_numbers_source: 9, rating_management: 2.8, rating_culture: 3.0, treatment: 'respectful', treatment_source: 3,
      rating_work_life_balance: 4.1, work_life_balance: 'busy', rating_career: 2.9, career_growth: 'some' })
    expect([banded.treatment, banded.treatment_source, banded.work_life_balance, banded.career_growth]).toEqual(['poor', 9, 'sustainable', 'limited'])
    expect(qol({ review_numbers_source: 9, rating_work_life_balance: 3.5, work_life_balance: 'burnout' }).work_life_balance).toBe('burnout')
    expect(qol({ review_numbers_source: 9, rating_career: 4.4, career_growth: 'very_strong' }).career_growth).toBe('very_strong')
    expect(qol({ review_numbers_source: 9, rating_career: 3.4, career_growth: 'very_strong' }).career_growth).toBe('some')
    // With no sub-rating behind it, a level above the ordinary one counts as the ordinary one (unratedCaps, 2026-10-04);
    // one at or below it stands.
    expect(qol({ treatment: 'respectful', treatment_source: 3 }).treatment).toBe('mixed')
    expect(qol({ treatment: 'very_respectful' }).treatment).toBe('mixed')
    expect(qol({ treatment: 'hostile', treatment_source: 3 }).treatment).toBe('hostile')
    // Work-life balance and career growth too (2026-10-04 evening).
    expect(qol({ work_life_balance: 'sustainable', work_life_balance_source: 5 }).work_life_balance).toBe('busy')
    expect(qol({ work_life_balance: 'heavy', work_life_balance_source: 5 }).work_life_balance).toBe('heavy')
    expect(qol({ career_growth: 'very_strong', career_growth_source: 5 }).career_growth).toBe('some')
  })

  it('makes harm at least minor when a profit-heavy or exploitative practice stands (impliedLevels, guide 5.8)', () => {
    const impact = (answers: Record<string, unknown>) => normalizeAnswers(config, { impact: answers }).impact!
    const raised = impact({ mission_first: 'profit_heavy', mission_first_source: 28, harm: 'none' })
    expect([raised.harm, raised.harm_source]).toEqual(['minor', 28])
    expect(impact({ mission_first: 'profit_heavy', mission_first_source: 28 }).harm).toBe('minor')
    expect(impact({ mission_first: 'profit_heavy', mission_first_source: 28, harm: 'significant', harm_source: 4 }).harm).toBe('significant')
    expect(impact({ mission_first: 'exploitative', harm: 'none' }).harm).toBe('minor')
    expect(impact({ mission_first: 'ordinary_business', harm: 'none' }).harm).toBe('none')
  })

  it('keeps a v7 theme only when it cites a review page or a class action its workers brought', () => {
    const prompt = ['## Research evidence', '### Reviews',
      '[1] indeed.com: Working at Acme: 2,000 Reviews | Indeed.com — Overall rating 3.4 <https://www.indeed.com/cmp/acme/reviews>',
      '[2] miamiherald.com: EEOC discrimination lawsuit vs. Acme — A federal lawsuit says <https://www.miamiherald.com/x>',
      '[3] randstad.com: Acme Agrees to Pay $1.25 Million To Resolve Unpaid Overtime Class Action — text <https://www.randstad.com/x>'].join('\n')
    const answers = { qualityOfLife: { complaint_themes: [{ item: 'low_pay', source: 1 }, { item: 'harassment_or_discrimination', source: 2 }, { item: 'unpaid_overtime', source: 3 }] } }
    const { answers: gated, dropped } = gateAnswers(config, answers, 3, evidenceSources(prompt))
    expect(gated.qualityOfLife.complaint_themes.map((theme: any) => theme.item)).toEqual(['low_pay', 'unpaid_overtime'])
    expect(dropped).toBe(1)
  })

  it('reads answers stored under the scorecard versions it says it reads', () => {
    expect(readsAnswers(config, config.scorecardVersion)).toBe(true)
    for (const version of config.reads ?? []) expect(readsAnswers(config, version)).toBe(true)
    expect(readsAnswers(config, 'v1')).toBe(false)
  })

  it("weighs a big employer's exposure answers for its size, but never its worst conduct", () => {
    const exposure = {
      legal_severity: 'serious', legal_status: 'settled', legal_pattern: 'isolated',
      worker_protection: 'notable', public_controversies: 'major', product_service_health: 'some_problems', identity: 'verified',
    }
    const plain = { ...config, sizeTemper: undefined }
    const answers = (size: string, extra: Record<string, string> = {}) => ({ audit: { ...exposure, ...extra, organisation_size: size } })
    const gain = (size: string, extra: Record<string, string> = {}) => scoreScorecard(config, answers(size, extra)).audit - scoreScorecard(plain, answers(size, extra)).audit
    expect(gain('large_1000_plus')).toBeGreaterThan(gain('medium_100_to_999'))
    expect(gain('medium_100_to_999')).toBeGreaterThan(0)
    expect(gain('small_10_to_99')).toBe(0)
    expect(gain('unknown')).toBe(0)
    expect(scoreScorecard(config, answers('large_1000_plus')).penalties).toEqual(scoreScorecard(plain, answers('large_1000_plus')).penalties)
    // A severe legal issue isn't tempered, nor its status: with no other exposure answers, size buys nothing.
    expect(gain('large_1000_plus', { legal_severity: 'severe', worker_protection: 'none_found', public_controversies: 'none_found', product_service_health: 'normal' })).toBe(0)
    const large = scoreScorecard(config, answers('large_1000_plus'))

    const steps = explainScorecard(config, { audit: { ...exposure, organisation_size: 'large_1000_plus' } }).audit
    expect(steps.notes.some((note) => note.startsWith('Weighed for size (1,000+ staff)'))).toBe(true)
    expect(steps.notes.some((note) => note.startsWith('Full-credit bonus: ') && note.includes('Legal History') && note.includes('(weighed at 50% for its size)'))).toBe(true)
    expect(steps.final).toBeCloseTo(large.audit, 6)
  })

  it('drops uncited claims and resets the legal chain with an uncited legal issue', () => {
    const { answers, dropped } = gateAnswers(config, {
      audit: { legal_severity: 'serious', legal_severity_source: null, legal_status: 'settled', legal_pattern: 'recurring', issue_recency: 'recent_or_ongoing' },
      qualityOfLife: { physical_safety: 'low_risk', management: 'supportive', management_source: 4, complaint_themes: [{ item: 'retaliation', source: 99 }] },
      tags: [{ tag: 'b_corp', source: null }, { tag: 'unionised', source: 3 }],
    }, 10)
    expect(answers.audit.legal_severity).toBe('none_found')
    expect(answers.audit.legal_status).toBe('no_issue')
    expect(answers.audit.legal_pattern).toBe('none')
    expect(answers.qualityOfLife.physical_safety).toBe('low_risk')
    expect(answers.qualityOfLife.management).toBe('supportive')
    expect(answers.qualityOfLife.complaint_themes).toEqual([])
    expect(answers.tags).toEqual([{ tag: 'unionised', source: 3 }])
    expect(dropped).toBe(3)
  })

  it('reads the numbered sources from a prompt and cleans citations to missing ones', () => {
    const prompt = [
      'Some prompt', '## Research evidence', 'intro', '### Employee reviews and workplace',
      '[1] au.seek.com, 2024-05-01: Working at Acme | SEEK — Rated 1.8 <https://au.seek.com/companies/acme/reviews>',
      '[2] acme.org: About Acme — We help people',
    ].join('\n')
    const sources = evidenceSources(prompt)
    expect(sources.map(({ n, domain, date, title, url }) => ({ n, domain, date, title, url }))).toEqual([
      { n: 1, domain: 'au.seek.com', date: '2024-05-01', title: 'Working at Acme | SEEK', url: 'https://au.seek.com/companies/acme/reviews' },
      { n: 2, domain: 'acme.org', date: '', title: 'About Acme', url: '' },
    ])
    // What scorecard v6 reads about each (EvidenceMeta.ts): SEEK's company reviews are an aggregate employee review page.
    expect(sources[0]).toMatchObject({ reviewKind: 'main', reviews: null, own: false, registry: false })
    expect(sources[1]).toMatchObject({ reviewKind: null, datedFromText: false })
    expect(cleanCitations('Rated 1.8 [1, 7]. Unknown [0]. Fine [2].', 2)).toBe('Rated 1.8 [1]. Unknown. Fine [2].')
  })
})

describe('the live scorecard', () => {
  it('scores its golden answers exactly as the Python scorecard does (python/export_scorecard.py, v8_parity.json)', () => {
    // The scorecard itself; 9.18.0's layer on top has its own parity (ScoreLayer.test.ts).
    const config = { ...loadScorecardConfig(), layer: undefined }
    const live = JSON.parse(readFileSync(path.join(here, 'v8_parity.json'), 'utf8')) as { cases: Array<{ employer: string; evidenceCount: number; rubric: Record<string, unknown>; expected: Record<string, any> }> }
    expect(live.cases.length).toBeGreaterThan(20)
    for (const testCase of live.cases) {
      const { answers, dropped } = gateAnswers(config, testCase.rubric, testCase.evidenceCount)
      const scores = scoreScorecard(config, answers)
      expect(dropped, testCase.employer).toBe(testCase.expected.dropped)
      for (const score of SCORE_NAMES) expect(scores[score], `${testCase.employer} ${score}`).toBeCloseTo(testCase.expected[score], 6)
      expect(scores.penalties, testCase.employer).toEqual(testCase.expected.penalties)
    }
  })
})

