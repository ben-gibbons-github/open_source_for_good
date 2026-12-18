export const meta = {
  name: 'error-queue-readers',
  description: 'Haiku readers inspect the go green error queue (dropped sentences, python/lean/dropped_queue.py) row by row: record an honest norule reason per row they read, and report recurring error shapes that deserve a new rule',
  phases: [{ title: 'Read', detail: 'one Haiku reader per queue file (python/lean/work/errq/*.txt): reads every row, records norule reasons by row, lists recurring shapes' }],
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

// The owner, 2026-12-08 goal: "get as far as you can on the go green script as fast as you can ... running parallel pools of agents". Go green step 4 "every dropped sentence has been inspected and a rule created,
// or a reason recorded" fails while rows are unreviewed. Never bulk-excuse: each reader READS every row of its own file before it records anything. Rule writing for the recurring shapes is a separate step.
// Launch from the repo root: Workflow({ scriptPath: 'agent/workflows/error_queue.js', args: { files: ['python/lean/work/errq/dropsent_0.txt', ...] } })
const FILES = args?.files ?? []
const CMD = args?.mode === 'renote' ? 'renote' : 'norule'      // renote: rows already reviewed whose mark the door no longer applies (resubmit-audit FAILS): re-record them with an honest reason
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, then report.`
const prompt = (file, i) => `${PREAMBLE}

You are errq${i}, a reviewer of a jobs website's ERROR QUEUE: sentences about employers that were DROPPED from published summaries because a checker found them wrong. Each row must now be inspected and given a recorded reason.
Rules: python ONLY via "bash python/lean/dbc.sh py lean/<script>.py ..." (NEVER python or python3), edit no files except your own report file, do not start go green, pools or the daemon.

1. Read ${file} completely in parts (sed -n '1,120p', then '121,240p', ... until the end). Each row starts "#ID key [field] ..." (dropped by TOOL DATE kinds=KIND, or kinds=KIND marked=OLD MARK), then the dropped sentence, sometimes a "note:" with the checker's reason.
2. For EVERY row decide its honest reason (read the sentence and note; do not guess from the kind alone):
   - judgement_only: the fault needs a reader's judgement against the source or the world (wrong outcome, a case left open that was decided, another organisation's matter, a wrong party, a misread source, an opening that does not say what the employer does). Most rows are this.
   - source_dependent: the fault is only visible in the cited page's text (a figure, date or status the page does not hold).
   - too_rare: a one-off oddity no rule could generalise.
3. Record them, grouping only rows you have READ and that share the same reason and a similar shape, at most 25 IDs per command:
   bash python/lean/dbc.sh py lean/dropped_queue.py ${CMD} ID,ID,ID REASON SHORT~TEXT~WITH~TILDES~SAYING~WHAT~IS~WRONG
   (REASON is judgement_only, source_dependent or too_rare; the text uses ~ for spaces, 20+ characters, describes the actual fault of those rows, e.g. lawsuit~left~open~though~the~note~says~it~was~settled.)
   Run each norule command directly with the Bash tool, one command per group: NEVER write a script, loop, array or variable to run them (2026-12-08: a bash 3.2 script stored one note for 265 rows). Never run a command just to test it: every call records for real.
   If a command says a row is already reviewed or not found, skip it.
4. Keep going until every ID in your file is recorded. Then reply with ONLY one JSON line:
   {"file": "${file}", "recorded": <n>, "shapes": [{"shape": "<a recurring, mechanically checkable pattern seen in 5+ rows, e.g. 'sentence names a court decision year that is only in the case number'>", "count": <n>, "example_ids": [..]}]}
   List in "shapes" only patterns a simple program could detect from the sentence and its cited source text; [] if none.`
const out = await parallel(FILES.map((f, i) => () => lean(prompt(f, i), { label: `errq ${f.split('/').pop()}`, phase: 'Read', model: 'haiku' })))
return { done: true, results: out }
