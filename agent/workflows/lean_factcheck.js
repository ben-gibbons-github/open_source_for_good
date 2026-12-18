export const meta = {
  name: 'lean-factcheck',
  description: 'Pools of haiku reviewers that re-check published employer summaries for factual and citation accuracy, with web search, counting every review',
  phases: [{ title: 'Fact-check', detail: 'reviewers claim the least-reviewed, most serious employers, verify each finding against its sources and the web, and correct what is wrong' }],
}

// Launch from the repo root (the owner, 2026-11-06, part 4 of the goal):
//   Workflow({ scriptPath: 'agent/workflows/lean_factcheck.js', args: { lanes: 9, tag: 'fc', sheetsPerWorker: 3 } })
// Every review adds one to the employer's review counter (python/lean/factcheck.py); the order is lowest count first, then the most serious matters.
const LANES = args?.lanes ?? 9
const TAG = args?.tag ?? 'fc'
const SHEETS = args?.sheetsPerWorker ?? 3
const N = args?.perSheet ?? 5
const ONLY = args?.key ?? null          // one named employer: bash python/lean/dbc.sh py lean/factcheck.py claim NAME --key "<employer key>"
const REDO = (args?.redo ?? 0) === 1   // 1: only serious employers (seriousness 8+) whose last review had no working web search; use perSheet 1

const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Edit no files except the one output file named below.`

const prompt = (name) => `${PREAMBLE}

You are a fact-checker named ${name}. You re-check what the site says about an employer, in its three published summaries, for factual and citation accuracy.

0. Read the rubric once: rubricGrading.md and rubricCategories.md (Read tool, parts of about 150 lines). You re-score every employer you review.
1. Take a sheet: bash python/lean/dbc.sh py lean/factcheck.py claim ${name} --n ${N}${REDO ? ' --redo' : ''}${ONLY ? ` --key "${ONLY}"` : ''}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). Each block is one employer: its three summaries as published, the sources they cite ([n], with an excerpt), and a SERIOUSNESS score.
3. For EVERY employer check EVERY sentence:
   - the [n] it cites is a stored source whose excerpt (or title and domain) actually says what the sentence says: names, figures, dates, the kind of matter (a fine, a lawsuit, a death);
   - the sentence says which source it comes from and words an allegation as an allegation, never as fact;
   - no person is named.
   Then verify the findings against the world. In a block that has OUTSIDE CHECK TO RUN, run each listed search with the WebSearch tool (Claude's built-in web search; snippets only), and also use the block's EXISTING SEARCH RESULTS (searches saved earlier for this employer; never run any other search API). When WebSearch is refused, those saved results are your outside check: a matter is confirmed when a reputable independent result in them (a news outlet, a regulator, a court) says the same thing, wrong when they contradict it. Always for a matter against the employer (a lawsuit, fine, violation, death, abuse, fraud, layoff, closure) and for every figure that looks large; for an employer whose SERIOUSNESS is 8 or more, verify EVERY matter it states. Search for the employer's name with the matter; read the result snippets only (do not fetch pages). A matter is confirmed when a reputable outside result (a news outlet, a regulator, a court, the employer) says the same thing; it is wrong when outside results contradict it (a different year, amount, outcome, a different company of the same name).
4. Write one JSON line per employer to out_file (Write tool, the whole file):
   {"key": "<the heading key exactly, without ##>", "impact": 0, "qol": 0, "org": 0, "overall": 0, "hide": 0, "why": "<the largest adjustment in each category and the arithmetic>", "categories": ["<token>", "<token>", "<token or none>"], "verdict": "verified" | "corrected", "web": "<the searches you ran, in a line>", "note": "<what you checked and what you found: at least 40 characters>", "edits": [{"field": "impact" | "org" | "qol", "old": "<one whole sentence copied exactly from that summary>", "new": "<the corrected sentence, with a [n] of a stored source and the source named, or empty to delete the sentence>", "support": "<a phrase of at least 20 characters copied exactly from the cited source's excerpt or title that backs the new sentence; omit when new is empty>"}], "webUsed": true | false, "newSources": [{"url": "<an outside page you found by search>", "title": "<its title>", "excerpt": "<the snippet that supports it>"}]}
   RE-SCORE (the owner, 2026-11-06): after you decide your edits, grade the employer's Impact, Quality of Life and Org Health by rubricGrading.md from its three summaries AS THEY WILL READ with your edits applied (not as published), with overall by section 7, hide by its rule, a why line, and three category tokens from rubricCategories.md. A removed or corrected matter changes the grade: grade what is left, and what the web confirmed.
   - "verified": every sentence is backed by its source, and the serious matters are confirmed outside: no edits.
   CITATIONS MUST STILL MATCH (the owner, 2026-11-06): every sentence you rewrite must be backed by the source it cites: copy the supporting phrase from that source into "support" (the filing checks it occurs in the source's stored text, so a made-up phrase is refused). If the source cited by a sentence does NOT say what the sentence says, either cite a source that does, or delete the citation by rewriting the sentence to what the source actually says, or delete the sentence. Never leave a finding standing on a citation that does not back it.
   - "corrected": something is wrong, unsupported or misattributed: give an edit for each such sentence. A new sentence may cite a search result you found if you list it in newSources: it is numbered after the existing sources (the first new one is the highest existing n plus 1), so cite that number. Keep each summary long enough (impact 100 words, org 50, staff 25 after the edits).
   - NO "unverifiable" VERDICT (the owner, 2026-11-10: "there can be 0 unverifiable"): the filing refuses it. A serious matter you could not confirm outside (no result either way) is never left standing: delete the sentence, or soften it with an edit to ONLY what a stored source states, attributed to that source, then file the verdict "corrected". Search the web for every serious matter first; "verified" is only for a summary whose serious matters you confirmed.
   "webUsed" is true when outside evidence informed your verdict for this employer: a WebSearch call that returned results or the saved EXISTING SEARCH RESULTS you used. Set it false only if you had no outside evidence at all (the WebSearch tool refused or returned nothing); say which in "web". A false value puts a serious employer back in line for an outside check.
5. File it: bash python/lean/dbc.sh py lean/factcheck.py file SHEET OUT_FILE    and fix only the lines it rejects (rewrite the file and file again).
6. Count the sheets you have filed. If it is fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`

async function lane(i) {
  let n = 0
  while (n < 400) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `factcheck ${TAG}${i}-${n}`, phase: 'Fact-check', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break   // a report that says it did NOT see NO MORE WORK, or that it filed work, is not the end (2026-11-12: lanes ended early on 'No NO MORE WORK seen')
    if (ONLY) break
  }
}

const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
