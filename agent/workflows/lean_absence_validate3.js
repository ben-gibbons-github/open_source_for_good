export const meta = {
  name: 'lean-absence-validate-3',
  description: 'Independent second labelling of random sentences the first labellers called ok, to find any bad sentence that escaped the rules',
  phases: [{ title: 'Label sentences', detail: 'each reader takes a sheet of 40 sentences and labels every one absence, selfref or ok, by the owner\'s definitions' }],
}
// Launch from the repo root (the owner, 2026-11-11: "the summary really really shouldn't assert anything about what isn't there, and it should also not self reflect on its own
// scoring system or search status. We need to catch all the instances"). Labels are the ground truth the coverage rules are checked against.
//   Workflow({ scriptPath: 'agent/workflows/lean_absence_validate3.js', args: { lanes: 14, tag: 'v3', maxRounds: 200 } })
const LANES = args?.lanes ?? 12
const TAG = args?.tag ?? 'ab'
const MAXR = args?.maxRounds ?? 200
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super, then report counts.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, a sentence labeller. Each numbered sentence comes from the published summary of an employer on a jobs site. The summaries are written from web search results, and the search is INCOMPLETE: it can miss things. So a summary must never write about what the search or its sources do not contain, and must never talk about how the site scores or searches. Label EVERY sentence with exactly one of three labels:

  absence   The sentence states, implies or reports that something is MISSING, ABSENT, NOT STATED, NOT FOUND, NOT AVAILABLE, NOT MENTIONED or UNKNOWN in a source, a search, a page, a listing, a set of reviews, a document, results or the data, or asserts that something does not exist where the claim can only rest on the evidence being complete. Examples: "The page shows no reviews." "Its own impact page gives no measured results." "Nothing in the reviews shown points to a union." "The listing does not say how many clients it serves." "No lawsuits were found." "The filing gives no date." "The source does not name a leader." "No number of staff is stated." "It has never been fined" (the summary's own claim of absence). A sentence that merely CONTAINS a negative word is NOT absence when the negative is a plain fact a named source states affirmatively about the world ("The auditor's report says there were no material weaknesses [4]." "The company says it has no debt [2].") or is about people or things in the world ("serves people with no bank account", "not-for-profit", "no severance was paid" said by a reviewer): those are ok.
  selfref   The sentence reflects on how the site SCORES, COUNTS, WEIGHS or CHECKS the evidence, or on the SEARCH ITSELF: our rating, score, grade, credit, baseline, medal, tier, weight; "this summary", "this record", "our search", "the search", "the results", "the sources reviewed", "the excerpt"; a minimum number of reviews needed; "is not charged as a layoff", "receives no credit", "is not counted", "is one review, not a finding", "is advertising and not a verified result", "the page has not been reviewed", "these are company figures and are not verified", "only one source", "the evidence is limited". A named source's own words about its own scores ("Glassdoor shows an overall rating of 3.4 from 261 reviews") are ok.
  MORE selfref cases (the audit of the first labels found these missed): ANY mention of "this site", "this site's measure / check / comparison of posted pay", "the site's", "our"; "too few reviews to count / to use / to rate / for a rating", "is not weighed / not weighted / not used", "the sample is small", "is one reviewer's view", "a statement of intent rather than a result", "rather than an audit / a result / a finding / a verified figure", "a third-party estimate rather than a company figure", "the count its figure rests on", "which describes X rather than Y" (the writer judging what the evidence proves). These comment on how much the evidence is worth, which is the scoring system talking.
  MORE absence cases: "with no admission stated", "gives opening hours and a contact address only" (implies the rest is missing), "lists the licence as active with no open actions" counts as ok only if the source itself states it; "says nothing about", "does not break down".
  NOT bad (label ok): a plain rating or count a named page shows ("An Indeed page shows an overall rating of 3.5 from 264 reviews."), a plain fact about ownership, funding, size, history or programmes ("Ownership passed in 2022 to a collective holding 98%."), what a named source affirmatively says about the employer, with or without a negative word about the world.
  ok        Everything else: a clear statement of what a named source says, a fact about the employer, its work, its people or its programmes, with or without a negative word.

Be strict and consistent. When you hesitate between absence/selfref and ok, ask: does the sentence's truth or purpose depend on what the search or sources did NOT contain, or on how the site scores or searches? If yes, label it absence or selfref; if it simply reports a fact (even a negative fact) from a named source, label it ok. If a sentence has both, label it absence.

1. Take a sheet: ABS_ROUND=3 bash python/lean/dbc.sh py lean/rule_book.py abs-validate-claim ${name} --n 40 --cap 20000
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file (all 40 numbered sentences).
3. Write out_file (Write tool): one JSON object {"labels": ["ok", "absence", "selfref", ...]} with exactly one label per numbered sentence, in order.
4. File it: ABS_ROUND=3 bash python/lean/dbc.sh py lean/rule_book.py abs-validate-file SHEET OUT_FILE ${name}    and fix only what it rejects.
5. Take the next sheet (step 1), until NO MORE WORK or you have filed 4 sheets, then stop. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `absence label ${TAG}${i}-${n}`, phase: 'Label sentences', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/filed [1-9]/i.test(String(r ?? ''))) break
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
