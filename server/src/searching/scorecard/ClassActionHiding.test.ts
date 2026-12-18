import { describe, expect, it } from 'vitest'
import { legalTextOf } from './CompanyScorecard.js'
import { classActionSpared, redFlagReasons } from './RedFlagHiding.js'

// The owner's decision, 2026-10-07 (python/tests/test_live_site.py holds the same cases for python/live_site.py).
const answers = (status = 'alleged_or_pending') => ({ audit: { legal_severity: 'serious', legal_severity_source: 3, legal_status: status } }) as never
const cited = (title: string, excerpt: string) => [{ n: 3, title, excerpt }]

describe('a class action hides only when settled or proven, and about harm to people or $1M+', () => {
  it('hides a settled wage action, and a court-approved $4.2M one whatever its subject', () => {
    expect(classActionSpared(answers(), cited('Acme agrees to settle overtime class action', 'Workers said Acme owed unpaid overtime; it agreed to pay $900,000.'))).toBe(false)
    expect(classActionSpared(answers(), cited('Patent class action', 'A court approved a settlement of $4.2 million over licence fees.'))).toBe(false)
  })

  it('spares one still alleged, and a small business dispute', () => {
    expect(classActionSpared(answers(), cited('Class action filed over overtime', 'Workers allege unpaid overtime.'))).toBe(true)
    expect(classActionSpared(answers('settled'), cited('Class action over licence terms', 'The parties settled for $40,000.'))).toBe(true)
    expect(redFlagReasons(answers(), cited('Class action filed over overtime', 'Workers allege unpaid overtime.'))).toEqual([])
  })

  it('leaves other serious matters, and answers without sources, hiding as before', () => {
    expect(redFlagReasons(answers(), cited('OSHA cites Acme', 'A worker was injured.'))).toEqual(['lawsuit: serious'])
    expect(redFlagReasons(answers())).toEqual(['lawsuit: serious'])
  })
})

