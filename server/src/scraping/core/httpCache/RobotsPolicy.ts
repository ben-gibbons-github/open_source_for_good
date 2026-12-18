// robots.txt for every live scraper request (scraperFetch asks before fetching; replayed pages don't
// touch the site). Rules follow RFC 9309: the group naming our product token, else "*"; the longest
// matching rule wins, allow on ties; "*" wildcards and a trailing "$". A missing robots.txt (4xx)
// allows everything; an unreachable one (5xx, 429, network error, timeout) is asked once more, with
// longer to answer, and if it still fails disallows the site for ten minutes. The same
// group's Crawl-delay (seconds between requests) is honoured too: scraperFetch spaces requests to the
// site by it. So are Content-Signal lines (contentsignals.org): "search=no" means the site doesn't
// want its content in search results, so we don't fetch it at all, like a Disallow; "ai-input=no"
// keeps its text out of our AI prompts (see pageSignals/). Official keyed APIs we're licensed to call,
// and documented public APIs built for programs, are exempt by URL prefix (ROBOTS_EXEMPT_PREFIXES adds
// more, comma-separated); their terms are in terms/SourceTerms.ts, and the site owner is told of each.

import { LEGACY_ROBOTS_TOKENS, ROBOTS_PRODUCT_TOKEN, SCRAPER_USER_AGENT } from './ScraperIdentity.js';

const ROBOTS_TTL_MS = 24 * 60 * 60 * 1000;
// Ten minutes, not an hour (2026-10-06): a robots.txt that failed during a network blip had held CareerPlug's whole run
// (40,000 postings) and OracleRecruiting's boards as disallowed after the site was back. The site stays disallowed while
// it fails; asking again costs two requests per site every ten minutes.
const UNREACHABLE_TTL_MS = 10 * 60 * 1000;
const FETCH_TIMEOUT_MS = 15_000;
// Under a heavy scraping load the first fetch can time out (about 660 boards were skipped one night): one
// more try after a pause, with longer to answer, before the site counts as unreachable.
const RETRY_TIMEOUT_MS = 45_000;
const DEFAULT_RETRY_PAUSE_MS = 3_000;
const OUR_TOKENS = [ROBOTS_PRODUCT_TOKEN, ...LEGACY_ROBOTS_TOKENS];

// APIs we call under their own terms (a key, a partner id, or published API docs that invite use):
// those terms govern our use, not the site's rules for crawlers, which most of them disallow.
const DEFAULT_EXEMPT_PREFIXES = [
  'https://www.reed.co.uk/api/1.0/', // REED_API_KEY
  'https://api.adzuna.com/', // ADZUNA_APP_ID / ADZUNA_APP_KEY
  'https://data.usajobs.gov/api/', // USAJOBS_API_KEY
  'https://api.francetravail.io/', // FRANCE_TRAVAIL_CLIENT_ID / SECRET
  'https://entreprise.francetravail.fr/connexion/oauth2/',
  'https://jooble.org/api/', // JOOBLE_API_KEY
  'https://remotive.com/api/', // public API (remotive.com/api-documentation)
  'https://api.getonbrd.com/', // public API (getonbrd.com/api-docs)
  // Employer discovery, not job sources (DISCOVERY_TERMS; agreed by the site owner 2026-09-28):
  'https://index.commoncrawl.org/', // Common Crawl's URL index API; its robots.txt turns crawlers away from the query pages
  'https://query.wikidata.org/sparql', // Wikidata Query Service; its robots.txt disallows /sparql for crawlers
];

export interface RobotsRule {
  allow: boolean;
  path: string;
}

/** A Content-Signal line: yes/no preferences ("search", "ai-input", "ai-train") for paths under `path`. */
export interface ContentSignalRule {
  path: string;
  signals: Record<string, boolean>;
}

interface RobotsEntry {
  rules: RobotsRule[];
  contentSignals: ContentSignalRule[];
  /** Each crawler the file names (not "*"), with its groups' rules: for research, a named AI crawler kept from a page. */
  namedRules: Record<string, RobotsRule[]>;
  crawlDelayMs: number;
  disallowAll: boolean;
  expiresAtMs: number;
}

const cache = new Map<string, RobotsEntry>();
const pending = new Map<string, Promise<RobotsEntry>>();

/**
 * The groups that apply to us: those naming one of our product tokens, else the "*" group. With
 * `withUngrouped`, lines before the first User-agent come too, as a group of their own.
 */
