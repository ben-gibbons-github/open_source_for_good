export const meta = {
  name: 'haiku-check',
  description: 'Pools of HAIKU workers: the one review of every employer summary, 10 checks each with 10 different prompts, for things that would get us sued and impact openings that do not say what the employer does (go green step 4), plus defenders and calibration readers',
  phases: [
    { title: 'Haiku check', detail: 'each Haiku worker takes a sheet for one prompt variant (2 employers, sensitive sentences with their cited page text), files suit ok/wrong with a category and quote per flag, and opening ok/bad' },
    { title: 'Defend', detail: 'a Haiku defender reads the cited pages of each nominated sentence (one flag with a verified quote, or two flags), then keeps, softens or drops it' },
    { title: 'Follow up', detail: 'a Haiku worker with web search checks what happened next to each lawsuit or event sentence (dismissed, settled, called off, another party); findings go to the defender' },
    { title: 'Calibrate', detail: 'Haiku readers check golden summaries and golden summaries with one confirmed-wrong sentence put back, blind, to measure each variant' },
  ],
}

// Lean workers (2026-12-10, the owner: "optimize step 4"): .claude/agents/step4-worker.md has few tools and no CLAUDE.md, about 60k fewer tokens on every call. A session that has not loaded it falls back to the default worker.
async function lean(prompt, opts) {
  if (leanOk !== false) {
    try { return await agent(prompt, { ...opts, agentType: 'step4-worker' }) } catch (e) {
      if (!/not found/.test(String(e))) throw e
      leanOk = false
      log('agent type step4-worker is not loaded in this session: using the default worker')
    }
  }
  return agent(prompt, opts)
}
var leanOk

