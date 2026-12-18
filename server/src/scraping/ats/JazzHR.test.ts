import { afterEach, describe, expect, it, vi } from 'vitest';
import { mapJazzHRPosting, parseJazzHRPage, parseJazzHRSitemap } from './JazzHRAPI.js';

afterEach(() => {
  vi.restoreAllMocks();
});

const item = (id: string, title: string, place: string, department: string) => `
  <li class="list-group-item"> <h3 class='list-group-item-heading'> <a href="https://pchsak.applytojob.com/apply/${id}/Slug"> ${title} </a> </h3>
  <ul class='list-inline list-group-item-text'> <li><i class='fa fa-map-marker'></i>${place}</li> <li><i class='fa fa-sitemap'></i>${department}</li> </ul> </li>`;

describe('JazzHR', () => {
  it('groups sitemap postings by company', () => {
    const xml = `<urlset><url><loc>https://pchsak.applytojob.com/apply/QXCo5lwyEt/Custodian?source=GS</loc></url>
      <url><loc>https://pchsak.applytojob.com/apply/v3a7XSO8yd/Dental-Hygienist?source=GS</loc></url>
      <url><loc>https://easeinc.applytojob.com/apply/vMHpWDZa3l/Account-Executive?source=GS</loc></url></urlset>`;
    expect(Object.fromEntries(parseJazzHRSitemap(xml))).toEqual({ pchsak: ['QXCo5lwyEt', 'v3a7XSO8yd'], easeinc: ['vMHpWDZa3l'] });
  });

  it('reads a company page, skipping standing resume postings', () => {
    const html = `<title>Peninsula Community Health Services of Alaska - Career Page</title><ul>
      ${item('QXCo5lwyEt', 'Custodian', 'Soldotna, AK', 'Facilities')}
      ${item('Mh6wq0UhGJ', '*General Resume Submission*', 'United States', '')}
      ${item('v3a7XSO8yd', 'Dental Hygienist - Part-time', 'Soldotna, AK', 'Peninsula Community Health Services of Alaska')}</ul>`;
    const { company, postings } = parseJazzHRPage(html);
    expect(company).toBe('Peninsula Community Health Services of Alaska');
    expect(postings.map((posting) => posting.title)).toEqual(['Custodian', 'Dental Hygienist - Part-time']);
    expect(mapJazzHRPosting(company, postings[0])).toMatchObject({
      title: 'Custodian', company, location: 'Soldotna, AK', type: 'Full-time', sourceUrl: 'https://pchsak.applytojob.com/apply/QXCo5lwyEt/Slug', meta: [['department', 'Facilities']],
    });
    // A department that just repeats the company isn't a tag.
    expect(mapJazzHRPosting(company, postings[1])).toMatchObject({ type: 'Part-time', meta: [] });
  });
});