function ourGroups(text: string, productTokens: readonly string[], withUngrouped = false): Array<{ lines: Array<[string, string]> }> {
  const groups: Array<{ agents: string[]; lines: Array<[string, string]> }> = [];
  const ungrouped: Array<[string, string]> = [];
  let current: { agents: string[]; lines: Array<[string, string]> } | null = null;
  let collectingAgents = false;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.replace(/#.*/, '').trim();
    if (!line) continue;
    const separator = line.indexOf(':');
    if (separator < 0) continue;
    const key = line.slice(0, separator).trim().toLowerCase();
    const value = line.slice(separator + 1).trim();
    if (key === 'user-agent') {
      if (!collectingAgents || !current) {
        current = { agents: [], lines: [] };
        groups.push(current);
      }
      current.agents.push(value.toLowerCase());
      collectingAgents = true;
      continue;
    }
    collectingAgents = false;
    if (current) current.lines.push([key, value]);
    else ungrouped.push([key, value]);
  }
  const tokens = productTokens.map((token) => token.toLowerCase());
  const named = groups.filter((group) => group.agents.some((agent) => tokens.includes(agent)));
  const ours = named.length > 0 ? named : groups.filter((group) => group.agents.includes('*'));
  return withUngrouped && ungrouped.length > 0 ? [{ lines: ungrouped }, ...ours] : ours;
}

/** The rules that apply to us: the group naming our product token, else the "*" group. */
export function parseRobots(text: string, productTokens: readonly string[] = OUR_TOKENS): RobotsRule[] {
  return ourGroups(text, productTokens)
    .flatMap((group) => group.lines)
    .filter(([key]) => key === 'allow' || key === 'disallow')
    .map(([key, path]) => ({ allow: key === 'allow', path }))
    // An empty Disallow allows everything; drop it.
    .filter((rule) => rule.path !== '' || rule.allow);
}

/**
 * Every crawler a robots.txt names (lowercase, without a version after "/"; not "*") with its groups' Allow/Disallow
 * rules, a crawler named in several groups getting them all (research_sites.ai_rules in Python).
 */
export function parseNamedAgentRules(text: string): Record<string, RobotsRule[]> {
  const out: Record<string, RobotsRule[]> = {};
  let agents: string[] = [];
  let collectingAgents = false;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.replace(/#.*/, '').trim();
    const separator = line.indexOf(':');
    if (separator < 0) continue;
    const key = line.slice(0, separator).trim().toLowerCase();
    const value = line.slice(separator + 1).trim();
    if (key === 'user-agent') {
      if (!collectingAgents) agents = [];
      agents.push(value.toLowerCase().split('/')[0].trim());
      collectingAgents = true;
      continue;
    }
    collectingAgents = false;
    if ((key === 'allow' || key === 'disallow') && (value !== '' || key === 'allow')) {
      for (const agent of agents) {
        if (agent === '*') continue;
        (out[agent] ??= []).push({ allow: key === 'allow', path: value });
      }
    }
  }
  return out;
}

/** Our group's Crawl-delay in milliseconds (the largest if it's given more than once), 0 without one. */
export function parseCrawlDelayMs(text: string, productTokens: readonly string[] = OUR_TOKENS): number {
  const seconds = ourGroups(text, productTokens)
    .flatMap((group) => group.lines)
    .filter(([key]) => key === 'crawl-delay')
    .map(([, value]) => Number(value))
    .filter((value) => Number.isFinite(value) && value > 0);
  return seconds.length > 0 ? Math.round(Math.max(...seconds) * 1000) : 0;
}

/**
 * Our Content-Signal lines ("Content-Signal: search=yes, ai-train=no", optionally led by a path the
 * signals are limited to), from our group or from before any group.
 */
export function parseContentSignals(text: string, productTokens: readonly string[] = OUR_TOKENS): ContentSignalRule[] {
  return ourGroups(text, productTokens, true)
    .flatMap((group) => group.lines)
    .filter(([key]) => key === 'content-signal')
    .map(([, value]) => {
      const tokens = value.split(/[\s,]+/).filter(Boolean);
      const path = tokens[0]?.startsWith('/') ? tokens.shift()! : '';
      const signals: Record<string, boolean> = {};
      for (const token of tokens) {
        const [name, setting] = token.toLowerCase().split('=');
        if (setting === 'yes' || setting === 'no') signals[name] = setting === 'yes';
      }
      return { path, signals };
    })
    .filter((rule) => Object.keys(rule.signals).length > 0);
}

/** The signals that apply to a path: every matching line, longer paths overriding shorter ones. */
export function contentSignalsForPath(rules: readonly ContentSignalRule[], pathWithQuery: string): Record<string, boolean> {
  const matching = rules
    .filter((rule) => !rule.path || ruleMatches(rule.path, pathWithQuery))
    .sort((a, b) => a.path.length - b.path.length);
  return Object.assign({}, ...matching.map((rule) => rule.signals));
}

