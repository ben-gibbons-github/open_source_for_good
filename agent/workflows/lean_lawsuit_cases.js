export const meta = {
  name: 'lean-lawsuit-cases',
  description: 'Pools of HAIKU workers that log, for every summary sentence about a lawsuit, the case and the parties its cited source names (so the employer can be checked against them)',
  phases: [{ title: 'Log cases', detail: 'each worker reads a sheet of lawsuit sentences and records the case caption, court, year and every party named in the cited source' }],
}
// Launch from the repo root (the owner, 2026-11-09: "a recorded per-lawsuit log of which employers that lawsuit affects ... throw for lines that reference lawsuits that
// don't include the employer whose summary we're writing"). Evidence only; no web search.
//   Workflow({ scriptPath: 'agent/workflows/lean_lawsuit_cases.js', args: { lanes: 12, tag: 'lc', sheetsPerWorker: 20, perSheet: 10 } })
const LANES = args?.lanes ?? 12
const TAG = args?.tag ?? 'lc'
const SHEETS = args?.sheetsPerWorker ?? 20
const N = args?.perSheet ?? 10
const MAXR = args?.maxRounds ?? 200
const RECHECK = args?.recheck ? ' --recheck' : ''      // 2026-11-30: re-read the sentences whose log says the employer is not a party (the name-form mismatches)
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, then report counts.`
const prompt = (name) => `${PREAMBLE}

You are ${name}, a lawsuit case logger. Each sentence you are given is from an employer's published summary and refers to a lawsuit, court case or legal finding. For EACH sentence, read the sentence and the CITED SOURCES printed with it (no web search, no outside knowledge) and record the case it refers to and the parties the cited source itself names: the plaintiffs, the defendants, a government agency that brought it, a class, a parent or subsidiary the source names. Write each party exactly as the source names it (for example "Enterprise Rent-A-Car of Baltimore", not "Enterprise"). Do NOT add the employer as a party unless the cited source names it. If the cited source names no party or does not describe the case, give ["(none named)"]: that is an honest answer and flags the sentence for correction.

1. Take a sheet: bash python/lean/dbc.sh py lean/lawsuit_haiku.py case-claim ${name} --n ${N}${RECHECK}
   It prints one line of JSON with sheet, sheet_file, out_file and count. If it prints NO MORE WORK, stop and report that.
2. Read sheet_file in parts (Read tool, or sed -n 'A,Bp' FILE). Each block: a sha heading, the employer whose summary holds the sentence, the SENTENCE and its CITED SOURCES.
3. Write one JSON line per sentence to out_file (Write tool, the whole file): {"sha": "<the heading sha exactly, without ##>", "caption": "<the case in one line: the parties, the court or agency, what it is about; at least 8 characters>", "parties": ["<party as the source names it>", "..."], "court": "<court or agency, or empty>", "year": "<year the source gives, or empty>", "source": <the [n] of the source you used, a number>}
3b. SAME ORGANISATION UNDER ANOTHER NAME: if a party the source names is the SAME organisation as the employer whose summary holds the sentence, written in another form (its full legal name, an acronym, a former name, a shortened name: "Texas State Technical College" for TSTC, "Educational Data Systems, Inc." for EDSI, "Oklahoma State University Medical Center" for OSU Medical Center), ALSO list the employer's name exactly as printed after EMPLOYER WHOSE SUMMARY HOLDS THE SENTENCE as a party. Never do this when the party is only a person (its former executive, a coach, an employee) or a different organisation: then the employer is not a party and you list only what the source names.
4. File it: bash python/lean/dbc.sh py lean/lawsuit_haiku.py case-file SHEET OUT_FILE    and fix only the lines it rejects (rewrite the file with corrected lines and file again).
5. Count the sheets you have filed. If fewer than ${SHEETS}, take another sheet (step 1); at ${SHEETS}, STOP. Also stop on NO MORE WORK. Report only counts.`
async function lane(i) {
  let n = 0
  while (n < MAXR) {
    n += 1
    const r = await agent(prompt(`${TAG}${i}-${n}`), { label: `case log ${TAG}${i}-${n}`, phase: 'Log cases', model: 'haiku' })
    if (/NO MORE WORK/i.test(String(r ?? '')) && !/\b(no|not|never|without|didn't|n't)\b[^.]{0,25}NO MORE WORK/i.test(String(r ?? '')) && !/(sheets?|filed|reviews?|checks?|claims?)\D{0,25}[1-9]/i.test(String(r ?? '').replace(/`[^`]*`/g, ' ').replace(/\b[a-z]{1,5}\d*-\d+[\w-]*/gi, ' '))) break   // a report that says it did NOT see NO MORE WORK, or that it filed work, is not the end (2026-11-12: lanes ended early on 'No NO MORE WORK seen')
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
