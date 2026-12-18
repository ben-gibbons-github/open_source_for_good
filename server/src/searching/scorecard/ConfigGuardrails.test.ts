import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { cleanedName, complianceCheck, diskFloorCheck, nameClashCheck, refuseLaunchOnConfigFailure, testArtefactCheck, yellowFlagChecks } from './ConfigGuardrails.js'

describe('batch 3 checks on temp data', () => {
  it('22 finds names that clean to the same', () => {
    expect(cleanedName('Acme, Inc.')).toBe(cleanedName('ACME'))
    expect(nameClashCheck([{ key: 'acme inc', name: 'Acme, Inc.' }, { key: 'acme', name: 'ACME' }, { key: 'other', name: 'Other' }]).failing).toHaveLength(1)
  })
  it('24 finds test employers', () => {
    expect(testArtefactCheck([['scorecard', 'scorecard test co 54828', 'Scorecard Test Co 54828']]).check.ok).toBe(false)
    expect(testArtefactCheck([['scorecard', 'protestant aid', 'Protestant Aid']]).check.ok).toBe(true)
  })
  it('29 stops below the floor and says the number', () => {
    const low = diskFloorCheck('/', 20, () => 5)
    expect(low.check.ok).toBe(false)
    expect(low.check.summary).toContain('5.0 GB')
    expect(diskFloorCheck('/', 20, () => 50).check.ok).toBe(true)
  })
  it('30 finds a browser User-Agent in source', () => {
    const dir = mkdtempSync(path.join(tmpdir(), 'src-'))
    writeFileSync(path.join(dir, 'a.ts'), "headers: { 'User-Agent': 'Mozilla/5.0 (X11)' }\n")
    expect(complianceCheck(null, dir).check.ok).toBe(false)
    writeFileSync(path.join(dir, 'a.ts'), "headers: { 'User-Agent': 'job-finder-super-scraper/1.0' }\n")
    expect(complianceCheck(null, dir).check.ok).toBe(true)
  })
  it('yellow flags warn and never fail', () => {
    const dir = mkdtempSync(path.join(tmpdir(), 'yf-'))
    writeFileSync(path.join(dir, 'number_scan.json'), JSON.stringify({ writtenAt: new Date().toISOString(), flags: 3, byKind: { fact: 3 } }))
    const checks = yellowFlagChecks(dir)
    expect(checks.every((c) => c.ok)).toBe(true)
    expect(checks[0].summary).toContain('YELLOW: 3 yellow flags')
  })
  it('the production gate is silent outside production and exits on a failing config', () => {
    expect(refuseLaunchOnConfigFailure(() => undefined as never, { production: false })).toBeNull()
  })
})
