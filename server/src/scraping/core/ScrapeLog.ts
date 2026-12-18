import { getCurrentScraperSource } from './ScrapeDebugTelemetry.js';

/**
 * Shared logger for scraper code. Every line is prefixed with the component
 * that is running (from the scrape context), so logs from parallel lanes stay
 * attributable and look the same across sources:
 *
 *   [Scrape:Greenhouse] failed board acme: ...
 *
 * A leading "[SomethingAPI]" tag in the message is dropped in favour of that
 * prefix. LOG_SCRAPER_LEVEL = info (default) | warn | error | none.
 */
type ScrapeLogLevel = 'info' | 'warn' | 'error';
const LEVEL_RANK: Record<ScrapeLogLevel | 'none', number> = { info: 0, warn: 1, error: 2, none: 3 };
const LEADING_TAG = /^\[[^\]\n]{1,60}\]\s*/;

function getMinimumLevel(): number {
  const configured = String(process.env.LOG_SCRAPER_LEVEL ?? '').trim().toLowerCase() as ScrapeLogLevel | 'none';
  return LEVEL_RANK[configured] ?? LEVEL_RANK.info;
}

function withSourcePrefix(args: unknown[]): unknown[] {
  const [first, ...rest] = args;
  const message = typeof first === 'string' ? first.replace(LEADING_TAG, '') : first;
  return [`[Scrape:${getCurrentScraperSource()}]`, message, ...rest];
}

function write(level: ScrapeLogLevel, args: unknown[]): void {
  if (LEVEL_RANK[level] < getMinimumLevel()) {
    return;
  }
  const line = withSourcePrefix(args);
  if (level === 'error') console.error(...line);
  else if (level === 'warn') console.warn(...line);
  else console.log(...line);
}

export const scrapeLog = {
  info: (...args: unknown[]): void => write('info', args),
  warn: (...args: unknown[]): void => write('warn', args),
  error: (...args: unknown[]): void => write('error', args),
};
