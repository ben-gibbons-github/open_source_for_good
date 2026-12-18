import 'dotenv/config';

import { getCacheDb } from '../../database/connection.js';
import { isMetaTagsEnabled, reenrichScrapedJob, stripJobEnrichment } from './JobEnrichment.js';
import type { ScrapedJob } from './ScrapedJob.js';

/**
 * Adds or removes meta tags on the jobs already in the jobs DB. New scrapes add them as
 * they save; this catches up the rest. Run it with the server stopped.
 *
 *   npm run job-enrichment -- backfill              seniority from titles, experience from descriptions, ...
 *   npm run job-enrichment -- strip                 remove what enrichment added (meta tags)
 *  *   ... --dry-run                                   count what would change, write nothing
 */
const CHUNK = 2_000;

/** JSON with keys sorted, to tell a real change from fields written back in another order. */
function canonical(value: unknown): string {
  return JSON.stringify(value, (_key, item: unknown) => (item && typeof item === 'object' && !Array.isArray(item)
    ? Object.fromEntries(Object.entries(item as Record<string, unknown>).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)))
    : item));
}

interface Options {
  mode: 'backfill' | 'strip';
  meta: boolean;
  dryRun: boolean;
}

function parseArgs(argv: string[]): Options {
  const mode = argv[0];
  if (mode !== 'backfill' && mode !== 'strip') {
    throw new Error('Usage: npm run job-enrichment -- backfill|strip [--dry-run]');
  }
  return { mode, meta: true, dryRun: argv.includes('--dry-run') };
}

function main(): void {
  const options = parseArgs(process.argv.slice(2));
  if (options.mode === 'backfill') {
    // Backfill follows the same switch as saving.
    if (!isMetaTagsEnabled()) {
      console.log('Nothing to backfill: JOB_META_TAGS_ENABLED is off.');
      return;
    }
  }
  const db = getCacheDb();
  const select = db.prepare('SELECT rowid AS id, payload_json FROM scraped_jobs WHERE rowid > ? ORDER BY rowid LIMIT ?');
  const update = db.prepare('UPDATE scraped_jobs SET payload_json = ? WHERE rowid = ?');
  const total = Number((db.prepare('SELECT count(*) AS n FROM scraped_jobs').get() as { n: number }).n);
  const started = Date.now();
  let lastId = 0;
  let seen = 0;
  let changed = 0;
  let withMeta = 0;
  for (;;) {
    const rows = select.all(lastId, CHUNK) as Array<{ id: number; payload_json: string }>;
    if (rows.length === 0) break;
    const updates: Array<[string, number]> = [];
    for (const row of rows) {
      lastId = row.id;
      seen += 1;
      let job: ScrapedJob;
      let before: string;
      try {
        job = JSON.parse(row.payload_json) as ScrapedJob;
        before = canonical(job);
      } catch {
        continue;
      }
      if (options.mode === 'backfill') {
        // Worked-out pay and tags are recomputed, so a backfill also applies improved rules.
        reenrichScrapedJob(job, { meta: options.meta });
      } else {
        stripJobEnrichment(job, { meta: options.meta });
      }
      if (job.meta?.length) withMeta += 1;
      if (canonical(job) !== before) updates.push([JSON.stringify(job), row.id]);
    }
    if (updates.length > 0 && !options.dryRun) {
      db.exec('BEGIN IMMEDIATE;');
      try {
        for (const [payload, id] of updates) update.run(payload, id);
        db.exec('COMMIT;');
      } catch (error) {
        db.exec('ROLLBACK;');
        throw error;
      }
    }
    changed += updates.length;
    if (seen % 100_000 < CHUNK) {
      console.log(`[JobEnrichment] ${seen.toLocaleString()}/${total.toLocaleString()} jobs, ${changed.toLocaleString()} ${options.dryRun ? 'would change' : 'changed'} (${Math.round((Date.now() - started) / 1000)}s)`);
    }
  }
  console.log(`[JobEnrichment] ${options.mode}${options.dryRun ? ' (dry run)' : ''} done: ${seen.toLocaleString()} jobs, ${changed.toLocaleString()} ${options.dryRun ? 'would change' : 'changed'}; `
    + `${withMeta.toLocaleString()} with meta tags (${Math.round((Date.now() - started) / 1000)}s).`);
}

main();
