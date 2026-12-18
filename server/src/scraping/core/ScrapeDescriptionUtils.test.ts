import { describe, expect, it } from 'vitest';
import { compactDescriptionText, sanitizeJobDescription } from './ScrapeDescriptionUtils.js';

describe('sanitizeJobDescription', () => {
  it('decodes entities, strips tags, and preserves word boundaries', () => {
    const raw = '&nbsp;...languages like Go, Rust, Java, or <b>C++.</b>Collaboration &amp; communication...&nbsp;';

    expect(sanitizeJobDescription(raw)).toBe(
      '...languages like Go, Rust, Java, or C++. Collaboration & communication...',
    );
  });

  it('decodes numeric and double-encoded entities', () => {
    expect(sanitizeJobDescription('Salary: &amp;#36;100&#44;000&nbsp;&mdash;&nbsp;great')).toBe(
      'Salary: $100,000 — great',
    );
  });

  it('sanitizes html-encoded job titles for UI labels', () => {
    expect(sanitizeJobDescription('Principal Analytics &amp; AI Engineer')).toBe(
      'Principal Analytics & AI Engineer',
    );
  });
});
describe('compactDescriptionText', () => {
  it('swaps typographic punctuation for ASCII and leaves other text alone', () => {
    expect(compactDescriptionText('We\u2019re hiring \u2013 \u201cgreat\u201d team\u2026 \u2022 Café')).toBe('We\'re hiring - "great" team... * Café');
    expect(compactDescriptionText('Plain text, déjà vu')).toBe('Plain text, déjà vu');
    expect(compactDescriptionText('Инженер \u2014 Łódź')).toBe('Инженер - Łódź');
  });
});
