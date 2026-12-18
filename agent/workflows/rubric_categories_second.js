export const meta = {
  name: 'rubric-categories-second',
  description: 'Pools of haiku workers give every rubric-graded employer its three category types (rubricCategories.md)',
  phases: [{ title: 'Categorise', detail: 'workers claim sheets of 40 graded employers and file three category tokens each' }],
}

// Launch from the repo root:
//   Workflow({ scriptPath: 'agent/workflows/rubric_categories.js', args: { lanes: 4, sheetsPerWorker: 4, tag: 'c' } })
// A lane keeps starting workers until `bash python/lean/dbc.sh py rubric/rubric_categories.py status` shows nothing missing (checked by the supervisor
// each round); `rounds` (default 1e9) limits workers per lane.
const LANES = args?.lanes ?? 4
const SHEETS = args?.sheetsPerWorker ?? 4
const TAG = args?.tag ?? 'c'
const SECOND = (args?.second ?? 0) === 1   // 1: give the employers with Impact above 50 and one real category their second real category
const ROUNDS = args?.rounds ?? 1e9
let done = false

const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Use no web search, no outside knowledge of employers, and edit no files except the one output file named below.`

const workerPrompt = (name) => `${PREAMBLE}

You are a category worker named ${name}. You give each employer its three category types from what its block says and nothing else.

1. Read rubricCategories.md once (the list of tokens and how to choose).
2. Take a sheet: bash python/lean/dbc.sh py rubric/rubric_categories.py claim ${name}${SECOND ? ' --second' : ''}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
3. Read sheet_file in parts (the lines are long: use sed -n 'A,Bp' FILE if the Read tool cuts them). Each block is one employer: heading, TYPE, WHAT IT DOES, HOW IT IS RUN, STAFF.
4. For EVERY employer in the sheet, in order, write one JSON line to out_file (Write tool, the whole file):
   {"key": "<the heading exactly, without ##>", "categories": ["<best fit>", "<next>", "<next or none>"]}
   ${SECOND ? 'THIS SHEET GIVES EACH EMPLOYER A SECOND REAL CATEGORY (the owner, 2026-11-06): the block ends with its CURRENT CATEGORIES (one real token, then none). Keep that first token and put the next-closest real category its actual work serves second (never none, never the same); the third token is a third real category only if one truly fits, else none.\n   ' : ''}Exactly three tokens from rubricCategories.md: the real categories its actual work serves, best first, then none for any place left. Never the same real category twice.
5. File it: bash python/lean/dbc.sh py rubric/rubric_categories.py file SHEET OUT_FILE
   Fix only the lines it rejects (rewrite the file) and run the same command again until nothing is rejected or missing.
6. Count the sheets you have filed. If it is fewer than ${SHEETS}, take another sheet (step 2); at ${SHEETS}, STOP and do NOT claim again. Also stop on NO MORE WORK. Report only counts.`

const STATUS = { type: 'object', properties: { graded: { type: 'number' }, withCategories: { type: 'number' }, missing: { type: 'number' }, claimedOpen: { type: 'number' } }, required: ['graded', 'missing', 'claimedOpen'] }

async function lane(i) {
  let n = 0
  while (!done && n < ROUNDS) {
    n += 1
    const r = await agent(workerPrompt(`${TAG}${i}-${n}`), { label: `categorise ${TAG}${i}-${n}`, phase: 'Categorise', model: 'haiku' })
    if (SECOND && /NO MORE WORK/i.test(String(r ?? ''))) break      // second-chip mode runs until the claims run out (the supervisor counts only employers missing categories)
  }
}

async function supervisor() {
  let round = 0
  while (!done) {
    round += 1
    const s = await agent(`${PREAMBLE}\n\nRun these two commands from the repository root and return the numbers from the first: 1. bash python/lean/dbc.sh py rubric/rubric_categories.py status   2. bash python/lean/dbc.sh sleep 240 (Bash timeout 280000 ms). Change nothing.`, { label: `supervisor ${round}`, phase: 'Categorise', model: 'haiku', schema: STATUS })
    if (!s) continue
    log(`round ${round}: ${s.withCategories ?? '?'} of ${s.graded} have categories, ${s.missing} missing, ${s.claimedOpen} claimed`)
    if (s.missing === 0 && s.claimedOpen === 0) done = true
  }
  return 'all categorised'
}

const jobs = SECOND ? [] : [supervisor]
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done }
