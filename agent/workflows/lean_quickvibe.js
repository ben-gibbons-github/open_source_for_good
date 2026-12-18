export const meta = {
  name: 'lean-quickvibe',
  description: 'Pools of haiku readers that give every employer a quick vibe grade from its name, location and a small slice of job postings',
  phases: [{ title: 'Quick vibe', detail: 'each reader grades a sheet of employers on vibes and what the model already knows about the company' }],
}
// Launch from the repo root (the owner, 2026-11-07, howToVibeGrade.md section 16):
//   Workflow({ scriptPath: 'agent/workflows/lean_quickvibe.js', args: { lanes: 4, tag: 'qv', sheetsPerWorker: 2 } })
const LANES = args?.lanes ?? 4
const TAG = args?.tag ?? 'qv'
const SHEETS = args?.sheetsPerWorker ?? 2
const N = args?.perSheet ?? 100
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Edit no files except the one output file named below.`
const prompt = (name) => `${PREAMBLE}

You are a quick vibe reader named ${name}. A vibe grade is an ESTIMATE of an employer's grades, given on vibes from its name, location and a small slice of its job postings. If you have heard of the company, grade it from what you already know about it.

1. Take a sheet: bash python/lean/dbc.sh py vibe/quick_vibe.py claim ${name} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). Its header says how to grade. Each block is one employer: NAME, LOCATION and one or two JOB lines.
3. Grade EVERY employer, in the sheet's order, with whole numbers 0 to 100: overall, impact (the good it does in the world), org (how well and honestly it is run), qol (what it is like to work there); hide is 1 exactly when overall is under 50, else 0; why is one line of 15+ characters saying what the company is and the vibe that gave the grades. About 65 is a typical employer; a company you know well to be harmful or badly run grades low; a respected nonprofit, hospital or public-service employer grades high on impact. You may use your built-in WebSearch tool on a company you do not know, but you do not have to. Never use any other search API, and never open any file but the sheet.
4. Write one JSON line per employer to out_file (Write tool, the whole file): {"key": "<the heading key exactly, without ##>", "overall": 0, "impact": 0, "org": 0, "qol": 0, "hide": 0, "why": "<one line>"}
5. File it: bash python/lean/dbc.sh py vibe/quick_vibe.py file SHEET OUT_FILE    and fix only the lines it rejects (rewrite the file and file again).
6. Count the sheets you have filed. If fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < (args?.maxRounds ?? 400)) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `quickvibe ${TAG}${i}-${n}`, phase: 'Quick vibe', model: 'haiku' })
    if (r === null || /BLOCKED|not allowed|stopped before/i.test(String(r))) break      // 2026-12-10: 247 blocked workers ran one after another because nothing stopped the lane
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break   // a report that says it did NOT see NO MORE WORK, or that it filed work, is not the end (2026-11-12: lanes ended early on 'No NO MORE WORK seen')
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
