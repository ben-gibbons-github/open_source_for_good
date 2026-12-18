import { beforeAll, describe, expect, it } from 'vitest'
import { TRAY_SHARDS, trayChecks } from './scoringLockTray.js'

// The scoring lock's tray checks, shard 5 of TRAY_SHARDS (scoringLockTray.ts; the other checks are in ScoringLock.test.ts).
describe('Scoring lock tray (shard 5)', () => {
  let found: Awaited<ReturnType<typeof trayChecks>>
  beforeAll(async () => { found = await trayChecks(4, TRAY_SHARDS) }, 3_600_000)

  it('covers its share of the stored employers', () => expect(found.checked).toBeGreaterThan(0))
  it("shows in the tray each answer's real score for every stored employer", () => expect(found.realScore.slice(0, 20)).toEqual([]))
  it("shows in the tray only points of 0 or more, the employer's own answer earning its share", () => expect(found.points.slice(0, 20)).toEqual([]))
  it('never shows a higher medal scoring or earning less than a lower one, for any stored employer', () => {
    expect(found.medals.length, found.medals.slice(0, 20).join('\n')).toBe(0)
  })
})
