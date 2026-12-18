import { describe, expect, it } from 'vitest';
import { extractJobPosting, mapNycPosting, nycAgency, nycLocation, parseNycSitemap } from './NycCityJobsAPI.js';

const PAGE = `<html><head><script type="application/ld+json">{"@context":"http://schema.org","@type":"JobPosting",
"url":"https://cityjobs.nyc.gov/job/program-manager-in-manhattan-jid-16750","title":"Program Manager",
"description":"<p>DYCD invests in community programs.</p>","datePosted":"2026-09-10T11:02:09+00:00",
"employmentType":["Full-time"],"jobBenefits":"$62,868.00 – $72,298.00",
"jobLocation":[{"@type":"Place","address":{"@type":"PostalAddress","addressLocality":"MANHATTAN"}}]}</script></head>
<body><ol><li class="Agency-wrapper">
    <label class="Agency">
        Agency:
    </label>
    DEPT OF YOUTH &amp; COMM DEV SRVS
</li><script>document.body.className += " agency-x";</script></ol></body></html>`;

describe('NYC city jobs', () => {
  it('reads the vacancies sitemap', () => {
    const xml = '<urlset><url><loc>https://cityjobs.nyc.gov/job/program-manager-in-manhattan-jid-16750</loc><lastmod>2026-09-17T11:06:50Z</lastmod></url></urlset>';
    expect(parseNycSitemap(xml)).toEqual([{ url: 'https://cityjobs.nyc.gov/job/program-manager-in-manhattan-jid-16750', lastmod: '2026-09-17T11:06:50Z' }]);
  });

  it('maps a job page: agency as the employer, the borough, the posted pay', () => {
    const posting = extractJobPosting(PAGE)!;
    expect(nycAgency(PAGE)).toBe('Dept of Youth & Comm Dev Srvs');
    const job = mapNycPosting('https://cityjobs.nyc.gov/job/x', posting, nycAgency(PAGE))!;
    expect(job).toMatchObject({
      title: 'Program Manager',
      company: 'NYC Dept of Youth & Comm Dev Srvs',
      location: 'Manhattan, New York, NY, United States',
      type: 'Full-time',
      sourceUrl: 'https://cityjobs.nyc.gov/job/program-manager-in-manhattan-jid-16750',
      salaryMin: 62868,
      salaryMax: 72298,
    });
    expect(nycLocation('NYC ALL BOROS')).toBe('New York, NY, United States');
    expect(nycAgency('<label class="Agency">Agency:</label> HRA/DEPT OF SOCIAL SERVICES <')).toBe('HRA/Dept of Social Services');
    expect(nycAgency('<label class="Agency">Agency:</label> ADMIN FOR CHILDREN&#x27;S SVCS <')).toBe("Admin for Children's Svcs");
  });
});
