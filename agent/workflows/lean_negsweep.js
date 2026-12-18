export const meta = {
  name: 'lean-negsweep',
  description: 'An army of HAIKU readers sweeps every published summary for negative sentences that name no source or give no date, and logs each through the daemon',
  phases: [{ title: 'Sweep', detail: 'each reader takes a sheet of employers, judges every candidate sentence: negative? named source? dated / undated / missing a date' }],
}
// Launch from the repo root (the owner, 2026-11-26: "use an army of haikus to do the sweep and collect all negative sentences without either a source, or a source but no date").
//   Workflow({ scriptPath: 'agent/workflows/lean_negsweep.js', args: { lanes: 16, tag: 'ns', sheetsPerWorker: 3, perSheet: 8, maxRounds: 200 } })
// Python side: python/lean/negsweep.py (plan, claim, file, report). Run `bash python/lean/dbc.sh py lean/negsweep.py plan` first.
const LANES = args?.lanes ?? 16
const TAG = args?.tag ?? 'ns'
const SHEETS = args?.sheetsPerWorker ?? 3
const N = args?.perSheet ?? 8
const MAXR = args?.maxRounds ?? 200
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, then report counts.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, a careful reader of employer summaries. Each summary sentence that says something UNFAVOURABLE about the employer must name where it comes from AND carry a date (a year, or the word "undated"). You judge candidate sentences for that.

For EVERY candidate sentence on your sheet decide three things:
  negative  true when the sentence states something unfavourable about the EMPLOYER: legal trouble, an incident or breach, a fine, a complaint, a layoff or cut, poor pay or conditions, staff problems (stress, turnover, workload, instability), financial trouble, criticism, a regulator's or auditor's finding. false for a neutral description, a positive fact, a mission statement, a client or community problem the employer works on, a vacancy listing, or a statement that nothing was found.
  source    true when the sentence names its source in words ("according to a Built In page", "the Houston Chronicle reports", "a Glassdoor review says", "its own website", "an OSHA record"); false when it states the claim bare, with only a [n] marker or nothing.
  date      "dated" when the sentence itself states a year or month and year (for example "in 2024", "updated June 2026"); "undated" when it says the source is undated ("on an undated page", "in an undated source"); "missing" when it gives neither.

1. Take a sheet: bash python/lean/dbc.sh py lean/negsweep.py claim ${name} --n ${N}${args?.rest ? ' --rest' : ''}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file (Read tool). Each block: "## key", NAME, then candidate sentences, each with an id like [o3] and the cited sources' site, title and stored date.
3. Write one JSON line per employer to out_file (Write tool, the whole file): {"key": "<the heading key exactly, without ## >", "answers": [{"id": "o3", "negative": true, "source": false, "date": "missing", "note": "short reason"}, ...]}. Answer EVERY id of the employer, no more, no less; use only the ids shown.
4. File it: bash python/lean/dbc.sh py lean/negsweep.py file SHEET OUT_FILE    and fix only the lines it rejects (rewrite the file with corrected lines and file again).
5. Count the sheets you have filed. If fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `negsweep ${TAG}${i}-${n}`, phase: 'Sweep', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
