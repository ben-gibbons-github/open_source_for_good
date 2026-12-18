import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchAllGetOnBoardJobs, mapGetOnBoardApiJob, type GetOnBoardApiJob } from './GetOnBoardAPI.js';

// The public API's shape (2026-10-07: /api/v0/jobs answers 401 without a key; jobs are listed per category, JSON:API).
const job: GetOnBoardApiJob = {
  id: 'senior-product-engineer-northstar-labs-remote',
  links: { public_url: 'https://www.getonbrd.com/jobs/senior-product-engineer-northstar-labs-remote' },
  attributes: {
    title: 'Senior Product Engineer', description_headline: 'What we need', description: '<p>Build the platform.</p>',
    functions: '<ul><li>Own the roadmap</li></ul>', remote: true, countries: ['Remote'], published_at: 1790348351,
    min_salary: 3000, max_salary: 4000, category_name: 'Programming', company: { data: { attributes: { name: 'Northstar Labs' } } },
  },
};

describe('Get on Board', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('maps a job from the public category lists, with its pay in US dollars a month', () => {
    expect(mapGetOnBoardApiJob(job)).toMatchObject({
      title: 'Senior Product Engineer', company: 'Northstar Labs', location: 'Remote', remote: 'Remote',
      sourceUrl: 'https://www.getonbrd.com/jobs/senior-product-engineer-northstar-labs-remote',
      posted: new Date(1790348351 * 1000).toISOString(), salaryMin: 3000, salaryMax: 4000, salaryCurrency: 'USD', salaryPeriod: 'month',
    });
    expect(mapGetOnBoardApiJob(job)?.description).toContain('Build the platform.');
    expect(mapGetOnBoardApiJob({ attributes: { title: 'No link' } })).toBeNull();
  });

  it('reads every category, page by page', async () => {
    const asked: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = String(input);
      asked.push(url);
      if (url.endsWith('/robots.txt')) return new Response('', { status: 404 });
      if (url.endsWith('/categories')) return new Response(JSON.stringify({ data: [{ id: 'programming' }, { id: 'design-ux' }] }), { status: 200 });
      const page = Number(new URL(url).searchParams.get('page'));
      const data = url.includes('/programming/') && page === 1 ? [job] : [];
      return new Response(JSON.stringify({ data, meta: { page, total_pages: 1 } }), { status: 200 });
    }));
    const jobs = await fetchAllGetOnBoardJobs();
    expect(jobs.map((row) => row.company_name)).toEqual(['Northstar Labs']);
    expect(asked.some((url) => url.includes('/categories/design-ux/jobs'))).toBe(true);
  });
});
