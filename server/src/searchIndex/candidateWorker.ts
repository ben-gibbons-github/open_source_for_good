// A worker thread that runs the search index's candidate selection (the full-text queries of SearchIndexQuery: 3-9 s of native
// SQLite for a cold search) on its own read-only connection, so the server's main thread keeps answering while it works
// (the owner, 2026-11-03: fix the hangs on searching). Started by candidateWorkerClient.ts; never opened by anything else.
import { parentPort, Worker } from 'node:worker_threads';
import { candidatePrefetch, SearchIndexQuery, type CandidateSearchResult } from './SearchIndexQuery.js';
import { SearchIndexStore } from './SearchIndexStore.js';

export type CandidateRequest =
  | { id: number; op: 'find'; file: string; gen: number; query: string; homeCountry: string | null; limit: number; seniorityLevels: readonly number[] }
  | { id: number; op: 'resume'; file: string; gen: number; titles: readonly string[]; homeCountry: string | null; limit: number; seniorityLevels: readonly number[]; phrase: readonly string[] };
export type CandidateReply = { id: number; result: CandidateSearchResult } | { id: number; error: string };

let store: SearchIndexStore | null = null;
let query: SearchIndexQuery | null = null;
let openGen = -1;

parentPort!.on('message', (request: CandidateRequest) => {
  try {
    // A rebuilt index is a new file under the same name: the client counts its handle's generations and the worker reopens.
    if (!store || !query || request.gen !== openGen) {
      store?.close();
      store = new SearchIndexStore(request.file, { readonly: true });
      query = new SearchIndexQuery(store);
      openGen = request.gen;
      startHelpers(request.file);
    }
    const result = request.op === 'resume'
      ? query.findResumeCandidates(request.titles, request.homeCountry, request.limit, request.seniorityLevels, request.phrase)
      : query.findCandidates(request.query, request.homeCountry, request.limit, false, request.seniorityLevels);
    parentPort!.postMessage({ id: request.id, result } satisfies CandidateReply);
  } catch (error) {
    parentPort!.postMessage({ id: request.id, error: error instanceof Error ? error.message : String(error) } satisfies CandidateReply);
  }
});

// Helper threads that read a big candidate list's rows at the same time before the worker's own load (SearchIndexQuery.candidatePrefetch;
// 4 threads: 4.5 s -> 1.8 s cold in a 2026-11-05 measure). PREFETCH_THREADS=0 switches it off. The worker waits for them synchronously
// (Atomics.wait on a shared counter, at most 20 s) and only when they are all ready, so a slow-starting or stuck helper costs nothing.
const PREFETCH_THREADS = Number(process.env.PREFETCH_THREADS ?? 4);
let helpers: { workers: Worker[]; flag: Int32Array; file: string } | null = null;

function startHelpers(file: string): void {
  if (PREFETCH_THREADS <= 0 || helpers?.file === file) return;
  for (const worker of helpers?.workers ?? []) void worker.terminate();
  const signal = new SharedArrayBuffer(8);
  const workers: Worker[] = [];
  for (let i = 0; i < PREFETCH_THREADS; i += 1) {
    const worker = import.meta.url.endsWith('.ts')
      ? new Worker(new URL('./candidateWorkerBoot.mjs', import.meta.url), { workerData: { entry: new URL('./prefetchHelper.ts', import.meta.url).href, file, signal } })
      : new Worker(new URL('./prefetchHelper.js', import.meta.url), { workerData: { file, signal } });
    worker.on('error', () => { /* the load works without it */ });
    worker.unref();
    workers.push(worker);
  }
  helpers = { workers, flag: new Int32Array(signal), file };
}

candidatePrefetch.run = (rids) => {
  if (!helpers || helpers.workers.length === 0) return;
  const { workers, flag } = helpers;
  if (Atomics.load(flag, 1) < workers.length) return;   // still starting
  const before = Atomics.load(flag, 0);
  const size = Math.ceil(rids.length / workers.length);
  workers.forEach((worker, i) => worker.postMessage(rids.slice(i * size, (i + 1) * size)));
  const deadline = Date.now() + 20_000;
  for (let seen = Atomics.load(flag, 0); seen - before < workers.length && Date.now() < deadline; seen = Atomics.load(flag, 0)) {
    Atomics.wait(flag, 0, seen, 1_000);
  }
};
