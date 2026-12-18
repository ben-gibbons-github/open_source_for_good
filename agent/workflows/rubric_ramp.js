export const meta = {
  name: 'rubric-ramp',
  description: 'Pools of haiku rubric-grading workers under a haiku supervisor and a haiku re-checker, until the target number of employers has rubric grades',
  phases: [{ title: 'Grade', detail: 'workers claim sheets of 25 employers and file rubric grades; a supervisor exports and checks; a re-checker measures agreement' }],
}

// Launch from the repo root (the workers' paths are relative to it):
//   Workflow({ scriptPath: 'agent/workflows/rubric_ramp.js', args: { lanes: 8, sheetsPerWorker: 3, target: 10000, tag: 'a' } })
// args: supervise (1: run this pool's supervisor, default), maxRounds (workers per lane before it stops; default until the target),
// lanes (grading workers at once), sheetsPerWorker (sheets one worker files before it ends), target (employers graded, all
// workflows together, at which every lane stops), tag (names this run's workers), recheck (1: run the re-checker lane, default 1).
// The queue order (vibe grade + size) lives in python/rubric/rubric_db.py (build-queue, claim); a worker only claims, grades, files.
const LANES = args?.lanes ?? 8
const SHEETS = args?.sheetsPerWorker ?? 1   // 1 (2026-12-10): a worker that keeps several sheets re-sends them all on every later call
const AGENT = args?.agentType ?? 'rubric-grader'   // few tools (.claude/agents/rubric-grader.md): about 18k fewer tokens on every call
const TARGET = args?.target ?? 10000
const TAG = args?.tag ?? 'r'
const RECHECK = (args?.recheck ?? 1) === 1
// An extra pool added to a running grading (the owner: while CPU is under 75%, add graders): supervise 0 runs no supervisor (the first
// pool's supervisor exports and checks for everyone) and maxRounds ends each lane by itself after that many workers.
const SUPERVISE = (args?.supervise ?? 1) === 1
const EXPORT = (args?.export ?? 1) === 1   // 0: the supervisor does not export (a regrade under a new rubric version is exported once, at the end)
const MAXR = args?.maxRounds ?? 1e9

const CATLANES = args?.catLanes ?? 1   // haiku workers that only categorise: employers graded without their three category types (rubricCategories.md)
let done = false

const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Use no web search, no outside knowledge of employers, and edit no files except the one output file named below.`

const workerPrompt = (name) => `${PREAMBLE}

You are a rubric grading worker named ${name}. You grade employers' Impact, QoL and Org Health with the rubric, from what each employer's block says and nothing else.

1. Take a sheet: bash python/lean/dbc.sh py rubric/rubric_db.py claim ${name}
   It prints one line of JSON with sheet, read (a list of files), out_file and count. If it prints NO MORE WORK, stop and reply exactly NO MORE WORK.
2. In ONE message, send one Read call for EACH file in the read list, all together, with each path exactly as printed (never one at a time, never sed, never with offset or limit, never searching for a file): they are the rubric, the category list, then the sheet in parts. In section 3 of the rubric, for every mission-driven employer count the ladder marks (S, A, V, L) first. Section 7's overall formula has an exceptional-work lift and floor: follow it exactly.
3. The sheet's parts together are your sheet, in order (an employer's block may continue into the next part). Each block is one employer: its heading, TYPE, WHAT IT DOES (Impact), HOW IT IS RUN (Org Health), STAFF (Quality of Life), and, when it has one, a REVIEW-SITE RATING line computed by code (the QoL anchor of rubric section 4). There is NO search evidence and no receipt (the owner, 2026-12-13, rubric 1.8.0): grade from the three summaries only, and charge a lawsuit or any negative finding only when a summary states it.
4. Grade EVERY employer in the sheet by the rubric, in order. Write one line of JSON per employer to out_file (Write tool, the whole file):
   {"key": "<the heading exactly, without ##>", "impact": 0, "qol": 0, "org": 0, "overall": 0, "hide": 0, "why": "<the largest adjustment in each category (for a mission employer, the ladder marks you counted), then the arithmetic; at most 45 words in all>", "categories": ["<best-fit category>", "<next>", "<next or none>"]}
   categories: exactly three tokens from rubricCategories.md (read it once, with the rubric): the real categories the employer's actual work serves, best first, then none for any place left; never the same real category twice.
   Whole numbers 0-100. overall by rubric section 7 (the weighted base .45*impact + .35*qol + .20*org, plus the exceptional-work lift 0.8*(impact-72) when impact is above 72, rounded half up, at most 98, at least impact when impact is 90 or more; impact itself is never above 97), or the rubric's 55 cap when a grave finding applies; hide = 1 exactly when overall is under 50 or impact is 40 or below.
