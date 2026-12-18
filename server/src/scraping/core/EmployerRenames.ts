import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { canonicalEmployerName } from './EmployerNameAlias.js'
import { buildScrapedJobKey } from './JobKey.js'
import type { ScrapedJob } from './ScrapedJob.js'

// Employer names two organisations share, and wrong names (board IDs, slugs, legal entities; python/employer_names.py).
// Employer AI is keyed by name, so every job named "Target" got the one score
// researched for "Target": Target Corporation's 15,616 jobs got Target Group's (a UK financial-services firm with 3 jobs
// on Workable). data/employer-renames.txt names the smaller organisation's jobs apart, by the source they come from:
//
//   Source|Name|New name[|Address prefix]   e.g.  Workable|Target|Target Group
//                                                 Greenhouse|Archer|Archer Aviation|https://boards.greenhouse.io/archer
//
// Source is the scraper component; Name matches the job's employer name ignoring case. An address prefix limits a line to
// the jobs whose address starts with it: one board, where two organisations of one name are on the same platform (a line
// with a prefix wins over one without). The hand-made lines come first;
// python/experiments/2026-10-01_name_clash_detection.ipynb writes the detected ones after its marker line (names split
// by their ads' wording, each confirmed as a different organisation by a model). Applied to every job as it's saved
// (ScrapedJobsDb.ts), and once to the jobs already stored whenever the file changes (renameStoredEmployerJobs).

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
export const EMPLOYER_RENAMES_FILE = process.env.EMPLOYER_RENAMES_FILE?.trim() || path.resolve(moduleDir, '../../../data/employer-renames.txt')

interface RenameRule {
  newName: string
  /** Only jobs whose address starts with this (one board of the source); '' for every job of the source. */
  prefix: string
}
type Renames = Map<string, Map<string, RenameRule[]>>
let loaded: { mtimeMs: number; renames: Renames; hash: string } | null = null

export function employerNameKey(name: unknown): string {
  return String(name ?? '').trim().toLowerCase()
}

/** A line's fields, split at each '|' except one with a space before it and a space or '|' after it: a name may hold a
 * spaced one ("VluchtelingenWerk | Vrijwilligers", a board's site title) or end with one ("FAB |"), which a plain split
 * cut into the wrong fields until 2026-10-05. A separator may still have spaces on one side ("Source| name |New name"). */
export function renameFields(line: string): string[] {
  return line.split(/(?<!\s)\||(?<=\s)\|(?![\s|])/).map((part) => part.trim())
}

