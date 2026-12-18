import { describe, expect, it } from 'vitest';
import { boardLeadsIn, careersLinksIn, phenomLead, siteRoot, rmkLead } from './CareersFinder.js';

describe('boardLeadsIn regions', () => {
  it("writes Lever's EU boards as eu:slug and Teamtailor's North America boards as slug.na", () => {
    const html = `
      <a href="https://jobs.eu.lever.co/ivcevidensia/0d1e">x</a>
      <a href="https://jobs.lever.co/palantir">x</a>
      <a href="https://saluddigna.na.teamtailor.com/jobs">x</a>
      <a href="https://careers.na.teamtailor.com/">x</a>
      <a href="https://helpinghands.teamtailor.com/jobs">x</a>`;
    expect(boardLeadsIn(html).leads).toEqual([
      { platform: 'lever', line: 'eu:ivcevidensia' },
      { platform: 'lever', line: 'palantir' },
      { platform: 'teamtailor', line: 'saluddigna.na' },
      { platform: 'teamtailor', line: 'helpinghands' },
    ]);
  });
});

describe('boardLeadsIn', () => {
  it('reads board links per platform, once each, and skips the platforms\' own pages', () => {
    const html = `
      <a href="https://boards.greenhouse.io/acmecharity/jobs/123">x</a>
      <a href="https://boards.greenhouse.io/acmecharity">x</a>
      <a href="https://careers.teamtailor.com/">x</a>
      <a href="https://helpinghands.teamtailor.com/jobs">x</a>
      <a href="https://nhs-trust.wd3.myworkdayjobs.com/en-GB/External_Careers/job/x">x</a>
      <a href="https://wd5.myworkdayjobs.com/wday/cxs/x">x</a>
      <a href="https://apply.workable.com/j/ABC123">x</a>
      <a href="/out?to=https%3A%2F%2Fcareers-acme.icims.com%2Fjobs">x</a>
      <a href="https://internal-acme.icims.com/jobs">x</a>
      <a href="https://www.icims.com/">x</a>
      <a href="https://acme.jobvite.com/">x</a>
      <a href="https://ebqb.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/requisitions">x</a>
      <a href="https://eluq-dev19.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX/requisitions">x</a>
      <a href="https://stlukes.hcshiring.com/jobs">x</a>
      <a href="https://sjobs.brassring.com/TGnewUI/Search/Home/Home?partnerid=25678&amp;siteid=5196">x</a>
      <a href="https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?cid=57160dee-2b98-4fc8-92d1-9b8fea081f7c&amp;ccId=19000101_000001">x</a>
      <a href="https://myjobs.adp.com/acadianhealth/cx/job-listing">x</a>
      <a href="https://www.applitrack.com/ashland5/onlineapp/default.aspx?all=1">x</a>
      <a href="https://qa4.applitrack.com/test/onlineapp/">x</a>`;
    const { leads, otherAts } = boardLeadsIn(html);
    expect(leads).toEqual([
      { platform: 'greenhouse', line: 'acmecharity' },
      { platform: 'teamtailor', line: 'helpinghands' },
      { platform: 'workday', line: 'nhs-trust|wd3|External_Careers' },
      { platform: 'icims', line: 'careers-acme' },
      { platform: 'symplr', line: 'stlukes' },
      { platform: 'brassring', line: '25678|5196' },
      { platform: 'applitrack', line: 'ashland5' },
      { platform: 'adp-workforcenow', line: '57160dee-2b98-4fc8-92d1-9b8fea081f7c' },
      { platform: 'adp-myjobs', line: 'acadianhealth' },
      { platform: 'oracle', line: 'ebqb|us2|CX_1' },
    ]);
    expect(otherAts).toEqual(['acme.jobvite.com', 'ebqb.fa.us2.oraclecloud.com', 'eluq-dev19.fa.us2.oraclecloud.com', 'stlukes.hcshiring.com', 'sjobs.brassring.com', 'workforcenow.adp.com', 'myjobs.adp.com', 'www.applitrack.com', 'qa4.applitrack.com']);
  });

  it('reads a page holding one long run of letters and digits in time (inwoodacademy.org: a 638k-character blob)', () => {
    const blob = 'Ab3-'.repeat(150_000);
    const html = `<img src="data:x,${blob}"><a href="https://acme.breezy.hr">Jobs</a> https://acme.wd5.myworkdayjobs.com/External ${blob}`;
    const start = Date.now();
    const { leads } = boardLeadsIn(html);
    expect(Date.now() - start).toBeLessThan(2_000);
    expect(leads).toEqual([{ platform: 'breezy', line: 'acme' }, { platform: 'workday', line: 'acme|wd5|External' }]);
  });

  it('skips the hosts\' robots.txt and sitemap URLs (as the Common Crawl index lists them)', () => {
    const urls = ['https://jobs.lever.co/robots.txt', 'https://boards.greenhouse.io/robots.txt', 'https://jobs.ashbyhq.com/sitemap.xml',
      'https://apply.workable.com/robots.txt', 'https://jobs.lever.co/robotsinc/abc', 'https://jobs.ashbyhq.com/browse.ai'].join('\n');
    expect(boardLeadsIn(urls).leads).toEqual([
      { platform: 'lever', line: 'robotsinc' },
      { platform: 'ashby', line: 'browse.ai' },
    ]);
  });
});

