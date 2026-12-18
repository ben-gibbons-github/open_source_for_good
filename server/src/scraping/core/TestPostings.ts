// Employers' test postings: requisitions a hiring team posts to try its system and labels as such ("DO NOT APPLY -
// TEST REQ - CRG - Customer Service Representative I - Waltham US", "Test Job 639009650454494625", "[TEST - DO NOT
// APPLY] Integration Test Engineer"). They aren't open jobs. Titles naming testing as the work ("Electronics Design
// Engineer (Test)", "Whole Vehicle Test Requirements") or telling applicants where to apply ("DO NOT apply with DCSD
// online") are real jobs and stay. Found 2026-10-04: 311 in the search index, the first result of an entry-level
// nurse search among them.
// A title that is only the word ("Test", "TEST", "Test Position", "Test Test": 36 stored ads, 2026-10-08; Whitfield County
// Schools' AppliTrack board among them) is a placeholder too; "Zingage Test" and "Production Test" can't be told apart, so they stay.
export const TEST_POSTING_TITLE = /\bdo not apply\b[\s\S]*\btest\b|\btest\b[\s\S]*\bdo not apply\b|^\s*\[?\s*test\s+(?:job|posting|req(?:uisition)?|only)\b|^\s*do not apply\b|\(\s*do not apply\s*\)\s*$|^\W*test(?:\s+(?:test|position|opening|listing))?\W*$/i;

export function isTestPosting(title: unknown): boolean {
  return TEST_POSTING_TITLE.test(String(title ?? ''));
}

const NAME = "lower(json_extract(payload_json, '$.name'))";
/** The same, as SQL over a stored job's payload (SourcePurge: LIKE has no word boundaries, so spaces stand in). */
export const TEST_POSTING_WHERE = [
  `(${NAME} LIKE '%do not apply%' AND (${NAME} LIKE 'test %' OR ${NAME} LIKE '% test %' OR ${NAME} LIKE '% test' OR ${NAME} LIKE '%[test%' `
    + `OR ${NAME} LIKE '%(test%' OR ${NAME} LIKE '%-test%' OR ${NAME} LIKE '%test req%' OR ${NAME} LIKE '%test job%' OR ${NAME} LIKE '%test only%' OR ${NAME} LIKE '%test posting%'))`,
  `${NAME} LIKE 'test job%'`, `${NAME} LIKE 'test posting%'`, `${NAME} LIKE 'test req%'`, `${NAME} LIKE 'test only%'`, `${NAME} LIKE '[test %'`,
  `${NAME} LIKE 'do not apply%'`, `${NAME} LIKE '%(do not apply)'`,
].join(' OR ');
/** A title that is only "test" (2026-10-08), as SQL: the purge of those stored before. */
export const TEST_WORD_TITLE_WHERE = `trim(${NAME}, ' []()-.:') IN ('test', 'test test', 'test position', 'test opening', 'test listing')`;
