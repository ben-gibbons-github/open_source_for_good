import { readFileSync } from 'node:fs';
import { findBoards } from './CareersFinder.js';
import { crawlIds, crawlIndexLeads } from './CrawlIndexLeads.js';
import { SEED_KINDS, wikidataSeeds } from './WikidataSeeds.js';
import { addBoards, checkBoard, listedSlugs, parseCandidateFor, platformRefusal, PLATFORMS, type BoardCheck } from './BoardValidation.js';

// Checks candidate boards on a platform we already scrape, and optionally adds the ones that pass.
//   npm run boards -- check <platform> <slug|slug|Name>... [--file candidates.txt] [--add --from "<where found>"] [--recheck]
// Each board is read with the platform's scraper (through scraperFetch), and one job page through the
// page checks. --add appends passing boards to server/data/ats-discovery/<platform>.txt (the server
// re-reads it every scrape cycle) under a provenance comment; --from says where they were found.
// Workday candidates are `tenant|wdN|site[|Name]` or myworkdayjobs.com URLs; only their first page is read.
// iCIMS candidates are `host[|Name]` (without .icims.com) or icims.com URLs; also first page only.
// Oracle candidates are `host|dc|site[|Name]` or CandidateExperience URLs; also first page only.

function usage(): never {
  console.log(`usage: npm run boards -- check <platform> <slug>... [--file path] [--add --from "<where found>"] [--recheck]\n       npm run boards -- find <website[|Name]>... [--file path]\n       npm run boards -- crawl <platform> [--pages n] [--from-page n] [--crawl CC-MAIN-...] [--pattern host/prefix*]\n       npm run boards -- crawls\n       npm run boards -- seeds <${Object.keys(SEED_KINDS).join('|')}> [--country US] [--limit 200] [--places]\nplatforms: ${Object.keys(PLATFORMS).join(', ')}`);
  process.exit(1);
}

async function check(args: string[]): Promise<void> {
  const value = (flag: string) => {
    const index = args.indexOf(flag);
    return index >= 0 ? args[index + 1] : undefined;
  };
  const flagValues = new Set(['--file', '--from'].map(value).filter(Boolean));
  const [platform, ...rest] = args.filter((arg) => !arg.startsWith('--') && !flagValues.has(arg));
  if (!platform) usage();
  const refusal = platformRefusal(platform);
  if (refusal) {
    console.log(`refused: ${refusal}`);
    process.exit(1);
  }
  const file = value('--file');
  const lines = [...rest, ...(file ? readFileSync(file, 'utf8').split(/\r?\n/) : [])];
  const candidates = lines.map((line) => parseCandidateFor(platform, line)).filter((candidate) => candidate !== null);
  if (candidates.length === 0) usage();
  const add = args.includes('--add');
  const from = value('--from');
  if (add && !from) {
    console.log('--add needs --from "<where the boards were found>" for the provenance comment');
    process.exit(1);
  }

  // --recheck: check boards already listed too (they're never added twice).
  const listed = args.includes('--recheck') ? new Set<string>() : listedSlugs(platform);
  const checks: BoardCheck[] = [];
  // One board at a time: scraperFetch paces each host, and a check is a handful of requests.
  for (const candidate of candidates) {
    const result = await checkBoard(platform, candidate, listed);
    checks.push(result);
    console.log(`${result.verdict.padEnd(16)} ${candidate.slug} jobs=${result.jobs} employer="${result.employer}" ${result.detail}${result.sampleUrl ? ` sample=${result.sampleUrl}` : ''}`);
  }
  const counts = checks.reduce<Record<string, number>>((acc, item) => ({ ...acc, [item.verdict]: (acc[item.verdict] ?? 0) + 1 }), {});
  const passingJobs = checks.filter((item) => item.verdict === 'pass').reduce((sum, item) => sum + item.jobs, 0);
  console.log(`\n${checks.length} checked: ${JSON.stringify(counts)}; passing boards list ${passingJobs} jobs`);
  if (add) {
    const added = addBoards(platform, checks, from!, new Date().toISOString().slice(0, 10));
    console.log(`added ${added} board(s) to server/data/ats-discovery/${platform}.txt`);
  }
}

// Finds board leads on employers' own websites (CareersFinder.ts): one line per lead, `platform<TAB>candidate`,
// ready for `check <platform> --file`. Sites are `website` or `website|Employer Name`; the name is carried
// onto each lead's candidate line.
const SITE_LIMIT_MS = 5 * 60_000;