5. File it: bash python/lean/dbc.sh py rubric/rubric_db.py file SHEET OUT_FILE
   It stores the valid lines and lists the rejected ones with the reason. Fix EVERY mistake it names (rewrite the file with the fixed lines) and run the same command again until nothing is rejected or ungraded: format and arithmetic mistakes, and a QoL that is off its review-site anchor (set QoL within the tolerance it states, or name the real pull in the QoL part of why). Never stop with an employer left ungraded; if QoL is the problem, the anchor is printed on your sheet as REVIEW-SITE RATING. CATEGORY CHIPS (2026-11-23): if the filer says Impact above 60 needs at least one real category chip (or above 50 needs a second) and none of the tokens of rubricCategories.md honestly fits the employer (public-sector bodies such as transit authorities, legislatures and parliament offices often fit none), do NOT invent or stretch a chip: lower that employer's Impact to 60 (or to 50 for the second-chip case) by the rubric's own rules, fix the arithmetic, and file again. You may instead add to that employer's line a "categories" field with exactly three tokens from rubricCategories.md (at least two real ones when Impact is above 50 and the employer honestly fits two), which is stored as its categories.
6. Count the sheets you have filed. If it is fewer than ${SHEETS}, take another sheet (step 1, then in one message Read only its sheet parts); if you have filed ${SHEETS}, STOP and do NOT run claim again (a claimed sheet you never grade blocks those employers). Also stop when claim prints NO MORE WORK. Report only counts: sheets filed and employers graded.`

const recheckPrompt = (name) => `${PREAMBLE}

You are a rubric re-check worker named ${name}. You grade employers by the rubric exactly like a grading worker, but the employers on your sheet were already graded by someone else, and you must not look for or use that grade.

1. bash python/lean/dbc.sh py rubric/rubric_db.py claim-recheck ${name}
   It prints JSON with sheet, read (a list of files) and out_file. If it prints NO MORE WORK, stop and reply exactly NO MORE WORK.
2. In ONE message, send one Read call for EACH file in the read list, all together, with each path exactly as printed (never one at a time, never sed): the rubric, the category list, then the sheet in parts.
3. Grade every employer on the sheet, in order, exactly like a grading worker (ladder marks first for mission employers; the sheet holds the three summaries only, no search evidence) and write out_file (Write tool) with one JSON line per employer {"key", "impact", "qol", "org", "overall", "hide", "why" (at most 45 words), "categories"}; categories = exactly three tokens from rubricCategories.md; whole numbers 0-100; overall by rubric section 7 (base, exceptional-work lift and floor) or the 55 cap; hide = 1 exactly when overall is under 50 or impact is 40 or below.
4. bash python/lean/dbc.sh py rubric/rubric_db.py file SHEET OUT_FILE and fix only the format mistakes it lists. File that one sheet, then STOP.
Report only counts.`

const supervisorPrompt = (round) => `${PREAMBLE}

