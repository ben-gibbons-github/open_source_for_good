import { describe, expect, it } from 'vitest';
import { seedQuery, seedsFromResults } from './WikidataSeeds.js';

describe('WikidataSeeds', () => {
  it('asks for one kind in one country, with websites, open organisations only', () => {
    const query = seedQuery('hospital', 'US', 50);
    expect(query).toContain('wd:Q16917');
    expect(query).toContain('wdt:P17 wd:Q30');
    expect(query).toContain('wdt:P856 ?website');
    expect(query).toContain('FILTER NOT EXISTS { ?item wdt:P576 ?ended }');
    expect(query).toContain('LIMIT 100');
    expect(() => seedQuery('casino', 'US', 10)).toThrow(/unknown kind/);
    expect(() => seedQuery('hospital', 'XX', 10)).toThrow(/unknown country/);
  });

  it('keeps one seed per host and item, skips unlabelled items, stops at the limit', () => {
    const row = (item: string, label: string, website: string, links = '10') => ({
      item: { value: `http://www.wikidata.org/entity/${item}` }, itemLabel: { value: label }, website: { value: website }, links: { value: links },
    });
    const seeds = seedsFromResults({ results: { bindings: [
      row('Q1', 'Mayo Clinic', 'https://www.mayoclinic.org/', '90'),
      row('Q1', 'Mayo Clinic', 'https://mayoclinic.com/'),
      row('Q2', 'Mayo Clinic Hospital', 'https://mayoclinic.org/hospital'),
      row('Q3', 'Q3', 'https://example.org/'),
      row('Q4', 'A | B Health', 'https://ab.org/'),
      row('Q5', 'Bad URL', 'not a url'),
      row('Q6', 'Over the limit', 'https://later.org/'),
    ] } }, 2);
    expect(seeds).toEqual([
      { website: 'https://www.mayoclinic.org/', name: 'Mayo Clinic', sitelinks: 90 },
      { website: 'https://ab.org/', name: 'A   B Health', sitelinks: 10 },
    ]);
  });
});
