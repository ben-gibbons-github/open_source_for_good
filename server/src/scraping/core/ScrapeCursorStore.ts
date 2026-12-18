import path from 'node:path';
import { readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { scrapeLog } from './ScrapeLog.js';

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const CURSOR_FILE = path.resolve(moduleDir, '../../../cache/scrapeCursors.json');

type CursorMap = Record<string, number>;

async function readCursors(): Promise<CursorMap> {
  try {
    const parsed = JSON.parse(await readFile(CURSOR_FILE, 'utf8')) as unknown;
    return parsed && typeof parsed === 'object' ? parsed as CursorMap : {};
  } catch {
    return {};
  }
}

/**
 * Budgeted scrapers (keyword x location grids far bigger than one run can
 * cover) store where they stopped, so successive runs rotate through the
 * whole grid instead of re-reading the first slice every time.
 */
export async function readScrapeCursor(name: string): Promise<number> {
  const value = Number((await readCursors())[name]);
  return Number.isFinite(value) && value >= 0 ? Math.floor(value) : 0;
}

// Scrapers in different lanes can save at the same time; serialize the read-modify-write.
let pendingWrite: Promise<void> = Promise.resolve();

export function writeScrapeCursor(name: string, value: number): Promise<void> {
  pendingWrite = pendingWrite.then(async () => {
    const cursors = await readCursors();
    cursors[name] = Math.max(0, Math.floor(value));
    try {
      await writeFile(CURSOR_FILE, `${JSON.stringify(cursors, null, 2)}\n`, 'utf8');
    } catch (error) {
      scrapeLog.warn(`[ScrapeCursorStore] Could not save cursor ${name}: ${String(error)}`);
    }
  });
  return pendingWrite;
}

/** Items starting at `start` (wrapping around), at most `count` of them. */
export function takeRotatingSlice<T>(items: T[], start: number, count: number): T[] {
  if (items.length === 0 || count <= 0) return [];
  const offset = ((start % items.length) + items.length) % items.length;
  const slice: T[] = [];
  for (let index = 0; index < Math.min(count, items.length); index += 1) {
    slice.push(items[(offset + index) % items.length]);
  }
  return slice;
}
