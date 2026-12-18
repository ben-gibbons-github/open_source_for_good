import 'dotenv/config';

import {
  countScraperHttpCacheRowsCachedBefore,
  deleteScraperHttpCacheRows,
  summarizeScraperHttpCache,
} from '../../../database/CacheDatabase.js';
import { getCachedPageCutoffs, pruneCachedPagesPastTtl } from './ScraperHttpCache.js';

/**
 * Inspect and control the scraper HTTP cache.
 *
 *   npm run http-cache                                   per-source stats + effective TTL/mode
 *   npm run http-cache -- purge --source Greenhouse     refetch every Greenhouse page next run
 *   npm run http-cache -- purge --url-prefix https://boards-api.greenhouse.io/v1/boards/acme
 *   npm run http-cache -- purge --expired               drop pages past their current TTL
 */
const HOUR_MS = 60 * 60 * 1000;
const UNTAGGED = '(untagged)';

function formatAge(ms: number): string {
  if (!ms) return '-';
  const hours = (Date.now() - ms) / HOUR_MS;
  return hours >= 48 ? `${(hours / 24).toFixed(1)}d` : `${hours.toFixed(1)}h`;
}

function formatMb(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toFixed(1)}MB`;
}

function printStats(): void {
  const cutoffs = new Map(getCachedPageCutoffs().map((cutoff) => [cutoff.source ?? UNTAGGED, cutoff]));
  const stats = summarizeScraperHttpCache();
  const rows = stats.map((entry) => {
    const cutoff = cutoffs.get(entry.source);
    const source = entry.source === UNTAGGED ? null : entry.source;
    return [
      entry.source,
      String(entry.rows),
      formatMb(entry.storedBytes),
      cutoff ? String(countScraperHttpCacheRowsCachedBefore(source, cutoff.cachedBeforeMs)) : '-',
      formatAge(entry.newestCachedAtMs),
      formatAge(entry.oldestCachedAtMs),
      cutoff ? `${(cutoff.ttlMs / HOUR_MS).toFixed(0)}h ${cutoff.mode}` : '-',
    ];
  });
  const header = ['source', 'pages', 'stored', 'pastTtl', 'newest', 'oldest', 'ttl/mode'];
  const widths = header.map((title, column) => Math.max(title.length, ...rows.map((row) => row[column].length)));
  const format = (cells: string[]) => cells.map((cell, column) => cell.padEnd(widths[column])).join('  ');
  console.log(format(header));
  for (const row of rows) console.log(format(row));
  const totals = stats.reduce((sum, entry) => ({ rows: sum.rows + entry.rows, bytes: sum.bytes + entry.storedBytes }), { rows: 0, bytes: 0 });
  console.log(`\n${totals.rows} cached pages, ${formatMb(totals.bytes)} stored. "${UNTAGGED}" pages predate per-source tagging.`);
}

function readFlag(args: string[], name: string): string | undefined {
  const index = args.indexOf(name);
  return index >= 0 ? args[index + 1] : undefined;
}

function main(): void {
  const [command = 'stats', ...args] = process.argv.slice(2);
  if (command === 'stats') {
    printStats();
    return;
  }
  if (command === 'purge') {
    if (args.includes('--expired')) {
      console.log(`Deleted ${pruneCachedPagesPastTtl()} page(s) past their TTL.`);
      return;
    }
    const source = readFlag(args, '--source');
    const urlPrefix = readFlag(args, '--url-prefix');
    if (!source && !urlPrefix) {
      throw new Error('purge needs --source <Name>, --url-prefix <url> or --expired');
    }
    console.log(`Deleted ${deleteScraperHttpCacheRows({ source, urlPrefix })} cached page(s).`);
    return;
  }
  throw new Error(`Unknown command "${command}". Use: stats | purge --source <Name> | purge --url-prefix <url> | purge --expired`);
}

try {
  main();
} catch (error) {
  console.error(String((error as Error)?.message ?? error));
  process.exitCode = 1;
}
