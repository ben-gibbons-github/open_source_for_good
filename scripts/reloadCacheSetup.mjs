import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

// What reloadCache.mjs and reloadCacheModify.mjs do before they start the server: the scraper environment, stopping a
// running reloadCacheModify, freeing the dev ports, the components to refresh (all of them, or what a stopped run left),
// and a search index to serve from.

const scrapeMainPath = resolve('server/src/scraping/core/main/ScrapeJobMain.ts');
export const refreshTargetsPath = resolve('server/cache/cachesNeedUpdating.json');
const searchIndexPath = process.env.SEARCH_INDEX_FILE || resolve('server/cache/search_index.sqlite');
export const supervisorStatePath = resolve('server/cache/reloadCacheModify.json');

/** The server's environment: these defaults, under anything set in the shell (dotenv never overrides them). */
export function scraperEnvironment() {
  const scraperEnv = {
    SEARCH_BACKEND: 'index',
    CACHE_ONLY_SCRAPING: 'false',
    SQL_ONLY_CACHE_LOADING: 'false',
    // Per-job and per-page lines flood the terminal and stall the server at millions of jobs.
    LOG_NEW_SCRAPED_JOBS: 'false',
    LOG_SCRAPED_PAGE_COUNTS: 'false',
  };
  const env = { ...process.env };
  for (const [name, value] of Object.entries(scraperEnv)) env[name] ??= value;
  // Editors can set NODE_OPTIONS (debugger hooks), so add the heap size rather than replace it.
  if (!/max-old-space-size/.test(env.NODE_OPTIONS ?? '')) {
    env.NODE_OPTIONS = `${env.NODE_OPTIONS ?? ''} --max-old-space-size=32768`.trim();
  }
  return env;
}

/** The processes listening on these ports (comma separated). */
export function listeningProcessIds(ports) {
  try {
    const processIds = execFileSync('lsof', ['-ti', `:${ports}`, '-sTCP:LISTEN'], { encoding: 'utf8' }).trim();
    return processIds ? processIds.split(/\s+/).map(Number) : [];
  } catch {
    return []; // Nothing is listening.
  }
}

/** Stops whatever listens on the server's and the client's ports (4000, 3010). */
export function freeDevPorts(ports = '4000,3010') {
  const processIds = listeningProcessIds(ports);
  if (processIds.length > 0) {
    try {
      execFileSync('kill', ['-9', ...processIds.map(String)]);
    } catch {
      // Already gone.
    }
  }
}

function isRunning(processId) {
  try {
    process.kill(processId, 0);
    return true;
  } catch {
    return false;
  }
}

/**
 * Stops a running reloadCacheModify (it stops its server and client first), so that it doesn't start its server again
 * once this run has taken the ports.
 */
export async function stopRunningSupervisor() {
  let processId;
  try {
    processId = JSON.parse(readFileSync(supervisorStatePath, 'utf8')).supervisorPid;
  } catch {
    return;
  }
  if (!Number.isInteger(processId) || processId === process.pid || !isRunning(processId)) return;
  let command = '';
  try {
    command = execFileSync('ps', ['-p', String(processId), '-o', 'command='], { encoding: 'utf8' });
  } catch {
    return;
  }
  if (!command.includes('reloadCacheModify')) return; // The process ID now belongs to something else.
  console.log(`Stopping the running reloadCacheModify (pid ${processId}) first.`);
  process.kill(processId, 'SIGTERM');
  for (let waitedMs = 0; waitedMs < 90_000 && isRunning(processId); waitedMs += 500) await sleep(500);
  if (isRunning(processId)) process.kill(processId, 'SIGKILL');
}

export async function readRemainingTargets() {
  try {
    const parsed = JSON.parse(await readFile(refreshTargetsPath, 'utf8'));
    return Array.isArray(parsed) ? parsed.filter((name) => typeof name === 'string') : [];
  } catch {
    return [];
  }
}

/** Every component to refresh, or (resume) what a stopped run hadn't finished. */
export async function prepareRefreshTargets(resume) {
  if (resume) {
    const remaining = await readRemainingTargets();
    console.log(remaining.length > 0
      ? `Resuming: ${remaining.length} component(s) still to refresh.`
      : 'Nothing left to resume: no forced refreshes (components still refresh when their data is stale).');
    return;
  }
  const scrapeMainSource = await readFile(scrapeMainPath, 'utf8');
  const scraperNames = [...new Set([...scrapeMainSource.matchAll(/name:\s*'([^']+)'/g)].map((match) => match[1]))];
  if (scraperNames.length === 0) {
    throw new Error('No scraper component names found in ScrapeJobMain.ts');
  }
  await writeFile(refreshTargetsPath, `${JSON.stringify(scraperNames, null, 2)}\n`, 'utf8');
  console.log(`Prepared ${scraperNames.length} cache refresh target(s).`);
}

/** The server only writes to an index that exists, so build one before it starts if needed (or when asked). */
export function ensureSearchIndex(rebuild, env) {
  if (!rebuild && existsSync(searchIndexPath)) return;
  console.log(`${existsSync(searchIndexPath) ? 'Rebuilding' : 'Building'} the search index from the jobs DB. This takes a while.`);
  const build = spawnSync('npm', ['run', 'search-index:build', '--prefix', 'server'], { stdio: 'inherit', env });
  if (build.status !== 0) {
    throw new Error(`Search index build failed (exit ${build.status ?? build.signal}); the server was not started.`);
  }
}
