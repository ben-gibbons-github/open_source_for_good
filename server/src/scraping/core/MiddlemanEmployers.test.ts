import { describe, expect, it } from 'vitest';
import type { ScrapedJob } from './ScrapedJob.js';
import { isAgencysOwnRole, markMiddlemanEmployers, middlemanFor, middlemanFreeJob, namedEmployer, parseMiddlemen, refiledMiddlemanJob } from './MiddlemanEmployers.js';
import { UNNAMED_EMPLOYER } from './UnnamedEmployer.js';

const LIST = parseMiddlemen([
  '# comment',
  'Jobgether | board   # remote-job matching platform',
  'Appcastenterprise | board | Reed   # an ad platform: the ads are employers\' own',
  'Robert Half | agency',
  'ADECCO FRANCE | agency | EURES',
  'Broken line without a kind',
].join('\n'));

function job(company: string, name: string, description: string): ScrapedJob {
  return {
    name, company_name: company, location: 'London', remote: 'Unknown', location_lat: 0, location_lon: 0, description, type: 'Full-time',
    source: 'Test', source_url: `https://example.org/${encodeURIComponent(name)}`, posted: '2026-10-01', impact_number: 0, audit_number: 0,
    audit_text: '', tags: [], meta: ['visa sponsorship'],
  };
}

describe('middlemen', () => {
  it('reads the list, matching names ignoring case and punctuation, and a line limited to one source', () => {
    expect(LIST.size).toBe(4);
    expect(middlemanFor('Lever', 'JOBGETHER', LIST)?.kind).toBe('board');
    expect(middlemanFor('Adzuna', 'Robert-Half', LIST)?.kind).toBe('agency');
    expect(middlemanFor('Reed', 'Appcastenterprise', LIST)?.kind).toBe('board');
    expect(middlemanFor('Adzuna', 'Appcastenterprise', LIST)).toBeNull();
    expect(middlemanFor('EURES', 'Adecco France', LIST)?.name).toBe('ADECCO FRANCE');
    expect(middlemanFor('Workday', 'Acme Corp', LIST)).toBeNull();
  });

  it("files an ad platform's job under the employer the ad names twice, and a job board's unnamed one under no employer", () => {
    const bae = job('Appcastenterprise', 'Lead Software Engineer', 'Location: Various locations across the UK. Who we are: Join BAE Systems and you’ll be part of something bigger. At BAE Systems we value diversity.');
    const moved = middlemanFreeJob('Reed', bae, LIST);
    expect(moved.company_name).toBe('BAE Systems');
    expect(moved.meta).toEqual(['visa sponsorship', ['posted_via', 'Appcastenterprise']]);
    const jobgether = job('Jobgether', 'Content Editor', 'How Jobgether works: our system shares the shortlist directly with the hiring company. This position is posted by Jobgether on behalf of a partner company.');
    // An ad that names no employer stays under the middleman (the user's call); a feed's has no name to show.
    expect(middlemanFreeJob('Lever', jobgether, LIST)).toBe(jobgether);
    const feeds = parseMiddlemen('Dynamics ATS | feed');
    expect(middlemanFreeJob('Jooble', job('Dynamics ATS', 'Maintenance Associate', 'Maintain the plant.'), feeds).company_name).toBe(UNNAMED_EMPLOYER);
    // Not listed: the same job.
    const own = job('Acme Corp', 'Engineer', 'Join Acme Corp and build things. Acme Corp is great.');
    expect(middlemanFreeJob('Lever', own, LIST)).toBe(own);
  });

  it('needs a name stated plainly: a labelled field, or a phrase whose name the ad repeats; never a stock phrase or the middleman', () => {
    const middleman = { name: 'Appcastenterprise', kind: 'board' as const };
    expect(namedEmployer('Company: Thames Water\nWe are looking for an engineer.', middleman, LIST)).toBe('Thames Water');
    expect(namedEmployer('Join Thames Water and help. We are hiring.', middleman, LIST)).toBe('');
    expect(namedEmployer('At Thames Water, we keep taps running. Thames Water is an equal opportunity employer.', middleman, LIST)).toBe('Thames Water');
    expect(namedEmployer('Join Our Team today! Our Team is the best.', middleman, LIST)).toBe('');
    expect(namedEmployer('Join Jobgether, and Jobgether will match you.', middleman, LIST)).toBe('');
    expect(namedEmployer('<p>At <b>Sky</b>, we make TV. Sky is an equal opportunity employer.</p>', middleman, LIST)).toBe('Sky');
  });

  it("keeps an agency's own recruiting and sales roles, but not a recruiting role it fills for a client", () => {
    const own = job('Robert Half', 'Recruiter', 'Grow your career with us: you will place accounting talent with businesses across the city.');
    expect(isAgencysOwnRole(own)).toBe(true);
    expect(middlemanFreeJob('Adzuna', own, LIST)).toBe(own);
    const forClient = job('Robert Half', 'Recruiter', 'Our client, a fast-growing hospital group, is hiring a recruiter on a 6 month contract. Join St Mary Hospital today. St Mary Hospital is an equal opportunity employer.');
    expect(middlemanFreeJob('Adzuna', forClient, LIST).company_name).toBe('St Mary Hospital');
    const placement = job('Robert Half', 'Procurement Specialist', 'We are looking for a Procurement Specialist to join our team in New York in a contract capacity.');
    expect(middlemanFreeJob('Adzuna', placement, LIST)).toBe(placement);
    expect(isAgencysOwnRole(job('ADECCO FRANCE', 'Chargé de recrutement', 'Pour notre client, une PME...'))).toBe(false);
  });
});

