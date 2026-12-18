import { describe, expect, it } from 'vitest';
import { icimsNamedEmployers, isForwardingSearchPage, isPublicIcimsHost, parseIcimsEmployer, parseIcimsSitemap } from './ICimsAPI.js';

describe('iCIMS portals', () => {
  it('skips portals for an employer\'s own staff', () => {
    expect(isPublicIcimsHost('careers-novanthealth')).toBe(true);
    expect(isPublicIcimsHost('external-novanthealth')).toBe(true);
    expect(isPublicIcimsHost('internal-novanthealth')).toBe(false);
    expect(isPublicIcimsHost('employees-wakemed')).toBe(false);
    expect(isPublicIcimsHost('employee-acme')).toBe(false);
    expect(isPublicIcimsHost('newhire-brookdalecc')).toBe(false);
    expect(isPublicIcimsHost('studentemployment-stthomas')).toBe(false);
    expect(isPublicIcimsHost('staffinternal-stthomas')).toBe(false);
    expect(isPublicIcimsHost('cdn02')).toBe(false);
    expect(isPublicIcimsHost('workforce-usu')).toBe(true);
    // "internalmedicine" is a word, not a prefix.
    expect(isPublicIcimsHost('internalmedicine')).toBe(true);
  });

  it('reads employer names from host|name lines', () => {
    const names = icimsNamedEmployers(['careers-wakemed|WakeMed Health', 'https://jobs-ufhealth.icims.com/jobs|UF Health', 'lhs']);
    expect(names.get('careers-wakemed')).toBe('WakeMed Health');
    expect(names.get('jobs-ufhealth')).toBe('UF Health');
    expect(names.has('lhs')).toBe(false);
  });

  it('reads the employer from the page title, and from the host when the title names only the site', () => {
    expect(parseIcimsEmployer('<title>Job Listings at Cook Group</title>', 'careers-cookgroup')).toBe('Cook Group');
    expect(parseIcimsEmployer('<title>Search Jobs | Careers at Careers</title>', 'careers-daytonfreight')).not.toBe('Careers');
  });

  it('tells a search page that only sends the visitor to another site from one that lists jobs', () => {
    // CommonSpirit's board, 2026-10-10: 156 bytes, nothing but the redirect.
    expect(isForwardingSearchPage(`<script type="text/javascript">
window.top.location.href = 'https:\\/\\/www.commonspirit.careers\\/search-jobs';
</script>`)).toBe(true);
    expect(isForwardingSearchPage('<ul><li class="iCIMS_JobCardItem">...</li></ul><script>window.top.location.href = \'x\'</script>')).toBe(false);
    expect(isForwardingSearchPage('<html><body>No jobs found</body></html>')).toBe(false);
  });

  it('reads the board\'s own job pages from its sitemap', () => {
    const xml = `<?xml version='1.0' encoding='utf-8'?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://careers-commonspirit.icims.com/jobs/search</loc></url>
<url><loc>https://careers-commonspirit.icims.com/jobs/492774/patient-access-representative/job</loc><lastmod>2026-10-10T00:49:14-04:00</lastmod></url>
<url><loc>https://careers-commonspirit.icims.com/jobs/492774/patient-access-representative/job</loc></url>
<url><loc>https://careers-other.icims.com/jobs/1/nurse/job</loc></url>
<url><loc>https://careers-commonspirit.icims.com/jobs/496750/cardiovascular-or-nurse/job</loc></url>
</urlset>`;
    expect(parseIcimsSitemap(xml, 'careers-commonspirit')).toEqual([
      'https://careers-commonspirit.icims.com/jobs/492774/patient-access-representative/job',
      'https://careers-commonspirit.icims.com/jobs/496750/cardiovascular-or-nurse/job',
    ]);
  });
});
