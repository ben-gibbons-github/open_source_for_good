export const meta = {
  name: 'lean-hidecheck',
  description: 'Pools of haiku reviewers that decide, case by case, whether an employer whose summaries discuss an extreme case is exempt from being hidden',
  phases: [{ title: 'Exempt or hide', detail: 'each reviewer reads the matching sentences and either exempts the employer with a specific reason or leaves it hidden' }],
}
// Launch from the repo root (the owner, 2026-11-07): Workflow({ scriptPath: 'agent/workflows/lean_hidecheck.js', args: { lanes: 4, tag: 'hc', sheetsPerWorker: 3 } })
const LANES = args?.lanes ?? 4
const TAG = args?.tag ?? 'hc'
const SHEETS = args?.sheetsPerWorker ?? 3
const N = args?.perSheet ?? 20
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Edit no files except the one output file named below.`
const prompt = (name) => `${PREAMBLE}

You are ${name}. On the live site an employer is HIDDEN when its published summaries discuss an extreme case: sexual abuse, sexual assault or misconduct, rape, child abuse, murder or homicide, human trafficking, forced labour, embezzlement, money laundering, racketeering and the like. You decide, case by case, whether an employer is EXEMPT from that.

1. Take a sheet: bash python/lean/dbc.sh py lean/hidecheck.py claim ${name} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). Each block is one employer: its name, what it does, and the summary sentences that match a term.
3. Decide for EACH employer:
   - "exempt" ONLY when the term appears as the employer's MISSION or SERVICE (a charity or service for survivors, a rape-crisis or anti-trafficking organisation, a child-protection agency), or as coverage by a publisher (a news outlet reporting on others), or as a general safeguarding or prevention policy, AND no sentence states an allegation, finding, charge, conviction, lawsuit or settlement of such an act by the employer itself or its staff, leaders, teachers, clergy, coaches or officials.
   - "hide" in every other case: a matter is stated about the employer or its people (even an allegation, even old, even a settlement), or you cannot tell. When in doubt, hide.
4. Write one JSON line per employer to out_file (Write tool, the whole file): {"key": "<the heading key exactly, without ##>", "decision": "exempt" | "hide", "reason": "<at least 40 characters: what the term is about in these sentences, and for an exemption that no sentence states such an act by the employer or its people>"}
5. File it: bash python/lean/dbc.sh py lean/hidecheck.py file SHEET OUT_FILE    and fix only the lines it rejects (rewrite the file and file again).
6. Count the sheets you have filed. If fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < 100) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `hidecheck ${TAG}${i}-${n}`, phase: 'Exempt or hide', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break   // a report that says it did NOT see NO MORE WORK, or that it filed work, is not the end (2026-11-12: lanes ended early on 'No NO MORE WORK seen')
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
