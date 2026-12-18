import { describe, expect, it } from 'vitest';
import { applyDescriptionRules, displayedDescription, EXCERPT_CHARS, excerptOf } from './DescriptionDisplay.js';
import type { PageCheck } from './PageSignalsStore.js';

const LONG = `${'Care for residents in a small community home. '.repeat(20)}Apply on our site.`;

function check(overrides: Partial<PageCheck>): PageCheck {
  return { outcome: 'ok', checkedAtMs: 0, attempts: 1, nosnippet: false, maxSnippet: null, jobPosting: false, aiInputNo: false, ...overrides };
}

describe('description display', () => {
  it('cuts excerpts at a word boundary', () => {
    expect(excerptOf('short text', 300)).toBe('short text');
    const excerpt = excerptOf(LONG, EXCERPT_CHARS);
    expect(excerpt.length).toBeLessThanOrEqual(EXCERPT_CHARS + 1);
    expect(excerpt.endsWith('…')).toBe(true);
    expect(LONG.startsWith(excerpt.slice(0, -1))).toBe(true);
    expect(/\s…$/.test(excerpt)).toBe(false);
  });

  it('shows the whole text for licensed sources and for pages offering it through JobPosting markup', () => {
    expect(displayedDescription('EURES', LONG, undefined)).toEqual({ text: LONG, excerpt: false });
    expect(displayedDescription('RemoteOKDesign', LONG, undefined)).toEqual({ text: LONG, excerpt: false });
    expect(displayedDescription('Greenhouse', LONG, check({ jobPosting: true }))).toEqual({ text: LONG, excerpt: false });
  });

  it('shows an excerpt for pages without markup and for pages not read yet', () => {
    for (const pageCheck of [undefined, check({})]) {
      const shown = displayedDescription('Greenhouse', LONG, pageCheck);
      expect(shown.excerpt).toBe(true);
      expect(shown.text.length).toBeLessThanOrEqual(EXCERPT_CHARS + 1);
    }
    expect(displayedDescription('Greenhouse', 'A short posting.', undefined)).toEqual({ text: 'A short posting.', excerpt: false });
  });

  it('honours nosnippet and max-snippet, markup or not', () => {
    expect(displayedDescription('Lever', LONG, check({ nosnippet: true, jobPosting: true }))).toEqual({ text: '', excerpt: true });
    const capped = displayedDescription('Lever', LONG, check({ maxSnippet: 80, jobPosting: true }));
    expect(capped.excerpt).toBe(true);
    expect(capped.text.length).toBeLessThanOrEqual(81);
  });

  it("strips contact details from every posting shown, licensed sources' full text included", () => {
    const job = { description: 'Questions? Call Anouk (06-23574335) or mail anouk@example.nl.', source_url: 'https://example.com/1' } as never;
    applyDescriptionRules([{ job, componentName: 'Himalayas' }]);
    expect((job as { description: string }).description).toBe('Questions? Call Anouk ([see original listing]) or mail [see original listing].');
  });
});