describe('matters that are not harm, and group suits (9.1.0)', () => {
  it('spares a business dispute or a technical matter, not a matter of harm, and not a severe one', () => {
    const kind = (allegation_gravity: string, legal_severity = 'serious') => ({ audit: { legal_severity, legal_severity_source: 3, allegation_gravity } }) as never
    const item = cited('Engineer settles bridge design suit', 'The design-build team settled its claims for $12 million.')
    expect(redFlagReasons(kind('business_dispute'), item)).toEqual([])
    expect(redFlagReasons(kind('technical'), item)).toEqual([])
    expect(redFlagReasons(kind('harm_to_people'), item)).toEqual(['lawsuit: serious'])
    expect(redFlagReasons(kind('technical', 'severe'), item)).toEqual(['lawsuit: severe'])
  })

  it('reads a suit by many people as a class action: spared while pending, hidden once settled', () => {
    expect(classActionSpared(answers(), cited('Over 200 workers sue Alberta Health Services over overtime', 'The suit seeks $125 million.'))).toBe(true)
    expect(classActionSpared(answers(), cited('Hospital sued', 'The lawsuit, initially filed by 510 women, grew to 604 plaintiffs.'))).toBe(true)
    expect(classActionSpared(answers(), cited('Hospital settles with 600 patients', 'The suit by 600 patients settled for $40 million over injuries.'))).toBe(false)
    expect(classActionSpared(answers(), cited('Acme employs 47,000 employees', 'OSHA cited the plant after a worker was injured.'))).toBe(false)
    // 9.1.1: a complaint's caption names a class or collective action.
    expect(classActionSpared(answers(), cited('Jones v. Acme', 'MORGAN JONES, individually and on Behalf of all others similarly situated, Plaintiff.'))).toBe(true)
    // 9.1.2: the Private Attorneys General Act spelled out, a PDF's line numbers between its words: a settled one hides.
    const pdf = cited('1 SETTLEMENT AGREEMENT OF CLASS ACTION AND PRIVATE ATTORNEYS 2 GENERAL ACT CLAIMS 3 This Settlement Agreement', 'The Parties reached this Settlement after negotiations.')
    expect(classActionSpared(answers(), pdf)).toBe(false)
    expect(classActionSpared(answers(), cited('Private Attorneys General Act claims filed', 'Workers allege Labor Code violations.'))).toBe(true)
    // 9.1.3: a "class suit" or "class lawsuit" is a class action.
    expect(classActionSpared(answers(), cited('Ex-Quanta Services Employees File Class Suit Over 401(k) Funds', 'Two former employees say the plan offers poor funds.'))).toBe(true)
    // 9.1.5: a page on a site given over to class actions is one, however its snippet reads.
    expect(classActionSpared(answers(), [{ n: 3, domain: 'classaction.org', title: '-1- IN THE UNITED STATES DISTRICT COURT', excerpt: 'Technicians report Class Refrigerator failures.' }])).toBe(true)
    expect(classActionSpared(answers(), [{ n: 3, domain: 'example.com', title: '-1- IN THE UNITED STATES DISTRICT COURT', excerpt: 'Technicians report Class Refrigerator failures.' }])).toBe(false)
    // 9.2.2: an OCR-joined caption is one; a law firm's "settlement deadlines" doesn't make a filed action settled.
    expect(classActionSpared(answers(), cited('Smith v. Acme', 'JANE SMITH, individually andon behalf of others similarly situated, Plaintiff, v. ACME.'))).toBe(true)
    // 9.3.1: "himself and all others", and a PDF caption's ')' between its words (Pitell v. EvergreenHealth).
    expect(classActionSpared(answers(), cited('Pitell v. Acme Health', 'STEPHEN PITELL, on behalf of ) himself and all others similarly situated, ) ) Appellant, v. ACME HEALTH.'))).toBe(true)
    // 9.3.2: a securities complaint's lead plaintiffs.
    expect(classActionSpared(answers(), cited('In re Acme Securities Litigation', 'Lead Plaintiffs believe that substantial evidentiary support will exist for the allegations.'))).toBe(true)
    // 9.3.4: an FLSA collective action's opt-in plaintiffs (Bunger v. Surge Staffing's notice order).
    expect(classActionSpared(answers(), cited('Bunger v. Acme Staffing', 'Motion for Court-Facilitated Notice to Potential Opt-In Plaintiffs. The Court GRANTS the Motion.'))).toBe(true)
    // 9.3.5: a suit on behalf of a class; a settlement the court declined to approve isn't one, unless approval came after.
    expect(classActionSpared(answers(), cited('UND v. Whelan', 'Sangster, on behalf of a class of flight instructors, filed suit alleging unpaid hours.'))).toBe(true)
    const declined = 'The judge declined to grant preliminary approval to a proposed $3.6 million class action settlement.'
    expect(classActionSpared(answers(), cited('Little v. Acme', declined))).toBe(true)
    expect(classActionSpared(answers(), cited('Little v. Acme', `${declined} In June the court granted final approval to a revised $3.6 million settlement.`))).toBe(false)
    // 9.3.6: "a certified class of"; a suit many workers filed far from their number; TCPA settlements read by the privacy line.
    expect(classActionSpared(answers(), cited('Acme Beats Investor Suit', "A judge tossed a certified class of shareholders' lawsuit over its forecasts."))).toBe(true)
    expect(classActionSpared(answers(), cited('Acme', 'In 2008 181 employees, believing they were not receiving fair working conditions, particularly compared to other employees in the group, filed a lawsuit against Acme.'))).toBe(true)
    const tcpa = 'The operative complaint is a class action alleging violations of the Telephone Consumer Protection Act ("TCPA").'
    expect(classActionSpared(answers('settled'), cited('Rapp v. Acme Marketing', tcpa))).toBe(true)
    expect(classActionSpared(answers('settled'), cited('Rapp v. Acme Marketing', `${tcpa} It settled for $15 million.`))).toBe(false)
    // 9.4.4: customers' money, products and homes are harm to people; an insurer's breach naming policyholders stays a privacy matter.
    const deducted = 'Policyholders allege Acme Insurance wrongfully deducted nonmaterial depreciation from property loss payments.'
    expect(classActionSpared(answers('settled'), cited('Acme Insurance depreciation class action settlement', deducted))).toBe(false)
    expect(classActionSpared(answers('settled'), cited('Acme Apartments settles tenants class action', 'Tenants alleged mold and pests made units uninhabitable.'))).toBe(false)
    expect(classActionSpared(answers('settled'), cited('Acme Insurance data breach class action settlement', 'A data breach exposed policyholders\' personal information; it settled for $250,000.'))).toBe(true)
    const notice = cited('Acme Corporation Class Action Lawsuit', 'Choose your preferred way to stay informed of new case launches and settlement deadlines. The filed complaint alleges Acme failed to disclose a $1.4 billion goodwill impairment.')
    expect(classActionSpared(answers(), notice)).toBe(true)
    expect(classActionSpared(answers(), cited('Acme Inc. | The ClassAction.org Legal News Wire | Breaking Class Action Lawsuit & Settlement News', 'Workers allege unpaid overtime.'))).toBe(true)
    expect(classActionSpared(answers(), cited('Acme settlement approved in class action', 'The court approved a $3 million settlement.'))).toBe(false)
  })
})

