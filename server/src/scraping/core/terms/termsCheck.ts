import { TERMS_DOCUMENTS } from './SourceTerms.js';
import { changedLines, fetchTermsDocument, readManifest, readSnapshot, termsSha256, writeSnapshot } from './TermsDocuments.js';

// Downloads the terms documents again and compares them with their snapshots (server/terms/).
//   npm run terms:check                 report documents whose text changed (exit 1 if any)
//   npm run terms:update [-- <ids>]      save new snapshots, after reading what changed

export type TermsCheckStatus = 'unchanged' | 'changed' | 'new' | 'failed' | 'unavailable' | 'manual';

// Passing trouble (the archive's lookup, rate limits, server errors, an unreachable robots.txt) is
// reported but doesn't fail the check; a page that's gone or refuses us does.
const PASSING_TROUBLE = /no archived copy|Rate limited \(429\)|robots\.txt unreachable|\b5\d\d\b|timed? ?out|aborted|fetch failed|ECONNRESET|ENOTFOUND|EAI_AGAIN/i;

function failureStatus(error: unknown): TermsCheckStatus {
  return PASSING_TROUBLE.test(String((error as Error)?.message ?? error)) ? 'unavailable' : 'failed';
}

export interface TermsCheckResult {
  id: string;
  url: string;
  status: TermsCheckStatus;
  detail?: string;
  removed?: string[];
  added?: string[];
}

const CONCURRENCY = 4;

export async function checkTermsDocuments(ids: string[] = Object.keys(TERMS_DOCUMENTS)): Promise<TermsCheckResult[]> {
  const manifest = readManifest();
  const results: TermsCheckResult[] = [];
  let next = 0;
  await Promise.all(Array.from({ length: CONCURRENCY }, async () => {
    while (next < ids.length) {
      const id = ids[next++];
      const document = TERMS_DOCUMENTS[id];
      if (!document) {
        results.push({ id, url: '', status: 'failed', detail: 'not in TERMS_DOCUMENTS' });
        continue;
      }
      if (document.manualReason) {
        results.push({ id, url: document.url, status: 'manual', detail: document.manualReason });
        continue;
      }
      try {
        const { text, archivedAt } = await fetchTermsDocument(document.url, document.extract ?? 'html', document.viaArchive);
        const stored = readSnapshot(id);
        if (!stored || !manifest[id]) {
          results.push({ id, url: document.url, status: 'new', detail: archivedAt ? `archived ${archivedAt}` : undefined });
        } else if (termsSha256(`${text}\n`) === manifest[id].sha256) {
          results.push({ id, url: document.url, status: 'unchanged' });
        } else {
          results.push({ id, url: document.url, status: 'changed', ...changedLines(stored.trimEnd(), text) });
        }
      } catch (error) {
        results.push({ id, url: document.url, status: failureStatus(error), detail: String((error as Error).message ?? error) });
      }
    }
  }));
  return results.sort((a, b) => a.id.localeCompare(b.id));
}

export async function updateTermsSnapshots(ids: string[] = Object.keys(TERMS_DOCUMENTS)): Promise<TermsCheckResult[]> {
  const manifest = readManifest();
  const results: TermsCheckResult[] = [];
  for (const id of ids) {
    const document = TERMS_DOCUMENTS[id];
    if (!document || document.manualReason) {
      results.push({ id, url: document?.url ?? '', status: document ? 'manual' : 'failed', detail: document?.manualReason ?? 'not in TERMS_DOCUMENTS' });
      continue;
    }
    try {
      const { text, archivedAt } = await fetchTermsDocument(document.url, document.extract ?? 'html', document.viaArchive);
      if (text.length < 200) throw new Error(`only ${text.length} characters of text: check the URL or mark it manual`);
      writeSnapshot(id, document.url, text, manifest);
      results.push({ id, url: document.url, status: 'new', detail: archivedAt ? `archived ${archivedAt}` : undefined });
    } catch (error) {
      results.push({ id, url: document.url, status: 'failed', detail: String((error as Error).message ?? error) });
    }
  }
  return results;
}

export function describeTermsResults(results: TermsCheckResult[]): string {
  const lines: string[] = [];
  for (const result of results) {
    if (result.status === 'unchanged') continue;
    lines.push(`${result.status.toUpperCase().padEnd(9)} ${result.id} ${result.url}${result.detail ? ` (${result.detail})` : ''}`);
    for (const line of result.removed ?? []) lines.push(`    - ${line.slice(0, 200)}`);
    for (const line of result.added ?? []) lines.push(`    + ${line.slice(0, 200)}`);
  }
  const counts = results.reduce<Record<string, number>>((all, result) => ({ ...all, [result.status]: (all[result.status] ?? 0) + 1 }), {});
  lines.push(`Checked ${results.length} document(s): ${Object.entries(counts).map(([status, count]) => `${count} ${status}`).join(', ')}.`);
  return lines.join('\n');
}

// CLI: tsx src/scraping/core/terms/termsCheck.ts check|update [ids...]
if (process.argv[1]?.endsWith('termsCheck.ts')) {
  const [command = 'check', ...ids] = process.argv.slice(2);
  process.env.LOG_SCRAPER_HTTP ??= 'none';
  const results = command === 'update'
    ? await updateTermsSnapshots(ids.length > 0 ? ids : undefined)
    : await checkTermsDocuments(ids.length > 0 ? ids : undefined);
  console.log(describeTermsResults(results));
  if (results.some((result) => result.status === 'changed' || result.status === 'failed')) process.exitCode = 1;
}
