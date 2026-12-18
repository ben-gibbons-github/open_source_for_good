export const meta = {
  name: 'scan-fix',
  description: 'Haiku auditors verify the scan findings of one chunk against the real summary and fix what is truly wrong (drop or replace a sentence) through the daemon tools',
  phases: [{ title: 'Fix', detail: 'one auditor per chunk of scan findings' }],
}
// The owner, 2026-11-22: "The auditor agents can also fix issues as they find them." Every fix goes through the writers' own vetting (vet.admit: rule book, citations, live sources) via
// `vet.py dropsent` (a dropped sentence, tool dropdead: bypasses the floors) and `handfix.py apply` (a new cited sentence). Nothing is deleted without the auditor checking the sentence itself.
const S = '/private/tmp/claude-501/-Users-8s-Documents-code-web-job-finder-super/806a4fb1-596c-4498-9735-0c1f303c4a9f/scratchpad/scan'
const pass = args.pass
const round = args.round || 1
const from = args.from, to = args.to
const pad = (n) => String(n).padStart(4, '0')
const SCHEMA = { type: 'object', properties: { checked: { type: 'number' }, dropped: { type: 'number' }, replaced: { type: 'number' }, kept: { type: 'number' }, notes: { type: 'string' } }, required: ['checked', 'dropped', 'replaced', 'kept'] }
const prompt = (chunk, findings, drops, adds) => `You are an auditor who FIXES the problems a scan found in short cited summaries about employers on a jobs site. The scan input is ${chunk} (${pass === 'A' ? 'employers with their org / impact / qol summaries' : 'lawsuit sentences with the cited source excerpts'}); the scan's findings (possibly wrong: a reader skimmed them) are in ${findings}.
For EACH finding: first re-read the actual sentence${pass === 'B' ? ' and its cited excerpt' : ''} in the input file and decide yourself whether the problem is real and serious (a repeated sentence, a sentence about another entity, an unsupported or contradicting claim, a lawsuit sentence with no way to tell the case, an outcome the source does not show, promotional wording that cannot be verified...). Skip anything you are not sure of (kept).
Fix a real problem one of two ways:
 1. DROP the sentence (use this when a sentence is wrong, repeated, unsupported or about another entity). Append {"key","field","prefix"} to ${drops}, where prefix = the sentence's first 80 characters copied EXACTLY.
 2. REPLACE it (only when a better sentence is fully supported by a source of the same employer shown in the input): drop it as in 1 AND append {"key","field","sentence","support"} to ${adds}: sentence = the new sentence ending with its citation marker(s) like [12], worded as that source's claim (statement first, "..., according to X [n]"), no person names; support = 20+ characters copied exactly from the cited source text. Only for field qol or org, never for the first sentence of an impact summary (never drop an impact summary's FIRST sentence at all).
IGNORE (never fix, count as kept) findings of these classes: promotional_tone, unsupported_superlative, lawsuit_outcome_unclear, awkward_phrasing, and any similar wording about tone, praise, an unstated outcome or style (the owner says they are fine). Rules: NEVER drop a lawsuit, regulator, safety, death or other serious-matter sentence merely because it lacks a court, year or outcome, or reads unclearly (that needs a rewrite by a writer: mark it kept); drop such a sentence ONLY when the shown source text contradicts it, it is about another entity or namesake, or it repeats another sentence of the same summary (then keep the better one). Never drop a sentence for being slightly awkward or for a claim you merely cannot verify (kept). Drop at most 5 sentences in this chunk, never touch a summary's only sentence, never invent a fact or a source number. When done write both files as JSON arrays (use [] when empty), then run, with the Bash tool from the repo root /Users/8s/Documents/code/web/job_finder_super: 
  bash python/lean/dbc.sh py lean/vet.py dropsent ${drops}
  bash python/lean/dbc.sh py lean/handfix.py apply ${adds}
(never run python directly; skip a command whose file is []). Return how many findings you checked, dropped, replaced and kept.`
phase('Fix')
const jobs = []
for (let n = from; n < to; n++) jobs.push(n)
const results = await pipeline(jobs, async (n) => {
  const chunk = `${S}/${pass}/${pass}_${pad(n)}.json`
  const findings = `${S}/out${round > 1 ? round : ''}/${pass}_${pad(n)}.json`
  const drops = `${S}/fix/${pass}${round}_${pad(n)}_drops.json`
  const adds = `${S}/fix/${pass}${round}_${pad(n)}_adds.json`
  return await agent(prompt(chunk, findings, drops, adds), { label: `fix${pass}${pad(n)}`, phase: 'Fix', schema: SCHEMA, model: 'haiku' })
})
const ok = results.filter(Boolean)
const sum = (k) => ok.reduce((a, r) => a + (r[k] || 0), 0)
log(`${ok.length}/${jobs.length} chunks audited: ${sum('checked')} checked, ${sum('dropped')} dropped, ${sum('replaced')} replaced, ${sum('kept')} kept`)
return { chunks: jobs.length, audited: ok.length, checked: sum('checked'), dropped: sum('dropped'), replaced: sum('replaced'), kept: sum('kept') }
