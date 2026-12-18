import { spawn } from 'node:child_process';
import { createWriteStream, existsSync, renameSync, rmSync, statSync, watch, writeFileSync } from 'node:fs';
import { createInterface } from 'node:readline';
import { resolve } from 'node:path';
import {
  ensureSearchIndex,
  freeDevPorts,
  listeningProcessIds,
  prepareRefreshTargets,
  scraperEnvironment,
  stopRunningSupervisor,
  supervisorStatePath,
} from './reloadCacheSetup.mjs';

// reloadCache whose server restarts itself, safely, when its code changes, so an edit goes live without stopping the
// run. The client keeps running through server restarts.
//   npm run reloadCacheModify                      refresh all components, as reloadCache does
//   npm run reloadCacheModify -- --resume          continue a stopped run
//   npm run reloadCacheModify -- --rebuild-index   rebuild the search index from the jobs DB first
//   npm run reloadCacheModify -- --no-client       the server only
// A restart: 20 s after the last edit under server/src (tests aside) or to server/.env, `tsc --noEmit` checks the
// server. If it passes, the server gets SIGTERM (its graceful shutdown; SIGKILL after 45 s) and starts again, resuming:
// a restart never rewrites cachesNeedUpdating.json, so it refreshes only what the run hadn't finished. Type errors keep
// the running server and wait for the next edit. Other ways to restart:
//   touch server/cache/restart-server.request   restart now (still type checked), e.g. after editing server/data
//   touch server/cache/restart-server.hold      hold edits during a change across many files; remove it to restart
// A server that fails by itself is started again after 15 s (resuming), unless it stopped within 2 minutes of starting
// or has failed 3 times in the last hour; one stopped from outside (a signal) stays stopped. Either way it waits for an
// edit or a restart request.
// Everything printed also goes to server/cache/reloadCacheModify.log (the last run's: reloadCacheModify.previous.log);
// server/cache/reloadCacheModify.json holds the state. Running reloadCache, or this again, stops this one first.

const QUIET_MS = 20_000;
const STOP_TIMEOUT_MS = 45_000;
const START_GRACE_MS = 2 * 60_000;
const CRASH_RESTART_DELAY_MS = 15_000;
const CRASH_RESTARTS_PER_HOUR = 3;
const POLL_MS = 2_000;
const LOG_ROTATE_BYTES = 1024 ** 3;

const flags = new Set(process.argv.slice(2));
const knownFlags = ['--rebuild-index', '--resume', '--no-client'];
const unknownFlags = [...flags].filter((flag) => !knownFlags.includes(flag));
if (unknownFlags.length > 0) {
  throw new Error(`Unknown option(s): ${unknownFlags.join(', ')}. Usage: npm run reloadCacheModify [-- --resume] [--rebuild-index] [--no-client]`);
}
const withClient = !flags.has('--no-client');

const serverDir = resolve('server');
const sourceDir = resolve('server/src');
const envFilePath = resolve('server/.env');
const requestPath = resolve('server/cache/restart-server.request');
const holdPath = resolve('server/cache/restart-server.hold');
const logPath = resolve('server/cache/reloadCacheModify.log');
const previousLogPath = resolve('server/cache/reloadCacheModify.previous.log');
const localTsc = resolve('server/node_modules/.bin/tsc');

const env = scraperEnvironment();
const serverPort = String(Number(env.PORT) || 4000);

await stopRunningSupervisor();
freeDevPorts(withClient ? `${serverPort},3010` : serverPort);
await prepareRefreshTargets(flags.has('--resume'));
ensureSearchIndex(flags.has('--rebuild-index'), env);

// Output: to the terminal with a coloured name, and to the log file plain.
const colours = { server: 36, client: 35, modify: 33 };
const useColour = Boolean(process.stdout.isTTY);
if (existsSync(logPath)) renameSync(logPath, previousLogPath);
let logStream = createWriteStream(logPath, { flags: 'a' });

