export const meta = {
  name: 'sample-review',
  description: 'A fleet of parallel Haiku readers reads the go green step 5 sample (100 employers), one chunk each, and records every verdict',
  phases: [{ title: 'Read', detail: 'one Haiku reader per chunk of the unreviewed sample keys' }, { title: 'Verify', detail: 'a second reading of every wrong verdict' }],
}
// The owner, 2026-12-04: "modify step 5 so that it gets tackled by a fleet of parallel sonnets instead of just you".
// Before launching: bash python/lean/dbc.sh py lean/handreview.py sample-chunks 10   (writes python/lean/work/sample_chunk_<i>.keys for the keys not yet reviewed)
// Launch from the repo root with args {chunks: <the number that command printed>}. Each reader records its keys with handreview.py done; the main session then reads only the "wrong" notes
// (checks they are real defects), turns each defect family into a candidate rule (several in parallel, golden gate, broad gate, strict read) and updates the writers' rule block (python/lean/writer_rules.json).
var leanOk
async function lean(p, o) {   // .claude/agents/step4-worker.md: few tools, no CLAUDE.md; the default worker when it is not loaded
  if (leanOk !== false) {
    try { return await agent(p, { ...o, agentType: 'step4-worker' }) } catch (e) { if (!/not found/.test(String(e))) throw e; leanOk = false }
  }
  return agent(p, o)
}
const N = Math.max(1, Math.min(Number(args && args.chunks) || 10, 800))      // 2026-12-15: cap 800 (was 200) for 3000-employer batches at five employers a reader
// 2026-12-15 (the owner's goal: optimize the global checking throughput of step 11, use as much cpu as you can): one workflow runs at most min(16, CPUs - 2) = 9 agents at once on this machine,
// so ONE run of 200 chunks needed about 22 waves. Several runs launched together on DISJOINT chunk ranges each get their own cap: args {from: 0, to: 50, dropFile: 'python/lean/work/dropsent_step11_a.json'},
// {from: 50, to: 100, dropFile: '...b.json'} ... (the chunk files are written once by `handreview.py sample-chunks 0 batch`). A ranged run NEVER re-chunks (that command rewrites every chunk file under the other runs)
// and never checks for skipped employers: after ALL ranged runs end, the main session runs `sample-chunks 0 batch` once and reads what is left, then applies each drop file with vet.py dropsent. No range args: unchanged (one run, all chunks, skipped check, dropsent_step11.json).
const PARTIAL = !!(args && args.to !== undefined)
const FROM = PARTIAL ? Math.max(0, Math.min(Number(args.from) || 0, 800)) : 0
const TO = PARTIAL ? Math.max(FROM, Math.min(Number(args.to) || 0, 800)) : N
const DROPFILE = (args && args.dropFile) || 'python/lean/work/dropsent_step11.json'
const prompt0 = (i) => `Repo /Users/8s/Documents/code/web/job_finder_super. You hand-review employers for go green's hand review. Rules: python ONLY via \`bash python/lean/dbc.sh py lean/<script>.py\` (NEVER python or python3 in any form), no semicolons in shell args (use commas), spaces in args become tildes, edit no files, do not start go green, pools or the daemon. Your keys: python/lean/work/sample_chunk_${i}.keys (one per line, tildes for spaces; if the file is missing or empty say so and stop).

Work in as FEW messages as you can (every message re-sends everything before it):
1. Read the keys file.
2. ONE command for all of them: \`bash python/lean/dbc.sh py lean/handreview.py show KEY1 KEY2 KEY3 ...\`. It prints each employer's three summaries and, below them, the stored text of every cited source: that is what you check against. Read EVERY sentence of all three summaries against its source, the impact summary included: a ranking, award, accreditation, certification, rating, money figure, ownership claim or detail about a private person is as risky as a lawsuit. Only if a sentence's source is not printed there or is cut off, run \`bash python/lean/dbc.sh py lean/showsrc.py KEY n,n\` (several numbers at once).
3. WEB SEARCH IS MANDATORY for every sensitive matter (the case and what happened after, who really owns or accredits the organisation, whether a rating page is this employer's): ONE search per matter, all your searches for all employers in the same message. An employer with no sensitive sentence needs no search. A search that finds nothing is NOT a defect when the cited source plainly supports the sentence (the owner, 2026-12-05); a sentence is wrong when search or its source contradicts it, shows a later outcome it leaves out, or when neither the cited source nor search supports it. A line "NOTE: X is in NO stored text of this source" is a defect for a sensitive sentence unless search shows X. A passage that merely stops short is not a defect.
4. Record all your verdicts in one message (one command each).

THE GOAL: be as accurate as possible about sensitive information (lawsuits, accusations, wrongdoing, safety, personal details, ownership, finances, ratings and reviews), so we do not open ourselves up to lawsuits. THE BAR (the owner, 2026-12-04): step 5 exists to catch anything that would get us SUED for printing it incorrectly: false or unsupported statements about an employer or a lawsuit. Getting small things wrong is not a big deal. Record WRONG only for a LEGAL-RISK defect: (1) a false or unsupported statement of wrongdoing, a lawsuit, charge, fine, penalty, settlement, investigation, safety, harassment, discrimination, layoff, data breach, death or abuse about the employer; (2) a lawsuit, case, enforcement action or negative news item that belongs to ANOTHER organisation (namesake, parent, affiliate, similar name or place) shown as this employer's; (3) a legal matter with the wrong status, party, amount, year or outcome (still open when closed or superseded, an allegation or settlement stated as a finding, dismissed or vacated shown as ongoing, an old negative finding presented as current when newer evidence in the sources contradicts it); (4) a negative claim the cited source does not say, or that rests only on a source that cannot carry it (law-firm ad, forum, social post, a different organisation's page); (5) a review, rating or staff-experience claim about another employer or misquoted in a way that is damaging; (6) a private person named or personal details; (7) a materially false claim about the employer that a reasonable employer would object to (a certification, accreditation, safety record or finances it does not have). Everything else is MINOR (wording, tense or counts of benign facts, undated labels): do not hunt for it, and never mark a key wrong for it; if you happen to see one, record ok with a note starting MINOR:. RECORD EVERY KEY: no legal-risk defect -> \`bash python/lean/dbc.sh py lean/handreview.py done KEY ok NOTE~WITH~TILDES\` (20+ chars, which sources you opened and what checked, no semicolons; begin the note with MINOR: and list them when you saw only small issues). Legal-risk defect -> \`bash python/lean/dbc.sh py lean/handreview.py done KEY wrong NOTE~WITH~TILDES --slipped HOW~IT~GOT~PAST --agents WHICH~PROMPTS~CHANGED --rule STEP~4~RULE\` where NOTE holds the exact sentence and the defect, --slipped (40+ chars) names the family and says no existing step 4 rule or writer check caught it, --agents (40+ chars) says no prompt was changed yet and that the family is logged for a candidate rule, --rule says 'no reliable rule yet' plus the family. Use tildes for every space in these values and no semicolons. Report under 80 words: keys in file, recorded ok count (and how many of them MINOR), recorded wrong count, one line per wrong naming key and the legal-risk defect.`
// The owner, 2026-12-07: "Haiku only! This includes the final step ... each time an employer is checked again, it uses a slightly different prompt": the reader applies focus number (hand reviews so far mod 10) + 1, read from the heading handreview.py show prints.
const FOCUS = [
  "read as a careful libel lawyer would",
  "read as the employer's own legal team looking for anything to sue over",
  "check every negative or legal sentence word for word against its cited source",
  "check first WHO each negative or legal sentence is about (a namesake, a parent, a former owner?)",
  "check first the STATUS and YEAR of every lawsuit, charge or investigation, and anything old stated as current",
  "check first every NUMBER in a sensitive sentence (fines, settlements, layoffs, deaths, ratings) against its source",
  "check first ATTRIBUTION: is each accusation stated as its source's claim, and is the source one that could support it",
  "check first PEOPLE and OWNERSHIP: private persons, owners, parents, certifications, accreditations",
  "check first that the impact summary's opening sentence says what the employer itself does, then the legal risk",
  "imagine the chief executive looking for one sentence they could prove false or unsupported",
]
const prompt = (i) => prompt0(i) + "\n\nCHECK FOCUS (Haiku only, a different prompt on every re-check): each employer heading says \"hand reviews so far: N\". For that employer use focus number (N mod 10) + 1 of this list, and still record everything that would get us sued: " + FOCUS.map((x, k) => (k + 1) + ". " + x).join(" | ")
// 2026-12-11: low effort was tried and REJECTED. On the same 20 employers and 21 known errors (handreview.py show --bench) it caught 14 then 9, the default 14 then 13,
// for about a third fewer weighted tokens. Accuracy beats cost: readers keep the default effort.
phase('Read')
// 2026-12-10 (the owner: optimize step 11): the whole batch ends in one file to drop. The readers return their wrong keys, a second, independent
// Haiku reading (review_verify.js) confirms or rejects each, and the confirmed sentences are written for one command:
//   bash python/lean/dbc.sh py lean/vet.py dropsent python/lean/work/dropsent_step11.json
const WRONG = { type: 'object', properties: { recorded: { type: 'number' }, wrong: { type: 'array', items: { type: 'string' } } }, required: ['recorded', 'wrong'] }
const res = await parallel(Array.from({ length: TO - FROM }, (_, k) => () => { const i = FROM + k; return lean(prompt(i) +"\n\nWhen every key is recorded, return recorded = how many keys you recorded and wrong = the keys you recorded as wrong, each written with spaces (not tildes) exactly as the employer key.", { label: `sample_chunk_${i}`, phase: 'Read', model: 'haiku', schema: WRONG }) }))
const read = res.filter(Boolean)
// 2026-12-11: one reader skipped an employer silently; the batch stayed open, and an open batch marks go green steps 2 to 10 passed without running them.
const LEFT = { type: 'object', properties: { chunks: { type: 'number' }, keys: { type: 'number' } }, required: ['chunks', 'keys'] }
let left = { chunks: 0, keys: 0 }
for (let round = 0; round < (PARTIAL ? 0 : 2); round++) {      // a ranged run never re-chunks (it would rewrite the chunk files under its sibling runs)
  left = await lean("Repo /Users/8s/Documents/code/web/job_finder_super. Run exactly this one command and nothing else: bash python/lean/dbc.sh py lean/handreview.py sample-chunks 0 batch\nReturn the chunks and keys numbers from the JSON line it prints. If it prints that there is no open batch or nothing left, return chunks 0 and keys 0.", { label: 'anything skipped?', phase: 'Read', model: 'haiku', schema: LEFT }) || { chunks: 0, keys: 0 }
  if (!left.keys) break
  log(`${left.keys} employer(s) were skipped: reading them`)
  const more = await parallel(Array.from({ length: Math.min(left.chunks, 25) }, (_, i) => () => lean(prompt(i) + "\n\nWhen every key is recorded, return recorded = how many keys you recorded and wrong = the keys you recorded as wrong, each written with spaces (not tildes) exactly as the employer key.", { label: `skipped_${i}`, phase: 'Read', model: 'haiku', schema: WRONG })))
  read.push(...more.filter(Boolean))
}
const wrong = [...new Set(read.flatMap((r) => r.wrong.map((k) => k.replace(/~/g, ' '))))]
log(`read ${read.reduce((n, r) => n + r.recorded, 0)} employers, ${wrong.length} marked wrong`)
if (wrong.length === 0) return { readers: read.length, of: TO - FROM, wrong: 0, confirmed: 0 }
phase('Verify')
const rows = (await workflow({ scriptPath: 'agent/workflows/review_verify.js' }, { keys: wrong })).filter((r) => r.confirmed && r.field !== 'none')
const drops = rows.map((r) => ({ key: r.key.replace(/~/g, ' '), field: r.field, prefix: r.sentence_start }))
if (drops.length > 0) await lean(`Write this exact JSON, unchanged, to ${DROPFILE} with the Write tool (full path /Users/8s/Documents/code/web/job_finder_super/${DROPFILE}). Do nothing else.\n${JSON.stringify(drops)}`, { label: 'write drops', phase: 'Verify', model: 'haiku' })
return { readers: read.length, of: TO - FROM, wrong: wrong.length, confirmed: drops.length, dropFile: drops.length ? DROPFILE : null, why: rows.map((r) => r.key + ': ' + r.why.slice(0, 100)) }
