export const meta = {
  name: 'lean-absence-recheck',
  description: 'Second-opinion readers that re-judge the sentences labelled bad that no rule catches yet, with a stricter definition (the first labellers over-labelled plain facts)',
  phases: [{ title: 'Re-judge', detail: 'each reader takes a sheet of 40 such sentences and labels every one absence, selfref or ok; two readers calling a sentence ok relabel it ok' }],
}
// Launch from the repo root:  Workflow({ scriptPath: 'agent/workflows/lean_absence_recheck.js', args: { lanes: 10, tag: 'rk', maxRounds: 30 } })
const LANES = args?.lanes ?? 10
const TAG = args?.tag ?? 'rk'
const MAXR = args?.maxRounds ?? 30
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super, then report counts.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, a second-opinion sentence labeller. Each numbered sentence comes from the published summary of an employer on a jobs site. A first reader labelled each sentence as BAD. Many of those labels were too strict, and you are the check. The summaries are written from web search results, which are incomplete. A summary must never (A) say what a source, page, search or result does NOT contain, or (B) comment on how the site scores, counts, weighs or checks its evidence, or on the search itself. Label every sentence exactly one of:

  absence   It says or implies that something is MISSING, ABSENT, NOT STATED, NOT FOUND, NOT AVAILABLE, NOT MENTIONED or UNKNOWN in a source, page, search, result or the data ("The page shows no reviews", "gives no figure", "the listing does not say", "category ratings are behind a sign-in so only the overall rating is shown", "no lawsuits were found"), or asserts that something does not exist in a way that depends on the evidence being complete.
  selfref   It comments on how the site SCORES, COUNTS, WEIGHS or CHECKS the evidence, or on the search: "above the twenty reviews a rating needs before it counts", "gives the rating a firm base", "is sized here as a mid-sized employer", "too few to weigh", "the sample is small", "is not counted", "is one review, not a finding", "the company states about itself" / "an employer figure" / "which are reviewers' statements" / "employer-selected quotes" used as a judgement on how much the evidence is worth, "the page has not been reviewed", "this summary", "our search", "the results".
  ok        EVERYTHING ELSE. In particular these are ok: a plain fact a named source states ("The EEOC sued Otis in 2023 alleging disability discrimination [19]", "A $5.8 million federal grant was announced in January 2026 [69]", "A press release says the company received an NYSE American notice [4]", "An Indeed page shows an overall rating of 3.0 from 182 reviews [10]", "The company's own announcement says a new chief executive was appointed [8]", "A ZipRecruiter profile describes it as a grocer with 40 supermarkets [2]"); a negative fact about the world stated by a source ("no open enforcement actions", "no material weaknesses"); a legal sentence that correctly says allegations are allegations ("these are allegations", "unproven"); ordinary attribution ("the company says ...", "reviewers say ..."). A sentence is NOT bad merely because it names a source, has a rating, a count or a figure, or says something is unproven.

Be strict about ok: when the sentence simply reports what a named source says, label it ok. Another independent reader also judges each sentence.

1. Take a sheet: bash python/lean/dbc.sh py lean/rule_book.py abs-recheck-claim ${name} --n 40
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file (all numbered sentences).
3. Write out_file (Write tool): one JSON object {"labels": ["ok", "absence", "selfref", ...]} with exactly one label per numbered sentence, in order.
4. File it: bash python/lean/dbc.sh py lean/rule_book.py abs-recheck-file SHEET OUT_FILE ${name}    and fix only what it rejects.
5. Take the next sheet (step 1), until NO MORE WORK or you have filed 3 sheets, then stop. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `absence recheck ${TAG}${i}-${n}`, phase: 'Re-judge', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/filed [1-9]/i.test(String(r ?? ''))) break
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
