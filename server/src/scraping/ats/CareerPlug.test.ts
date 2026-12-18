import { gzipSync } from 'node:zlib';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getCacheDb } from '../../database/connection.js';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { writeScrapedJobs } from '../db/ScrapedJobsDb.js';
import { careerPlugAccountOf, extractCareerPlugPosting, fetchAllCareerPlugJobs, mapCareerPlugPosting, parseCareerPlugAccountPage, parseCareerPlugJobs } from './CareerPlugAPI.js';

const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`;
const originalEnv = { ...process.env };
const component = `CareerPlugTest${runId}`;
const stateDir = mkdtempSync(path.join(tmpdir(), 'careerplug-'));

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const posting = (title: string) => ({
  '@context': 'https://schema.org', '@type': 'JobPosting', title, datePosted: '2026-09-28T02:51:01+00:00', employmentType: 'FULL_TIME',
  description: '&lt;p&gt;Answer phones &amp;amp; greet clients&lt;/p&gt;', industry: 'Insurance & Financial Services',
  hiringOrganization: { '@type': 'Organization', name: 'Vanessa Vargas - State Farm Agent' },
  jobLocation: { '@type': 'Place', address: { addressLocality: 'Chino Hills', addressRegion: 'CA', addressCountry: 'US' } },
  baseSalary: { '@type': 'MonetaryAmount', currency: 'USD', value: { '@type': 'QuantitativeValue', unitText: 'HOUR', minValue: '18', maxValue: '25' } },
});
const page = (data: unknown) => `<html><script type="application/ld+json">${JSON.stringify(data)}</script></html>`;

describe('CareerPlug', () => {
  it('reads job entries and postings', () => {
    const xml = '<urlset><url><loc>https://app.careerplug.com/jobs/3616527</loc><lastmod>2026-09-28T02:51:01+00:00</lastmod></url><url><loc>https://app.careerplug.com/https://x.careerplug.org/accounts/3</loc></url></urlset>';
    expect(parseCareerPlugJobs(xml)).toEqual([{ id: '3616527', lastmod: '2026-09-28T02:51:01+00:00' }]);
    expect(extractCareerPlugPosting(page(posting('Receptionist')))?.title).toBe('Receptionist');
    expect(extractCareerPlugPosting('<html>account</html>')).toBeNull();
  });

  it("reads the partner portals' job entries, an account from a job page's share links, and an account's job list", () => {
    const xml = '<urlset><url><loc>https://app.r365hire.com/jobs/3080199</loc><lastmod>2026-10-09T23:08:33+00:00</lastmod></url><url><loc>https://app.otrecruit.com/jobs/3099600</loc><lastmod>2026-10-09T19:54:12+00:00</lastmod></url><url><loc>https://app.example.com/jobs/5</loc><lastmod>2026-10-09T19:54:12+00:00</lastmod></url></urlset>';
    expect(parseCareerPlugJobs(xml).map((job) => job.id)).toEqual(['3080199', '3099600']);
    expect(careerPlugAccountOf('<a href="https://twitter.com/share?url=https%3A%2F%2Fpalm-beach-tan-dfw.careerplug.com%2Fj%2F035q6r9">')).toBe('palm-beach-tan-dfw.careerplug.com');
    expect(careerPlugAccountOf('<a href="https://copa.r365hire.com/j/0abc">')).toBe('copa.r365hire.com');
    expect(careerPlugAccountOf('<a href="https://app.careerplug.com/j/0abc">')).toBeNull();
    const list = { '@context': 'https://schema.org', '@type': 'ItemList', numberOfItems: 2, itemListElement: [
      { '@type': 'ListItem', position: 1, item: { ...posting('Caregiver'), description: 'About us\nWe care.\n\nPay: $16', identifier: { '@type': 'PropertyValue', name: 'CareerPlug Job ID', value: '3637410' } } },
      { '@type': 'ListItem', position: 2, item: { ...posting('Scheduler'), identifier: { '@type': 'PropertyValue', value: 'x' } } },
    ] };
    const items = parseCareerPlugAccountPage(page(list));
    expect(items.map((item) => item.id)).toEqual(['3637410']);
    expect(items[0].posting.description).toBe('<p>About us</p><p>We care.</p><p>Pay: $16</p>');
  });

  it('maps a posting with pay', () => {
    expect(mapCareerPlugPosting('3616527', posting('Receptionist') as never)).toMatchObject({
      title: 'Receptionist', company: 'Vanessa Vargas - State Farm Agent', location: 'Chino Hills, CA, US', type: 'Full-time',
      sourceUrl: 'https://app.careerplug.com/jobs/3616527', description: '<p>Answer phones &amp; greet clients</p>',
      salaryMin: 18, salaryMax: 25, salaryPeriod: 'hour', meta: [['employment_type', 'full-time'], ['industry', 'Insurance & Financial Services']],
    });
  });

  it('reads new postings, then only marks unchanged open ones as seen', async () => {
    process.env.CAREERPLUG_STATE_FILE = path.join(stateDir, 'state.json');
    process.env.CAREERPLUG_SITEMAP_URL = `https://s3.amazonaws.com/careerplug-sitemaps/test-${runId}/sitemap.xml.gz`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const lastmod = new Date().toISOString();
    const pageUrls: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      if (input.endsWith('sitemap.xml.gz')) return new Response(gzipSync(`<sitemapindex><sitemap><loc>https://s3.amazonaws.com/careerplug-sitemaps/test-${runId}/sitemap1.xml.gz</loc></sitemap></sitemapindex>`), { status: 200 });
      if (input.endsWith('sitemap1.xml.gz')) {
        return new Response(gzipSync(`<urlset><url><loc>https://app.careerplug.com/jobs/101</loc><lastmod>${lastmod}</lastmod></url><url><loc>https://app.careerplug.com/jobs/102</loc><lastmod>${lastmod}</lastmod></url><url><loc>https://app.careerplug.com/jobs/1</loc><lastmod>2019-01-01T00:00:00+00:00</lastmod></url></urlset>`), { status: 200 });
      }
      pageUrls.push(input);
      // Job 102 has closed: the site answers with its account page.
      return input.endsWith('/101') ? new Response(page(posting('Receptionist')), { status: 200 }) : new Response('<html>account</html>', { status: 200 });
    }));
    const run = () => runWithScrapeRunContext({ componentName: component, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllCareerPlugJobs());

    const first = await run();
    expect(first.map((job) => job.source_url)).toEqual(['https://app.careerplug.com/jobs/101']);
    expect(pageUrls).toEqual(['https://app.careerplug.com/jobs/102', 'https://app.careerplug.com/jobs/101']);
    await writeScrapedJobs(component, first, { markFresh: false });
    getCacheDb().prepare('UPDATE scraped_jobs SET last_seen_at_ms = 1 WHERE component_name = ?').run(component);

    pageUrls.length = 0;
    const second = await run();
    expect(second).toEqual([]);
    expect(pageUrls).toEqual([]);
    const row = getCacheDb().prepare('SELECT last_seen_at_ms AS seen FROM scraped_jobs WHERE component_name = ?').get(component) as { seen: number };
    expect(row.seen).toBeGreaterThan(Date.now() - 60_000);

    getCacheDb().prepare('DELETE FROM scraped_jobs WHERE component_name = ?').run(component);
  });

  it("reads an account's job list once a posting names its account, and leaves its other postings' pages unread", async () => {
    process.env.CAREERPLUG_STATE_FILE = path.join(stateDir, 'state-accounts.json');
    process.env.CAREERPLUG_SITEMAP_URL = `https://s3.amazonaws.com/careerplug-sitemaps/test-accounts-${runId}/sitemap.xml.gz`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const lastmod = new Date().toISOString();
    const ids = Array.from({ length: 12 }, (_, index) => String(201 + index));
    const fetched: string[] = [];
    const share = '<a href="https://www.facebook.com/sharer/sharer.php?u=https%3A%2F%2Facme-cleaning.careerplug.com%2Fj%2F035q6q7">share</a>';
    const listItem = (id: string) => ({ '@type': 'ListItem', item: { ...posting(`Cleaner ${id}`), description: 'Clean homes', identifier: { value: id } } });
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      if (input.endsWith('sitemap.xml.gz')) return new Response(gzipSync(`<sitemapindex><sitemap><loc>https://s3.amazonaws.com/careerplug-sitemaps/test-accounts-${runId}/sitemap1.xml.gz</loc></sitemap></sitemapindex>`), { status: 200 });
      if (input.endsWith('sitemap1.xml.gz')) return new Response(gzipSync(`<urlset>${ids.map((id) => `<url><loc>https://app.careerplug.com/jobs/${id}</loc><lastmod>${lastmod}</lastmod></url>`).join('')}</urlset>`), { status: 200 });
      fetched.push(input);
      // The account's list carries every posting but the last one, which has closed.
      if (input === 'https://acme-cleaning.careerplug.com/jobs') return new Response(page({ '@type': 'ItemList', itemListElement: ids.slice(0, 11).map(listItem) }), { status: 200 });
      const id = input.match(/\/jobs\/(\d+)$/)?.[1] ?? '';
      return new Response(`<html>${share}<script type="application/ld+json">${JSON.stringify(posting(`Cleaner ${id}`))}</script></html>`, { status: 200 });
    }));
    const jobs = await runWithScrapeRunContext({ componentName: `${component}Accounts`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllCareerPlugJobs());
    expect(new Set(jobs.map((job) => job.source_url)).size).toBe(jobs.length);
    expect(jobs.map((job) => job.source_url).sort()).toEqual(ids.map((id) => `https://app.careerplug.com/jobs/${id}`).sort());
    expect(fetched.filter((url) => url.includes('acme-cleaning'))).toEqual(['https://acme-cleaning.careerplug.com/jobs']);
    // Only the first few postings' pages were read (one per worker); the account list gave the rest.
    expect(fetched.filter((url) => url.startsWith('https://app.careerplug.com/jobs/')).length).toBeLessThan(ids.length);
    const state = JSON.parse(readFileSync(process.env.CAREERPLUG_STATE_FILE, 'utf8'));
    expect(Object.keys(state.accounts)).toEqual(['acme-cleaning.careerplug.com']);
  });

  it("marks an account list's postings that are already stored as seen instead of saving them again", async () => {
    const comp = `${component}Stored`;
    process.env.CAREERPLUG_STATE_FILE = path.join(stateDir, 'state-stored.json');
    process.env.CAREERPLUG_SITEMAP_URL = `https://s3.amazonaws.com/careerplug-sitemaps/test-stored-${runId}/sitemap.xml.gz`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const lastmod = new Date().toISOString();
    const share = '<a href="https://acme-pools.careerplug.com/j/035q6q7">share</a>';
    const listItem = (id: string) => ({ '@type': 'ListItem', item: { ...posting(`Lifeguard ${id}`), identifier: { value: id } } });
    // Newest first, one page per worker: the lowest ids are left to the account list.
    const ids = Array.from({ length: 16 }, (_, index) => String(301 + index));
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      if (input.endsWith('sitemap.xml.gz')) return new Response(gzipSync(`<sitemapindex><sitemap><loc>https://s3.amazonaws.com/careerplug-sitemaps/test-stored-${runId}/sitemap1.xml.gz</loc></sitemap></sitemapindex>`), { status: 200 });
      if (input.endsWith('sitemap1.xml.gz')) return new Response(gzipSync(`<urlset>${ids.map((id) => `<url><loc>https://app.careerplug.com/jobs/${id}</loc><lastmod>${lastmod}</lastmod></url>`).join('')}</urlset>`), { status: 200 });
      if (input === 'https://acme-pools.careerplug.com/jobs') return new Response(page({ '@type': 'ItemList', itemListElement: ids.map(listItem) }), { status: 200 });
      return new Response(`<html>${share}<script type="application/ld+json">${JSON.stringify(posting('Lifeguard'))}</script></html>`, { status: 200 });
    }));
    // Job 301 is stored already (from an earlier run whose state was lost).
    const stored = mapCareerPlugPosting('301', posting('Lifeguard 301') as never)!;
    await writeScrapedJobs(comp, [{ ...stored, source: 'CareerPlug', source_url: stored.sourceUrl, name: stored.title, company_name: stored.company } as never], { markFresh: false });
    getCacheDb().prepare('UPDATE scraped_jobs SET last_seen_at_ms = 1 WHERE component_name = ?').run(comp);
    const jobs = await runWithScrapeRunContext({ componentName: comp, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllCareerPlugJobs());
    const urls = jobs.map((job) => job.source_url);
    expect(urls).not.toContain('https://app.careerplug.com/jobs/301');
    expect(urls).toEqual(expect.arrayContaining(['https://app.careerplug.com/jobs/302', 'https://app.careerplug.com/jobs/316']));
    const row = getCacheDb().prepare('SELECT last_seen_at_ms AS seen FROM scraped_jobs WHERE component_name = ?').get(comp) as { seen: number };
    expect(row.seen).toBeGreaterThan(Date.now() - 60_000);
    getCacheDb().prepare('DELETE FROM scraped_jobs WHERE component_name = ?').run(comp);
  });

  it('skips a sitemap part that fails twice and reads the others', async () => {
    // 2026-10-06: one "fetch failed" on a sitemap part during a network outage had ended the run with 0 jobs.
    process.env.CAREERPLUG_STATE_FILE = path.join(stateDir, 'parts.json');
    process.env.CAREERPLUG_SITEMAP_URL = `https://s3.amazonaws.com/careerplug-sitemaps/parts-${runId}/sitemap.xml.gz`;
    process.env.CAREERPLUG_PART_RETRY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const lastmod = new Date().toISOString();
    let brokenTries = 0;
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      if (input.endsWith('sitemap.xml.gz')) {
        return new Response(gzipSync(`<sitemapindex><sitemap><loc>https://s3.amazonaws.com/careerplug-sitemaps/parts-${runId}/sitemap1.xml.gz</loc></sitemap>`
          + `<sitemap><loc>https://s3.amazonaws.com/careerplug-sitemaps/parts-${runId}/sitemap2.xml.gz</loc></sitemap></sitemapindex>`), { status: 200 });
      }
      if (input.endsWith('sitemap2.xml.gz')) {
        brokenTries += 1;
        throw new TypeError('fetch failed');
      }
      if (input.endsWith('sitemap1.xml.gz')) return new Response(gzipSync(`<urlset><url><loc>https://app.careerplug.com/jobs/201</loc><lastmod>${lastmod}</lastmod></url></urlset>`), { status: 200 });
      return new Response(page(posting('Groomer')), { status: 200 });
    }));
    const jobs = await runWithScrapeRunContext({ componentName: `${component}Parts`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllCareerPlugJobs());
    expect(jobs.map((job) => job.name)).toEqual(['Groomer']);
    expect(brokenTries).toBe(2);
  });

  it('tries the sitemap index a second time before giving up the run', async () => {
    process.env.CAREERPLUG_STATE_FILE = path.join(stateDir, 'index.json');
    process.env.CAREERPLUG_SITEMAP_URL = `https://s3.amazonaws.com/careerplug-sitemaps/index-${runId}/sitemap.xml.gz`;
    process.env.CAREERPLUG_PART_RETRY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const lastmod = new Date().toISOString();
    let indexTries = 0;
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      if (input.endsWith('sitemap.xml.gz')) {
        indexTries += 1;
        if (indexTries === 1) throw new DOMException('The operation was aborted due to timeout', 'TimeoutError');
        return new Response(gzipSync(`<sitemapindex><sitemap><loc>https://s3.amazonaws.com/careerplug-sitemaps/index-${runId}/sitemap1.xml.gz</loc></sitemap></sitemapindex>`), { status: 200 });
      }
      if (input.endsWith('sitemap1.xml.gz')) return new Response(gzipSync(`<urlset><url><loc>https://app.careerplug.com/jobs/401</loc><lastmod>${lastmod}</lastmod></url></urlset>`), { status: 200 });
      return new Response(page(posting('Barista')), { status: 200 });
    }));
    const jobs = await runWithScrapeRunContext({ componentName: `${component}Index`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllCareerPlugJobs());
    expect(indexTries).toBe(2);
    expect(jobs.map((job) => job.name)).toEqual(['Barista']);
  });

  it('ends the run when robots.txt refuses a posting page, leaving the rest for the next run', async () => {
    // 2026-10-06: an unreachable robots.txt refused all 40,000 postings of a run, one by one, over 55 minutes.
    process.env.CAREERPLUG_STATE_FILE = path.join(stateDir, 'robots.json');
    process.env.CAREERPLUG_SITEMAP_URL = `https://s3.amazonaws.com/careerplug-sitemaps/robots-${runId}/sitemap.xml.gz`;
    process.env.ROBOTS_CHECK_IN_TESTS = 'true';
    process.env.ROBOTS_RETRY_PAUSE_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const lastmod = new Date().toISOString();
    const urls: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      urls.push(input);
      if (input.endsWith('/robots.txt')) {
        if (input.startsWith('https://app.careerplug.com')) return new Response('down', { status: 503 });
        return new Response('', { status: 404 });
      }
      if (input.endsWith('sitemap.xml.gz')) return new Response(gzipSync(`<sitemapindex><sitemap><loc>https://s3.amazonaws.com/careerplug-sitemaps/robots-${runId}/sitemap1.xml.gz</loc></sitemap></sitemapindex>`), { status: 200 });
      if (input.endsWith('sitemap1.xml.gz')) {
        return new Response(gzipSync(['301', '302', '303', '304'].map((id) => `<url><loc>https://app.careerplug.com/jobs/${id}</loc><lastmod>${lastmod}</lastmod></url>`).join('').replace(/^/, '<urlset>') + '</urlset>'), { status: 200 });
      }
      return new Response(page(posting('Groomer')), { status: 200 });
    }));
    const jobs = await runWithScrapeRunContext({ componentName: `${component}Robots`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllCareerPlugJobs());
    expect(jobs).toEqual([]);
    expect(urls.filter((url) => url.includes('/jobs/'))).toEqual([]);
    // Nothing was marked read: every posting waits for the next run.
    expect(JSON.parse(readFileSync(path.join(stateDir, 'robots.json'), 'utf8')).postings).toEqual({});
  });

  it('keeps what it knows when the sitemap lists nothing inside the window (a stale sitemap, not every job closed)', async () => {
    const stateFile = path.join(stateDir, 'stale.json');
    writeFileSync(stateFile, JSON.stringify({ postings: { 101: { lastmod: '2026-09-01T00:00:00+00:00', open: true } } }));
    process.env.CAREERPLUG_STATE_FILE = stateFile;
    process.env.CAREERPLUG_SITEMAP_URL = `https://s3.amazonaws.com/careerplug-sitemaps/stale-${runId}/sitemap.xml.gz`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const pageUrls: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      if (input.endsWith('sitemap.xml.gz')) return new Response(gzipSync(`<sitemapindex><sitemap><loc>https://s3.amazonaws.com/careerplug-sitemaps/stale-${runId}/sitemap1.xml.gz</loc></sitemap></sitemapindex>`), { status: 200 });
      if (input.endsWith('sitemap1.xml.gz')) return new Response(gzipSync('<urlset><url><loc>https://app.careerplug.com/jobs/101</loc><lastmod>2026-01-01T00:00:00+00:00</lastmod></url></urlset>'), { status: 200 });
      pageUrls.push(input);
      return new Response('<html></html>', { status: 200 });
    }));
    const jobs = await runWithScrapeRunContext({ componentName: component, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllCareerPlugJobs());
    expect(jobs).toEqual([]);
    expect(pageUrls).toEqual([]);
    expect(Object.keys(JSON.parse(readFileSync(stateFile, 'utf8')).postings)).toEqual(['101']);
    rmSync(stateDir, { recursive: true, force: true });
  });
});
