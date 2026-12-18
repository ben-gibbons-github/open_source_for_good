import { afterEach, describe, expect, it } from 'vitest'
import { DEFAULT_LIVE_SCORE_FLOOR, DEFAULT_LIVE_SCORE_FLOOR_ANY, deathSentences, hidesRedFlagEmployers, isSized, liveScoreFloor, liveScoreFloorAny, redFlagReasons, scoreFloorReasons } from './RedFlagHiding.js'

describe('red-flag hiding (the owner\'s rule, 2026-10-03)', () => {
  const env = process.env.NODE_ENV
  afterEach(() => {
    process.env.NODE_ENV = env
  })

  it('names each serious red flag, pending matters included', () => {
    expect(redFlagReasons({
      audit: { legal_severity: 'serious', legal_status: 'alleged_or_pending', public_controversies: 'major', regulatory_enforcement: 'significant' },
      qualityOfLife: { physical_safety: 'serious_concerns' },
      impact: {},
    } as never)).toEqual(['lawsuit: serious', 'safety: serious concerns', 'controversy: major'])
    expect(redFlagReasons({ audit: { worker_protection: 'serious', regulatory_enforcement: 'severe' } } as never))
      .toEqual(['worker protection: serious', 'enforcement: severe'])
  })

  it('hides a matter alleging deaths or abuse, whatever its grade (the owner\'s call, 8.32.0)', () => {
    expect(redFlagReasons({ audit: { legal_severity: 'moderate', allegation_gravity: 'grave' } } as never))
      .toEqual(['deaths or abuse alleged: grave'])
    expect(redFlagReasons({ audit: { legal_severity: 'moderate', allegation_gravity: 'harm_to_people' } } as never)).toEqual([])
    // The owner's 2026-10-06 rule: harmful industries or ties (defence, military, police, crypto, gambling...) and severe harm.
    expect(redFlagReasons({ impact: { impact_area: 'harmful_ties' } } as never)).toEqual(['harmful industry or ties: harmful ties'])
    expect(redFlagReasons({ impact: { impact_area: 'harmful_industry', harm: 'severe' } } as never))
      .toEqual(['harmful industry or ties: harmful industry', 'severe harm: severe'])
    expect(redFlagReasons({ impact: { impact_area: 'ordinary_commercial', harm: 'significant' } } as never)).toEqual([])
  })

  it('leaves lesser findings alone', () => {
    expect(redFlagReasons({
      audit: { legal_severity: 'moderate', worker_protection: 'notable', public_controversies: 'minor', regulatory_enforcement: 'significant' },
      qualityOfLife: { physical_safety: 'some_concerns' },
    } as never)).toEqual([])
    expect(redFlagReasons(null)).toEqual([])
  })

  it('finds a death tied to the employer in its summaries, alleged or found (the owner\'s rule, 2026-10-04)', () => {
    const tied = [
      'According to news reports, a wrongful-death lawsuit was filed in late February 2026 against the Board of Regents [12].',
      'OSHA cited the company and issued maximum penalties following a fatal workplace accident [17].',
      'Federal health inspectors issued an immediate jeopardy citation after a patient died following unaddressed vital sign drops [29].',
      'In May 2024, the company recalled 1.5 million bed rails following two reported entrapment asphyxiation fatalities [85].',
      'Union and media reports have raised worker safety concerns following a construction fatality [38].',
    ]
    expect(deathSentences(tied)).toEqual(tied)
    // Saying there were none, that its work prevents them, or a hospice's care isn't a death tied to it.
    expect(deathSentences([
      'Corporate responsibility reporting notes no serious work-related injuries or fatalities in 2025 [34].',
      'Its policy evidence highlights the potential of automated driving to reduce traffic collisions and roadway fatalities [50].',
      'The provider distributed over 15,700 naloxone kits to help mitigate overdose deaths [22].',
      'Its hospice teams support families after the death of a loved one with bereavement care [4].',
      'It runs suicide prevention programmes in schools [7].',
      // Deaths that are its work: a law firm's cases, a medical examiner's or coroner's duty.
      'The firm secured settlements for families in wrongful death and catastrophic injury cases [4].',
      'Its attorneys represent clients in wrongful death, medical malpractice and product liability claims [2].',
      "The Medical Examiner's Office investigates sudden and unexpected deaths across the county [3].",
      'The county coroner certifies deaths and conducts inquests where the cause is unclear [5].',
      // 9.2.8: a line saying what web search didn't find, and an animal's death.
      'Web search found no government safety citations or fatal workplace incident records.',
      'Web search found no reports of employee safety violations or workplace fatalities.',
      'State records show a warning to one of its boarding kennels after a dog died on site [12].',
      // 9.3.4: what a record didn't report (Miele).
      'However, government safety announcements did not report any consumer injuries or deaths associated with those recalled units [41, 43].',
    ])).toEqual([])
    // A particular death under investigation, or pending wrongful-death claims, is its record.
    const record = [
      'State regulators are investigating the deaths of two patients at its Dayton facility [9].',
      'Court documentation notes pending civil litigation involving wrongful death claims [18].',
    ]
    expect(deathSentences(record)).toEqual(record)
  })

  it('hides only on the live site', () => {
    process.env.NODE_ENV = 'production'
    expect(hidesRedFlagEmployers()).toBe(true)
    process.env.NODE_ENV = 'development'
    expect(hidesRedFlagEmployers()).toBe(false)
    delete process.env.NODE_ENV
    expect(hidesRedFlagEmployers()).toBe(false)
  })
})

