import { defineConfig, configDefaults } from 'vitest/config';

// Check 24 (guardrails.md, Batch 3): every test's databases are temp files (src/testSetup/databases.setup.ts).
//
// KNOWN GAPS (Open Source for Good, copied from Job Search for Good on 2026-12-17): the files below test job-finder-only machinery whose
// data was deliberately NOT copied: the medal scorecards and their 48 MB scoring lock, the salary tables, the company-AI score layer, and
// job-board scrapers this portal never runs. They are excluded so the suite is green for what this portal uses; each one is a candidate to be
// ported or deleted as the volunteer pipeline grows (see VOLUNTEERING.md, section "Left behind").
export default defineConfig({
	test: {
		setupFiles: ['src/testSetup/databases.setup.ts'],
		exclude: [
			...configDefaults.exclude,
			'src/salary/EmployerPayRange.test.ts',
			'src/salary/SalaryEstimator.test.ts',
			'src/salary/SalaryScore.test.ts',
			'src/scraping/aggregators/NewSources.test.ts',
			'src/scraping/miscScrapers/ArtJobsAPI.test.ts',
			'src/searchIndex/searchIndex.test.ts',
			'src/searching/SearchCacheInvalidation.test.ts',
			'src/searching/SearchCompanyAiUnified.test.ts',
			'src/searching/SearchMainAveragePrune.test.ts',
			'src/searching/scorecard/AccuracyGuardrails.test.ts',
			'src/searching/scorecard/CategoryBalance.test.ts',
			'src/searching/scorecard/CompanyScorecard.test.ts',
			'src/searching/scorecard/ConsistentScoring.test.ts',
			'src/searching/scorecard/DevGuardrails.test.ts',
			'src/searching/scorecard/EmployerResearch.test.ts',
			'src/searching/scorecard/LiveScorecard.test.ts',
			'src/searching/scorecard/MedalPurityGuardrails.test.ts',
			'src/searching/scorecard/MedalViewGuardrails.test.ts',
			'src/searching/scorecard/MedalVisibility.test.ts',
			'src/searching/scorecard/ProductionHidingApi.test.ts',
			'src/searching/scorecard/RebalanceGuardrails.test.ts',
			'src/searching/scorecard/ScoreLayer.test.ts',
			'src/searching/scorecard/ScorecardAnswers.test.ts',
			'src/searching/scorecard/ScorecardWording.test.ts',
			'src/searching/scorecard/ScoringLock.test.ts',
			'src/searching/scorecard/ScoringLockTray1.test.ts',
			'src/searching/scorecard/ScoringLockTray2.test.ts',
			'src/searching/scorecard/ScoringLockTray3.test.ts',
			'src/searching/scorecard/ScoringLockTray4.test.ts',
			'src/searching/scorecard/ScoringLockTray5.test.ts',
			'src/searching/scorecard/ScoringLockTray6.test.ts',
			'src/searching/scorecard/ScoringVersions.test.ts',
			'src/searching/scorecard/TrayMatchesScore.test.ts',
			'src/utils/Tests.test.ts',
		],
	},
});
