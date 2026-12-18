export const meta = {
  name: 'rerecord-batch',
  description: 'Full re-record of each key by a worker, shown a work packet (items, checks, skeleton, precomputed by manual.py); then focused section checks and a verify in two rounds (round 1 dry, round 2 final and recorded); manual 2.0.0 + packets 1.0.0',
  phases: [
    { title: 'Draft', detail: 'render-plan starts the writer; one worker writes the draft and dry-checks it' },
    { title: 'Check', detail: 'one section_check agent per section of a round (round 2 skips a section round 1 found nothing in and the verify did not change)' },
    { title: 'Verify', detail: 'a fresh verifier applies the findings: round 1 dry, round 2 final (the real add)' },
  ],
}

// rerecord_batch_v2.js (packets 1.0.0, 2.1.0-prep): the same pipeline as rerecord_batch.js, with every session rendered --packet: its
// `show` prints a work packet (the items whole with their receipt codes, the precomputed checks, the skeleton) instead of the plain manual.
// The agents' prompts stay the one bootstrap line; nothing else is added to them.
//
// args = { run: RUN_TAG, keys: [employer keys] } (the coordinator's batch of about 12). RUN is the run tag every render takes
// (run_report.py --session-tag selects it, run_report.py --timing measures it). Each batch has its own run tag: its NAMEs come from the
// tag's hash (manual.names_for), so batches running side by side never share a NAME.
//
// Lanes (the owner, 2026-10-27: "We must reach 90 per hour, or else it is a failure"): a workflow runs at most min(16, CPUs - 2) agents at
// once (9 here), and a recorded employer costs about 22 agent-minutes, so 90 an hour needs about five lanes side by side, each a workflow run
// of about 24 keys (enough to keep its slots full; the pipeline has no barrier, so a slow key never holds the others). The fail check:
// `python3 python/run_report.py --throughput LANE1,LANE2,...` (exit 1 below 90 recorded an hour, counted from answer receipts).
// Start each lane as its own workflow run with its own run tag and its own keys. The coordinator must keep the keys disjoint: this file does not check that, and two batches holding one key
// would write two drafts for it. The NAMEs of a key depend on its run tag, so batches never share a NAME. Measure each batch with
// `python3 python/run_report.py --session-tag RUN --timing` (tool calls and minutes per agent and per employer) before and after a change.
// Stop every batch with the stop flag (server/cache/STOP_AGENTS): each render refuses while it is set.
//
// Manual 2.0.0 (agent/manual/coordinator_notes.md, "Re-record batches"). A LARGE draft's considered check comes back from render-next as one
// check per chunk (keys considered_c1 ... considered_cN, 30 serious items each); a failed chunk is re-rendered alone (its key goes to --retry),
// and the verify names every chunk's findings file.
// Per employer: five render agents at most (plan, round1, verify1, round2, verify2; a LARGE considered check adds its chunk agents): each runs one `manual.py render-plan|render-next`
// command and returns its JSON in the lines field. A render that finds a check missing (a checker that wrote no findings) is re-rendered
// once under new NAMEs (round1 or round2 --retry), and the verify is asked again. The NAMEs are manual.py's names_for (the same hash).
const ROOT = '/Users/8s/Documents/code/web/job_finder_super'
// args.run is the run tag; a batch without one is refused below.
const RUN = args && typeof args.run === 'string' ? args.run : ''
const KEYS = args && Array.isArray(args.keys) ? args.keys : []
if (!/^[A-Za-z0-9_.-]+$/.test(RUN)) throw new Error('args.run must be the run tag (letters, digits, _ . -)')
const PRE = 'export PATH=/opt/anaconda3/bin:$PATH; cd ' + ROOT + '; python3 python/manual.py '
const PACKET = ' --packet'   // packets 1.0.0: every session is shown its work packet
const DRAFTS = '/tmp/jsfg-hand-answers/'
const SECTIONS = ['audit', 'impact', 'qol', 'counts', 'considered']
const LINES = { type: 'object', properties: { lines: { type: 'string' } }, required: ['lines'] }
const REPLY = { type: 'object', properties: { reply: { type: 'string' } }, required: ['reply'] }
const VREPLY = { type: 'object', properties: { reply: { type: 'string' }, recorded: { type: 'boolean' } }, required: ['reply', 'recorded'] }

