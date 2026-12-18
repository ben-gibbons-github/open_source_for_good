export const meta = {
  name: 'review-batch-v2',
  description: 'Full-read review of held answers: one review_full session per key (manual.py render), read by a scoring-reviewer agent (hook-enforced role)',
  phases: [{ title: 'Render', detail: 'manual.py render review_full per key' }, { title: 'Review', detail: 'one Haiku scoring-reviewer per key' },
           { title: 'Clear', detail: 'manual.py render hold_clear, same identity, for keys in args.holds' }],
}

// review_batch.js (2026-10-27). Replaces the coordinator's scratch copies (review_batch3..6.js), which started their reviewers as the
// default workflow subagent: the agent hook (python/agent_hook.py, the reviewer's command list) applies only to the scoring-* agent
// types, so those reviewers ran any shell command (rv-batch5: cat, grep and python3 -c on the hand ledger and tool-result files).
// Every reviewer here is agentType 'scoring-reviewer', whose hook allows only the reviewer's commands.
//
// args = { run: RUN_TAG, who: NAME_PREFIX, keys: [employer keys], holds: { key: holdId } }. Each key's reviewer is NAME_PREFIX + its
// 1-based index. A render reply that is not the bootstrap line is asked again once at the default effort (a low-effort agent once
// answered before its command printed); manual.py render starts a new session each time, so a second ask is made only when the
// first gave no line.
//
// 2026-10-29 (manual 2.26.0, the checker-hold backlog behind the owner's "work through the backlog until the server goes green"):
// a key present in args.holds has an open checker hold. When its review stage releases (or fixes) it, this adds a third, Clear
// stage: a hold_clear session rendered under the SAME reviewer identity (WHO+i) that just released the fix, so the gate
// ("only the reviewer who released the fix may clear the hold", checker_holds.py) is satisfied by construction rather than by a
// coordinator trying to impersonate a past reviewer afterward (owner question 7, which hit exactly that wall on Everpure/Bayada).
// Keys NOT in args.holds skip this stage entirely -- ordinary review batches are unaffected.
const ROOT = '/Users/8s/Documents/code/web/job_finder_super'
const PRE = 'export PATH=/opt/anaconda3/bin:$PATH; cd ' + ROOT + ';'
const RUN = args && typeof args.run === 'string' ? args.run : ''
const WHO = args && typeof args.who === 'string' ? args.who : ''
const KEYS = args && Array.isArray(args.keys) ? args.keys : []
const HOLDS = args && args.holds && typeof args.holds === 'object' ? args.holds : {}
// 2026-10-28 (the owner: "use fast & lightweight reviewers on pass 3, 4, and maybe 5"): args.effort ('low' | 'medium' | ...) sets the reviewer's effort
const REVIEW_EFFORT = args && typeof args.effort === 'string' ? args.effort : ''
if (!/^[A-Za-z0-9_.-]+$/.test(RUN)) throw new Error('args.run must be the run tag (letters, digits, _ . -)')
if (!/^[A-Za-z0-9_-]{2,24}$/.test(WHO)) throw new Error('args.who must be the reviewer name prefix (2 to 24 letters, digits, _ or -)')
if (!KEYS.length) throw new Error('args.keys: no employer keys')
const LINE = { type: 'object', properties: { line: { type: 'string' }, ok: { type: 'boolean' }, error: { type: 'string' } }, required: ['line', 'ok'] }
const OUT = { type: 'object', properties: { outcome: { type: 'string' }, released: { type: 'boolean' }, notes: { type: 'string' } }, required: ['outcome', 'released'] }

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

// 2026-10-30: through the daemon's session-less call (`call -`) — render is not gated by any role (evidence_gateway.session_start
// needs the coordinator token only for role=='coordinator'), so this is exactly as safe as the direct call it replaces, with no
// process spawned per render.
function render(key, i, effort) {
  return capped('Run exactly this one shell command, wait for its output, then put its single printed line, exactly as printed, into `line` (ok=true); ' +
      'if the command fails, ok=false and the error in `error`. Never fill `line` before the command has printed.\n\n' +
      PRE + ' python3 python/daemon.py call - -- python3 python/manual.py render review_full --who ' + WHO + (i + 1) + ' --key "' + key + '" --tag ' + RUN,
    Object.assign({ label: 'render:' + key, phase: 'Render', schema: LINE, model: 'haiku' }, effort ? { effort } : {}))
    .then(r => (r && r.ok && /^Session S[A-Za-z0-9_-]+ for /.test((r.line || '').trim())) ? r : null)
}

