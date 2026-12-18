import { afterEach, describe, expect, it, vi } from 'vitest';
import { getCacheDb } from '../../database/connection.js';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { writeScrapedJobs } from '../db/ScrapedJobsDb.js';
import { fetchAllSmartRecruitersSiteJobs, parseSmartRecruitersPage, smartRecruitersJobUrl } from './SmartRecruitersSiteAPI.js';

const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`;
const originalEnv = { ...process.env };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const card = (company: string, id: string, title: string, place: string) => `<li class="opening-job job"><a href="https://jobs.smartrecruiters.com/${company}/${id}-slug" class="link--block details js-job-ad-link">
  <h4 class="details-title job-title">${title}</h4><ul class="job-list list--dotted"><li class="job-desc">${place}</li><li class="job-desc">Part-time</li></ul></a></li>`;

describe('SmartRecruiters career pages', () => {
  it('reads cards with their own place, and cards grouped under a place heading', () => {
    const flat = `<title>Careers at Domino&#39;s</title>${card('dominos', '744000152189879', 'Crew Member', 'Houston, TX')}`;
    expect(parseSmartRecruitersPage('dominos', flat)).toEqual({ name: "Domino's", cards: [{ id: '744000152189879', title: 'Crew Member', location: 'Houston, TX', type: 'Part-time' }] });
    const grouped = `<title>Careers at AECOM</title><h3 class="opening-title title">Manchester, United Kingdom</h3>
      <li><a href="https://jobs.smartrecruiters.com/aecom2/744000152213310-strategic" class="details"><h4 class="details-title">Strategic Marketing Manager</h4>
      <p class="details-desc job-desc"><span class="margin--right--s">Full-time</span><spl-tooltip content="Employees work in a hybrid mode"></spl-tooltip></p></a></li>`;
    expect(parseSmartRecruitersPage('aecom2', grouped).cards).toEqual([
      { id: '744000152213310', title: 'Strategic Marketing Manager', location: 'Manchester, United Kingdom', type: 'Full-time', workplace: 'hybrid' },
    ]);
  });

  it('marks stored postings as seen and returns only new ones', async () => {
    const component = `SmartRecruitersTest${runId}`;
    const company = `acme${runId.replace(/\W/g, '')}`;
    process.env.SR_COMPANIES = company;
    process.env.SR_PAGE_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const stored = { name: 'Crew Member', company_name: 'Acme', location: 'Houston, TX', source: 'SmartRecruiters', source_url: smartRecruitersJobUrl(company, '1'), description: 'from the API', tags: [] };
    await writeScrapedJobs(component, [stored as never], { markFresh: false });
    getCacheDb().prepare('UPDATE scraped_jobs SET last_seen_at_ms = 1 WHERE component_name = ?').run(component);
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const page = Number(new URL(input).searchParams.get('page'));
      return new Response(page === 0 ? `<title>Careers at Acme</title>${card(company, '1', 'Crew Member', 'Houston, TX')}${card(company, '2', 'Driver', 'Houston, TX')}` : '', { status: 200 });
    }));

    const jobs = await runWithScrapeRunContext({ componentName: component, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllSmartRecruitersSiteJobs());
    expect(jobs.map((job) => job.name)).toEqual(['Driver']);
    const row = getCacheDb().prepare('SELECT last_seen_at_ms AS seen, payload_json AS payload FROM scraped_jobs WHERE component_name = ?').get(component) as { seen: number; payload: string };
    expect(row.seen).toBeGreaterThan(Date.now() - 60_000);
    expect(JSON.parse(row.payload).description).toBe('from the API');
    getCacheDb().prepare('DELETE FROM scraped_jobs WHERE component_name = ?').run(component);
  });
});
