import Database from 'better-sqlite3'
import { describe, expect, it } from 'vitest'
import { compactName, matchingCompanies } from './companyNameMatch.js'

function dbWith(names: string[]): Database.Database {
  const db = new Database(':memory:')
  db.exec('CREATE TABLE employers (id INTEGER PRIMARY KEY, employer_key TEXT, name TEXT)')
  const insert = db.prepare('INSERT INTO employers (id, employer_key, name) VALUES (?, ?, ?)')
  names.forEach((name, index) => insert.run(index + 1, name.toLowerCase(), name))
  return db
}

describe('matchingCompanies', () => {
  it('finds a company whose first word is one character, typed with or without the space', () => {
    const db = dbWith(['5 Legal', 'A Place for Mom', 'Legal Aid Foundation'])
    expect(matchingCompanies(db, '5 legal', { prefix: true })[0]).toMatchObject({ name: '5 Legal', match: 'exact' })
    expect(matchingCompanies(db, '5legal', { prefix: true })[0]).toMatchObject({ name: '5 Legal', match: 'exact' })
    expect(matchingCompanies(db, 'a place for mom', { prefix: true })[0]).toMatchObject({ name: 'A Place for Mom', match: 'exact' })
  })

  it('still finds multi-character first words and prefixes, and ignores queries under three characters', () => {
    const db = dbWith(['Code.org', 'KoBold Metals', 'Vi'])
    expect(matchingCompanies(db, 'code org', { prefix: true })[0]).toMatchObject({ name: 'Code.org', match: 'exact' })
    expect(matchingCompanies(db, 'kobold', { prefix: true })[0]).toMatchObject({ name: 'KoBold Metals', match: 'prefix' })
    expect(matchingCompanies(db, 'vi', { prefix: true })).toEqual([])
    expect(matchingCompanies(db, 'vi', { prefix: true, shortExact: true }).map((c) => c.name)).toEqual(['Vi'])
    expect(compactName('Code.org')).toBe('codeorg')
  })
})