// The owner, 2026-12-07: "remove all sonnet checks and convert them to using haiku instead ... Consolidate all of the haiku checks into a single check. One check that checks each whole summary 10 different times
// looking for all the issues we want ... Use 10 slightly different prompts ... Remember, Haiku only!"  Accuracy upgrade the same day ("do all of those"): page text on the sheet, a category and quote per flag,
// agreement before a drop, a defender who reads the full pages before any drop (keep / soften / drop), smaller sheets, worked examples, and blind calibration of the variants.
// The ten prompt variants live in python/lean/suitcheck.py (VARIANTS). Launch from the repo root, several runs at once (the claim leases stop two workers taking one check):
//   Workflow({ scriptPath: 'agent/workflows/suit_check.js', args: { lanes: 12, tag: 'hc1', defenders: 1, calibrators: 0 } })   then hc2, hc3, ...
const LANES = args?.lanes ?? 12
const TAG = args?.tag ?? 'hc'
const N = args?.perSheet ?? 2
const SHEETS = args?.sheetsPerWorker ?? 4
const MAXR = args?.maxRounds ?? 300
const DEF = args?.defenders ?? 2      // bench 2026-12-07: readers only nominate (one evidence-backed flag or two flags), so the defender does more of the work
const CAL = args?.calibrators ?? 0
const OC = args?.outcomes ?? 0      // 2026-12-17: second stage over the web follow-up's ok verdicts: do its own notes report a later outcome the sentence leaves out (no new search)
const FU = args?.followups ?? 4      // the owner, 2026-12-07: web-search follow-up of every lawsuit / event sentence (bench f01)
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, then report counts.`
const RULES = `Rules: python ONLY via \`bash python/lean/dbc.sh py lean/<script>.py\` (NEVER python or python3 in any form), no semicolons in shell args, edit no files except the output file the sheet names (with the Write tool), do not start go green, pools or the daemon, never search the repository, its caches or databases (no grep, find or sqlite3): judge from the sheet.`
const checkPrompt = (name) => `${PREAMBLE}

You are ${name}, a reviewer for a jobs website that publishes AI-written summaries of employers. ${RULES}

1. Take a sheet: bash python/lean/dbc.sh py lean/suitcheck.py claim ${name} --n ${N}
   It prints one JSON line with sheet_file, out_file, variant and keys. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). Its top holds the CHECK INSTRUCTIONS and worked examples for this sheet: follow them exactly. Each employer block holds its three summaries, then every sensitive sentence with the text of its cited pages right under it.
3. Write out_file as the sheet says (one JSON line per employer; every flag with a category, and a quote copied exactly from the source text for the contradiction categories), then run the file command the sheet gives. Fix only the lines it rejects and file those again.
4. Count your sheets. If fewer than ${SHEETS}, take another (step 1); at ${SHEETS}, STOP. Report only counts (employers filed, suit wrong, opening bad).`
const defendPrompt = (name) => `${PREAMBLE}

You are ${name}, a DEFENDER for a jobs website that publishes AI-written summaries of employers. ${RULES}

1. Take a sheet: bash python/lean/dbc.sh py lean/suitcheck.py defend-claim ${name} --n 3
   If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). Follow its DEFENDER INSTRUCTIONS exactly: for each sentence read the checkers' complaints and its cited page text, then keep (with a supporting quote), soften (a corrected sentence with the same [n] markers, and a quote) or drop.
3. Write out_file as the sheet says, then run the defend-file command it gives. Fix only the lines it rejects and file those again.
4. Take up to 3 sheets in all, then STOP. Report only counts (kept, softened, dropped).`
const followPrompt = (name) => `${PREAMBLE}

You are ${name}, a fact checker for a jobs website that publishes AI-written summaries of employers. ${RULES} You MAY and MUST use the WebSearch tool for the searches the sheet asks for (never fetch pages another way).

1. Take a sheet: bash python/lean/dbc.sh py lean/suitcheck.py followup-claim ${name} --n 3
   If it prints NO MORE WORK, stop and report that.
2. Read sheet_file (sed -n 'A,Bp' FILE). Follow its FOLLOW-UP CHECK instructions exactly: 2 to 4 web searches per sentence about what happened next.
3. Write out_file as the sheet says, then run the followup-file command it gives. Fix only the lines it rejects and file those again.
4. Take up to 3 sheets in all, then STOP. Report only counts (ok, outdated, other_org, unknown).`
const outcomePrompt = (name) => `${PREAMBLE}

You are ${name}, a reader for a jobs website that publishes AI-written summaries of employers. ${RULES} Do NOT search the web: use only the sheet's two texts.

1. Take a sheet: bash python/lean/dbc.sh py lean/suitcheck.py outcome-claim ${name} --n 6
   If it prints NO MORE WORK, stop and report that.
2. Read sheet_file (sed -n 'A,Bp' FILE). Follow its OUTCOME RECHECK instructions exactly.
3. Write out_file as the sheet says, then run the outcome-file command it gives. Fix only the lines it rejects and file those again.
4. Take up to 6 sheets in all, then STOP. Report only counts (yes, no).`
const calibPrompt = (name) => `${PREAMBLE}

You are ${name}, a reviewer for a jobs website that publishes AI-written summaries of employers. ${RULES}

1. Take a sheet: bash python/lean/dbc.sh py lean/suitcheck.py calib-claim ${name}
   If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). Follow its CHECK INSTRUCTIONS exactly, as for any sheet.
3. Write out_file as the sheet says, then run the file command it gives (calib-file).
4. Take up to 4 sheets in all, then STOP. Report only counts.`
const noWork = (r) => /NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|employers?|kept|softened|dropped|outdated|unknown)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))
async function lane(kind, i) {
  let n = 0
  let dead = 0
  let idle = 0
  while (n < MAXR) {
    n += 1
    const name = `${TAG}${kind === 'check' ? '' : kind[0]}${i}-${n}`
    const p = kind === 'check' ? checkPrompt(name) : kind === 'defend' ? defendPrompt(name) : kind === 'follow' ? followPrompt(name) : kind === 'outcome' ? outcomePrompt(name) : calibPrompt(name)
    const r = await lean(p, { label: `haiku ${kind} ${name}`, phase: kind === 'check' ? 'Haiku check' : kind === 'defend' ? 'Defend' : kind === 'follow' ? 'Follow up' : kind === 'outcome' ? 'Outcome recheck' : 'Calibrate', model: 'haiku' })
    if (r == null) { dead += 1; if (dead >= 5) break } else dead = 0      // five dead agents (login or limit errors) in a row end the lane
    if (noWork(r)) {
      idle += 1      // a lane waits for work while the others run: it ends after IDLE empty claims in a row (defenders 3, readers 1 unless args.idle says more: a long run that must see the flag, defend, soften, re-check loop through, 2026-12-09)
      if (idle >= (args?.idle ?? (kind === 'defend' ? 3 : 1))) break
    } else idle = 0
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane('check', i))
for (let i = 1; i <= DEF; i += 1) jobs.push(() => lane('defend', i))
for (let i = 1; i <= CAL; i += 1) jobs.push(() => lane('calib', i))
for (let i = 1; i <= FU; i += 1) jobs.push(() => lane('follow', i))
for (let i = 1; i <= OC; i += 1) jobs.push(() => lane('outcome', i))
await parallel(jobs)
return { done: true }
