export const meta = {
  name: 'rerecord-batch-v4',
  description: 'Section writers (manual 2.5.0): each key is read in shards by item_notes readers, then three section writers (audit, qol, impact) each write one section; round 1 merges them into the draft; then focused section checks and a verify in two rounds (round 1 dry, round 2 final and recorded)',
  phases: [
    { title: 'Notes', detail: 'item_notes readers, one per shard of 100 items (one shard for a smaller pack), side by side' },
    { title: 'Sections', detail: 'three section writers side by side (audit, qol, impact), each shown only its section; a failed one is re-rendered once' },
    { title: 'Check', detail: 'one section_check agent per section of a round (round 2 skips a section round 1 found nothing in and the verify did not change)' },
    { title: 'Verify', detail: 'a fresh verifier applies the findings: round 1 dry, round 2 final (the real add)' },
  ],
}

// rerecord_batch_v4.js (manual 2.5.0, packets 1.4.0, 9.130.0): rerecord_batch_v3.js with section writers (cost and speed plan step 1b). Every
// key is planned with render-plan --sections: its pack is read in shards (item_notes, one shard for 100 items or fewer), then render-next
// --step sections starts three section writers (audit, qol, impact) side by side, each shown only its section's items. Each writer
// dry-checks its own lines (add --section), and round 1 (render-next --step round1) merges the three partials into the writer's draft by
// code before the section checks. A failed section writer is re-rendered once (render-next --step sections --retry SECTION, a new NAME).
// The verify rounds and the round-2 checks are v3's, unchanged. No agent over 100K tokens is the purpose: each writer's packet holds only
// its section's items. v3 is kept as it was.
//
// rerecord_batch_v3.js (manual 2.4.0, packets 1.3.0, 9.129.0): rerecord_batch_v2.js with one change: a pack of more than 100 items is read
// first in shards (the item notes, cost and speed plan step 1). render-plan then returns the shards' bootstrap lines (`notes`) and no
// writer; every shard reader runs side by side and writes its notes file; render-next --step writer starts the writer once every shard
// passes notes-check. A failed shard is re-rendered once (render-next --step notes --retry). A pack of 100 items or fewer has no `notes`
// in the plan, and every step after it is v2's, unchanged.
//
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
const FROM = args && typeof args.from === 'string' ? args.from : ''   // '' (from the start) or 'round1' (the drafts are written)
if (FROM && FROM !== 'round1') throw new Error("args.from must be 'round1' or left out")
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
  const ask = effort => agent('Run exactly this one command with the Bash tool, wait for its output, then return its printed line, unchanged, as the lines field. ' +
      'Never fill the lines field before the command has printed. Do nothing else: ' + PRE + command,
    Object.assign({ label: 'render:' + label, phase, schema: LINES, model: 'haiku' }, effort ? { effort } : {}))
    .then(r => { try { const o = r && r.lines ? JSON.parse(r.lines) : null; return o && typeof o === 'object' ? o : null } catch (e) { return null } })
  // 2026-10-27: a low-effort render agent once answered before the command printed (lane 4, "PLACEHOLDER"); renders are idempotent
  // (render-next returns the sessions a step already started), so a reply that is not the JSON is asked again once, at the default effort.
  return ask('low').then(out => out || ask(null))
}

// A worker, checker or verifier is started with its bootstrap line only (its manual is what `manual.py show` prints).
function start(boot, label, phase, agentType, schema) {
  return agent(boot, { label, phase, agentType, schema, model: 'haiku' })
}

// 2.5.0: the three section writers of one key, side by side. lines maps each section to its bootstrap line. Returns the sections whose
// reply does not start with `section` (a failed or missing writer; the reply is the one-line answer the phase asks for).
function sectionRound(key, lines) {
  return parallel(Object.keys(lines).map(section => () => start(lines[section], 'section:' + section + ':' + key, 'Sections', 'scoring-worker', REPLY)
    .then(r => ({ section, ok: !!(r && /^section\b/.test(r.reply || '')) }))))
    .then(rs => rs.filter(x => !x.ok).map(x => x.section))
}

// 2.5.0: the section writers of a sections run: render-next --step sections (refused as missing while a shard's notes fail), then the
// three writers; a failed one is re-rendered once under a new NAME (--retry). Returns {ok: true} or {error}.
async function sectionWriters(key) {
  const out = await step('render-next --key "' + key + '" --tag ' + RUN + ' --step sections' + PACKET, 'sections:' + key, 'Sections')
  if (!out || !out.sections) return { error: out && out.missing ? 'the shards are not ready: ' + out.missing.join(',') : 'the sections render did not finish' }
  const failed = await sectionRound(key, out.sections)
  if (!failed.length) return { ok: true }
  const again = await step('render-next --key "' + key + '" --tag ' + RUN + ' --step sections --retry ' + failed.join(',') + PACKET,
    'sections-retry:' + key, 'Sections')
  if (!again || !again.sections) return { error: 'the section retry did not render' }
  const still = await sectionRound(key, Object.fromEntries(failed.map(s => [s, again.sections[s]])))
  return still.length ? { error: 'section writers failed after their retry: ' + still.join(',') } : { ok: true }
}

