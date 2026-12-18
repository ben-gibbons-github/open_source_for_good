import { afterEach, describe, expect, it, vi } from 'vitest';
import { deleteScraperHttpCacheRows } from '../../database/CacheDatabase.js';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { fetchAllAvatureJobs, parseAvaturePage, parseAvatureSiteLine } from './AvatureAPI.js';

const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`;
const originalEnv = { ...process.env };

const site = { host: 'nva.avature.net', portal: 'careers', name: 'NVA' };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  deleteScraperHttpCacheRows({ source: `AvatureTest${runId}` });
});

describe('Avature', () => {
  it('reads site lines', () => {
    expect(parseAvatureSiteLine('Maximus.avature.net|careers|Maximus')).toEqual({ host: 'maximus.avature.net', portal: 'careers', name: 'Maximus' });
    expect(parseAvatureSiteLine('maximus.avature.net|careers')).toBeNull();
  });

  it('parses a results page and its next link', () => {
    const html = `
      <a class="paginationItem paginationNextLink" href="https://nva.avature.net/careers/SearchJobs/?jobRecordsPerPage=10&amp;jobOffset=10">Next</a>
      <article class="article article--result">
        <h3 class="article__header__text__title"><a href="https://nva.avature.net/careers/JobDetail/Veterinary-Technician/35001">Veterinary Technician</a></h3>
        <div class="article__header__text__subtitle"><span>Houston, Texas, United States</span> · <span>Posted 18-Aug-2026</span></div>
      </article>
      <article class="article article--result">
        <h3 class="title"><a class="link" href="https://nva.avature.net/careers/FolderDetail/Director/43712">Director</a></h3>
        <div class="article__header__text__subtitle"><span class="list-item-posted">Posted 25-Sep-2026</span> <span class="separator">&nbsp;&#8226;&nbsp;</span> <span>Job ID #43712</span></div>
      </article>`;
    const { jobs, next } = parseAvaturePage(site, html);
    expect(next).toBe('https://nva.avature.net/careers/SearchJobs/?jobRecordsPerPage=10&jobOffset=10');
    expect(jobs).toHaveLength(2);
    expect(jobs[0]).toMatchObject({ title: 'Veterinary Technician', company: 'NVA', location: 'Houston, Texas, United States', sourceUrl: 'https://nva.avature.net/careers/JobDetail/Veterinary-Technician/35001' });
    expect(jobs[0].posted?.slice(0, 7)).toBe('2026-08');
    expect(jobs[1]).toMatchObject({ title: 'Director', location: 'Unknown' });
  });

  it('reads a job link with a query string after its id, without the query', () => {
    const html = `<article class="article article--result" id="article--1"><div class="article__header"><div class="article__header__text">
      <h3 class="article__header__text__title title title--04"> <a class="link" href="https://synopsys.avature.net/careers/JobDetail/Applications-Engineering-Sr-Engineer/18605?businessTitle=ZeBu+Application+Engineer"> ZeBu Application Engineer </a> </h3>
      </div></div></article>`;
    const { jobs } = parseAvaturePage({ host: 'synopsys.avature.net', portal: 'careers', name: 'Synopsys' }, html);
    expect(jobs.map((job) => [job.title, job.sourceUrl])).toEqual([['ZeBu Application Engineer', 'https://synopsys.avature.net/careers/JobDetail/Applications-Engineering-Sr-Engineer/18605']]);
  });

  it('reads results listed as list items', () => {
    const html = `<ul class="list list--jobs"> <li class="list__item"> <div class="list__item__text"> <div class="list__item__text__title"> <a href="https://dth.avature.net/en_US/careers/JobDetail/AI-Software-Architect/27597?jobId=27597"> AI Software Architect </a> </div> <div class="list__item__text__subtitle"> <span> India, Bangalore. </span> <span> Ref #27597 </span> </div> </div> <div class="list__item__actions"><a class="button--link" href="https://dth.avature.net/en_US/careers/ApplicationMethods?jobId=27597">Apply</a></div></li></ul>`;
    const { jobs } = parseAvaturePage({ host: 'dth.avature.net', portal: 'careers', name: 'Delta Air Lines' }, html);
    expect(jobs.map((job) => [job.title, job.location, job.sourceUrl])).toEqual([['AI Software Architect', 'India, Bangalore.', 'https://dth.avature.net/en_US/careers/JobDetail/AI-Software-Architect/27597']]);
  });

  it('reads result cards with extra modifier classes', () => {
    const html = `<article class="article article--result article--non-toggle" id="article--1">
      <h3 class="article__header__text__title"><a href="https://nva.avature.net/careers/JobDetail/Patient-Service-Representative/20666">Patient Service Representative</a></h3>
      <div class="article__header__text__subtitle"><span>Nashville, Tennessee, United States</span></div>
    </article>`;
    expect(parseAvaturePage(site, html).jobs.map((job) => job.title)).toEqual(['Patient Service Representative']);
  });

  it('pages by offset when a site loads more results by script', async () => {
    const host = `av${runId}.avature.net`;
    process.env.AVATURE_SITES = `${host}|careers|Forvis`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const card = (id: number) => `<article class="article article--result"><h3><a href="https://${host}/careers/JobDetail/Tax-Senior/${id}">Tax Senior ${id}</a></h3></article>`;
    const offsets: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const offset = Number(new URL(input).searchParams.get('jobOffset') ?? 0);
      offsets.push(String(offset));
      // Two pages of two, then the site repeats its last page.
      const ids = offset === 0 ? [1, 2] : [3, 4];
      return new Response(ids.map(card).join(''), { status: 200, headers: { 'Content-Type': 'text/html' } });
    }));

    const jobs = await runWithScrapeRunContext({ componentName: `AvatureTest${runId}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllAvatureJobs());
    expect(jobs.map((job) => job.name)).toEqual(['Tax Senior 1', 'Tax Senior 2', 'Tax Senior 3', 'Tax Senior 4']);
    expect(offsets).toEqual(['0', '2', '4']);
  });
});
