import { describe, expect, it } from 'vitest'
import { repairMojibake } from './TextRepair.js'
import { parseSalaryFromText } from './SalaryText.js'

describe('repairMojibake', () => {
  it("puts back UTF-8 read as Windows-1252 (RemoteOK's postings, 2026-10-05)", () => {
    expect(repairMojibake('Salary: Â£22 - Â£24 per hour')).toBe('Salary: £22 - £24 per hour')
    expect(repairMojibake('Iâ€™m a cafÃ© owner â€“ hiring now â€¦')).toBe('I’m a café owner – hiring now …')
    expect(repairMojibake('We\u00e2\u0080\u0099re hiring 10\u00e2\u0080\u009315 people')).toBe('We’re hiring 10–15 people')
    expect(parseSalaryFromText(repairMojibake('Salary: Â£22 - Â£24 per hour'))).toMatchObject({ min: 22, max: 24, currency: 'GBP', period: 'hour' })
  })

  it('leaves genuine text alone', () => {
    for (const text of ['São Paulo – café', 'Ã la carte?', 'Price: â 5', 'Zürich, Österreich, Ångström', 'RESPONSIBILITIES ‚Ä¢ Provide', '']) {
      expect(repairMojibake(text)).toBe(text)
    }
  })
})