// The keys go into double quotes in a shell command: a key with a quote, a backtick or a dollar sign is not sent.
function safe(key) { return typeof key === 'string' && key.trim() !== '' && !/["`$\n\r\\]/.test(key) }

// One render step: the agent runs one manual.py command and returns the JSON it printed, unchanged, in the lines field.
function step(command, label, phase) {
  return agent('Run exactly this one command with the Bash tool, then return its printed line, unchanged, as the lines field. Do nothing else: ' + PRE + command,
    { label: 'render:' + label, phase, schema: LINES, model: 'haiku', effort: 'low' })   // one command: low effort frees its slot sooner
    .then(r => { try { return r && r.lines ? JSON.parse(r.lines) : null } catch (e) { return null } })
}

// A worker, checker or verifier is started with its bootstrap line only (its manual is what `manual.py show` prints).
function start(boot, label, phase, agentType, schema) {
  return agent(boot, { label, phase, agentType, schema, model: 'haiku' })
}

// The checkers of one round: lines maps each section to its bootstrap line. Returns one {section, reply} per section (reply null: no reply).
function checkers(lines, label) {
  return parallel(Object.keys(lines).map(section => () => start(lines[section], 'check:' + section + ':' + label, 'Check', 'scoring-checker', REPLY)
    .then(r => ({ section, reply: r && r.reply ? r.reply : null }))))
}

// The render of one round's checks: retry null for every section the round needs, else the sections listed (a re-render under new NAMEs).
// Returns {sections, skipped, failed} or {error}. Round 2 skips the sections manual.py names as skipped (manual 1.9.0).
async function checkRound(key, round, retry) {
  const cmd = 'render-next --key "' + key + '" --tag ' + RUN + ' --step round' + round + (retry ? ' --retry ' + retry.join(',') : '') + PACKET
  const out = await step(cmd, 'round' + round + ':' + key, 'Check')
  const lines = out && out['round' + round]
  if (!lines) return { error: out && out.refused ? out.refused : 'the round ' + round + ' render did not finish' }
  const results = await checkers(lines, 'r' + round + (retry ? 'retry' : ''))
  return { sections: Object.keys(lines), skipped: out.skipped || [], failed: results.filter(x => !x.reply).map(x => x.section) }
}

// A round's checks, with one re-render of the sections that failed (a checker with no reply). Returns the round's record or {error}.
async function checkedRound(key, round) {
  const first = await checkRound(key, round, null)
  if (first.error) return first
  if (!first.failed.length) return first
  const again = await checkRound(key, round, first.failed)
  if (again.error || again.failed.length) return { error: 'a round ' + round + ' section check did not finish after its retry' }
  return Object.assign(again, { retried: first.failed })
}

// The verify render (verify1 or verify2). Returns {line} when started, {missing} when a check is not on record yet, or {error}.
async function verifyRender(key, which) {
  const out = await step('render-next --key "' + key + '" --tag ' + RUN + ' --step ' + which + PACKET, which + ':' + key, 'Verify')
  if (!out) return { error: which + ' render did not finish' }
  if (out.refused) return { error: out.refused }
  if (out[which]) return { line: out[which] }
  return out.missing && out.missing.length ? { missing: out.missing } : { error: which + ' rendered nothing' }
}

// The verify render; a missing check is re-rendered once (its round, the missing sections), then the verify is asked again.
async function verifyRound(key, which, round) {
  const first = await verifyRender(key, which)
  if (!first.missing) return first
  const redo = await checkRound(key, round, first.missing)
  if (redo.error || redo.failed.length) return { error: 'a missing round ' + round + ' check did not finish: ' + first.missing.join(',') }
  const second = await verifyRender(key, which)
  return second.missing ? { error: 'round ' + round + ' checks still missing: ' + second.missing.join(',') } : second
}

if (!KEYS.length) throw new Error('args.keys: the batch has no employer keys')
const out = await pipeline(KEYS,
  // Stage 1: the writer's full re-record (render-plan starts it), dry-checked by the writer (an add --dry-run; the draft is recorded only by a verify).
  async (key, i) => {
    if (!safe(key)) { log('skipped (not sent: a quote, backtick, dollar sign or line break): ' + JSON.stringify(key)); return null }
    const plan = await step('render-plan --key "' + key + '" --tag ' + RUN + PACKET, 'plan:' + key, 'Draft')
    if (!plan || !plan.writer) return { key, outcome: 'not started (render refused)' }
    const w = await start(plan.writer, 'draft:' + key, 'Draft', 'scoring-worker', REPLY)
    if (!w || !/^draft\b/.test(w.reply || '')) return { key, names: plan.names, outcome: 'dropped or failed: ' + (w ? w.reply : 'the agent did not finish') }
    return { key, names: plan.names, drafted: DRAFTS + plan.names.writer + '_answer.txt', outcome: 'drafted' }
  },
  // Stage 2: round 1 -- the section checks on the writer's draft, then the verify round 1 (dry: a copy, the findings applied, add --dry-run).
  async (st, key) => {
    if (!st || !st.drafted) return st
    const r1 = await checkedRound(key, 1)
    if (r1.error) return Object.assign(st, { outcome: 'round 1 lost: ' + r1.error })
    const v1 = await verifyRound(key, 'verify1', 1)
    if (v1.error) return Object.assign(st, { outcome: 'round 1 lost: ' + v1.error, r1: r1.sections })
    const reply = await start(v1.line, 'verify1:' + key, 'Verify', 'scoring-worker', VREPLY)
    if (!reply || !/^round 1 checked/.test(reply.reply || '')) return Object.assign(st, { outcome: 'round 1 not checked: ' + (reply ? reply.reply : 'lost') })
    return Object.assign(st, { r1: r1.sections, retried1: r1.retried || [], v1: reply.reply, copy: DRAFTS + st.names.verifier + '_answer.txt',
                               outcome: 'round 1 checked' })
  },
  // Stage 3: round 2 -- the section checks the round-2 rule keeps (a skipped section is not run), then the final verify (the real add --verified-by).
  async (st, key) => {
    if (!st || !st.copy || st.outcome !== 'round 1 checked') return st
    const r2 = await checkedRound(key, 2)
    if (r2.error) return Object.assign(st, { outcome: 'round 2 lost: ' + r2.error })
    const v2 = await verifyRound(key, 'verify2', 2)
    if (v2.error) return Object.assign(st, { outcome: 'round 2 lost: ' + v2.error, r2: r2.sections, skipped: r2.skipped })
    const reply = await start(v2.line, 'verify2:' + key, 'Verify', 'scoring-worker', VREPLY)
    if (!reply) return Object.assign(st, { outcome: 'round 2 lost: the final verifier did not finish' })
    return Object.assign(st, { r2: r2.sections, skipped: r2.skipped, retried2: r2.retried || [], add: reply.reply,
                               outcome: reply.recorded ? 'recorded' : 'not recorded: ' + reply.reply })
  },
)

const results = out.map((r, i) => r || { key: KEYS[i], outcome: 'lost: an agent died or a stage threw' })
for (const r of results) log(r.key + ': ' + r.outcome + (r.skipped && r.skipped.length ? ' (round 2 skipped: ' + r.skipped.join(',') + ')' : ''))
// writer and verifier are the NAMEs the coordinator passes to score_queue.py done KEY WHO --writer WRITER (manual 1.7.1, names_for 1.9.0).
return results.map(r => ({ key: r.key, writer: r.names ? r.names.writer : null, verifier: r.names ? r.names.verifier : null,
                           outcome: r.outcome, add: r.add || null, skipped: r.skipped || [],
                           retried: [].concat((r.retried1 || []).map(s => s + ':r1'), (r.retried2 || []).map(s => s + ':r2')) }))
