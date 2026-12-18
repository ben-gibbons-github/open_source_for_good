export const meta = {
  name: 'lean-judgekeeper',
  description: 'A standing keeper: every few minutes re-plans the judging of search results and rates what is new under the shared judge rubric (match, importance, critical), so go green step 4 never waits for a launch',
  phases: [{ title: 'Keep', detail: 'each cycle: plan, rate what is new, then sleep' }],
}

// Launch from the repo root (the owner's goal, 2026-11-17: no later step may leave step 4 red): Workflow({ scriptPath: 'agent/workflows/lean_judgekeeper.js', args: { cycles: 48, sleepSeconds: 180 } })
// New search results appear whenever a source is added or a dead one is thrown out; a rubric version bump makes every older judgement stale. python/lean/item_judge.py plan makes the todo, claim + file store the ratings.
const CYCLES = args?.cycles ?? 24
const SLEEP = args?.sleepSeconds ?? 240

const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown is NOT your task. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Edit no files except the one output file named below.`

const prompt = (name) => `${PREAMBLE}

You are ${name}, the judge keeper. One cycle:
1. Plan: bash python/lean/dbc.sh py lean/item_judge.py plan   (it prints "N all items to judge"; it can take a minute or two: wait for it). If N is 0, report "nothing to judge" and stop.
2. While N > 0, at most 3 sheets: take a sheet: bash python/lean/dbc.sh py lean/item_judge.py claim ${name} --n 40 (one JSON line with sheet, sheet_file, out_file, count, or NO MORE WORK: stop). Read sheet_file in parts (sed -n 'A,Bp'): it starts with the JUDGE RUBRIC (version and hash), then each result "## key | n" with EMPLOYER, SOURCE and TEXT.
   For EVERY result apply the rubric in order: (1) match THIS exact employer, yes or no (no: nothing else); (2) for a match, importance 1-10; (3) for a match, critical yes or no (when unsure, no).
   Write out_file (Write tool): one JSON line for EVERY result, in the output format the sheet states, copying the sheet's rubric version and hash into every line: {"key": "<key>", "n": <n>, "match": false, "rubric": "<version>", "rhash": "<hash>"} or {"key": "<key>", "n": <n>, "match": true, "importance": 7, "critical": false, "rubric": "<version>", "rhash": "<hash>"}.
   File it: bash python/lean/dbc.sh py lean/item_judge.py file SHEET OUT_FILE (fix only rejected lines and file again).
3. Report only counts (sheets filed, matches, critical).`

phase('Keep')
for (let c = 1; c <= CYCLES; c += 1) {
  await agent(prompt(`jk${c}`), { label: `judgekeeper cycle ${c}`, phase: 'Keep', model: 'haiku' })
  await agent(`NEVER run python. Run exactly: bash python/lean/dbc.sh sleep ${SLEEP} . Then reply "slept".`, { label: `keeper sleep ${c}`, phase: 'Keep', model: 'haiku' })
}
return { done: true, cycles: CYCLES }
