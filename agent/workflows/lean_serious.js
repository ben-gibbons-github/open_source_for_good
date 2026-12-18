export const meta = {
  name: 'lean-serious',
  description: 'Haiku writers add the serious matters the evidence holds to the org health summaries (or exempt them with a reason)',
  phases: [{ title: 'Add serious matters', detail: 'a writer drafts one cited sentence (or an exemption) per employer whose evidence holds a serious matter its org summary leaves out; a fresh editor checks each draft against the cited pages, corrects or drops it, and files' }],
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

// Launch from the repo root (the owner, 2026-11-11): bash python/lean/dbc.sh py lean/serious.py plan  first, then
//   Workflow({ scriptPath: 'agent/workflows/lean_serious.js', args: { lanes: 24, tag: 'sa', maxRounds: 60 } })
const LANES = args?.lanes ?? 12
const TAG = args?.tag ?? 'sa'
const MAXR = args?.maxRounds ?? 60
const RESCORE_NOTE = `RESCORE RULE (the owner, 2026-11-16): a rewrite is stored only together with a score. A filing that answers "RESCORE REQUIRED" for an employer is NOT a rejection and not a failure: the rewrite is staged and a separate rescore pool grades it. Count it as filed, do NOT rewrite the text again and do NOT score it yourself; carry on with your next employer.` + ' '
const VETTER = `
THE DAEMON REJECTS A WHOLE FILING FOR ANY OF THESE (2026-12-03: 45% of filings were rejected, each one a wasted turn; check every sentence you write against this list BEFORE you file):
 R1 NO RELATIVE TIME, EVER, even with a year in the sentence: today, yesterday, tonight, recently, currently, lately, presently, nowadays, now ("is now", "has now"), at present, to date, so far, latest, newest, most recent, last / this / next year, month, week, summer, season or decade, "N years ago", "in recent years", "over the past / last N years", "just announced", "earlier this year". State the absolute date from the source text ("in March 2024", "in 2023") or leave the word out ("a round of layoffs", not "the latest round of layoffs"; "has been certified since 2021", not "is now certified").
 R2 EVERY NEGATIVE FINDING (layoff, lawsuit, settlement, fine, breach, recall, injury, investigation, discrimination, strike, closure, loss, complaint ...) contains the item's SOURCE YEAR (printed under it on the sheet) and is worded in the past tense; see STEP 1 d below for where the year goes. An admission, an allegation or a breach also says who says it ("according to <named source>").
 R3 SAY EACH FACT ONCE. Before writing, read ALL THREE summaries on the sheet. A sentence is rejected when it states the same fact (the same figure, event, rating, award, headcount, lawsuit) as another sentence of the same summary or of another summary of this employer, even in other words and even from a different source. One source can carry many facts, but each sentence must hold something no other sentence holds (a different figure, name, place, programme or date). If every fact of a source is already told, skip it.
 R4 STATEMENT FIRST, SOURCE SECOND. Never write "<A page / site / report / article / record / filing> says | states | reports | notes | explains that X [n]." (rejected as srcfirst); write "X, according to <the source> [n]." ("The firm has 40 staff, according to its website [2]." not "Its website says the firm has 40 staff [2]."). The only exception is the FIRST sentence of an impact summary.
 R5 THE [n] MARKER GOES AT THE VERY END, right before the full stop, never in the middle ("A Glassdoor page [5] lists ..." is rejected: write "... , according to a Glassdoor page [5].") and never after a joining word (and, but, of, the).
 R6 NAME THE OUTLET: "according to Reuters" or "according to a reuters.com page"; never "a news report", "a local outlet", "an article", "a news site".
 R7 ONE SPELLING AND ONE DATE FORMAT PER EMPLOYER: copy what the employer's existing summaries use (US spelling with "Month D, YYYY", or UK spelling with "D Month YYYY"); look at the summaries on the sheet before you write a date or a word like license/licence, program/programme, center/centre.
 R8 ONLY facts in the cited source's own title or excerpt; the [n] must be a stored, live (not DEAD) source on the sheet; no quotation marks; no person named; no sentence about what was not found.
 R9 A sentence listed under DROPPED FOR A FAULT was removed for a real error: never write it again, never reword it, and never state the same fact from the same source unless the sheet shows a different source that really states it.
`
const PREAMBLE = RESCORE_NOTE + `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super, then report counts.` + VETTER
const WRITER_V5 = `A jobs site's org health summary must include a serious matter (a lawsuit, regulator action, death, abuse, fraud, layoffs, a data breach, discrimination) that the employer's stored evidence holds. Each task below gives ONE evidence item the summary leaves out. Your sentence will be published about a real organisation: a wrong party, year, status or outcome can get the site sued. But a true matter left out is a loss too: when the item plainly states a matter about this employer, WRITE it, stated exactly as far as the item goes. Exempt only for the reasons below.

STEP 1, VERIFY (do this in your head for every task before writing anything). Answer from the item's TITLE and EXCERPT only:
 a. PARTY (name only the parties the excerpt names for THIS matter; a co-defendant of another claim or a later case is not a party of this one): does the excerpt name THIS employer (the EMPLOYER line, or a clear short form of it) as the party the matter is about: the one sued, fined, investigated, that laid off staff or was breached? Not a namesake in another city or country, not a parent or subsidiary with another name, not a supplier, client or contractor, not a person acting alone (an employee, executive or official charged personally). If the item names another organisation as the party: EXEMPT wrong_entity. If the case is a person's own (charged personally): EXEMPT cannot_state.
 b. SOURCE: is the item a news outlet, a court or regulator record, a government page or the employer's own page? A law firm's "investigation" or "join the class action" page, a claim-lead site, a layoff or salary aggregator, a roundup page listing many stories, a forum, a social post or a review site is NOT a source for a legal or serious claim: EXEMPT cannot_state.
 c. WHAT HAPPENED: which status words does the excerpt itself use (filed, claims, sued, charged, investigated, settled, dismissed, fined, proposed, convicted, ruled)? You will use only those. A claim stays a claim; a proposed penalty stays proposed; never add an outcome the excerpt does not state, and never leave out one it does state (a settlement, a dismissal, a ruling for the employer).
 d. WHEN: every negative sentence must contain the item's SOURCE YEAR (printed under the item): the site rejects one without it. Put it in the attribution: "... according to a 2026 law.justia.com page [148]." Then:
    (i) if the excerpt or title states when THE EVENT happened, also date the event: "In 2017 a contractor sued the district for breach of contract, according to a 2026 southwestledger.news article [190]." (When both years are the same, once is enough: "In March 2024 ... according to a reuters.com article [14].")
    (ii) if the only date shown is the page's own publication date, do NOT say the event happened then: "... agreed to pay $1.55 million to settle a data breach lawsuit, according to a 2026 HIPAA Journal article [18]."
    (iii) a year that appears only in a case number dates nothing. If the SOURCE YEAR line says none, write "in an undated source".
 e. Is the SAME matter (the same case, breach, layoff or fine, not just the same kind) already told by a sentence of the three summaries? Then EXEMPT cannot_state ("already in the summary", naming that sentence's [n]).
 f. Is it a policy, a directory entry, or a mention that is not a matter? EXEMPT not_a_finding. A court docket or a case listing IS a matter: write what it shows ("A federal case against X was filed in the Southern District of California in 2024 and terminated later that year, according to a courtlistener.com page [n]."). An excerpt cut off before the outcome is fine: write only what it states.

STEP 2, WRITE one sentence (action write) only if a to f all pass:
 - The attribution is "according to a <site> <noun>" where <noun> is one of: page, article, report, record, ruling, filing, listing, website, database, statement, press release (never docket, opinion, decision or court document: those are refused).
 - Statement first, attribution second, citation last: "In March 2024 a former nurse sued the hospital over unpaid overtime, according to a reuters.com article [14]." The attribution names the item's website as shown on the sheet (reuters.com, courtlistener.com ...), never "a news report".
 - Name a month or a day only when the excerpt states it for this event; otherwise give the year alone. Name the court only when the excerpt names it. Name the employer as the party with the employer's name as the EMPLOYER line or the excerpt gives it.
 - Past tense, dated as step d decided; the status words from step c; the figures exactly as the excerpt gives them; only facts the title or excerpt states.
 - Never these words: allege, alleges, alleged, allegedly, allegation, accusation (write "claims", "claimed", "over claims of"). No relative time words (recently, currently, now, latest, to date, this year, last year, so far). No quotation marks. No person's name. Nothing about what was not found.
 - The employer's existing summaries set the spelling (US or UK) and the date format (Month D, YYYY or D Month YYYY): copy them.
 - The [n] of the item goes at the very end, right before the full stop. One sentence only.
 - For a lawsuit, court case, settlement, class action or legal claim set "lawsuit": true.
 - "support": 20+ characters copied EXACTLY from the item's title or excerpt, the words that show the party and what happened.
`
// The owner, 2026-12-07 ("create the ultimate accurate lawsuit writing pipeline"): writer bench (python/lean/writebench.py) on 150 past tasks: prompt v5 + the editor step (python/lean/writeedit.py)
// took the sentences a strict judge keeps as written from 48% to 79-88% and the filing-check pass rate of the final sentences to 94%. Each lane: a WRITER drafts the out file (it never files), then a fresh EDITOR checks every draft against the cited pages, corrects or drops it, and files.
const prompt = (name) => `${PREAMBLE}

You are ${name}, a summary writer. ${WRITER_V5}
TWO MORE RULES: (1) NEVER write allege, alleges, alleged, allegedly, allegation or accusation (the daemon rejects them): write "claims", "claimed", "over claims of". (2) A criminal case, plea or lawsuit whose PARTIES are a person (an executive, employee, coach, official) and not the employer is EXEMPT cannot_state ("the case's parties are a person, not the employer"). If an employer's block says ONE-SIDED, file at least one sentence A for it (state it without a year or amount the source does not show). Do not exempt every item of an employer.

NEVER run python or python3. Read sheets with sed/grep and write the out file with the Write tool; only "bash python/lean/dbc.sh ..." talks to the daemon.

1. Take a sheet: bash python/lean/dbc.sh serious claim ${name} --n 6
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, reply exactly NO MORE WORK and stop.
2. Read sheet_file: for each employer its name, its org health summary now, and the serious matters it leaves out (number, family, source, title, excerpt, SOURCE YEAR).
3. Write out_file (Write tool), one JSON line per employer: for a sentence {"key": "<the heading key>", "n": <the item number>, "sentence": "<your sentence>", "support": "<20+ characters copied exactly from that item's title or excerpt>", "lawsuit": true|false}; for an exemption {"key": "<key>", "n": <item number>, "exempt": "wrong_entity"|"not_a_finding"|"cannot_state", "why": "<30+ characters>"}. Set "lawsuit": true for a lawsuit, court case, settlement, class action or legal claim.
4. An EDITOR checks your sentences first: bash python/lean/dbc.sh py lean/writeedit.py sheet serious SHEET OUT_FILE
   If it prints "sentences": 0 (only exemptions), file it yourself: bash python/lean/dbc.sh serious file SHEET OUT_FILE ${name}   and fix only the lines it rejects. Then reply with the counts.
   Otherwise do NOT file it: reply with ONLY one line of JSON: {"edit": true, "sheet": "<the sheet value>", "out_file": "<out_file>"}`
const editPrompt = (name, sheet, out) => `${PREAMBLE}

You are ${name}, an EDITOR for a jobs website's employer summaries. A writer drafted the sentences in ${out} for sheet ${sheet}. Nothing is published until you file it. NEVER run python or python3; only "bash python/lean/dbc.sh ..." talks to the daemon.
1. Make the editor sheet: bash python/lean/dbc.sh py lean/writeedit.py sheet serious ${sheet} ${out}
   It prints JSON with edit_sheet, edit_out and then. If edit_sheet is empty, go to step 3.
2. Read edit_sheet in parts (sed -n 'A,Bp' FILE). Follow its EDITOR INSTRUCTIONS and FILING RULES exactly for every sentence: keep, soften (your corrected sentence) or drop. Write edit_out with the Write tool, then run the "then" command it gives (writeedit.py apply ...). Fix it if it says REJECTED.
3. File: bash python/lean/dbc.sh serious file ${sheet} ${out} ${name}   It lists the lines it rejects with the reason: fix only those lines in ${out} (keep every rule of the edit sheet) and file again, at most 3 times; a line you cannot fix becomes an exemption {"key": "...", "n": N, "exempt": "cannot_state", "why": "..."}.
Report only counts: sentences filed, corrected, dropped, exempted.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const name = `${TAG}${i}-${n}`
    const r = await lean(prompt(name), { label: `serious write ${name}`, phase: 'Add serious matters', model: 'haiku' })
    const txt = String(r ?? '')
    if (/NO MORE WORK/i.test(txt)) break
    const m = txt.match(/\{[^{}]*"sheet"[^{}]*\}/)
    let j = null
    try { j = m ? JSON.parse(m[0]) : null } catch (e) { j = null }
    if (!j || !j.sheet || !j.out_file) continue      // the writer filed a sheet of exemptions itself
    await lean(editPrompt(`${name}e`, j.sheet, j.out_file), { label: `serious edit ${name}`, phase: 'Add serious matters', model: 'haiku' })
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
