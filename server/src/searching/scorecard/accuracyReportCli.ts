/**
 * The accuracy guardrails over the real database, read-only (AccuracyGuardrails.ts; guardrails.md "Answer accuracy"):
 *
 *   npm run accuracy-report [-- OUT_DIR]   counts per check, and OUT_DIR/<check>.tsv (key, reason, message) for each failing employer
 *                                         (default python/experiments/guardrails_batch1/out/server_<check>.tsv)
 */
import 'dotenv/config'
import { mkdirSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { CACHE_DB_FILE } from '../../database/connection.js'
import { accuracyChecksFrom, accuracyScan, type AccuracyCheckName } from './AccuracyGuardrails.js'
import { loadScorecardConfig } from './CompanyScorecard.js'
import type { VersionsDb } from './ScoringVersions.js'

const outDir = path.resolve(process.argv[2] ?? '../python/experiments/guardrails_batch1/out')
const db = new DatabaseSync(CACHE_DB_FILE, { readOnly: true }) as unknown as VersionsDb
const result = accuracyScan(db, loadScorecardConfig())
mkdirSync(outDir, { recursive: true })
for (const check of ['citations', 'figures', 'helped', 'grave', 'summaries'] as AccuracyCheckName[]) {
  const rows = result.employers.flatMap((e) => e.problems[check].map((p) => `${e.key}\t${p.reason}\t${p.message.replace(/[\t\n]/g, ' ')}\n`))
  writeFileSync(path.join(outDir, `server_${check}.tsv`), `key\treason\tmessage\n${rows.join('')}`)
}
writeFileSync(path.join(outDir, 'server_ledger_export.tsv'), `key\n${result.withoutExport.map((k) => `${k}\n`).join('')}`)
for (const check of accuracyChecksFrom(result)) {
  console.log(`${check.ok ? 'ok  ' : 'FAIL'} ${check.name}: ${check.summary}`)
  for (const line of check.lines.filter((l) => !l.startsWith('examples'))) console.log(`       ${line}`)
}
