import { describe, expect, it } from 'vitest';
import { mapGreetingHrOpening, openingsIn, parseGreetingHrSiteLine, readNextData, type GreetingHrOpening } from './GreetingHrAPI.js';

const NOW = Date.parse('2026-10-10T00:00:00Z');
const site = { host: 'kurly.career.greetinghr.com', name: 'Kurly' };
const base = 'https://kurly.career.greetinghr.com/ko';

function opening(overrides: Partial<GreetingHrOpening> = {}): GreetingHrOpening {
  return {
    openingId: 196952,
    title: '뷰티 PB상품기획 담당자',
    deploy: true,
    openDate: '2026-08-03T02:51:58Z',
    dueDate: null,
    workspaceDivision: { division: '일반' },
    group: { name: '컬리 채용(Kurly Talent)' },
    openingJobPosition: {
      openingJobPositions: [{
        workspacePlace: { location: '본사', place: '서울특별시 강남구 테헤란로 133', workFromHome: false },
        workspaceOccupation: { occupation: '영업' },
        workspaceJob: { job: '일반' },
        jobPositionCareer: { careerType: 'EXPERIENCED', careerFrom: 8 },
        jobPositionEmployment: { employmentType: 'FULL_TIME_WORKER' },
      }],
    },
    ...overrides,
  };
}

describe('GreetingHR', () => {
  it('reads site lines', () => {
    expect(parseGreetingHrSiteLine('kurly.career.greetinghr.com|Kurly')).toEqual({ host: 'kurly.career.greetinghr.com', name: 'Kurly' });
    expect(parseGreetingHrSiteLine('www.musinsacareers.com')).toEqual({ host: 'www.musinsacareers.com', name: '' });
    expect(parseGreetingHrSiteLine('not a host|X')).toBeNull();
  });

  it('finds the openings list in the page data', () => {
    const data = { props: { pageProps: { dehydratedState: { queries: [{ queryKey: ['publicCareer', 'getCareerBaseInfo', 'www'], state: { data: {} } }, { queryKey: ['openings'], state: { data: [opening()] } }] } } } };
    const html = `<html><script id="__NEXT_DATA__" type="application/json">${JSON.stringify(data)}</script></html>`;
    expect(openingsIn(readNextData(html))).toHaveLength(1);
    expect(openingsIn(readNextData('<html></html>'))).toBeNull();
  });

  it('maps an opening, naming the employer from the site list and placing it in Korea', () => {
    expect(mapGreetingHrOpening(site, base, 'Kurly', opening(), NOW)).toMatchObject({
      title: '뷰티 PB상품기획 담당자',
      company: 'Kurly',
      location: '서울특별시 강남구 테헤란로 133, South Korea',
      remote: 'Unknown',
      type: 'Full-time',
      sourceUrl: 'https://kurly.career.greetinghr.com/ko/o/196952',
      posted: '2026-08-03T02:51:58.000Z',
      description: "영업 · 일반 · 일반 · 8+ years' experience · Full-time",
    });
  });

  it('falls back to the office name, and to the page\'s names when the site list has none', () => {
    const job = mapGreetingHrOpening({ host: site.host, name: '' }, base, '컬리', opening({
      openingJobPosition: { openingJobPositions: [{ workspacePlace: { location: '무신사 성수 오피스', place: null }, jobPositionEmployment: { employmentType: 'CONTRACT_WORKER' } }] },
    }), NOW);
    expect(job).toMatchObject({ company: '컬리 채용(Kurly Talent)', location: '무신사 성수 오피스, South Korea', type: 'Contract' });
  });

  it('leaves out talent pools, closed and unpublished postings', () => {
    expect(mapGreetingHrOpening(site, base, '', opening({ title: '[인재풀] 개발 직군' }), NOW)).toBeNull();
    expect(mapGreetingHrOpening(site, base, '', opening({ title: 'Talent Pool (Engineering)' }), NOW)).toBeNull();
    expect(mapGreetingHrOpening(site, base, '', opening({ dueDate: '2026-10-01T00:00:00Z' }), NOW)).toBeNull();
    expect(mapGreetingHrOpening(site, base, '', opening({ deploy: false }), NOW)).toBeNull();
    expect(mapGreetingHrOpening(site, base, '', opening({ dueDate: '2026-10-31T00:00:00Z' }), NOW)?.meta).toEqual([['division', '일반'], ['closes', '2026-10-31']]);
  });

  it('marks work-from-home postings remote', () => {
    const job = mapGreetingHrOpening(site, base, '', opening({
      openingJobPosition: { openingJobPositions: [{ workspacePlace: { location: null, place: null, workFromHome: true } }] },
    }), NOW);
    expect(job).toMatchObject({ location: 'Remote', remote: 'Remote' });
  });
});
