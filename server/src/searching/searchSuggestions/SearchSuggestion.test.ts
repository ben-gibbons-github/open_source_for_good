import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js';
import { getSearchSuggestionOptions, getSearchSuggestions, rebuildSearchSuggestions } from './SearchSuggestion.js';

// The suggestions leave hidden employers out; these tests decide which names are hidden rather than reading the live grade export.
const hidden = vi.hoisted(() => new Set<string>());
vi.mock('../scorecard/RedFlagHiding.js', () => ({
  redFlagsOf: (name: unknown) => (hidden.has(String(name)) ? ['rubric: hidden by the grade (hide flag)'] : []),
  isRedFlagHidden: () => false,
}));

function makeJob(name: string, companyName: string): ScrapedJob {
  return {
    name,
    company_name: companyName,
    location: 'Remote',
    remote: 'Remote',
    location_lon: 0,
    location_lat: 0,
    description: '',
    type: 'Full-time',
    source: 'Test',
    source_url: `https://example.com/${name}-${companyName}`,
    posted: '2026-08-18',
    impact_number: 0,
    audit_number: 0,
    audit_text: '',
    tags: [],
  };
}

describe('search suggestions', () => {
  beforeEach(() => {
    hidden.clear();
    rebuildSearchSuggestions([
      makeJob('Systems Engineer', 'Lockheed Martin'),
      makeJob('Security Analyst', 'Lockheed Martin'),
      makeJob('Product Manager', 'Acme Labs'),
      makeJob('Support Engineer', 'Unknown Company'),
    ]);
  });

  it('suggests a company name from its beginning', () => {
    expect(getSearchSuggestions('lockheed')).toContain('Lockheed Martin');
  });

  it('suggests a company however its name is spaced or punctuated', () => {
    rebuildSearchSuggestions([
      makeJob('Curriculum Writer', 'Code.org'),
      makeJob('Curriculum Designer', 'codeorg'),
      makeJob('Field Geologist', 'KoBold Metals'),
    ]);
    for (const query of ['code org', 'codeorg', 'code.org']) {
      expect(getSearchSuggestions(query), query).toEqual(expect.arrayContaining(['Code.org', 'codeorg']));
    }
    expect(getSearchSuggestions('koboldmetals')).toContain('KoBold Metals');
    expect(getSearchSuggestions('kobold met')).toContain('KoBold Metals');
  });

  it('suggests a company name from a later word', () => {
    expect(getSearchSuggestions('martin')).toContain('Lockheed Martin');
  });

  it('keeps title suggestions and excludes placeholder companies', () => {
    expect(getSearchSuggestions('systems')).toContain('Systems Engineer');
    expect(getSearchSuggestions('unknown')).not.toContain('Unknown Company');
  });

  it('spell checks a query when direct suggestions are empty', () => {
    expect(getSearchSuggestions('sytems')).toContain('Systems Engineer');
    expect(getSearchSuggestions('lockhed')).toContain('Lockheed Martin');
  });

  it('spell checks each word in a multi-word query', () => {
    expect(getSearchSuggestions('sytems enginer')).toContain('Systems Engineer');
  });

  it('does not return arbitrary suggestions for unrelated text', () => {
    expect(getSearchSuggestions('zzzzzz')).toEqual([]);
  });

  it('suggests contiguous title phrases', () => {
    rebuildSearchSuggestions([
      makeJob('data entry specialist II', 'Acme Labs'),
    ]);

    const suggestions = new Set([
      ...getSearchSuggestions('data', 50),
      ...getSearchSuggestions('entry', 50),
      ...getSearchSuggestions('specialist', 50),
    ]);
    expect(suggestions).toEqual(expect.any(Set));
    for (const phrase of [
      'data entry',
      'entry specialist',
      'specialist II',
      'data entry specialist',
      'entry specialist II',
    ]) {
      expect(suggestions.has(phrase)).toBe(true);
    }
  });

  it('keeps company and job entries when their names collide', () => {
    rebuildSearchSuggestions([
      makeJob('Apple', 'Apple'),
    ]);

    expect(getSearchSuggestionOptions('apple', 10)).toEqual(expect.arrayContaining([
      { value: 'Apple', type: 'company' },
      { value: 'Apple', type: 'job' },
    ]));
  });

  it('never suggests a hidden employer, in development too', () => {
    hidden.add('Apple');
    rebuildSearchSuggestions([makeJob('Apple', 'Apple'), makeJob('Cook', 'Applewood Farm')]);

    const suggested = getSearchSuggestionOptions('apple', 10).filter((entry) => entry.type === 'company').map((entry) => entry.value);
    expect(suggested).toEqual(['Applewood Farm']);
  });

  it('sorts lower word counts before higher word counts when scores tie', () => {
    rebuildSearchSuggestions([
      makeJob('Solar AI Ops', 'SunGrid'),
      makeJob('Solar Capacity', 'SunGrid'),
      makeJob('Solar Quality Control', 'SunGrid'),
      makeJob('Solar', 'SunGrid'),
    ]);

    const suggestions = getSearchSuggestions('solar', 10);
    expect(suggestions.indexOf('Solar')).toBeLessThan(suggestions.indexOf('Solar Capacity'));
    expect(suggestions.indexOf('Solar Capacity')).toBeLessThan(suggestions.indexOf('Solar AI Ops'));
    expect(suggestions.indexOf('Solar AI Ops')).toBeLessThan(suggestions.indexOf('Solar Quality Control'));
  });
});