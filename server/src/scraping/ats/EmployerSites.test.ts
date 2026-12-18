import { describe, expect, it } from 'vitest';
import { decodeEntities, jobLinks, mapEmployerSitePosting, orderByLastTried, parseEmployerSiteLine, sitemapChildren } from './EmployerSitesAPI.js';
import { readJobPostingNode } from '../core/pageSignals/JobPostingData.js';

const site = parseEmployerSiteLine('https://www.example.org/careers/|/careers/job/|Example Health')!;
const NOW = Date.parse('2026-09-29T12:00:00Z');

describe('employer career sites', () => {
  it('reads site lines: careers page, job path and our name for the employer', () => {
    expect(site).toEqual({ indexUrl: 'https://www.example.org/careers/', pathPrefix: '/careers/job/', name: 'Example Health' });
    expect(parseEmployerSiteLine('https://a.org/jobs||A Org')?.pathPrefix).toBe('');
    // A last field of digits is the site's own job-page limit; a name with a bar in it stays whole.
    expect(parseEmployerSiteLine('https://a.org/jobs.xml|/job/|A Org|1500')).toMatchObject({ name: 'A Org', maxJobs: 1500 });
    expect(parseEmployerSiteLine('https://a.org/jobs||KNOLL Maschinenbau GmbH | DE')).toMatchObject({ name: 'KNOLL Maschinenbau GmbH|DE' });
    expect(parseEmployerSiteLine('https://a.org/jobs||A Org')?.maxJobs).toBeUndefined();
    expect(parseEmployerSiteLine('not a url||A')).toBeNull();
    expect(parseEmployerSiteLine('https://a.org/jobs|/jobs/|')).toBeNull();
    expect(parseEmployerSiteLine('https://a.org/jobs|~-j\\d+\\.html$|A Org')?.pathPrefix).toBe('~-j\\d+\\.html$');
    expect(parseEmployerSiteLine('https://a.org/jobs|~(unclosed|A Org')?.pathPrefix).toBe('');
  });

  it('leaves out standing applications, talent pools and casual-chat entries', () => {
    for (const title of ['Initiativbewerbung (m/w/d)', 'Open application', 'AA00_カジュアル面談', 'Talent Pool – Engineering']) {
      expect(mapEmployerSitePosting(site, 'https://www.example.org/careers/job/1', { title, datePosted: '2026-09-20' }, NOW)).toBeNull();
    }
    expect(mapEmployerSitePosting(site, 'https://www.example.org/careers/job/2', { title: 'Pflegefachkraft (m/w/d)', datePosted: '2026-09-20' }, NOW)).not.toBeNull();
  });

  it('drops tracking parameters, so one posting is one link', () => {
    const onlyfy = parseEmployerSiteLine('https://x.onlyfy.jobs/en?page=2|/en/job/|X')!;
    const html = `
      <a href="/en/job/abc123?career_page_search=page%3D2">Job</a>
      <a href="/en/job/abc123?utm_source=x">Same job</a>
      <a href="/en/job/def456?id=7">Another</a>`;
    expect(jobLinks(onlyfy, html)).toEqual(['https://x.onlyfy.jobs/en/job/abc123', 'https://x.onlyfy.jobs/en/job/def456?id=7']);
  });

  it('matches job paths by a pattern when the site gives one', () => {
    const rexx = parseEmployerSiteLine('https://x-portal.rexx-systems.com/stellenangebote.html|~-j\\d+\\.html$|X')!;
    const html = `
      <a href="https://x-portal.rexx-systems.com/Substratmanager-Biogas-mwd-de-j3662.html">Job</a>
      <a href="https://x-portal.rexx-systems.com/Initiativbewerbung-de-f3593.html">Open application</a>
      <a href="https://x-portal.rexx-systems.com/stellenangebote.html?order%5Bdir%5D=asc">Sort</a>
      <a href="https://x-portal.rexx-systems.com/jobalert.html">Alert</a>`;
    expect(jobLinks(rexx, html)).toEqual(['https://x-portal.rexx-systems.com/Substratmanager-Biogas-mwd-de-j3662.html']);
  });

  it("takes the careers page's links to job pages on its own host, once each", () => {
    const html = `
      <a href="/careers/job/123-nurse">Nurse</a>
      <a href="https://www.example.org/careers/job/123-nurse#apply">Nurse again</a>
      <a href="/careers/job/124-electrician?src=list">Electrician</a>
      <a href="/careers/">This page</a>
      <a href="/careers/job/apply/123">Apply</a>
      <a href="/about">About</a>
      <a href="https://other.org/careers/job/9">Elsewhere</a>
      <a href="/careers/job/benefits.pdf">Benefits</a>`;
    expect(jobLinks(site, html)).toEqual([
      'https://www.example.org/careers/job/123-nurse',
      'https://www.example.org/careers/job/124-electrician?src=list',
    ]);
  });

  it("takes a www sitemap's bare-domain pages, and the other way round", () => {
    const wwwSite = parseEmployerSiteLine('https://www.werkenbijx.nl/sitemap.xml|/vacature/|X')!;
    const xml = '<urlset><url><loc>https://werkenbijx.nl/vacature/1</loc></url><url><loc>https://other.nl/vacature/2</loc></url></urlset>';
    expect(jobLinks(wwwSite, xml)).toEqual(['https://werkenbijx.nl/vacature/1']);
  });

  it('reads a sitemap given as the careers page', () => {
    const sitemapSite = parseEmployerSiteLine('https://jobs.example.org/sitemap.xml|/job/|Example')!;
    const xml = '<urlset><url><loc>https://jobs.example.org/job/1</loc></url><url><loc>https://jobs.example.org/about</loc></url></urlset>';
    expect(jobLinks(sitemapSite, xml)).toEqual(['https://jobs.example.org/job/1']);
  });

  it('starts a run with the sites never tried, then the ones tried longest ago', () => {
    const [a, b, c, d] = ['a', 'b', 'c', 'd'].map((name) => parseEmployerSiteLine(`https://${name}.org/jobs|/job/|${name.toUpperCase()}`)!);
    const order = orderByLastTried([a, b, c, d], { [a.indexUrl]: 300, [b.indexUrl]: 100, [d.indexUrl]: 200 });
    expect(order.map((site) => site.name)).toEqual(['C', 'B', 'D', 'A']);
  });

  it("takes turns between platforms' sites tried equally long ago", () => {
    const sites = ['x.applicantstack.com', 'y.applicantstack.com', 'z.applicantstack.com', 'a.onlyfy.jobs', 'b.onlyfy.jobs', 'www.acme.org']
      .map((host) => parseEmployerSiteLine(`https://${host}/jobs|/job/|${host}`)!);
    expect(orderByLastTried(sites, {}).map((site) => site.name)).toEqual([
      'x.applicantstack.com', 'a.onlyfy.jobs', 'www.acme.org', 'y.applicantstack.com', 'b.onlyfy.jobs', 'z.applicantstack.com',
    ]);
  });

  it("reads a sitemap index's job sitemaps, or all of a few", () => {
    const index = (...urls: string[]) => `<sitemapindex>${urls.map((url) => `<sitemap><loc>${url}</loc></sitemap>`).join('')}</sitemapindex>`;
    expect(sitemapChildren(index('https://a.nl/sitemap.page.xml', 'https://a.nl/sitemap.vacancy.xml'))).toEqual(['https://a.nl/sitemap.vacancy.xml']);
    expect(sitemapChildren(index('https://a.nl/s1.xml', 'https://a.nl/s2.xml'))).toEqual(['https://a.nl/s1.xml', 'https://a.nl/s2.xml']);
    expect(sitemapChildren(index(...Array.from({ length: 9 }, (_, i) => `https://a.nl/s${i}.xml`)))).toEqual([]);
    expect(sitemapChildren('<urlset><url><loc>https://a.nl/job/1</loc></url></urlset>')).toEqual([]);
  });

  it('keeps postings filed below a /search/ path, but not the search page itself', () => {
    const petvet = parseEmployerSiteLine('https://www.example.com/sitemap-jobs.xml|/careers/|Example Vets')!;
    const xml = ['/careers/search/5150209007/', '/careers/search', '/careers/search/?q=nurse']
      .map((path) => `<url><loc>https://www.example.com${path}</loc></url>`).join('');
    expect(jobLinks(petvet, `<urlset>${xml}</urlset>`)).toEqual(['https://www.example.com/careers/search/5150209007/']);
  });

  it('maps the JobPosting a job page carries, under our name for the employer', () => {
    const html = `<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"WebPage"},{"@type":"JobPosting",
      "title":"Maintenance Electrician","datePosted":"2026-09-20","validThrough":"2026-10-20","employmentType":"FULL_TIME",
      "hiringOrganization":{"@type":"Organization","name":"Example Health System, Inc."},
      "jobLocation":{"@type":"Place","address":{"addressLocality":"Tulsa","addressRegion":"OK","addressCountry":"US"}},
      "baseSalary":{"@type":"MonetaryAmount","currency":"USD","value":{"@type":"QuantitativeValue","minValue":28,"maxValue":34,"unitText":"HOUR"}},
      "description":"&lt;p&gt;Keep our hospitals running.&lt;/p&gt;"}]}</script>`;
    const posting = readJobPostingNode(html)!;
    const job = mapEmployerSitePosting(site, 'https://www.example.org/careers/job/124', posting, NOW)!;
    expect(job).toMatchObject({
      title: 'Maintenance Electrician', company: 'Example Health', location: 'Tulsa, OK, US', type: 'Full-time',
      sourceUrl: 'https://www.example.org/careers/job/124', description: '<p>Keep our hospitals running.</p>', tags: ['Employer site'],
    });
    expect(job.posted).toBe('2026-09-20T00:00:00.000Z');
  });

  it('decodes the entities sites leave in JSON-LD text, even escaped twice', () => {
    expect(decodeEntities('Data Specialist &#8211; Day Program')).toBe('Data Specialist – Day Program');
    expect(decodeEntities('Support Associate &amp;amp; Respite &amp;#8211; Buffalo')).toBe('Support Associate & Respite – Buffalo');
    expect(decodeEntities('R&amp;D &unknown; &#x2019;')).toBe('R&D &unknown; ’');
  });

  it('leaves out closed postings, and old ones that give no closing date', () => {
    expect(mapEmployerSitePosting(site, 'https://www.example.org/careers/job/1', { title: 'Closed', validThrough: '2026-09-01' }, NOW)).toBeNull();
    expect(mapEmployerSitePosting(site, 'https://www.example.org/careers/job/2', { title: 'Old', datePosted: '2026-01-02' }, NOW)).toBeNull();
    expect(mapEmployerSitePosting(site, 'https://www.example.org/careers/job/3', { title: 'Open', datePosted: '2026-01-02', validThrough: '2026-12-31' }, NOW)).not.toBeNull();
    expect(mapEmployerSitePosting(site, 'https://www.example.org/careers/job/4', { datePosted: '2026-09-02' }, NOW)).toBeNull();
    expect(mapEmployerSitePosting(site, 'https://www.example.org/careers/job/5', { title: 'Volunteer driver', employmentType: 'VOLUNTEER' }, NOW)?.type).toBe('Volunteer');
  });
});
