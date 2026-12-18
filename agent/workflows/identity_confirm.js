export const meta = {
  name: 'identity-confirm',
  description: 'A second, adversarial Haiku reader tries to show that a source a first reader called another organisation IS the employer; only unrefuted ones are judged not a match',
  phases: [{ title: 'Confirm', detail: 'each worker claims sheets of pending mismatches and files same / not same with the link it found or why there is none' }],
}

// Launch from the repo root: Workflow({ scriptPath: 'agent/workflows/identity_confirm.js', args: { lanes: 8, tag: 'idc', sheetsPerWorker: 4, perSheet: 10 } })
// python/lean/identity.py flags a cited source as "suspect" (an address in another state, another EIN); the reader answers from the WHOLE page (the sheet carries up to 6,000 characters), not a snippet.
async function lean(prompt, opts) {
  if (leanOk !== false) {
    try { return await agent(prompt, { ...opts, agentType: 'step4-worker' }) } catch (e) {
      if (!/not found/.test(String(e))) throw e
      leanOk = false
    }
  }
  return agent(prompt, opts)
}
var leanOk
const LANES = args?.lanes ?? 4
const TAG = args?.tag ?? 'idc'
const SHEETS = args?.sheetsPerWorker ?? 4
const N = args?.perSheet ?? 10

const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Edit no files except the one output file named below.`

const prompt = (name) => `${PREAMBLE}

You are ${name}. You are the second, adversarial reader: a first reader decided that cited pages are about ANOTHER organisation than the employer a sheet names. Try to show it was wrong; you may use WebSearch to check the employer's own site, headquarters or branches.

NEVER run python or python3: only "bash python/lean/dbc.sh ..." talks to the daemon. Read sheets with sed and write the out file with the Write tool.

1. Take a sheet: bash python/lean/dbc.sh py lean/identity.py confirm-claim ${name} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file, file_command and count (or NO MORE WORK: then stop and report that).
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). It starts with the instructions, then each source as "## key | n", the EMPLOYER FACTS (name, job locations, own website, known EIN), why it was flagged, the SOURCE url, its TITLE and the PAGE text.
3. For EVERY source decide from the page text itself: same=true when the page is about this employer (or its own branch or site), same=false when it is about another organisation (a namesake in another place, a parent, a subsidiary, a supplier, a different registered entity). A national organisation with a headquarters in another state is still the same organisation. Give a short why naming what on the page decided it. When the page gives no way to tell, answer same=true.
4. Write out_file (Write tool, the whole file), one JSON line per source: {"key": "<key as in the heading>", "n": <the number in the heading>, "same": true, "why": "<what on the page decided it>"}
5. File it with the file_command the claim printed (fix only rejected lines and file again).
6. Count the sheets you filed. Under ${SHEETS}: take another sheet (step 1). At ${SHEETS} or on NO MORE WORK: stop. Report only counts (sheets filed, same, not same).`

async function lane(i) {
  let n = 0, empties = 0
  while (n < 60 && empties < 2) {
    n += 1
    const r = String(await lean(prompt(`${TAG}${i}-${n}`), { label: `idconfirm ${TAG}${i}-${n}`, phase: 'Confirm', model: 'haiku' }) ?? '')
    empties = /NO MORE WORK/i.test(r) && !/filed\D{0,20}[1-9]/i.test(r.replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' ')) ? empties + 1 : 0
  }
}

const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
