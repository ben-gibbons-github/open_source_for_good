import { describe, expect, it } from 'vitest'
import { lacksIdentityLead, withIdentityLead } from './IdentityLead.js'

describe('Impact summaries open with who the employer is (2026-10-16)', () => {
  it('leaves a summary that names the employer', () => {
    const text = 'Aggreko supplies temporary power to mines [1].'
    expect(withIdentityLead(text, 'Aggreko')).toBe(text)
    expect(lacksIdentityLead("Amgen's core mission is to serve patients.")).toBe(false)
  })

  it('names the employer where the summary says "It"', () => {
    expect(withIdentityLead('It runs youth programmes and camps for families [8].', 'Santa Monica Family YMCA', 'a nonprofit at 1332 Sixth Street'))
      .toBe('Santa Monica Family YMCA is an organisation that runs youth programmes and camps for families [8].')
    expect(withIdentityLead('It makes shipping software [2].', 'Acme Logistics', 'a private firm in Ohio'))
      .toBe('Acme Logistics is a company that makes shipping software [2].')
    expect(withIdentityLead('It is a public research university in Fargo [3].', 'North Dakota State University'))
      .toBe('North Dakota State University is a public research university in Fargo [3].')
    expect(withIdentityLead('It enrolled 37,297 students in 2024 [154].', 'UC Irvine', 'a public university'))
      .toBe('UC Irvine enrolled 37,297 students in 2024 [154].')
  })

  it('keeps the noun of "The district" and the like', () => {
    expect(withIdentityLead('The district runs public K-12 schools [2].', 'Bethel School District 403'))
      .toBe('Bethel School District 403 is a district that runs public K-12 schools [2].')
    expect(withIdentityLead("Its own report counts 4,700 people served [31].", 'Ohio Valley Goodwill', 'a 501(c)(3) nonprofit'))
      .toBe("Ohio Valley Goodwill's own report counts 4,700 people served [31].")
    expect(withIdentityLead('The district enrolled 5,000 students [4].', 'Bethel School District 403'))
      .toBe('Bethel School District 403 enrolled 5,000 students [4].')
  })

  it('says "a university"', () => {
    expect(withIdentityLead('The university teaches liberal arts [1].', 'Washington and Lee University'))
      .toBe('Washington and Lee University is a university that teaches liberal arts [1].')
  })

  it('never writes a bare "X is an organisation." sentence (the owner, 2026-11-07)', () => {
    for (const text of ['It enrolled 37,297 students in 2024 [154].', 'Its own report counts 4,700 people served [31].', 'The district enrolled 5,000 students [4].', 'It runs camps [1].', 'It is a public research university [3].'])
      expect(withIdentityLead(text, 'Educationsuperhighway', 'a nonprofit')).not.toMatch(/\b(?:is|are) an? (?:organi[sz]ation|company|district)\s*[.!]/i)
  })

  it('leaves a name with abbreviation periods alone (it would split into several sentences)', () => {
    const text = 'It runs a care home [1].'
    expect(withIdentityLead(text, 'Caritas Sozialzentrum gGmbH St. Elisabeth')).toBe(text)
    expect(withIdentityLead(text, 'BrightWatt Partners Sp. z o.o.')).toBe(text)
  })

  it('leaves a name kept in lower case', () => {
    expect(withIdentityLead('It runs camps [1].', 'santa monica family ymca')).toBe('It runs camps [1].')
  })
})
