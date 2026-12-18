import { describe, expect, it } from 'vitest';
import { insertBoardLines, parseCandidate, parseCandidateFor, phenomCoveredBy, platformRefusal, applyLinksIn } from './BoardValidation.js';

describe('parseCandidate', () => {
  it('reads slugs and named slugs, lowercasing unless the platform is exact', () => {
    expect(parseCandidate('  AcmeCare | Acme Care Homes ')).toEqual({ slug: 'acmecare', name: 'Acme Care Homes' });
    expect(parseCandidate('The-Battery-Network', true)).toEqual({ slug: 'The-Battery-Network' });
    expect(parseCandidate('far.ai', true)).toEqual({ slug: 'far.ai' });
    expect(parseCandidate('eu:ivcevidensia|IVC Evidensia', true)).toEqual({ slug: 'eu:ivcevidensia', name: 'IVC Evidensia' });
  });

  it('skips blanks, comments and junk', () => {
    expect(parseCandidate('')).toBeNull();
    expect(parseCandidate('# added by hand')).toBeNull();
    expect(parseCandidate('https://example.com/x')).toBeNull();
  });
});

describe('parseCandidateFor workday', () => {
  it('reads board lines and myworkdayjobs URLs as tenant|wdN|site slugs', () => {
    expect(parseCandidateFor('workday', 'AAH|WD5|External|Advocate Health')).toEqual({ slug: 'aah|wd5|External', name: 'Advocate Health' });
    expect(parseCandidateFor('workday', 'https://kp.wd5.myworkdayjobs.com/en-US/KPCareers/job/Oakland/Nurse_R123')).toEqual({ slug: 'kp|wd5|KPCareers' });
    expect(parseCandidateFor('workday', 'altru|wd503|Careers')).toEqual({ slug: 'altru|wd503|Careers' });
  });

  it('skips lines without a host and site', () => {
    expect(parseCandidateFor('workday', 'abbott')).toBeNull();
    expect(parseCandidateFor('workday', 'abbott|AbbottCareers')).toBeNull();
    expect(parseCandidateFor('workday', '# note')).toBeNull();
  });

  it('keys added lines by tenant so a listed tenant sorts and dedupes', () => {
    const out = insertBoardLines('aah|wd5|External|Advocate Health\nzeta|wd1|Z\n', [
      { line: 'kp|wd5|KPCareers|Kaiser Permanente', comment: '# k' },
      { line: 'AAH|wd1|Other', comment: '# dup' },
    ]);
    expect(out).toBe('aah|wd5|External|Advocate Health\n# k\nkp|wd5|KPCareers|Kaiser Permanente\nzeta|wd1|Z\n');
    expect(platformRefusal('workday')).toBeNull();
  });
});

describe('parseCandidateFor icims', () => {
  it('reads hosts, host|Name lines and icims.com URLs', () => {
    expect(parseCandidateFor('icims', 'Careers-OneBlood|OneBlood')).toEqual({ slug: 'careers-oneblood', name: 'OneBlood' });
    expect(parseCandidateFor('icims', 'https://careers-oneblood.icims.com/jobs/1234/nurse/job')).toEqual({ slug: 'careers-oneblood' });
    expect(parseCandidateFor('icims', 'careers-oneblood.icims.com')).toEqual({ slug: 'careers-oneblood' });
    expect(platformRefusal('icims')).toBeNull();
  });

  it('refuses staff portals and iCIMS\'s own hosts', () => {
    expect(parseCandidateFor('icims', 'internal-lhs')).toBeNull();
    expect(parseCandidateFor('icims', 'https://www.icims.com/legal')).toBeNull();
    expect(parseCandidateFor('icims', 'bad host')).toBeNull();
  });
});

describe('parseCandidateFor oracle', () => {
  it('reads host|dc|site[|Name] lines and CandidateExperience URLs', () => {
    expect(parseCandidateFor('oracle', 'EBQB|us2|CX|BDO USA')).toEqual({ slug: 'ebqb|us2|CX', name: 'BDO USA' });
    expect(parseCandidateFor('oracle', 'https://ebqb.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001/job/123'))
      .toEqual({ slug: 'ebqb|us2|CX_1001' });
    expect(parseCandidateFor('oracle', 'ebqb.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/sites/CX')).toEqual({ slug: 'ebqb|us2|CX' });
    // A tenant without a data centre in its host (JPMorgan Chase) takes the dc "-".
    expect(parseCandidateFor('oracle', 'https://jpmc.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001/requisitions'))
      .toEqual({ slug: 'jpmc|-|CX_1001' });
    expect(parseCandidateFor('oracle', 'jpmc|-|CX_1001|JPMorgan Chase')).toEqual({ slug: 'jpmc|-|CX_1001', name: 'JPMorgan Chase' });
    expect(platformRefusal('oracle')).toBeNull();
  });

  it('refuses development, test and demo tenants and lines without a site', () => {
    expect(parseCandidateFor('oracle', 'eluq-dev19|us2|CX')).toBeNull();
    expect(parseCandidateFor('oracle', 'eubt|us2|CX')).toBeNull();
    expect(parseCandidateFor('oracle', 'ebqb|us2')).toBeNull();
    expect(parseCandidateFor('oracle', 'https://ebqb.fa.us2.oraclecloud.com/hcmUI/faces/login')).toBeNull();
  });
});

