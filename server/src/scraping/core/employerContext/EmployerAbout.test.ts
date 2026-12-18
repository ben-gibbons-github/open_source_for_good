import { describe, expect, it } from 'vitest';
import { ABOUT_EXCERPT_CHARS, aboutEmployerExcerpt, domainsInText, employerWebsite, registrableDomain } from './EmployerAbout.js';

// Shapes of the ads we store (read 2026-09-28): Lever's plain text, Greenhouse's HTML.
describe("what an ad says about its employer", () => {
  it('takes the paragraph under an "About <employer>" heading, even run into one line', () => {
    const ad = 'About The Engine The Engine supports Tough Tech founders working to solve the world’s most pressing challenges in climate, health, and advanced systems. We do this through founder programs.\n\nAbout the Role We are hiring a Front Desk Operations Associate.';
    expect(aboutEmployerExcerpt(ad, 'The Engine')).toBe('The Engine supports Tough Tech founders working to solve the world’s most pressing challenges in climate, health, and advanced systems. We do this through founder programs.');
  });

  it('reads "About us" and "Who we are" headings in HTML, and stops before the job', () => {
    const ad = '<h2>About us</h2><p>Arcadia is dedicated to happier, healthier days for all. Our platform transforms complex, diverse data into a unified foundation for health.</p><h2>About the role</h2><p>You will lead sales.</p>';
    expect(aboutEmployerExcerpt(ad, 'Arcadia')).toBe('Arcadia is dedicated to happier, healthier days for all. Our platform transforms complex, diverse data into a unified foundation for health.');
    expect(aboutEmployerExcerpt('<p><strong>Who we are:</strong> Field Nation brings companies and service professionals together through an integrated platform.</p>', 'Field Nation'))
      .toBe('Field Nation brings companies and service professionals together through an integrated platform.');
  });

  it('otherwise finds the sentences that name the employer and say what it is', () => {
    const ad = 'Account Manager, Manila. RISE is on a mission to accelerate internet for the Philippines by providing excellent services to our business partners. The Account Manager pursues new business.';
    expect(aboutEmployerExcerpt(ad, 'RISE (rise.ph)')).toBe('RISE is on a mission to accelerate internet for the Philippines by providing excellent services to our business partners.');
    // A joined name still matches its spelled-out form.
    expect(aboutEmployerExcerpt('At Zero Homes, we build all-electric homes in Denver.', 'Zerohomes')).toBe('At Zero Homes, we build all-electric homes in Denver.');
  });

  it('keeps to whole sentences within the limit and says nothing when the ad is silent', () => {
    const long = `About Us ${'Acme builds tools for farmers across the world and more. '.repeat(20)}`;
    const excerpt = aboutEmployerExcerpt(long, 'Acme');
    expect(excerpt.length).toBeLessThanOrEqual(ABOUT_EXCERPT_CHARS);
    expect(excerpt.endsWith('.')).toBe(true);
    expect(aboutEmployerExcerpt('We are hiring a nurse for nights. Pay is $40 an hour.', 'Acme Health')).toBe('');
    // A sentence about the job isn't one about the employer (live page checks, 2026-09-28).
    expect(aboutEmployerExcerpt('ENSTAR Natural Gas is seeking an Engineer to join our Engineering team.', 'ENSTAR Natural Gas Company, LLC')).toBe('');
    expect(aboutEmployerExcerpt('Airtable is growing and looking for talented individuals to help us on our mission.', 'Airtable')).toBe('');
    expect(aboutEmployerExcerpt('Speedway Collision is an equal opportunity employer.', 'Speedway Collision')).toBe('');
    expect(aboutEmployerExcerpt('The Alabama Department of Corrections is hiring Correctional Officer Trainees. The Alabama Department of Corrections is the state agency that runs its prisons.', 'Alabama Department of Corrections'))
      .toBe('The Alabama Department of Corrections is the state agency that runs its prisons.');
  });
});

describe("the employer's own website", () => {
  it("takes a domain named for the employer, skipping job platforms and others' sites", () => {
    expect(employerWebsite(['https://jobs.lever.co/zerohomes/1', 'https://www.zerohomes.io/'], 'Zero Homes')).toBe('zerohomes.io');
    expect(employerWebsite(['https://careers.underarmour.com/job/1'], 'Under Armour')).toBe('underarmour.com');
    expect(employerWebsite(['getplume.co'], 'Plume')).toBe('getplume.co');
    expect(employerWebsite(['https://arcadia.io/careers'], 'Arcadia Solutions')).toBe('arcadia.io');
    expect(employerWebsite(['https://1001.breezy.hr'], '1001')).toBe('');
    expect(employerWebsite(['https://www.linkedin.com/company/patch'], 'Patch')).toBe('');
    expect(employerWebsite(['https://patch.io'], 'Proof')).toBe('');
  });

  it('reads domains from text and knows two-part suffixes', () => {
    expect(domainsInText('Visit www.acme.co.uk or https://careers.acme.com/jobs, email jobs@acme.com, see logo.png')).toEqual(['acme.co.uk', 'acme.com']);
    expect(registrableDomain('careers.acme.co.uk')).toBe('acme.co.uk');
    expect(registrableDomain('10.0.0.1')).toBe('');
  });
});
