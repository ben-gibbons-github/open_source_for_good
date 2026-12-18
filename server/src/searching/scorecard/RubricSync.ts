/**
 * The apply layer's rubric step (scoringVersionsApply.ts): the employers whose rubric grade is new or changed since the last pass
 * (cache/rubric_grades.json against cache/rubric_applied.json) have their jobs moved to their new score level in the search index
 * (reindexEmployerScores), so search orders and filters by the rubric grades. The server only ever reads the grades.
 */
import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import type { ScrapedEmployer } from '../../scraping/ScrapedEmployer.js'
import { rubricGradesFile } from './RubricGrades.js'

export function rubricAppliedFile(): string {
  return path.resolve(process.cwd(), 'cache', 'rubric_applied.json')
}

function readApplied(): Record<string, number> {
  try {
    return JSON.parse(readFileSync(rubricAppliedFile(), 'utf8')) as Record<string, number>
  } catch {
    return {}
  }
}

/** Moves the jobs of every employer with a new or changed grade; returns how many employers. */
export async function syncRubricGrades(): Promise<number> {
  const file = rubricGradesFile()
  if (!file) return 0
  const applied = readApplied()
  const { reindexEmployerScores } = await import('../../searchIndex/searchIndexRuntime.js')
  let synced = 0
  for (const [key, grade] of Object.entries(file.grades)) {
    if (applied[key] === grade.gradedAt) continue
    reindexEmployerScores({ name: key } as unknown as ScrapedEmployer)
    applied[key] = grade.gradedAt
    synced += 1
    // Checkpoint now and then, so a long first pass that is stopped resumes where it was.
    if (synced % 500 === 0) writeApplied(applied)
    // 2026-11-05: leave the index free between small batches. Moving 12,000 employers back to back kept the write lock so busy that the
    // server's own synchronous index calls waited behind it (event-loop blocks of minutes, "UNIQUE constraint failed: jobs.rid").
    if (synced % 10 === 0) await new Promise<void>((resolve) => setTimeout(resolve, 40))
  }
  // A grade withdrawn from the export (2026-11-06: the uncited lean round) moves the employer's jobs back to the score it has without one.
  for (const key of Object.keys(applied)) {
    if (key in file.grades) continue
    reindexEmployerScores({ name: key } as unknown as ScrapedEmployer)
    delete applied[key]
    synced += 1
    if (synced % 10 === 0) await new Promise<void>((resolve) => setTimeout(resolve, 40))
  }
  if (synced > 0) writeApplied(applied)
  synced += await syncUngradedEmployers(new Set(Object.keys(file.grades)))
  return synced
}

export function rubricUngradedAppliedFile(): string {
  return path.resolve(process.cwd(), 'cache', 'rubric_ungraded_applied.json')
}

/**
 * The owner, 2026-11-09 ("employers with no rubric grade ranked above employers with rubric scores ... should absolutely never happen"): an employer without a
 * grade is unscored (SearchCompanyAiUnified), so the jobs of every ungraded employer that still stores medal-era numbers are moved to the unscored position in
 * the search index, once (cache/rubric_ungraded_applied.json lists the employers already moved; a graded employer is moved by the pass above).
 */
async function syncUngradedEmployers(graded: Set<string>): Promise<number> {
  let done: Record<string, number> = {}
  try { done = JSON.parse(readFileSync(rubricUngradedAppliedFile(), 'utf8')) as Record<string, number> } catch { /* first pass */ }
  const { getCacheDb } = await import('../../database/connection.js')
  const { reindexEmployerScores } = await import('../../searchIndex/searchIndexRuntime.js')
  const rows = getCacheDb().prepare(`SELECT DISTINCT employer_key AS k FROM scraped_employer_cache
    WHERE ai_score > 0 OR ai_impact_score > 0 OR employee_qol_score > 0 OR ai_red_flag_score > 0`).all() as Array<{ k: string }>
  let synced = 0
  for (const { k } of rows) {
    if (graded.has(k) || done[k] !== undefined) continue
    reindexEmployerScores({ name: k } as unknown as ScrapedEmployer)
    done[k] = Date.now()
    synced += 1
    if (synced % 500 === 0) { mkdirSync(path.dirname(rubricUngradedAppliedFile()), { recursive: true }); writeFileSync(`${rubricUngradedAppliedFile()}.tmp`, JSON.stringify(done)); renameSync(`${rubricUngradedAppliedFile()}.tmp`, rubricUngradedAppliedFile()) }
    if (synced % 10 === 0) await new Promise<void>((resolve) => setTimeout(resolve, 40))
  }
  if (synced > 0) { mkdirSync(path.dirname(rubricUngradedAppliedFile()), { recursive: true }); writeFileSync(`${rubricUngradedAppliedFile()}.tmp`, JSON.stringify(done)); renameSync(`${rubricUngradedAppliedFile()}.tmp`, rubricUngradedAppliedFile()) }
  return synced
}

function writeApplied(applied: Record<string, number>): void {
  const file = rubricAppliedFile()
  mkdirSync(path.dirname(file), { recursive: true })
  writeFileSync(`${file}.tmp`, JSON.stringify(applied))
  renameSync(`${file}.tmp`, file)
}
