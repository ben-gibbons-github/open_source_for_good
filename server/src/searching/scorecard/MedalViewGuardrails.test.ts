// Batch 4's three checks (MedalViewGuardrails.ts, 2026-10-25): the medal order, every medal shown in the tray, every medal shown to
// the agents. Read-only on the live configuration; the agents' file is a temp file built here (never server/cache).
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { afterAll, describe, expect, it } from 'vitest'
import { loadScorecardConfig, referenceAnswers, type ScorecardConfig } from './CompanyScorecard.js'
import { getTypeQuestions } from './ScoreLayer.js'
import type { StoredAnswer } from './DevGuardrails.js'
import { agentInputs, agentShownCheck, canonical, medalOrderCheck, readAgentFile, sampleStored, trayShownCheck, type AgentVisibilityFile } from './MedalViewGuardrails.js'
import { expectedAgentKeys, listedTypes, NEVER_TYPED, sampleAnswersAll } from './MedalVisibility.js'

const config = loadScorecardConfig()
const typeQuestions = getTypeQuestions()!
const dir = mkdtempSync(path.join(tmpdir(), 'medal-view-'))
afterAll(() => rmSync(dir, { recursive: true, force: true }))

/** The agents' file a correct python run would write, built here from the same expectation (no python). */
function goodFile(): AgentVisibilityFile {
  const agent: Record<string, string[]> = {}
  for (const type of listedTypes(typeQuestions)) agent[type] = expectedAgentKeys(config, type, typeQuestions)
  return { writtenAt: 'test', inputs: agentInputs(config, typeQuestions), gaps: [], agent }
}

function write(name: string, body: unknown): string {
  const file = path.join(dir, name)
  writeFileSync(file, typeof body === 'string' ? body : JSON.stringify(body))
  return file
}

describe('batch 4, the medal view', () => {
  it('the sampled trays are in the medal view order (the reference answers and two real-shaped employers)', () => {
    const stored: StoredAnswer[] = [
      { key: 'a', savedAtMs: 1, answers: referenceAnswers(config)!, weights: '', pipeline: '' },
      { key: 'b', savedAtMs: 1, answers: sampleAnswersAll('hospital_or_health_system'), weights: '', pipeline: '' },
    ]
    const check = medalOrderCheck(stored, config)
    expect(check.ok, check.lines.join('\n')).toBe(true)
    expect(sampleStored(stored, 1).map((s) => s.key)).toEqual(['a'])
  })

  it('the tray check passes on the live configuration and names a medal that is hidden without a pin', () => {
    expect(trayShownCheck(config, typeQuestions).ok).toBe(true)
    const hidden: ScorecardConfig = JSON.parse(JSON.stringify(config))
    hidden.medals!.hiddenLevels = { ...hidden.medals!.hiddenLevels, essential_needs: ['gold'] }
    const check = trayShownCheck(hidden, typeQuestions)
    expect(check.ok).toBe(false)
    expect(check.lines.join('\n')).toContain('hidden from the tray: essential_needs=gold')
  }, 900_000)

  it('the agents check passes on a file that shows every medal, and fails on each way of hiding one', () => {
    const good = goodFile()
    expect(agentShownCheck(config, good, typeQuestions).ok).toBe(true)

    // A medal dropped from one type's list.
    const dropped = JSON.parse(JSON.stringify(good)) as AgentVisibilityFile
    dropped.agent!.hospital_or_health_system = dropped.agent!.hospital_or_health_system.filter((k) => k !== 'essential_needs')
    const droppedCheck = agentShownCheck(config, dropped, typeQuestions)
    expect(droppedCheck.ok).toBe(false)
    expect(droppedCheck.lines.join('\n')).toContain('hospital_or_health_system: agents are not shown essential_needs')

    // A new gap (a medal the agents are not asked).
    const gap = JSON.parse(JSON.stringify(good)) as AgentVisibilityFile
    gap.gaps = ['accessibility', 'essential_needs']
    expect(agentShownCheck(config, gap, typeQuestions).ok).toBe(false)

    // The file written for another configuration (the inputs differ) is stale.
    const stale = JSON.parse(JSON.stringify(good)) as AgentVisibilityFile
    stale.inputs!.care_types = []
    const staleCheck = agentShownCheck(config, stale, typeQuestions)
    expect(staleCheck.ok).toBe(false)
    expect(staleCheck.summary).toContain('another configuration')
  })

  it('a missing or unreadable file fails with the script to run, and reads back a written one', () => {
    expect(agentShownCheck(config, null, typeQuestions).ok).toBe(false)
    expect(readAgentFile(path.join(dir, 'absent.json'))).toBeNull()
    expect(readAgentFile(write('broken.json', '{ not json')) ).toBeNull()
    const file = readAgentFile(write('good.json', goodFile()))
    expect(file?.agent?.[listedTypes(typeQuestions)[0]]).toBeDefined()
  })

  it('never checks a type no employer is given (other), and compares inputs whatever their key order', () => {
    expect(NEVER_TYPED).toEqual(['other'])
    expect(canonical({ b: 1, a: [2, { d: 1, c: 2 }] })).toBe(canonical({ a: [2, { c: 2, d: 1 }], b: 1 }))
  })
})