// 2.4.0: the item_notes readers of one pack side by side (lines maps each shard number to its bootstrap line). Returns the shard numbers
// whose reply does not start with `notes`.
function noteRound(key, lines) {
  return parallel(Object.keys(lines).map(i => () => start(lines[i], 'notes:' + i + ':' + key, 'Notes', 'scoring-worker', REPLY)
    .then(r => ({ i, ok: !!(r && /^notes\b/.test(r.reply || '')) }))))
    .then(rs => rs.filter(x => !x.ok).map(x => x.i))
}

// 2.4.0: the shards of a large pack, then the writer. A failed shard is re-rendered once under new NAMEs; the writer step names the shards
// whose notes it still lacks (missing), and those are re-read once more before the writer is asked again. Returns {writer} or {error}.
// 2.5.0: a sections run (plan.sections) waits for its shards and then the section writers instead of a writer.
async function notesThenWriter(key, lines, sectionsRun) {
  if (sectionsRun) {
    const failed0 = await noteRound(key, lines)
    if (failed0.length) {
      const out0 = await step('render-next --key "' + key + '" --tag ' + RUN + ' --step notes --retry ' + failed0.join(',') + PACKET, 'notes-retry:' + key, 'Notes')
      if (!out0 || !out0.notes) return { error: 'the notes retry did not render' }
      const again0 = await noteRound(key, out0.notes)
      if (again0.length) return { error: 'shard notes failed after their retry: ' + again0.join(',') }
    }
    return { sections: true }
  }
  const failed = await noteRound(key, lines)
  if (failed.length) {
    const out = await step('render-next --key "' + key + '" --tag ' + RUN + ' --step notes --retry ' + failed.join(',') + PACKET, 'notes-retry:' + key, 'Notes')
    if (!out || !out.notes) return { error: 'the notes retry did not render' }
    const again = await noteRound(key, out.notes)
    if (again.length) return { error: 'shard notes failed after their retry: ' + again.join(',') }
  }
  let w = await step('render-next --key "' + key + '" --tag ' + RUN + ' --step writer' + PACKET, 'writer:' + key, 'Draft')
  if (w && w.missing && w.missing.length) {
    const out = await step('render-next --key "' + key + '" --tag ' + RUN + ' --step notes --retry ' + w.missing.join(',') + PACKET, 'notes-retry2:' + key, 'Notes')
    if (!out || !out.notes) return { error: 'the notes retry for the writer did not render' }
    const still = await noteRound(key, out.notes)
    if (still.length) return { error: 'shard notes still failing: ' + still.join(',') }
    w = await step('render-next --key "' + key + '" --tag ' + RUN + ' --step writer' + PACKET, 'writer2:' + key, 'Draft')
  }
  if (!w || w.refused || !w.writer) return { error: w && w.refused ? w.refused : 'the writer waits for shards ' + (w && w.missing ? w.missing.join(',') : '?') }
  return { writer: w.writer }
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
  // Stage 1: the writer's full draft (render-plan starts the shards; a sections run starts the three section writers), dry-checked by each writer (an add --dry-run; the draft is recorded only by a verify).
  async (key, i) => {
    if (!safe(key)) { log('skipped (not sent: a quote, backtick, dollar sign or line break): ' + JSON.stringify(key)); return null }
    const plan = await step('render-plan --key "' + key + '" --tag ' + RUN + ' --sections' + PACKET, 'plan:' + key, 'Draft')
    if (!plan) return { key, outcome: 'not started (render refused)' }
    // 2026-10-27: args.from === 'round1' resumes a run whose drafts are written (render-plan is idempotent: it returns the shards and
    // names already started); round 1 merges the partials, and every step after it is the same.
    if (FROM === 'round1') return { key, names: plan.names, drafted: DRAFTS + plan.names.writer + '_answer.txt', outcome: 'drafted' }
    if (plan.sections) {   // 2.5.0: the shards first, then the three section writers; round 1 merges their partials into the draft
      const got = await notesThenWriter(key, plan.notes, true)
      if (got.error) return { key, names: plan.names, outcome: 'notes lost: ' + got.error }
      const sec = await sectionWriters(key)
      if (sec.error) return { key, names: plan.names, outcome: 'sections lost: ' + sec.error }
      return { key, names: plan.names, drafted: DRAFTS + plan.names.writer + '_answer.txt', outcome: 'drafted' }
    }
    let writerLine = plan.writer
    if (plan.notes) {   // 2.4.0: a large pack is read in shards first; the writer is rendered once they pass
      const got = await notesThenWriter(key, plan.notes, false)
      if (got.error) return { key, names: plan.names, outcome: 'notes or writer lost: ' + got.error }
      writerLine = got.writer
    }
    if (!writerLine) return { key, outcome: 'not started (render refused)' }
    const w = await start(writerLine, 'draft:' + key, 'Draft', 'scoring-worker', REPLY)
    if (!w || !/^draft\b/.test(w.reply || '')) return { key, names: plan.names, outcome: 'dropped or failed: ' + (w ? w.reply : 'the agent did not finish') }
    return { key, names: plan.names, drafted: DRAFTS + plan.names.writer + '_answer.txt', outcome: 'drafted' }
  },
  // Stage 2: round 1 -- the section checks on the writer's draft (a sections run merges its partials first, in the same render-next), then the verify round 1 (dry: a copy, the findings applied, add --dry-run).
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
