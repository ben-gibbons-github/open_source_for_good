import { describe, expect, it } from 'vitest'
import { loadScorecardConfig } from './CompanyScorecard.js'
import { accusatory, COUNTED_CONTEXT, countedLadders, ladderClassifier, ladderLengthCheck, longDescriptionsCheck, medalLadders, medalOrderCheck, oneBaselineCheck, summaryMarkers, typeVectors, uniqueWeightsCheck, worthSomethingCheck, type Ladder } from './MedalPurityGuardrails.js'

const opt = (value: string, medal: number, points: number, extra = {}) => ({ value, name: value, detail: '', threshold: '', medal, points, ...extra })
const ladder = (type: string, options: Ladder['options'], key = 'q'): Ladder => ({ type, part: 'impact', key, label: key, ask: 'a'.repeat(70), options })
const good = [opt('gold', 3, 3), opt('silver', 2, 2), opt('bronze', 1, 1), opt('none_found', 0, 0)]

describe('medal purity checks (in-memory ladders)', () => {
  it('M1 needs exactly one baseline', () => {
    expect(oneBaselineCheck([ladder('a', good)]).check.ok).toBe(true)
    expect(oneBaselineCheck([ladder('a', [opt('gold', 3, 3), opt('x', 1, 1)])]).check.ok).toBe(false)
    expect(oneBaselineCheck([ladder('a', [...good, opt('also', 0, 0)])]).check.ok).toBe(false)
  })
  it('M2 a higher medal never scores lower, half-steps included, baseline lowest', () => {
    expect(medalOrderCheck([ladder('a', good)]).check.ok).toBe(true)
    expect(medalOrderCheck([ladder('a', [opt('gold', 3, 1), opt('silver', 2, 2), opt('none_found', 0, 0)])]).check.ok).toBe(false)
    expect(medalOrderCheck([ladder('a', [opt('silver_2', 2, 1), opt('silver', 2, 2), opt('none_found', 0, 0)])]).check.ok).toBe(false)
    expect(medalOrderCheck([ladder('a', [opt('gold', 3, 3), opt('none_found', 0, 5)])]).check.ok).toBe(false)
  })
  it('M3 reports types with identical weights', () => {
    const r = uniqueWeightsCheck([ladder('a', good), ladder('b', good), ladder('c', [opt('gold', 3, 4), opt('none_found', 0, 0)])])
    expect(r.check.ok).toBe(false)
    expect(r.failing).toEqual([['a = b', 'identical medal weights']])
    expect(typeVectors([ladder('a', good)]).size).toBe(1)
  })
  it('M6 and M12', () => {
    expect(worthSomethingCheck([ladder('a', [opt('gold', 3, 0), opt('none_found', 0, 0)])]).check.ok).toBe(false)
    expect(ladderLengthCheck([ladder('a', good)]).check.ok).toBe(true)
    // the owner's rule: a Baseline plus one medal is 2 levels, so it passes
    expect(ladderLengthCheck([ladder('a', [opt('gold', 3, 3), opt('none_found', 0, 0)])]).check.ok).toBe(true)
    // one level alone fails: a Baseline only, or one medal only
    expect(ladderLengthCheck([ladder('a', [opt('none_found', 0, 0)])]).check.ok).toBe(false)
    expect(ladderLengthCheck([ladder('a', [opt('gold', 3, 3)])]).check.ok).toBe(false)
    expect(ladderLengthCheck([ladder('a', [opt('gold', 3, 3), opt('silver', 2, 2)])]).check.ok).toBe(true)
  })
  it('M1 and M12 count the medal and finding questions, and leave out number bands and context questions', () => {
    const config = loadScorecardConfig()
    const classify = ladderClassifier(config)
    expect(classify('essential_needs')).toBe('medal')
    expect(classify('depth_of_need')).toBe('medal')   // scaledBy: its level scales the medal points
    expect(classify('legal_severity')).toBe('finding')
    expect(classify('posting_legitimacy')).toBe('finding')
    expect(classify('ceo approval')).toBe('number_band')
    expect(classify('posted pay')).toBe('number_band')
    expect(classify('a key the config does not know')).toBe('medal')   // unknown keys stay counted
    const twoBaselines = [opt('none_a', 0, 0), opt('none_b', 0, 0), opt('gold', 3, 3)]
    // context questions are exempt only when the classifier says so (the live config's context questions all earn a medal)
    const context = (key: string) => (key === 'hiring_model' ? 'context' : classify(key))
    expect(oneBaselineCheck([ladder('a', twoBaselines, 'hiring_model')], context).check.ok).toBe(true)
    expect(oneBaselineCheck([ladder('a', twoBaselines, 'essential_needs')], context).check.ok).toBe(false)
    expect(ladderLengthCheck([ladder('a', [opt('gold', 3, 3)], 'ceo approval')], context).check.ok).toBe(true)
    expect(ladderLengthCheck([ladder('a', [opt('gold', 3, 3)], 'legal_severity')], context).check.ok).toBe(false)
    const { counted, exempt } = countedLadders([ladder('a', twoBaselines, 'hiring_model'), ladder('a', twoBaselines, 'ceo approval'), ladder('a', good, 'essential_needs')], context)
    expect(counted.map((l) => l.key)).toEqual(['essential_needs'])
    expect(exempt).toEqual({ number_band: 1, context: 1 })
  })
  it('counts the six context questions the owner named as medals (the owner, 2026-10-25: "Yes, count them as medals")', () => {
    const config = loadScorecardConfig()
    const classify = ladderClassifier(config)
    for (const key of ['care_owners', 'agency_standing', 'change_delivered_per_person', 'early_stage_climate_technology', 'iucn_member_or_red_list_work', 'public_beyond_members']) {
      expect(classify(key), key).toBe('medal')
    }
    // the other context questions that earn a medal are not counted yet (owner to decide): still context
    expect(classify('hiring_model')).toBe('context')
    expect(classify('purpose_retail_or_grocery')).toBe('context')
    // the counted six are exactly the ones the owner named, and each one's tray really earns a medal
    expect(COUNTED_CONTEXT.length).toBe(6)
    const earns = new Set(medalLadders(config).filter((l) => l.options.some((o) => o.medal > 0 && o.points > 1e-6)).map((l) => l.key))
    for (const key of COUNTED_CONTEXT) expect(earns.has(key), key).toBe(true)
  })
  it('M7 flags accusations but not absence statements', () => {
    expect(accusatory('The firm committed fraud')).toBe(true)
    expect(accusatory('No criminal cases found in web search')).toBe(false)
    expect(accusatory('Silver · No fraud found in web search')).toBe(false)
  })
  it('M8 short descriptions fail', () => {
    expect(longDescriptionsCheck([ladder('a', [opt('gold', 3, 3, { detail: 'short' })])]).check.ok).toBe(false)
    expect(longDescriptionsCheck([ladder('a', [opt('gold', 3, 3, { detail: 'x'.repeat(70) })])]).check.ok).toBe(true)
  })
  it('reads summary markers and ranges', () => {
    expect(summaryMarkers('A [3][5-7]. B [9, 11].')).toEqual([3, 5, 6, 7, 9, 11])
  })
})
