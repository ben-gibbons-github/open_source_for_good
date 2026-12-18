import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { dropBlockedCitations } from './EmployerScorecardStore.js'
import { hostOf, loadSites, researchSiteRulesOn, siteBlocked, siteDecision } from './ResearchSites.js'

function sites(decisions: unknown, auto: unknown) {
  const dir = mkdtempSync(path.join(tmpdir(), 'research-sites-'))
  writeFileSync(path.join(dir, 'decisions.json'), JSON.stringify(decisions))
  writeFileSync(path.join(dir, 'auto.json'), JSON.stringify(auto))
  return loadSites(path.join(dir, 'decisions.json'), path.join(dir, 'auto.json'))
}

describe('research sites (python/research_sites.py)', () => {
  const loaded = sites({
    sites: {
      'justia.com': { decision: 'allow', by: 'claude', reason: 'terms allow reuse' },
      'classaction.org': { decision: 'block', by: 'claude', clause: 'data mining beyond your personal end use' },
      'comparably.com': { decision: 'allow', by: 'claude' },
    },
    patterns: [{ match: '(^|\\.)glassdoor\\.[a-z.]+$', decision: 'block', by: 'owner', reason: 'terms forbid automated collection' }],
  }, {
    sites: {
      'www.prnewswire.com': { verdict: 'block', reason: 'terms: bots' },
      'example.org': { verdict: 'clear' },
      'comparably.com': { verdict: 'block', reason: 'terms: reproduction' },
    },
  })

  it('reads hosts from addresses', () => {
    expect(hostOf('https://www.Glassdoor.co.uk/Reviews/x.htm')).toBe('glassdoor.co.uk')
    expect(hostOf('law.justia.com')).toBe('law.justia.com')
  })

  it('takes reviewed decisions first, by host, parent domain or pattern', () => {
    expect(siteDecision('https://law.justia.com/cases/x', loaded).decision).toBe('allow')
    expect(siteDecision('https://www.glassdoor.com/Reviews/a.htm', loaded).decision).toBe('block')
    expect(siteDecision('https://www.glassdoor.com.au/Overview/b.htm', loaded).decision).toBe('block')
    expect(siteDecision('classaction.org', loaded).decision).toBe('block')
    // A review overrides the automatic check.
    expect(siteDecision('comparably.com', loaded).decision).toBe('allow')
  })

  it('blocks on the automatic check alone; leaves what it clears or never read pending', () => {
    expect(siteDecision('https://www.prnewswire.com/news', loaded).decision).toBe('block')
    expect(siteDecision('https://example.org/a', loaded)).toEqual({ decision: 'pending', why: 'automatic check: clear' })
    expect(siteDecision('https://unknown.example/a', loaded)).toEqual({ decision: 'pending', why: 'not checked yet' })
  })
})

describe('summaries without blocked citations', () => {
  it('drops blocked numbers and the sentences resting only on them', () => {
    const text = 'Employees rate it 3.7 out of 5 [4]. It settled a wage case for $2M [7, 4]. It runs 200 stores [2].'
    expect(dropBlockedCitations(text, new Set([4]))).toBe('It settled a wage case for $2M [7]. It runs 200 stores [2].')
    expect(dropBlockedCitations(text, new Set())).toBe(text)
  })

  it('keeps uncited sentences and line breaks', () => {
    expect(dropBlockedCitations('Overview.\nReviews praise pay [3]. No lawsuits were found.', new Set([3]))).toBe('Overview.\nNo lawsuits were found.')
  })
})

describe('the switch (RESEARCH_SITE_RULES)', () => {
  it('is off unless turned on; off, nothing is blocked', () => {
    const was = process.env.RESEARCH_SITE_RULES
    delete process.env.RESEARCH_SITE_RULES
    expect(researchSiteRulesOn()).toBe(false)
    expect(siteBlocked('https://www.glassdoor.com/Reviews/a.htm')).toBe(false)
    process.env.RESEARCH_SITE_RULES = 'on'
    expect(researchSiteRulesOn()).toBe(true)
    if (was === undefined) delete process.env.RESEARCH_SITE_RULES
    else process.env.RESEARCH_SITE_RULES = was
  })
})
