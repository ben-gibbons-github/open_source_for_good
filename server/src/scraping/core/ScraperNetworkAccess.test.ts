import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

// Every live scraper must reach the network only through scraperFetch() (and the
// helpers built on it: fetchJson, fetchHtml, collectPaginatedHtmlJobs), so the
// shared HTTP cache decides when pages are fetched again. It must also log through
// scrapeLog so lines carry the source. This walks the import graph from
// ScrapeJobMain, so newly added scrapers are covered automatically.
const scrapingDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const entryFile = path.join(scrapingDir, 'core/main/ScrapeJobMain.ts');
const SCRAPER_DIRS = ['aggregators', 'ats', 'biospace', 'builtin', 'charity', 'healthcare', 'impact', 'miscScrapers', 'nonprofit', 'pharmiweb', 'remoteok', 'weworkremotely'];
const SHARED_HELPERS = ['core/BoardScrapeRunner.ts', 'core/CompanySlugDiscovery.ts', 'core/GenericEndpointPortalAPI.ts', 'core/PaginatedHtmlScrapeUtils.ts', 'core/PortalIngestionUtils.ts', 'core/ScrapeCursorStore.ts', 'core/ScrapeDescriptionUtils.ts'];

function resolveImports(file: string): string[] {
  const source = readFileSync(file, 'utf8');
  const specifiers = [...source.matchAll(/(?:import|export)[^'"]*?from\s*['"](\.[^'"]+)['"]|import\(\s*['"](\.[^'"]+)['"]\s*\)/g)]
    .map((match) => match[1] || match[2]);
  return specifiers.flatMap((specifier) => {
    const base = path.resolve(path.dirname(file), specifier);
    const candidate = [base.replace(/\.js$/, '.ts'), `${base}.ts`, path.join(base, 'index.ts')].find((file) => existsSync(file));
    return candidate ? [candidate] : [];
  });
}

function liveScraperFiles(): string[] {
  const seen = new Set<string>();
  const stack = [entryFile];
  while (stack.length > 0) {
    const file = stack.pop()!;
    if (seen.has(file)) continue;
    seen.add(file);
    stack.push(...resolveImports(file));
  }
  return [...seen]
    .map((file) => path.relative(scrapingDir, file))
    .filter((file) => !file.startsWith('..'))
    .filter((file) => SCRAPER_DIRS.some((dir) => file.startsWith(`${dir}/`)) || SHARED_HELPERS.includes(file));
}

function codeWithoutComments(file: string): string {
  return readFileSync(path.join(scrapingDir, file), 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/(^|[^:])\/\/.*$/gm, '$1');
}

describe('scraper network access and logging', () => {
  const files = liveScraperFiles();

  it('finds the live scrapers', () => {
    expect(files.length).toBeGreaterThan(100);
  });

  it('only reaches the network through scraperFetch', () => {
    const offenders = files.filter((file) => {
      const code = codeWithoutComments(file);
      return /(?<![\w.])fetch\(|globalThis\.fetch|from ['"](axios|node:https?|https?|undici|got|node-fetch)['"]/.test(code);
    });
    expect(offenders).toEqual([]);
  });

  it('logs through scrapeLog', () => {
    const offenders = files.filter((file) => /console\.(log|info|warn|error)\(/.test(codeWithoutComments(file)));
    expect(offenders).toEqual([]);
  });
});
