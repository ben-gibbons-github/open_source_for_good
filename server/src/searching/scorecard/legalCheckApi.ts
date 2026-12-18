import type { Express } from 'express'
import { legalSummary } from './LegalChecks.js'
import { overrideStatus } from './OverrideMode.js'
import { readFileSync } from 'node:fs'
import path from 'node:path'

/** Dev only (index.ts registers it when NODE_ENV is not production): GET /api/dev/legal-check, the popover's numbers, and
 * GET /api/dev/override, what override mode (npm run override) is running past for the red banner (OverrideBanner.tsx). */
export function registerLegalCheckApi(app: Express): void {
  app.get('/api/dev/legal-check', (_req, res) => {
    try {
      res.json(legalSummary())
    } catch (error) {
      res.status(500).json({ error: String(error) })
    }
  })
  // The scored-coverage popover (ScoredCoveragePopover.tsx; the owner, 2026-11-07): employers and jobs with a rubric grade, and their share
  // of all. python/rubric/scored_coverage.py writes the file every 5 minutes (a separate process: the server never scans its index for this).
  app.get('/api/dev/scored-coverage', (_req, res) => {
    try {
      res.json(JSON.parse(readFileSync(path.resolve(process.cwd(), 'cache', 'scored_coverage.json'), 'utf8')))
    } catch (error) {
      res.status(503).json({ error: `no coverage numbers yet: ${String(error).slice(0, 120)}` })
    }
  })
  app.get('/api/dev/override', (_req, res) => {
    try {
      res.json(overrideStatus())
    } catch (error) {
      res.status(500).json({ error: String(error) })
    }
  })
}
