import { describe, expect, it } from 'vitest'
import { parseSalaryField, parseSalaryFromText } from './SalaryText.js'

describe('salary fields as sources send them', () => {
  it('reads the usual Jooble shapes', () => {
    expect(parseSalaryField('$120k - $150k')).toMatchObject({ min: 120000, max: 150000, currency: 'USD', period: 'year' })
    expect(parseSalaryField('$18 - $32 per hour')).toMatchObject({ min: 18, max: 32, period: 'hour' })
    expect(parseSalaryField('$1,200 - $1,500 per week')).toMatchObject({ min: 1200, max: 1500, period: 'week' })
  })

  it('reads a yearly salary labelled per week as a year (2026-10-05)', () => {
    expect(parseSalaryField('$53,000 per week')).toMatchObject({ min: 53000, max: 53000, period: 'year' })
    expect(parseSalaryField('$85,000 - $95,000 per week')).toMatchObject({ period: 'year' })
  })

  it('reads yuan written CNY or RMB (2026-10-05)', () => {
    expect(parseSalaryField('cny25,000 - cny30,000 per month')).toMatchObject({ min: 25000, max: 30000, currency: 'CNY', period: 'month' })
    expect(parseSalaryField('RMB 8,800 per month')).toMatchObject({ currency: 'CNY', period: 'month' })
  })

  it("reads pay a nearby bonus or allowance doesn't own (the salaries yardstick's misses, 2026-10-05)", () => {
    expect(parseSalaryFromText('This job carries a $1,500 sign-on bonus, along with an hourly rate of $22. Benefits.'))
      .toMatchObject({ min: 22, max: 22, period: 'hour' })
    expect(parseSalaryFromText('Competitive pay and performance-based bonus: Annual Base Salary: $110,000 - $125,000 Annual Bonus: 20%'))
      .toMatchObject({ min: 110000, max: 125000, period: 'year' })
    expect(parseSalaryFromText('Sign-on bonus: $15,000Up to $48.44 per hour based on experience')).toMatchObject({ min: 48.44, period: 'hour' })
    // Still not pay: the bonus or package itself.
    expect(parseSalaryFromText('We offer bonus pay of $5,000 after 90 days.')).toBeNull()
    expect(parseSalaryFromText('A relocation package of $10,000 is available.')).toBeNull()
    expect(parseSalaryFromText('Sign-on bonus up to $5,000!')).toBeNull()
  })

  it("reads the salaries yardstick's misses of 2026-10-06: glued periods, New Mexico, reversed and unlabelled ranges, USD in Mexico", () => {
    expect(parseSalaryFromText('Starting at $17.00 per hourJob title: Associate Manager')).toMatchObject({ min: 17, period: 'hour' })
    expect(parseSalaryFromText('Salary$35.71 / hourRemote50% Remote')).toMatchObject({ min: 35.71, period: 'hour' })
    expect(parseSalaryFromText('Pay: $700-$900 / Weekly6:30am-Finish')).toMatchObject({ min: 700, max: 900, period: 'week' })
    expect(parseSalaryFromText('The starting pay range is $50-55 per hour.', { location: 'Albuquerque, New Mexico' }))
      .toMatchObject({ min: 50, max: 55, currency: 'USD', period: 'hour' })
    expect(parseSalaryFromText('Anticipated Pay Range: $220,000 – $180,000 Annually USD')).toMatchObject({ min: 180000, max: 220000, period: 'year' })
    expect(parseSalaryFromText('Partnership Development Manager\n£42,750 - £50,250 per year Permanent, full-time'))
      .toMatchObject({ min: 42750, max: 50250, currency: 'GBP', period: 'year' })
    expect(parseSalaryFromText('The salary range for this role is $1,800 - $2,300 per month (Gross in USD)', { location: 'Mexico, Remote' }))
      .toMatchObject({ min: 1800, max: 2300, currency: 'USD', period: 'month' })
    // Still not pay: a benefit's range, a single cost or allowance with its period, a word that only looks like a period.
    expect(parseSalaryFromText('Title\nWe offer $1,000 - $2,000 per year for your training budget.')).toBeNull()
    expect(parseSalaryFromText('Title\nShared accommodation at an affordable price (€350/month)')).toBeNull()
    expect(parseSalaryFromText('Title\n€500 monthly Wolt allowance')).toBeNull()
    expect(parseSalaryFromText('Title\nWe do have onsite accommodation if required at £26 - £43 per night (£370 - £470 per month).')).toBeNull()
    expect(parseSalaryFromText('Title\nWe pay $50 an Hourglass Award to the team')).toBeNull()
  })

  it("reads pay glued to the word before it, after a field's label, or in a bare period's label (2026-10-06)", () => {
    expect(parseSalaryFromText('the pay rate is up to$33/hour based on experience')).toMatchObject({ min: 33, period: 'hour' })
    expect(parseSalaryFromText('Food Service Attendant/CookBuffalo, NY$16.00-$17.00 per hour Weekday hours'))
      .toMatchObject({ min: 16, max: 17, currency: 'USD', period: 'hour' })
    expect(parseSalaryFromText('SALARY & BENEFITS: Hourly pay: $38.00 Annual Cash Bonus and Equity Options')).toMatchObject({ min: 38, period: 'hour' })
    expect(parseSalaryFromText('Paid time off 401k Salary: $90K We are accepting applications')).toMatchObject({ min: 90000, period: 'year' })
    expect(parseSalaryFromText('Schedule: Per Diem/As Needed/PRNCompensation: $19.00 per Hour Our hospital'))
      .toMatchObject({ min: 19, period: 'hour' })
    expect(parseSalaryFromText('SIGN-ON BONUS AVAILABLE FOR THIRD SHIFT! $20 per hour - Negotiable with experience.'))
      .toMatchObject({ min: 20, period: 'hour' })
    expect(parseSalaryFromText('Deine Gehaltsspanne liegt zwischen 16 - 19 € Stundenlohn - je nach Erfahrung'))
      .toMatchObject({ min: 16, max: 19, currency: 'EUR', period: 'hour' })
    expect(parseSalaryFromText('On-target earnings up to Â£42,070 Comprising a base salary of Â£33,000 - Â£36,770 An uncapped bonus'))
      .toMatchObject({ min: 33000, max: 36770, currency: 'GBP', period: 'year' })
  })

  it("leaves other dollars, other periods' perks and what the worker pays unread (2026-10-06)", () => {
    expect(parseSalaryFromText('Salary: NT$215 – NT$230 / hour')).toBeNull()
    expect(parseSalaryFromText('Salary: RD$210 – RD$250 / hour')).toBeNull()
    expect(parseSalaryFromText('In return, we provide: £12.71 per hour Free jewellery – from £25 - £55 per month!'))
      .toMatchObject({ min: 12.71, max: 12.71, period: 'hour' })
    expect(parseSalaryFromText('Stundenlohn ab 16 € - Spesen 14€ / Tag > 8 Stunden')).not.toMatchObject({ min: 14 })
    expect(parseSalaryFromText('pays weekly and salary is based on experience !! - ! We also offer $5,000 annually in Tuition reimbursement'))
      .toBeNull()
    expect(parseSalaryFromText('Counselling sessions (you pay £20 a session and we cover the rest)')).toBeNull()
    // A one-time sum (2026-10-06: "One-time USD $500 Monthly Stipend: ..." had been "$500 a month" for a Senior DevOps Engineer).
    expect(parseSalaryFromText('Title\nNew Hire Home-Office Setup: One-time USD $500 Monthly Stipend: USD $150 per month via a Brex Card')).toBeNull()
    expect(parseSalaryFromText('Title\nA one-off $2,000 payment for your home office.')).toBeNull()
    expect(parseSalaryFromText("we'd love to meet you Pay Rate: $80,000-$140,000 Job Description")).toMatchObject({ min: 80000, max: 140000 })
    expect(parseSalaryFromText("What's in it for you Pay: $16–$18/hour Schedule")).toMatchObject({ min: 16, max: 18, period: 'hour' })
  })

  it("reads German and Dutch pay statements (EURES, 2026-10-06: about 6% of its ads)", () => {
    const at = { location: 'Wien, Austria' }
    const nl = { location: 'Utrecht, Netherlands' }
    expect(parseSalaryFromText('Title\nDas Mindestentgelt für die Stelle als Masseur_in beträgt 2.160,00 EUR brutto pro Monat auf Basis Vollzeitbeschäftigung.', at))
      .toMatchObject({ min: 2160, currency: 'EUR', period: 'month' })
    expect(parseSalaryFromText('Title\nein Vergütungspaket mit einem monatlichen Bruttogehalt ab € 3.819,- (14malig auf Basis Vollzeit)', at))
      .toMatchObject({ min: 3819, period: 'month' })
    expect(parseSalaryFromText('Title\nEen basissalaris tussen de € 3.325 en € 4.550 bruto per maand; Een uitstekende salariëring', nl))
      .toMatchObject({ min: 3325, max: 4550, period: 'month' })
    expect(parseSalaryFromText('Title\nEen salaris van € 2.700,- tot € 4.500,- op basis van 40 uur', nl)).toMatchObject({ min: 2700, max: 4500, period: 'month' })
    expect(parseSalaryFromText('Title\nBruto jaarloon van €48.000 tot €62.000, afhankelijk van ervaring', nl)).toMatchObject({ min: 48000, max: 62000, period: 'year' })
    expect(parseSalaryFromText('Title\nEen bruto maandsalaris tot maximaal € 3.579 bij een 36-urige werkweek', nl)).toMatchObject({ min: 3579, period: 'month' })
    // "im Monat", "je Stunde", "in de maand": the period after the amount with its preposition (had been read as a year's pay).
    const de = { location: 'Halle, Germany' }
    expect(parseSalaryFromText('Title\nDie Vergütung liegt bei 8.200 bis 10.800 € brutto im Monat. Voll- und Teilzeit sind möglich.', de))
      .toMatchObject({ min: 8200, max: 10800, currency: 'EUR', period: 'month' })
    expect(parseSalaryFromText('Title\nWir zahlen 16,50 € brutto je Stunde.', de)).toMatchObject({ min: 16.5, period: 'hour' })
    expect(parseSalaryFromText('Title\nHet salaris is € 3.200 bruto in de maand.', nl)).toMatchObject({ min: 3200, period: 'month' })
    expect(parseSalaryFromText('Title\nMooi startsalaris vanaf €19/u €8 maaltijdcheques per gewerkte dag', { location: 'Gent, Belgium' }))
      .toMatchObject({ min: 19, period: 'hour' })
    // Not pay, whatever the words around it: a voucher with its month, and "en" before a year rather than a figure.
    expect(parseSalaryFromText('Title\nMonatlicher Einkaufsgutschein im Wert von 50 € nach deiner Wahl', at)).toBeNull()
    expect(parseSalaryFromText('Title\nUne prime de 1 000 € en 2027 pour les nouveaux arrivants.', { location: 'Lyon, France' })).toBeNull()
  })

  it('reads a period after gross or net, and a day rate written with its unit', () => {
    expect(parseSalaryFromText('Salary: €1300 gross per month, plus 13 days vacation')).toMatchObject({ min: 1300, currency: 'EUR', period: 'month' })
    expect(parseSalaryFromText('The compensation range is $2,500 - $4,500 USD GROSS per month as a contractor.'))
      .toMatchObject({ min: 2500, max: 4500, period: 'month' })
    expect(parseSalaryFromText('Substitute Teacher\n$135/day or $67.50/half-day. We are seeking dedicated people.')).toMatchObject({ min: 135, period: 'day' })
    expect(parseSalaryFromText('Travel is covered: $50/day per diem for meals.')).toBeNull()
    expect(parseSalaryFromText('Parking is $12/day downtown.')).toBeNull()
  })

  it('leaves amounts that fit no period unread', () => {
    expect(parseSalaryField('$40.31 per week')).toBeNull()
    expect(parseSalaryField('$2,000,000 per week')).toBeNull()
  })
})