function write(name, line, toStderr = false) {
  const label = `[${name}]`;
  (toStderr ? process.stderr : process.stdout).write(`${useColour ? `\x1b[${colours[name]}m${label}\x1b[0m` : label} ${line}\n`);
  logStream.write(`${label} ${line}\n`);
}

function log(message) {
  write('modify', `${new Date().toTimeString().slice(0, 8)} ${message}`);
}

function rotateLogIfLarge() {
  try {
    if (statSync(logPath).size < LOG_ROTATE_BYTES) return;
  } catch {
    return;
  }
  logStream.end();
  renameSync(logPath, previousLogPath);
  logStream = createWriteStream(logPath, { flags: 'a' });
}

function relay(child, name, onLine = () => {}) {
  for (const [stream, toStderr] of [[child.stdout, false], [child.stderr, true]]) {
    createInterface({ input: stream, crlfDelay: Infinity }).on('line', (line) => {
      write(name, line, toStderr);
      onLine(line);
    });
  }
}

/** Signals a child and everything it started (each child leads its own process group). */
function signalGroup(child, signal) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  try {
    process.kill(-child.pid, signal);
  } catch {
    // Already gone.
  }
}

// State, also written to supervisorStatePath for anyone checking on the run.
const state = {
  supervisorPid: process.pid,
  serverPid: null,
  serverPort: Number(serverPort),
  status: 'starting',
  serverStartedAt: null,
  serverListeningAt: null,
  restarts: 0,
  lastRestart: null,
  lastCheck: null,
  waitingFor: null,
  updatedAt: null,
};

function saveState(changes = {}) {
  Object.assign(state, changes, { updatedAt: new Date().toISOString() });
  try {
    writeFileSync(supervisorStatePath, `${JSON.stringify(state, null, 2)}\n`);
  } catch (error) {
    log(`Could not write ${supervisorStatePath}: ${error.message}`);
  }
}

let server = null;
let serverExit = null; // Resolves when the running server has exited.
let stoppingServer = false;
let client = null;
let shuttingDown = false;
const unexpectedExits = [];

function startServer() {
  stoppingServer = false;
  const startedAt = Date.now();
  const child = spawn(process.execPath, ['--import', 'tsx', 'src/index.ts'], {
    cwd: serverDir,
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
    detached: true,
  });
  server = child;
  // The server's graceful shutdown exits with code 0 whatever started it, so its own line says which signal (or
  // uncaughtException) it was.
  let shutdownCause = null;
  serverExit = new Promise((resolveExit) => {
    child.on('exit', (code, signal) => {
      if (server === child) server = null;
      resolveExit();
      onServerExit(code, signal ?? shutdownCause, Date.now() - startedAt);
    });
  });
  relay(child, 'server', (line) => {
    if (state.serverListeningAt === null && line.includes(`Server running on http://localhost:${serverPort}`)) {
      saveState({ status: 'running', serverListeningAt: new Date().toISOString() });
    }
    shutdownCause = /^Received (\w+)\. Starting graceful shutdown/.exec(line)?.[1] ?? shutdownCause;
  });
  saveState({
    status: 'starting the server',
    serverPid: child.pid,
    serverStartedAt: new Date(startedAt).toISOString(),
    serverListeningAt: null,
    waitingFor: null,
  });
}

async function stopServer() {
  const child = server;
  if (!child) return;
  stoppingServer = true;
  saveState({ status: 'stopping the server' });
  signalGroup(child, 'SIGTERM');
  const killTimer = setTimeout(() => {
    log(`The server didn't stop within ${STOP_TIMEOUT_MS / 1000} s of SIGTERM: killing it.`);
    signalGroup(child, 'SIGKILL');
  }, STOP_TIMEOUT_MS);
  await serverExit;
  clearTimeout(killTimer);
  signalGroup(child, 'SIGKILL'); // Anything the server started that outlived it.
}

const OUTSIDE_SIGNALS = ['SIGKILL', 'SIGTERM', 'SIGINT', 'SIGHUP'];

function onServerExit(code, cause, ranMs) {
  if (stoppingServer || shuttingDown) return;
  const how = cause ? `${cause}, exit code ${code}` : `exit code ${code}`;
  saveState({ serverPid: null });
  const now = Date.now();
  unexpectedExits.push(now);
  while (unexpectedExits[0] < now - 60 * 60_000) unexpectedExits.shift();
  const takenBy = listeningProcessIds(serverPort);
  if (takenBy.length > 0) {
    log(`The server stopped (${how}) and port ${serverPort} now belongs to another process (${takenBy.join(', ')}): stopping, so as not to fight it.`);
    void shutDown(0);
  } else if (OUTSIDE_SIGNALS.includes(cause)) {
    log(`The server was stopped from outside (${how}). Waiting for an edit or a restart request (touch ${requestPath}).`);
    saveState({ status: 'stopped from outside', waitingFor: 'an edit or a restart request' });
  } else if (ranMs < START_GRACE_MS) {
    log(`The server stopped (${how}) ${Math.round(ranMs / 1000)} s after starting. Waiting for an edit or a restart request (touch ${requestPath}).`);
    saveState({ status: 'stopped while starting', waitingFor: 'an edit or a restart request' });
  } else if (unexpectedExits.length > CRASH_RESTARTS_PER_HOUR) {
    log(`The server stopped (${how}), the ${unexpectedExits.length}th time this hour. Waiting for an edit or a restart request.`);
    saveState({ status: 'stopped repeatedly', waitingFor: 'an edit or a restart request' });
  } else {
    log(`The server stopped (${how}) after ${Math.round(ranMs / 60_000)} min. Starting it again in ${CRASH_RESTART_DELAY_MS / 1000} s (resuming).`);
    saveState({ status: 'stopped: restarting soon' });
    setTimeout(() => requestRestart('the server stopped by itself'), CRASH_RESTART_DELAY_MS);
  }
}

// Restarts: a type check first; the running server stays up if it fails.
const changedFiles = new Set();
let quietTimer = null;
let restarting = false;
let pendingReason = null;
let heldReason = null;

function runTypeCheck() {
  return new Promise((resolveCheck) => {
    const [command, args] = existsSync(localTsc)
      ? [localTsc, ['--noEmit', '-p', 'tsconfig.json']]
      : ['npx', ['tsc', '--noEmit', '-p', 'tsconfig.json']];
    const check = spawn(command, args, { cwd: serverDir, env, stdio: ['ignore', 'pipe', 'pipe'] });
    let output = '';
    check.stdout.on('data', (chunk) => output += chunk);
    check.stderr.on('data', (chunk) => output += chunk);
    check.on('error', (error) => resolveCheck({ ok: false, output: error.message }));
    check.on('exit', (code) => resolveCheck({ ok: code === 0, output }));
  });
}

function onEdit(file) {
  if (shuttingDown) return;
  changedFiles.add(file);
  clearTimeout(quietTimer);
  quietTimer = setTimeout(() => requestRestart('edits'), QUIET_MS);
}

async function requestRestart(reason) {
  if (shuttingDown) return;
  if (restarting) {
    pendingReason = reason;
    return;
  }
  if (reason !== 'restart requested' && existsSync(holdPath)) {
    heldReason = reason;
    saveState({ waitingFor: `${holdPath} to be removed` });
    return;
  }
  restarting = true;
  clearTimeout(quietTimer);
  const files = [...changedFiles];
  changedFiles.clear();
  const what = files.length > 0 ? `${files.slice(0, 5).join(', ')}${files.length > 5 ? ` and ${files.length - 5} more` : ''}` : 'no edits';
  log(`Restart (${reason}; ${what}): type checking the server first.`);
  saveState({ status: 'type checking' });
  const check = await runTypeCheck();
  const errorLines = check.output.split('\n').filter((line) => line.trim());
  saveState({ lastCheck: { at: new Date().toISOString(), ok: check.ok, errors: check.ok ? [] : errorLines.slice(0, 20) } });
  if (shuttingDown) return;
  if (!check.ok) {
    for (const line of errorLines.slice(0, 40)) log(`  ${line}`);
    log(`Type check failed: ${server ? 'the running server stays up' : 'the server stays stopped'}; waiting for the next edit.`);
    saveState({ status: server ? 'running (type errors in the edits)' : 'stopped (type errors)', waitingFor: 'an edit that passes the type check' });
    for (const file of files) changedFiles.add(file); // Still to go live once fixed.
  } else {
    log(`Type check passed: ${server ? 'stopping the server (graceful shutdown)' : 'starting the server'}.`);
    await stopServer();
    if (shuttingDown) return;
    freeDevPorts(serverPort);
    startServer();
    saveState({ restarts: state.restarts + 1, lastRestart: { at: new Date().toISOString(), reason, files } });
    log(`Server started again (pid ${server.pid}), resuming the components the run hadn't finished.`);
  }
  restarting = false;
  if (pendingReason) {
    const next = pendingReason;
    pendingReason = null;
    void requestRestart(next);
  }
}

function isServerCode(file) {
  return /\.(ts|tsx|mts|cts|js|mjs|cjs|json)$/.test(file)
    && !/(\.test\.|\.spec\.|(^|\/)__tests__\/|(^|\/)tests?\/)/.test(file);
}

const sourceWatcher = watch(sourceDir, { recursive: true }, (_event, file) => {
  if (file && isServerCode(file.split('\\').join('/'))) onEdit(`server/src/${file}`);
});

function modifiedTime(path) {
  try {
    return statSync(path).mtimeMs;
  } catch {
    return null;
  }
}

let envFileTime = modifiedTime(envFilePath);
let holding = existsSync(holdPath);
const poller = setInterval(() => {
  rotateLogIfLarge();
  if (existsSync(requestPath)) {
    rmSync(requestPath, { force: true });
    void requestRestart('restart requested');
  }
  const envTime = modifiedTime(envFilePath);
  if (envTime !== envFileTime) {
    envFileTime = envTime;
    onEdit('server/.env');
  }
  const holdNow = existsSync(holdPath);
  if (holding && !holdNow && heldReason) {
    const reason = heldReason;
    heldReason = null;
    void requestRestart(reason);
  }
  if (!holding && holdNow) log(`Holding edits until ${holdPath} is removed.`);
  holding = holdNow;
}, POLL_MS);

function startClient() {
  const startedAt = Date.now();
  client = spawn('npm', ['run', 'dev', '--prefix', 'client'], { env, stdio: ['ignore', 'pipe', 'pipe'], detached: true });
  relay(client, 'client');
  client.on('exit', (code, signal) => {
    if (shuttingDown) return;
    if (Date.now() - startedAt > 60_000) {
      log(`The client stopped (${signal ?? `exit code ${code}`}): starting it again.`);
      startClient();
    } else {
      log(`The client stopped (${signal ?? `exit code ${code}`}) within a minute of starting: leaving it stopped.`);
    }
  });
}

async function shutDown(exitCode) {
  if (shuttingDown) return;
  shuttingDown = true;
  log('Stopping the server and the client.');
  sourceWatcher.close();
  clearInterval(poller);
  clearTimeout(quietTimer);
  signalGroup(client, 'SIGTERM');
  stoppingServer = true;
  await stopServer();
  signalGroup(client, 'SIGKILL');
  saveState({ status: 'stopped', supervisorPid: null, serverPid: null, waitingFor: null });
  logStream.end(() => process.exit(exitCode));
}

// npm passes a Ctrl+C on as a second SIGINT, so only one more than a second later means "don't wait".
let firstInterruptAt = null;
for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) {
  process.on(signal, () => {
    firstInterruptAt ??= Date.now();
    if (Date.now() - firstInterruptAt > 1000) {
      // A second Ctrl+C: don't wait for the graceful shutdown.
      signalGroup(server, 'SIGKILL');
      signalGroup(client, 'SIGKILL');
      process.exit(1);
    }
    void shutDown(0);
  });
}
process.on('uncaughtException', (error) => {
  log(`reloadCacheModify failed: ${error.stack ?? error}`);
  void shutDown(1);
});
// Last resort: never leave the server or the client running without this process.
process.on('exit', () => {
  signalGroup(server, 'SIGKILL');
  signalGroup(client, 'SIGKILL');
});

log(`Starting the server${withClient ? ' and the client' : ''} (SEARCH_BACKEND=${env.SEARCH_BACKEND}). Edits under server/src restart the server after a ${QUIET_MS / 1000} s quiet and a passing type check.`);
if (withClient) startClient();
startServer();
