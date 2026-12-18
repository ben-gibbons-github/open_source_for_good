export const meta = {
  name: 'lean-itemjudge',
  description: 'Haiku readers judge every search result about an employer under ONE shared rubric: does it match the employer (yes/no); if so its importance (1-10) and whether it is critical (yes/no)',
  phases: [{ title: 'Judge', detail: 'each worker claims sheets of search results and files the three ratings per result' }],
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


// Launch from the repo root (the owner, 2026-11-18): Workflow({ scriptPath: 'agent/workflows/lean_itemjudge.js', args: { lanes: 8, tag: 'ij', sheetsPerWorker: 6, perSheet: 40 } })
// The shared rubric (judgeRubric.md, version and hash) is printed at the top of every sheet; python/lean/item_judge.py stores the ratings in lean.sqlite item_ratings only when a line echoes the rubric version and hash.
// ("kind" is accepted and ignored: every search result is judged the same way.)
const LANES = args?.lanes ?? 4
const TAG = args?.tag ?? 'ij'
const SHEETS = args?.sheetsPerWorker ?? 6
const N = args?.perSheet ?? 40

const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Edit no files except the one output file named below.`

const prompt = (name) => `${PREAMBLE}

You are ${name}. You judge search results about employers, one at a time, by ONE shared rubric that is printed at the top of every sheet.

NEVER run python or python3: only "bash python/lean/dbc.sh ..." talks to the daemon. Read sheets with sed and write the out file with the Write tool.

1. Take a sheet: bash python/lean/dbc.sh py lean/item_judge.py claim ${name} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file and count (or NO MORE WORK: then stop and report that).
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). It starts with the JUDGE RUBRIC (its version and hash), then each result as "## key | n", the EMPLOYER, the SOURCE and the TEXT.
3. For EVERY result apply the rubric, in order: (1) does it match THIS exact employer, yes or no (when no, nothing else for that result); (2) for a match, its importance 1 to 10; (3) for a match, whether it is critical, yes or no (when unsure, no). Decide each result from its own text only.
4. Write out_file (Write tool, the whole file), one JSON line for EVERY result of the sheet, exactly in the output format the sheet states, copying the sheet's rubric version and hash into every line: {"key": "<key as in the heading>", "n": <the number in the heading>, "match": false, "rubric": "<version>", "rhash": "<hash>"} or {"key": "...", "n": ..., "match": true, "importance": 7, "critical": false, "rubric": "<version>", "rhash": "<hash>"}.
5. File it: bash python/lean/dbc.sh py lean/item_judge.py file SHEET OUT_FILE   (fix only rejected lines and file again).
6. Count the sheets you filed. Under ${SHEETS}: take another sheet (step 1). At ${SHEETS} or on NO MORE WORK: stop. Report only counts (sheets filed, matches, critical).`

async function lane(i) {
  let n = 0, empties = 0
  while (n < 60 && empties < 2) {
    n += 1
    const r = String(await lean(prompt(`${TAG}${i}-${n}`), { label: `itemjudge ${TAG}${i}-${n}`, phase: 'Judge', model: 'haiku' }) ?? '')
    empties = /NO MORE WORK/i.test(r) && !/filed\D{0,20}[1-9]/i.test(r.replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' ')) ? empties + 1 : 0
  }
}

const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
