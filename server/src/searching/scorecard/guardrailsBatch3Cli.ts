/**
 * Guardrails batch 3, read-only on the real data: runs the batch 3 checks, prints each one's counts and writes every failing key to
 * python/experiments/guardrails_batch3/out/<check>.tsv (the full lists behind the 20 examples the dev start prints).
 *
 *   npx tsx src/searching/scorecard/guardrailsBatch3Cli.ts            # all
 *   npx tsx src/searching/scorecard/guardrailsBatch3Cli.ts --config   # the configuration-level ones only (no database)
 */
import 'dotenv/config'
import { mkdirSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { CACHE_DB_FILE } from '../../database/connection.js'
import { loadScorecardConfig } from './CompanyScorecard.js'
import { configChecks, dataChecks, complianceCheck, type BatchResult } from './ConfigGuardrails.js'
import type { VersionsDb } from './ScoringVersions.js'

const OUT = path.resolve(process.cwd(), '../python/experiments/guardrails_batch3/out')

function write(r: BatchResult): void {
  const name = r.check.name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '')
  mkdirSync(OUT, { recursive: true })
  writeFileSync(path.join(OUT, `${name}.tsv`), ['key\tdetail', ...r.failing.map(([k, d]) => `${k}\t${d.replace(/[\t\n]/g, ' ')}`)].join('\n') + '\n')
  console.log(`${r.check.ok ? 'ok  ' : 'FAIL'} ${r.check.name}: ${r.check.summary}`)
  for (const line of r.check.lines.slice(0, 3)) console.log(`       ${line.slice(0, 260)}`)
}

const config = loadScorecardConfig()
const results = [...configChecks(config)]
if (!process.argv.includes('--config')) {
  const db = new DatabaseSync(CACHE_DB_FILE, { readOnly: true }) as unknown as VersionsDb
  results.push(complianceCheck(db))
  const pass = dataChecks(db, config)
  console.log(`[batch 3] stored-scorecard pass: ${pass.employers} employers in ${pass.seconds.toFixed(1)} s`)
  results.push(...pass.results)
}
for (const r of results) write(r)
console.log(`\n${results.length} checks, ${results.filter((r) => !r.check.ok).length} failed; lists in ${OUT}`)
