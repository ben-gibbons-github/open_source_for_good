// Starts candidateWorker.ts inside a worker thread when the server runs from source under tsx: the worker thread does not get
// tsx's TypeScript loader by itself ("./SearchIndexQuery.js" would not resolve), so register it here, then load the worker.
// (A compiled build runs candidateWorker.js directly and never uses this file.)
import { workerData } from 'node:worker_threads';
import { register } from 'tsx/esm/api';

register();
await import(workerData.entry);
