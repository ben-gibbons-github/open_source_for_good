import { afterEach, describe, expect, it } from 'vitest'
import { isContactLine, isNameLine, isTownLine, resumeHeadline } from './resumeHeadline.js'

const JOB_WORDS = new Set(['nurse', 'registered', 'analyst', 'engineer', 'security', 'data', 'software', 'support', 'specialist'])
const isJobWord = (word: string) => JOB_WORDS.has(word)

describe('resume headline', () => {
  afterEach(() => { delete process.env.RESUME_HEADLINE_RULE })
  it('skips the name, contact lines and headings of a real résumé', () => {
    const text = 'JORDAN A. SMITH\njordan.smith@example.com | (555) 123-4567 | linkedin.com/in/jsmith\nSUMMARY\nSecurity analyst with six years in SOC operations. Splunk, CrowdStrike.\nEXPERIENCE\n...'
    expect(resumeHeadline(text, isJobWord)).toBe('Security analyst with six years in SOC operations.')
  })
  it('keeps a résumé that opens with its title', () => {
    expect(resumeHeadline('Registered Nurse, BSN. Five years of acute care.', isJobWord)).toBe('Registered Nurse, BSN.')
    expect(resumeHeadline('Data Analyst\nSQL, Python, Tableau', isJobWord)).toBe('Data Analyst')
  })
  it('reads an inline "Summary:" label and an address line', () => {
    const text = 'Maria Lopez\n12 Elm Street, Springfield, IL 62701\nProfessional Summary: IT support specialist for a 400-seat office.'
    expect(resumeHeadline(text, isJobWord)).toBe('IT support specialist for a 400-seat office.')
  })
  it('tells names from job titles, and spots contact details', () => {
    expect(isNameLine('Jordan A. Smith', isJobWord)).toBe(true)
    expect(isNameLine('Software Engineer', isJobWord)).toBe(false)
    expect(isContactLine('Boston, MA 02118')).toBe(true)
    expect(isContactLine('github.com/jsmith')).toBe(true)
    expect(isContactLine('Python, SQL and Spark')).toBe(false)
  })
  it('skips a name with credentials, a town line, half a name and a stock objective (2026-10-17 evening)', () => {
    expect(resumeHeadline('Dana Whitlock, OTR/L\nd@example.com\nSUMMARY\nOccupational therapist with 7 years.', isJobWord)).toBe('Occupational therapist with 7 years.')
    expect(resumeHeadline('g@example.com\n(555) 014-0921\nMinneapolis, MN\n\nGREG LINDQVIST, CPCU\nSUMMARY\nInsurance underwriter with eight years.', isJobWord))
      .toBe('Insurance underwriter with eight years.')
    expect(resumeHeadline('Elaine M. Whitcombe\nColumbus, OH | e@example.org\nSUMMARY\nAssociate Professor of History, U.S. history. Award.', isJobWord))
      .toBe('Associate Professor of History, U.S. history.')
    expect(resumeHeadline('Aaliyah Brooks\nMemphis, TN | a@example.com\nOBJECTIVE\nMotivated, hard-working professional seeking a challenging role. Experienced bank teller.', isJobWord))
      .toBe('Experienced bank teller.')
    // A name made of job words, next to the contact line.
    expect(resumeHeadline('DATA ANALYST\nd@example.com | (555) 010-0101\nSUMMARY\nSecurity engineer.', isJobWord)).toBe('Security engineer.')
    expect(isTownLine('Fort Collins, CO')).toBe(true)
    expect(isTownLine('Software Engineer, Google')).toBe(false)
  })
  it('keeps the morning rule with RESUME_HEADLINE_RULE=v1', () => {
    process.env.RESUME_HEADLINE_RULE = 'v1'
    expect(resumeHeadline('Dana Whitlock, OTR/L\nd@example.com\nSUMMARY\nOccupational therapist.', isJobWord)).toBe('Dana Whitlock, OTR/L')
  })
  it('keeps the old first sentence with RESUME_HEADLINE_RULE=legacy', () => {
    process.env.RESUME_HEADLINE_RULE = 'legacy'
    expect(resumeHeadline('JORDAN SMITH\nSUMMARY\nSecurity analyst.', isJobWord)).toBe('JORDAN SMITH')
  })
  it('v3: passes over a sidebar read first (a two-column PDF, a LinkedIn export) to the summary', () => {
    const sidebar = 'Jennifer Kowalczyk\nMilwaukee, WI\njennifer@example.com\nSKILLS\nADP Workforce Now\nPaychex Flex\nEDUCATION\nA.A.S. Accounting\nOBJECTIVE\nPayroll specialist running multi-state payroll.'
    expect(resumeHeadline(sidebar, isJobWord)).toBe('Payroll specialist running multi-state payroll.')
    const linkedin = 'Contact\njen@example.com\nwww.linkedin.com/in/jen-k (LinkedIn)\nTop Skills\nADP Workforce Now\nLanguages\nEnglish (Native or Bilingual)\nJennifer Kowalczyk\nPayroll Specialist at a manufacturer\nSummary\nPayroll specialist with six years of multi-state payroll.'
    expect(resumeHeadline(linkedin, isJobWord)).toBe('Payroll specialist with six years of multi-state payroll.')
    // No main heading after it: as before.
    expect(resumeHeadline('SKILLS\nData analysis, SQL\nTableau dashboards', isJobWord)).toBe('Data analysis, SQL')
    process.env.RESUME_HEADLINE_RULE = 'v2'
    expect(resumeHeadline(sidebar, isJobWord)).toBe('ADP Workforce Now')
  })
  it('v3: a headline a PDF wrapped mid-sentence keeps its sentence, not the contact line below it', () => {
    const wrapped = 'SUMMARY\nMotivated, hard-working professional seeking a challenging role\nwhere I can grow. Payroll specialist running multi-state payroll.'
    expect(resumeHeadline(wrapped, isJobWord)).toBe('Payroll specialist running multi-state payroll.')
    expect(resumeHeadline('SHRUTI VENKAT\nAndroid Developer | Bengaluru, Karnataka, India\nshruti@example.com | (555) 026-3429\nSUMMARY\nFive years.', isJobWord)).toBe('Android Developer | Bengaluru, Karnataka, India')
  })
  it('v4: an unlisted heading, a row of headings, and a bullet before the occupation', () => {
    const text = 'Hunter Ashby, CPA\nMinneapolis, MN | hunter@example.com\n\nHIGHLIGHTS OF QUALIFICATIONS\n- Tax manager with nine years in public accounting.\n- Manages a team of four.'
    expect(resumeHeadline(text, isJobWord)).toBe('Tax manager with nine years in public accounting.')
    expect(resumeHeadline('Jo Smith\njo@example.com\nAT A GLANCE | EXPERIENCE\nData analyst with five years of SQL.', isJobWord)).toBe('Data analyst with five years of SQL.')
    expect(resumeHeadline('Jo Smith\njo@example.com\nPersonal statement\nRegistered nurse with six years on wards.', isJobWord)).toBe('Registered nurse with six years on wards.')
    // A job title of heading-like words is still the headline.
    expect(resumeHeadline('Jo Smith\njo@example.com\nKEY ACCOUNT MANAGER\nTen years in B2B sales.', isJobWord)).toBe('KEY ACCOUNT MANAGER')
    process.env.RESUME_HEADLINE_RULE = 'v3'
    expect(resumeHeadline(text, isJobWord)).toBe('HIGHLIGHTS OF QUALIFICATIONS')
  })
  it("v5: a table's rows are read from the main heading's column, not the skill beside it", () => {
    const table = 'Jennifer Kowalczyk\njen@example.com | (555) 018-3361\nSKILLS | EXPERIENCE\nADP Workforce Now | Payroll Specialist, a manufacturing company (2020 - present)\nPaychex Flex | - Process weekly payroll for 7 states.'
    expect(resumeHeadline(table, isJobWord)).toBe('Payroll Specialist, a manufacturing company (2020 - present)')
    const profile = 'Jo Smith\njo@example.com\nSKILLS | PROFILE\nPython | Data analyst with five years of SQL and dashboards.'
    expect(resumeHeadline(profile, isJobWord)).toBe('Data analyst with five years of SQL and dashboards.')
    process.env.RESUME_HEADLINE_RULE = 'v4'
    expect(resumeHeadline(table, isJobWord)).toBe('ADP Workforce Now | Payroll Specialist, a manufacturing company (2020 - present)')
  })
})

describe('a headline that only states studies hands over to the next job line (2026-10-19)', () => {
  it('skips "Computer Science student"', () => {
    expect(resumeHeadline('Jane Doe\njane@example.com\nComputer Science student\nSoftware Engineering Intern, Acme Cloud, Summer 2025.')).toBe('Software Engineering Intern, Acme Cloud, Summer 2025.')
    expect(resumeHeadline('Jane Doe\njane@example.com\nRecent graduate\nJunior Accountant at Smith & Co.')).toBe('Junior Accountant at Smith & Co.')
  })
  it('keeps job titles that end in a job word, and falls back when nothing else leads', () => {
    expect(resumeHeadline('Jane Doe\njane@example.com\nStudent Nurse\nClinical placements at City Hospital.')).toBe('Student Nurse')
    expect(resumeHeadline('Jane Doe\njane@example.com\nGraduate Engineer\nDesign of drainage schemes.')).toBe('Graduate Engineer')
  })
})
