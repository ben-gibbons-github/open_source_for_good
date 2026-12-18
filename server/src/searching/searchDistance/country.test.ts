import { describe, expect, it } from 'vitest'

import { detectCountryFromLocation, isCountryName } from './country.js'
import { parseJobLocations } from './locationParts.js'

describe('detectCountryFromLocation', () => {
  it.each([
    // Bare cities and remote variants ("London(remote)" used to count as remote anywhere).
    ['London(remote)', 'united kingdom'], ['Remote - London', 'united kingdom'], ['Paris (remote)', 'france'], ['Berlin', 'germany'],
    ['Toronto', 'canada'], ['Sydney', 'australia'], ['Bangalore', 'india'], ['München', 'germany'], ['Lisbon', 'portugal'],
    // Country names in other languages or official form, regions, counties.
    ['Stockholm, Stockholms län, Sverige', 'sweden'], ['Italian Republic', 'italy'], ['Kýpros, Cyprus', 'cyprus'], ['Rīga, Latvia', 'latvia'],
    ['Toronto, Ontario', 'canada'], ['Montréal, Québec', 'canada'], ['Greater Vancouver, British Columbia', 'canada'],
    ['San Francisco, California', 'united states'], ['Baden-Württemberg', 'germany'], ['Göteborg, Västra Götalands län, Sverige', 'sweden'],
    ['Chantilly, Fairfax County', 'united states'], ['Belfast, Northern Ireland', 'united kingdom'], ['台北市信義區', 'taiwan'],
    // Codes, including ones shared by US states and countries.
    ['US', 'united states'], ['Remote - US', 'united states'], ['US-TX-Houston', 'united states'], ['IN-KA-Bangalore', 'india'],
    ['Austin, TX 78701', 'united states'], ['austin, tx', 'united states'], ['Valencia, CA', 'united states'], ['Toronto, ON, CA', 'canada'],
    ['Bengaluru, KA, IN', 'india'], ['Munich, BY, DE', 'germany'], ['Madrid, MD, ES', 'spain'], ['Bogotá, CO', 'colombia'],
    ['Perth, WA', 'australia'], ['Seattle, WA', 'united states'], ['Adelaide, SA', 'australia'], ['Riyadh, SA', 'saudi arabia'],
    ['Chur, GR, Switzerland', 'switzerland'], ['Sursee, LU, Switzerland', 'switzerland'],
    // Longest name wins; US towns named after places elsewhere.
    ['New Mexico', 'united states'], ['Albuquerque, NM', 'united states'], ['Paris, TX', 'united states'], ['Lebanon, TN', 'united states'],
    ['Jamaica, NY', 'united states'], ['Turkey, NC', 'united states'], ['43 New Scotland Avenue Albany, NY 12208', 'united states'],
    ['Reading, PA', 'united states'], ['Reading', 'united kingdom'], ['Atlanta, Georgia', 'united states'], ['San José, Costa Rica', 'costa rica'],
    ['Argentina, Colombia', 'argentina'],
  ])('reads "%s" as %s', (location, country) => {
    expect(detectCountryFromLocation(location)).toBe(country)
  })

  it.each(['Remote', '2 Locations', 'Unknown', 'Remote (EST)', 'Remote (PT)', 'EMEA', 'Worldwide', 'Remote, Europe', 'Birmingham'])(
    'finds no country in "%s"',
    (location) => {
      expect(detectCountryFromLocation(location)).toBeNull()
    },
  )

  it('recognizes a bare country name or code', () => {
    expect(isCountryName('Deutschland')).toBe(true)
    expect(isCountryName('DE')).toBe(true)
    expect(isCountryName('DEU')).toBe(true)
    expect(isCountryName('Berlin')).toBe(false)
  })
})

describe('parseJobLocations', () => {
  it('gives a trailing shared country to bare places but not to places qualified with their own', () => {
    expect(parseJobLocations('Austin; New York; Austin, TX; London, UK; United States')).toEqual([
      'Austin, United States',
      'New York, United States',
      'Austin, TX',
      'London, UK',
    ])
  })
})
