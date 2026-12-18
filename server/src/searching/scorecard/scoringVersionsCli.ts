/**
 * The scoring versions without the server (ScoringVersions.ts; 2026-10-24).
 *
 *   npm run scoring-versions -- reposition      once, while no server runs: move every AI-scored employer's indexed jobs to their
 *                                               user-facing score position (2026-10-26; refuses while a server answers on PORT)
 *   npm run scoring-versions -- report          read-only: every stored scorecard's versions against the current ones, as
 *                                               the dev server's startup check reads them (the pipeline version derived as
 *                                               the server stamps it; exit 1 on any mismatch)
 *   npm run scoring-versions -- apply [--watch] while the dev server is down (it refuses to start on a mix of versions):
 *                                               rename stored jobs (data/employer-renames.txt, the server's pass), apply the recorded batch answers (hand re-records included) to the employer
 *                                               records as the server would, re-score the stored scorecards, stamp their
 *                                               versions and print the report; --watch repeats every minute. Refuses while
 *                                               a server answers on PORT (two writers would apply the same answers).
 *   npm run scoring-versions -- threshold list  every row of the server's guardrail_thresholds table (GuardrailThresholds.ts)
 *   npm run scoring-versions -- threshold set CHECK SCOPE VALUE --reason "..." [--by NAME]   (a lowered per-type agreement row also needs the owner's line in agent/owner_signoffs.txt)
 *                                               set one threshold (a reason is always required; a per-type agreement row below
 *                                               the global one needs it most). The dev server reads it at its next start.
 */
import 'dotenv/config'
import net from 'node:net'
import { DatabaseSync } from 'node:sqlite'
import { CACHE_DB_FILE } from '../../database/connection.js'
import { formatGuardrailReport, guardrailReport } from './DevGuardrails.js'
import { refreshUnloadedEmployers, unloadedEmployerKeys } from './UnloadedEmployers.js'
import { reloadHandAnswers } from './HandAnswers.js'
import { formatLegalReport, legalCheckReport, stampLegalChecks, writeLegalSummaryFile } from './LegalChecks.js'
import { formatVersionReport, scoringVersionReport, type VersionsDb } from './ScoringVersions.js'
import { formatThresholdRows, setThreshold, thresholdRows } from './GuardrailThresholds.js'
import { yellowFlagLog } from './ConfigGuardrails.js'
import { getCacheDb } from '../../database/connection.js'

function portAnswers(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const socket = net.connect({ host: '127.0.0.1', port })
    socket.once('connect', () => { socket.destroy(); resolve(true) })
    socket.once('error', () => resolve(false))
    socket.setTimeout(2000, () => { socket.destroy(); resolve(false) })
  })
}

async function report(): Promise<number> {
  const db = new DatabaseSync(CACHE_DB_FILE, { readOnly: true }) as unknown as VersionsDb
  // Employers on another pipeline version are not loaded by the server (UnloadedEmployers.ts): left out of the mismatch count, counted apart.
  const left = unloadedEmployerKeys()
  const result = scoringVersionReport({ db, derive: true, skipKeys: left })
  if (left.size > 0) console.log(`[ScoringVersions] ${left.size} employers on another pipeline version are NOT loaded by the dev server (as if never scored) until re-scored on ${result.current?.version}.`)
  if (process.argv.includes('--json')) {
    // 2026-10-26 (scoring_dashboard.py reads this): the same checks as the text report, as one JSON document on stdout.
    const guardrails = guardrailReport({ db })
    const json = {
      generatedAt: new Date().toISOString(),
      versions: { current: result.current, checked: result.checked, problems: result.problems, mismatches: result.mismatches.length },
      scorecards: guardrails.scorecards,
      guardrails: guardrails.checks,
      legal: legalCheckReport(db),
      yellow: yellowFlagLog(),
      thresholds: thresholdRows(db as unknown as DatabaseSync),
    }
    console.log(JSON.stringify(json))
    return result.problems.length > 0 || result.mismatches.length > 0 || guardrails.checks.some((check) => !check.ok) ? 1 : 0
  }
  console.log(formatVersionReport(result))
  // 2026-10-25: the owner's guardrails (DevGuardrails.ts, guardrails.md), as the dev server's start checks them.
  const guardrails = guardrailReport({ db })
  console.log(formatGuardrailReport(guardrails))
  // 2026-10-25: the legal double check (LegalChecks.ts). Printed, not failing: dev never stops for it, the release server does.
  console.log(formatLegalReport(legalCheckReport(db)))
  return result.problems.length > 0 || result.mismatches.length > 0 || guardrails.checks.some((check) => !check.ok) ? 1 : 0
}

