import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { CACHE_DB_FILE } from '../../../database/connection.js';
import { hostOf, loadSites, RESEARCH_SITES_AUTO_FILE, RESEARCH_SITES_FILE, siteDecision } from '../../../searching/scorecard/ResearchSites.js';
import { parseNamedAgentRules, parseRobots, robotsAllows, type RobotsRule } from '../httpCache/RobotsPolicy.js';
import { scraperFetch } from '../httpCache/ScraperHttpCache.js';
import { runTreating403AsPerResource } from '../ScrapeRunContext.js';
import { fetchTermsDocument } from '../terms/TermsDocuments.js';
import { classifyTermsText, extractTermsLinks, termsSentences, verdictFor, type TermsFinding } from './EmployerTerms.js';
import { readJobPage } from './PageSignalsCheck.js';

// The research sites' check, for the site rules (python/research_sites.py; ScrapingPolicy.md, "Employer research"; off
// unless RESEARCH_SITE_RULES=on). For each site employer research has used, our crawler reads its robots.txt and the
// terms its homepage links, and records a verdict in server/cache/research_sites_auto.json: `block` (robots.txt keeps our
// crawler or a named AI crawler from the whole site, or its terms forbid bots, limit use to personal or non-commercial use,
// require permission to copy, or forbid use with AI), or `clear`, `none` (no terms linked), `unreadable` or `error`, which
// leave the site pending until Claude reads its terms and records a decision (the owner's choice, 2026-10-03: no model
// reader). Busiest sites first.
//   npm run researchSites -- check [--max N] [--hosts a.com,b.org] [--recheck]
//   npm run researchSites -- queue [--limit N]          pending sites, busiest first, with what the check found
//   npm run researchSites -- terms <host> [--archive]   the sentences of its terms that matter, for a review
//   npm run researchSites -- decide <host> allow|block --reason "..." [--clause "..."] [--terms URL] [--by claude|owner]
//   npm run researchSites -- site <host>

const SERVER_DIR = path.resolve(path.dirname(RESEARCH_SITES_FILE), '..');
const SEARCH_CACHE_DIR = path.resolve(SERVER_DIR, 'cache', 'ai_batch', 'research', 'search_cache');
const AI_CRAWLERS: string[] = JSON.parse(readFileSync(path.join(SERVER_DIR, 'prompts', 'company_ai_v8', 'research.json'), 'utf8')).aiCrawlers ?? [];
const RECHECK_MS = 90 * 24 * 60 * 60 * 1000;
const CONCURRENT_SITES = 6;
const BLOCKING = new Set(['bots', 'non-commercial', 'reproduction', 'ai']);
// Clauses forbidding use of the content with AI: training or feeding models, or text and data mining (reserved).
const AI_WORDS = /\b(?:artificial intelligence|machine learning|\bAI\b|large language models?|LLMs?|generative|neural networks?|text and data mining|data mining|train(?:ing)? (?:of )?(?:any )?(?:models?|algorithms?|systems?))\b/i;
const FORBIDS = /\b(?:not|no|never|prohibit\w*|forbid\w*|shall not|must not|may not|without (?:the |our |its )?(?:prior |express |written )|unauthori[sz]ed|reserve[sd]?|opt(?:s|ed)? out)\b/i;
// Words that make a sentence worth reading in a review.
const REVIEW_WORDS = /automat|robot|scrap|crawl|spider|mining|harvest|commercial|personal use|reproduc|republish|redistribut|copy|permission|consent|licen[cs]|artificial intelligence|machine learning|\bAI\b|train/i;

interface AutoEntry {
  verdict: 'block' | 'clear' | 'none' | 'unreadable' | 'error';
  reason: string;
  category?: string;
  clause?: string;
  termsUrls?: string[];
  checkedAt: string;
}

function loadAuto(): Record<string, AutoEntry> {
  try {
    return (JSON.parse(readFileSync(RESEARCH_SITES_AUTO_FILE, 'utf8')).sites ?? {}) as Record<string, AutoEntry>;
  } catch {
    return {};
  }
}

function saveAuto(sites: Record<string, AutoEntry>): void {
  const sorted = Object.fromEntries(Object.entries(sites).sort(([a], [b]) => a.localeCompare(b)));
  writeFileSync(RESEARCH_SITES_AUTO_FILE, `${JSON.stringify({ about: 'The research sites\' automatic check (researchSitesCli.ts).', sites: sorted }, null, 1)}\n`);
}

