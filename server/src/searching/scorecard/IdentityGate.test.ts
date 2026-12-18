import { describe, expect, it } from 'vitest'
import { identityHoldReason } from './IdentityGate.js'

const source = (domain: string, n = 1) => ({ n, domain, date: '', title: domain, url: `https://${domain}/` })

describe('Identity gate', () => {
  it('holds back an employer the model doubts, or one resting on a job listing alone', () => {
    expect(identityHoldReason({ audit: { identity: 'doubtful' } }, [source('acme.com')], 'Acme')).toBe('identity doubtful')
    expect(identityHoldReason({ audit: { identity: 'consistent' } }, [source('jobbobs.com')], 'DOMALIANCE SERVICES')).toMatch(/too few independent sources/)
    expect(identityHoldReason({ audit: { identity: 'consistent' } }, [], 'U Les Commerçants')).toMatch(/too few independent sources \(0\)/)
  })

  it('publishes when the employer has its own site, an official register, or two independent sources', () => {
    expect(identityHoldReason({ audit: { identity: 'verified' } }, [source('abm.com'), source('indeed.com', 2)], 'ABM US')).toBeNull()
    expect(identityHoldReason({ audit: { identity: 'verified' } }, [source('randstad.be')], 'Randstad Belgium NV')).toBeNull()
    expect(identityHoldReason({ audit: { identity: 'verified' } }, [source('companyweb.be')], 'ACTIEF CONSTRUCT NV')).toBeNull()
    expect(identityHoldReason({ audit: { identity: 'verified' } }, [source('reuters.com'), source('bbc.co.uk', 2)], 'Unrelated Name Co')).toBeNull()
  })
})

import { secCik } from './PublicRecords.js'

describe('SEC company matching', () => {
  it("finds a listed parent that adds only a legal form or Holdings, never another organisation", () => {
    const companies = new Map([['KYNDRYL HOLDINGS', 1867072], ['AMAZON COM', 1018724], ['WALMART', 104169], ['ACME CHARITABLE FOUNDATION', 1]])
    expect(secCik(companies, 'KYNDRYL')).toBe(1867072)
    expect(secCik(companies, 'AMAZON')).toBe(1018724)
    expect(secCik(companies, 'WALMART')).toBe(104169)
    expect(secCik(companies, 'ACME')).toBeUndefined()
  })
})
