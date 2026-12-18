import { afterEach, describe, expect, it, vi } from 'vitest';
import { deleteScraperHttpCacheRows } from '../../database/CacheDatabase.js';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import {
  fetchAllJobviteJobs,
  jobviteCompanyName, jobviteDominantLocation, jobviteLocation, jobviteTotal, mapJobvitePosting, parseJobviteCompanyLine, parseJobvitePage,
} from './JobviteAPI.js';

const row = (id: string, title: string, place: string) => `
  <tr>
    <td class="jv-job-list-name">
      <a href="/vail-resorts/job/${id}">${title}</a>
    </td>
    <td class="jv-job-list-location">
      ${place}
    </td>
  </tr>`;

const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`;
const originalEnv = { ...process.env };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  deleteScraperHttpCacheRows({ source: `JobviteTest${runId}` });
});

describe('Jobvite', () => {
  it('reads company lines', () => {
    expect(parseJobviteCompanyLine('Vail-Resorts')).toEqual({ slug: 'vail-resorts' });
    expect(parseJobviteCompanyLine('washingtonhospital|Washington Hospital')).toEqual({ slug: 'washingtonhospital', name: 'Washington Hospital' });
    expect(parseJobviteCompanyLine('# comment')).toBeNull();
  });

  it('parses a search page and its pager', () => {
    const html = `<title>Vail Resorts Careers</title><table>${row('oAb1', 'Lift Operator - Part Time', 'keystone,\n US-CO')}${row('oAb2', 'Ski &amp; Ride Instructor', 'Whistler,\n British Columbia')}</table>
      <div class="jv-pagination-text">
1-50 of 1,631        </div>`;
    expect(parseJobvitePage('vail-resorts', html)).toEqual([
      { id: 'oAb1', title: 'Lift Operator - Part Time', location: 'keystone, CO, US' },
      { id: 'oAb2', title: 'Ski & Ride Instructor', location: 'Whistler, British Columbia' },
    ]);
    expect(jobviteTotal(html)).toBe(1631);
    expect(jobviteTotal('<table></table>')).toBeNull();
    expect(jobviteCompanyName(html)).toBe('Vail Resorts');
  });

  it('files overview postings under their category heading', () => {
    const html = `<h3 class="h2">Food and Beverage</h3><table>${row('oF1', 'Line Cook', 'Vail, US-CO')}</table>
      <h3 class="h2">Retail Operations</h3><table>${row('oR1', 'Sales Associate', 'Vail, US-CO')}</table>`;
    expect(parseJobvitePage('vail-resorts', html).map((posting) => posting.category)).toEqual(['Food and Beverage', 'Retail Operations']);
  });

  it('reads sites that put the place under the title', () => {
    const html = `<tr>
      <td class="jv-job-list-name">
        <a href="/vail-resorts/job/ob9N"><span class="jv-job-list-title">Anesthesia Veterinary Technician</span></a>
        <span>Chicago, Illinois</span>
        <span class="jv-job-list-category">Anesthesia</span>
      </td>
      <td class="jv-job-list-location"><a class="jv-button" href="/vail-resorts/job/ob9N">Apply Now</a></td>
    </tr>`;
    expect(parseJobvitePage('vail-resorts', html)).toEqual([{ id: 'ob9N', title: 'Anesthesia Veterinary Technician', location: 'Chicago, Illinois', category: 'Anesthesia' }]);
  });

  it('reads rows wrapped in their link', () => {
    const html = `<ul class="jv-job-list jv-search-list"><li>
      <a class="flex-row flex-c-center" href="/vail-resorts/job/orTI">
        <div class="col jv-job-list-name">
          4-on-4-off Equipment Operator
        </div>
        <div class="col jv-job-list-location">
          Randolph,
          Missouri
        </div>
      </a>
    </li></ul>`;
    expect(parseJobvitePage('vail-resorts', html)).toEqual([{ id: 'orTI', title: '4-on-4-off Equipment Operator', location: 'Randolph, Missouri' }]);
  });

  it('keeps one copy of postings a company lists on its language boards', async () => {
    const base = `dyna${runId}`;
    process.env.JOBVITE_COMPANIES = `${base},${base}-fr`;
    process.env.JOBVITE_CONCURRENCY = '1';
    process.env.JOBVITE_PAGE_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const slug = new URL(input).pathname.split('/')[1];
      const rows = [['o1', 'Lab Assistant'], ['o2', 'Courier']].map(([id, title]) =>
        `<tr><td class="jv-job-list-name"><a href="/${slug}/job/${id}">${title}</a></td><td class="jv-job-list-location">Toronto, Ontario</td></tr>`).join('');
      return new Response(`<title>Dynacare Careers</title><table>${rows}</table>`, { status: 200, headers: { 'Content-Type': 'text/html' } });
    }));

    const jobs = await runWithScrapeRunContext({ componentName: `JobviteTest${runId}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllJobviteJobs());
    expect(jobs.map((job) => job.source_url).sort()).toEqual([`https://jobs.jobvite.com/${base}/job/o1`, `https://jobs.jobvite.com/${base}/job/o2`]);
  });

  it('maps a posting', () => {
    expect(mapJobvitePosting('vail-resorts', 'Vail Resorts', { id: 'oAb1', title: 'Lift Operator - Part Time', location: 'keystone, CO, US', category: 'Resort Operations' })).toMatchObject({
      title: 'Lift Operator - Part Time', company: 'Vail Resorts', location: 'keystone, CO, US', type: 'Part-time',
      sourceUrl: 'https://jobs.jobvite.com/vail-resorts/job/oAb1', meta: [['category', 'Resort Operations']],
    });
    expect(jobviteLocation('Remote,\n  United States ')).toBe('Remote, United States');
  });

  it('borrows the place most postings share for postings that name none', () => {
    const at = (location: string, id: string) => ({ id, title: 'Nurse', location });
    expect(jobviteDominantLocation([at('Nashville, Tennessee', '1'), at('Nashville, Tennessee', '2'), at('Nashville, Tennessee', '3'), at('', '4')])).toBe('Nashville, Tennessee');
    expect(jobviteDominantLocation([at('Denver, CO, US', '1'), at('Vail, CO, US', '2'), at('Vail, CO, US', '3')])).toBe('');
  });
});
