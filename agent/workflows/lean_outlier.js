export const meta = {
  name: 'lean-outlier',
  description: 'Haiku reviewers read each employer the go green outlier rules flagged (grade, reason, summaries, evidence) and record exempt, regrade or summary',
  phases: [{ title: 'Review outliers', detail: 'each reviewer takes a sheet of flagged employers and decides: the grade is right (exempt), the grade is wrong (regrade) or the org summary lacks a charged matter (summary)' }],
}
// Launch from the repo root, after a green run has written server/cache/outliers.json (the owner, 2026-11-14: popup "Haiku review pool, I sample"; at least 8 workflow runs):
//   Workflow({ scriptPath: 'agent/workflows/lean_outlier.js', args: { lanes: 3, tag: 'o1', maxRounds: 20 } })
const LANES = args?.lanes ?? 3
const TAG = args?.tag ?? 'o1'
const MAXR = args?.maxRounds ?? 20
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, an outlier reviewer. A jobs site grades every employer's Impact, Quality of Life (QoL) and Org Health (0-100) from stored search evidence. Automatic rules flag grades that look odd (two grades far apart, a top grade beside serious-matter wording, a very low Org grade whose org summary names no serious matter, and so on). For each flagged employer you READ its grade, the grader's reason line, its three summaries and its stored evidence, then decide ONE of:

 - "exempt": the grade matches the evidence and the summaries, so the flag is a false alarm (for example the serious-matter words describe work the employer does, such as a child-abuse prevention charity, or the two grades differ for a reason the evidence shows). Say what you checked.
 - "regrade": the grade is wrong (the evidence does not support it, the reason line contradicts the number, or the evidence is about another organisation with a similar name).
 - "summary": the grade is right and the evidence holds the serious matter the grader charged (a regulator finding, death, fine, lawsuit, fraud), but the org summary leaves it out. Say which matter and its evidence number.

Be honest and specific: the note (40+ characters) must name what you read, with evidence numbers [n], and why you decided so. Do not exempt an employer you could not check; if the evidence is unclear choose "regrade".

NEVER run python or python3 (the go green check about python processes fails when workers start any). Read sheets with sed/grep and write the out file with a shell heredoc or the Write tool; only the command "bash python/lean/dbc.sh ..." talks to the database.

1. Take a sheet: bash python/lean/dbc.sh outlier claim ${name} --n 6
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (sed -n 'A,Bp'): for each employer, what flagged it, its grades, the reason line, the three summaries and the evidence list.
3. Write out_file, one JSON line per employer: {"key": "<the heading key>", "decision": "exempt" | "regrade" | "summary", "note": "<what you read and why, with [n] numbers>"}
4. File it: bash python/lean/dbc.sh outlier file SHEET OUT_FILE ${name}   It lists lines it rejects: fix only those and file again.
5. Take the next sheet (step 1), until NO MORE WORK or you have filed 4 sheets, then stop. Report only counts: exempt, regrade, summary.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `outlier ${TAG}${i}-${n}`, phase: 'Review outliers', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/(exempt|regrade|summary)\D{0,12}[1-9]/i.test(String(r ?? ''))) break
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
