export const meta = {
  name: 'lean-hide-judge',
  description: 'Haiku readers judge whether summary sentences that match a hide-policy keyword really tie a hide-worthy matter to the employer',
  phases: [{ title: 'Judge', detail: 'each reader takes a sheet of employer/category matches and labels each hide or ok' }],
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

// Launch from the repo root (the owner, 2026-11-11): Workflow({ scriptPath: 'agent/workflows/lean_hide_judge.js', args: { lanes: 10, tag: 'hj', maxRounds: 40 } })
const LANES = args?.lanes ?? 10
const TAG = args?.tag ?? 'hj'
const MAXR = args?.maxRounds ?? 40
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super, then report counts.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, a hide-policy judge. A jobs site HIDES an employer from its job board when its summaries tie it to a serious matter. Each numbered entry below names an employer, a CATEGORY and up to 3 summary sentences that matched a keyword list for that category. A keyword match is only a candidate: decide whether the sentences really tie that serious matter to THIS employer. Label each entry exactly one of:

  hide  The sentences report a serious matter of that category tied to this employer (or, for harmful_business, say it is the employer's own business): severe_legal = the employer, its owner or its leaders are criminally charged, indicted, convicted or pleaded guilty (not a contract with a prosecutor's office, not a person who is a customer or victim); severe_regulatory = a regulator's consent decree or order, a revoked or suspended licence, debarment, a closure order or decertification against it for wrongdoing; worker_protection_serious = wage theft, child labour, forced labour or a wilful safety violation BY the employer (not an anti-slavery policy or a supply-chain risk statement); physical_safety_serious = workers killed or seriously hurt at its workplaces, or a serious safety citation (not injuries it TREATS or prevents); scam = it is, or was found to be, a scam, pay-to-work or multi-level marketing (not a phishing attack against it, not a fraud-awareness warning); harmful_business = defence or weapons manufacture, gambling, crypto, coal or oil and gas production, payday lending or tobacco is its core business (not a nonprofit serving veterans, not an employer that merely has such a client).
  ok    Anything else: a keyword used for something else, a matter about another party, a policy or prevention statement, a victim's or a service's description, a historic matter clearly resolved without wrongdoing, a regulator's routine record with no wrongdoing.

Be careful and consistent: hiding an employer is serious, and hiding a good one is a real harm, so label hide only when the sentences really show it. When the sentences are about this employer's own conduct and the matter is serious, label hide.

1. Take a sheet: bash python/lean/dbc.sh py lean/hide_judge.py claim ${name} --n 12
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file.
3. Write out_file (Write tool): {"labels": [{"key": "<the employer key>", "category": "<category>", "label": "hide" or "ok", "why": "<one line, 20+ characters, what the sentences show>"}, ...]} with exactly one entry per numbered entry, in order. The key is NOT printed on the sheet: read it from the file python/lean/work/<SHEET>.meta.json (a JSON list in the same order, each with key and category) and copy it.
4. File it: bash python/lean/dbc.sh py lean/hide_judge.py file SHEET OUT_FILE ${name}    and fix only what it rejects.
5. Take the next sheet (step 1), until NO MORE WORK or you have filed 3 sheets, then stop. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await lean(prompt(`${TAG}${i}-${n}`), { label: `hide judge ${TAG}${i}-${n}`, phase: 'Judge', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/filed [1-9]/i.test(String(r ?? ''))) break
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
