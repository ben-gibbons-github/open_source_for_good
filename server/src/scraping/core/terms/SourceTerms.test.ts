import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { BLOCKED_SOURCES, PAUSED_SOURCES } from '../SourceCompliance.js';
import { DISCOVERY_TERMS, PLANNED_TERMS, SOURCE_TERMS, TERMS_DOCUMENTS } from './SourceTerms.js';
import { readManifest, readSnapshot, termsSha256 } from './TermsDocuments.js';

// Every source has its terms on record, and every terms document has a snapshot to compare against.
// (`npm run terms:check` compares the snapshots with the live documents.)

const MAIN = readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../main/ScrapeJobMain.ts'), 'utf8');
const COMPONENTS = [...MAIN.matchAll(/name: '([^']+)',\s*\n\s*scrapeJobs: /g)].map((match) => match[1]);

describe('source terms', () => {
  it('covers every source we use, and every blocked source whose rule is written down', () => {
    expect(COMPONENTS.length).toBeGreaterThan(100);
    for (const name of COMPONENTS) {
      // Blocked sources with no written rule to point to (job boards without permission, robots.txt).
      if (BLOCKED_SOURCES[name] && !BLOCKED_SOURCES[name].evidence) continue;
      expect(SOURCE_TERMS[name], `${name} has no terms review in SourceTerms.ts`).toBeDefined();
    }
    for (const name of Object.keys(SOURCE_TERMS)) expect(COMPONENTS, `${name} is not a registered source`).toContain(name);
  });

  it('agrees with SourceCompliance on what is blocked or paused', () => {
    for (const [name, review] of Object.entries(SOURCE_TERMS)) {
      if (BLOCKED_SOURCES[name]) expect(review.finding, name).toMatch(/^Blocked/);
      else if (PAUSED_SOURCES[name]) expect(review.finding, name).toMatch(/^Paused/);
      else {
        expect(review.finding, name).not.toMatch(/^(Blocked|Paused)/);
        expect(review.documents.length > 0 || review.noTermsFound, `${name} cites no terms`).toBeTruthy();
      }
    }
  });

  it('cites only listed documents, and lists only cited ones', () => {
    const cited = new Set([...Object.values(SOURCE_TERMS), ...Object.values(DISCOVERY_TERMS), ...Object.values(PLANNED_TERMS)].flatMap((review) => review.documents));
    for (const id of cited) expect(TERMS_DOCUMENTS[id], `unknown document ${id}`).toBeDefined();
    for (const id of Object.keys(TERMS_DOCUMENTS)) expect(cited.has(id), `${id} is cited by no source`).toBe(true);
  });

  it('has an intact snapshot of every document that can be checked automatically', () => {
    const manifest = readManifest();
    for (const [id, document] of Object.entries(TERMS_DOCUMENTS)) {
      if (document.manualReason) continue;
      const snapshot = readSnapshot(id);
      expect(snapshot, `no snapshot for ${id}: run npm run terms:update -- ${id}`).not.toBeNull();
      expect(manifest[id]?.url, `${id} snapshot is of another URL`).toBe(document.url);
      expect(termsSha256(snapshot!), `${id} snapshot was edited by hand`).toBe(manifest[id].sha256);
    }
  });
});
