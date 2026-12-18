import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseCsvEnv } from './PortalIngestionUtils.js';
import { scrapeLog } from './ScrapeLog.js';

const DEFAULT_MAX_DISCOVERY_SLUGS = 20_000;
const moduleDir = path.dirname(fileURLToPath(import.meta.url));
// Resolve against this module, not process.cwd(): the server runs from server/
// (npm --prefix, Docker WORKDIR) while the harvest scripts run from the repo root.
const DEFAULT_DISCOVERY_FILE = path.resolve(moduleDir, '../../../cache/discovered-company-slugs.txt');

function normalizeSlug(value: string): string | null {
  // `slug|name` lines name the employer; the slug is the part before the bar.
  const candidate = value.split('|', 1)[0]
    .trim()
    .toLowerCase()
    .replace(/^https?:\/\//, '')
    .replace(/^www\./, '')
    .split(/[/?#]/, 1)[0]
    .replace(/\.[a-z]{2,}(?:\.[a-z]{2,})?$/, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/(^-|-$)/g, '');

  return /^[a-z0-9][a-z0-9-]{1,99}$/.test(candidate) ? candidate : null;
}

// Platforms whose board names must be used exactly as written: Lever's are case-sensitive
// (jobs.lever.co/The-Battery-Network works, the-battery-network is a 404), and Ashby's keep their dots
// (jobs.ashbyhq.com/far.ai). normalizeSlug would lowercase them and cut ".ai" off. Teamtailor's North America boards are
// `slug.na` ({slug}.na.teamtailor.com): normalized, ".na" went too and the scraper read another board, or none.
const EXACT_SLUG_PLATFORMS = new Set(['lever', 'ashby', 'teamtailor']);

/** A board name as written (the part before a naming bar), or null when it isn't one. `eu:` marks a Lever EU board. */
function exactSlug(value: string): string | null {
  const candidate = value.split('|', 1)[0].trim();
  return /^(?:eu:)?[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/.test(candidate) ? candidate : null;
}

function getGenericDiscoveryFilePath(): string {
  const configured = String(process.env.ATS_DISCOVERY_SLUG_FILE || '').trim();
  if (!configured) {
    return DEFAULT_DISCOVERY_FILE;
  }
  if (path.isAbsolute(configured) || existsSync(path.resolve(configured))) {
    return path.resolve(configured);
  }
  // Repo-root-relative values (as used by the scripts) still work from server/.
  return path.resolve(moduleDir, '../../../..', configured);
}

// Each platform's validated boards (server/data/ats-discovery/<platform>.txt), kept in git with the code:
// they're the result of discovery work, not a cache. ATS_DISCOVERY_DIR points elsewhere.
const DEFAULT_PLATFORM_DISCOVERY_DIR = path.resolve(moduleDir, '../../../data/ats-discovery');

function getPlatformDiscoveryFilePath(platform: string): string {
  const configured = String(process.env.ATS_DISCOVERY_DIR || '').trim();
  const dir = configured ? path.resolve(configured) : DEFAULT_PLATFORM_DISCOVERY_DIR;
  return path.join(dir, `${platform.toLowerCase()}.txt`);
}

function readLines(filePath: string): string[] {
  if (!existsSync(filePath)) return [];
  try {
    return readFileSync(filePath, 'utf8').split(/\r?\n/);
  } catch (error) {
    scrapeLog.warn(`[CompanySlugDiscovery] Could not read ${filePath}:`, String(error));
    return [];
  }
}

function readDiscoveryFile(platform?: string): string[] {
  const platformFilePath = platform ? getPlatformDiscoveryFilePath(platform) : '';
  return platformFilePath && existsSync(platformFilePath)
    ? readLines(platformFilePath)
    : readLines(getGenericDiscoveryFilePath());
}

/**
 * Raw, non-empty lines from a platform's discovery file, for platforms whose
 * entries carry more than a slug (e.g. Workday's `tenant|wdN|site|name`).
 */
export function readPlatformDiscoveryLines(platform: string): string[] {
  return readLines(getPlatformDiscoveryFilePath(platform))
    .map((line) => line.trim())
    .filter((line) => line.length > 0 && !line.startsWith('#'));
}

/**
 * The employer names a platform's discovery file gives (`slug|Name` lines), by slug as
 * getDiscoveredCompanySlugs returns it. For platforms whose API leaves the employer unnamed
 * (Ashby) or sometimes unnamed (Greenhouse): a name made from the slug ("Zerohomes") sent the
 * employer AI to the wrong company.
 */
export function getDiscoveredBoardNames(platform: string): Map<string, string> {
  const exact = EXACT_SLUG_PLATFORMS.has(platform.toLowerCase());
  const names = new Map<string, string>();
  for (const line of readPlatformDiscoveryLines(platform)) {
    const bar = line.indexOf('|');
    if (bar < 0) continue;
    const slug = exact ? exactSlug(line) : normalizeSlug(line);
    const name = line.slice(bar + 1).trim();
    if (slug && name) names.set(slug, name);
  }
  return names;
}

/** Returns bounded, normalized candidates harvested from public company lists. */
export function getDiscoveredCompanySlugs(platform?: string): string[] {
  const exact = Boolean(platform && EXACT_SLUG_PLATFORMS.has(platform.toLowerCase()));
  // Domains are always guessed into slugs; slugs from the list and the env stay exact where the platform needs it.
  const values: Array<[string, boolean]> = [
    ...parseCsvEnv(process.env.ATS_DISCOVERY_SLUGS).map((value): [string, boolean] => [value, exact]),
    ...parseCsvEnv(process.env.ATS_DISCOVERY_DOMAINS).map((value): [string, boolean] => [value, false]),
    ...readDiscoveryFile(platform).map((value): [string, boolean] => [value, exact]),
  ];
  const maxSlugs = Math.max(0, Number(process.env.ATS_DISCOVERY_MAX_SLUGS || DEFAULT_MAX_DISCOVERY_SLUGS));
  const deduped = new Set<string>();

  for (const [value, keepExact] of values) {
    const slug = keepExact ? exactSlug(value) : normalizeSlug(value);
    if (slug) {
      deduped.add(slug);
    }
    if (deduped.size >= maxSlugs) {
      break;
    }
  }

  if (platform && deduped.size === 0) {
    scrapeLog.warn(`[CompanySlugDiscovery] No discovered slugs for ${platform} (looked in ${getPlatformDiscoveryFilePath(platform)}).`);
  }

  return Array.from(deduped);
}