// 2026-11-05 (server health): the layer's heavy passes. The category map (EmployerImpactCategoryStore) and the old reports (version,
// guardrail and legal checks: each reads every stored scorecard) used to run every 60 s beside the server and fought it for the
// database; the map is rebuilt when something changed (at most every 10 minutes) and the reports every 30 minutes.
const CATEGORIES_EVERY_MS = 10 * 60_000
const REPORTS_EVERY_MS = 30 * 60_000
let categoriesBuiltAt = 0
let reportsRunAt = 0

async function applyOnce(): Promise<void> {
  const { applyPass } = await import('./scoringVersionsApply.js')
  reloadHandAnswers()   // the file changes under a layer that runs for days (python/reach_follow_figure.py, backfills)
  const result = await applyPass()
  let tickAt = Date.now()   // 2026-12-15 (the owner's goal: optimize step 11 throughput): the seconds each stage after the pass takes are logged, to find the slow one
  const tick = (name: string): void => { console.log('[ApplyOnce] ' + name + ': ' + ((Date.now() - tickAt) / 1000).toFixed(1) + ' s'); tickAt = Date.now() }
  // 2026-11-04: the left-out employers, computed here and written for the server to read (it never scans the scorecards).
  try {
    console.log(`[scoring-versions] ${refreshUnloadedEmployers()} employer(s) left out for an out-of-date pipeline version (unloaded_employers.json written).`)
  } catch (error) {
    console.log(`[scoring-versions] unloaded_employers.json not written: ${(error as Error).message}`)
  }
  try {
    const { impactCategoriesFile, writeImpactCategoriesFile } = await import('../EmployerImpactCategoryStore.js')
    const { existsSync } = await import('node:fs')
    const changed = result.applied + result.rescored + (result.rubricSynced ?? 0) > 0
    const now = Date.now()
    if (!existsSync(impactCategoriesFile()) || (changed && now - categoriesBuiltAt > CATEGORIES_EVERY_MS) || now - categoriesBuiltAt > 6 * CATEGORIES_EVERY_MS) {
      const started = Date.now()
      const count = writeImpactCategoriesFile()
      categoriesBuiltAt = Date.now()
      console.log(`[scoring-versions] impact_categories.json written: ${count} employers with categories (${categoriesBuiltAt - started} ms).`)
    }
  } catch (error) {
    console.log(`[scoring-versions] impact_categories.json not written: ${(error as Error).message}`)
  }
  tick('unloaded + impact categories')
  console.log(`[scoring-versions] ${new Date().toISOString()}: ${result.renamed} stored job(s) renamed (data/employer-renames.txt), `
    + `${result.applied} recorded answer(s) applied${result.failed ? ` (${result.failed} unusable)` : ''}, ${result.rescored} scorecard(s) re-scored${result.rubricSynced === undefined ? '' : `, ${result.rubricSynced} rubric grade(s) moved in the search index`}.`)
  // 2026-12-15 (the owner's step 11 throughput goal): `apply --fast` skips the report stages below (version report, the three legal stages, the guardrail report: about 810 s of an 1,660 s run; go green reads none of them). A normal apply still runs them.
  if (process.argv.includes('--fast')) {
    console.log('[scoring-versions] --fast: version, legal and guardrail reports skipped (run a normal apply to refresh them).')
    return
  }
  if (Date.now() - reportsRunAt < REPORTS_EVERY_MS) return
  reportsRunAt = Date.now()
  console.log(formatVersionReport(scoringVersionReport()))
  tick('scoringVersionReport')
  try {
    stampLegalChecks()
    tick('stampLegalChecks')
    console.log(formatLegalReport(legalCheckReport()))
    tick('legalCheckReport')
    writeLegalSummaryFile()
    tick('writeLegalSummaryFile')   // what the dev server's popover serves: it never scans the scorecards itself
  } catch (error) {
    console.warn('[scoring-versions] The legal double check report failed:', error)
  }
  try {
    console.log(formatGuardrailReport(guardrailReport()))
    tick('guardrailReport')
  } catch (error) {
    console.warn('[scoring-versions] The guardrail report failed:', error)
  }
}

/**
 * 2026-10-26 (the owner: every surface shows the same scores): the index orders jobs by the user-facing scores, so after the
 * change every AI-scored employer's jobs move to their user-facing position, once, here. Refuses while a server answers on PORT
 * (it keeps the index itself; two writers would race).
 */
