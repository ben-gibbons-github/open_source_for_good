import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { fetchAllOracleRecruitingJobs, oracleBaseUrl, oracleDetailsDescription } from './OracleRecruitingAPI.js';

const originalEnv = { ...process.env };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const WHOLE = '<p>The Boiler Operator is responsible for the operation of the boiler and boiler processes, monitoring pressure, '
  + 'temperature and water levels across every shift, and keeping the logs the plant needs for its permits.</p>';

describe('Oracle Recruiting', () => {
  it('addresses a tenant by its data centre, or without one for a dc of "-" (JPMorgan Chase)', () => {
    expect(oracleBaseUrl({ host: 'ejhp', dc: 'us6', site: 'CX_2' })).toBe('https://ejhp.fa.us6.oraclecloud.com');
    expect(oracleBaseUrl({ host: 'jpmc', dc: '-', site: 'CX_1001' })).toBe('https://jpmc.fa.oraclecloud.com');
  });

  it("joins a requisition's description, responsibilities and qualifications", () => {
    expect(oracleDetailsDescription({ ExternalDescriptionStr: 'A', ExternalResponsibilitiesStr: '', ExternalQualificationsStr: 'C' })).toBe('A\nC');
  });

  it('fills a stub description from the requisition details, and replays them from the cache (2026-10-06)', async () => {
    const run = Date.now();
    process.env.ATS_DISCOVERY_DIR = mkdtempSync(path.join(tmpdir(), 'oracle-'));
    process.env.ORACLE_RECRUITING_BOARDS = `acme${run}|us2|CX_1|Acme Plants`;
    process.env.ORACLE_RECRUITING_REQUEST_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const details: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = String(input);
      if (url.includes('recruitingCEJobRequisitionDetails')) {
        details.push(url);
        return new Response(JSON.stringify({ items: [{ ExternalDescriptionStr: WHOLE }] }), { status: 200 });
      }
      if (url.includes('recruitingCEJobRequisitions')) {
        return new Response(JSON.stringify({ items: [{ TotalJobsCount: 1, requisitionList: [{ Id: '1162', Title: 'Boiler Operator', ShortDescriptionStr: 'Boiler Operator' }] }] }), { status: 200 });
      }
      return new Response('<html></html>', { status: 200 });
    }));
    const scrape = () => runWithScrapeRunContext({ componentName: `OracleTest${run}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null },
      () => fetchAllOracleRecruitingJobs());
    const [job] = await scrape();
    expect(details).toHaveLength(1);
    expect(details[0]).toContain(encodeURIComponent('ById;Id="1162",siteNumber=CX_1'));
    expect(job.description).toContain('monitoring pressure');
    expect(job.description_source).toBe('job page');
    // The next run replays the details from the HTTP cache: no second request.
    const [again] = await scrape();
    expect(details).toHaveLength(1);
    expect(again.description).toContain('monitoring pressure');
  });
});