describe('insertBoardLines', () => {
  it('inserts each board under its comment at its sorted place, skipping listed boards', () => {
    const text = 'alpha\ncharlie|Charlie Co\necho\n';
    const out = insertBoardLines(text, [
      { line: 'delta|Delta Health', comment: 'added 2026-10-04 by the agent: test, 3 jobs listed' },
      { line: 'Charlie', comment: '# dup' },
      { line: 'zulu', comment: '# last' },
      { line: '0first', comment: '# first' },
    ]);
    expect(out).toBe('# first\n0first\nalpha\ncharlie|Charlie Co\n# added 2026-10-04 by the agent: test, 3 jobs listed\ndelta|Delta Health\necho\n# last\nzulu\n');
  });

  it('goes above the comment lines that belong to the next board', () => {
    const out = insertBoardLines('alpha\n# note on charlie\ncharlie\n', [{ line: 'bravo', comment: '# b' }]);
    expect(out).toBe('alpha\n# b\nbravo\n# note on charlie\ncharlie\n');
  });
});

describe('parseCandidateFor symplr and brassring', () => {
  it('reads symplr clients from lines and hcshiring.com URLs, refusing symplr\'s own hosts', () => {
    expect(parseCandidateFor('symplr', 'MercyHealth|Mercy Health')).toEqual({ slug: 'mercyhealth', name: 'Mercy Health' });
    expect(parseCandidateFor('symplr', 'https://mercyhealth.hcshiring.com/jobs/123')).toEqual({ slug: 'mercyhealth' });
    expect(parseCandidateFor('symplr', 'www.hcshiring.com')).toBeNull();
    expect(platformRefusal('symplr')).toBeNull();
  });

  it('reads BrassRing partner|site lines and search URLs on the default host only', () => {
    expect(parseCandidateFor('brassring', '26336|5014|Walgreens')).toEqual({ slug: '26336|5014', name: 'Walgreens' });
    expect(parseCandidateFor('brassring', 'https://sjobs.brassring.com/TGnewUI/Search/Home/Home?partnerid=25678&amp;siteid=5196#home'))
      .toEqual({ slug: '25678|5196' });
    expect(parseCandidateFor('brassring', 'https://krb-sjobs.brassring.com/TGnewUI/Search/Home/Home?partnerid=1&siteid=2')).toBeNull();
    expect(parseCandidateFor('brassring', '26336|Walgreens')).toBeNull();
    expect(platformRefusal('brassring')).toBeNull();
  });
});

describe('parseCandidateFor adp-workforcenow and adp-myjobs', () => {
  it('reads career-center cids from lines and recruitment URLs', () => {
    const cid = '57160dee-2b98-4fc8-92d1-9b8fea081f7c';
    expect(parseCandidateFor('adp-workforcenow', `${cid.toUpperCase()}|Acme Health`)).toEqual({ slug: cid, name: 'Acme Health' });
    expect(parseCandidateFor('adp-workforcenow', `https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?ccId=19000101_000001&amp;cid=${cid}&lang=en_US`))
      .toEqual({ slug: cid });
    expect(parseCandidateFor('adp-workforcenow', 'https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html')).toBeNull();
    expect(platformRefusal('adp-workforcenow')).toBeNull();
  });

  it('reads MyJobs sites from lines and myjobs.adp.com URLs, not ADP\'s own pages', () => {
    expect(parseCandidateFor('adp-myjobs', 'acadianhealth|Acadian Health')).toEqual({ slug: 'acadianhealth', name: 'Acadian Health' });
    expect(parseCandidateFor('adp-myjobs', 'https://myjobs.adp.com/acadianhealth/cx/job-listing')).toEqual({ slug: 'acadianhealth' });
    expect(parseCandidateFor('adp-myjobs', 'https://www.adp.com/careers')).toBeNull();
    expect(platformRefusal('adp-myjobs')).toBeNull();
  });
});

