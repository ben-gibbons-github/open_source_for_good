export const meta = {
  name: 'rubric-second-chips',
  description: 'Haiku workers give employers with Impact above 60 and no real category chip their real categories (two when Impact is above 75)',
  phases: [{ title: 'Categorise', detail: 'each worker claims second-chip sheets and files real category tokens' }],
}
// Launch from the repo root (the owner, 2026-11-15: go green step 6 needs a real chip for Impact above 60 and two above 75):
//   Workflow({ scriptPath: 'agent/workflows/rubric_second_chips.js', args: { tag: 'sc', sheetsPerWorker: 2 } })   -- launch at least 8 runs (separate Workflow launches) while sheets remain
const TAG = args?.tag ?? 'sc'
const SHEETS = args?.sheetsPerWorker ?? 2
const prompt = (name) => `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do only the steps below.

You are a category worker named ${name}. You give each employer its three category types from what its block says and nothing else.
1. Read rubricCategories.md once (the tokens and how to choose). Public bodies, regulators and statistical offices still serve a real category (for example social_safety_housing_community, impact_finance_economic_inclusion or education_skills_opportunity): choose the nearest one the block's actual work serves.
2. Take a sheet: bash python/lean/dbc.sh py rubric/rubric_categories.py claim ${name} --second
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
3. Read sheet_file (sed -n 'A,Bp' if lines are cut). Each block is one employer with its CURRENT CATEGORIES (all none: they have a good Impact grade and need real categories).
4. Write out_file (Write tool, whole file), one JSON line per employer: {"key": "<heading without ##>", "categories": ["<best fit>", "<next>", "<next or none>"]}. Exactly three tokens from rubricCategories.md. At least one real token for each, and at least TWO real tokens when the block's Impact is above 75. Never the same real category twice.
5. File it: bash python/lean/dbc.sh py rubric/rubric_categories.py file SHEET OUT_FILE   Fix only rejected lines and file again until nothing is rejected.
6. Count the sheets you have filed. Under ${SHEETS}: take another sheet (step 2). At ${SHEETS} or on NO MORE WORK: stop. Report only counts.`
await agent(prompt(`${TAG}-1`), { label: `second chips ${TAG}`, phase: 'Categorise', model: 'haiku' })
return { done: true }