/**
 * Whether `pattern`, whose `*`s match any run of characters, matches all of `text`. Greedy, going back
 * only to the last `*`, so the time is at most pattern × text. (A regex with a `.*` per `*` backtracked
 * for hours on a rule with many wildcards.)
 */
export function wildcardMatches(pattern: string, text: string): boolean {
  let p = 0;
  let t = 0;
  let star = -1;
  let resume = 0;
  while (t < text.length) {
    if (p < pattern.length && pattern[p] === '*') {
      star = p;
      p += 1;
      resume = t;
    } else if (p < pattern.length && pattern[p] === text[t]) {
      p += 1;
      t += 1;
    } else if (star >= 0) {
      p = star + 1;
      resume += 1;
      t = resume;
    } else {
      return false;
    }
  }
  while (p < pattern.length && pattern[p] === '*') p += 1;
  return p === pattern.length;
}

function ruleMatches(rulePath: string, target: string): boolean {
  // A rule matches a path's start, unless it ends in `$`.
  const anchored = rulePath.endsWith('$');
  return wildcardMatches(anchored ? rulePath.slice(0, -1) : `${rulePath}*`, target);
}

/** Whether rules allow a path ("/jobs/search?pr=1"): the longest matching rule wins, allow on ties. */
export function robotsAllows(rules: readonly RobotsRule[], pathWithQuery: string): { allowed: boolean; rule: string | null } {
  let best: RobotsRule | null = null;
  for (const rule of rules) {
    if (!rule.path || !ruleMatches(rule.path, pathWithQuery)) continue;
    if (!best || rule.path.length > best.path.length || (rule.path.length === best.path.length && rule.allow && !best.allow)) best = rule;
  }
  return { allowed: best ? best.allow : true, rule: best ? `${best.allow ? 'Allow' : 'Disallow'}: ${best.path}` : null };
}

/** The site's robots.txt as an entry, or null when the server can't answer now (5xx, 429, network error, timeout). */
async function fetchRobots(origin: string, timeoutMs: number): Promise<RobotsEntry | null> {
  const now = Date.now();
  try {
    const response = await fetch(`${origin}/robots.txt`, {
      signal: AbortSignal.timeout(timeoutMs),
      headers: { 'User-Agent': SCRAPER_USER_AGENT, Accept: 'text/plain,*/*;q=0.5' },
    });
    // RFC 9309 counts server errors as unreachable; 429 (too many requests) is the server asking us to wait, not a missing file.
    if (response.status >= 500 || response.status === 429) return null;
    if (response.status >= 400) return { rules: [], contentSignals: [], namedRules: {}, crawlDelayMs: 0, disallowAll: false, expiresAtMs: now + ROBOTS_TTL_MS };
    const text = await response.text();
    // Some sites answer every path with their HTML page: no robots file.
    const isRobotsFile = !/^\s*</.test(text);
    return {
      rules: isRobotsFile ? parseRobots(text) : [],
      contentSignals: isRobotsFile ? parseContentSignals(text) : [],
      namedRules: isRobotsFile ? parseNamedAgentRules(text) : {},
      crawlDelayMs: isRobotsFile ? parseCrawlDelayMs(text) : 0,
      disallowAll: false,
      expiresAtMs: now + ROBOTS_TTL_MS,
    };
  } catch {
    return null;
  }
}

function retryPauseMs(): number {
  const configured = Number(process.env.ROBOTS_RETRY_PAUSE_MS);
  return Number.isFinite(configured) && configured >= 0 ? configured : DEFAULT_RETRY_PAUSE_MS;
}

async function loadRobots(origin: string): Promise<RobotsEntry> {
  const first = await fetchRobots(origin, FETCH_TIMEOUT_MS);
  if (first) return first;
  await new Promise<void>((resolve) => setTimeout(resolve, retryPauseMs()));
  const second = await fetchRobots(origin, RETRY_TIMEOUT_MS);
  return second ?? { rules: [], contentSignals: [], namedRules: {}, crawlDelayMs: 0, disallowAll: true, expiresAtMs: Date.now() + UNREACHABLE_TTL_MS };
}

function exemptPrefixes(): string[] {
  const extra = String(process.env.ROBOTS_EXEMPT_PREFIXES ?? '').split(',').map((prefix) => prefix.trim()).filter(Boolean);
  return [...DEFAULT_EXEMPT_PREFIXES, ...extra];
}

