import { describe, expect, it } from 'vitest';
import { parseRadancySiteLine, readRadancyJobPage, readRadancySitemap } from './RadancyAPI.js';

const site = { host: 'jobs.example.com', name: 'Example Health' };
const posting = (extra = '') => `<html><head>${extra}<script type="application/ld+json">{"@context":"http://schema.org","@type":"JobPosting",
  "title":"Registered Nurse &amp; Educator","datePosted":"2026-10-01","employmentType":"FULL_TIME","hiringOrganization":{"name":"Example Hospital"},
  "jobLocation":{"@type":"Place","address":{"addressLocality":"Boston","addressRegion":"MA","addressCountry":"US"}},
  "description":"<p>Care for patients.</p>"}</script></head><body></body></html>`;

describe('Radancy career sites', () => {
  it('reads site lines', () => {
    expect(parseRadancySiteLine('careers.unitedhealthgroup.com|UnitedHealth Group')).toEqual({ host: 'careers.unitedhealthgroup.com', name: 'UnitedHealth Group' });
    expect(parseRadancySiteLine('Jobs.Example.com|A|B')).toEqual({ host: 'jobs.example.com', name: 'A|B' });
    expect(parseRadancySiteLine('jobs.example.com')).toBeNull();
    expect(parseRadancySiteLine('# comment|x')).toBeNull();
  });

  it('lists each job page once, on the site itself, and the sitemaps an index points to', () => {
    const xml = `<urlset>
      <url><loc>https://jobs.example.com/job/boston/nurse/123/456</loc><lastmod>2026-10-01</lastmod></url>
      <url><loc>https://jobs.example.com/job/cambridge/nurse/123/456</loc></url>
      <url><loc>https://jobs.example.com/job/boston/aide/123/789</loc></url>
      <url><loc>https://jobs.example.com/category/nursing-jobs/123/1/1</loc></url>
      <url><loc>https://other.example.com/job/boston/nurse/123/999</loc></url>
    </urlset>`;
    expect(readRadancySitemap('jobs.example.com', xml)).toEqual({
      jobs: ['https://jobs.example.com/job/boston/nurse/123/456', 'https://jobs.example.com/job/boston/aide/123/789'],
      sitemaps: [],
    });
    const index = '<sitemapindex><sitemap><loc>https://jobs.example.com/sitemap1.xml</loc></sitemap></sitemapindex>';
    expect(readRadancySitemap('jobs.example.com', index)).toEqual({ jobs: [], sitemaps: ['https://jobs.example.com/sitemap1.xml'] });
  });

  it("maps a job page's JobPosting under our name for the employer", () => {
    const url = 'https://jobs.example.com/job/boston/nurse/123/456';
    const job = readRadancyJobPage(site, url, posting(), null, Date.parse('2026-10-10'));
    expect(job).toMatchObject({ title: 'Registered Nurse & Educator', company: 'Example Health', location: 'Boston, MA, US', sourceUrl: url, type: 'Full-time' });
    expect(job?.tags).toEqual(['Employer site', 'Radancy']);
  });

  it('leaves out pages marked noindex, pages without a posting, and closed postings', () => {
    const url = 'https://jobs.example.com/job/boston/nurse/123/456';
    const now = Date.parse('2026-10-10');
    expect(readRadancyJobPage(site, url, posting('<meta name="robots" content="noindex, nofollow">'), null, now)).toBeNull();
    expect(readRadancyJobPage(site, url, posting(), 'noindex', now)).toBeNull();
    expect(readRadancyJobPage(site, url, '<html><body>Job closed</body></html>', null, now)).toBeNull();
    const closed = posting().replace('"datePosted":"2026-10-01"', '"datePosted":"2026-10-01","validThrough":"2026-09-01"');
    expect(readRadancyJobPage(site, url, closed, null, now)).toBeNull();
  });
});
