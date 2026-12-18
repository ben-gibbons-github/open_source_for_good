import { spawn } from 'node:child_process';
import {
  ensureSearchIndex,
  freeDevPorts,
  prepareRefreshTargets,
  scraperEnvironment,
  stopRunningSupervisor,
} from './reloadCacheSetup.mjs';

// Refreshes every scraper component and serves search from the SQLite index (SEARCH_BACKEND=index).
//   npm run reloadCache                      refresh all components; build the index first if missing
//   npm run reloadCache -- --rebuild-index   rebuild the search index from the jobs DB first (~30 min)
//   npm run reloadCache -- --watch           restart the server on code edits (kills long crawls; reloadCacheModify
//                                            restarts it safely instead)
//   npm run reloadCache -- --resume          continue a stopped run: refresh only the components it
//                                            hadn't finished (the server drops each one from
//                                            server/cache/cachesNeedUpdating.json as it completes)
// Variables set in the shell still win over these defaults (dotenv never overrides them), e.g.
// LOG_NEW_SCRAPED_JOBS=true npm run reloadCache.

const flags = new Set(process.argv.slice(2));
const unknownFlags = [...flags].filter((flag) => !['--rebuild-index', '--watch', '--resume'].includes(flag));
if (unknownFlags.length > 0) {
  throw new Error(`Unknown option(s): ${unknownFlags.join(', ')}. Usage: npm run reloadCache [-- --rebuild-index] [--watch] [--resume]`);
}

const env = scraperEnvironment();
await stopRunningSupervisor();
freeDevPorts();
await prepareRefreshTargets(flags.has('--resume'));
ensureSearchIndex(flags.has('--rebuild-index'), env);

const serverCommand = `cd server && npx tsx ${flags.has('--watch') ? 'watch ' : ''}src/index.ts`;
console.log(`Starting server (${flags.has('--watch') ? 'watch' : 'no watch'}, SEARCH_BACKEND=${env.SEARCH_BACKEND}) and client.`);

const child = spawn(
  'npx',
  [
    'concurrently',
    '--kill-others',
    '--kill-others-on-fail',
    '-n',
    'server,client',
    '-c',
    'cyan,magenta',
    serverCommand,
    'npm run dev --prefix client',
  ],
  { stdio: 'inherit', env },
);
child.on('exit', (code) => process.exitCode = code ?? 1);