/** Tests stub fetch for their own pages, so robots checks (and request spacing) only run there when asked for. */
export function politenessChecksEnabled(): boolean {
  return !process.env.VITEST || process.env.ROBOTS_CHECK_IN_TESTS === 'true';
}

function isExempt(url: URL): boolean {
  return exemptPrefixes().some((prefix) => url.href.startsWith(prefix));
}

async function robotsEntry(origin: string): Promise<RobotsEntry> {
  let entry = cache.get(origin);
  if (!entry || entry.expiresAtMs <= Date.now()) {
    let loading = pending.get(origin);
    if (!loading) {
      loading = loadRobots(origin).finally(() => pending.delete(origin));
      pending.set(origin, loading);
    }
    entry = await loading;
    cache.set(origin, entry);
  }
  return entry;
}

/**
 * Whether robots.txt lets us fetch this URL; the rule that decided it, for the log. A path whose
 * Content-Signal says search=no is refused too: the site doesn't want it in search results.
 */
export async function checkRobots(url: URL): Promise<{ allowed: boolean; rule: string | null }> {
  if (!politenessChecksEnabled() || !/^https?:$/.test(url.protocol)) return { allowed: true, rule: null };
  if (isExempt(url)) return { allowed: true, rule: 'exempt (licensed API)' };
  const entry = await robotsEntry(url.origin);
  if (entry.disallowAll) return { allowed: false, rule: 'robots.txt unreachable' };
  const path = `${url.pathname}${url.search}`;
  if (contentSignalsForPath(entry.contentSignals, path).search === false) return { allowed: false, rule: 'Content-Signal: search=no' };
  return robotsAllows(entry.rules, path);
}

/**
 * The site's Content-Signal preferences for this URL, from its robots.txt as last read by checkRobots
 * ({} when it states none, null when its robots.txt hasn't been read). Licensed APIs state none for us.
 */
export function contentSignalsFor(url: URL): Record<string, boolean> | null {
  if (isExempt(url)) return {};
  const entry = cache.get(url.origin);
  if (!entry || entry.disallowAll) return null;
  return contentSignalsForPath(entry.contentSignals, `${url.pathname}${url.search}`);
}

/**
 * A page's Content-Signal preferences, reading its site's robots.txt first when this run hasn't: for pages we don't
 * fetch ourselves but put into AI prompts (search results as evidence). {} when the site states none, or its
 * robots.txt can't be read (the page came from a search index, not from us).
 */
export async function loadContentSignals(url: URL): Promise<Record<string, boolean>> {
  if (!politenessChecksEnabled() || !/^https?:$/.test(url.protocol) || isExempt(url)) return {};
  const entry = await robotsEntry(url.origin);
  return contentSignalsForPath(entry.contentSignals, `${url.pathname}${url.search}`);
}

/**
 * Why employer research may not put this page into a prompt, as far as its site's robots.txt goes (null when it may):
 * its Content-Signal says search=no or ai-input=no ('content-signal'), the file keeps our crawler from it ('robots'), or
 * it keeps an AI crawler it names from it ('ai-crawlers'; the owner's site rules, behind a switch since 2026-10-03:
 * `siteRules` false checks the Content-Signal only). A robots.txt that can't be read states nothing: the page came from a
 * search index, not from us. (python/search_first.py RobotsSignals.refusal.)
 */
export async function researchRobotsRefusal(url: URL, aiCrawlers: readonly string[], siteRules = true): Promise<'content-signal' | 'robots' | 'ai-crawlers' | null> {
  if (!politenessChecksEnabled() || !/^https?:$/.test(url.protocol) || isExempt(url)) return null;
  const entry = await robotsEntry(url.origin);
  const path = `${url.pathname || '/'}${url.search}`;
  const signals = contentSignalsForPath(entry.contentSignals, path);
  if (signals['ai-input'] === false || signals.search === false) return 'content-signal';
  // With the site rules off (ResearchSites.researchSiteRulesOn), only the Content-Signal counts.
  if (!siteRules) return null;
  if (!robotsAllows(entry.rules, path).allowed) return 'robots';
  for (const agent of aiCrawlers) {
    const rules = entry.namedRules?.[agent];
    if (rules && !robotsAllows(rules, path).allowed) return 'ai-crawlers';
  }
  return null;
}

/** The site's Crawl-delay for us (0 when none, or when its robots.txt hasn't been read by checkRobots). */
export function crawlDelayMsFor(url: URL): number {
  const entry = cache.get(url.origin);
  return entry && !entry.disallowAll ? entry.crawlDelayMs : 0;
}

/** For tests: forget cached robots files. */
export function resetRobotsCache(): void {
  cache.clear();
  pending.clear();
}
