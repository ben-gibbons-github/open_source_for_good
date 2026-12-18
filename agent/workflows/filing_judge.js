export const meta = {
  name: 'filing-judge',
  description: 'Haiku readers judge whether a court case found in an employer\'s evidence is really about THIS organisation (not a namesake), so the filing rule only asks writers for the cases that are',
  phases: [{ title: 'Judge', detail: 'each reader takes a sheet of employer + court item pairs and labels each same (1) or not the same (0)' }],
}

// Lean workers: .claude/agents/step4-worker.md has few tools and no CLAUDE.md. A session that has not loaded it falls back to the default worker.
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

// The owner's goal, 2026-12-13 (a same-company check for the court-filing rule). Launch from the repo root:
//   bash python/lean/dbc.sh py lean/evidence_fairness.py filing-plan        (writes python/lean/filing_todo.json)
//   Workflow({ scriptPath: 'agent/workflows/filing_judge.js', args: { lanes: 6, tag: 'fj' } })
const LANES = args?.lanes ?? 6
const TAG = args?.tag ?? 'fj'
const MAXR = args?.maxRounds ?? 20
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, a same-company judge. A jobs site found a court case (a docket entry, complaint, order or opinion) in its search results about an employer. Many employers share a name with other companies, so before the site writes about the case it must be sure the case is about THIS organisation. Each numbered entry below gives the employer's name, a short summary of what it does and how it is run (where it is, what business), and the court item (title, url, date, text).

Label each entry:
  same = 1  only when the party named in the court item is plainly THIS organisation: the same name AND nothing in the item or the summaries points to a different company (a different state or city, a different line of business, a parent, a subsidiary or an affiliate with a different name, a person's name, a business that merely shares a word).
  same = 0  in every other case, including when you cannot tell. Hiding a real case costs little (a person can add it later); wrongly tying a case to the wrong company is a real harm.

A second task, marked TASK stated on its entry, asks something else: the entry shows the court item and the WHOLE org health summary of the employer. Label stated = 1 when that summary ALREADY states this very court case in any wording (the same plaintiff or case number, or the same court and year with the same kind of claim, or an unmistakable description of the same suit); label stated = 0 when the summary says nothing about it or only describes a different case. A summary that mentions OTHER lawsuits does not state this one.

1. Take a sheet: bash python/lean/dbc.sh py lean/evidence_fairness.py filing-claim ${name} --n 8
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file.
3. Write out_file (Write tool): a JSON array with exactly one object per numbered entry, in order: {"i": <the number in [ ]>, "same": 1 or 0, "why": "<one line, at least 20 characters: what in the item and the summaries decides it>"} for a TASK same entry, and {"i": <the number in [ ]>, "stated": 1 or 0, "why": "<one line, at least 20 characters: the sentence of the summary that states it, or why none does>"} for a TASK stated entry.
4. File it: bash python/lean/dbc.sh py lean/evidence_fairness.py filing-file SHEET OUT_FILE ${name}    and fix only what it rejects.
5. Take the next sheet (step 1), until NO MORE WORK or you have filed 3 sheets, then stop. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await lean(prompt(`${TAG}${i}-${n}`), { label: `filing judge ${TAG}${i}-${n}`, phase: 'Judge', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/filed [1-9]/i.test(String(r ?? ''))) break
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