function renderClear(key, i, effort) {
  return capped('Run exactly this one shell command, wait for its output, then put its single printed line, exactly as printed, into `line` (ok=true); ' +
      'if the command fails, ok=false and the error in `error`. Never fill `line` before the command has printed.\n\n' +
      PRE + ' python3 python/daemon.py call - -- python3 python/manual.py render hold_clear --who ' + WHO + (i + 1) + ' --key "' + key + '" --tag ' + RUN,
    Object.assign({ label: 'renderclear:' + key, phase: 'Clear', schema: LINE, model: 'haiku' }, effort ? { effort } : {}))
    .then(r => (r && r.ok && /^Session S[A-Za-z0-9_-]+ for /.test((r.line || '').trim())) ? r : null)
}

// review_batch_v2 (2026-10-31, the owner: group the keys; up to 25 per relay): ONE relay agent renders a whole chunk of keys (args.renderChunk,
// default 25) instead of one relay per key. Nothing the relay returns is trusted as it is: every line must match the exact shape manual.py
// prints for THIS key's reviewer name (the sentinel halts all agents on a paraphrased bootstrap line), and any key whose line is missing or
// malformed is rendered on its own exactly as before. A render makes a new session each time, so only keys without a valid line are redone.
const RENDER_CHUNK = args && Number.isInteger(args.renderChunk) && args.renderChunk > 0 ? args.renderChunk : 25
const LINES = { type: 'object', properties: { lines: { type: 'array', items: { type: 'string' } } }, required: ['lines'] }
const chunkRuns = {}
function chunkLines(c) {
  if (chunkRuns[c]) return chunkRuns[c]
  const idx = []
  for (let i = c * RENDER_CHUNK; i < Math.min(KEYS.length, (c + 1) * RENDER_CHUNK); i++) if (safe(KEYS[i])) idx.push(i)
  const cmds = idx.map(i => 'python3 python/daemon.py call - -- python3 python/manual.py render review_full --who ' + WHO + (i + 1) + ' --key "' + KEYS[i] + '" --tag ' + RUN).join('; ')
  chunkRuns[c] = idx.length === 0 ? Promise.resolve({}) :
    capped('Run exactly this one shell command and wait for it to finish. It prints one line per employer, each starting with "Session ". ' +
        'Put EVERY printed line that starts with "Session " into `lines`, one array item per line, exactly as printed and in the order printed: ' +
        'do not change, shorten, wrap, merge or add anything. Never fill `lines` before the command has finished.\n\n' + PRE + ' ' + cmds,
      { label: 'renderchunk:' + c + ':' + idx.length + ' keys', phase: 'Render', schema: LINES, model: 'haiku', effort: 'low' })
      .then(r => {
        const byIndex = {}
        for (const raw of (r && Array.isArray(r.lines) ? r.lines : [])) {
          const line = String(raw).trim()
          const m = line.match(/^Session (S[A-Za-z0-9_-]+) for ([A-Za-z0-9_-]+) \(review_full\): your instructions are the output of python3 python\/daemon\.py call (S[A-Za-z0-9_-]+) -- python3 python\/manual\.py show --session (S[A-Za-z0-9_-]+)$/)
          if (!m || m[3] !== m[1] || m[4] !== m[1] || !m[2].startsWith(WHO)) continue
          const i = Number(m[2].slice(WHO.length)) - 1
          if (idx.includes(i) && String(i + 1) === m[2].slice(WHO.length) && !(i in byIndex)) byIndex[i] = { ok: true, line }
        }
        return byIndex
      })
  return chunkRuns[c]
}
const chunkRender = (key, i) => chunkLines(Math.floor(i / RENDER_CHUNK)).then(by => by[i] || null)

const res = await pipeline(KEYS,
  (key, _o, i) => safe(key) ? chunkRender(key, i).then(r => r || render(key, i, 'low')).then(r => r || render(key, i, null)) : null,
  (r, key) => r ? capped(r.line.trim(), Object.assign({ label: 'review:' + key, phase: 'Review', agentType: 'scoring-reviewer', schema: OUT, model: 'haiku' },
                                                     REVIEW_EFFORT ? { effort: REVIEW_EFFORT } : {}))
              : { outcome: 'render failed (or the key has a quote, backtick, dollar sign or line break)', released: false },
  (r2, key, i) => {
    if (!(r2 && r2.released && HOLDS[key])) return r2
    return renderClear(key, i, 'low').then(r => r || renderClear(key, i, null)).then(rc =>
      rc ? capped(rc.line.trim(), { label: 'clear:' + key, phase: 'Clear', agentType: 'scoring-reviewer', schema: OUT, model: 'haiku' })
           .then(cr => Object.assign({}, r2, { holdClear: cr }))
         : Object.assign({}, r2, { holdClear: { outcome: 'hold_clear render failed', released: false } }))
  })
return KEYS.map((k, i) => ({ key: k, reviewer: WHO + (i + 1), r: res[i] }))