describe('scams and pay to work hide on a cited item (the owner, 2026-10-07)', () => {
  it('hides a cited scam or pay-to-work answer, not an uncited one or a stale posting', () => {
    expect(redFlagReasons({ audit: { posting_legitimacy: 'likely_scam', posting_legitimacy_source: 25 } } as never)).toEqual(['scam: likely scam'])
    expect(redFlagReasons({ audit: { hiring_model: 'mlm_or_pay_to_work', hiring_model_source: 3 } } as never)).toEqual(['pay to work: mlm or pay to work'])
    expect(redFlagReasons({ audit: { posting_legitimacy: 'likely_scam' } } as never)).toEqual([])
    expect(redFlagReasons({ audit: { posting_legitimacy: 'likely_ghost_or_stale', posting_legitimacy_source: 4 } } as never)).toEqual([])
  })
})

describe("the cited item's first 2,000 characters (9.2.4)", () => {
  const filler = 'Background of the case and the parties. '.repeat(14)
  it('reads the kept legal text past the excerpt: a final approval naming wage claims later hides', () => {
    const caption = 'JANE SMITH, individually and on behalf of all others similarly situated, Plaintiff, v. ACME. '
    const item = cited('Smith v. Acme', `${caption}${filler.slice(0, 380)}...`)
    const legalText = { n: 3, text: `${caption}${filler}The Court grants final approval of the settlement for all current and former hourly non-exempt employees.` }
    expect(classActionSpared(answers(), item)).toBe(true)
    expect(classActionSpared(answers(), item, legalText)).toBe(false)
    // Text kept for another item (the answer was re-cited since) isn't read.
    expect(classActionSpared(answers(), item, { ...legalText, n: 4 })).toBe(true)
  })

  it("doesn't read a sentence saying there is no settlement as one; reads '50 million US dollars' as $1M+", () => {
    expect(classActionSpared(answers(), cited('Acme Labor Code Class Action', 'Workers allege unpaid overtime. No settlement exists and no claim form is open.'))).toBe(true)
    expect(classActionSpared(answers(), cited('Acme class action', 'The case has not settled; workers allege unpaid wages.'))).toBe(true)
    expect(classActionSpared(answers(), cited('Shareholders class action against Acme settled', 'Acme agreed to pay 50 million US dollars to resolve it.'))).toBe(false)
  })

  it("reads a privacy settlement's 'injuries' and 'negligence' as the data's: it hides only at $1M+", () => {
    const breach = (amount: string) => cited('Order granting final approval of class action settlement', `Plaintiffs allege Acme's negligence let hackers take patients' protected health information, which caused injuries. The settlement fund is ${amount}.`)
    expect(classActionSpared(answers(), breach('$195,000'))).toBe(true)
    expect(classActionSpared(answers(), breach('$4.3 million'))).toBe(false)
    // A wage settlement that mentions personal information still hides on its wage claims.
    expect(classActionSpared(answers(), cited('Notice of class action settlement', 'Hourly employees claim unpaid overtime wages. Your personal information will be kept confidential.'))).toBe(false)
  })
})

describe('the kept legal text (9.2.4)', () => {
  it("is the cited item's text after its title, its first 2,000 characters, and nothing for an uncited answer", () => {
    const prompt = `## Research evidence\n### Legal\n[3] example.com, 2026-01-01: Smith v. Acme \u2014 ${'Wage claims. '.repeat(200)} <https://example.com/x>\n[4] other.com: Other \u2014 text\n`
    const kept = legalTextOf({ audit: { legal_severity: 'serious', legal_severity_source: 3 } } as never, prompt)
    expect(kept?.n).toBe(3)
    expect(kept?.text.startsWith('Wage claims. Wage claims.')).toBe(true)
    expect(kept?.text.length).toBe(2000)
    expect(legalTextOf({ audit: { legal_severity: 'serious' } } as never, prompt)).toBeUndefined()
    expect(legalTextOf({ audit: { legal_severity_source: 9 } } as never, prompt)).toBeUndefined()
  })
})