describe('middlemen by source and by name', () => {
  const list = parseMiddlemen(['Randstad | agency | !Workday', 'Jobgether | board'].join('\n'));
  it('leaves an agency its own career site with "!Source", and takes it out everywhere else', () => {
    expect(middlemanFor('Workday', 'Randstad', list)).toBeNull();
    expect(middlemanFor('Adzuna', 'Randstad', list)?.kind).toBe('agency');
  });
  it('counts a name with a staffing word as an agency, but not a public body or an institution', () => {
    expect(middlemanFor('Reed', 'Platinum Recruitment Group', list)?.kind).toBe('agency');
    expect(middlemanFor('EURES', 'TOMA INTERIM MONTBRISON', list)?.kind).toBe('agency');
    expect(middlemanFor('Adzuna', 'Rural Staffing Services', list)?.name).toBe('Rural Staffing Services');
    expect(middlemanFor('USAJobs', 'U.S. Army 1st Medical Recruiting Battalion', list)).toBeNull();
    expect(middlemanFor('Workday', 'State of Wisconsin Division of Personnel Management', list)).toBeNull();
    expect(middlemanFor('Jooble', 'Risk Placement Services', list)).toBeNull();
    expect(middlemanFor('Workday', 'Mastercard', list)).toBeNull();
  });
});

describe('the job tile\'s badge', () => {
  const list = parseMiddlemen(['Randstad | agency | !Workday', 'Jobgether | board', 'Dynamics ATS | feed', 'Sylvania | feed | Jooble'].join('\n'));
  it('marks a job shown under a staffing agency or job board, by its source, and nothing else', () => {
    const entries = [
      { job: job('Randstad', 'Warehouse Operative', 'For our client.'), componentName: 'Adzuna' },
      { job: job('Randstad', 'Recruiter', 'Join our team.'), componentName: 'Workday' },
      { job: job('Jobgether', 'Account Executive', 'A partner company.'), componentName: 'Lever' },
      { job: job('Platinum Recruitment Group', 'Chef', 'Our client.'), componentName: 'Reed' },
      { job: job('Dynamics ATS', 'Engineer', 'An ad.'), componentName: 'Jooble' },
      { job: job('Sylvania', 'Teacher', 'A school.'), componentName: 'SchoolSpring' },
      { job: job(UNNAMED_EMPLOYER, 'Nurse', 'A ward nurse.'), componentName: 'Jooble' },
      { job: job('Jobgether', 'Analyst', 'A partner company.'), componentName: undefined },
    ];
    markMiddlemanEmployers(entries, list);
    expect(entries.map(({ job }) => job.middleman)).toEqual(['agency', undefined, 'board', 'agency', undefined, undefined, undefined, undefined]);
  });
});

describe('what an ad names', () => {
  const list = parseMiddlemen(['Pulse Healthcare | agency', 'Aya Healthcare | agency', 'Uptalent.io | agency', 'ATOMS Careers page | board', 'Appcastenterprise | board'].join('\n'));
  it("never takes the agency's own name, hiring software, a fragment or a field label for the employer", () => {
    expect(namedEmployer('Join Pulse and make a difference. Pulse is an equal opportunity employer.', list.get('pulse healthcare')![0], list)).toBe('');
    expect(namedEmployer('At Aya, we place nurses. Aya is an equal opportunity employer.', list.get('aya healthcare')![0], list)).toBe('');
    expect(namedEmployer('Company: Uptalent.io Location: Remote', list.get('uptalent io')![0], list)).toBe('');
    expect(namedEmployer('Join Lever, the hiring platform. Lever is great.', list.get('atoms careers page')![0], list)).toBe('');
    expect(namedEmployer('Join Worldwide and grow. Worldwide is an equal opportunity employer.', list.get('appcastenterprise')![0], list)).toBe('');
    expect(namedEmployer('Company: Royal Mail Location: Leeds', list.get('appcastenterprise')![0], list)).toBe('Royal Mail');
    // A client named after the agency's own words, and a name that only starts with a generic word, are the employer's.
    expect(namedEmployer('Company: Royal Mail', { name: 'Pertemps Royal Mail', kind: 'agency' }, list)).toBe('Royal Mail');
    expect(namedEmployer('Join Worldwide Clinical Trials as a CRA. Worldwide Clinical Trials is an equal opportunity employer.', list.get('appcastenterprise')![0], list)).toBe('Worldwide Clinical Trials');
  });
  it('files a job moved earlier again under the current rules, or back under its name when its middleman is no longer listed', () => {
    const moved = { ...job('Pulse', 'Nurse', 'Join Pulse and make a difference. Pulse is an equal opportunity employer.'), meta: [['posted_via', 'Pulse Healthcare']] } as ScrapedJob;
    // Moved under its own agency's short name by the first rules: back under the agency, untagged.
    const back = refiledMiddlemanJob('Adzuna', moved, list);
    expect(back.company_name).toBe('Pulse Healthcare');
    expect(back.meta).toEqual([]);
    const unnamed = { ...job(UNNAMED_EMPLOYER, 'Nurse', 'A ward nurse.'), meta: [['posted_via', 'Aya Healthcare']] } as ScrapedJob;
    expect(refiledMiddlemanJob('Adzuna', unnamed, list).company_name).toBe('Aya Healthcare');
    const unlisted = { ...job(UNNAMED_EMPLOYER, 'Nurse', 'A ward nurse.'), meta: [['posted_via', 'Some Clinic']] } as ScrapedJob;
    const restored = refiledMiddlemanJob('Adzuna', unlisted, list);
    expect(restored.company_name).toBe('Some Clinic');
    expect(restored.meta).toEqual([]);
    const plain = job('Acme', 'Engineer', 'Build things.');
    expect(refiledMiddlemanJob('Adzuna', plain, list)).toBe(plain);
  });
});