You are the rubric grading supervisor, round ${round}. Run these commands in order, from the repository root, and report what they print:
1. bash python/lean/dbc.sh sleep 200   (use a Bash timeout of 280000 ms)
2. ${EXPORT ? 'bash python/lean/dbc.sh py rubric/rubric_db.py export' : 'Do NOT run export (the live site stays on the previous rubric version until the owner-visible export at the end).'}
3. bash python/lean/dbc.sh py rubric/rubric_db.py status
4. bash python/lean/dbc.sh py rubric/rubric_db.py check
5. bash python/lean/dbc.sh py rubric/rubric_db.py quality
Return the numbers: graded and queued from the status line, ratePerHour, setAside, the list of lines the check printed after its first line (empty when it printed OK), and the quality line as text. Change nothing.`

const STATUS = {
  type: 'object',
  properties: {
    graded: { type: 'number' }, queued: { type: 'number' }, ratePerHour: { type: 'number' }, setAside: { type: 'number' },
    problems: { type: 'array', items: { type: 'string' } }, quality: { type: 'string' },
  },
  required: ['graded', 'queued', 'problems'],
}

let useType = true      // a session that has not registered the agent file yet falls back to the default worker instead of failing every lane
async function grade(name) {
  const o = { label: `grade ${name}`, phase: 'Grade', model: 'haiku' }
  if (useType) {
    try { return await agent(workerPrompt(name), { ...o, agentType: AGENT }) } catch (e) {
      if (!/not found/.test(String(e))) throw e
      useType = false
      log(`agent type ${AGENT} is not registered in this session: grading with the default worker (about 55k more tokens a call)`)
    }
  }
  return agent(workerPrompt(name), o)
}

let lanesEnded = 0
async function lane(i) {
  let n = 0
  while (!done && n < MAXR) {
    n += 1
    const name = `${TAG}${i}-${n}`
    const r = await grade(name)
    if (r === null || /NO MORE WORK/.test(String(r))) break      // an empty queue or a refused call ends the lane, so a large maxRounds is safe
  }
  // 2026-12-11 (the owner's goal: throughput between the phases): with no supervisor nothing ever set `done`, so the category and recheck lanes looped
  // (each round a worker that sleeps 170 s) for hours after every grading lane had ended: five finished regrades stayed "running" and kept spending agents.
  // The pool now ends when its last grading lane does.
  lanesEnded += 1
  if (!SUPERVISE && lanesEnded >= LANES) done = true
}

const catPrompt = (name) => `${PREAMBLE}

You are a category worker named ${name}. You give each employer its three category types from what its block says and nothing else.

1. Read rubricCategories.md once (the list of tokens and how to choose).
2. Take a sheet: bash python/lean/dbc.sh py rubric/rubric_categories.py claim ${name}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, run: bash python/lean/dbc.sh sleep 170 (Bash timeout 200000 ms) and then stop and report that.
3. Read sheet_file in parts (sed -n 'A,Bp' FILE if lines are cut). Each block is one employer.
4. For EVERY employer in the sheet, in order, write one JSON line to out_file (Write tool, the whole file): {"key": "<the heading exactly, without ##>", "categories": ["<best fit>", "<next>", "<next or none>"]}. Exactly three tokens: the real categories its actual work serves, best first, then none; never the same real category twice.
5. File it: bash python/lean/dbc.sh py rubric/rubric_categories.py file SHEET OUT_FILE, fix only the lines it rejects, run it again until nothing is rejected or missing. File that one sheet, then STOP. Report only counts.`

async function catLane(i) {
  let n = 0
  while (!done) {
    n += 1
    await agent(catPrompt(`${TAG}cat${i}-${n}`), { label: `categorise ${TAG}cat${i}-${n}`, phase: 'Grade', model: 'haiku' })
  }
}

async function recheckLane() {
  let n = 0
  while (!done && n < (args?.recheckRounds ?? 1e9)) {
    n += 1
    const r = await agent(recheckPrompt(`${TAG}rc-${n}`), { label: `recheck ${TAG}rc-${n}`, phase: 'Grade', model: 'haiku', agentType: AGENT })
    if (r === null || /NO MORE WORK/.test(String(r))) break
  }
}

async function supervisor() {
  let round = 0
  while (!done) {
    round += 1
    const s = await agent(supervisorPrompt(round), { label: `supervisor ${round}`, phase: 'Grade', model: 'haiku', schema: STATUS })
    if (!s) continue
    log(`round ${round}: ${s.graded} graded, ${s.queued} queued, ${s.ratePerHour ?? '?'}/h; ${s.problems.length ? 'PROBLEMS: ' + s.problems.join(' | ') : 'check OK'}; ${s.quality ?? ''}`)
    if (s.graded >= TARGET || s.queued === 0) done = true
  }
  return 'target reached'
}

const jobs = SUPERVISE ? [supervisor] : []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
if (RECHECK) jobs.push(recheckLane)
for (let i = 1; i <= CATLANES; i += 1) jobs.push(() => catLane(i))
await parallel(jobs)
return { done, target: TARGET }
