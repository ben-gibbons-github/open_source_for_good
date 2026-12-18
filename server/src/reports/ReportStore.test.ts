import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { afterAll, describe, expect, it } from 'vitest'
import { ReportStore } from './ReportStore.js'

// A store in a temporary file (never the live cache/reports.sqlite).
const dir = mkdtempSync(path.join(tmpdir(), 'reports-'))
afterAll(() => rmSync(dir, { recursive: true, force: true }))

describe('visitor reports (the owner, 2026-10-06)', () => {
  it('keeps a report, clipped, with the address only as a salted hash', () => {
    const store = new ReportStore(path.join(dir, 'a.sqlite'))
    const id = store.add({ kind: 'job', category: 'job_closed', message: '  This job closed last week.  ', targetKey: 'EURES|url:x', targetLabel: 'Nurse',
      contact: 'me@example.com', clientAddress: '203.0.113.7' }, 1_000)
    const [row] = store.since(0)
    expect(row).toMatchObject({ id, kind: 'job', category: 'job_closed', message: 'This job closed last week.', target_key: 'EURES|url:x', contact: 'me@example.com' })
    expect(String(row.client_hash)).toMatch(/^[0-9a-f]{24}$/)
    expect(JSON.stringify(row)).not.toContain('203.0.113.7')
    expect(store.add({ kind: 'site', category: 'other', message: 'x'.repeat(10_000) })).toBeGreaterThan(id)
    expect(String(store.since(id)[0].message)).toHaveLength(4000)
    store.close()
  })

  it("counts a visitor's recent reports for the rate limit, and keeps its salt across restarts", () => {
    const file = path.join(dir, 'b.sqlite')
    const store = new ReportStore(file)
    const hash = store.clientHash('198.51.100.1')
    for (const at of [1_000, 2_000, 900_000]) store.add({ kind: 'site', category: 'bug', message: 'It broke.', clientAddress: '198.51.100.1' }, at)
    expect(store.countSince(hash, 1_500)).toBe(2)
    expect(store.countSince(store.clientHash('198.51.100.2'), 0)).toBe(0)
    store.close()
    const again = new ReportStore(file)
    expect(again.clientHash('198.51.100.1')).toBe(hash)
    again.close()
  })
})
