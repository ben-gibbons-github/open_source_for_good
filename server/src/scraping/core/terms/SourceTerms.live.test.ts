import { describe, expect, it } from 'vitest';
import { checkTermsDocuments, describeTermsResults } from './termsCheck.js';

// Downloads every terms document and compares it with its snapshot: npm run terms:check (which turns
// robots.txt and request spacing on, as for the real crawler: tests leave them off). A change
// means reading the document again (the snapshot shows what it said before), updating the finding in
// SourceTerms.ts or SourceCompliance.ts if our use is affected, then npm run terms:update -- <id>.

describe.skipIf(process.env.TERMS_LIVE !== '1')('terms documents (live)', () => {
  it('match their snapshots', async () => {
    const results = await checkTermsDocuments();
    const report = describeTermsResults(results);
    console.log(report);
    const problems = results.filter((result) => result.status === 'changed' || result.status === 'failed' || result.status === 'new');
    expect(problems.map((result) => `${result.status} ${result.id}`), report).toEqual([]);
  }, 15 * 60_000);
});
