export const meta = {
  name: 'rerecord-batch-v5-planbatch',
  description: 'Section-writer re-records with no render agents after the plan: each agent starts its own session with manual.py begin (shards, three section writers, round-1 checks, verify, round-2 checks without considered, final verify)',
  phases: [
    { title: 'Plan', detail: 'one render agent: render-plan --sections (the shards of the pack)' },
    { title: 'Notes', detail: 'one item_notes reader per shard, side by side' },
    { title: 'Draft', detail: 'three section writers (audit, impact, qol), side by side' },
    { title: 'Check', detail: 'focused section checks (round 1: five; round 2: four, considered never)' },
    { title: 'Verify', detail: 'round 1 dry, round 2 final and recorded' },
  ],
}

// rerecord_batch_v5.js (2026-10-27, the owner's goal: "simplify tool calls ... remove any of the more complex scripts, steps").
// v4's sequence with its render agents gone: after the plan, every agent's prompt is one `manual.py begin` command, which starts the
// agent's own session (render-next under a per-key lock: it is idempotent) and prints page 1 of its instructions. A part whose agent
// did not report is begun again once with --retry (a new NAME). Round 2 never runs considered (it found nothing there in 441 checks).
// args = { run: RUN_TAG, keys: [employer keys] }.
const ROOT = '/Users/8s/Documents/code/web/job_finder_super'
const RUN = args && typeof args.run === 'string' ? args.run : ''
const KEYS = args && Array.isArray(args.keys) ? args.keys : []
if (!/^[A-Za-z0-9_.-]+$/.test(RUN)) throw new Error('args.run must be the run tag (letters, digits, _ . -)')
if (!KEYS.length) throw new Error('args.keys: no employer keys')
// 2026-10-27: resume a run. from 'round1' skips the plan, notes and sections (args.redo = {key: [sections]} begins those section writers
// again first, with --retry); from 'verify2' runs only the final verify. Every begin is idempotent, so a resumed step reuses its sessions.
// 2026-10-27 (experiment): args.effort = {step: level}, e.g. {"notes": "low", "check1": "low", "check2": "low"}; a step not named runs
// at the agent's default (medium for Haiku 5.5)
// rr-lane31/32 (2026-10-27): section checks at low effort found as much (1.94 findings a check against 2.01) for a third less output,
// so they run at low unless args.effort says otherwise; every other step stays at the default
const EFFORT = Object.assign({ check1: 'low', check2: 'low' }, args && args.effort && typeof args.effort === 'object' ? args.effort : {})
const FROM = args && typeof args.from === 'string' ? args.from : ''
const REDO = args && args.redo && typeof args.redo === 'object' ? args.redo : {}
// 2026-10-27 (rr-lane82..84: agents blocked at the hook): from 'round2' re-runs the round-2 checks under new names (--retry), then the
// final verify under a new name; a check skipped by rule replies SKIPPED and is fine
if (FROM && !['round1', 'round2', 'verify2'].includes(FROM)) throw new Error("args.from must be 'round1', 'round2', 'verify2' or left out")
const SECTIONS = ['audit', 'impact', 'qol', 'counts', 'considered']
const DRAFT_SECTIONS = ['audit', 'impact', 'qol']
const LINES = { type: 'object', properties: { lines: { type: 'string' } }, required: ['lines'] }
const REPLY = { type: 'object', properties: { reply: { type: 'string' } }, required: ['reply'] }
const VREPLY = { type: 'object', properties: { reply: { type: 'string' }, recorded: { type: 'boolean' } }, required: ['reply', 'recorded'] }

// 2026-10-28 (the owner: "two agents at a time rather than a massive swarm"; t3's 16 lanes ran into the plan's usage limit and
// recorded nothing): args.max caps the agents this workflow runs at once; every agent() call waits for a slot
const MAX = args && Number.isInteger(args.max) && args.max > 0 ? args.max : 0
let active = 0
const waiting = []
async function slot(fn) {
  if (MAX) { while (active >= MAX) await new Promise(r => waiting.push(r)); active++ }
  try { return await fn() } finally { if (MAX) { active--; const w = waiting.shift(); if (w) w() } }
}
const capped = (prompt, opts) => slot(() => agent(prompt, opts))

