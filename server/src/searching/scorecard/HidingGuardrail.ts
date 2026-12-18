import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import scrapedEmployerCache from '../../scraping/core/ScrapedEmployerCache.js'
import { isEligibleJob } from '../searchMain/filtering/predicates.js'
import type { FilteringContext } from '../searchMain/filtering/types.js'
import { getSearchIndex } from '../../searchIndex/searchIndexRuntime.js'
import type { GuardrailCheck } from './DevGuardrails.js'
import { listEmployerScorecardKeys } from './EmployerScorecardStore.js'
import { isRedFlagHidden, ruleHideReasons } from './RedFlagHiding.js'

/**
 * Hiding enforced (the owner, 2026-10-29: "a verification that any employer that should be 'hidden' is actually hidden according
 * to the rules of which employers should be hidden"). For every stored scorecard the hide rules are applied afresh
 * (RedFlagHiding.ruleHideReasons: red flags, the live score floor, a death in the record), and the live site's own code is asked
 * the same question with NODE_ENV=production: the job filter that search, direct job links and score breakdowns use
 * (predicates.isEligibleJob), and the name check that employer search, an employer's own page and the suggestions use
 * (isRedFlagHidden). It is asked under every name the employer is reached by: its key, its display name, and, when the search
 * index is open, each company name and employer key its indexed jobs carry and its index employer record and suggestions. An
 * employer the rules hide that any of them would show fails the check (a leak); one the rules don't hide that they hide fails
 * it too (over-hiding). A control job of an employer that shows must pass the filter, or the probe proves nothing and fails.
 * Runs in the dev guardrails (DevGuardrails.ts, via safetyChecks) and on the release server before it listens.
 */

const EXAMPLES = 12

function probeContext(): FilteringContext {
  return {
    includeRemoteJobs: true, includeInPersonJobs: true, includeHybridJobs: true, includeClosedJobs: true, middlemen: 'include',
    seniorityLevels: [], userRatingMode: 'none', promptVersionFilter: '', sourceSearchCountry: null,
    preserveRatedBeyondLimit: false, companyRatingMap: new Map(), ratedCompanies: new Set(), hiddenJobUrls: new Set(), hiddenCompanies: new Set(),
  }
}

function probeJob(companyName: string): ScrapedJob {
  const scrapedEmployer = scrapedEmployerCache.getEmployerScoresByName(companyName) ?? undefined
  return {
    name: 'Hiding guardrail probe', company_name: companyName, location: 'Remote', remote: 'Remote', location_lat: 0, location_lon: 0,
    description: '', type: 'Full-time', source: 'HidingGuardrail', source_url: '', posted: '', impact_number: 0, audit_number: 0,
    audit_text: '', tags: [], ...(scrapedEmployer ? { scrapedEmployer } : {}),
  } as unknown as ScrapedJob
}

/** Every name the live site could reach the employer by: its key, display name, and its search-index jobs' and records' names. */
function namesOf(key: string, index: IndexNames | null): Set<string> {
  const names = new Set<string>([key])
  const display = scrapedEmployerCache.getEmployerScoresByName(key)?.name
  if (display) names.add(String(display))
  for (const name of index?.(key) ?? []) if (name.trim()) names.add(name)
  return names
}

type IndexNames = (key: string) => string[]

/** The names the open search index ties to an employer key (its jobs' company names and keys, its employer record, its suggestions). */
function indexNames(): IndexNames | null {
  let db
  try {
    db = getSearchIndex()?.store.db
  } catch {
    return null   // no index file, or a test (liveDatabaseGuard refuses the live file under vitest)
  }
  if (!db) return null
  // The company names of the jobs the index attributes to the employer (employer_key): the name each job is served under. A job
  // whose alias key is the employer's but whose employer_key is another's is that other employer's job, not a leak.
  const jobs = db.prepare('SELECT DISTINCT company FROM jobs WHERE employer_key = ? LIMIT 200')
  const employer = db.prepare('SELECT name FROM employers WHERE employer_key = ?')
  // The suggestions table has no index on `normalized`: read its company rows once (a per-employer query scanned it 14,659 times,
  // 900 s on the first run, 2026-10-29)
  let suggestions: Map<string, string[]> | null = null
  return (key: string) => {
    const out: string[] = []
    for (const row of jobs.all(key) as Array<{ company: string }>) out.push(String(row.company))
    for (const row of employer.all(key) as Array<{ name: string }>) out.push(String(row.name))
    if (!suggestions) {
      suggestions = new Map()
      for (const row of db.prepare("SELECT normalized, display FROM suggestions WHERE type = 'company'").all() as Array<{ normalized: string; display: string }>) {
        const list = suggestions.get(String(row.normalized)) ?? []
        list.push(String(row.display))
        suggestions.set(String(row.normalized), list)
      }
    }
    out.push(...(suggestions.get(key) ?? []))
    return out
  }
}