/** How often research has used each site: search results cached by the batch runner, then the evidence of stored prompts. */
function siteCounts(): Map<string, number> {
  const counts = new Map<string, number>();
  const add = (url: string, weight = 1) => {
    const host = hostOf(url);
    if (host) counts.set(host, (counts.get(host) ?? 0) + weight);
  };
  if (existsSync(SEARCH_CACHE_DIR)) {
    for (const file of readdirSync(SEARCH_CACHE_DIR).filter((name) => name.endsWith('.jsonl'))) {
      for (const line of readFileSync(path.join(SEARCH_CACHE_DIR, file), 'utf8').split('\n')) {
        if (!line.trim()) continue;
        try {
          for (const result of (JSON.parse(line).results ?? []) as Array<{ url?: string }>) if (result.url) add(result.url);
        } catch {
          // a torn line
        }
      }
    }
  }
  if (existsSync(CACHE_DB_FILE)) {
    const db = new DatabaseSync(CACHE_DB_FILE, { readOnly: true });
    try {
      // Published answers' sources count twice: an answer people see rests on them.
      for (const row of db.prepare("SELECT ai_prompt FROM scraped_employer_cache WHERE ai_prompt LIKE '%## Research evidence%'").all() as Array<{ ai_prompt: string }>) {
        for (const match of row.ai_prompt.matchAll(/<(https?:\/\/[^>\s]+)>\s*$/gm)) add(match[1], 2);
      }
    } finally {
      db.close();
    }
  }
  return counts;
}

interface Finding { category: string; clause: string }

/** A clause forbidding use of the content with AI, when a terms document states one; null when none. */
function aiClause(text: string): Finding | null {
  for (const { sentence, leadIn } of termsSentences(text)) {
    if (AI_WORDS.test(sentence) && FORBIDS.test(`${leadIn} ${sentence}`)) {
      return { category: 'ai', clause: sentence.length > 400 ? `${sentence.slice(0, 397)}...` : sentence };
    }
  }
  return null;
}

async function robotsFor(host: string): Promise<{ ours: RobotsRule[]; named: Record<string, RobotsRule[]> } | null> {
  try {
    const response = await scraperFetch(`https://${host}/robots.txt`, { signal: AbortSignal.timeout(20_000) }, { noStore: true, quiet: true });
    if (!response.ok) return { ours: [], named: {} };
    const text = await response.text();
    if (/^\s*</.test(text)) return { ours: [], named: {} };
    return { ours: parseRobots(text), named: parseNamedAgentRules(text) };
  } catch {
    return null;
  }
}

async function checkSite(host: string): Promise<AutoEntry> {
  const checkedAt = new Date().toISOString();
  const robots = await robotsFor(host);
  if (robots && !robotsAllows(robots.ours, '/').allowed) return { verdict: 'block', reason: 'robots.txt keeps our crawler out', checkedAt };
  const blockedBy = robots ? AI_CRAWLERS.find((agent) => robots.named[agent] && !robotsAllows(robots.named[agent], '/').allowed) : undefined;
  if (blockedBy) return { verdict: 'block', reason: `robots.txt blocks ${blockedBy}`, checkedAt };
  const page = await runTreating403AsPerResource(() => readJobPage(`https://${host}/`, true));
  if (page.outcome !== 'ok' || !page.html) {
    return { verdict: page.outcome === 'error' ? 'error' : 'unreadable', reason: `homepage ${page.outcome}${page.detail ? ` (${page.detail})` : ''}`, checkedAt };
  }
  const links = extractTermsLinks(page.html, page.finalUrl);
  if (links.length === 0) return { verdict: 'none', reason: 'its homepage links no terms', checkedAt };
  let read = 0;
  for (const link of links) {
    try {
      const { text } = await runTreating403AsPerResource(() => fetchTermsDocument(link.href, 'html', false, { quiet: true }));
      read += 1;
      const finding: Finding | null = classifyTermsText(text) ?? aiClause(text);
      if (finding && BLOCKING.has(finding.category) && (finding.category === 'ai' || verdictFor(finding as TermsFinding) === 'block')) {
        return { verdict: 'block', reason: `terms: ${finding.category}`, category: finding.category, clause: finding.clause, termsUrls: [link.href], checkedAt };
      }
    } catch {
      // the next link
    }
  }
  return read > 0
    ? { verdict: 'clear', reason: 'its terms say nothing against our use', termsUrls: links.map((link) => link.href), checkedAt }
    : { verdict: 'unreadable', reason: 'its terms pages turned us away', termsUrls: links.map((link) => link.href), checkedAt };
}

