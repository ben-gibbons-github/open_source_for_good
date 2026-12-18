import { closeSync, existsSync, mkdtempSync, openSync, rmSync, truncateSync, writeSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { afterEach, describe, expect, it } from 'vitest';
import { checkAtOpen, checkFailedMarker, fullCheck, openCheckMode, quickCheck, runBackgroundFullCheck } from './ScrapedJobsDbCheck.js';

const dirs: string[] = [];
afterEach(() => {
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true });
});

const ROWS = 20_000;

/** A jobs database laid out like the live one (the component index built after the rows, so its pages sit together). */
function jobsDb(): { file: string; indexRoot: number; pages: number; pageSize: number } {
  const dir = mkdtempSync(path.join(tmpdir(), 'jobs-db-check-'));
  dirs.push(dir);
  const file = path.join(dir, 'scraped_jobs.sqlite');
  const db = new DatabaseSync(file);
  db.exec(`CREATE TABLE scraped_jobs (component_name TEXT NOT NULL, job_key TEXT NOT NULL, payload_json TEXT NOT NULL,
    updated_at_ms INTEGER NOT NULL, PRIMARY KEY(component_name, job_key))`);
  const insert = db.prepare('INSERT INTO scraped_jobs VALUES (?, ?, ?, ?)');
  db.exec('BEGIN');
  for (let i = 0; i < ROWS; i += 1) insert.run(`Component${i % 40}`, `url:https://example.com/jobs/${i}`, '{"name":"Job"}', i);
  db.exec('COMMIT');
  db.exec('CREATE INDEX idx_scraped_jobs_component ON scraped_jobs(component_name)');
  const indexRoot = Number((db.prepare("SELECT rootpage FROM sqlite_master WHERE name = 'idx_scraped_jobs_component'").get() as { rootpage: number }).rootpage);
  const pages = Number((db.prepare('PRAGMA page_count').get() as { page_count: number }).page_count);
  const pageSize = Number((db.prepare('PRAGMA page_size').get() as { page_size: number }).page_size);
  db.close();
  return { file, indexRoot, pages, pageSize };
}

function overwritePage(file: string, page: number, pageSize: number): void {
  const fd = openSync(file, 'r+');
  writeSync(fd, Buffer.alloc(pageSize, 0xa5), 0, pageSize, (page - 1) * pageSize);
  closeSync(fd);
}

function throwsMalformed(work: () => void): boolean {
  try {
    work();
    return false;
  } catch (error) {
    return /malformed|disk image/i.test(String((error as Error).message));
  }
}

describe('jobs database check at open (2026-10-17)', () => {
  it('passes a sound file with the quick probe and leaves the count to the background', async () => {
    const { file } = jobsDb();
    const db = new DatabaseSync(file);
    expect(checkAtOpen(db, file, 'quick+background')).toEqual({ backgroundCheck: true });
    expect(checkAtOpen(db, file, 'quick')).toEqual({ backgroundCheck: false });
    expect(checkAtOpen(db, file, 'full')).toEqual({ backgroundCheck: false });
    db.close();
    expect(await runBackgroundFullCheck(file)).toMatchObject({ ok: true, malformed: false, count: ROWS });
    expect(existsSync(checkFailedMarker(file))).toBe(false);
  });

  it('reads the env switch', () => {
    expect(openCheckMode({})).toBe('quick+background');
    expect(openCheckMode({ SCRAPED_JOBS_OPEN_CHECK: 'full' })).toBe('full');
    expect(openCheckMode({ SCRAPED_JOBS_OPEN_CHECK: 'quick' })).toBe('quick');
  });

  it('fails at open, as the count did, when the index the count reads has a broken root', () => {
    const { file, indexRoot, pageSize } = jobsDb();
    overwritePage(file, indexRoot, pageSize);
    const db = new DatabaseSync(file);
    expect(throwsMalformed(() => fullCheck(db))).toBe(true);
    expect(throwsMalformed(() => quickCheck(db, file))).toBe(true);
    expect(throwsMalformed(() => checkAtOpen(db, file, 'quick+background'))).toBe(true);
    db.close();
  });

  it('fails at open, as the count did, when the file was cut short', () => {
    const { file, pages, pageSize } = jobsDb();
    truncateSync(file, Math.floor(pages / 2) * pageSize);
    const db = new DatabaseSync(file);
    expect(throwsMalformed(() => quickCheck(db, file))).toBe(true);
    // The probe only escalates: the count decides, as before.
    expect(throwsMalformed(() => fullCheck(db))).toBe(throwsMalformed(() => checkAtOpen(db, file, 'quick+background')));
    db.close();
  });

  it('catches a broken page inside the index in the background, and the next open runs the count first', async () => {
    const { file, indexRoot, pages, pageSize } = jobsDb();
    const middle = indexRoot + Math.floor((pages - indexRoot) / 2);
    overwritePage(file, middle, pageSize);
    const db = new DatabaseSync(file);
    expect(throwsMalformed(() => fullCheck(db))).toBe(true);
    // The edges are sound: the open goes on, and the background count finds it.
    expect(checkAtOpen(db, file, 'quick+background')).toEqual({ backgroundCheck: true });
    expect(await runBackgroundFullCheck(file)).toMatchObject({ ok: false, malformed: true });
    expect(existsSync(checkFailedMarker(file))).toBe(true);
    // The next open: the count, which fails (the caller quarantines).
    expect(throwsMalformed(() => checkAtOpen(db, file, 'quick+background'))).toBe(true);
    db.close();
  });

  it('drops a marker the full count at open no longer agrees with', () => {
    const { file } = jobsDb();
    const fd = openSync(checkFailedMarker(file), 'w');
    closeSync(fd);
    const db = new DatabaseSync(file);
    expect(checkAtOpen(db, file, 'quick+background')).toEqual({ backgroundCheck: false });
    expect(existsSync(checkFailedMarker(file))).toBe(false);
    db.close();
  });
});
