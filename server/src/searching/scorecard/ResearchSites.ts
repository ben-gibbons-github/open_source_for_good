import { readFileSync, statSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// Which sites employer research may use (python/research_sites.py is the one definition; ScrapingPolicy.md, "Employer
// research"). The user's rule (2026-10-03), the same for search results as for our own scraping, whoever fetched the
// page: a site whose terms forbid bots or data mining, limit use to personal or non-commercial use, require permission to
// copy or forbid use with AI is blocked; a site whose terms were read and say nothing against our use is allowed; a site
// nobody has checked yet is pending, and left out of prompts like a blocked one.
//
// Two files: server/data/research-sites.json (reviewed decisions, checked in, each with the clause it rests on) and
// server/cache/research_sites_auto.json (the automatic check: `npm run researchSites -- check`). Reviewed decisions win;
// the automatic check blocks on its own, and what it clears or can't read waits for a review.

export type SiteDecision = 'allow' | 'block' | 'pending'

/**
 * Whether the site rules apply (RESEARCH_SITE_RULES=on; python/research_sites.SWITCH). Off by default: the owner's call
 * (2026-10-03) that search results may be used whatever their sites' terms say, as long as we never fetch those pages
 * ourselves and the summaries are in our own words, linking back. Off, only a robots.txt Content-Signal keeps a page out.
 */
export function researchSiteRulesOn(): boolean {
  return /^(on|true|yes|1)$/i.test(String(process.env.RESEARCH_SITE_RULES ?? '').trim())
}

interface ReviewedEntry { decision?: string; reason?: string; clause?: string; by?: string; terms?: string; checked?: string }
interface AutoEntry { verdict?: string; reason?: string }
interface Loaded { reviewed: Map<string, ReviewedEntry>; patterns: Array<{ match: RegExp; entry: ReviewedEntry }>; auto: Map<string, AutoEntry>; stamp: string }

const SERVER_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..')
export const RESEARCH_SITES_FILE = path.join(SERVER_DIR, 'data', 'research-sites.json')
export const RESEARCH_SITES_AUTO_FILE = path.join(SERVER_DIR, 'cache', 'research_sites_auto.json')
const RELOAD_CHECK_MS = 60_000

/** A page's or domain's host, lowercase, without "www." (research_sites.host_of). */
export function hostOf(urlOrHost: string): string {
  const text = String(urlOrHost ?? '').trim().toLowerCase()
  let host = text
  if (text.includes('//')) {
    try {
      host = new URL(text).hostname
    } catch {
      host = text.split('//')[1]?.split('/')[0] ?? ''
    }
  } else {
    host = text.split('/')[0]
  }
  return host.split('@').pop()!.split(':')[0].replace(/^www\./, '')
}

function readJson(file: string): Record<string, unknown> {
  try {
    return JSON.parse(readFileSync(file, 'utf8')) as Record<string, unknown>
  } catch {
    return {}
  }
}

function stampOf(files: string[]): string {
  return files.map((file) => {
    try {
      return String(statSync(file).mtimeMs)
    } catch {
      return '-'
    }
  }).join('|')
}

export function loadSites(decisionsFile = RESEARCH_SITES_FILE, autoFile = RESEARCH_SITES_AUTO_FILE): Loaded {
  const data = readJson(decisionsFile)
  const reviewed = new Map(Object.entries((data.sites ?? {}) as Record<string, ReviewedEntry>).map(([host, entry]) => [hostOf(host), entry]))
  const patterns = ((data.patterns ?? []) as Array<ReviewedEntry & { match: string }>).map((entry) => ({ match: new RegExp(entry.match, 'i'), entry }))
  const auto = new Map(Object.entries((readJson(autoFile).sites ?? {}) as Record<string, AutoEntry>).map(([host, entry]) => [hostOf(host), entry]))
  return { reviewed, patterns, auto, stamp: stampOf([decisionsFile, autoFile]) }
}

let loaded: Loaded | null = null
let checkedAtMs = 0

function current(): Loaded {
  const now = Date.now()
  if (!loaded || now - checkedAtMs > RELOAD_CHECK_MS) {
    checkedAtMs = now
    if (!loaded || stampOf([RESEARCH_SITES_FILE, RESEARCH_SITES_AUTO_FILE]) !== loaded.stamp) loaded = loadSites()
  }
  return loaded
}

/** For tests: read the files again at the next question. */
export function resetResearchSites(): void {
  loaded = null
}

function reviewedEntry(sites: Loaded, host: string): ReviewedEntry | undefined {
  // The host, then each parent domain (law.justia.com, justia.com), then the patterns (every Glassdoor domain).
  const parts = host.split('.')
  for (let i = 0; i < parts.length - 1; i += 1) {
    const entry = sites.reviewed.get(parts.slice(i).join('.'))
    if (entry) return entry
  }
  return sites.patterns.find((pattern) => pattern.match.test(host))?.entry
}

/** A site's decision and why (research_sites.Sites.decision). */
export function siteDecision(urlOrHost: string, sites: Loaded = current()): { decision: SiteDecision; why: string } {
  const host = hostOf(urlOrHost)
  if (!host) return { decision: 'block', why: 'no address' }
  const entry = reviewedEntry(sites, host)
  if (entry && (entry.decision === 'allow' || entry.decision === 'block')) {
    return { decision: entry.decision, why: `${entry.by ?? 'reviewed'}: ${entry.reason ?? entry.clause ?? ''}`.trim() }
  }
  const auto = sites.auto.get(host)
  if (auto?.verdict === 'block') return { decision: 'block', why: `automatic check: ${auto.reason ?? ''}` }
  return { decision: 'pending', why: auto ? `automatic check: ${auto.verdict}` : 'not checked yet' }
}

/** Whether research may use this page's site: always while the rules are off, else only an allowed site. */
export function siteAllowed(urlOrHost: string): boolean {
  return !researchSiteRulesOn() || siteDecision(urlOrHost).decision === 'allow'
}

/** Whether research may not use this page's site: never while the rules are off, else a blocked site. */
export function siteBlocked(urlOrHost: string): boolean {
  return researchSiteRulesOn() && siteDecision(urlOrHost).decision === 'block'
}
