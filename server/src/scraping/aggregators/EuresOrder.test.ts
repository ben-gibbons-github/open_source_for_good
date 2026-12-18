import { describe, expect, it } from 'vitest'
import { euresCountryOrder } from './EuresAPI.js'

describe('EURES country order', () => {
  it('crawls never-finished countries first, then the least recently finished, smallest first on ties', () => {
    const counts: Array<[string, number]> = [['de', 661881], ['fr', 443443], ['be', 245369], ['mt', 2452], ['ch', 45524]]
    // France, Belgium and Malta finished in earlier runs; Germany and Switzerland never did.
    const finished = { fr: 3000, be: 1000, mt: 2000 }
    expect(euresCountryOrder(counts, finished)).toEqual(['ch', 'de', 'be', 'mt', 'fr'])
    expect(euresCountryOrder(counts, {})).toEqual(['mt', 'ch', 'be', 'fr', 'de'])
  })
})
