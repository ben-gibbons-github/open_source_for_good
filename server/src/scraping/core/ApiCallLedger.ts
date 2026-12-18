import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { CACHE_DB_FILE } from '../../database/connection.js';

// Calls made to APIs whose terms cap them per day, week and month (Adzuna), counted per UTC day in
// cache/api-call-ledger.json so the caps hold across runs and restarts. Weeks and months are rolling
// (the last 7 and 30 days), which never allows more than a calendar window would.

const DAY_MS = 24 * 60 * 60 * 1000;
const KEEP_DAYS = 40;

export interface ApiCallLimits {
  perDay: number;
  perWeek: number;
  perMonth: number;
}

type Ledger = Record<string, Record<string, number>>;

function ledgerFile(): string {
  if (process.env.API_CALL_LEDGER_FILE) return process.env.API_CALL_LEDGER_FILE;
  // Tests never count against the real ledger.
  if (process.env.VITEST) return path.join(tmpdir(), `api-call-ledger-${process.pid}.json`);
  return path.join(path.dirname(CACHE_DB_FILE), 'api-call-ledger.json');
}

function readLedger(): Ledger {
  try {
    return JSON.parse(readFileSync(ledgerFile(), 'utf8')) as Ledger;
  } catch {
    return {};
  }
}

function dayStartMs(ms: number): number {
  return Math.floor(ms / DAY_MS) * DAY_MS;
}

function callsSince(days: Record<string, number>, sinceMs: number): number {
  return Object.entries(days).reduce((sum, [day, calls]) => (Date.parse(day) >= sinceMs ? sum + calls : sum), 0);
}

/** How many more calls the limits allow now. */
export function remainingApiCalls(api: string, limits: ApiCallLimits, nowMs = Date.now()): number {
  const days = readLedger()[api] ?? {};
  const today = dayStartMs(nowMs);
  return Math.max(0, Math.min(
    limits.perDay - callsSince(days, today),
    limits.perWeek - callsSince(days, today - 6 * DAY_MS),
    limits.perMonth - callsSince(days, today - 29 * DAY_MS),
  ));
}

export function recordApiCall(api: string, nowMs = Date.now()): void {
  const ledger = readLedger();
  const days = ledger[api] ?? {};
  const day = new Date(dayStartMs(nowMs)).toISOString().slice(0, 10);
  days[day] = (days[day] ?? 0) + 1;
  for (const key of Object.keys(days)) {
    if (Date.parse(key) < dayStartMs(nowMs) - KEEP_DAYS * DAY_MS) delete days[key];
  }
  ledger[api] = days;
  mkdirSync(path.dirname(ledgerFile()), { recursive: true });
  writeFileSync(ledgerFile(), JSON.stringify(ledger));
}
