import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { getDisabledReason } from './main/scrapeComponentConfig.js';
import { BLOCKED_SOURCES, EMPLOYER_BLOCKS, EMPLOYER_SITE_SOURCES, LICENSED_SOURCES } from './SourceCompliance.js';

// Guards for ScrapingPolicy.md: blocked sources stay off and say so at the top of their files, and no
// scraper dresses up as a browser.

const SCRAPING_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const SRC_DIR = path.resolve(SCRAPING_DIR, '..');
const MAIN = readFileSync(path.join(SCRAPING_DIR, 'core/main/ScrapeJobMain.ts'), 'utf8');

function registeredComponents(): Map<string, string> {
  const importPaths = new Map([...MAIN.matchAll(/import (\w+) from '\.\.\/\.\.\/([\w/]+)\.js';/g)].map((match) => [match[1], match[2]]));
  const components = new Map<string, string>();
  for (const [, name, scraper] of MAIN.matchAll(/name: '([^']+)',\s*\n\s*scrapeJobs: \(\) => new (\w+)\(/g)) {
    components.set(name, path.join(SCRAPING_DIR, `${importPaths.get(scraper)}.ts`));
  }
  return components;
}

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) return sourceFiles(full);
    return full.endsWith('.ts') && !full.endsWith('.test.ts') ? [full] : [];
  });
}

describe('source compliance', () => {
  const components = registeredComponents();

  it('keeps every blocked source switched off, with a DISABLED note atop its scraper', () => {
    expect(components.size).toBeGreaterThan(100);
    for (const name of Object.keys(BLOCKED_SOURCES)) {
      expect(components.has(name), `${name} is not a registered component`).toBe(true);
      expect(getDisabledReason(name)).toMatch(/^blocked/);
      expect(readFileSync(components.get(name)!, 'utf8').startsWith('// DISABLED'), `${name}'s scraper file lacks its DISABLED note`).toBe(true);
    }
  });

  it("reads every employer career-site platform's pages for employers' terms, and names only real sources", () => {
    const atsDir = path.join(SCRAPING_DIR, 'ats');
    for (const [name, file] of components) {
      if (path.dirname(file) !== atsDir || BLOCKED_SOURCES[name]) continue;
      expect(EMPLOYER_SITE_SOURCES.has(name), `${name} (scraping/ats) is missing from EMPLOYER_SITE_SOURCES`).toBe(true);
    }
    for (const name of [...EMPLOYER_SITE_SOURCES, ...LICENSED_SOURCES]) {
      expect(components.has(name), `${name} is not a registered component`).toBe(true);
    }
    for (const block of EMPLOYER_BLOCKS) {
      expect(components.has(block.component), `${block.employer}: ${block.component} is not a registered component`).toBe(true);
      for (const host of block.hosts) expect(host, `${block.employer}: hosts are bare lowercase hostnames`).toMatch(/^[a-z0-9.-]+$/);
      expect(block.evidence).toMatch(/^https?:\/\//);
    }
  });

  it('never sends a browser User-Agent, and leaves the User-Agent to scraperFetch', () => {
    for (const file of sourceFiles(SRC_DIR)) {
      const text = readFileSync(file, 'utf8');
      expect(/Mozilla\/\d|Chrome\/\d|AppleWebKit\/\d/.test(text), `${path.relative(SRC_DIR, file)} has a browser User-Agent`).toBe(false);
    }
    const allowed = new Set(['scraping/aggregators/USAJobsAPI.ts']);
    for (const file of sourceFiles(SCRAPING_DIR)) {
      const relative = path.relative(SRC_DIR, file);
      // The folder's top level holds retired copies that nothing imports.
      if (relative.includes('/httpCache/') || allowed.has(relative) || path.dirname(relative) === 'scraping') continue;
      expect(readFileSync(file, 'utf8').includes("'User-Agent'"), `${relative} sets its own User-Agent`).toBe(false);
    }
  });
});
