import { describe, expect, it } from 'vitest';
import { readPageDirectives } from './PageDirectives.js';

const NOW = Date.parse('2026-09-28T12:00:00Z');

describe('page directives', () => {
  it('reads robots meta tags addressed to every crawler, to us, or to the big search engines', () => {
    // BambooHR's careers pages; Oracle Recruiting sites that hide themselves; Workable's "none".
    expect(readPageDirectives(null, '<meta name="robots" content="noindex, follow" />', NOW).noindex).toBe(true);
    expect(readPageDirectives(null, "<meta content='noindex, nofollow' name='ROBOTS'>", NOW).noindex).toBe(true);
    expect(readPageDirectives(null, '<meta name="robots" content="none">', NOW).noindex).toBe(true);
    expect(readPageDirectives(null, '<meta name="OpenSourceForGoodBot" content="noindex">', NOW).noindex).toBe(true);
    expect(readPageDirectives(null, '<meta name="googlebot" content="noindex">', NOW).noindex).toBe(true);
    expect(readPageDirectives(null, '<meta name="GPTBot" content="noindex">', NOW).noindex).toBe(false);
    expect(readPageDirectives(null, '<meta name="robots" content="index, follow, max-image-preview:large">', NOW)).toEqual({
      noindex: false, nosnippet: false, maxSnippet: null, jobPosting: false,
    });
  });

  it('reads the X-Robots-Tag header, including directives for named crawlers', () => {
    expect(readPageDirectives('noindex', '', NOW).noindex).toBe(true);
    expect(readPageDirectives('googlebot: noindex, nofollow', '', NOW).noindex).toBe(true);
    expect(readPageDirectives('otherbot: noindex, nofollow', '', NOW).noindex).toBe(false);
    expect(readPageDirectives('otherbot: noindex, googlebot: nosnippet', '', NOW)).toMatchObject({ noindex: false, nosnippet: true });
    expect(readPageDirectives('max-snippet: 50', '', NOW).maxSnippet).toBe(50);
  });

  it('treats a passed unavailable_after date as noindex, and reads snippet limits', () => {
    expect(readPageDirectives('unavailable_after: Sunday, 01-Sep-2024 15:00:00 GMT', '', NOW).noindex).toBe(true);
    expect(readPageDirectives(null, '<meta name="robots" content="unavailable_after: 2030-01-01">', NOW).noindex).toBe(false);
    expect(readPageDirectives(null, '<meta name="robots" content="max-snippet:0">', NOW).nosnippet).toBe(true);
    expect(readPageDirectives(null, '<meta name="robots" content="max-snippet:-1">', NOW).maxSnippet).toBeNull();
    expect(readPageDirectives('max-snippet:200', '<meta name="robots" content="max-snippet:120">', NOW).maxSnippet).toBe(120);
    expect(readPageDirectives(null, '<meta name="robots" content="nosnippet">', NOW).nosnippet).toBe(true);
  });

  it('notices JobPosting structured data', () => {
    expect(readPageDirectives(null, '<script type="application/ld+json">{"@context":"https://schema.org","@type":"JobPosting","title":"Nurse"}</script>', NOW).jobPosting).toBe(true);
    expect(readPageDirectives(null, '<script type="application/ld+json">{"@type": ["JobPosting"]}</script>', NOW).jobPosting).toBe(true);
    expect(readPageDirectives(null, '<div itemscope itemtype="https://schema.org/JobPosting">', NOW).jobPosting).toBe(true);
    expect(readPageDirectives(null, '<script type="application/ld+json">{"@type":"Organization"}</script>', NOW).jobPosting).toBe(false);
  });
});