describe('the live score floor (the owner\'s rule, 2026-10-06; its form since 9.13.0)', () => {
  afterEach(() => {
    delete process.env.LIVE_SCORE_FLOOR
    delete process.env.LIVE_SCORE_FLOOR_ANY
  })

  it('hides an employer whose three scores\' mean is under the floor, or any one score under the lower floor, and names which', () => {
    expect(scoreFloorReasons({ audit: 62, qualityOfLife: 70, impact: 48.6 }, 50, 40)).toEqual([])
    expect(scoreFloorReasons({ audit: 45, qualityOfLife: 49.9, impact: 52 }, 50, 40)).toEqual(["scores' mean under 50: 48"])
    expect(scoreFloorReasons({ audit: 39.5, qualityOfLife: 80, impact: 80 }, 50, 40)).toEqual(['score under 40: Org Health 39'])
    expect(scoreFloorReasons({ audit: 30, qualityOfLife: 45, impact: 50 }, 50, 40)).toEqual(["scores' mean under 50: 41", 'score under 40: Org Health 30'])
    expect(scoreFloorReasons({ audit: 50, qualityOfLife: 50, impact: 50 }, 50, 40)).toEqual([])
    expect(scoreFloorReasons(null, 50, 40)).toEqual([])
    // The old rule (any one score under 50): the mean floor off, the lower one at 50.
    expect(scoreFloorReasons({ audit: 62, qualityOfLife: 70, impact: 48.6 }, 0, 50)).toEqual(['score under 50: Impact 48'])
  })

  it('is 50 and 25 unless LIVE_SCORE_FLOOR and LIVE_SCORE_FLOOR_ANY set them, and 0 turns either off', () => {
    expect(liveScoreFloor()).toBe(50)
    expect(liveScoreFloorAny()).toBe(25)
    expect(DEFAULT_LIVE_SCORE_FLOOR_ANY).toBe(25)
    expect(DEFAULT_LIVE_SCORE_FLOOR).toBe(50)
    process.env.LIVE_SCORE_FLOOR = '40'
    expect(scoreFloorReasons({ audit: 45, qualityOfLife: 45, impact: 45 })).toEqual([])
    process.env.LIVE_SCORE_FLOOR = '0'
    process.env.LIVE_SCORE_FLOOR_ANY = '0'
    expect(liveScoreFloor()).toBe(0)
    expect(scoreFloorReasons({ audit: 5, qualityOfLife: 5, impact: 5 })).toEqual([])
  })
})

describe('hiding read for size (9.13.0, the owner\'s goal of 2026-10-09)', () => {
  const large = (audit: Record<string, unknown>, impact: Record<string, unknown> = {}) =>
    ({ audit: { organisation_size: 'large_1000_plus', ...audit }, qualityOfLife: { physical_safety: 'serious_concerns' }, impact } as never)

  it('hides an employer of 100 or more staff for what its business is, not for the record its size brings', () => {
    expect(isSized(large({}))).toBe(true)
    expect(isSized({ audit: { organisation_size: 'small_10_to_99' } } as never)).toBe(false)
    expect(redFlagReasons(large({ legal_severity: 'severe', worker_protection: 'serious', public_controversies: 'major', allegation_gravity: 'grave' }))).toEqual([])
    expect(redFlagReasons(large({}, { harmful_business: 'core' }))).toEqual(['harmful business: core'])
    expect(redFlagReasons(large({}, { environment: 'severe' }))).toEqual(['fossil-fuel business: severe'])
    expect(redFlagReasons(large({ hiring_model: 'mlm_or_pay_to_work', hiring_model_source: 3 }))).toEqual(['pay to work: mlm or pay to work'])
    // A smaller employer keeps every rule.
    expect(redFlagReasons({ audit: { organisation_size: 'small_10_to_99', legal_severity: 'severe' } } as never)).toEqual(['lawsuit: severe'])
  })

  it('hides a fossil-fuel, gambling, crypto, military or high-cost lending business by its cited type, at any size (9.14.0)', () => {
    expect(redFlagReasons(large({}, { organisation_type: 'high_cost_lending', organisation_type_source: 5 }))).toEqual(['business type: high cost lending'])
    expect(redFlagReasons(large({}, { organisation_type: 'military_or_defence', organisation_type_source: 2 }))).toEqual(['business type: military or defence'])
    expect(redFlagReasons({ audit: { organisation_size: 'small_10_to_99' }, impact: { organisation_type: 'gambling', organisation_type_source: 1 } } as never))
      .toEqual(['business type: gambling'])
    expect(redFlagReasons(large({}, { organisation_type: 'fossil_fuels' }))).toEqual([])
    expect(redFlagReasons(large({}, { organisation_type: 'mining_or_metals', organisation_type_source: 5 }))).toEqual([])
    expect(redFlagReasons(large({}, { organisation_type: 'consumer_lending', organisation_type_source: 5 }))).toEqual([])
  })

  it('lists an employer of 100 or more staff whose harmful business is only ties (9.14.0); a smaller one stays hidden', () => {
    expect(redFlagReasons(large({}, { harmful_business: 'ties', harmful_business_source: 4 }))).toEqual([])
    expect(redFlagReasons({ audit: { organisation_size: 'small_10_to_99' }, impact: { harmful_business: 'ties' } } as never)).toEqual(['harmful business: ties'])
  })
})
