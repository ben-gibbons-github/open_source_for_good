export const meta = {
  name: 'lean-review',
  description: 'Pools of haiku reviewers that read held lean answers against their search results and release, reject or keep each one',
  phases: [{ title: 'Review', detail: 'reviewers claim sheets of held answers with their evidence; release only what the evidence supports and states no matter against the employer' }],
}

// Launch from the repo root:
//   Workflow({ scriptPath: 'agent/workflows/lean_review.js', args: { lanes: 9, scope: 'rewrite', tag: 'rv' } })
// args: lanes (reviewers at once), scope ('rewrite': the medal-era employers being rewritten first; 'all': every held answer), tag, sheetsPerWorker.
const LANES = args?.lanes ?? 9
const SCOPE = args?.scope ?? 'all'
const TAG = args?.tag ?? 'rv'
const SHEETS = args?.sheetsPerWorker ?? 3
const THIRD = SCOPE === 'rewrite3' || SCOPE === 'keeps'   // third pass: drop what cannot be verified, release the rest
const SECOND = SCOPE === 'rewrite2'   // second opinion on a first reviewer's `keep`

const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Use no web search, no outside knowledge of employers, and edit no files except the one output file named below.`

const prompt = (name) => `${PREAMBLE}

You are a lean answer reviewer named ${name}. You read held answers against the search results they were written from. Nothing is released unread.

1. Take a sheet: bash python/lean/dbc.sh py lean/lean_db.py review-claim ${name} --scope ${SCOPE}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (long lines: sed -n 'A,Bp' FILE). Each block is one employer: its three summaries, its grade, and the EVIDENCE (the search results, numbered [1], [2] ...).
3. For EVERY employer, check each sentence of each summary:
   - the number(s) in [n] point at a result in the EVIDENCE, and that result's text actually says what the sentence says (names, figures, dates, what the employer does);
   - the sentence names its source ("an article from X says", "its own website says", "a Glassdoor page shows") and does not state a source's claim as bare fact;
   - no person is named; nothing is claimed that no result says.
   Then decide:
   - "release": every sentence is supported by a result you matched AND worded as that named source's claim (an allegation is worded as an allegation, never as fact), whether or not it states a lawsuit, fine, violation, investigation, allegation, death, abuse, layoff or other matter against the employer (the owner, 2026-11-06: Haiku reviewers release findings too; a stated finding is fine when it is accurate and attributed);
   - "keep": ONLY when you cannot judge it (the evidence block is missing or unreadable). A matter stated against the employer is NOT a reason to keep: if every sentence is supported and attributed, release it, however serious the matter;${SECOND ? `
   THIS IS A SECOND OPINION on an answer a first reviewer kept for a person. You may release it when EVERY stated matter (a) is backed by a result you matched sentence by sentence, (b) is worded as that named source's claim ("an article from X reports ...", "a court record says ..."), never as bare fact, (c) is not a grave finding (no death, abuse, trafficking, fraud conviction, harassment by a leader, or similar) and does not hide the employer. If any matter is grave or only partly supported, keep it for a person; if any sentence is wrong, reject it.` : ''}
${THIRD ? `
   THIS IS THE THIRD PASS (the owner's instruction: drop what cannot be verified). Instead of rejecting for an unsupported or misattributed sentence, list the phrase that identifies each such sentence in a "drop" array and still release: those sentences are removed and the rest published. Use this rule: release with a drop list when every REMAINING sentence is backed by a result you matched, worded as that named source's claim, and the summaries would still be long enough (impact 100 words, org 50, staff 25 after the drops; count them). Reject only when dropping would leave a summary under its floor or the evidence is missing. A stated finding of any severity (a fine, a layoff, a safety citation, a death, an abuse or sexual-assault allegation, a fraud conviction) is fine to release when every claim is supported and attributed; an allegation keeps the word allegation and says who made it. Never name a person: say the chief executive, a manager.` : ''}
   - "reject": any sentence is unsupported, wrong, misattributed, or names a person (the employer goes back to be rewritten).
4. Write one JSON line per employer to out_file (Write tool, the whole file): {"key": "<the heading key exactly, without ##>", "verdict": "release" | "keep" | "reject", "drop": ["<a phrase from each sentence to remove; omit when none>"], "note": "<what you checked: which results you matched to which sentences, and the reason for keep or reject; at least 40 characters>"}
5. File it: bash python/lean/dbc.sh py lean/lean_db.py review-file SHEET OUT_FILE   and fix only the lines it rejects.
6. Count the sheets you have filed. If it is fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`

async function lane(i) {
  let n = 0
  while (true) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `review ${TAG}${i}-${n}`, phase: 'Review', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break   // a report that says it did NOT see NO MORE WORK, or that it filed work, is not the end (2026-11-12: lanes ended early on 'No NO MORE WORK seen')
    if (n > 400) break
  }
}

const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true, scope: SCOPE }
