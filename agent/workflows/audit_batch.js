export const meta = {
  name: 'audit-batch',
  description: 'Random audits of recorded hand answers: one audit session per checker (manual.py render audit), one verdict each, by a scoring-checker agent (hook-enforced role)',
  phases: [{ title: 'Render', detail: 'manual.py render audit per checker' }, { title: 'Audit', detail: 'one Haiku scoring-checker, one verdict' }],
}

// audit_batch.js (2026-10-28, the owner's third fail line: "failure rate > 0.1% at the end of the process (after the reviewers)"). The
// audits queue (audits.py) holds every released hand answer (audits.route_released) and every fifth recorded one; nothing had worked it.
// Each checker renders its own audit session, claims the oldest open audit with `audits.py next`, gives ONE verdict and stops (one audit an
// agent keeps each context small; the phase text says to work until none are open, which a long-lived agent would do at 5x the price).
// args = { run: RUN_TAG, who: NAME_PREFIX, count: N }. Launch with the shell at the repository root (the hook's path is relative).
const ROOT = '/Users/8s/Documents/code/web/job_finder_super'
const PRE = 'export PATH=/opt/anaconda3/bin:$PATH; cd ' + ROOT + ';'
const RUN = args && typeof args.run === 'string' ? args.run : ''
const WHO = args && typeof args.who === 'string' ? args.who : ''
const COUNT = args && Number.isInteger(args.count) ? args.count : 0
if (!/^[A-Za-z0-9_.-]+$/.test(RUN)) throw new Error('args.run must be the run tag (letters, digits, _ . -)')
if (!/^[A-Za-z0-9_-]{2,24}$/.test(WHO)) throw new Error('args.who must be the checker name prefix (2 to 24 letters, digits, _ or -)')
if (COUNT < 1 || COUNT > 400) throw new Error('args.count: 1 to 400 audits')
const LINE = { type: 'object', properties: { line: { type: 'string' }, ok: { type: 'boolean' }, error: { type: 'string' } }, required: ['line', 'ok'] }
const OUT = { type: 'object', properties: { local_id: { type: 'string' }, verdict: { type: 'string' }, notes: { type: 'string' } }, required: ['verdict'] }

function render(i, effort) {
  return agent('Run exactly this one shell command, wait for its output, then put its single printed line, exactly as printed, into `line` (ok=true); ' +
      'if the command fails, ok=false and the error in `error`. Never fill `line` before the command has printed.\n\n' +
      PRE + ' python3 python/manual.py render audit --who ' + WHO + (i + 1) + ' --tag ' + RUN,
    Object.assign({ label: 'render:' + (i + 1), phase: 'Render', schema: LINE, model: 'haiku' }, effort ? { effort } : {}))
    .then(r => (r && r.ok && /^Session S[A-Za-z0-9_-]+ for /.test((r.line || '').trim())) ? r : null)
}

const slots = Array.from({ length: COUNT }, (_, i) => i)
const res = await pipeline(slots,
  (_s, _o, i) => render(i, 'low').then(r => r || render(i, null)),
  (r, _s, i) => r ? agent(r.line.trim() + '\n\nThis run: give exactly ONE verdict (the audit `audits.py next` hands you), then stop and reply; ' +
                          'other checkers take the rest. If `next` says none are open, reply verdict "none".',
                          { label: 'audit:' + (i + 1), phase: 'Audit', agentType: 'scoring-checker', schema: OUT, model: 'haiku' })
              : { verdict: 'render failed' })
const tally = {}
for (const r of res) { const v = (r && r.verdict) || 'lost'; tally[v] = (tally[v] || 0) + 1 }
log('verdicts: ' + JSON.stringify(tally))
return res.map((r, i) => ({ checker: WHO + (i + 1), r }))
