export const meta = {
  name: 'lean-rule-audit',
  description: 'Pools of fresh haiku readers that audit every rule of the rule book: they read 12 random sentences a rule catches and judge whether each really has the defect the rule describes',
  phases: [{ title: 'Audit rules', detail: 'each reader takes a sheet of rules it did not write, judges every sentence true/false against the rule\'s description, and files the verdicts' }],
}
// Launch from the repo root (the owner, 2026-11-11: "once you hit 1000 rules, trim down the ruleset to only keep the rules that actually catch real issues ... audit them for quality"):
//   Workflow({ scriptPath: 'agent/workflows/lean_rule_audit.js', args: { lanes: 16, tag: 'au', maxRounds: 100 } })
// Afterwards: bash python/lean/dbc.sh py lean/rule_book.py audit-status ; bash python/lean/dbc.sh py lean/rule_book.py trim [--apply]
const LANES = args?.lanes ?? 12
const TAG = args?.tag ?? 'au'
const MAXR = args?.maxRounds ?? 100
const N = args?.rulesPerSheet ?? 4
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super, then report counts.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, an independent auditor of sentence rules. Employer summaries on a jobs site are checked by regular-expression rules; a sentence that matches a rule is rewritten or deleted. Another worker wrote each rule. You did not. Your job is to find out whether each rule catches REAL defects or only harmless sentences.

1. Take a sheet: bash python/lean/dbc.sh py lean/rule_book.py audit-claim ${name} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file. For each rule it shows WHAT THE RULE SAYS IS WRONG with the sentences it catches, then numbered sentences the rule actually caught (employer key / field, then the sentence).
3. For EVERY numbered sentence decide: does THIS sentence really have the defect the rule describes, such that a careful editor of a fair, sourced summary would want it fixed or removed? Answer true only when it does. Answer false when the sentence is fine: when it is a properly attributed statement of what a named source says, when the supposed defect is not actually present (the year, court or source IS given nearby; the figure IS sourced; the reasoning IS the source's own), or when the match is a coincidence of words. Be strict and honest: a rule that catches fine sentences is harmful, and you are the check on it. Do not guess to be agreeable.
4. Write one JSON line per rule to out_file (Write tool, the whole file): {"id": "<the rule id exactly>", "defect": [true, false, ...], "note": "<one line, 30+ characters: what the sentences show and why you judged as you did>"} with exactly one true/false per numbered sentence of that rule, in order.
5. File it: bash python/lean/dbc.sh py lean/rule_book.py audit-file SHEET OUT_FILE ${name}    and fix only the lines it rejects (rewrite the file with corrected lines and file again).
6. Take the next sheet (step 1) until NO MORE WORK or you have filed 3 sheets, then stop. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `rule audit ${TAG}${i}-${n}`, phase: 'Audit rules', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/filed [1-9]/i.test(String(r ?? ''))) break
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