describe('HealthcareSource Position Manager sites', () => {
  it('reads client lines and pm.healthcaresource.com/CS/{client} URLs, not the site\'s own paths', () => {
    expect(parseCandidateFor('healthcaresource', 'crouse|Crouse Health')).toEqual({ slug: 'crouse', name: 'Crouse Health' });
    expect(parseCandidateFor('healthcaresource', 'https://pm.healthcaresource.com/CS/Crouse#/search')).toEqual({ slug: 'crouse' });
    expect(parseCandidateFor('healthcaresource', 'https://pm.healthcaresource.com/cs//caromont#/search')).toEqual({ slug: 'caromont' });
    expect(parseCandidateFor('healthcaresource', 'https://pm.healthcaresource.com/CS/Content/images/favicon.ico')).toBeNull();
    expect(parseCandidateFor('healthcaresource', 'https://pm.healthcaresource.com/Onboarding/crouse/#/dashboard')).toBeNull();
    expect(parseCandidateFor('healthcaresource', 'https://pm.healthcaresource.com/CS/emerson_i#/search')).toBeNull();
    expect(platformRefusal('healthcaresource')).toBeNull();
  });
});

describe('AppliTrack school-district sites', () => {
  it('reads district|Name|Place lines and applitrack.com URLs, not Frontline\'s test hosts', () => {
    expect(parseCandidateFor('appliTrack'.toLowerCase(), 'ashland5|Ashland School District|Ashland, Oregon')).toEqual({ slug: 'ashland5', name: 'Ashland School District|Ashland, Oregon' });
    expect(parseCandidateFor('applitrack', 'https://www.applitrack.com/SpringBranchISD/onlineapp/default.aspx?all=1')).toEqual({ slug: 'springbranchisd' });
    expect(parseCandidateFor('applitrack', 'https://qa4.applitrack.com/x/onlineapp/')).toBeNull();
    expect(platformRefusal('applitrack')).toBeNull();
  });
});

describe('isolved career sites', () => {
  it('reads host|Name lines and URLs on isolved\'s domains, not its sitemap hosts', () => {
    const parse = (line: string) => parseCandidateFor('isolvedhire', line);
    expect(parse('12eighteen.isolvedhire.com|1218 Kitchen Group')).toEqual({ slug: '12eighteen.isolvedhire.com', name: '1218 Kitchen Group' });
    expect(parse('https://PaytonCo.applicantpool.com/jobs/')).toEqual({ slug: 'paytonco.applicantpool.com' });
    expect(parse('themooregroup.recruitpro.com')).toEqual({ slug: 'themooregroup.recruitpro.com' });
    expect(parse('feeds.isolvedhire.com')).toBeNull();
    expect(parse('acme.applicantpro.com')).toBeNull();
    expect(parse('# comment')).toBeNull();
  });
});

describe('SuccessFactors career sites', () => {
  it('reads host|Name lines and URLs on the site, refusing the classic portal', () => {
    const parse = (line: string) => parseCandidateFor('successfactors', line);
    expect(parse('careers.vermont.gov|State of Vermont')).toEqual({ slug: 'careers.vermont.gov', name: 'State of Vermont' });
    expect(parse('https://ARCareers.arkansas.gov/search/?q=')).toEqual({ slug: 'arcareers.arkansas.gov' });
    expect(parse('career4.successfactors.com')).toBeNull();
    expect(parse('not a host')).toBeNull();
  });
});

describe('PageUp portals', () => {
  it('reads id/portal/lang lines and careers.pageuppeople.com URLs, refusing internal portals', () => {
    expect(parseCandidateFor('pageup', '873/cw/en-us|The California State University')).toEqual({ slug: '873/cw/en-us', name: 'The California State University' });
    expect(parseCandidateFor('pageup', 'https://careers.pageuppeople.com/674/cw/en-us/listing/')).toEqual({ slug: '674/cw/en-us' });
    expect(parseCandidateFor('pageup', 'https://careers.pageuppeople.com/674/ci/en-us/listing/')).toBeNull();
    expect(platformRefusal('pageup')).toBeNull();
  });
});

describe('Taleo career sections', () => {
  it('reads tenant|portal[|Name] lines, and taleo.net URLs with the standard portal', () => {
    expect(parseCandidateFor('taleo', 'tuhs|101430233|Temple University Health System')).toEqual({ slug: 'tuhs|101430233', name: 'Temple University Health System' });
    expect(parseCandidateFor('taleo', 'https://mdanderson.taleo.net/careersection/MDA_ex/mysubmissions.ftl')).toEqual({ slug: 'mdanderson|101430233' });
    expect(parseCandidateFor('taleo', 'https://www.taleo.net/')).toBeNull();
    expect(parseCandidateFor('taleo', 'tuhs|Temple')).toBeNull();
    expect(platformRefusal('taleo')).toBeNull();
  });
});

