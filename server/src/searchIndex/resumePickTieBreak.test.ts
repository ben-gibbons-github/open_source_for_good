import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { gzipSync } from 'node:zlib';
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest';

// The pick's tie-break (titlePools.resumeTieBreak, 2026-10-17 night; agent/resume-improver-log.md round 7; held, off by
// default): pools a long résumé holds in full tie, and the tie went to the alphabetically first. Writes only temp files.

const dir = mkdtempSync(path.join(tmpdir(), 'resume-tiebreak-test-'));
afterAll(() => rmSync(dir, { recursive: true, force: true }));
// Two pools of 40 terms (deep enough to pick), the same words, so a résumé holding them all holds both in full.
const terms = Array.from({ length: 40 }, (_, k) => [`zq${String.fromCharCode(97 + Math.floor(k / 26))}${String.fromCharCode(97 + (k % 26))}`, 1]);
const poolsFile = path.join(dir, 'pools.json.gz');
writeFileSync(poolsFile, gzipSync(JSON.stringify({ keys: 'exact', pools: { adults: terms, nurse: terms } })));
process.env.RESUME_TITLE_POOLS_FILE = poolsFile;
afterEach(() => { delete process.env.RESUME_PICK_TIEBREAK; });

async function pick(resume: string) {
  vi.resetModules();
  const { SearchIndexStore } = await import('./SearchIndexStore.js');
  const { queryWords } = await import('./searchText.js');
  const { FILLER_TOKENS } = await import('../searching/FillerTokens.js');
  const pools = await import('./titlePools.js');
  const store = new SearchIndexStore(path.join(dir, `index-${Math.random()}.sqlite`));
  const forms = new Set(queryWords(resume, FILLER_TOKENS).flatMap((word) => word.forms));
  return pools.resumeTitleWords(store, forms, 2, pools.resumeTieBreak(resume));
}

const RESUME = `Labour and delivery nurse with nine years on a busy unit; adults and newborns.\n${terms.map(([term]) => term).join(' ')}\nnurse nurse`;

describe('the candidate pick between pools a résumé holds in full', () => {
  it('goes to the headline\'s title word, then the commoner word', async () => {
    process.env.RESUME_PICK_TIEBREAK = 'true';
    expect(await pick(RESUME)).toEqual(['nurse', 'adults']);
    expect(await pick(`Ward clerk.\n${terms.map(([term]) => term).join(' ')}\nnurse nurse adults`)).toEqual(['nurse', 'adults']);
  }, 60_000);
  it('keeps the pools\' order by default (held: agent/resume-improver-log.md round 7)', async () => {
    expect(await pick(RESUME)).toEqual(['adults', 'nurse']);
  }, 60_000);
});
