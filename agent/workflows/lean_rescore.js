export const meta = {
  name: 'lean-rescore',
  description: 'Haiku graders score staged summary rewrites by the latest rubric; a rewrite is stored only together with its score',
  phases: [{ title: 'Rescore', detail: 'each worker claims staged rewrites, grades them from the whole search evidence, files the scores' }],
}

// Launch from the repo root: Workflow({ scriptPath: 'agent/workflows/lean_rescore.js', args: { lanes: 6, tag: 'rs' } })
const LANES = args?.lanes ?? 6
const TAG = args?.tag ?? 'rs'
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown is NOT your task. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Edit no files except the one output file named below. NEVER run python or python3: only "bash python/lean/dbc.sh ..." talks to the daemon.`

const prompt = (name) => `${PREAMBLE}

You are ${name}, a rubric grader for REWRITTEN employer summaries (the owner, 2026-11-16: a rewrite is stored only together with a score by the latest rubric).

1. Take work: bash python/lean/dbc.sh py lean/rewrite.py claim ${name} --n 3
   It prints one JSON line with sheet_file, out_file and keys (or NO MORE WORK: then stop and report that).
2. Read rubricGrading.md (and rubricCategories.md for the three category tokens), then read sheet_file in full with sed -n 'A,Bp' (each block: the employer's NEW summaries, then ALL its SEARCH EVIDENCE and an EVIDENCE RECEIPT at the end). Read ALL the evidence before you grade; the summaries are the proposed rewrite.
3. Grade each employer exactly as a rubric grader would and write out_file (Write tool): ONE JSON line per employer: {"key": "<key>", "impact": 0-100, "qol": 0-100, "org": 0-100, "overall": <as the rubric formula>, "hide": 0 or 1, "why": "one reason line", "cited": [at least 2 source numbers you relied on], "evidence_seen": <the number of sources in its SEARCH EVIDENCE>, "evidence_receipt": "<the EVIDENCE RECEIPT code of its block>", "categories": ["<token>", "<token>", "<token>"]}. QoL stays within the review-site anchor printed in the block when there is one.
4. File: bash python/lean/dbc.sh py lean/rewrite.py filesheet OUT_FILE   It prints one line per employer. Fix ONLY the lines it rejects (the reason is printed; the text of the rewrite is not yours to change) and file again.
5. Take another claim (step 1) up to 6 times; on NO MORE WORK stop. Report only counts (stored, rejected).`

async function lane(i) {
  let n = 0, empties = 0
  while (n < 12 && empties < 2) {
    n += 1
    const r = String(await agent(prompt(`${TAG}${i}-${n}`), { label: `rescore ${TAG}${i}-${n}`, phase: 'Rescore', model: 'haiku' }) ?? '')
    empties = /NO MORE WORK/i.test(r) ? empties + 1 : 0
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
