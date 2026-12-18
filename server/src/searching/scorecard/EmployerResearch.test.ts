import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import {
  buildQueries,
  countryOf,
  fold,
  mattersFirst,
  cutWords,
  employerHint,
  facetObjective,
  gatherEvidence,
  loadResearchConfig,
  recordFor,
  relevant,
  researchCompanyAiPrompt,
  type ResearchDeps,
  type ResearchRecord,
  type SearchResult,
} from './EmployerResearch.js'
import { checkPublicRecords, type RecordsSource } from './PublicRecords.js'
import { cleanName, employerDomain, norm, researchName } from './ResearchText.js'

// The live research against Python's (python/export_research.py): cached searches, robots.txt signals and public
// records for golden and practice employers, one made-up case for the edges, and the text rules on their own.

interface Search { facet: string; queries: string[]; objective: string; results: SearchResult[] }
interface Case {
  employerName: string
  prompt: string
  since: string
  searches: Search[]
  allowed: Record<string, boolean>
  publicRecords: {
    secTickerRows: Array<{ cik_str: number; title: string }>
    secSubmissions: Record<string, any>
    propublicaSearch: any
    propublicaOrgs: Record<string, any>
  }
  expected: {
    record: { company: string; location: string; context: string }
    name: string
    domain: string
    searchEvidence: string
    stats: Record<string, number>
    publicFacts: string[]
    publicAlarms: string[]
    prompt?: string
  }
}

const fixture = JSON.parse(readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'research_parity.json'), 'utf8')) as {
  /** The fixture's today (a date from a result's text is never after it). */
  today: string
  cases: Case[]
  /** Public records alone (no searches): SEC filings, alerts, nonprofits sharing a name. */
  recordCases: Array<Pick<Case, 'employerName' | 'since' | 'publicRecords'> & { company: string; location: string; expected: Pick<Case['expected'], 'publicFacts' | 'publicAlarms'> }>
  synthetic: { searches: Search[]; record: { name: string; inputs: Record<string, string> }; allowed: Record<string, boolean>; expected: Case['expected'] }
  units: Record<string, any[]>
}
const config = loadResearchConfig()

function depsFor(searches: Search[], allowed: Record<string, boolean>): ResearchDeps & { asked: Array<{ queries: string[]; objective: string }> } {
  const asked: Array<{ queries: string[]; objective: string }> = []
  return {
    asked,
    async search(queries, objective) {
      asked.push({ queries, objective })
      const found = searches.find((search) => JSON.stringify(search.queries) === JSON.stringify(queries))
      if (!found) throw new Error(`unexpected search: ${queries.join(' | ')}`)
      return { results: found.results, cost: 0.001, cached: false }
    },
    async allowed(url) {
      if (!(url in allowed)) throw new Error(`robots.txt asked about ${url}`)
      return allowed[url]
    },
  }
}

function recordsFor(testCase: { employerName: string; publicRecords: Case['publicRecords']; expected: { record?: { company: string } } }): RecordsSource {
  const inputs = testCase.publicRecords
  return {
    async secCompanies() {
      const map = new Map<string, number>()
      for (const row of inputs.secTickerRows) {
        if (!map.has(norm(row.title))) map.set(norm(row.title), row.cik_str)
      }
      return map
    },
    async secSubmissions(cik) {
      return inputs.secSubmissions[String(cik)] ?? null
    },
    async propublicaSearch(query) {
      expect(query).toBe(cleanName(testCase.expected.record?.company || testCase.employerName))
      return inputs.propublicaSearch
    },
    async propublicaOrganization(ein) {
      return inputs.propublicaOrgs[String(ein)] ?? null
    },
  }
}

function statsLikePython(stats: { requests: number; results: number; irrelevant: number; optedOut: number; duplicates: number; kept: number }) {
  return { requests: stats.requests, results: stats.results, irrelevant: stats.irrelevant, opted_out: stats.optedOut, duplicates: stats.duplicates, kept: stats.kept }
}

