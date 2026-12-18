export const meta = {
  name: 'lean-whatitdoes',
  description: 'Pools of haiku writers that give every published employer an opening impact sentence saying what it does, built on a cited source',
  phases: [{ title: 'What it does', detail: 'each worker writes one cited opening sentence per employer from its stored sources' }],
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


// Launch from the repo root (the owner, 2026-11-07): Workflow({ scriptPath: 'agent/workflows/lean_whatitdoes.js', args: { lanes: 4, tag: 'wd', sheetsPerWorker: 3 } })
const LANES = args?.lanes ?? 4
const TAG = args?.tag ?? 'wd'
const SHEETS = args?.sheetsPerWorker ?? 3
const N = args?.perSheet ?? 15

const RESCORE_NOTE = `RESCORE RULE (the owner, 2026-11-16): a rewrite is stored only together with a score. A filing that answers "RESCORE REQUIRED" for an employer is NOT a rejection and not a failure: the rewrite is staged and a separate rescore pool grades it. Count it as filed, do NOT rewrite the text again and do NOT score it yourself; carry on with your next employer.` + ' '
const VETTER = `
THE DAEMON REJECTS A WHOLE FILING FOR ANY OF THESE (2026-12-03: 45% of filings were rejected, each one a wasted turn; check every sentence you write against this list BEFORE you file):
 R1 NO RELATIVE TIME, EVER, even with a year in the sentence: today, yesterday, tonight, recently, currently, lately, presently, nowadays, now ("is now", "has now"), at present, to date, so far, latest, newest, most recent, last / this / next year, month, week, summer, season or decade, "N years ago", "in recent years", "over the past / last N years", "just announced", "earlier this year". State the absolute date from the source text ("in March 2024", "in 2023") or leave the word out ("a round of layoffs", not "the latest round of layoffs"; "has been certified since 2021", not "is now certified").
 R2 EVERY NEGATIVE FINDING (layoff, lawsuit, settlement, fine, breach, recall, injury, investigation, discrimination, strike, closure, loss, complaint ...) states its YEAR (or month and year) in the sentence, as the source gives it, and is worded in the past tense with that year ("In 2020 the company laid off 120 staff, according to the Triad Business Journal [82]."), never the present tense with no date ("lays off 120"). Say "in an undated source" only when neither the sheet's SOURCE DATE nor the source text shows any date. An admission, an allegation or a breach also says who says it ("according to <named source>").
 R3 SAY EACH FACT ONCE. Before writing, read ALL THREE summaries on the sheet. A sentence is rejected when it states the same fact (the same figure, event, rating, award, headcount, lawsuit) as another sentence of the same summary or of another summary of this employer, even in other words and even from a different source. One source can carry many facts, but each sentence must hold something no other sentence holds (a different figure, name, place, programme or date). If every fact of a source is already told, skip it.
 R4 STATEMENT FIRST, SOURCE SECOND. Never write "<A page / site / report / article / record / filing> says | states | reports | notes | explains that X [n]." (rejected as srcfirst); write "X, according to <the source> [n]." ("The firm has 40 staff, according to its website [2]." not "Its website says the firm has 40 staff [2]."). The only exception is the FIRST sentence of an impact summary.
 R5 THE [n] MARKER GOES AT THE VERY END, right before the full stop, never in the middle ("A Glassdoor page [5] lists ..." is rejected: write "... , according to a Glassdoor page [5].") and never after a joining word (and, but, of, the).
 R6 NAME THE OUTLET: "according to Reuters" or "according to a reuters.com page"; never "a news report", "a local outlet", "an article", "a news site".
 R7 ONE SPELLING AND ONE DATE FORMAT PER EMPLOYER: copy what the employer's existing summaries use (US spelling with "Month D, YYYY", or UK spelling with "D Month YYYY"); look at the summaries on the sheet before you write a date or a word like license/licence, program/programme, center/centre.
 R8 ONLY facts in the cited source's own title or excerpt; the [n] must be a stored, live (not DEAD) source on the sheet; no quotation marks; no person named; no sentence about what was not found.
 R9 A sentence listed under DROPPED FOR A FAULT was removed for a real error: never write it again, never reword it, and never state the same fact from the same source unless the sheet shows a different source that really states it.
`
const PREAMBLE = RESCORE_NOTE + `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super. Edit no files except the one output file named below.` + VETTER

const prompt = (name) => `${PREAMBLE}

You are ${name}. For each employer on a sheet you write ONE opening sentence for its impact summary that says what the employer does.

NEVER run python or python3 (not even to read a sheet): the go green check about python processes fails when workers start any. Read sheets with sed/grep and write the out file with a shell heredoc; only the command "bash python/lean/dbc.sh ..." talks to the daemon.

1. Take a sheet: bash python/lean/dbc.sh whatitdoes claim ${name} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). Each block is one employer: its name, the sentence its impact summary now begins with, and its stored sources ([n], domain, title, excerpt).
3. For EACH employer write one sentence, 7 to 45 words, that says plainly what the employer does or is (for example "Name is a regional provider of skilled nursing and rehabilitative care, according to its own website [2]."). THE EMPLOYER IS ALWAYS THE SUBJECT of the sentence (the owner, 2026-11-26: a Haiku reader rejects an opening whose subject is a web page, article, report, regulator, government or person, such as "A BGR article describes Bose as ..." or "The county's plan describes ..."): write "Name is / provides / operates / makes / serves ...", then name the source after the statement. If the sheet shows a READER'S OBJECTION to the current opening, your sentence must remove exactly that problem. Rules:
   - Base it on ONE stored source that actually says it: prefer the employer's own website, then a reputable outside page (a news outlet, regulator, directory). Cite that source's [n] in the sentence and name the source in the sentence ("... , according to the company's own website [2].", "... , according to a Skilled Nursing News article [6]."; the FIRST sentence of an impact summary may instead read "<Source> says <what it does>"). Use only [n] numbers shown on the sheet.
   - CITATIONS GO AT THE END OF THE SENTENCE (the owner, 2026-11-11): put the [n] marker right before the closing full stop, not after the source's name ("The employer's own website describes Name as a regional provider of skilled nursing [2]."). STATEMENT FIRST, ATTRIBUTION SECOND (the owner, 2026-11-11): write what the source found first and who says it after, "The firm has 40 staff, according to its website [2].", never "According to its website, the firm has 40 staff." (no sentence opens with According to / Per / As reported by / In Y's view).
   - Say what the employer does (is a ... / provides ... / operates ... / makes ... / sells ... / serves ...), not how well, not a statistic, not an award, not a rating.
   - Word a self-description as the employer's statement. No quotation marks (say it in your own words). Name no person.
   - "support" must be a phrase of at least 20 characters copied EXACTLY (same characters and spaces) from that source's title or excerpt as shown on the sheet, which backs the sentence.
   - If no source on the sheet says what the employer does, use the best one that does describe its work and word the sentence to what it supports.
4. Write one JSON line per employer to out_file (Write tool, the whole file): {"key": "<the heading key exactly, without ##>", "sentence": "<the sentence with its [n]>", "support": "<exact phrase from the cited source>"}
5. An EDITOR checks sensitive sentences first: bash python/lean/dbc.sh py lean/writeedit.py sheet whatitdoes SHEET OUT_FILE
   If it prints "sentences": 0, file it yourself: bash python/lean/dbc.sh whatitdoes file SHEET OUT_FILE   and fix only the lines it rejects (rewrite the file with corrected lines and file again).
   Otherwise do NOT file it and take no more sheets: STOP at once and reply with ONLY one line of JSON: {"edit": true, "sheet": "<SHEET>", "out_file": "<OUT_FILE>"} (a fresh editor checks the sensitive sentences against their sources and files it).
6. Count the sheets you have filed. If fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`

// The owner, 2026-12-07 ("create the ultimate accurate lawsuit writing pipeline ... all sentence writing"): writer bench (python/lean/writebench.py): a fresh Haiku EDITOR that checks each drafted
// sensitive sentence (legal matters, events, negative findings, ownership, ratings, finances) against its cited pages took the share a strict judge keeps from 48% to 79-88%. Sheets with no sensitive sentence file as before.
const editPrompt = (name, sheet, out) => `${PREAMBLE}

You are ${name}, an EDITOR for a jobs website's employer summaries. A writer drafted the sentences in ${out} for sheet ${sheet}. Nothing is published until you file it. NEVER run python or python3; only "bash python/lean/dbc.sh ..." talks to the daemon.
1. Make the editor sheet: bash python/lean/dbc.sh py lean/writeedit.py sheet whatitdoes ${sheet} ${out}
   It prints JSON with edit_sheet, edit_out and then. If edit_sheet is empty, go to step 3.
2. Read edit_sheet in parts (sed -n 'A,Bp' FILE). Follow its EDITOR INSTRUCTIONS and FILING RULES exactly for every sentence: keep, soften (your corrected sentence) or drop. Write edit_out with the Write tool, then run the "then" command it gives (writeedit.py apply ...). Fix it if it says REJECTED.
3. File: bash python/lean/dbc.sh whatitdoes file ${sheet} ${out}   It lists the lines it rejects with the reason: fix only those lines in ${out} (keep every rule of the edit sheet) and file again, at most 3 times; delete a sentence you cannot fix.
Report only counts: sentences filed, corrected, dropped.`
async function lane(i) {
  let n = 0
  let dead = 0
  let empty = 0
  while (n < 200) {
    n += 1
    const r = await lean(prompt(`${TAG}${i}-${n}`), { label: `whatitdoes ${TAG}${i}-${n}`, phase: 'What it does', model: 'haiku' })
    { const em = String(r ?? '').match(/\{[^{}]*"edit"\s*:\s*true[^{}]*\}/)
      let ej = null
      try { ej = em ? JSON.parse(em[0]) : null } catch (e) { ej = null }
      if (ej && ej.sheet && ej.out_file) await lean(editPrompt(`${TAG}${i}-${n}e`, ej.sheet, ej.out_file), { label: `whatitdoes edit ${TAG}${i}-${n}`, phase: 'What it does', model: 'haiku' }) }
    // 2026-12-04: a spent weekly limit failed every agent while the lanes spawned hundreds more: five dead agents (null) in a row end the lane
    if (r == null) { dead += 1; if (dead >= 5) break } else dead = 0
    // 2026-12-04: the employers no stored source describes are served again and again, so a lane never saw NO MORE WORK (66 agents in two runs): three reports in a row with nothing stored end it
    if (/\b0 (sentences? )?(stored|written)\b|nothing (was )?(stored|written)|(stored|filed):? 0\b/i.test(String(r ?? ''))) { empty += 1; if (empty >= 3) break } else empty = 0
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\(bash [^)]*\)/g, ' ').replace(/--n \d+/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break   // a report that says it did NOT see NO MORE WORK, or that it filed work, is not the end (2026-11-12: lanes ended early on 'No NO MORE WORK seen')
  }
}

const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
