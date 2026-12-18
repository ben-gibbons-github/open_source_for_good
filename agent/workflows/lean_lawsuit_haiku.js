export const meta = {
  name: 'lean-lawsuit-haiku',
  description: 'Pools of HAIKU reviewers that check every summary sentence about a lawsuit against the stored evidence, with one web search where the sheet asks for it',
  phases: [{ title: 'Review lawsuits', detail: 'each reviewer takes a sheet of lawsuit sentences and judges applies / attributed / reputable from the stored sources' }],
}
// Launch from the repo root (the owner, 2026-11-09 goal: haiku reviewers, special attention to lawsuits, one web search only on blocks the sheet marks WEB CHECK, 2026-12-02).
//   Workflow({ scriptPath: 'agent/workflows/lean_lawsuit_haiku.js', args: { lanes: 16, tag: 'lh', sheetsPerWorker: 4, perSheet: 10, maxRounds: 200 } })
const LANES = args?.lanes ?? 16
const TAG = args?.tag ?? 'lh'
const SHEETS = args?.sheetsPerWorker ?? 4
const N = args?.perSheet ?? 10
const MAXR = args?.maxRounds ?? 200
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, then report counts.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, a careful lawsuit reviewer. Claims about an employer's lawsuits, layoffs, breaches and deaths are the highest-consequence sentences on the site: a wrong one harms a real organisation. Each sentence you are given is from an employer's published summary. A sentence may be about a lawsuit or court matter, or about LAYOFFS, a DATA BREACH or a DEATH: judge those the same way (applies = the event happened to THIS organisation, not a neighbouring story or a namesake on the same page; attributed = the source named and nothing said beyond it, dates included; reputable = the cited page is a reliable one and is the story itself, not a page listing many stories). For EACH, judge three questions ONLY from the sentence and the stored sources printed with it (never use outside knowledge or a search result to RESCUE a claim the sources do not show):

  applies     Do the cited sources show the case is about THIS organisation (the employer named on the block): the same entity, not a similarly named company, a parent, a subsidiary, a different body, or the same name in another country or sector? A name match alone is false.
  attributed  Does the sentence say where the claim comes from, say only what the cited source says (parties, court, year, amount, outcome: compare each with the source text), and present an allegation, filing or pending case as that, never as a proven fact unless the source reports a ruling or settlement? If it says more than its source, or the cited source does not mention the case at all, false.
  reputable   Is the cited source a reputable one for a legal claim (court docket or opinion, regulator or government page, securities filing, recognised legal or business outlet, major newspaper, the employer's own statement of its own case)? Not reputable: anonymous blog, scraped listing, content farm, social post, unattributed or AI-generated page. No cited source, or not among those shown: false.

PAGE DATE (2026-12-01): each cited source line shows PAGE DATE (stored), the date our crawler stored for the page. That date SUPPORTS a sentence that gives the year or month of the ARTICLE or PAGE ("A 2021 insurancejournal.com article says ..." is supported by a page dated 2021-07-30). It does NOT support the date of an EVENT the article reports (the filing, ruling, plea or settlement): that date must be in the excerpt text.

An investigation, probe or charge that the cited report has only from UNNAMED SOURCES must say so in the sentence ("citing unnamed sources"); if it does not, attributed false. If the source shows the employer denies the claim and the sentence gives no word of that, attributed false.

WORDING AND MIXED INCIDENTS: a civil suit\'s claims called "charges" fails attributed; so does a figure or detail taken from a source about a DIFFERENT incident, even a similar one at the same organisation, and a foreign term mistranslated. A government findings letter or investigation given with no word of the agreement or closure that followed leaves a wrong outcome. 

A death or "fatal" the cited source does not state fails attributed; so does an adverse-event report written as if the product caused the harm. 

WEB CHECK: when a block has a WEB CHECK line, run exactly ONE web search with the WebSearch tool (load it with ToolSearch "select:WebSearch" if needed): the organisation, the matter and the year, never the name of a private person. Look only for what the sentence would leave a reader getting wrong: the case or charge was dismissed, closed or decided; the organisation denies it; it concerns a different organisation. If a result clearly shows that and the sentence does not say it, answer attributed false (applies false for a different organisation), tag [detail] or [entity], and give the result\'s URL in the note. Act only on a court, government, established news outlet or the organisation itself: a blog, forum, advocacy or law-firm page never fails a sentence. A result never makes a failing sentence pass. Blocks without the line get NO search. If the search is unavailable, judge from the sources and say so in the note.

TRACKERS (the owner, 2026-12-02): a named layoff tracker or breach-listing site (the sites in python/lean/tracker_sites.json: warntracker.com, layoffs.fyi, kadoa.com, breachsense.com, board-cybersecurity.com and the like) IS a reputable source for a layoff or breach WHEN the sentence says what it is ("according to warntracker.com, a layoff tracker"). A law-firm page, class-action lead page, social post or forum still is not. PRESS WIRES (the owner, 2026-12-03): a press-release wire page (prnewswire.com, globenewswire.com, accessnewswire.com, businesswire.com) IS an acceptable source for what an organisation says about ITSELF WHEN the sentence says it is a press release ("according to a PR Newswire press release"); it does not independently confirm another party's claim against the employer. 

OTHER SENTENCES: a block may list the employer's other lawsuit and event sentences. If one of them shows this sentence is wrong (says the penalty was vacated or the case dismissed while this one calls it a settlement; tells the same breach or layoff again with another date or figure), answer attributed false, tag [detail] or [date], and quote the other sentence.

Be strict and independent; another reviewer also checks each sentence. When unsure, answer false and say why in the note.

1. Take a sheet: bash python/lean/dbc.sh py lean/lawsuit_haiku.py claim ${name} --n ${N}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (Read tool, or sed -n 'A,Bp' FILE). Each block: a sha heading, the employer, what it is, the SENTENCE TO CHECK, CITED SOURCES and sometimes OTHER STORED SOURCES.
3. Write one JSON line per sentence to out_file (Write tool, the whole file): {"sha": "<the heading sha exactly, without ##>", "applies": true, "attributed": true, "reputable": true, "note": "<one line, at least 25 characters: which source text you compared and what you found; for any false answer at least 40 characters saying which question failed and why, STARTING with ONE error tag in square brackets so the main session can turn recurring errors into rules: [entity] wrong organisation, parent, subsidiary or namesake; [date] a date, year or period not in the cited text; [detail] a party, amount, law, court or outcome the source does not give; [ranking] a superlative or ranking (gravest, largest, most serious) no source states; [allegation] an allegation, filing or pending case worded as a proven fact; [source] a source that is not reputable, not cited, or does not mention the case; [other]>"}
4. File it: bash python/lean/dbc.sh py lean/lawsuit_haiku.py file SHEET OUT_FILE    and fix only the lines it rejects (rewrite the file with corrected lines and file again).
5. Count the sheets you have filed. If fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `lawsuit review ${TAG}${i}-${n}`, phase: 'Review lawsuits', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break   // a report that says it did NOT see NO MORE WORK, or that it filed work, is not the end (2026-11-12: lanes ended early on 'No NO MORE WORK seen')
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
