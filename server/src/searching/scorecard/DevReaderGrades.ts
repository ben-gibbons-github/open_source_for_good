/**
 * Dev builds only (the owner, 2026-10-15: "add the vibe grades to the job tiles on the dev server"): each employer's averaged
 * blind reader grades, read from the git-ignored export cache/dev_reader_grades.json that a Claude session writes. Shown
 * beside the scores on dev tiles for comparison; never read where the server is the live site, and never used to score.
 */
import { existsSync, readFileSync, statSync } from 'node:fs'
import path from 'node:path'
import { hidesRedFlagEmployers } from './RedFlagHiding.js'

export interface DevReaderGrade { overall: number; impact: number; org: number; qol: number; readings: number; basis?: string }

const FILE = path.resolve(process.cwd(), 'cache', 'dev_reader_grades.json')
// The quick vibe grades (howToVibeGrade.md section 16, the owner 2026-11-07): the fallback for an employer no full reading has graded.
const QUICK_FILE = path.resolve(process.cwd(), 'cache', 'dev_quick_grades.json')
let cache: { mtimeMs: number; byKey: Map<string, DevReaderGrade> } | null = null
let quickCache: { mtimeMs: number; byKey: Map<string, DevReaderGrade> } | null = null

function quickGradeOf(key: string): DevReaderGrade | undefined {
  try {
    if (!existsSync(QUICK_FILE)) return undefined
    const mtimeMs = statSync(QUICK_FILE).mtimeMs
    if (!quickCache || quickCache.mtimeMs !== mtimeMs) {
      const parsed = JSON.parse(readFileSync(QUICK_FILE, 'utf8')) as { grades?: Record<string, DevReaderGrade> }
      quickCache = { mtimeMs, byKey: new Map(Object.entries(parsed.grades ?? {})) }
    }
    return quickCache.byKey.get(key)
  } catch {
    return undefined
  }
}

export function devReaderGradeOf(employerName: unknown): DevReaderGrade | undefined {
  if (hidesRedFlagEmployers() || process.env.NODE_ENV === 'production') return undefined
  const key = String(employerName ?? '').trim().toLowerCase()
  if (!key) return undefined
  if (!existsSync(FILE)) return quickGradeOf(key)
  try {
    const mtimeMs = statSync(FILE).mtimeMs
    if (!cache || cache.mtimeMs !== mtimeMs) {
      const parsed = JSON.parse(readFileSync(FILE, 'utf8')) as { grades?: Record<string, DevReaderGrade> }
      cache = { mtimeMs, byKey: new Map(Object.entries(parsed.grades ?? {})) }
    }
  } catch {
    return undefined
  }
  return cache.byKey.get(key) ?? quickGradeOf(key)
}
