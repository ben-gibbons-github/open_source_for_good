import { describe, expect, it } from 'vitest';
import { freshteamDescription, freshteamSiteName, mapFreshteamCard, parseFreshteamCards, parseFreshteamSiteLine } from './FreshteamAPI.js';

const LIST = `<html><head><title>  </title><meta property="og:title" content= "Careers - 10times" /></head><body>
<li data-portal-role="_role_1"><h5> Product Management <span class="mobile-role-count"> - </span></h5>
<div class="job-list">
<a href="/jobs/QjrN6azL0OS-/technical-product-manager" class="heading" data-portal-title="technicalproductmanager" data-portal-location="Noida, India" data-portal-job-type="2" data-portal-remote-location=false>
  <div class="row"><div class="job-list-info"><div class="job-title">Technical Product Manager</div>
  <div class="job-desc text"> 10Times is on a mission to Connect Humans ... </div></div>
  <div class="job-location"><div class="location-info"> Noida, Uttar Pradesh <br/> Full Time </div></div></div>
</a></div></li>
<li data-portal-role="_role_2"><h5> Sales <span class="mobile-role-count"> - </span></h5>
<div class="job-list">
<a href="/jobs/hSxg4mWVXxb-/enterprise-sales-specialist" class="heading" data-portal-title="x" data-portal-location="Delhi, India" data-portal-job-type="1" data-portal-remote-location=true>
  <div class="row"><div class="job-list-info"><div class="job-title">Enterprise Sales Specialist</div>
  <div class="job-desc text"> About the Company </div></div>
  <div class="job-location"><div class="location-info"> <br/> Part Time </div></div></div>
</a></div></li></body></html>`;

describe('Freshteam', () => {
  it('reads site lines and the site name', () => {
    expect(parseFreshteamSiteLine('10times.freshteam.com|10times')).toEqual({ host: '10times.freshteam.com', name: '10times' });
    expect(parseFreshteamSiteLine('10times.example.com')).toBeNull();
    expect(freshteamSiteName(LIST)).toBe('10times');
  });

  it('reads each card under its department', () => {
    expect(parseFreshteamCards(LIST)).toEqual([
      { path: '/jobs/QjrN6azL0OS-/technical-product-manager', title: 'Technical Product Manager', department: 'Product Management', location: 'Noida, Uttar Pradesh', workType: 'Full Time', remote: false, teaser: '10Times is on a mission to Connect Humans ...' },
      { path: '/jobs/hSxg4mWVXxb-/enterprise-sales-specialist', title: 'Enterprise Sales Specialist', department: 'Sales', location: 'Delhi, India', workType: 'Part Time', remote: true, teaser: 'About the Company' },
    ]);
  });

  it('maps a card', () => {
    const [, sales] = parseFreshteamCards(LIST);
    expect(mapFreshteamCard({ host: '10times.freshteam.com', name: '' }, '10times', sales)).toMatchObject({
      title: 'Enterprise Sales Specialist',
      company: '10times',
      location: 'Delhi, India',
      remote: 'Remote',
      type: 'Part-time',
      sourceUrl: 'https://10times.freshteam.com/jobs/hSxg4mWVXxb-/enterprise-sales-specialist',
      meta: [['department', 'Sales']],
    });
  });

  it('reads a posting page\'s description without the template\'s error lines', () => {
    const page = '<div class="job-details-content content"><div><p>Build products.</p></div><div>Liquid error: undefined method `public_fields\' for nil:NilClass</div></div><footer class="footer"></footer>';
    expect(freshteamDescription(page)).toContain('Build products.');
    expect(freshteamDescription(page)).not.toContain('Liquid error');
    expect(freshteamDescription('<html></html>')).toBe('');
  });
});
