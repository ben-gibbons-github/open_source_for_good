// The main-thread side of candidateWorker.ts: candidate selection off the main thread, with the old in-process path as the
// fallback whenever the worker is off (INDEX_WORKER=0, under a test) or fails.
import { Worker } from 'node:worker_threads';
import { underTest } from '../database/liveDatabaseGuard.js';
import type { CandidateSearchResult } from './SearchIndexQuery.js';
import type { CandidateReply, CandidateRequest } from './candidateWorker.js';

const WORKERS = Math.max(1, Number(process.env.INDEX_WORKERS ?? 1));
const REQUEST_TIMEOUT_MS = 120_000;

interface Slot { worker: Worker; busy: number; }
let slots: Slot[] | null = null;
let nextId = 1;
const pending = new Map<number, { resolve: (result: CandidateSearchResult) => void; reject: (error: Error) => void; slot: Slot; timer: NodeJS.Timeout }>();
let broken = false;

export function indexWorkerEnabled(): boolean {
  return !broken && process.env.INDEX_WORKER !== '0' && !underTest();
}

function newWorker(): Worker {
  // Compiled (dist/*.js): the worker file sits next to this one. From source under tsx (*.ts): through the boot file, which
  // registers tsx's loader in the worker thread first.
  if (import.meta.url.endsWith('.ts')) {
    return new Worker(new URL('./candidateWorkerBoot.mjs', import.meta.url), { workerData: { entry: new URL('./candidateWorker.ts', import.meta.url).href } });
  }
  return new Worker(new URL('./candidateWorker.js', import.meta.url));
}

function failSlot(slot: Slot, error: Error): void {
  for (const [id, entry] of pending) {
    if (entry.slot === slot) { clearTimeout(entry.timer); pending.delete(id); entry.reject(error); }
  }
}

function start(): Slot[] {
  if (slots) return slots;
  slots = [];
  for (let i = 0; i < WORKERS; i += 1) {
    const worker = newWorker();
    const slot: Slot = { worker, busy: 0 };
    worker.on('message', (reply: CandidateReply) => {
      const entry = pending.get(reply.id);
      if (!entry) return;
      clearTimeout(entry.timer);
      pending.delete(reply.id);
      entry.slot.busy -= 1;
      if ('error' in reply) entry.reject(new Error(reply.error)); else entry.resolve(reply.result);
    });
    worker.on('error', (error) => {
      console.error('[SearchIndex] The candidate worker failed; searches use the main thread from now on:', error);
      broken = true;
      failSlot(slot, error instanceof Error ? error : new Error(String(error)));
    });
    worker.on('exit', () => { if (!broken) { broken = true; failSlot(slot, new Error('candidate worker exited')); } });
    worker.unref();
    slots.push(slot);
  }
  return slots;
}

/** Runs one selection on the least busy worker; rejects when the worker fails (the caller falls back). */
type WithoutId<T> = T extends unknown ? Omit<T, 'id'> : never
export function selectInWorker(request: WithoutId<CandidateRequest>): Promise<CandidateSearchResult> {
  const pool = start();
  const slot = pool.reduce((best, candidate) => (candidate.busy < best.busy ? candidate : best));
  const id = nextId++;
  slot.busy += 1;
  return new Promise<CandidateSearchResult>((resolve, reject) => {
    const timer = setTimeout(() => {
      pending.delete(id);
      slot.busy -= 1;
      reject(new Error(`candidate worker took over ${REQUEST_TIMEOUT_MS / 1000} s`));
    }, REQUEST_TIMEOUT_MS);
    pending.set(id, { resolve, reject, slot, timer });
    slot.worker.postMessage({ ...request, id } as CandidateRequest);
  });
}
