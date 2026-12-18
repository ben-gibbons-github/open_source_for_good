import { describe, expect, it } from 'vitest'
import { levelSiblings, normalizeResumeText, normalizedResume } from './resumeNormalize.js'

// 2026-10-17 (python/experiments/2026-10-17_resume_weird_shapes.ipynb): odd résumé shapes tidied, clean text untouched.
describe('resume text normalisation', () => {
  it('leaves clean text exactly as it is', () => {
    const clean = 'Jordan Smith\njordan@example.com | (555) 123-4567\nSUMMARY\nPayroll specialist, multi-state payroll – ADP • Kronos. Résumé café 401(k) C++ C# .NET\n- Self-employed; well-known'
    expect(normalizeResumeText(clean)).toBe(clean)
  })
  it('splits lines at old Mac and Windows line ends', () => {
    expect(normalizeResumeText('Data Analyst\rSQL, Python\r\nTableau')).toBe('Data Analyst\nSQL, Python\nTableau')
  })
  it('drops zero-width spaces and soft hyphens inside words, and turns odd spaces into spaces', () => {
    expect(normalizeResumeText('pay​roll spe­cialist with　ADP')).toBe('payroll specialist with ADP')
  })
  it('spells out ligatures and full-width letters', () => {
    expect(normalizeResumeText('ﬁnance oﬃce ﬂow')).toBe('finance office flow')
    expect(normalizeResumeText('Ｄａｔａ Ａｎａｌｙｓｔ')).toBe('Data Analyst')
  })
  it('rejoins a word hyphenated across a line end, not a dash or a capitalised word', () => {
    expect(normalizeResumeText('calculate overtime, shift dif-\nferentials, bonuses')).toBe('calculate overtime, shift differentials,\nbonuses')
    expect(normalizeResumeText('Skills -\n- Excel')).toBe('Skills -\n- Excel')
    expect(normalizeResumeText('North-\nWest region')).toBe('North-\nWest region')
  })
  it('undoes UTF-8 read as Windows-1252, and only then', () => {
    expect(normalizeResumeText('Itâ€™s my rÃ©sumÃ©')).toBe('It’s my résumé')
    expect(normalizeResumeText('Ã one stray')).toBe('Ã one stray')
  })
  it('closes up letter-spaced words', () => {
    expect(normalizeResumeText('P A Y R O L L\nEXPERIENCE')).toBe('PAYROLL\nEXPERIENCE')
    expect(normalizeResumeText('grades A and B')).toBe('grades A and B')
  })
  it('remembers the last résumé', () => {
    const text = 'ﬁnance'
    expect(normalizedResume(text)).toBe('finance')
    expect(normalizedResume(text)).toBe('finance')
  })
})

describe('resume text normalisation, odd layouts', () => {
  it('drops page numbers alone on their line, so a scanned PDF\'s footer reads as nothing', () => {
    expect(normalizeResumeText('Page 1 of 2\n\nPage 2 of 2').trim()).toBe('')
    expect(normalizeResumeText('Nurse\nPage 2\n- 3 -\n4/5\nNight shift')).toBe('Nurse\n\n\n\nNight shift')
    expect(normalizeResumeText('Managed 3 of 4 sites')).toBe('Managed 3 of 4 sites')
  })
  it('gives a one-line résumé its headings back, only when it has contact details and two headings', () => {
    const one = `Jennifer Kowalczyk Milwaukee, WI | jen@example.com | (555) 018-3361 OBJECTIVE Payroll specialist running multi-state payroll for a larger employer. EXPERIENCE Payroll Specialist, a manufacturing company with 900 employees (2020 - present) - Process weekly and biweekly payroll for hourly and salaried staff in 7 states.`
    expect(normalizeResumeText(one).split('\n')).toEqual([
      'Jennifer Kowalczyk Milwaukee, WI | jen@example.com | (555) 018-3361', 'OBJECTIVE', 'Payroll specialist running multi-state payroll for a larger employer.',
      'EXPERIENCE', 'Payroll Specialist, a manufacturing company with 900 employees (2020 - present) - Process weekly and biweekly payroll for hourly and salaried staff in 7 states.',
    ])
    const paragraph = 'Payroll specialist with SKILLS in ADP and EXPERIENCE in multi-state payroll for manufacturers, home health agencies and a storefront tax service; garnishments, 401(k) contributions, quarterly 941s, state unemployment filings, year-end W-2s and general ledger reconciliation every period.'
    expect(normalizeResumeText(paragraph)).toBe(paragraph)
  })
  it('splits a letter-spaced run into the commonest words, keeping an unknown name whole', () => {
    const rarity: Record<string, number> = { payroll: 3, specialist: 4, pay: 2, roll: 5, jennifer: 6 }
    const wordCost = (word: string) => rarity[word]
    expect(normalizeResumeText('P A Y R O L L S P E C I A L I S T', wordCost)).toBe('PAYROLL SPECIALIST')
    expect(normalizeResumeText('J E N N I F E R K O W A L C Z Y K', wordCost)).toBe('JENNIFER KOWALCZYK')
  })
})