describe('Phenom career sites', () => {
  it('reads host|locale[|Name] lines', () => {
    expect(parseCandidateFor('phenom', 'Careers.BJC.org|US/en|BJC HealthCare')).toEqual({ slug: 'careers.bjc.org|us/en', name: 'BJC HealthCare' });
    expect(parseCandidateFor('phenom', 'careers.bjc.org')).toBeNull();
    expect(platformRefusal('phenom')).toBeNull();
  });

  it('adds nothing for a site that applies through boards we scrape, and points to those we don\'t list', () => {
    const lists: Record<string, Set<string>> = { workday: new Set(['bjc', 'sutterhealth']), taleo: new Set(['tuhs']), oracle: new Set(['ibpcjb']) };
    const listed = (platform: string) => lists[platform] ?? new Set<string>();
    expect(phenomCoveredBy('careers.bjc.org|us/en', Array(4).fill('https://bjc.wd1.myworkdayjobs.com/External/job/X_R1'), listed)).toMatch(/which we scrape/);
    expect(phenomCoveredBy('jobs.sutterhealth.org|us/en', ['https://wd1.myworkdaysite.com/recruiting/sutterhealth/SH/job/X_R1'], listed)).toMatch(/which we scrape/);
    expect(phenomCoveredBy('careers.templehealth.org|us/en', ['https://tuhs.taleo.net/careersection/2/jobdetail.ftl?job=1'], listed)).toMatch(/taleo tuhs, which we scrape/);
    expect(phenomCoveredBy('jobs.ascension.org|us/en', ['https://ibpcjb.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1004/job/1'], listed)).toMatch(/which we scrape/);
    expect(phenomCoveredBy('careers.x.org|us/en', ['https://wd5.myworkdaysite.com/recruiting/x_health/External/job/A_R1'], listed)).toMatch(/check workday x-health there instead/);
    expect(phenomCoveredBy('jobs.jacksonhealth.org|us/en', ['https://css-f76fc6enwqtkl6kq-prd.inforcloudsuite.com:443/hcm/Jobs'], listed)).toBeNull();
    expect(phenomCoveredBy('careers.ecuhealth.org|us/en', [], listed)).toBeNull();
    expect(phenomCoveredBy('careers.baptisthealth.net|us/en', [], listed)).toBe('listed in PhenomAPI.ts');
  });
});

describe('platformRefusal', () => {
  it('accepts platforms with a terms review and refuses unknown or blocked ones', () => {
    expect(platformRefusal('greenhouse')).toBeNull();
    expect(platformRefusal('bamboo')).toMatch(/no board check/);
  });
});

describe('Cornerstone career sites', () => {
  it('reads tenant|siteId[|Name] lines and csod.com URLs, site 1 when a URL names none', () => {
    expect(parseCandidateFor('cornerstone', 'henkel|1|Henkel')).toEqual({ slug: 'henkel|1', name: 'Henkel' });
    expect(parseCandidateFor('cornerstone', 'UHS|3')).toEqual({ slug: 'uhs|3' });
    expect(parseCandidateFor('cornerstone', 'acme.csod.com')).toEqual({ slug: 'acme|1' });
    expect(parseCandidateFor('cornerstone', 'https://acme.csod.com/ux/ats/careersite/4/home?c=acme')).toEqual({ slug: 'acme|4' });
  });

  it('refuses Cornerstone\'s own hosts and lines without a site', () => {
    expect(parseCandidateFor('cornerstone', 'www.csod.com')).toBeNull();
    expect(parseCandidateFor('cornerstone', 'pilot|1')).toBeNull();
    expect(parseCandidateFor('cornerstone', 'henkel')).toBeNull();
    expect(parseCandidateFor('cornerstone', 'henkel|x|Henkel')).toBeNull();
  });
});

describe('apply links on a job page', () => {
  it('finds links into platforms we scrape, each once', () => {
    const html = '<a href="https://cigna.wd5.myworkdayjobs.com/cignacareers/job/Remote/Analyst_26008888/apply">Apply</a>'
      + '<a href="https://cigna.wd5.myworkdayjobs.com/cignacareers/job/Remote/Analyst_26008888/apply">Apply now</a>'
      + '<a href="https://www.linkedin.com/company/cigna">LinkedIn</a><a href="https://lbrands.taleo.net/careersection/2_BBW_HRL/jobapply.ftl?lang=en&amp;job=05AEP">Apply</a>';
    expect(applyLinksIn(html)).toEqual([
      'https://cigna.wd5.myworkdayjobs.com/cignacareers/job/Remote/Analyst_26008888/apply',
      'https://lbrands.taleo.net/careersection/2_BBW_HRL/jobapply.ftl?lang=en&job=05AEP',
    ]);
  });
});
