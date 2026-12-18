export const meta = {
  name: 'review-verify',
  description: 'Second, independent Haiku reading of every hand-review finding marked wrong (step 11): only a confirmed sentence is returned for dropping',
  phases: [{ title: 'Verify', detail: 'one verifier per 4 employers' }],
}
// Step 11 (the owner, 2026-12-10, "optimize step 11"): the hand-review readers (sample_review.js) record a verdict; about 4 in 10 of their
// "wrong" findings do not survive a second reading, so nothing is dropped on one reading. Launch from the repo root with
// args {keys: ["employer key", ...]} (the keys recorded wrong; real keys, e.g. "texas a&m university", never HTML-escaped).
// Then drop the confirmed ones: write the returned rows as [{key, field, prefix: sentence_start}] to a file in python/lean/work/ and run
//   bash python/lean/dbc.sh py lean/vet.py dropsent THAT_FILE
// and read its notFound list (a curly apostrophe or the wrong summary field are the usual causes).
const KEYS = args?.keys ?? []
const SCHEMA = { type: 'object', properties: { results: { type: 'array', items: { type: 'object', properties: {
  key: { type: 'string' }, confirmed: { type: 'boolean' }, field: { type: 'string', enum: ['impact', 'org', 'qol', 'none'] }, sentence_start: { type: 'string' }, why: { type: 'string' } },
  required: ['key', 'confirmed', 'field', 'sentence_start', 'why'] } } }, required: ['results'] }
const prompt = (keys) => `You independently verify claims that a published employer summary holds a statement that would get the site sued if printed wrongly. Repo: /Users/8s/Documents/code/web/job_finder_super. HARD RULE: never run python or python3, use only the commands below. Change nothing, file nothing.

Your employers: ${keys.join(' | ')}

1. The first reader's notes: for each employer run grep -F '"key": "<employer>"' python/lean/hand_reviews.jsonl | grep '"wrong"' | tail -1   (all of these in one message).
2. ONE command for all: bash python/lean/dbc.sh py lean/handreview.py show KEY1 KEY2 ...   (spaces in a key become ~). It prints the summaries and the stored text of every cited source.
3. Check each note yourself, with WebSearch (all searches in one message). Do not assume the first reader is right.
confirmed = true only if the sentence is false, contradicted by its source or by search, about a different organisation or a private person's details, missing a later outcome that favours the employer, or supported by neither its cited source nor search. A search that merely finds nothing is NOT a defect when the cited source plainly supports the sentence. A line "NOTE: X is in NO stored text of this source" means we hold nothing that shows that figure: confirmed = true for it unless your search shows the figure. Otherwise, a passage that merely stops short is not evidence against a sentence. A properly attributed claim that its source supports is NOT a defect.
field = the summary the sentence is in. sentence_start = its first 60 characters copied EXACTLY from that summary, with its own apostrophes (empty, and field "none", when not confirmed). why = one short line.`
const chunks = []
for (let i = 0; i < KEYS.length; i += 4) chunks.push(KEYS.slice(i, i + 4))
phase('Verify')
var leanOk
async function lean(p, o) {   // .claude/agents/step4-worker.md: few tools, no CLAUDE.md; the default worker when it is not loaded
  if (leanOk !== false) {
    try { return await agent(p, { ...o, agentType: 'step4-worker' }) } catch (e) { if (!/not found/.test(String(e))) throw e; leanOk = false }
  }
  return agent(p, o)
}
const out = await parallel(chunks.map((c, i) => () => lean(prompt(c), { model: 'haiku', label: `verify ${i + 1}`, phase: 'Verify', schema: SCHEMA })))
return out.filter(Boolean).flatMap((r) => r.results)