describe('keyword dumps (2026-10-18)', () => {
  const prose = 'Aircraft maintenance technician with ten years on regional jets and turboprops at a repair station and an airline: line and heavy checks, engine changes, landing gear overhaul, flight control rigging, borescope inspections, troubleshooting wiring with the maintenance manual, logbook entries, returning aircraft to service on time, training new mechanics on torque procedures and safety wiring, and leading a crew of six on overnight checks for the fleet. FAA airframe and powerplant certificate, inspection authorization, composite repair, sheet metal, hydraulics, avionics bench testing.'
  const dump = Array.from({ length: 40 }, (_, k) => ['Leadership', 'Excel', 'Salesforce', 'Python', 'Forklift', 'Recruiting', 'SEO', 'Payroll'][k % 8] + (k >= 8 ? ` ${k}` : '')).join(', ')
  it('drops the items of a long keyword list that the résumé never mentions', () => {
    const out = normalizeResumeText(`${prose}\nKEYWORDS\n${dump}, aircraft, troubleshooting`)
    expect(out).toContain(prose)
    expect(out).not.toContain('Salesforce')
    expect(out.split('\n').at(-1)).toBe('aircraft, troubleshooting')
  })
  it('keeps a real skills line, and a résumé that is only keywords', () => {
    const skills = 'Skills: ADP, Kronos, garnishments, payroll tax filings, GL reconciliation, Excel'
    expect(normalizeResumeText(`${prose}\n${skills}`)).toBe(`${prose}\n${skills}`)
    const only = `Aircraft Mechanic\nKEYWORDS\n${dump}, then several more words to pass three hundred characters of text in all, so the dump rule is tried and refused for want of prose`
    expect(normalizeResumeText(only)).toBe(only)
  })
})

describe('one-line résumés (2026-10-18, round 9)', () => {
  it('splits a one-line résumé at title-case headings and headings with a colon', () => {
    const one = 'Sofia Petrovic 905 Example Way, Cleveland, OH 44101 sofia@example.com (555) 014-2290 Professional Summary Clinical data analyst with five years turning EHR and claims data into reports for hospital leaders. Work History Clinical Data Analyst, a regional health system (2021 - present) - Built readmission dashboards in Tableau.'
    const lines = normalizeResumeText(one).split('\n')
    expect(lines.slice(1, 3)).toEqual(['Professional Summary', 'Clinical data analyst with five years turning EHR and claims data into reports for hospital leaders.'])
    expect(lines).toContain('Work History')
  })
})

describe('levels that mean nearly the same thing (2026-10-19)', () => {
  it('a principal engineer matches staff too, and the other way round', () => {
    expect(levelSiblings('Principal Software Engineer at Acme, 2019-2026').get('principal')).toEqual(['staff'])
    expect(levelSiblings('Staff Engineer, Platform').get('staff')).toEqual(['principal'])
  })
  it('an internship matches entry level', () => {
    expect(levelSiblings('Software Engineering Intern, Summer 2025').get('intern')).toEqual(['entry', 'junior', 'graduate'])
  })
  it('a staff nurse or a school principal is not a rank, and the text is left as written', () => {
    expect(levelSiblings('Staff Nurse, ICU').size).toBe(0)
    expect(levelSiblings('Elementary school principal').size).toBe(0)
    expect(normalizeResumeText('Principal Software Engineer')).toBe('Principal Software Engineer')
  })
})
