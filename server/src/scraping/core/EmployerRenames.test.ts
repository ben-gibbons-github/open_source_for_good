import { describe, expect, it } from 'vitest'
import { parseEmployerRenames, renamedEmployerJob, sameEmployerName } from './EmployerRenames.js'
import type { ScrapedJob } from './ScrapedJob.js'

const job = (company: string) => ({ name: 'Financial Crime Executive', company_name: company, source_url: 'https://apply.workable.com/j/B70DA6C84F' }) as ScrapedJob

describe('EmployerRenames', () => {
  const renames = parseEmployerRenames([
    '# Source|Name|New name',
    'Workable|Target|Target Group   # Target Group, UK (targetgroup.com), not Target Corporation',
    'WorkableSearch| target |Target Group',
    'EURES|Bold|Bold|ignored: the same name',
    'broken line',
  ].join('\n'))

  it('renames an employer only on the sources the file names, ignoring case', () => {
    expect(renamedEmployerJob('Workable', job('TARGET'), renames).company_name).toBe('Target Group')
    expect(renamedEmployerJob('WorkableSearch', job('Target'), renames).company_name).toBe('Target Group')
    expect(renamedEmployerJob('Workday', job('Target'), renames).company_name).toBe('Target')
    expect(renamedEmployerJob('Workable', job('Targetsmart'), renames).company_name).toBe('Targetsmart')
  })

  it('skips comments, broken lines and renames to the same name', () => {
    expect([...renames.keys()]).toEqual(['Workable', 'WorkableSearch'])
  })

  it('leaves the job itself alone when nothing applies, and drops a stale employer record when renamed', () => {
    const original = { ...job('Acme'), scrapedEmployer: { name: 'Acme' } } as ScrapedJob
    expect(renamedEmployerJob('Workable', original, renames)).toBe(original)
    const renamed = renamedEmployerJob('Workable', { ...job('Target'), scrapedEmployer: { name: 'Target' } } as ScrapedJob, renames)
    expect(renamed.scrapedEmployer).toBeUndefined()
  })

  it("reads a name that holds a spaced '|' or ends with one (a board's site title) as one name", () => {
    const titles = parseEmployerRenames(['Recruitee|VluchtelingenWerk | Vrijwilligers|VluchtelingenWerk Nederland   # its volunteers board',
      'OracleRecruiting|FAB ||First Abu Dhabi Bank'].join('\n'))
    expect(renamedEmployerJob('Recruitee', job('VluchtelingenWerk | Vrijwilligers'), titles).company_name).toBe('VluchtelingenWerk Nederland')
    expect(renamedEmployerJob('Recruitee', job('VluchtelingenWerk'), titles).company_name).toBe('VluchtelingenWerk')
    expect(renamedEmployerJob('OracleRecruiting', job('FAB |'), titles).company_name).toBe('First Abu Dhabi Bank')
  })

  it('fixes capitals and punctuation too, and knows a new spelling of the same employer from a different one', () => {
    const fixes = parseEmployerRenames(['Ashby|openai|OpenAI', 'Workday|Globalhr|RTX', 'iCIMS|Healthcare Services Group, Inc.|Healthcare Services Group'].join('\n'))
    expect(renamedEmployerJob('Ashby', job('openai'), fixes).company_name).toBe('OpenAI')
    expect(renamedEmployerJob('Workday', job('Globalhr'), fixes).company_name).toBe('RTX')
    const already = job('OpenAI')
    expect(renamedEmployerJob('Ashby', already, fixes)).toBe(already)
    // Its AI answer still describes it: kept.
    expect(sameEmployerName('openai', 'OpenAI')).toBe(true)
    expect(sameEmployerName('home depot', 'The Home Depot')).toBe(true)
    expect(sameEmployerName('healthcare services group, inc.', 'Healthcare Services Group')).toBe(true)
    // Another organisation's name: the answer researched under the old name goes.
    expect(sameEmployerName('globalhr', 'RTX')).toBe(false)
    expect(sameEmployerName('target', 'Target Group')).toBe(false)
  })

  it('renames the jobs of one board only, when a line gives its address prefix', () => {
    const boards = parseEmployerRenames([
      'Greenhouse|Archer|Archer Aviation|https://boards.greenhouse.io/archer',
      'Greenhouse|Archer|Archer Hotel|https://boards.greenhouse.io/archerhotel',
      'Jooble|Archer|Archer (feed)',
    ].join('\n'))
    const at = (url: string) => ({ ...job('Archer'), source_url: url }) as ScrapedJob
    expect(renamedEmployerJob('Greenhouse', at('https://boards.greenhouse.io/archer/jobs/1'), boards).company_name).toBe('Archer Aviation')
    expect(renamedEmployerJob('Greenhouse', at('https://boards.greenhouse.io/archerhotel/jobs/2'), boards).company_name).toBe('Archer Hotel')
    const elsewhere = at('https://job-boards.greenhouse.io/otherarcher/jobs/3')
    expect(renamedEmployerJob('Greenhouse', elsewhere, boards)).toBe(elsewhere)
    expect(renamedEmployerJob('Jooble', at('https://jooble.org/desc/1'), boards).company_name).toBe('Archer (feed)')
  })
})

