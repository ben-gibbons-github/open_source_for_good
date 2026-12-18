import { describe, it, expect } from 'vitest';
import { computeServerDebugCoverageStats } from './DebugStats.js';

describe('debug coverage', () => {
  describe('computeServerDebugCoverageStats', () => {
    it('reports AI coverage by unique company as well as by job', () => {
      const jobs = [
        { company_name: 'Acme', audit_number: 80, impact_number: 70 },
        { company_name: ' acme ', audit_number: 90 },
        { company_name: 'Beta', scrapedEmployer: { employeeQualityOfLifeScore: 60 } },
        { company_name: 'Gamma' },
      ] as any[];

      const stats = computeServerDebugCoverageStats(jobs, {} as any);

      expect(stats.withAuditScoreCount).toBe(2);
      expect(stats.withAuditCompanyCount).toBe(1);
      expect(stats.withAuditCompanyPct).toBe(33.3);
      expect(stats.withImpactCompanyCount).toBe(1);
      expect(stats.withImpactCompanyPct).toBe(33.3);
      expect(stats.withQolCompanyCount).toBe(1);
      expect(stats.withQolCompanyPct).toBe(33.3);
    });

    it('reports the percentage of jobs missing descriptions', () => {
      const jobs = [
        { description: 'Great role', source: 'A', company_name: 'Acme' },
        { description: '   ', source: 'B', company_name: 'Beta' },
        { description: '', source: 'C', company_name: 'Gamma' },
        { source: 'D', company_name: 'Delta' },
      ] as any[];

      const stats = computeServerDebugCoverageStats(jobs, {
        jobsFromCacheCount: 0,
        jobsFromCachePct: 0,
        jobsFromSourceCount: 4,
        jobsFromSourcePct: 100,
        cacheSources: [],
        sourceSources: [],
        urlCache: {
          totalLookups: 0,
          hits: 0,
          hitPct: 0,
          misses: 0,
          missPct: 0,
          hitSources: [],
          missSources: [],
        },
        scraperUrlTraversal: [],
        pageJobCounts: [],
      });

      expect(stats.missingDescriptionCount).toBe(3);
      expect(stats.missingDescriptionPct).toBe(75);
    });
  });
});
