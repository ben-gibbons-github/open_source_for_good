import { describe, expect, it } from 'vitest'
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { FLAG_BELOW_MINIMUM_PAY, setIndexedJobInfo } from '../searchIndex/indexedJobInfo.js'
import { dropImplausiblePay, hidesForMinimumWage, implausiblePay, isHiddenForPay } from './MinimumWage.js'

function job(fields: Partial<ScrapedJob>): ScrapedJob {
  return { name: 'Account Manager', company_name: 'Acme', location: 'Boston, MA', type: 'Full-time', description: 'Sell things.', ...fields } as ScrapedJob
}

describe('pay far below the minimum wage', () => {
  it('questions a full-time US job at $500 a month, and an hourly rate a third of the minimum whatever the hours', () => {
    expect(implausiblePay(job({ salary_min: 500, salary_period: 'month', salary_currency: 'USD' }))?.share).toBeCloseTo(500 / 1257, 2)
    expect(implausiblePay(job({ salary_max: 22, salary_period: 'year' }))).not.toBeNull()
    expect(implausiblePay(job({ location: 'London, UK', type: 'Part-time', salary_min: 4, salary_period: 'hour', salary_currency: 'GBP' }))).not.toBeNull()
  })

  it('leaves pay at or near the minimum, a range whose top clears it, and other currencies alone', () => {
    expect(implausiblePay(job({ salary_min: 15, salary_max: 18, salary_period: 'hour', salary_currency: 'USD' }))).toBeNull()
    expect(implausiblePay(job({ salary_min: 300, salary_max: 4000, salary_period: 'month' }))).toBeNull()
    expect(implausiblePay(job({ salary_min: 500, salary_period: 'month', salary_currency: 'EUR' }))).toBeNull()
  })

  it("leaves interns', apprentices' and tipped pay alone, and a day's to a year's pay for part-time hours", () => {
    expect(implausiblePay(job({ name: 'Marketing Intern', salary_min: 800, salary_period: 'month' }))).toBeNull()
    expect(implausiblePay(job({ location: 'Berlin, Germany', name: 'Ausbildung Kaufmann (m/w/d)', salary_min: 1000, salary_period: 'month', salary_currency: 'EUR' }))).toBeNull()
    expect(implausiblePay(job({ name: 'Server', salary_min: 2.13, salary_period: 'hour', description: '$2.13 an hour plus tips' }))).toBeNull()
    expect(implausiblePay(job({ location: 'Leeds, UK', type: '', name: 'Cleaner', salary_min: 6975, salary_period: 'year', salary_currency: 'GBP',
      description: 'Term time only, 15 hours per week.' }))).toBeNull()
  })

  it("leaves students', interns' and apprentices' pay alone in other languages, a school coach's season and a title's part-time hours", () => {
    const fr = { location: 'Bordeaux, France', salary_period: 'month', salary_currency: 'EUR', salary_source: 'posted' } as const
    expect(implausiblePay(job({ ...fr, name: 'Contrat étudiant 10H H/F', salary_min: 650 }))).toBeNull()
    expect(implausiblePay(job({ ...fr, name: 'Masajista 16h', salary_min: 650 }))).toBeNull()
    expect(implausiblePay(job({ ...fr, location: 'Madrid, Spain', name: 'Prácticas Departamento Digital', salary_min: 600 }))).toBeNull()
    expect(implausiblePay(job({ ...fr, location: 'Amsterdam, Netherlands', name: 'Open sollicitatie afstudeerstage', salary_min: 550 }))).toBeNull()
    expect(implausiblePay(job({ ...fr, location: 'Herten, Germany', name: 'Auszubildende/-r Fachkraft für Lebensmitteltechnik', salary_min: 1108 }))).toBeNull()
    expect(implausiblePay(job({ ...fr, location: 'Grevenbroich, Germany', name: 'Duales Studium Fitnessökonomie (M.A.)', salary_min: 700, salary_max: 1300 }))).toBeNull()
    expect(implausiblePay(job({ name: 'Coach - Girls Varsity Lacrosse', salary_min: 3000, salary_max: 5000, salary_period: 'year' }))).toBeNull()
    expect(implausiblePay(job({ ...fr, name: 'Assistant Store Manager', salary_min: 600 }))).not.toBeNull()
    expect(implausiblePay(job({ name: 'Quality Technician (12hr Day Shift)', salary_min: 450, salary_period: 'month' }))).not.toBeNull()
  })

  it('has no view where the country has no national minimum, or the place names no country', () => {
    expect(implausiblePay(job({ location: 'Zurich, Switzerland', salary_min: 1000, salary_period: 'month', salary_currency: 'CHF' }))).toBeNull()
    expect(implausiblePay(job({ location: 'Copenhagen, Denmark', salary_min: 1000, salary_period: 'month', salary_currency: 'DKK' }))).toBeNull()
    expect(implausiblePay(job({ location: 'Remote', salary_min: 500, salary_period: 'month' }))).toBeNull()
  })

  it('clears an implausible figure so the estimate stands in, and keeps a plausible one', () => {
    const wrong = job({ salary_min: 500, salary_period: 'month', salary_currency: 'USD', salary_source: 'posted' })
    const right = job({ salary_min: 5000, salary_period: 'month', salary_currency: 'USD', salary_source: 'posted' })
    dropImplausiblePay([wrong, right])
    expect([wrong.salary_min, wrong.salary_period, wrong.salary_source]).toEqual([undefined, undefined, undefined])
    expect([right.salary_min, right.salary_period]).toEqual([5000, 'month'])
  })

  it("hides a full-time job whose own posted pay is implausible, not one whose figure our parser read, nor one not stated full time", () => {
    const posted = { salary_min: 400, salary_period: 'month', salary_currency: 'USD', salary_source: 'posted' } as const
    expect(hidesForMinimumWage(job(posted))).toBe(true)
    expect(hidesForMinimumWage(job({ ...posted, type: '', description: 'A full-time role in our Boston office.' }))).toBe(true)
    expect(hidesForMinimumWage(job({ ...posted, salary_source: 'description' }))).toBe(false)
    expect(hidesForMinimumWage(job({ ...posted, type: '' }))).toBe(false)
    expect(hidesForMinimumWage(job({ ...posted, salary_min: 4000 }))).toBe(false)
  })

  it('does not hide a job whose full time is only the full-time equivalent of part-time pay, nor one that says part time', () => {
    const posted = { location: 'Bristol, UK', salary_min: 9302, salary_max: 10139, salary_period: 'year', salary_currency: 'GBP', salary_source: 'posted' } as const
    expect(hidesForMinimumWage(job({ ...posted, type: '', description: 'Full Time Equivalent Salary: £26,798 - £29,208.' }))).toBe(false)
    expect(hidesForMinimumWage(job({ ...posted, type: 'Full-time', description: 'Part time, 20 hours per week.' }))).toBe(false)
    expect(hidesForMinimumWage(job({ ...posted, salary_min: 4, salary_max: 4, salary_period: 'hour', type: 'Full-time, part-time' }))).toBe(false)
  })

  it("reads a light job's mark from the search index (it carries no pay)", () => {
    const light = job({ description: '' })
    setIndexedJobInfo(light, { componentName: 'Test', jobKey: 'k', rid: 1, flags: FLAG_BELOW_MINIMUM_PAY, record: new Uint32Array(), descriptionCountry: null })
    expect(isHiddenForPay(light)).toBe(true)
    const unmarked = job({ salary_min: 400, salary_period: 'month', salary_currency: 'USD', salary_source: 'posted' })
    setIndexedJobInfo(unmarked, { componentName: 'Test', jobKey: 'k2', rid: 2, flags: 0, record: new Uint32Array(), descriptionCountry: null })
    expect(isHiddenForPay(unmarked)).toBe(false)
    expect(isHiddenForPay(job({ salary_min: 400, salary_period: 'month', salary_currency: 'USD', salary_source: 'posted' }))).toBe(true)
  })
})