function safe(key) { return typeof key === 'string' && key.trim() !== '' && !/["`$\n\r\\]/.test(key) }

// 2026-10-30: plan/begin/cont route through the daemon's session-less call (`call -`) — manual.py joined its thread-safety
// allowlist (INPROCESS_SAFE) only after CHUNK_ITEMS was made thread-local and proven safe under concurrent threads, so this
// now runs in-process (no python3 spawned) instead of the double-spawn it would have been before that fix.

// The plan: the one render agent left (the workflow needs the shard count). Asked again once at the default effort if its reply is not JSON.
function plan(key) {
  const cmd = 'cd ' + ROOT + ' && python3 python/daemon.py call - -- python3 python/manual.py render-plan --key "' + key + '" --tag ' + RUN + ' --sections --packet'
  const ask = effort => capped('Run exactly this one command with the Bash tool: ' + cmd + '\n\nWait for its output, then return its printed line, ' +
      'unchanged, as the lines field. Never fill the lines field before the command has printed. Do nothing else.',
    Object.assign({ label: 'plan:' + key, phase: 'Plan', schema: LINES, model: 'haiku' }, effort ? { effort } : {}))
    .then(r => { try { const o = r && r.lines ? JSON.parse(r.lines) : null; return o && typeof o === 'object' ? o : null } catch (e) { return null } })
  return ask('low').then(out => out || ask(null))
}

// 2026-10-31 (the owner: "sure let's try it"): ONE relay agent plans every key of the run (a lane is 5) instead of one agent a key. Each command
// prints "P<index> " and then render-plan's JSON line; the script reads only lines of that exact shape whose JSON has a `notes` map, and a key
// without a valid line is planned on its own with plan(key) exactly as before. render-plan is idempotent (it reuses the sessions it already
// made), so repeating a plan is always safe. Its output is parsed as data here, never handed to another agent, so a garbled line costs only a fallback.
const PLANS = { type: 'object', properties: { lines: { type: 'array', items: { type: 'string' } } }, required: ['lines'] }
let planBatchRun = null
function planBatch() {
  if (planBatchRun) return planBatchRun
  const idx = KEYS.map((k, i) => i).filter(i => safe(KEYS[i]))
  const cmd = 'cd ' + ROOT + ' && ' + idx.map(i => "printf 'P" + i + " '; python3 python/daemon.py call - -- python3 python/manual.py render-plan --key \"" + KEYS[i] + '" --tag ' + RUN + ' --sections --packet').join('; ')
  planBatchRun = idx.length === 0 ? Promise.resolve({}) :
    capped('Run exactly this one command with the Bash tool: ' + cmd + '\n\nWait for it to finish. It prints one line per employer, each starting with the letter P and a number. ' +
        'Put EVERY printed line that starts with P and a number into `lines`, one array item per line, exactly as printed and in the order printed: ' +
        'do not change, shorten, merge or add anything. Never fill `lines` before the command has finished. Do nothing else.',
      { label: 'planbatch:' + KEYS.length + ' keys', phase: 'Plan', schema: PLANS, model: 'haiku', effort: 'low' })
      .then(r => {
        const byIndex = {}
        for (const raw of (r && Array.isArray(r.lines) ? r.lines : [])) {
          const m = String(raw).trim().match(/^P(\d+) (\{.*\})$/)
          if (!m) continue
          let o = null
          try { o = JSON.parse(m[2]) } catch (e) { o = null }
          if (o && typeof o === 'object' && o.notes && typeof o.notes === 'object' && !(Number(m[1]) in byIndex)) byIndex[Number(m[1])] = o
        }
        return byIndex
      })
      .catch(() => ({}))
  return planBatchRun
}
const planFor = (key, i) => planBatch().then(by => by[i] || plan(key))

// One agent that begins its own session. STEP and PART name it; a retry begins under a new NAME.
function begin(key, step, part, agentType, schema, phase, retry) {
  // the agents run in the repository root, and the hook refuses `export ...; cd ...;` (a ';' outside quotes): the plain command only
  const cmd = 'python3 python/daemon.py call - -- python3 python/manual.py begin --run ' + RUN + ' --key "' + key + '" --step ' + step +
    (part ? ' --part ' + part : '') + (retry ? ' --retry' : '')
  const prompt = 'Your first command, exactly: `' + cmd + '`. It starts your session (its session id is in the line it prints, after "for ' +
    'NAME (...): "; call -, the literal two characters, is not that session) and prints your instructions (page 1; the rest with ' +
    '`python3 python/daemon.py call YOUR_SESSION -- python3 python/manual.py show --session YOUR_SESSION --page N`, YOUR_SESSION being ' +
    'that printed session, never the run tag or "call -" again). Follow them exactly. If its first line says NOT READY, REFUSED or ' +
    'SKIPPED, reply with that line and stop.'
  const opts = { label: step + (part ? ':' + part : '') + (retry ? ':retry' : '') + ':' + key, phase, agentType, schema, model: 'haiku' }
  if (EFFORT[step]) opts.effort = EFFORT[step]
  return capped(prompt, opts)
}

// 2.22.0: the continuation of a verify that handed off (begin --cont: a fresh session of the same NAME, from its copy)
function cont(key, step) {
  const cmd = 'python3 python/daemon.py call - -- python3 python/manual.py begin --run ' + RUN + ' --key "' + key + '" --step ' + step + ' --cont'
  const prompt = 'Your first command, exactly: `' + cmd + '`. It starts your session (its session id is in the line it prints, after "for ' +
    'NAME (...): "; call -, the literal two characters, is not that session) and prints your instructions (page 1; the rest with ' +
    '`python3 python/daemon.py call YOUR_SESSION -- python3 python/manual.py show --session YOUR_SESSION --page N`, YOUR_SESSION being ' +
    'that printed session, never the run tag or "call -" again). Follow them exactly. If its first line says NOT READY, REFUSED or ' +
    'SKIPPED, reply with that line and stop.'
  return capped(prompt, { label: step + ':cont:' + key, phase: 'Verify', agentType: 'scoring-worker', schema: VREPLY, model: 'haiku' })
}

// A set of parts side by side; a part whose reply does not pass OK is begun again once. Returns {part: reply or null}.
async function parts(key, step, list, agentType, schema, phase, ok) {
  const first = await parallel(list.map(p => () => begin(key, step, p, agentType, schema, phase, false).then(r => [p, r])))
  const out = {}
  const again = []
  for (const pair of first.filter(Boolean)) { if (pair[1] && ok(pair[1])) out[pair[0]] = pair[1]; else again.push(pair[0]) }
  for (const p of list) if (!(p in out) && !again.includes(p)) again.push(p)
  if (again.length) {
    const second = await parallel(again.map(p => () => begin(key, step, p, agentType, schema, phase, true).then(r => [p, r])))
    for (const pair of second.filter(Boolean)) if (pair[1] && ok(pair[1])) out[pair[0]] = pair[1]
  }
  return out
}

const skipped = r => /^SKIPPED/.test(r.reply || '')
const out = await pipeline(KEYS,
  async (key, _o, i) => {
    if (!safe(key)) return { key, outcome: 'not sent (a quote, backtick, dollar sign or line break)' }
    if (FROM === 'verify2') return { key, outcome: 'round 2 checked' }
    if (FROM === 'round2') return { key, outcome: 'round 1 checked', again: true }
    if (FROM === 'round1') {
      const redo = Array.isArray(REDO[key]) ? REDO[key] : []
      if (redo.length) {
        const again = await parallel(redo.map(part => () => begin(key, 'section', part, 'scoring-worker', REPLY, 'Draft', true)))
        if (again.some(r => !r || !/^section \w+ \/tmp\/jsfg-hand-answers\/\S+_answer\.txt/.test(r.reply || ''))) return { key, outcome: 'sections lost again: ' + redo.join(',') }
      }
      return { key, outcome: 'drafted' }
    }
    const p = await planFor(key, i)
    if (!p || !p.notes) return { key, outcome: 'plan lost: ' + (p && p.refused ? p.refused : 'no shards') }
    const shards = Object.keys(p.notes)
    const notes = await parts(key, 'notes', shards, 'scoring-worker', REPLY, 'Notes', r => /^notes\b/.test(r.reply || ''))
    if (Object.keys(notes).length < shards.length) return { key, names: p.names, outcome: 'notes lost: shards ' + shards.filter(s => !(s in notes)).join(',') }
    // 2026-10-27 (rr-lane9): a section writer that declined ("section qol not written: ...") is not a draft: the reply names its file
    // 2026-10-27: a section writer that drops the key by the skip rule ends it as dropped (rr-lane17: MTC, NYC Parks); not retried
    const drafts = await parts(key, 'section', DRAFT_SECTIONS, 'scoring-worker', REPLY, 'Draft',
                               r => /^(section \w+ \/tmp\/jsfg-hand-answers\/\S+_answer\.txt|dropped:)/.test(r.reply || ''))
    const drop = Object.values(drafts).find(r => /^dropped:/.test(r.reply || ''))
    if (drop) return { key, names: p.names, outcome: 'dropped or failed: ' + drop.reply }
    if (Object.keys(drafts).length < 3) return { key, names: p.names, outcome: 'sections lost: ' + DRAFT_SECTIONS.filter(s => !(s in drafts)).join(',') }
    return { key, names: p.names, outcome: 'drafted' }
  },
  async (st, key) => {
    if (st && st.outcome === 'round 2 checked') return st
    if (!st || st.outcome !== 'drafted') return st
    const r1 = await parts(key, 'check1', SECTIONS, 'scoring-checker', REPLY, 'Check', r => !/^(NOT READY|REFUSED)/.test(r.reply || ''))
    if (Object.keys(r1).length < SECTIONS.length) return Object.assign(st, { outcome: 'round 1 checks lost: ' + SECTIONS.filter(s => !(s in r1)).join(',') })
    let v1 = await begin(key, 'verify1', '', 'scoring-worker', VREPLY, 'Verify', false)
    // 2.22.0: a verify that hands off after its first dry check is continued by a fresh session of the same NAME (its context stays under 100K)
    if (v1 && /^HANDOFF/.test(v1.reply || '')) v1 = await cont(key, 'verify1')
    if (!v1 || !/^round 1 checked/.test(v1.reply || '')) return Object.assign(st, { outcome: 'round 1 not checked: ' + (v1 ? v1.reply : 'lost') })
    return Object.assign(st, { outcome: 'round 1 checked' })
  },
  async (st, key) => {
    if (st && st.outcome === 'round 2 checked') {   // from 'verify2'
      // 2026-10-27: under a new name (--retry): the first verifier's session has its packet logged as printed, so an agent that
      // begins it again is told "printed already" and never sees it (Global Energy Alliance, Fort Defiance)
      const v2 = await begin(key, 'verify2', '', 'scoring-worker', VREPLY, 'Verify', true)
      const ran = v2 && !/^(NOT READY|REFUSED|SKIPPED)/.test(v2.reply || '')
      return Object.assign(st, { add: v2 ? v2.reply : null, outcome: v2 && v2.recorded && ran ? 'recorded' : 'not recorded: ' + (v2 ? v2.reply : 'lost') })
    }
    if (!st || st.outcome !== 'round 1 checked') return st
    const R2 = SECTIONS.filter(s => s !== 'considered')
    const r2 = st.again
      ? Object.fromEntries((await parallel(R2.map(p => () => begin(key, 'check2', p, 'scoring-checker', REPLY, 'Check', true).then(r => [p, r]))))
          .filter(pair => pair && pair[1] && !/^(NOT READY|REFUSED)/.test(pair[1].reply || '')))
      : await parts(key, 'check2', R2, 'scoring-checker', REPLY, 'Check', r => !/^(NOT READY|REFUSED)/.test(r.reply || ''))
    const done = Object.keys(r2)
    if (done.length < 4) return Object.assign(st, { outcome: 'round 2 checks lost: ' + SECTIONS.filter(s => s !== 'considered' && !done.includes(s)).join(',') })
    let v2 = await begin(key, 'verify2', '', 'scoring-worker', VREPLY, 'Verify', !!st.again)
    if (v2 && /^HANDOFF/.test(v2.reply || '')) v2 = await cont(key, 'verify2')
    if (!v2) return Object.assign(st, { outcome: 'round 2 lost: the final verifier did not finish' })
    // 2026-10-27 (rr-lane9): an agent once set recorded=true on a NOT READY reply; a reply that says it did not run is never a record
    const ran = !/^(NOT READY|REFUSED|SKIPPED)/.test(v2.reply || '')
    return Object.assign(st, { skipped: done.filter(s => skipped(r2[s])), add: v2.reply, outcome: v2.recorded && ran ? 'recorded' : 'not recorded: ' + v2.reply })
  },
)
const results = out.map((r, i) => r || { key: KEYS[i], outcome: 'lost: an agent died or a stage threw' })
for (const r of results) log(r.key + ': ' + r.outcome)
return results.map(r => ({ key: r.key, writer: r.names ? r.names.writer : null, verifier: r.names ? r.names.verifier : null, outcome: r.outcome, add: r.add || null, skipped: r.skipped || [] }))
