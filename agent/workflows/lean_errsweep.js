export const meta = {
  name: 'lean-errsweep',
  description: 'An army of HAIKU readers reads every employer\'s three summaries (two independent passes) and lists the kinds of errors that might deserve a rule',
  phases: [{ title: 'Sweep', detail: 'each reader takes a sheet of employers, reads all three summaries, lists problems with a kind label, a verbatim quote and why' }],
}
// Launch from the repo root (the owner, 2026-11-26: double sweep of all three summaries, group the error kinds, decide together which need rules).
//   Workflow({ scriptPath: 'agent/workflows/lean_errsweep.js', args: { lanes: 16, tag: 'ea', pass: 1, sheetsPerWorker: 3, perSheet: 4, maxRounds: 100 } })
// Pass 1 and pass 2 are independent readers (run both). Python side: python/lean/errsweep.py. Run `bash python/lean/dbc.sh py lean/errsweep.py plan` first.
const LANES = args?.lanes ?? 16
const TAG = args?.tag ?? 'ea'
const PASS = args?.pass ?? 1
const SHEETS = args?.sheetsPerWorker ?? 3
const N = args?.perSheet ?? 4
const MAXR = args?.maxRounds ?? 200
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, then report counts.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, a careful, critical proofreader of employer profiles for a job-search site that shows people how good an employer is to work for. Each employer has THREE summaries (org health, impact, quality of life). Sentences end with citation markers like [3]. Read all three summaries of every employer on your sheet and list the problems a reader of the site, or the site's owner, would want to know about: things that are wrong, misleading, unfair, confusing, repetitive, contradictory, badly worded, unsafe to publish or unhelpful to a job seeker.

Look for things like: a sentence that contradicts another sentence or summary; a claim that cannot be about this employer (wrong entity, a namesake, a parent company's or a competitor's fact); a stale or implausible number or date; a statistic with no context; a claim stated as fact that is really an allegation or one reviewer's opinion; a sentence that says nothing a job seeker can use; a repeated or near-duplicate idea; awkward, broken or truncated wording; an unexplained acronym or jargon; text that talks about the search or the data instead of the employer; a personal name or personal detail; an unsupported superlative; a missing but obvious context (country, currency, year); a sentence in the wrong summary (e.g. a pay or workplace fact in the impact summary); mixed tone or marketing language copied from the employer; anything else that looks like an error. Do NOT report: a missing citation marker, a missing date on a sentence, the spelling variant (US/UK) of a word, or a short summary: other rules already catch those.

For every problem give: field (org, impact or qol), kind (a short snake_case label for the TYPE of problem, 2-4 words, reuse the same label for the same type of problem so they can be grouped: e.g. wrong_entity, contradiction, marketing_language, stat_without_context, truncated_sentence, unexplained_jargon, wrong_summary_placement, opinion_as_fact, unhelpful_filler, implausible_number), quote (the exact words of the sentence or phrase, copied verbatim from the summary, 10 to 300 characters), why (one short sentence). Report only real problems; an employer with none gets an empty list. Be a tough reader, but do not invent.

1. Take a sheet: bash python/lean/dbc.sh py lean/errsweep.py claim ${name} --pass ${PASS} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file (Read tool). Each block: "## key", NAME, then the three summaries.
3. Write one JSON line per employer to out_file (Write tool, the whole file): {"key": "<the heading key exactly, without ## >", "findings": [{"field": "impact", "kind": "wrong_entity", "quote": "...", "why": "..."}]}. One line for EVERY employer on the sheet.
4. File it: bash python/lean/dbc.sh py lean/errsweep.py file SHEET OUT_FILE    and fix only the lines it rejects (quotes must be verbatim; rewrite the file with corrected lines and file again).
5. Count the sheets you have filed. If fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `errsweep p${PASS} ${TAG}${i}-${n}`, phase: 'Sweep', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
