// A helper thread of candidateWorker.ts: reads the rows of one chunk of a search's candidates so their pages are in the operating
// system's cache before the worker's own load (SearchIndexQuery.candidatePrefetch). It returns nothing; reading is the point.
// It counts itself in signal[1] once its connection is open (a search skips the warm-up until all helpers are), and each finished
// chunk in signal[0].
import { parentPort, workerData } from 'node:worker_threads';
import Database from 'better-sqlite3';
import { JOB_ROW_COLUMNS } from './SearchIndexStore.js';

const { file, signal } = workerData as { file: string; signal: SharedArrayBuffer };
const flag = new Int32Array(signal);
const db = new Database(file, { readonly: true });
db.pragma('busy_timeout = 5000');
const statement = db.prepare(`SELECT ${JOB_ROW_COLUMNS} FROM jobs WHERE rid IN (SELECT value FROM json_each(?)) AND dup = 0`);

parentPort!.on('message', (chunk: number[]) => {
  try {
    for (const _row of statement.iterate(JSON.stringify(chunk))) { /* read only */ }
  } catch { /* a failed warm-up costs nothing but the speed-up */ }
  Atomics.add(flag, 0, 1);
  Atomics.notify(flag, 0);
});
Atomics.add(flag, 1, 1);
