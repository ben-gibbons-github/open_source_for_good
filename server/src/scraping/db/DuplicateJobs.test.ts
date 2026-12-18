import { DatabaseSync } from 'node:sqlite';
import { describe, expect, it } from 'vitest';
import { adpPostingKey } from '../ats/AdpWorkforceNowAPI.js';
import { PARTIAL_PURGE_RULES } from '../core/SourceCompliance.js';
import { extraCopies } from './SourcePurge.js';

const adpUrl = (cid: string, jobId: string) =>
  `https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?cid=${cid}&ccId=19000101_000001&jobId=${jobId}&lang=en_US`;

describe('duplicate and non-production jobs', () => {
  it('identifies an ADP posting by its employer and job id, whichever career center lists it', () => {
    expect(adpPostingKey('Plum Market', adpUrl('bffae3d3', '570764'))).toBe(adpPostingKey('plum market ', adpUrl('5e10af78', '570764')));
    expect(adpPostingKey('Plum Market', adpUrl('bffae3d3', '570764'))).not.toBe(adpPostingKey('Other Co', adpUrl('bffae3d3', '570764')));
    expect(adpPostingKey('Plum Market', 'https://example.com/job')).toBeNull();
  });

  it('keeps the copy seen most recently and removes the others', () => {
    const row = (jobKey: string, cid: string, seenMs: number, key: string | null = 'plum|1') => ({ jobKey, sourceUrl: adpUrl(cid, '1'), seenMs, key });
    expect(extraCopies([row('a', 'bbb', 10), row('b', 'aaa', 20), row('c', 'ccc', 5), row('d', 'ddd', 1, null)]).sort()).toEqual(['a', 'c']);
    // A tie goes to the first address in sort order, so every run keeps the same copy.
    expect(extraCopies([row('a', 'bbb', 10), row('b', 'aaa', 10)])).toEqual(['a']);
  });

  it("removes Oracle's development, test and demo tenants' jobs, and only those", () => {
    const rule = PARTIAL_PURGE_RULES.find((r) => r.id === 'oracle-non-production-tenants')!;
    const db = new DatabaseSync(':memory:');
    db.exec('CREATE TABLE scraped_jobs (job_key TEXT, payload_json TEXT)');
    const hosts = {
      removed: ['eluq-dev19.fa.us2', 'emcm-test.fa.us2', 'ibqbjb-dev1.fa.ocs', 'ejwl-dev7.fa.us2', 'fa-euzu-test-saasfaprod1.fa.ocs', 'eubt.fa.us6', 'abcd-uat.fa.em2'],
      kept: ['eluq.fa.us2', 'fa-eocc-saasfaprod1.fa.ocs', 'devon-energy.fa.us2', 'ibxwjb.fa.ocs', 'testing-co.fa.us6', 'eubtx.fa.us6'],
    };
    for (const host of [...hosts.removed, ...hosts.kept]) {
      db.prepare('INSERT INTO scraped_jobs VALUES (?, ?)').run(host, JSON.stringify({ source_url: `https://${host}.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX/job/1` }));
    }
    const matched = (db.prepare(`SELECT job_key FROM scraped_jobs WHERE ${rule.where}`).all() as Array<{ job_key: string }>).map((r) => r.job_key);
    expect(matched.sort()).toEqual([...hosts.removed].sort());
  });
});
