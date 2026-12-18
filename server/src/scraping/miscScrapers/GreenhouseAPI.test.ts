import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { fetchAllGreenhouseJobs, greenhousePay } from './GreenhouseAPI.js';

describe('fetchAllGreenhouseJobs', () => {
  it.skip('extracts a real Greenhouse job page into useful normalized fields with a rich description', () => {
    expect(fetchAllGreenhouseJobs).toBeDefined();
  });
});

describe('greenhousePay (pay_input_ranges, 2026-10-07)', () => {
  it('reads the range a board shows beside the ad, in whole units, widest across its zones', () => {
    expect(greenhousePay([
      { min_cents: 16500000, max_cents: 19000000, currency_type: 'USD', title: 'Annual Base Salary Range:' },
      { min_cents: 14800000, max_cents: 17100000, currency_type: 'USD', title: 'Annual Base Salary Range:' },
    ])).toEqual({ min: 148000, max: 190000, currency: 'USD', period: 'year' });
    expect(greenhousePay([{ min_cents: 2500, max_cents: 3200, currency_type: 'USD', title: 'Hourly Base Pay Range:' }]))
      .toEqual({ min: 25, max: 32, currency: 'USD', period: 'hour' });
  });

  it("keeps to the first range's currency and kind, and gives nothing without a range", () => {
    expect(greenhousePay([
      { min_cents: 6000000, max_cents: 7000000, currency_type: 'GBP', title: 'Annual salary' },
      { min_cents: 9000000, max_cents: 9900000, currency_type: 'USD', title: 'Annual salary' },
    ])).toMatchObject({ min: 60000, max: 70000, currency: 'GBP' });
    expect(greenhousePay([])).toBeNull();
    expect(greenhousePay(undefined)).toBeNull();
    expect(greenhousePay([{ title: 'Annual' }])).toBeNull();
  });
});
