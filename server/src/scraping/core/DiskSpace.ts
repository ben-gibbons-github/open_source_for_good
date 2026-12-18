import { statfsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Scraping stops (and new scrapes don't start) when the disk holding the jobs DB gets nearly full:
// SQLite fails writes with "disk is full", and a rebuild of the search index needs room for a second
// copy. MIN_FREE_DISK_GB sets the floor (default 10; 0 turns the check off).
const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const CACHE_DIR = path.resolve(moduleDir, '../../../cache');
const CHECK_INTERVAL_MS = 30_000;
const DEFAULT_MIN_FREE_GB = 10;

let checkedAtMs = 0;
let nearlyFull = false;
let warned = false;

function minFreeBytes(): number {
  const gigabytes = Number(process.env.MIN_FREE_DISK_GB ?? DEFAULT_MIN_FREE_GB);
  return Number.isFinite(gigabytes) && gigabytes > 0 ? gigabytes * 1024 ** 3 : 0;
}

/** Free bytes on the disk holding the cache directory, or null when it can't be read. */
export function freeDiskBytes(): number | null {
  try {
    const stats = statfsSync(CACHE_DIR);
    return Number(stats.bavail) * Number(stats.bsize);
  } catch {
    return null;
  }
}

/** Whether free space is under MIN_FREE_DISK_GB (checked at most every 30s). */
export function isDiskNearlyFull(nowMs = Date.now()): boolean {
  const floor = minFreeBytes();
  if (floor === 0) return false;
  if (nowMs - checkedAtMs < CHECK_INTERVAL_MS) return nearlyFull;
  checkedAtMs = nowMs;
  const free = freeDiskBytes();
  nearlyFull = free !== null && free < floor;
  if (nearlyFull && !warned) {
    warned = true;
    console.warn(`[DiskSpace] Only ${((free ?? 0) / 1024 ** 3).toFixed(1)} GB free (floor ${(floor / 1024 ** 3).toFixed(0)} GB, MIN_FREE_DISK_GB): scraping stops until space is freed.`);
  } else if (!nearlyFull) {
    warned = false;
  }
  return nearlyFull;
}

/** For tests: forget the last check. */
export function resetDiskSpaceCheck(): void {
  checkedAtMs = 0;
  nearlyFull = false;
  warned = false;
}
