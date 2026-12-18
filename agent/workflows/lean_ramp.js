export const meta = {
  name: 'lean-ramp',
  description: 'Pools of haiku workers under a haiku supervisor: summaries, rubric grade and three categories for every employer, with the searches done by the claim step',
  phases: [{ title: 'Lean', detail: 'workers claim sheets of 8 searched employers, write summaries + grade + categories; the supervisor reports status and publishes' }],
}

// Launch from the repo root:
//   Workflow({ scriptPath: 'agent/workflows/lean_ramp.js', args: { lanes: 9, sheetsPerWorker: 3, tag: 'a', supervise: 1 } })
// args: lanes (workers at once, max 9 a workflow), sheetsPerWorker, maxRounds (workers per lane), tag, supervise (1: this pool's supervisor, which
// reports the numbers and stops every lane when the queue is empty or the spend cap is reached).
const LANES = args?.lanes ?? 9
const SHEETS = args?.sheetsPerWorker ?? 3
const TAG = args?.tag ?? 'a'
const MAXR = args?.maxRounds ?? 1e9
const SUPERVISE = (args?.supervise ?? 1) === 1
let done = false

const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Use no web search (the claim step already searched), no outside knowledge of employers, and edit no files except the one output file named below.`

const workerPrompt = (name) => `${PREAMBLE}

You are a lean employer worker named ${name}.

1. Read leanWorker.md, rubricGrading.md and rubricCategories.md once each (Read tool, parts of about 150 lines).
2. Take a sheet: bash python/lean/dbc.sh py lean/lean_db.py claim ${name}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
3. Read sheet_file in parts (long lines: use sed -n 'A,Bp' FILE if the Read tool cuts them). Each block is one employer with its search results.
4. For EVERY employer in the sheet, in order, write one JSON line to out_file (Write tool, the whole file) exactly as leanWorker.md says.
5. File it: bash python/lean/dbc.sh py lean/lean_db.py file SHEET OUT_FILE
   It lists rejected lines with the reason; fix only those (rewrite the file) and file again until nothing is rejected or missing.
6. Count the sheets you have filed. If it is fewer than ${SHEETS}, take another sheet (step 2); at ${SHEETS}, STOP and do NOT claim again. Also stop on NO MORE WORK. Report only counts.`

const STATUS = { type: 'object', properties: { queue: { type: 'number' }, claimedOpen: { type: 'number' }, published: { type: 'number' }, ready: { type: 'number' }, held: { type: 'number' }, spentUsd: { type: 'number' }, capUsd: { type: 'number' } }, required: ['queue', 'claimedOpen'] }

async function lane(i) {
  let n = 0
  while (!done && n < MAXR) {
    n += 1
    const r = await agent(workerPrompt(`${TAG}${i}-${n}`), { label: `lean ${TAG}${i}-${n}`, phase: 'Lean', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break   // a report that says it did NOT see NO MORE WORK, or that it filed work, is not the end (2026-11-12: lanes ended early on 'No NO MORE WORK seen')   // nothing left to claim: the lane ends instead of starting idle workers
  }
}

async function supervisor() {
  let round = 0
  while (!done) {
    round += 1
    const s = await agent(`${PREAMBLE}\n\nRun these commands from the repository root and return the numbers: 1. bash python/lean/dbc.sh py lean/lean_db.py status (its "answers" object has the counts by status: published, ready, held; also queue, claimedOpen, spentUsd, capUsd)   2. bash python/lean/dbc.sh sleep 240 (Bash timeout 280000 ms). Change nothing else.`, { label: `supervisor ${round}`, phase: 'Lean', model: 'haiku', schema: STATUS })
    if (!s) continue
    log(`round ${round}: queue ${s.queue}, in flight ${s.claimedOpen}, published ${s.published ?? '?'}, held ${s.held ?? '?'}, spent $${s.spentUsd ?? '?'} of $${s.capUsd ?? '?'}`)
    if ((s.queue === 0 && s.claimedOpen === 0) || (s.capUsd && s.spentUsd >= s.capUsd - 0.5)) done = true
  }
  return 'finished'
}

const jobs = SUPERVISE ? [supervisor] : []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done }