/** Source -> (employer name key -> its rules, those with an address prefix first), from the file's text. */
export function parseEmployerRenames(text: string): Renames {
  const renames: Renames = new Map()
  for (const raw of text.split('\n')) {
    const line = raw.replace(/\s+#.*$/, '').trim()
    if (!line || line.startsWith('#')) continue
    const [source, name, newName, prefix = ''] = renameFields(line)
    // A line that only fixes capitals or punctuation ("openai" -> "OpenAI") counts too.
    if (!source || !name || !newName || name === newName) continue
    const bySource = renames.get(source) ?? new Map<string, RenameRule[]>()
    const rules = (bySource.get(employerNameKey(name)) ?? []).filter((rule) => rule.prefix !== prefix)
    rules.push({ newName, prefix })
    rules.sort((a, b) => b.prefix.length - a.prefix.length)
    bySource.set(employerNameKey(name), rules)
    renames.set(source, bySource)
  }
  return renames
}

function ruleFor(rules: readonly RenameRule[] | undefined, sourceUrl: unknown): RenameRule | undefined {
  const url = String(sourceUrl ?? '')
  return rules?.find((rule) => !rule.prefix || url.startsWith(rule.prefix))
}

function current(): { renames: Renames; hash: string } {
  let mtimeMs = -1
  try {
    mtimeMs = statSync(EMPLOYER_RENAMES_FILE).mtimeMs
  } catch {
    // No file: nothing renamed.
  }
  if (!loaded || loaded.mtimeMs !== mtimeMs) {
    const text = mtimeMs >= 0 ? readFileSync(EMPLOYER_RENAMES_FILE, 'utf8') : ''
    loaded = { mtimeMs, renames: parseEmployerRenames(text), hash: createHash('sha1').update(text).digest('hex').slice(0, 12) }
  }
  return loaded
}

/** The job with its employer renamed when the file names it apart for this source (the same job otherwise). */
export function renamedEmployerJob(componentName: string, job: ScrapedJob, renames: Renames = current().renames): ScrapedJob {
  const newName = ruleFor(renames.get(componentName)?.get(employerNameKey(job.company_name)), job.source_url)?.newName
  return newName && newName !== job.company_name ? { ...job, company_name: newName, scrapedEmployer: undefined } : job
}

/**
 * Whether two names are spellings of one employer (the same key, or the same canonical name, as EmployerNameAlias.ts
 * reads them: "Home Depot" and "The Home Depot"). Its AI answer then still describes it, and isn't dropped.
 */
export function sameEmployerName(name: string, newName: string): boolean {
  if (employerNameKey(name) === employerNameKey(newName)) return true
  const canonical = canonicalEmployerName(name)
  return canonical !== '' && canonical === canonicalEmployerName(newName)
}

// EMPLOYER_RENAMES_MARKER_DIR: tests keep their pass records in a temp directory (never the server's).
const MARKER_DIR = process.env.EMPLOYER_RENAMES_MARKER_DIR?.trim() || path.resolve(moduleDir, '../../../cache/source-purge')
// The batch notebook adds detected renames to the file (python/name_clashes.py) while the server runs.
const WATCH_MS = 5 * 60_000
let watchTimer: NodeJS.Timeout | null = null
const JOB_POSTING_URL = /- Job posting URL: (\S+)/

/**
 * Renames the stored jobs the file names apart (in the jobs DB and the search index, keeping when each was last seen),
 * and drops the AI answer of a name whose prompt was built from one of the jobs that moved: it researched the other
 * organisation, so the name is asked again from one of its own jobs. Runs once per version of the file.
 */
let inFlight: Promise<number> | null = null

export function renameStoredEmployerJobs(): Promise<number> {
  // The startup run and the watch never overlap: a second call waits for the one under way.
  inFlight ??= renameStoredEmployerJobsOnce().finally(() => { inFlight = null })
  return inFlight
}

/**
 * The rules applied by the last finished pass, one signature per source and name (2026-10-17: every pass went through all
 * of the file's ~6,000 lines, reading the full stored jobs of large employers once per rule, in blocking chunks, and started
 * over after every restart; the dev server hung for seconds at a time). A pass now handles only the names whose rules are
 * new or changed. With no record (a first run), every name is handled, as before.
 */
const APPLIED_FILE = path.join(MARKER_DIR, 'employer-renames-applied.json')

export function renameSignature(componentName: string, nameKey: string, rules: unknown): string {
  return `${componentName}\u0000${nameKey}\u0000${JSON.stringify(rules)}`
}

export function currentRenameSignatures(): string[] {
  const out: string[] = []
  for (const [componentName, names] of current().renames) for (const [nameKey, rules] of names) out.push(renameSignature(componentName, nameKey, rules))
  return out
}

function appliedSignatures(): Set<string> | null {
  try {
    return new Set(JSON.parse(readFileSync(APPLIED_FILE, 'utf8')) as string[])
  } catch {
    return null
  }
}

async function renameStoredEmployerJobsOnce(): Promise<number> {
  const { renames, hash } = current()
  const marker = path.join(MARKER_DIR, `employer-renames-${hash}`)
  if (renames.size === 0 || existsSync(marker)) return 0
  const applied = appliedSignatures()
  const { getSearchIndex } = await import('../../searchIndex/searchIndexRuntime.js')
  const store = getSearchIndex()?.store
  if (!store) return 0
  const { readStoredJobs, rewriteStoredJobPayloads } = await import('../db/ScrapedJobsDb.js')
  const jobKeysOf = store.db.prepare('SELECT job_key FROM jobs WHERE component_id = ? AND employer_key = ?')
  const { readScrapedEmployerAiPrompt } = await import('../../database/rows.js')
  const movedUrlsByName = new Map<string, Set<string>>()
  let renamed = 0
  let answersDropped = 0
  for (const [componentName, names] of renames) {
    const componentId = store.componentIdOf(componentName)
    if (componentId === undefined) continue
    for (const [nameKey, rules] of names) {
      if (applied?.has(renameSignature(componentName, nameKey, rules))) continue
      const keysOf = (key: string) => (jobKeysOf.all(componentId, key) as Array<{ job_key: string }>).map((row) => row.job_key)
      const keys = keysOf(nameKey)
      if (keys.length > 0) {
        // A job without an ID or address is keyed by its employer name too: renaming it would orphan its row, so it's left.
        const moved = readStoredJobs(componentName, keys)
          .map(({ jobKey, job, lastSeenMs }) => ({ jobKey, before: job, job: renamedEmployerJob(componentName, job, renames), lastSeenMs }))
          .filter(({ jobKey, before, job }) => job !== before && buildScrapedJobKey(job) === jobKey)
        renamed += await rewriteStoredJobPayloads(componentName, moved)
      }
      for (const { newName } of rules) {
        // The jobs under the new name (renamed now or before): an AI answer for the old name asked from one of them is wrong,
        // unless the new name is only another spelling of the same employer (wrong names fixed, 2026-10-02).
        if (sameEmployerName(nameKey, newName)) continue
        // Only a name with an answer asked from a job's address can be wrong: read the new name's jobs (the costly part)
        // just then, once a pass for each name.
        const promptUrl = JOB_POSTING_URL.exec(readScrapedEmployerAiPrompt(nameKey) ?? '')?.[1]
        if (!promptUrl) continue
        const urlsKey = `${componentName}\u0000${employerNameKey(newName)}`
        let movedUrls = movedUrlsByName.get(urlsKey)
        if (!movedUrls) {
          movedUrls = new Set(readStoredJobs(componentName, keysOf(employerNameKey(newName)))
            .map(({ job }) => String(job.source_url ?? '').trim()).filter(Boolean))
          movedUrlsByName.set(urlsKey, movedUrls)
          await new Promise<void>((resolve) => setImmediate(resolve))
        }
        const urls = movedUrls
        if (urls.size > 0 && await clearEmployerAiAnswer(nameKey, (prompt) => urls.has(JOB_POSTING_URL.exec(prompt)?.[1] ?? ''))) answersDropped += 1
      }
      await new Promise<void>((resolve) => setImmediate(resolve))
    }
  }
  mkdirSync(MARKER_DIR, { recursive: true })
  writeFileSync(APPLIED_FILE, JSON.stringify(currentRenameSignatures()))
  writeFileSync(marker, `${new Date().toISOString()} renamed ${renamed} job(s); dropped ${answersDropped} AI answer(s)\n`)
  console.log(`[EmployerRenames] Renamed ${renamed} stored job(s) to the names in ${path.basename(EMPLOYER_RENAMES_FILE)}; ` +
    `${answersDropped} AI answer(s) researched from a moved job were dropped, to be asked again.`)
  return renamed
}

/**
 * Drops an employer's AI answer (scores, summaries, prompt and scorecard; its classification stays) when `wrongPrompt`
 * says the prompt it was asked from is wrong, so the background pass asks again. Returns whether it did.
 */
async function clearEmployerAiAnswer(employerKey: string, wrongPrompt: (prompt: string) => boolean): Promise<boolean> {
  const { readScrapedEmployerAiPrompt } = await import('../../database/rows.js')
  const prompt = readScrapedEmployerAiPrompt(employerKey)
  if (!prompt || !wrongPrompt(prompt)) return false
  const { default: scrapedEmployerCache, DEFAULT_COMPANY_PROMPT_VERSION } = await import('./ScrapedEmployerCache.js')
  const employer = scrapedEmployerCache.getCachedEmployerByName(employerKey)
  if (!employer) return false
  scrapedEmployerCache.setCachedEmployer({
    ...employer, ai_summary: '', ai_red_flag_summary: '', ai_score: 0, ai_red_flag_score: 0, ai_impact_summary: '', ai_impact_score: 0,
    employeeQualityOfLifeScore: 0, employeeQualityOfLifeSummary: '', location_fallback: '', promptVersion: DEFAULT_COMPANY_PROMPT_VERSION, aiPrompt: '',
  }, { quiet: true })
  const { clearEmployerScorecard } = await import('../../searching/scorecard/EmployerScorecardStore.js')
  clearEmployerScorecard(employerKey)
  // The batch notebook never sends an employer it has an answer for again (ai_batch_items): forget that answer too.
  const { ensureAiBatchTables } = await import('../../llms/AiBatchResults.js')
  const { getCacheDb } = await import('../../database/connection.js')
  ensureAiBatchTables()
  getCacheDb().prepare("DELETE FROM ai_batch_items WHERE task = 'company-ai' AND key = ?").run(employerKey)
  return true
}

/** Applies the file to the stored jobs whenever it changes while the server runs (checked every 5 minutes). */
export function startEmployerRenamesWatch(): void {
  if (watchTimer) return
  let running = false
  watchTimer = setInterval(() => {
    if (running) return
    running = true
    renameStoredEmployerJobs()
      .catch((error) => console.error('[EmployerRenames] Renaming stored jobs failed:', error))
      .finally(() => { running = false })
  }, WATCH_MS)
  watchTimer.unref()
}