export interface HidingVerdict { key: string; shouldHide: boolean; reasons: string[]; shownAs: string[]; hiddenAs: string[] }

/** The verdicts, with the live site's code run as production (synchronous, so no request ever sees the switched environment). */
export function hidingVerdicts(keys: readonly string[] = listEmployerScorecardKeys(), options: { index?: IndexNames | null } = {}): {
  verdicts: HidingVerdict[]; controlPassed: boolean | null; indexOpen: boolean
} {
  const index = options.index !== undefined ? options.index : indexNames()
  const context = probeContext()
  const verdicts: HidingVerdict[] = []
  let controlPassed: boolean | null = null
  const env = process.env.NODE_ENV
  process.env.NODE_ENV = 'production'
  try {
    for (const key of keys) {
      const reasons = ruleHideReasons(key)
      const shouldHide = reasons.length > 0
      const shownAs: string[] = []
      const hiddenAs: string[] = []
      // The index's names matter for a leak (an employer the rules hide); one the rules show is checked under its key and display name
      for (const name of namesOf(key, shouldHide ? index : null)) {
        const hidden = !isEligibleJob(probeJob(name), context) || isRedFlagHidden(name)
        ;(hidden ? hiddenAs : shownAs).push(name)
        // The control: a job of an employer the rules show must pass the live filter, or the probe can't tell hidden from shown.
        if (!shouldHide && name === key && controlPassed !== true) controlPassed = isEligibleJob(probeJob(name), context)
      }
      verdicts.push({ key, shouldHide, reasons, shownAs, hiddenAs })
    }
  } finally {
    if (env === undefined) delete process.env.NODE_ENV
    else process.env.NODE_ENV = env
  }
  return { verdicts, controlPassed, indexOpen: index !== null }
}

export function hidingCheck(keys?: readonly string[], options: { index?: IndexNames | null } = {}): GuardrailCheck {
  const { verdicts, controlPassed, indexOpen } = hidingVerdicts(keys, options)
  const leaks = verdicts.filter((v) => v.shouldHide && v.shownAs.length > 0)
  const overHidden = verdicts.filter((v) => !v.shouldHide && v.hiddenAs.length > 0)
  const hidden = verdicts.filter((v) => v.shouldHide).length
  const lines: string[] = []
  for (const v of leaks.slice(0, EXAMPLES)) {
    lines.push(`leak: ${v.key} should be hidden (${v.reasons.slice(0, 2).join('; ')}) but shows as ${v.shownAs.slice(0, 3).map((n) => `"${n}"`).join(', ')}`)
  }
  for (const v of overHidden.slice(0, EXAMPLES)) {
    lines.push(`over-hidden: ${v.key} has no hide reason but is hidden as ${v.hiddenAs.slice(0, 3).map((n) => `"${n}"`).join(', ')}`)
  }
  if (controlPassed === false) lines.push('the control failed: a job of an employer the rules show did not pass the live job filter, so the probe proves nothing')
  if (!indexOpen) lines.push('the search index is not open: checked the employers\' keys and display names only')
  const ok = leaks.length === 0 && overHidden.length === 0 && controlPassed !== false
  return {
    name: 'hiding enforced',
    ok,
    summary: `${verdicts.length} scored employers, ${hidden} hidden by the rules: ${leaks.length} would still show on the live site, `
      + `${overHidden.length} hidden without a rule${controlPassed === null ? ' (no shown employer to run the control on)' : ''}`,
    lines,
    fix: 'a leak means a live-site path no longer applies the hide (predicates.isEligibleJob, isRedFlagHidden) or a name the employer\'s jobs '
      + 'carry does not resolve to its key (an alias: data/employer-renames.txt, then rebuild the search index); over-hiding means the served '
      + 'cache disagrees with the rules (RedFlagHiding.reasonsFor). guardrails.md, "hiding enforced".',
  }
}
