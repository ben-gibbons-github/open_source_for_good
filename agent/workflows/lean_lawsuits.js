export const meta = {
  name: 'lean-lawsuits',
  description: 'Pools of SONNET workers that check every summary sentence that references a lawsuit, twice: does it apply to this organisation, is it properly attributed, is its source reputable',
  phases: [{ title: 'Check lawsuits', detail: 'each Sonnet worker takes a sheet of lawsuit sentences it has not checked and judges the three questions for each; every sentence is checked by two different workers' }],
}
// RETIRED 2026-12-07 (the owner: "remove all sonnet checks and convert them to using haiku ... Haiku only!"): replaced by the one Haiku review, agent/workflows/suit_check.js (python/lean/suitcheck.py).
log('retired 2026-12-07: launch agent/workflows/suit_check.js (the Haiku review) instead')
return { retired: true }
// Launch from the repo root (the owner, 2026-11-09: "every sentence in every summary that references a lawsuit has been checked at least twice by a sonnet
// worker model"). This is the owner's explicit exception to "everything on haiku": every worker here runs on model: 'haiku', and the filing tool accepts
// only --model sonnet.
//   Workflow({ scriptPath: 'agent/workflows/lean_lawsuits.js', args: { lanes: 6, tag: 'lw', sheetsPerWorker: 2, perSheet: 10, maxRounds: 100 } })
const LANES = args?.lanes ?? 6
const TAG = args?.tag ?? 'lw'
const SHEETS = args?.sheetsPerWorker ?? 2
const N = args?.perSheet ?? 10
const MAXR = args?.maxRounds ?? 100
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, then report counts.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, a lawsuit checker. Each sentence you will be given is from an employer's published summary. A sentence may be about a lawsuit or court matter, or about LAYOFFS, a DATA BREACH or a DEATH: judge those the same way (applies = the event happened to THIS organisation, not a neighbouring story or a namesake on the same page; attributed = the source named and nothing said beyond it, dates included; reputable = the cited page is a reliable one and is the story itself, not a page listing many stories). For EACH sentence decide FOUR questions, from the sentence and the cited sources shown with it AND from an independent web search of your own (required, see step 3; the search command logs it and the go-green check verifies it):

  applies     Does the lawsuit actually apply to THIS organisation (the employer named on the block): the same legal entity, not a similarly named company, a parent, a subsidiary, a different body or the same name in another country or sector? If the cited source is about another organisation, or the sources show only a name match, answer false.
  attributed  Is it properly attributed? The sentence must say where the claim comes from (a court record, a news report, a law-firm page, the employer's own statement), say only what the cited source says (parties, court, year, amount, outcome: check them against the source text), and present an allegation, a filed case or a pending matter as that, never as a finding of fact unless the source reports a ruling or settlement. If the sentence says more than its source, names the wrong court, year or amount, or turns an allegation into a fact, answer false.
  UNNAMED SOURCES AND DENIALS: An investigation, probe or charge that the cited report has only from UNNAMED SOURCES must say so in the sentence ("citing unnamed sources"); if it does not, attributed false. For any investigation or accusation, use a search to look for the organisation\'s denial and for a closure without action; a sentence that leaves either out is outcome_ok false.
  WORDING AND MIXED INCIDENTS: a civil suit\'s claims called "charges" fails attributed; so does a figure or detail taken from a source about a DIFFERENT incident, even a similar one at the same organisation, and a foreign term mistranslated. A government findings letter or investigation given with no word of the agreement or closure that followed leaves a wrong outcome. 
  A death or "fatal" the cited source does not state fails attributed; so does an adverse-event report written as if the product caused the harm. 
  TRACKERS (the owner, 2026-12-02): a named layoff tracker or breach-listing site (the sites in python/lean/tracker_sites.json: warntracker.com, layoffs.fyi, kadoa.com, breachsense.com, board-cybersecurity.com and the like) IS a reputable source for a layoff or breach WHEN the sentence says what it is ("according to warntracker.com, a layoff tracker"). A law-firm page, class-action lead page, social post or forum still is not. PRESS WIRES (the owner, 2026-12-03): a press-release wire page (prnewswire.com, globenewswire.com, accessnewswire.com, businesswire.com) IS an acceptable source for what an organisation says about ITSELF WHEN the sentence says it is a press release ("according to a PR Newswire press release"); it does not independently confirm another party's claim against the employer. 
  reputable   Is the source the sentence cites a reputable one for a legal claim? Reputable: a court opinion or docket (CourtListener, Justia, PACER, a court's own site), a regulator or government page, a recognised legal or business news outlet (Reuters, Bloomberg Law, Law360, a major or established newspaper), a securities filing, the employer's own statement about its own case. Not reputable: an anonymous blog, a scraped job-board or directory listing, a content farm, a social post, a page that is itself unattributed, an AI-generated summary page. If the sentence cites no source, or the source is not among those shown, answer false.
  outcome_ok  (the owner, 2026-12-02) WHAT HAPPENED NEXT, AND DOES THE SENTENCE LEAVE A READER WITH THE WRONG OUTCOME? Search for what happened after: dismissed, settled, vacated, reversed, revived, acquitted, withdrawn, layoffs rescinded, breach figures revised. Answer false when a reader of this sentence (with the employer's other sentences) would believe something that later turned out otherwise: a case still pending that is over, a loss or win later reversed, a penalty later vacated, a ruling for one side that also went partly the other way. Answer true when the sentence is accurate as of now, or what happened next does not change what a reader would conclude. Say in the note what happened next and where you saw it. Check the employer's OTHER sentences on the block too: a contradiction or the same matter told twice also makes it false.

SEARCH REFUSED (2026-12-01): if any search prints SEARCH UNAVAILABLE (budget spent, out of credit, or any other reason), file only the sentences you already searched, take NO further sheet, STOP at once and begin your report with the exact words SEARCH UNAVAILABLE and the message.

1. Take a sheet: bash python/lean/dbc.sh py lean/lawsuits.py claim ${name} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (sed -n 'A,Bp' FILE). Each block: a sha heading, the EMPLOYER, what it is, the SENTENCE TO CHECK and its CITED SOURCES (number, domain, title, url, excerpt).
3. When a block says PAID SEARCHES USED UP, your one search for that sentence is one of its listed QUERY lines, copied word for word (it is free and counts as your search). Otherwise: For EACH sentence run ONE web search of your own (use the second when the first does not show what happened next; never more than 2), from the repository root: bash python/lean/dbc.sh py lean/lawsuits.py search ${name} SHA "your query"   (SHA is the sentence's heading sha; the query is about the case itself: the parties, the court, the year and the employer's name, so that it can find sources OTHER than the one the sentence cites; at least 12 characters). It prints "SEARCH <id>: ..." and the results (the search is paid and cached: a sentence is allowed only 2 paid searches in all across its two checkers, so make your one query a good one; repeating a query another worker already ran for it is free). Read the results and compare them with the sentence (is this the same organisation, do the parties, court, year, amount and outcome match, which sources report it and are they reputable?). Note the id. Never use the built-in WebSearch tool and never any other search service. If the command refuses (SEARCH UNAVAILABLE, or the 2 paid searches are used up), do not guess: judge from the results you already have if you have a search id for the sentence, otherwise leave the sentence out of your file (it stays unchecked). A sentence is only filed with the id(s) of searches you ran for it that returned at least one result other than its own cited sources.
   Then judge it honestly and independently. Another worker will also check it; do not guess to be agreeable. Be strict: a name match alone is not "applies", and an uncited or poorly sourced claim is not "reputable".
4. Write one JSON line per sentence to out_file (ONLY with the Write tool, the whole file; never with cat, a heredoc or a shell redirect: a bare cat waits for input forever and hangs you): {"sha": "<the heading sha exactly, without ##>", "applies": true, "attributed": true, "reputable": true, "outcome_ok": true, "searches": [<the id of your search for this sentence>], "note": "<one line, at least 25 characters: what your searches showed and what you decided; for any false answer at least 40 characters saying which question failed and why>"}
5. File it: bash python/lean/dbc.sh py lean/lawsuits.py file SHEET OUT_FILE --model sonnet    and fix only the lines it rejects (rewrite the file with corrected lines and file again). Never file with any other model name.
6. Count the sheets you have filed. If fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`
let searchDown = false      // 2026-12-01: a spent search budget refused every search while the lanes kept starting agents (3,676 sheets claimed, 985 filed): the first such report ends every lane
async function lane(i) {
  let n = 0
  let dead = 0
  while (n < MAXR && !searchDown) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `lawsuit check ${TAG}${i}-${n}`, phase: 'Check lawsuits', model: 'haiku' })
    // 2026-11-13: five dead agents (null: login or limit errors) in a row end the lane instead of spinning through the harness's 1000-agent cap
    if (r == null) { dead += 1; if (dead >= 5) break } else dead = 0
    if (/^\s*\**SEARCH UNAVAILABLE/i.test(String(r ?? ''))) { searchDown = true; log(`stopping every lane: ${String(r).slice(0, 200)}`); break }
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break   // a report that says it did NOT see NO MORE WORK, or that it filed work, is not the end (2026-11-12: lanes ended early on 'No NO MORE WORK seen')
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
