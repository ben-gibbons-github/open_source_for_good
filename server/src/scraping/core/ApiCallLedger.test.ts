import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { recordApiCall, remainingApiCalls } from './ApiCallLedger.js';

const DAY_MS = 24 * 60 * 60 * 1000;
const LIMITS = { perDay: 3, perWeek: 5, perMonth: 8 };

describe('ApiCallLedger', () => {
  let dir = '';
  beforeEach(() => {
    dir = mkdtempSync(path.join(tmpdir(), 'ledger-'));
    process.env.API_CALL_LEDGER_FILE = path.join(dir, 'ledger.json');
  });
  afterEach(() => {
    delete process.env.API_CALL_LEDGER_FILE;
    if (dir) rmSync(dir, { recursive: true, force: true });
  });

  it('holds the daily, weekly and monthly caps across days', () => {
    const start = Date.UTC(2026, 8, 1, 12);
    expect(remainingApiCalls('adzuna', LIMITS, start)).toBe(3);
    for (let call = 0; call < 3; call += 1) recordApiCall('adzuna', start);
    expect(remainingApiCalls('adzuna', LIMITS, start)).toBe(0);

    // Next day: the daily cap resets, the week has 2 left.
    for (let call = 0; call < 2; call += 1) recordApiCall('adzuna', start + DAY_MS);
    expect(remainingApiCalls('adzuna', LIMITS, start + 2 * DAY_MS)).toBe(0);

    // A week later the first days have left the weekly window; the month has 3 left.
    expect(remainingApiCalls('adzuna', LIMITS, start + 8 * DAY_MS)).toBe(3);
    for (let call = 0; call < 3; call += 1) recordApiCall('adzuna', start + 8 * DAY_MS);
    expect(remainingApiCalls('adzuna', LIMITS, start + 9 * DAY_MS)).toBe(0);
    expect(remainingApiCalls('adzuna', LIMITS, start + 31 * DAY_MS)).toBe(3);
    expect(remainingApiCalls('other', LIMITS, start)).toBe(3);
  });
});
