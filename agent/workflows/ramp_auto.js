export const meta = {
  name: 'ramp-auto',
  description: 'Keep scoring lanes and reviewer batches running in parallel slots until the queue and the held list are empty (no manual ramp)',
  phases: [{ title: 'Score', detail: 'each scoring slot claims a one-lane tranche and runs rerecord_batch_v5 until the queue is empty' },
           { title: 'Review', detail: 'reviewer slots take the next 25 held answers and run review_batch until none are left' }],
}

// ramp_auto.js (2026-10-30). Replaces the manual 15-second ramp. Each slot starts its next job the moment its last one finishes,
// so the machine stays at the slot ceiling without a coordinator checking it. The ceiling is the slot count: scoring slots and
// reviewer slots run together, and a child workflow shares the run's concurrency cap. Owner questions are not asked here: a
// held answer stays held and is listed in the journal for the next popup round.

const REPO = '/Users/8s/Documents/code/web/job_finder_super'
const RERECORD = REPO + '/agent/workflows/' + (args && args.rerecordScript ? args.rerecordScript : 'rerecord_batch_v5_planbatch.js')   // the default since its live trial passed (2026-10-31: 4 batch relays, 0 fallbacks, 0 lost plans); rerecord_batch_v5.js is the one-agent-per-key original
const REVIEW = REPO + '/agent/workflows/' + (args && args.reviewScript ? args.reviewScript : 'review_batch_v2.js')   // review_batch_v2.js (the default since its live trial passed, 2026-10-31: 2 chunk relays of 25 keys, 0 per-key fallbacks, no sentinel halt) renders a chunk of keys per relay agent; review_batch.js is the per-key original
const SCORE_SLOTS = args && args.scoreSlots !== undefined ? args.scoreSlots : 6   // 0 means none (0 is falsy)
const REVIEW_SLOTS = args && args.reviewSlots !== undefined ? args.reviewSlots : 3   // 0 means none (0 is falsy)
const FIRST_RUN = args && args.firstRun ? args.firstRun : 2000
const REVIEW_MOD = args && args.reviewMod ? args.reviewMod : 1   // reviewer supervisors split held rows by rowid % REVIEW_MOD
const REVIEW_REM = args && args.reviewRem ? args.reviewRem : 0
const GEN = args && args.gen ? String(args.gen) : '1'   // a new generation avoids tranche names and prefixes still held by an earlier run
const WRITE_DAY = args && args.writeDay ? args.writeDay : ''   // optional narrowing to local ids 'hand-DAY%'. 2026-10-31: empty by default; held-chunk selects answers whose writer is on record (what the gateway enforces), so no day needs bumping
const REVIEW_MIN = args && args.reviewMinApprovals ? args.reviewMinApprovals : 0   // 2026-10-31: only answers that already hold this many approvals (the later passes)
const REVIEW_EFFORT = args && args.reviewEffort ? args.reviewEffort : ''   // 'low' for those later passes (the owner, 2026-10-28: fast, lightweight reviewers on pass 3, 4 and maybe 5; asked again 2026-10-31)
const CHUNK = 25

// 2026-10-30 (gen 9 crash, wf_246389ca-f15: WorkflowAgentCapError after 978 of the 1000-agent lifetime cap): a child workflow's
// agents count against THIS run's SAME 1000-agent cap (workflow-authoring: "the child shares this run's ... agent counter"), so
// a supervisor that keeps claiming rounds until the queue is empty always eventually hits it, mid-key, and the whole run throws.
// A round of 5 keys through rerecord_batch_v5 costs about 18 agents/key (plan, shards, drafts, 2 check rounds, verifies) ~= 90;
// a held-chunk of 25 keys through review_batch costs about 2.5 agents/key ~= 65. Budget is reserved BEFORE each claim/chunk
// (synchronously, so two slots checking at once can't both think there's room for the same slice), and every slot stops
// cleanly once the reserve would cross SAFE_CAP, however many slots are running. The caller sees {done:true, agentsUsed} and
// relaunches a fresh generation to continue the queue (the queue, not this workflow, is what tracks what's left to do).
const SAFE_CAP = 700   // 300 of margin under the structural 1000 for estimation error and this script's own claim/held agents
const PER_KEY_SCORE = 18
const PER_KEY_REVIEW = REVIEW.endsWith('review_batch_v2.js') ? 1.3 : 2.5   // 2026-10-31: the chunked render needs ~1.1-1.2 agents a key (one review plus 1/25 of a relay), not 2.5; the old figure retired review supervisors at a third of their real use
let agentsUsed = 0
function reserve(n) {   // true and reserved, or false (no await happened yet, so this is race-free across slots)
  if (agentsUsed + n > SAFE_CAP) return false
  agentsUsed += n
  return true
}

