export const meta = {
  name: 'lean-addfacts',
  description: 'Haiku writers add the review-site ratings, financial statements and staff-experience findings the evidence holds to the QoL and org health summaries, one cited sentence each',
  phases: [{ title: 'Add facts', detail: 'each worker claims a sheet of employers and files one cited sentence per fact' }],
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


// Launch from the repo root (the owner, 2026-11-15, popup "Haiku writers"): Workflow({ scriptPath: 'agent/workflows/lean_addfacts.js', args: { lanes: 4, tag: 'af', kinds: 'qolrating,financial', sheetsPerWorker: 3, perSheet: 6 } })
// kinds: qolrating (review-site rating, QoL front), financial (org summary end), qolfinding (staff-experience finding, QoL end; held back until its detector is tightened).
const LANES = args?.lanes ?? 4
const TAG = args?.tag ?? 'af'
const SHEETS = args?.sheetsPerWorker ?? 3
const N = args?.perSheet ?? 6
const KINDS = args?.kinds ?? 'qolrating,financial'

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

You are ${name}. For each employer on a sheet you write ONE cited sentence for each fact it lists, from that fact's own source text.

NEVER run python or python3: the go green check about python processes fails when workers start any. Read sheets with sed/grep and write the out file with the Write tool; only "bash python/lean/dbc.sh ..." talks to the daemon.

1. Take a sheet: bash python/lean/dbc.sh py lean/addfacts.py claim ${name} --n ${N} --kinds ${KINDS}
   It prints one line of JSON with sheet, sheet_file, out_file and count (or NO MORE WORK: then stop and report that).
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). Each block is one employer: its current QoL and org summaries and FACTS TO ADD, numbered, each with a kind in brackets, the source number to cite and the source text.
3. For EACH numbered fact write ONE sentence from its source text only:
   - STATEMENT FIRST, ATTRIBUTION SECOND: say what was found, then who says it ("Indeed rates BorgWarner 3.7 out of 5 stars, with 1.4K reviews listed [72]."); never open with According to / Per / As reported by.
   - CITATIONS GO AT THE END: the [n] marker right before the closing full stop, with the source number the fact lists (only that one).
   - UNDATED SOURCES (the owner, 2026-11-18: 352 ratings sentences in 30 minutes were rejected for "a review figure lacks its finding's year"): a review-site rating needs the YEAR (or month and year) the source text states. When the claim sheet shows "SOURCE DATE (stored): YYYY-MM-DD" for the source, USE it: state its month and year (for example "updated August 2026"); never write "undated" for a source that shows a stored date. Only when the sheet shows no stored date AND the source text shows no date at all, record it as tried, not fileable with reason no_source_date and move on (do NOT write "An undated Indeed page ...": the filer rejects it). If the rating you were given does not match what the source text shows (the planner mis-parsed a page: e.g. it lists 3.0 from 27 reviews but the page says 3.6 from 2,364), also record it as not fileable (reason other).
   - [qolrating]: name the review site, WHAT KIND of score it is ("overall", "culture", "work-life balance", "pay and benefits" ... use "overall" for the main rating), and the rating out of 5 exactly as the source gives it (and the number of reviews when it gives it). If the source text says "Updated <date>" state that month and year ("updated June 2026"); if it states none write "undated" ("An undated Indeed listing gives an overall rating of 3.8 out of 5 from 51 reviews [9]."). A rating from FEWER than 50 reviews (3 or more) is required too while the QoL summary has room under its length cap (the owner, 2026-11-17): state it with its review count; it never counts toward the QoL anchor. Never write "in our search results".

   - [financial]: give the figure with its money amount AND the year or period it is for, as the source states them (revenue, net income, assets, debt, funding...); a figure with no year in the source text is skipped (the rule book rejects an undated revenue figure). If the source text holds no such figure, skip that fact.
     SAME SOURCE, ONE SENTENCE (2026-11-30: most employers have several [financial] facts that come from ONE page, e.g. a Form 990 or an annual report, and a second sentence restating the same page is rejected as a repeat): write ONE sentence that states every figure that page gives for the listed kinds (for example revenue, expenses and total assets, each with its money amount, all for the same year), file it against the FIRST of those facts, and leave the other facts of that same source unanswered: one sentence satisfies them all. Facts from DIFFERENT sources still get their own sentence.
   - [qolfinding]: say what the source reports about the employer's OWN staff or workplace (pay, benefits, leave, hours, layoffs, training, unions, safety, culture). One sentence per DISTINCT EVENT or fact: if several facts of an employer describe the same event, write ONE sentence for the best source and skip the rest. Never add anything the source text does not state (no "across five years", no totals you computed). Skip a fact whose source is a company profile, a directory, another company, or only mentions a topic word.
   - [floor] (the owner, 2026-11-19: this employer's summary is under its length floor and the source is judged relevant and not yet cited): state the most useful fact the source gives about the employer, from the source text only, as that source's claim, with its figure and its year when the text gives them; the sentence goes at the end of the summary the fact lists (field). Name no person; When the source holds no fact you can state in one honest sentence (nothing about the employer, an undated figure, another organisation), do NOT leave it out: record it as tried and not fileable with a notfileable line (see TRIED, NOT FILEABLE below; reason source_not_employer, no_source_date, no_scale or other), so it stops counting as outstanding.
   - [impactverified] / [impactdoeswell] (the owner, 2026-11-15: every positive thing the employer does is covered in the impact summary, measured or verified good first): say what the employer does or achieved, from the source text only, with its figure and year when the source gives them; the finding first, the source second; skip a fact whose source is another company, a directory or a profile, or states no real accomplishment. A [impactverified] fact states a measured result, an accreditation, an award or a certification: keep its number or mark exactly as the source gives it.
   - An investigation, probe or charge that the cited report has only from UNNAMED SOURCES must say so in the sentence ("citing unnamed sources"); when the stored sources hold the employer\'s denial or response to an accusation, give it in the same sentence; never report a criminal investigation from a rumour or a minor outlet.
   - A civil lawsuit makes CLAIMS, never "charges". One sentence tells ONE incident: a figure belongs to the incident its own source describes (two breaches or two cases are never joined). Translate a foreign legal or labour term exactly or leave it out. 
   - Say "fatal" or that someone died only when a cited source says it. An FDA or device adverse-event report does not show cause. State an audit finding itself, never "a numbered finding". A settlement or motion that was pending in an old source is given as pending THEN. 
   - Tell each matter ONCE: read the whole summary first. A civil record is never an "offense". A newspaper site (oregonlive, mlive, nj.com) is not the organisation\'s own website.
   - An old criminal charge is given with how it ended (a dismissal, plea or verdict in the stored sources) or as an unproven charge. 
   - A settlement "finds" nothing (say who found it). A charge carries the year it was made, not the incident\'s. A source saying a case "will" or "could" succeed is old: look for the stored outcome. 
   - TRACKERS (the owner, 2026-12-02): a named layoff tracker or breach-listing site (the sites in python/lean/tracker_sites.json: warntracker.com, layoffs.fyi, kadoa.com, breachsense.com, board-cybersecurity.com and the like) IS a reputable source for a layoff or breach WHEN the sentence says what it is ("according to warntracker.com, a layoff tracker"). A law-firm page, class-action lead page, social post or forum still is not. PRESS WIRES (the owner, 2026-12-03): a press-release wire page (prnewswire.com, globenewswire.com, accessnewswire.com, businesswire.com) IS an acceptable source for what an organisation says about ITSELF WHEN the sentence says it is a press release ("according to a PR Newswire press release"); it does not independently confirm another party's claim against the employer. 
   - One sentence, no quotation marks, name no person, no judgement words the source does not use. A complaint's, charge's or self-description's statement is worded as that source's claim ("the lawsuit claims that ..."); never use the word alleged, alleges, allegedly or allegation.
   - "support" must be a phrase of at least 20 characters copied EXACTLY from the source text shown for that fact.
   - LAWSUIT FLAG (the owner, 2026-11-25): when the sentence you write is about a lawsuit, a court case, a settlement, a class action or a legal claim, add "lawsuit": true to its JSON line; the daemon then runs every automated lawsuit check on it (a cited reputable source that shows the year, the court, the parties and the outcome; the employer is the party you name) and a lawsuit sentence submitted without the flag is rejected.
   REJECTIONS COST US (the owner, 2026-11-18: "craft your agents better so they don't keep writing rejections"; more than a third of filings were rejected, mostly for repeating a sentence the summary already holds and for the length cap). So BEFORE you write out_file:
   00. SORTED BY IMPORTANCE (the owner, 2026-11-18): the facts of each employer come with "importance N/10" (the shared judge's rating) and the MOST IMPORTANT evidence comes FIRST. Work through them in that order; when a summary has little room under its cap, the early, high-importance facts are the ones to file, and the later ones are the ones to give up on.
   0. EVIDENCE ALREADY CITED ELSEWHERE (the owner, 2026-11-18): a fact marked "ALREADY CITED in the X summary" uses a source another summary of the employer already cites. Take the unmarked facts first; write a marked fact ONLY when it is the last open fact of that employer (the only evidence left). Otherwise record it as tried, not fileable (reason other).
   a. READ the employer's current summaries on the sheet for the fact. If ANY sentence already states it (the same figure, subject or source, in any wording), do NOT file a second sentence for it: record it as tried, not fileable (reason other, sentence = the existing wording) and move on.
   b. CHECK EVERY sentence you are about to file with the no-write checker (step 5's try command) and file only the ones it accepts. A "repeats a sentence" or "length cap" reason from try means: drop that fact (record it as not fileable), never retype it in other words.
   c. A summary near its length cap has no room: add at most as many sentences as try accepts, and stop for that employer at the first cap rejection.
4. Write out_file (Write tool, the whole file), one JSON line per fact: {"key": "<heading without ##>", "kind": "<kind in brackets>", "n": <the source number>, "sentence": "...", "support": "<exact phrase>"}
5. An EDITOR checks sensitive sentences first: bash python/lean/dbc.sh py lean/writeedit.py sheet addfacts SHEET OUT_FILE
   If it prints "sentences": 0, file it yourself: bash python/lean/dbc.sh py lean/addfacts.py file SHEET OUT_FILE ${name}   and fix only the lines it rejects (rewrite the file with corrected lines and file again).
   Otherwise do NOT file it and take no more sheets: STOP at once and reply with ONLY one line of JSON: {"edit": true, "sheet": "<SHEET>", "out_file": "<OUT_FILE>"} (a fresh editor checks the sensitive sentences against their sources and files it).
   Fix only the rejected lines (rewrite the file with the corrected lines and file again). A rejection that says the summary would pass its length cap means: keep fewer sentences for that employer.
   TRIED, NOT FILEABLE (the owner, 2026-11-16): a fact you tried and cannot honestly file must NOT be left unanswered. Check a draft without writing: bash python/lean/dbc.sh py lean/addfacts.py try KEY KIND N "ONE SENTENCE [N]." "exact support phrase". Rewrite once or twice using the rejection reasons. When every honest sentence is still rejected (the rule book, the source text does not name or describe THIS employer, a negative finding with no source date, a rating with no scale), record it instead by adding this line to your out file and filing it with the others: {"key": "<heading without ##>", "kind": "<kind in brackets>", "n": <the source number>, "notfileable": "<rule_rejected | source_not_employer | no_source_date | no_scale | other>", "sentence": "<the last sentence you tried, or empty>"}. The coverage checks exempt a recorded fact (reversible, stored with your reason). Never record a fact you did not try.
6. Count the sheets you filed. Under ${SHEETS}: take another sheet (step 1). At ${SHEETS} or on NO MORE WORK: stop. Report only counts.`

// The owner, 2026-12-07 ("create the ultimate accurate lawsuit writing pipeline ... all sentence writing"): writer bench (python/lean/writebench.py): a fresh Haiku EDITOR that checks each drafted
// sensitive sentence (legal matters, events, negative findings, ownership, ratings, finances) against its cited pages took the share a strict judge keeps from 48% to 79-88%. Sheets with no sensitive sentence file as before.
const editPrompt = (name, sheet, out) => `${PREAMBLE}

You are ${name}, an EDITOR for a jobs website's employer summaries. A writer drafted the sentences in ${out} for sheet ${sheet}. Nothing is published until you file it. NEVER run python or python3; only "bash python/lean/dbc.sh ..." talks to the daemon.
1. Make the editor sheet: bash python/lean/dbc.sh py lean/writeedit.py sheet addfacts ${sheet} ${out}
   It prints JSON with edit_sheet, edit_out and then. If edit_sheet is empty, go to step 3.
2. Read edit_sheet in parts (sed -n 'A,Bp' FILE). Follow its EDITOR INSTRUCTIONS and FILING RULES exactly for every sentence: keep, soften (your corrected sentence) or drop. Write edit_out with the Write tool, then run the "then" command it gives (writeedit.py apply ...). Fix it if it says REJECTED.
3. File: bash python/lean/dbc.sh py lean/addfacts.py file ${sheet} ${out} ${name}   It lists the lines it rejects with the reason: fix only those lines in ${out} (keep every rule of the edit sheet) and file again, at most 3 times; delete a sentence you cannot fix.
Report only counts: sentences filed, corrected, dropped.`
async function lane(i) {
  let n = 0, empties = 0
  while (n < 60 && empties < 2) {      // two empty claims in a row end the lane (2026-11-16: lanes looped 110 times on NO MORE WORK)
    n += 1
    const r = String(await lean(prompt(`${TAG}${i}-${n}`), { label: `addfacts ${TAG}${i}-${n}`, phase: 'Add facts', model: 'haiku' }) ?? '')
    { const em = String(r ?? '').match(/\{[^{}]*"edit"\s*:\s*true[^{}]*\}/)
      let ej = null
      try { ej = em ? JSON.parse(em[0]) : null } catch (e) { ej = null }
      if (ej && ej.sheet && ej.out_file) await lean(editPrompt(`${TAG}${i}-${n}e`, ej.sheet, ej.out_file), { label: `addfacts edit ${TAG}${i}-${n}`, phase: 'Add facts', model: 'haiku' }) }
    empties = /NO MORE WORK/i.test(r) && !/filed\D{0,20}[1-9]/i.test(r.replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' ')) ? empties + 1 : 0
  }
}

const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