async function check(args: string[]): Promise<void> {
  const value = (flag: string) => (args.includes(flag) ? args[args.indexOf(flag) + 1] : undefined);
  const auto = loadAuto();
  const reviewed = loadSites();
  const counts = siteCounts();
  const now = Date.now();
  const wanted = value('--hosts')?.split(',').map((host) => hostOf(host)).filter(Boolean)
    ?? [...counts.keys()].sort((a, b) => (counts.get(b) ?? 0) - (counts.get(a) ?? 0));
  const todo = wanted.filter((host) => {
    if (siteDecision(host, reviewed).why.startsWith('claude') || siteDecision(host, reviewed).why.startsWith('owner')) return false;
    const known = auto[host];
    return args.includes('--recheck') || !known || now - Date.parse(known.checkedAt) > RECHECK_MS;
  }).slice(0, Number(value('--max') ?? Number.POSITIVE_INFINITY));
  console.log(`${todo.length} site(s) to check (of ${wanted.length})`);
  let next = 0;
  let done = 0;
  const lane = async () => {
    while (next < todo.length) {
      const host = todo[next++];
      auto[host] = await checkSite(host).catch((error) => ({ verdict: 'error' as const, reason: String((error as Error)?.message ?? error).slice(0, 160), checkedAt: new Date().toISOString() }));
      done += 1;
      console.log(`  ${host}: ${auto[host].verdict} (${auto[host].reason})`);
      if (done % 20 === 0) saveAuto(auto);
    }
  };
  await Promise.all(Array.from({ length: Math.min(CONCURRENT_SITES, todo.length) }, lane));
  saveAuto(auto);
}

function queue(args: string[]): void {
  const limit = Number(args.includes('--limit') ? args[args.indexOf('--limit') + 1] : 40);
  const counts = siteCounts();
  const sites = loadSites();
  const auto = loadAuto();
  const pending = [...counts.entries()].filter(([host]) => siteDecision(host, sites).decision === 'pending').sort((a, b) => b[1] - a[1]);
  const share = pending.reduce((sum, [, n]) => sum + n, 0) / Math.max(1, [...counts.values()].reduce((sum, n) => sum + n, 0));
  console.log(`${pending.length} site(s) waiting for a review (${(share * 100).toFixed(1)}% of research's uses); the busiest ${Math.min(limit, pending.length)}:`);
  for (const [host, n] of pending.slice(0, limit)) {
    const entry = auto[host];
    console.log(`  ${host} (${n}): ${entry ? `${entry.verdict}, ${entry.reason}${entry.termsUrls ? `; ${entry.termsUrls.join(' ')}` : ''}` : 'not checked yet'}`);
  }
}

async function terms(host: string, archive: boolean): Promise<void> {
  const known = loadAuto()[hostOf(host)];
  let urls = known?.termsUrls ?? [];
  if (urls.length === 0) {
    const page = await runTreating403AsPerResource(() => readJobPage(`https://${hostOf(host)}/`, true));
    urls = page.html ? extractTermsLinks(page.html, page.finalUrl).map((link) => link.href) : [];
  }
  if (urls.length === 0) console.log('No terms pages found from its homepage.');
  for (const url of urls) {
    try {
      const { text, archivedAt } = await fetchTermsDocument(url, 'html', archive, { quiet: true });
      const matters = termsSentences(text).filter(({ sentence }) => REVIEW_WORDS.test(sentence));
      console.log(`\n== ${url}${archivedAt ? ` (archived ${archivedAt})` : ''}: ${text.length} characters, ${matters.length} sentence(s) that matter`);
      for (const { sentence, leadIn } of matters.slice(0, 40)) console.log(`- ${leadIn ? `[${leadIn.slice(-80)}] ` : ''}${sentence.slice(0, 500)}`);
    } catch (error) {
      console.log(`\n== ${url}: unreadable (${String((error as Error)?.message ?? error).slice(0, 160)})${archive ? '' : '; try --archive'}`);
    }
  }
}

function decide(args: string[]): void {
  const [host, decision] = args;
  const value = (flag: string) => (args.includes(flag) ? args[args.indexOf(flag) + 1] : undefined);
  if (!host || !['allow', 'block'].includes(decision) || !value('--reason')) {
    throw new Error('decide <host> allow|block --reason "..." [--clause "..."] [--terms URL] [--by claude|owner]');
  }
  const data = existsSync(RESEARCH_SITES_FILE) ? JSON.parse(readFileSync(RESEARCH_SITES_FILE, 'utf8')) : { sites: {}, patterns: [] };
  data.sites = { ...(data.sites ?? {}) };
  data.sites[hostOf(host)] = {
    decision, reason: value('--reason'), ...(value('--clause') ? { clause: value('--clause') } : {}), ...(value('--terms') ? { terms: value('--terms') } : {}),
    checked: new Date().toISOString().slice(0, 10), by: value('--by') ?? 'claude',
  };
  data.sites = Object.fromEntries(Object.entries(data.sites).sort(([a], [b]) => a.localeCompare(b)));
  writeFileSync(RESEARCH_SITES_FILE, `${JSON.stringify(data, null, 2)}\n`);
  console.log(`${hostOf(host)}: ${decision}`);
}

const [command = 'queue', ...rest] = process.argv.slice(2);
process.env.LOG_SCRAPER_HTTP ??= 'errors';
if (command === 'check') await check(rest);
else if (command === 'terms' && rest[0]) await terms(rest[0], rest.includes('--archive'));
else if (command === 'decide') decide(rest);
else if (command === 'site' && rest[0]) console.log(siteDecision(rest[0], loadSites()));
else queue(rest);
