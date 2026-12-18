export const meta = {
  name: 'lean-fixsweep',
  description: 'HAIKU readers verify and fix candidate sentences of one error kind: personal details, wrong entity, or stale facts in the present tense',
  phases: [{ title: 'Fix', detail: 'each reader takes a sheet of employers and answers yes / no (and the rewrite) for every candidate sentence' }],
}
// Launch from the repo root (the owner, 2026-11-26: personal details replaced by vague generalizations; wrong-entity sentences caught; stale facts in the past tense).
//   Workflow({ scriptPath: 'agent/workflows/lean_fixsweep.js', args: { kind: 'personal'|'entity'|'stale', lanes: 12, tag: 'fp', sheetsPerWorker: 3, perSheet: 8, maxRounds: 100 } })
// Python side: python/lean/fixsweep.py. Run `bash python/lean/dbc.sh py lean/fixsweep.py plan KIND` first.
const KIND = args?.kind ?? 'personal'
const LANES = args?.lanes ?? 12
const TAG = args?.tag ?? 'fx'
const SHEETS = args?.sheetsPerWorker ?? 3
const N = args?.perSheet ?? 8
const MAXR = args?.maxRounds ?? 100
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, then report counts.`
const TASKS = {
  personal: `For EVERY candidate sentence decide whether it describes a PRIVATE INDIVIDUAL's personal details: a person's family ties (his son, her wife, the mother of a patient), exact age ("a 32-year-old"), bereavement or health (a widow, a patient's treatment), their own story, their home address, or a named or identifiable private person. The employer's staff leaders in their official role, founders named by the employer's own page, and general descriptions of the people an employer serves ("students aged 3 to 21", "families it supports") are NOT personal details.
  verdict "yes" when the sentence holds such personal details; then write "rewrite": the SAME sentence with the personal details replaced by vague generalizations ("a person", "a family", "a family member", "an adult", "a child", "a patient", "a staff member") and nothing else changed. Keep every [n] citation marker exactly where it is, keep every figure that is not about the person, and use only words already in the sentence plus generic words. Remove names, ages, addresses, relationships and medical or personal circumstances of the individual; keep what happened to the employer (the lawsuit, the settlement, the investigation) so the sentence still says something.
  verdict "no" when the sentence has no personal details of a private individual (leave "rewrite" empty).`,
  entity: `For EVERY candidate sentence decide whether it is about THE WRONG ENTITY: a namesake (a different organisation with a similar name), a parent group or sibling company, a different legal entity, a different location's or department's fact presented as this employer's, or a person or product that is not this employer. Use the NAME, the org summary beginning and the cited sources' sites and titles to judge: a source about "Lucid Group" for an employer named "Lucid Motors", a group-wide figure for one subsidiary, a posting in a country the employer is not in.
  verdict "yes" when the sentence is NOT reliably about this employer (the wrong entity, a parent or group figure presented as the employer's, or a likely namesake); verdict "no" when it is about this employer (a legal-name variant, the same organisation under its trading name, or a clear subsidiary/branch the summary identifies as part of it). Leave "rewrite" empty. When unsure, answer "no".`,
  stale: `For EVERY candidate sentence decide whether it states a fact tied to a year that is two or more years old (the year appears in the sentence: a report year, a review year, an event year) but is written in the PRESENT or FUTURE tense, so a reader takes it as true today ("It has 414 research projects, according to its 2019 annual report"; "plans to buy X" in an old source).
  verdict "yes" when it should be in the past tense; then write "rewrite": the SAME sentence with only the verbs changed to the past tense ("It had 414 research projects ..."; "planned to buy X"). Change nothing else: every other word, every figure and every [n] marker stays exactly as it is.
  verdict "no" when the sentence is already past tense, is a timeless definition ("is a nonprofit founded in 1998"), states a history, or the year does not make the fact stale (leave "rewrite" empty).`,
}
const prompt = (name) => `${PREAMBLE}

You are ${name}, a careful editor of employer profiles for a job-search site. ${TASKS[KIND]}

1. Take a sheet: bash python/lean/dbc.sh py lean/fixsweep.py claim ${name} ${KIND} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file (Read tool). Each block: "## key", NAME, the org summary beginning, and candidate sentences with ids like [i3] and the cited sources' sites.
3. Write one JSON line per employer to out_file (Write tool, the whole file): {"key": "<the heading key exactly, without ## >", "answers": [{"id": "i3", "verdict": "yes", "rewrite": "...", "note": "short reason"}, ...]}. Answer EVERY id of the employer, no more, no less.
4. File it: bash python/lean/dbc.sh py lean/fixsweep.py file SHEET OUT_FILE    and fix only the lines it rejects (its message says why a rewrite was refused; correct it, or answer "no" when no safe rewrite exists; rewrite the file and file again).
5. Count the sheets you have filed. If fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `fixsweep ${KIND} ${TAG}${i}-${n}`, phase: 'Fix', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
