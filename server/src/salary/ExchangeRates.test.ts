import { describe, expect, it } from 'vitest'
import { parseEcbRates, ratesFrom } from './ExchangeRates.js'

const XML = `<gesmes:Envelope><Cube><Cube time='2026-10-06'><Cube currency='USD' rate='1.0800'/><Cube currency='GBP' rate='0.8500'/><Cube currency='JPY' rate='160.00'/></Cube></Cube></gesmes:Envelope>`

describe('exchange rates for showing pay in the visitor\'s currency (2026-10-06)', () => {
  it("reads the ECB's daily rates as dollars per unit", () => {
    const { date, perEur } = parseEcbRates(XML)
    expect(date).toBe('2026-10-06')
    const rates = ratesFrom(date, perEur)
    expect(rates.usdPerUnit.USD).toBe(1)
    expect(rates.usdPerUnit.EUR).toBeCloseTo(1.08, 6)
    expect(rates.usdPerUnit.GBP).toBeCloseTo(1.08 / 0.85, 6)
    expect(rates.usdPerUnit.JPY).toBeCloseTo(1.08 / 160, 9)
    // The ECB doesn't publish Taiwan's dollar: the rough table's rate, marked approximate.
    expect(rates.approximate).toContain('TWD')
    expect(rates.approximate).not.toContain('GBP')
  })

  it('falls back to the rough table when the ECB gives nothing', () => {
    const rates = ratesFrom(null, {})
    expect(rates.date).toBeNull()
    expect(rates.usdPerUnit.EUR).toBeGreaterThan(0)
  })
})
