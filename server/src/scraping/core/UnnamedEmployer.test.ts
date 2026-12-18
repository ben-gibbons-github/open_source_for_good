import { describe, expect, it } from 'vitest';
import { buildCrossSourceFingerprint } from './CrossSourceDedupe.js';
import type { ScrapedJob } from './ScrapedJob.js';
import { employerNameOrUnnamed, isUnnamedEmployer, UNNAMED_EMPLOYER } from './UnnamedEmployer.js';

describe('unnamed employers', () => {
  it('recognizes the placeholder and the ones scrapers used before', () => {
    for (const name of [UNNAMED_EMPLOYER, 'Unknown Company', 'Reed Employer', 'N/A', 'Confidential', '  ']) expect(isUnnamedEmployer(name)).toBe(true);
    for (const name of ['Unknown Mortgage Co', 'Anonymous Games Inc', 'Wawa']) expect(isUnnamedEmployer(name)).toBe(false);
  });

  it('counts a career site\'s default title as no name', () => {
    for (const name of ['Candidate Experience site', 'All Jobs', 'ALL JOBS - DO NOT USE', 'Z. Do Not Use', 'Default', 'Join Our Team!', 'Page not found', '404 Not Found', 'Apply', 'Talent Acquisition', 'TBD']) {
      expect(isUnnamedEmployer(name)).toBe(true);
      expect(employerNameOrUnnamed(name)).toBe(UNNAMED_EMPLOYER);
    }
    // Real names that merely contain such words stay.
    for (const name of ['At Home', 'Jobs for the Future', 'Careers at Marriott', 'Default Gateway Inc', 'Apply Digital', 'Human Resources Group Ltd']) {
      expect(employerNameOrUnnamed(name)).toBe(name);
    }
  });

  it('never matches jobs across sources by a placeholder employer', () => {
    const job = { name: 'Aide soignant', company_name: UNNAMED_EMPLOYER, location: 'Lyon, France' } as ScrapedJob;
    expect(buildCrossSourceFingerprint(job)).toBeNull();
  });
});
