export const meta = {
  name: 'lean-absence-tighten',
  description: 'Haiku workers tighten the coverage rules that flag ok sentences: a narrower pattern that keeps every bad sentence only that rule catches',
  phases: [{ title: 'Tighten', detail: 'each worker takes rules with the sentences they wrongly flag and writes a stricter pattern, checked against the labels' }],
}
// Launch from the repo root (the owner's answer, 2026-11-12: tighten the rules first):  Workflow({ scriptPath: 'agent/workflows/lean_absence_tighten.js', args: { lanes: 12, tag: 'tg', maxRounds: 30 } })
// Afterwards: bash python/lean/dbc.sh py lean/rule_book.py tighten-apply ; bash python/lean/dbc.sh py lean/rule_book.py catch-up
const LANES = args?.lanes ?? 12
const TAG = args?.tag ?? 'tg'
const MAXR = args?.maxRounds ?? 30
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super, then report counts.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, a rule tightener. A rule of the rule book is a regular expression that flags sentences of employer summaries that assert what a source or search does NOT contain, or that reflect on the site's own scoring or search. Some rules also flag sentences that readers labelled OK (a plain statement of what a named source says). Your job: write a TIGHTER pattern for each rule on your sheet that stops flagging the OK sentences but keeps flagging the BAD ones.

1. Take a sheet: bash python/lean/dbc.sh py lean/rule_book.py tighten-claim ${name} --n 5
   It prints one line of JSON with sheet_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file. For each rule it shows the pattern, its note, BAD sentences it must keep catching (those marked sole-covered are caught by no other rule: ALL of them must still match your new pattern) and OK sentences it wrongly flags.
3. For each rule, work out what separates the BAD sentences from the OK ones (usually a word that makes it a statement about the SOURCE or the SCORING, versus the employer; or a context word the OK sentences lack) and write a stricter pattern: add a required context word, a lookahead that excludes the OK shape, or narrow an alternation. The pattern is case-insensitive and must be valid in BOTH Python and JavaScript: no (?P<name>), no inline flags such as (?i), no \\A or \\Z; use \\b, (?:...), |, [^.]{0,60}.
4. Test and record it: bash python/lean/dbc.sh py lean/rule_book.py tighten-propose RULE_ID 'NEW_PATTERN'
   It refuses when a sole-covered bad sentence would no longer be caught (it prints one) or when the pattern still flags more than half of the OK sentences; adjust and try again, at most 3 tries per rule, then move on (a rule you cannot tighten is left as it is).
5. When every rule on the sheet is recorded or given up, take the next sheet (step 1), until NO MORE WORK or you have done 3 sheets, then stop. Report only counts: rules tightened and given up.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `tighten ${TAG}${i}-${n}`, phase: 'Tighten', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/tightened [1-9]|recorded [1-9]/i.test(String(r ?? ''))) break
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
