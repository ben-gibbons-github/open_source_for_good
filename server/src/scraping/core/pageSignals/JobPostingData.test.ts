import { describe, expect, it } from 'vitest';
import { readJobPostingData } from './JobPostingData.js';
import { jobPostingMarkupIndex } from './PageDirectives.js';

describe('JobPosting structured data', () => {
  it("reads the hiring organisation's name, website and the posting's description", () => {
    // Breezy's shape (2026-09-28), plus a description.
    const html = `<head><script type="application/ld+json">{"@context":"https://schema.org","@type":"WebSite","name":"x"}</script>
      <script type="application/ld+json">{"@context":"http://schema.org","@type":"JobPosting","title":"Field Marketing Specialist",
      "description":"&lt;p&gt;About us&lt;/p&gt;","hiringOrganization":{"@type":"Organization","name":"1001","logo":null,"sameAs":"https://1001.breezy.hr"}}</script></head>`;
    expect(readJobPostingData(html)).toEqual({ organizationName: '1001', organizationUrls: ['https://1001.breezy.hr'], description: '&lt;p&gt;About us&lt;/p&gt;' });
  });

  it('finds the posting inside a @graph, with the organisation given as a name or with several links', () => {
    const graph = '<script type=application/ld+json>{"@graph":[{"@type":"Organization"},{"@type":["JobPosting"],"hiringOrganization":{"name":"Children’s Hospital of Orange County","sameAs":["https://choc.org","not a url"],"url":"https://www.choc.org/"}}]}</script>';
    expect(readJobPostingData(graph)).toMatchObject({ organizationName: 'Children’s Hospital of Orange County', organizationUrls: ['https://choc.org', 'https://www.choc.org/'] });
    expect(readJobPostingData('<script type="application/ld+json">{"@type":"JobPosting","hiringOrganization":"Acme"}</script>')?.organizationName).toBe('Acme');
  });

  it('skips pages without it, or whose JSON is cut off', () => {
    expect(readJobPostingData('<html><head></head></html>')).toBeNull();
    expect(readJobPostingData('<script type="application/ld+json">{"@type":"JobPosting","hiringOrganization":{"name":"Ac')).toBeNull();
  });

  it('knows where the markup starts, so a page is read to the end of that script and no further', () => {
    const html = '<script>var a=1;</script><script type="application/ld+json">{"@type": "JobPosting"}</script>';
    expect(jobPostingMarkupIndex(html)).toBe(html.indexOf('"@type"'));
    expect(jobPostingMarkupIndex('<p>no markup</p>')).toBe(-1);
  });
});

describe('JobPosting microdata (SuccessFactors career sites, 2026-10-06)', () => {
  it("reads the posting's title and its whole description, nested elements included", async () => {
    const { readJobPostingMicrodata } = await import('./JobPostingData.js');
    const html = '<div itemscope itemtype="http://schema.org/JobPosting"><meta itemprop="hiringOrganization" content="DTE Energy">'
      + '<span itemprop="title" class="t">Wind Technician - L223</span>'
      + '<span itemprop="description" class="d"><span class="jobdescription"><p>DTE is one of the largest energy companies.</p>'
      + '<span>Duties: climb and service turbines.</span></span></span><span>Apply now</span></div>';
    expect(readJobPostingMicrodata(html)).toEqual({
      title: 'Wind Technician - L223',
      description: '<span class="jobdescription"><p>DTE is one of the largest energy companies.</p><span>Duties: climb and service turbines.</span></span>',
    });
    expect(readJobPostingMicrodata('<div itemscope itemtype="https://schema.org/JobPosting"><meta itemprop="description" content="Short text"></div>'))
      .toEqual({ title: '', description: 'Short text' });
    expect(readJobPostingMicrodata('<span itemprop="description">No posting scope</span>')).toBeNull();
  });

  it("reads a long page's microdata in time linear in its length (2026-10-06: a script's '<'s took 33 s a megabyte)", async () => {
    const { readJobPostingMicrodata } = await import('./JobPostingData.js');
    const script = `<script>${'if(a<b){c()}for(i=0;i<a.length;i++){}'.repeat(30_000)}</script>`;
    const page = (tail: string) => `<div itemscope itemtype="https://schema.org/JobPosting"><h1 itemprop="title">Nurse</h1>${script}${tail}</div>`;
    const start = performance.now();
    expect(readJobPostingMicrodata(page('<span itemprop="description">Care for patients.</span>'))).toEqual({ title: 'Nurse', description: 'Care for patients.' });
    expect(readJobPostingMicrodata(page(''))).toBeNull();
    expect(performance.now() - start).toBeLessThan(1_000);
  });
});