describe('careersLinksIn', () => {
  it('keeps careers-looking links, same site first, and drops documents and social sites', () => {
    const html = `
      <a href="https://jobs.example-recruiter.com/charity">Current vacancies</a>
      <a href="/about">About us</a>
      <a href="/work-for-us/">Work for us</a>
      <a href="/files/jobs.pdf">Job pack</a>
      <a href="https://www.linkedin.com/company/x/jobs">Jobs</a>
      <a href="https://careers.charity.org.uk/">Explore</a>`;
    expect(careersLinksIn(html, 'https://www.charity.org.uk/')).toEqual([
      'https://www.charity.org.uk/work-for-us/',
      'https://careers.charity.org.uk/',
      'https://jobs.example-recruiter.com/charity',
    ]);
  });
});

describe('phenomLead', () => {
  it('reads a Phenom careers page\'s host and locale', () => {
    const page = '<script src="https://cdn.phenompeople.com/CareerConnectResources/x.js"></script>';
    expect(phenomLead(page, 'https://careers.bjc.org/us/en/home')).toBe('careers.bjc.org|us/en');
    expect(phenomLead(`${page}<script>phApp = {"locale":"en_us"}</script>`, 'https://jobs.example.org/')).toBe('jobs.example.org|us/en');
    expect(phenomLead('<html>no phenom</html>', 'https://careers.bjc.org/us/en/home')).toBeNull();
  });
});

describe('careersLinksIn with malformed percent-encoding', () => {
  it('reads a page of anchors never closed in time', () => {
    const html = '<a href="/x">'.repeat(20_000) + 'filler '.repeat(100_000);
    const start = Date.now();
    expect(careersLinksIn(html, 'https://example.org/')).toEqual([]);
    expect(Date.now() - start).toBeLessThan(2_000);
  });

  it('keeps going past a link it can\'t decode', () => {
    const html = '<a href="/programs/100%-online">Online</a><a href="/careers">Careers</a><a href="/jobs/%E0%A4%A">Jobs</a>';
    expect(careersLinksIn(html, 'https://college.edu/')).toEqual(['https://college.edu/careers', 'https://college.edu/jobs/%E0%A4%A']);
  });
});

describe('siteRoot', () => {
  it('keeps two-level suffixes whole', () => {
    expect(siteRoot('jobs.barnardos.org.uk')).toBe('barnardos.org.uk');
    expect(siteRoot('www.example.com')).toBe('example.com');
  });

  it('takes a SuccessFactors RMK site on the employer\'s own domain for a lead (careers.cintas.com)', () => {
    const page = '<link href="https://rmkcdn.successfactors.com/84a4ef3e/main.css"><a href="/search/?q=">Search jobs</a>';
    expect(rmkLead(page, 'https://careers.cintas.com/')).toBe('careers.cintas.com');
    expect(rmkLead('<a href="https://careers.cintas.com/search/?q=&locationsearch=">Jobs</a><script src="https://rmkcdn.successfactors.com/x.js"></script>', 'https://careers.cintas.com/go/x')).toBe('careers.cintas.com');
    // Assets alone, or a search on another host, aren't a site of its own.
    expect(rmkLead('<link href="https://rmkcdn.successfactors.com/a.css">', 'https://www.example.com/careers')).toBeNull();
    expect(rmkLead('<script src="https://rmkcdn.successfactors.com/a.js"></script><a href="https://jobs.other.com/search/?q=">x</a>', 'https://www.example.com/')).toBeNull();
    expect(rmkLead('<a href="/search/?q=">Search</a>', 'https://www.example.com/')).toBeNull();
  });
});