async function find(args: string[]): Promise<void> {
  const fileIndex = args.indexOf('--file');
  const file = fileIndex >= 0 ? args[fileIndex + 1] : undefined;
  const named = args.filter((arg, index) => !arg.startsWith('--') && !(fileIndex >= 0 && index === fileIndex + 1));
  const lines = [...named, ...(file ? readFileSync(file, 'utf8').split(/\r?\n/) : [])];
  const sites = lines.map((line) => line.trim()).filter((line) => line && !line.startsWith('#'));
  if (sites.length === 0) usage();
  const outcomes: Record<string, number> = {};
  let leads = 0;
  for (const entry of sites) {
    const [site, name] = entry.split('|').map((part) => part.trim());
    // One site's failure is that site's outcome, not the run's end; so is a site that holds the run past SITE_LIMIT_MS
    // (a request can stall where the page timeout doesn't reach: 17 minutes on pvamu.edu, 2026-10-04).
    let timer: NodeJS.Timeout | undefined;
    const limit = new Promise<never>((_, reject) => { timer = setTimeout(() => reject(new Error(`no answer in ${SITE_LIMIT_MS / 60_000} minutes`)), SITE_LIMIT_MS); });
    const finding = await Promise.race([findBoards(site, name || undefined), limit]).finally(() => clearTimeout(timer)).catch((error: unknown) => ({
      site, outcome: 'error' as const, detail: String((error as Error)?.message ?? error).slice(0, 160), pagesRead: 0, leads: [], otherAts: [],
    }));
    outcomes[finding.outcome] = (outcomes[finding.outcome] ?? 0) + 1;
    leads += finding.leads.length;
    console.log(`# ${finding.outcome} ${finding.site} pages=${finding.pagesRead}${finding.detail ? ` ${finding.detail}` : ''}${finding.otherAts.length ? ` other=${finding.otherAts.join(',')}` : ''}`);
    for (const lead of finding.leads) console.log(`${lead.platform}\t${lead.line}${name ? `|${name}` : ''}`);
  }
  console.log(`# ${sites.length} sites: ${JSON.stringify(outcomes)}; ${leads} board leads`);
}

// Board leads from the Common Crawl URL index (CrawlIndexLeads.ts): one query at a time, URLs only. Prints
// `platform<TAB>candidate` lines like find, without boards already listed.
async function crawl(args: string[]): Promise<void> {
  const value = (flag: string) => {
    const index = args.indexOf(flag);
    return index >= 0 ? args[index + 1] : undefined;
  };
  const platform = args[0];
  if (!platform || platform.startsWith('--')) usage();
  const only = value('--pattern');
  const result = await crawlIndexLeads(platform, Number(value('--pages') ?? 1), Number(value('--from-page') ?? 0), value('--crawl'), only ? [only] : undefined);
  console.log(`# ${result.crawl}: ${result.pagesRead} index page(s) read of ${JSON.stringify(result.pagesAvailable)}; ${result.urlsRead} URLs; ${result.leads.length} unlisted board leads${result.failures.length ? `; not answered: ${result.failures.join(', ')}` : ''}`);
  for (const lead of result.leads) console.log(`${lead.platform}\t${lead.line}`);
}

// Seed websites from Wikidata (WikidataSeeds.ts): `website|Name` lines, ready for `find --file`.
async function seeds(args: string[]): Promise<void> {
  const value = (flag: string) => {
    const index = args.indexOf(flag);
    return index >= 0 ? args[index + 1] : undefined;
  };
  const kind = args[0];
  if (!kind || kind.startsWith('--')) usage();
  const limit = Number(value('--limit') ?? 200);
  if (!Number.isFinite(limit) || limit < 1) usage();
  const withPlace = args.includes('--places');
  const found = await wikidataSeeds(kind, value('--country') ?? 'US', limit, withPlace);
  console.log(`# ${found.length} ${kind} websites from Wikidata (CC0), most-linked first${withPlace ? '; then where each is' : ''}`);
  for (const seed of found) console.log(`${seed.website}|${seed.name}${withPlace ? `|${seed.place ?? ''}` : ''}`);
}

const [command, ...rest] = process.argv.slice(2);
process.env.LOG_SCRAPER_HTTP ??= 'errors';
if (command === 'check') await check(rest);
else if (command === 'find') await find(rest);
else if (command === 'crawl') await crawl(rest);
else if (command === 'seeds') await seeds(rest);
// The crawls the index holds, newest first, for `crawl --crawl <id>`.
else if (command === 'crawls') console.log((await crawlIds()).join('\n'));
else usage();