const CLAIM_SCHEMA = {
  type: 'object',
  properties: { run: { type: 'string' }, keys: { type: 'array', items: { type: 'string' } } },
  required: ['run', 'keys'],
}
const HELD_SCHEMA = {
  type: 'object',
  properties: { keys: { type: 'array', items: { type: 'string' } } },
  required: ['keys'],
}

// One-lane tranche for this slot and round: the prefix is unique per slot and round, so the claim guard never refuses it.
// 2026-10-30: through the daemon's session-less call (`call -`) — claim() is not gated by any role, and it already prints
// {"run": ..., "keys": [...]} as its last line, so no second process is needed to read the tranche file back.
async function claimLane(slot, round) {
  const name = `auto-g${GEN}-s${slot}-r${round}`
  const prefix = `G${GEN}S${slot}R${round}`
  const run = FIRST_RUN + slot * 100 + round
  const cmd = `cd ${REPO} && python3 python/daemon.py call - -- python3 python/experiments/tools/tranche.py claim ${name} ` +
    `--prefix ${prefix} --lanes 1 --per 5 --first-run ${run} | tail -n 1`
  return agent(`Run exactly this Bash command: ${cmd}\n\nIts output is one JSON object, {"run": "...", "keys": [...]}. Copy its ` +
      '"run" value into the run field and its "keys" array into the keys field. Do not nest the object inside either field, and ' +
      'do not put "run" or "keys" (the field names) into the keys array.',
    { schema: CLAIM_SCHEMA, label: `claim:${name}`, phase: 'Score', model: 'haiku' })
}

async function scoreSlot(slot) {
  for (let round = 1; round <= 500; round++) {
    if (!reserve(1 + 5 * PER_KEY_SCORE)) return   // out of this generation's agent budget; a fresh one picks the queue up
    const c = await claimLane(slot, round)
    if (!c || !c.keys || c.keys.length === 0) return   // the queue is empty
    await workflow({ scriptPath: RERECORD }, { run: c.run, keys: c.keys, max: 32 })
  }
}

// The next 25 held answers, by a stable key order, for reviewer chunk i. Keys already released drop out of the held list.
// 2026-10-30: through the daemon (score_queue.py held-chunk; no role gate, no inline `python3 -c` spawn).
async function heldChunk(i) {
  const cmd = `cd ${REPO} && python3 python/daemon.py call - -- python3 python/experiments/tools/score_queue.py held-chunk ` +
    `${WRITE_DAY ? '--write-day ' + WRITE_DAY + ' ' : ''}${REVIEW_MIN ? '--min-approvals ' + REVIEW_MIN + ' ' : ''}--mod ${REVIEW_MOD} --rem ${REVIEW_REM} --limit ${CHUNK} --offset ${i * CHUNK}`
  return agent(`Run exactly this Bash command: ${cmd}\n\nIts output is one JSON object, {"keys": [...]}. Copy its "keys" array ` +
      'into the keys field (not the object itself, and not the field name "keys").',
    { schema: HELD_SCHEMA, label: `held:${i}`, phase: 'Review', model: 'haiku' })
}

let nextChunk = args && args.firstChunk ? args.firstChunk : 0   // 2026-10-31: a second set of reviewer supervisors starts further into the same list so the two sets do not take the same keys
async function reviewSlot(slot) {
  for (;;) {
    if (!reserve(1 + CHUNK * PER_KEY_REVIEW)) return   // out of this generation's agent budget
    const i = nextChunk++
    const h = await heldChunk(i)
    if (!h || !h.keys || h.keys.length === 0) return   // no held answers left
    await workflow({ scriptPath: REVIEW }, { run: `review-auto-${GEN}-${slot}-${i}`, who: `r${GEN}s${slot}n${i}`.replace(/[^A-Za-z0-9]/g, '').slice(0, 22), keys: h.keys, effort: REVIEW_EFFORT || undefined })
  }
}

phase('Score')
const scoring = Array.from({ length: SCORE_SLOTS }, (_, s) => scoreSlot(s + 1))
phase('Review')
const reviewing = Array.from({ length: REVIEW_SLOTS }, (_, s) => reviewSlot(s + 1))
await Promise.all([...scoring, ...reviewing])
return { done: true, agentsUsed, safeCap: SAFE_CAP }