describe('live prompt-8.0 research matches python/search_first.py', () => {
  it('has cases that reach every path', () => {
    expect(fixture.cases.length).toBeGreaterThanOrEqual(15)
    expect(fixture.cases.some((c) => c.expected.stats.opted_out > 0)).toBe(true)
    expect(fixture.cases.some((c) => c.expected.domain)).toBe(true)
    expect(fixture.cases.some((c) => c.searches.some((search) => search.objective.includes('hiring for roles such as')))).toBe(true)
    const records = [...fixture.cases, ...fixture.recordCases]
    expect(records.some((c) => c.expected.publicAlarms.length > 0)).toBe(true)
    expect(records.some((c) => c.expected.publicFacts.some((fact) => fact.startsWith('SEC:')))).toBe(true)
    expect(records.some((c) => c.expected.publicFacts.some((fact) => fact.includes('share this name')))).toBe(true)
    expect(records.some((c) => c.expected.publicFacts.some((fact) => fact.startsWith('IRS 990') && !fact.includes('share')))).toBe(true)
    expect(fixture.cases.filter((c) => c.expected.prompt).length).toBeGreaterThan(0)
  })

  it('cleans names, reads websites and tells relevant results apart as Python does', () => {
    for (const [name, expected] of fixture.units.cleanName) expect(cleanName(name), name).toBe(expected)
    const generic = new Set(config.genericNameWords ?? [])
    for (const [name, expected] of fixture.units.researchName) expect(researchName(name, generic), name).toBe(expected)
    for (const [name, expected] of fixture.units.norm) expect(norm(name), name).toBe(expected)
    for (const [context, expected] of fixture.units.domain) expect(employerDomain(context), context).toBe(expected)
    for (const [result, name, domain, expected] of fixture.units.relevant) expect(relevant(result, name, domain), JSON.stringify([result, name])).toBe(expected)
    for (const [text, dropped, spaced] of fixture.units.fold) {
      expect(fold(text), text).toBe(dropped)
      expect(fold(text, ' '), text).toBe(spaced)
    }
    for (const [location, expected] of fixture.units.countryOf) expect(countryOf(location, config), location).toBe(expected)
    for (const [results, name, expected] of fixture.units.mattersFirst) {
      expect(mattersFirst(results, name, config.matterStopwords ?? []).map((result) => result.title), name).toEqual(expected)
    }
  })

  it('says which employer is meant in the same words (website, a job, the start of its "about")', () => {
    for (const [text, limit, expected] of fixture.units.cutWords) expect(cutWords(text, limit), text).toBe(expected)
    for (const [context, expected] of fixture.units.hint) {
      expect(employerHint({ name: 'Acme', company: 'Acme', location: 'X', context }, config.employerHint!), context).toBe(expected)
    }
  })

  it('builds the same queries and objectives', () => {
    for (const [location, expected] of fixture.units.queries) {
      const record: ResearchRecord = { name: 'Acme', company: 'Acme', location, context: '' }
      const queries = Object.fromEntries(buildQueries(record, config.queryTemplates).map(({ facet, queries: many }) => [facet, many]))
      expect(queries, location).toEqual(expected)
    }
    for (const [location, expected] of fixture.units.objectives) {
      expect(facetObjective({ name: 'Acme', company: 'Acme Inc', location, context: '' }, 'identity', config), location).toBe(expected)
    }
  })

  it('reads the employer from the prompt and gathers the same evidence', async () => {
    for (const testCase of fixture.cases) {
      const record = recordFor(testCase.prompt, testCase.employerName)
      expect({ company: record.company, location: record.location, context: record.context }, testCase.employerName).toEqual(testCase.expected.record)
      expect(cleanName(record.company || record.name)).toBe(testCase.expected.name)
      expect(employerDomain(record.context)).toBe(testCase.expected.domain)
      const deps = depsFor(testCase.searches, testCase.allowed)
      const { evidence, stats } = await gatherEvidence(record, deps, config, fixture.today)
      expect(deps.asked, testCase.employerName).toEqual(testCase.searches.map(({ queries, objective }) => ({ queries, objective })))
      expect(evidence, testCase.employerName).toBe(testCase.expected.searchEvidence)
      expect(statsLikePython(stats), testCase.employerName).toEqual(testCase.expected.stats)
    }
  })

  it('gathers the same evidence at the edges (made-up results)', async () => {
    const { searches, record: raw, allowed, expected } = fixture.synthetic
    const record: ResearchRecord = { name: raw.name, company: raw.inputs.company, location: raw.inputs.location, context: raw.inputs.employer_context }
    expect(employerDomain(record.context)).toBe(expected.domain)
    const { evidence, stats } = await gatherEvidence(record, depsFor(searches, allowed), config, fixture.today)
    expect(evidence).toBe(expected.searchEvidence)
    expect(statsLikePython(stats)).toEqual(expected.stats)
  })

  it('finds the same public records', async () => {
    for (const testCase of fixture.cases) {
      const record = recordFor(testCase.prompt, testCase.employerName)
      const result = await checkPublicRecords(record, recordsFor(testCase), config.publicRecords, testCase.since)
      expect(result.facts, testCase.employerName).toEqual(testCase.expected.publicFacts)
      expect(result.alarms, testCase.employerName).toEqual(testCase.expected.publicAlarms)
    }
    for (const testCase of fixture.recordCases) {
      const record: ResearchRecord = { name: testCase.employerName, company: testCase.company, location: testCase.location, context: '' }
      const result = await checkPublicRecords(record, recordsFor({ ...testCase, expected: { record } }), config.publicRecords, testCase.since)
      expect(result.facts, testCase.employerName).toEqual(testCase.expected.publicFacts)
      expect(result.alarms, testCase.employerName).toEqual(testCase.expected.publicAlarms)
    }
  })

  it('finishes the prompt as the batch notebook does', async () => {
    for (const testCase of fixture.cases.filter((c) => c.expected.prompt)) {
      const researched = await researchCompanyAiPrompt(testCase.prompt, testCase.employerName, {
        deps: depsFor(testCase.searches, testCase.allowed),
        records: recordsFor(testCase),
        today: new Date(2026, 8, 30),
      })
      expect(researched.prompt, testCase.employerName).toBe(testCase.expected.prompt)
      expect(researched.prompt).not.toContain(config.invalidJsonLine)
      expect(researched.stats.searchCost).toBeCloseTo(0.004)
    }
  })
})