async function reposition(): Promise<number> {
  const port = Number(process.env.PORT) || 4200
  if (await portAnswers(port)) {
    console.error(`[scoring-versions] A server answers on port ${port}: it moves jobs itself. Nothing done.`)
    return 1
  }
  const { existsSync } = await import('node:fs')
  const { SEARCH_INDEX_FILE } = await import('../../searchIndex/searchIndexPaths.js')
  if (!existsSync(SEARCH_INDEX_FILE)) {
    console.log('[scoring-versions] No search index yet: nothing to move.')
    return 0
  }
  const runtime = await import('../../searchIndex/searchIndexRuntime.js')
  if (!runtime.getSearchIndex()) {
    console.error('[scoring-versions] The search index could not be opened. Nothing done.')
    return 1
  }
  const result = runtime.repositionScoredEmployers()
  console.log(`[scoring-versions] ${new Date().toISOString()}: reposition: ${result.moved} job(s) moved to their user-facing score position `
    + `(${result.employers} AI-scored employer(s) checked${result.failed ? `, ${result.failed} failed: run it again` : ''}).`)
  return result.failed > 0 ? 1 : 0
}

/** `threshold list` and `threshold set CHECK SCOPE VALUE --reason "..."` (the owner, 2026-10-26). */
function thresholdCommand(args: string[]): number {
  const [sub, ...rest] = args
  const db = getCacheDb() as unknown as DatabaseSync
  if (sub === 'list') {
    console.log(formatThresholdRows(thresholdRows(db)))
    return 0
  }
  if (sub !== 'set') {
    console.error('Usage: npm run scoring-versions -- threshold list | threshold set CHECK SCOPE VALUE --reason "..." [--by NAME]')
    return 2
  }
  const flag = (name: string) => { const i = rest.indexOf(name); return i >= 0 ? rest[i + 1] ?? '' : undefined }
  const [check, scope, value] = rest.filter((arg, i) => !arg.startsWith('--') && (i === 0 || !rest[i - 1].startsWith('--')))
  const reason = flag('--reason') ?? ''
  if (!check || !scope || value === undefined) {
    console.error('Usage: npm run scoring-versions -- threshold set CHECK SCOPE VALUE --reason "..." [--by NAME]')
    return 2
  }
  try {
    setThreshold(db, { check, scope, value: Number(value), reason, setBy: flag('--by') || 'claude' })
  } catch (error) {
    console.error(`[scoring-versions] ${error instanceof Error ? error.message : String(error)}. Nothing changed.`)
    return 1
  }
  console.log(`[scoring-versions] ${check} (${scope}) set to ${value}: the dev server reads it at its next start.`)
  return 0
}

async function main(): Promise<void> {
  const [command, ...flags] = process.argv.slice(2)
  if (command === 'threshold') {
    process.exit(thresholdCommand(flags))
  }
  if (command === 'report') {
    // exitCode, not process.exit: a large JSON document (report --json) must reach a pipe in full before the process ends.
    process.exitCode = await report()
    return
  }
  if (command === 'reposition') {
    process.exit(await reposition());
  }
  if (command !== 'apply') {
    console.error('Usage: npm run scoring-versions -- report [--json] | apply [--watch] | reposition | threshold list | threshold set CHECK SCOPE VALUE --reason "..."')
    process.exit(2)
  }
  const port = Number(process.env.PORT) || 4200
  // 2026-11-03 (the owner): the server never records to the employer database and no longer applies answers, so the apply runs
  // beside it by default; --stop-if-server restores the old refusal.
  if (flags.includes('--stop-if-server') && await portAnswers(port)) {
    console.error(`[scoring-versions] A server answers on port ${port}. Nothing done (--stop-if-server).`)
    process.exit(1)
  }
  // Applied answers reach the search index as the server's do (index.ts opens it the same way).
  const { existsSync } = await import('node:fs')
  const { SEARCH_INDEX_FILE } = await import('../../searchIndex/searchIndexPaths.js')
  if (existsSync(SEARCH_INDEX_FILE)) (await import('../../searchIndex/searchIndexRuntime.js')).getSearchIndex()
  await applyOnce()
  if (!flags.includes('--watch')) process.exit(0)
  for (;;) {
    await new Promise((resolve) => setTimeout(resolve, 60_000))
    if (flags.includes('--stop-if-server') && await portAnswers(port)) {
      console.log(`[scoring-versions] A server answers on port ${port} now: stopping (--stop-if-server).`)
      process.exit(0)
    }
    try {
      await applyOnce()
    } catch (error) {
      // The layer keeps running: one failed pass (a locked database, a bad answer) must not leave the server showing old scores.
      console.error('[scoring-versions] This pass failed; the next one runs in a minute:', error)
    }
  }
}

void main()
