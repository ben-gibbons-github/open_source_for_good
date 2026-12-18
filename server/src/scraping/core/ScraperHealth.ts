import path from 'node:path';
import { readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

import type { ComponentLoadStatus } from './ScrapeJobCacheNeedUpdating.js';

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const HEALTH_FILE = path.resolve(moduleDir, '../../../cache/scraperHealth.json');

export type ComponentHealthStatus = ComponentLoadStatus | 'error';

export interface ComponentHealthEntry {
  component: string;
  status: ComponentHealthStatus;
  detail?: string;
  jobs: number;
  newJobs: number;
  durationMs: number;
}

interface PersistedComponentHealth {
  status: ComponentHealthStatus;
  detail?: string;
  jobs: number;
  newJobs: number;
  durationMs: number;
  lastCheckedAt: string;
  lastSuccessAt?: string;
  consecutiveFailures: number;
}

interface PersistedHealthReport {
  generatedAt: string;
  components: Record<string, PersistedComponentHealth>;
}

const FAILURE_STATUSES = new Set<ComponentHealthStatus>(['scrape-empty-used-stale-cache', 'scrape-empty-no-cache', 'error']);
const SUCCESS_STATUSES = new Set<ComponentHealthStatus>(['scraped', 'scraped-partial']);

async function readPreviousReport(): Promise<PersistedHealthReport | null> {
  try {
    return JSON.parse(await readFile(HEALTH_FILE, 'utf8')) as PersistedHealthReport;
  } catch {
    return null;
  }
}

/**
 * A source that returns nothing falls back to its old cache, which used to
 * hide broken scrapers for months. This records every source's outcome in
 * cache/scraperHealth.json and logs the ones that need attention.
 */
export async function reportScraperHealth(entries: ComponentHealthEntry[]): Promise<void> {
  const previous = await readPreviousReport();
  const nowIso = new Date().toISOString();
  const components: Record<string, PersistedComponentHealth> = { ...(previous?.components ?? {}) };

  for (const entry of entries) {
    const prior = previous?.components?.[entry.component];
    const failed = FAILURE_STATUSES.has(entry.status);
    const succeeded = SUCCESS_STATUSES.has(entry.status);
    components[entry.component] = {
      status: entry.status,
      detail: entry.detail,
      jobs: entry.jobs,
      newJobs: entry.newJobs,
      durationMs: entry.durationMs,
      lastCheckedAt: nowIso,
      lastSuccessAt: succeeded ? nowIso : prior?.lastSuccessAt,
      consecutiveFailures: failed ? (prior?.consecutiveFailures ?? 0) + 1 : succeeded ? 0 : prior?.consecutiveFailures ?? 0,
    };
  }

  const failing = entries.filter((entry) => FAILURE_STATUSES.has(entry.status));
  const partial = entries.filter((entry) => entry.status === 'scraped-partial');
  if (failing.length > 0) {
    console.error(`[ScraperHealth] ${failing.length} source(s) returned no jobs this run (serving stale cache or nothing):`);
    for (const entry of failing) {
      const record = components[entry.component];
      console.error(
        `[ScraperHealth]   ${entry.component}: ${entry.status}${entry.detail ? ` (${entry.detail})` : ''}` +
        ` failures-in-a-row=${record.consecutiveFailures} last-success=${record.lastSuccessAt ?? 'never'} cached-jobs=${entry.jobs}`,
      );
    }
  }
  const disabled = entries.filter((entry) => entry.status === 'scraping-disabled' && entry.detail);
  if (disabled.length > 0) {
    console.warn(`[ScraperHealth] ${disabled.length} source(s) disabled (serving cached jobs until they age out): ${disabled.map((entry) => `${entry.component} (${entry.detail})`).join('; ')}`);
  }
  for (const entry of partial) {
    console.warn(`[ScraperHealth] ${entry.component}: partial scrape (${entry.detail ?? 'unknown reason'}); will resume next run.`);
  }

  try {
    await writeFile(HEALTH_FILE, `${JSON.stringify({ generatedAt: nowIso, components }, null, 2)}\n`, 'utf8');
  } catch (error) {
    console.warn(`[ScraperHealth] Could not write ${HEALTH_FILE}: ${String(error)}`);
  }
}
