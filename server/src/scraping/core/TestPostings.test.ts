import { describe, expect, it } from 'vitest';
import { isTestPosting } from './TestPostings.js';

describe('isTestPosting', () => {
  it('finds employers\' test requisitions', () => {
    for (const title of ['DO NOT APPLY - TEST REQ - CRG - Customer Service Representative I - Waltham US', 'TEST JOB 1', 'Test Job 639009650454494625',
      'TEST LinkedIn Job DO NOT APPLY', '[TEST - DO NOT APPLY] Integration Test Engineer', 'TEST POSTING – DO NOT APPLY', 'TEST REQ ONLY - Field Reporting Specialist',
      'New Test for Faculty _ Do NOT Apply', 'Technical Program Manager - TEST ONLY DO NOT APPLY', 'Do NOT apply for this job', 'Front Desk/Host (Do Not Apply)',
      'TEST JOB (DO NOT APPLY)', 'Test', 'TEST', ' test ', '[Test]', 'Test Position', 'test test']) {
      expect(isTestPosting(title), title).toBe(true);
    }
  });

  it('keeps jobs about testing and jobs telling applicants where to apply', () => {
    for (const title of ['Electronics Design Engineer (Test)', 'Engineer, Whole Vehicle Test Requirements and Validation – Body Exterior', 'Software Engineer (Test) (5045)',
      'Temporary Student Support (Apply directly with STEM Schools - DO NOT apply with DCSD online)', 'Test Driver', 'Contest Coordinator',
      'Intern - HIC - Pune (Only for Selected Students - Others PLZ DO NOT APPLY)', 'Production Test', 'Test Engineer', 'Testing Technician', 'Test Lead']) {
      expect(isTestPosting(title), title).toBe(false);
    }
  });
});
