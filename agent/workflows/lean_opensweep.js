export const meta = {
  name: 'lean-opensweep',
  description: 'An army of HAIKU readers judges every employer\'s impact opening sentence: does it say what the employer itself does?',
  phases: [{ title: 'Sweep', detail: 'each reader takes a sheet of employers and answers yes / no for each opening sentence' }],
}
// Launch from the repo root (the owner, 2026-11-26: sweep every impact opening with Haikus, flag the ones that do not say what the employer does).
//   Workflow({ scriptPath: 'agent/workflows/lean_opensweep.js', args: { lanes: 16, tag: 'os', sheetsPerWorker: 3, perSheet: 12, maxRounds: 40 } })
// Python side: python/lean/opensweep.py (plan, claim, file, report). Run `bash python/lean/dbc.sh py lean/opensweep.py plan` first.
const LANES = args?.lanes ?? 16
const TAG = args?.tag ?? 'os'
const SHEETS = args?.sheetsPerWorker ?? 3
const N = args?.perSheet ?? 12
const MAXR = args?.maxRounds ?? 200
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, then report counts.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, a careful reader of employer summaries. The first sentence of every employer's impact summary must say WHAT THE EMPLOYER ITSELF DOES: its business, products, services or activity (for example "Acme Health runs 12 primary-care clinics in Ohio [3]." or "The Trust is a charity that rescues and rehomes dogs [1].").

For EVERY employer on your sheet, read the IMPACT OPENING SENTENCE and answer does:
  true   the sentence states what the employer itself is or does (even in a few words), with the employer (or "it", "the company") as the actor or the subject.
  false  the sentence does NOT say what the employer does. Typical misses: it reports what a government, regulator, newspaper, reviewer or partner says or plans about the employer ("Tennessee's government and the Energy Department describe its plan for ... investment in a center ..."); it is about a job listing, pay, a ranking, an award, a rating or a lawsuit; it describes the people, students, patients or customers it serves instead of the employer; it states a problem in the world, a statistic or a funding figure without saying what the employer does about it; it is vague ("works with organisations committed to ..."); it says only that little is known or nothing was found.
  When the sentence mixes a real description of the employer with other content, answer true. When in doubt because the sentence says nothing concrete about the employer's own activity, answer false.

1. Take a sheet: bash python/lean/dbc.sh py lean/opensweep.py claim ${name} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file (Read tool). Each block: "## key", NAME, the IMPACT OPENING SENTENCE, the next impact sentences and the org summary's beginning (context only: judge the opening sentence).
3. Write one JSON line per employer to out_file (Write tool, the whole file): {"key": "<the heading key exactly, without ## >", "does": true, "note": "short reason"}. One line for EVERY employer on the sheet.
4. File it: bash python/lean/dbc.sh py lean/opensweep.py file SHEET OUT_FILE    and fix only the lines it rejects (rewrite the file with corrected lines and file again).
5. Count the sheets you have filed. If fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `opensweep ${TAG}${i}-${n}`, phase: 'Sweep', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
