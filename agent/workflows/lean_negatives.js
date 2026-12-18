export const meta = {
  name: 'lean-negatives',
  description: 'Pools of haiku writers that add cited facts the results do show to summaries left thin once the "found no ..." sentences are removed',
  phases: [{ title: 'Add facts', detail: 'each writer adds cited, source-named sentences from the stored sources until the summary reaches its floor' }],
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

// Launch from the repo root (the owner, 2026-11-07): Workflow({ scriptPath: 'agent/workflows/lean_negatives.js', args: { lanes: 6, tag: 'ng', sheetsPerWorker: 2 } })
const LANES = args?.lanes ?? 6
const TAG = args?.tag ?? 'ng'
const SHEETS = args?.sheetsPerWorker ?? 2
const N = args?.perSheet ?? 8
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

You are ${name}. An employer's published summaries have lost their "Web search found no ..." sentences (a summary must never say what the results did NOT hold). Some are now shorter than their floor (impact 100 words, org 50, staff 25). You ADD sentences that state facts the stored sources DO show, so each summary reaches its floor. You never rewrite or remove the kept sentences.

NEVER run python or python3 (not even to read a sheet): the go green check about python processes fails when workers start any. Read sheets with sed/grep and write the out file with a shell heredoc; only the command "bash python/lean/dbc.sh ..." talks to the daemon.

1. Take a sheet: bash python/lean/dbc.sh negatives claim ${name} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). Each block is one employer: its name, the three KEPT summaries with their word counts and how many more words to add, and its STORED SOURCES (n, domain, title, excerpt).
3. For each summary that says ADD, write new sentences (about the number of words asked, a little over is fine) of facts the stored sources state: what the employer does, who it serves, where it works, its size, age, structure, programmes, leadership structure (never a person's name), the open roles it advertises, what staff or the employer's own pages say. Rules for EVERY sentence:
   - REMINDER (the owner, 2026-11-14): it is OK to write several sentences from the SAME source; each states a different fact it holds and cites it [n] at its end. Do not stop at one sentence per source when a summary is still under its floor.
   - It cites ONE stored source as [n] (only [n] numbers on the sheet) and names that source in words ("..., according to the company's own website [2].", "..., according to a Glassdoor overview page [5].", "..., according to the Boston Globe [7]."). A self-description is worded as the employer's statement.
   - An investigation, probe or charge that the cited report has only from UNNAMED SOURCES must say so in the sentence ("citing unnamed sources"); when the stored sources hold the employer\'s denial or response to an accusation, give it in the same sentence; never report a criminal investigation from a rumour or a minor outlet.
   - A civil lawsuit makes CLAIMS, never "charges". One sentence tells ONE incident: a figure belongs to the incident its own source describes (two breaches or two cases are never joined). Translate a foreign legal or labour term exactly or leave it out. 
   - Say "fatal" or that someone died only when a cited source says it. An FDA or device adverse-event report does not show cause. State an audit finding itself, never "a numbered finding". A settlement or motion that was pending in an old source is given as pending THEN. 
   - Tell each matter ONCE: read the whole summary first. A civil record is never an "offense". A newspaper site (oregonlive, mlive, nj.com) is not the organisation\'s own website.
   - An old criminal charge is given with how it ended (a dismissal, plea or verdict in the stored sources) or as an unproven charge. 
   - A settlement "finds" nothing (say who found it). A charge carries the year it was made, not the incident\'s. A source saying a case "will" or "could" succeed is old: look for the stored outcome. 
   - TRACKERS (the owner, 2026-12-02): a named layoff tracker or breach-listing site (the sites in python/lean/tracker_sites.json: warntracker.com, layoffs.fyi, kadoa.com, breachsense.com, board-cybersecurity.com and the like) IS a reputable source for a layoff or breach WHEN the sentence says what it is ("according to warntracker.com, a layoff tracker"). A law-firm page, class-action lead page, social post or forum still is not. PRESS WIRES (the owner, 2026-12-03): a press-release wire page (prnewswire.com, globenewswire.com, accessnewswire.com, businesswire.com) IS an acceptable source for what an organisation says about ITSELF WHEN the sentence says it is a press release ("according to a PR Newswire press release"); it does not independently confirm another party's claim against the employer. So keep a tracker-sourced layoff or breach and say what the site is.
   - CITATIONS GO AT THE END OF THE SENTENCE (the owner, 2026-11-11): write the [n] marker(s) right before the closing full stop, never in the middle ("The company serves 40 clinics, according to its own website [2].", not "The company's own website [2] says..."); several markers are fine ("... [2][7]."). STATEMENT FIRST, ATTRIBUTION SECOND (the owner, 2026-11-11): write what the source found first and who says it after, "The firm has 40 staff, according to its website [2].", never "According to its website, the firm has 40 staff." (no sentence opens with According to / Per / As reported by / In Y's view).
   - It states something the source's title or excerpt really says. "support" is a phrase of 20+ characters copied EXACTLY (same characters) from that source's title or excerpt.
   - No quotation marks. No person named. Never a sentence saying what is NOT in the results or what was not found, and no "no ... was found" or "the results do not ..." sentence: only what is present.
   - Do not repeat a fact the kept sentences already state.
4. Write one JSON line per employer to out_file (Write tool, the whole file): {"key": "<heading key exactly, without ##>", "impact": [{"text": "<sentence with [n]>", "support": "<exact phrase>"}], "org": [...], "qol": [...]} (use [] for a summary that needs nothing).
5. An EDITOR checks sensitive sentences first: bash python/lean/dbc.sh py lean/writeedit.py sheet negatives SHEET OUT_FILE
   If it prints "sentences": 0, file it yourself: bash python/lean/dbc.sh negatives file SHEET OUT_FILE   and fix only the lines it rejects (rewrite the file with corrected lines and file again).
   Otherwise do NOT file it and take no more sheets: STOP at once and reply with ONLY one line of JSON: {"edit": true, "sheet": "<SHEET>", "out_file": "<OUT_FILE>"} (a fresh editor checks the sensitive sentences against their sources and files it).
6. Count the sheets you have filed. If fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`
// The owner, 2026-12-07 ("create the ultimate accurate lawsuit writing pipeline ... all sentence writing"): writer bench (python/lean/writebench.py): a fresh Haiku EDITOR that checks each drafted
// sensitive sentence (legal matters, events, negative findings, ownership, ratings, finances) against its cited pages took the share a strict judge keeps from 48% to 79-88%. Sheets with no sensitive sentence file as before.
const editPrompt = (name, sheet, out) => `${PREAMBLE}

You are ${name}, an EDITOR for a jobs website's employer summaries. A writer drafted the sentences in ${out} for sheet ${sheet}. Nothing is published until you file it. NEVER run python or python3; only "bash python/lean/dbc.sh ..." talks to the daemon.
1. Make the editor sheet: bash python/lean/dbc.sh py lean/writeedit.py sheet negatives ${sheet} ${out}
   It prints JSON with edit_sheet, edit_out and then. If edit_sheet is empty, go to step 3.
2. Read edit_sheet in parts (sed -n 'A,Bp' FILE). Follow its EDITOR INSTRUCTIONS and FILING RULES exactly for every sentence: keep, soften (your corrected sentence) or drop. Write edit_out with the Write tool, then run the "then" command it gives (writeedit.py apply ...). Fix it if it says REJECTED.
3. File: bash python/lean/dbc.sh negatives file ${sheet} ${out}   It lists the lines it rejects with the reason: fix only those lines in ${out} (keep every rule of the edit sheet) and file again, at most 3 times; delete a sentence you cannot fix.
Report only counts: sentences filed, corrected, dropped.`
async function lane(i) {
  let n = 0
  let dead = 0
  while (n < (args?.maxRounds ?? 400)) {
    n += 1
    const r = await lean(prompt(`${TAG}${i}-${n}`), { label: `negatives ${TAG}${i}-${n}`, phase: 'Add facts', model: 'haiku' })
    { const em = String(r ?? '').match(/\{[^{}]*"edit"\s*:\s*true[^{}]*\}/)
      let ej = null
      try { ej = em ? JSON.parse(em[0]) : null } catch (e) { ej = null }
      if (ej && ej.sheet && ej.out_file) await lean(editPrompt(`${TAG}${i}-${n}e`, ej.sheet, ej.out_file), { label: `negatives edit ${TAG}${i}-${n}`, phase: 'Add facts', model: 'haiku' }) }
    // 2026-12-04: a spent weekly limit failed every agent while the lanes spawned hundreds more: five dead agents (null) in a row end the lane
    if (r == null) { dead += 1; if (dead >= 5) break } else dead = 0
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break   // a report that says it did NOT see NO MORE WORK, or that it filed work, is not the end (2026-11-12: lanes ended early on 'No NO MORE WORK seen')
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
