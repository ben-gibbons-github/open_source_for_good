import { describe, expect, it } from 'vitest';
import { indexQueryUrl, leadsFromUrls, urlsInIndexPage } from './CrawlIndexLeads.js';

describe('indexQueryUrl', () => {
  it('asks for URLs only, status 200, one page or the page count', () => {
    const page = new URL(indexQueryUrl('CC-MAIN-2026-38', '*.icims.com', 2));
    expect(page.origin + page.pathname).toBe('https://index.commoncrawl.org/CC-MAIN-2026-38-index');
    expect(Object.fromEntries(page.searchParams)).toEqual({ url: '*.icims.com', output: 'json', fl: 'url', filter: 'status:200', page: '2' });
    expect(new URL(indexQueryUrl('CC-MAIN-2026-38', 'jobs.lever.co/*', 'count')).searchParams.get('showNumPages')).toBe('true');
  });
});

describe('urlsInIndexPage', () => {
  it('reads JSON lines and skips a truncated one', () => {
    expect(urlsInIndexPage('{"url": "https://a.icims.com/jobs/1"}\n{"url": "https://b.icims.com/"}\n{"url": "htt')).toEqual([
      'https://a.icims.com/jobs/1',
      'https://b.icims.com/',
    ]);
  });
});

describe('leadsFromUrls', () => {
  it('keeps one lead per board, on the platform asked for, leaving out listed boards', () => {
    const urls = [
      'https://careers-acmehealth.icims.com/jobs/123/nurse/job',
      'https://careers-acmehealth.icims.com/jobs/search?pr=1',
      'https://careers-listed.icims.com/jobs/9/x/job',
      'https://www.icims.com/products',
      'https://www3.icims.com/jobs/candidate',
      'https://helpinghands.teamtailor.com/jobs',
    ];
    expect(leadsFromUrls('icims', urls, new Set(['careers-listed']))).toEqual([{ platform: 'icims', line: 'careers-acmehealth' }]);
  });

  it('keys Workday boards by tenant, as the discovery file does', () => {
    const urls = [
      'https://cityhospital.wd5.myworkdayjobs.com/en-US/External/job/Boston/Nurse_R1',
      'https://cityhospital.wd5.myworkdayjobs.com/Internal',
      'https://listedtenant.wd1.myworkdayjobs.com/Careers',
      'https://othertenant.wd3.myworkdayjobs.com/robots.txt',
    ];
    expect(leadsFromUrls('workday', urls, new Set(['listedtenant']))).toEqual([{ platform: 'workday', line: 'cityhospital|wd5|External' }]);
  });
});
