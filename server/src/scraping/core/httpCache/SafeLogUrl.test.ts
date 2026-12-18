import { describe, expect, it } from 'vitest';
import { getSafeLogUrl } from './ScraperHttpCache.js';

describe('URLs in logs', () => {
  it('masks credentials in any API URL, and keeps the rest readable', () => {
    expect(getSafeLogUrl('https://api.adzuna.com/v1/api/jobs/gb/search/1?app_id=930bf379&app_key=s3cr3t&what=nurse'))
      .toBe('https://api.adzuna.com/v1/api/jobs/gb/search/1?app_id=930bf379&app_key=%5BREDACTED%5D&what=nurse');
    expect(getSafeLogUrl('https://example.org/api?api_key=abc&token=def&page=2')).toBe('https://example.org/api?api_key=%5BREDACTED%5D&token=%5BREDACTED%5D&page=2');
    expect(getSafeLogUrl('https://user:hunter2@example.org/feed')).toBe('https://user:%5BREDACTED%5D@example.org/feed');
    expect(getSafeLogUrl('https://jooble.org/api/abc123')).toBe('https://jooble.org/api/[REDACTED]');
    expect(getSafeLogUrl('https://boards.greenhouse.io/acme/jobs/123?gh_src=x')).toBe('https://boards.greenhouse.io/acme/jobs/123?gh_src=x');
  });
});
