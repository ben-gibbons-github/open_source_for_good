export const meta = {
  name: 'lean-rules',
  description: 'Pools of haiku workers that write new sentence rules (lawsuits, figures, bad logic, mentions of the search) for the rule book; each rule must catch 25+ real defects',
  phases: [{ title: 'Write rules', detail: 'each worker studies real summary sentences, writes regular expressions for one family of defects, tests them against the sentence snapshot and adds those that catch 25+ true defects' }],
}
// Launch from the repo root (the owner, 2026-11-11 goal: 200 new rules, each catching 25+ summary issues, for incorrect lawsuits, figures, bad logic and mentions of search results):
//   Workflow({ scriptPath: 'agent/workflows/lean_rules.js', args: { lanes: 8, tag: 'ru', maxRounds: 12 } })
const LANES = args?.lanes ?? 8
const TAG = args?.tag ?? 'ru'
const MAXR = args?.maxRounds ?? 12
const ANGLES = {
  lawsuit: [
    'class actions, collective actions and mass claims described with no court, year or case name',
    'settlement, judgment, fine or verdict amounts stated without the source naming them, or stated as an exact figure with "about"/"roughly"',
    'sentences that turn an allegation, complaint, charge or filed case into a finding of fact ("violated", "was found", "illegally", "discriminated")',
    'plural or vague litigation ("multiple lawsuits", "several suits", "a number of complaints", "has faced litigation") with no case named',
    'regulator actions (EEOC, OSHA, DOL, NLRB, FTC, state attorney general) with missing year, agency or outcome, or an outcome that the sentence cannot know',
    'case outcomes ("dismissed", "settled", "won", "lost", "appeal") stated without a court, a date or a named source',
    'lawsuit sentences whose cited source is a directory, aggregator, blog, job board or law-firm advertisement rather than a court or news record',
    'cases named by number or caption only, individuals as parties, or plaintiffs described by personal details',
    'old cases (a decade or more) presented as current, or "ongoing"/"pending" status with no date',
    'cases about another organisation: parent, subsidiary, franchisee, namesake, a former name, a customer or vendor',
  ],
  figure: [
    'percentages and ratios with no stated base, source or year',
    'money amounts (revenue, funding, pay, fines, donations) with no year, no currency or no named source',
    'employee, member, patient, student or customer counts presented as exact or as current with no date or source',
    'ratings and scores ("4.2 out of 5", "rated 3.8") with no platform named or no number of reviews',
    'rankings, "top N", "largest", "leading", "fastest-growing" with no list, year or publisher named',
    'years and ages ("founded in", "for over 50 years", "since 1998") that contradict each other within one sentence or use "over/more than/nearly" with an exact-looking figure',
    'comparisons with the market or other employers expressed as numbers without the comparison set',
    'counts of locations, offices, programs, jobs, openings, countries with "more than"/"over" and no source',
    'impossible or implausible figures (percentages over 100, negative counts, a start year after an end year, pay far outside any range)',
    'figures attributed to "the company" or "the organization" without naming the document (annual report, website page, press release)',
  ],
  logic: [
    'inference stated as fact: "which means", "this shows", "this suggests", "indicating", "reflecting", "demonstrating", "therefore", "so"',
    'causal claims: "because", "due to", "as a result", "leads to", "resulting in", where the source does not state the cause',
    'hedged guesses written as findings: "likely", "probably", "appears to", "seems to", "may be", "could indicate"',
    'universal claims about people: "all employees", "everyone", "no one", "always", "never", "most workers" without a source',
    'comparisons and superlatives: "better than", "one of the best", "unlike other employers", "stands out", "unique" with no basis named',
    'a source described as proving what only an advertisement or self-description can say ("independently verified" for a company page; a job ad proving culture)',
    'circular, empty or filler sentences that add no fact ("this reflects the organization\'s commitment", "this is consistent with")',
    'predictions and recommendations ("should", "will likely", "is expected to", "candidates should")',
    'mixed attribution: a sentence that attributes two different claims to one source, or a source that names a different employer than the sentence',
    'absence reasoning: a conclusion drawn from something NOT being present ("no complaints" therefore safe; "no mention of" therefore none)',
  ],
  search: [
    'phrases that refer to "the sources", "the evidence", "the information available", "the data", "the documents", "available material", "reviewed material" as a body',
    'phrases about absence of information: "not specified", "does not specify", "not available", "no information", "limited information", "unclear", "could not be determined", "not disclosed"',
    'references to our own process: "was found", "were found", "found in", "located", "retrieved", "surfaced", "appeared in", "turned up", "discovered"',
    'references to a listing, snippet, page, excerpt, summary or result as an object ("the listing says", "the snippet", "the excerpt", "this page does not")',
    'phrases that say what a source does NOT say or cover ("does not mention", "does not describe", "does not provide", "does not list", "makes no reference")',
    'phrases that point to more information elsewhere or to what a reader should check ("see", "check", "more details", "further information", "visit")',
    'phrases that describe the evidence quality ("limited", "thin", "sparse", "few sources", "only one source", "mixed evidence", "evidence suggests")',
    'self-reference to our site or product ("our", "this summary", "this profile", "we", "the score", "rating system")',
    'dated or process words ("as of the latest", "at the time of review", "currently available", "recent reviews on file")',
    'mentions of a search engine, a database, an index or a crawler as the origin of a claim',
  ],
}
// Open-ended angles (goal raised to 1000 rules, 2026-11-11): the fixed lists above are used up by the first few hundred rules, so each kind also gets angles that send the worker to
// random sentences to find defect shapes nobody has written a rule for yet.
const OPEN = (kind, what) => [
  `OPEN EXPLORATION (${kind}): read 60 random sentences (bash python/lean/dbc.sh py lean/rule_book.py try '[a-z]{4}' --show 60 --seed <any number you choose, different every time>) and find a recurring ${what} that no rule in the book covers yet (grep the book's notes for your keywords first); write a rule for the shape you find`,
  `OPEN EXPLORATION (${kind}, narrow keyword): pick a keyword family you have not seen in the book's notes (use a different seed and a different word family each time) and probe it with 'try ... --show 30'; find ${what} among the sentences that contain it and write a rule`,
  `OPEN EXPLORATION (${kind}, by field): look at sentences from one field only by adding a context word typical of it (pay, benefits, culture, mission, programs, leadership, funding, locations, history, size, jobs) and find ${what} that no rule covers`,
  `OPEN EXPLORATION (${kind}, by source type): look at sentences that name one kind of source (a Glassdoor or Indeed page, a news article, a court record, a regulator, the company's own site, a review site, a nonprofit filing) and find ${what} typical of it that no rule covers`,
]
ANGLES.lawsuit.push(...OPEN('lawsuit', 'way a lawsuit, regulator action or legal-matter sentence is wrong, vague, unattributed or unverifiable'))
ANGLES.figure.push(...OPEN('figure', 'way a number, amount, percentage, rating, date or count is unsupported, vague, undated or implausible'))
ANGLES.logic.push(...OPEN('logic', 'way a sentence reasons badly (inference as fact, cause with no source, cliche, filler, circular, over-general, unattributed opinion)'))
ANGLES.search.push(...OPEN('search', 'way a sentence refers to our search, results, sources, scoring, our product or the absence of evidence'))
const KINDS = Object.keys(ANGLES)
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super, then report counts.`
const prompt = (name, kind, angle) => `${PREAMBLE}

You are ${name}, a rule writer. The site's employer summaries are checked by REGULAR-EXPRESSION RULES (the rule book, python/lean/rule_book.json): a sentence that matches a rule fails the server's green check and is rewritten or deleted. You write NEW rules. Your assignment:

  kind: ${kind}
  family of defects: ${angle}

A good rule catches a PATTERN OF DEFECT: at least 25 real sentences (in at least 15 different employers) that are truly wrong, unsupported, mis-worded or illogical, and almost no sentences that are fine. A rule that catches fine sentences is harmful (they would be rewritten or deleted), so precision beats reach.

Tools (run from the repository root; nothing is written except by "add"):
  bash python/lean/dbc.sh py lean/rule_book.py try 'REGEX' --show 12 --seed N     # how many of the ~400,000 current summary sentences match, in how many employers, and N-seeded random examples
  bash python/lean/dbc.sh py lean/rule_book.py add ID ${kind} 'REGEX' 'note'      # adds the rule if it catches 25-400 sentences in 15+ employers and is not a near-duplicate of a rule already in the book
  bash python/lean/dbc.sh py lean/rule_book.py status                              # the book's size
  bash python/lean/dbc.sh py lean/rule_book.py test 'a sentence'                   # which rules a sentence breaks

Steps:
1. Run bash python/lean/dbc.sh py lean/rule_book.py status and look at python/lean/rule_book.json's "id" and "note" fields only (grep '"id"\\|"note"' python/lean/rule_book.json | tail -80) so you do not repeat an existing rule.
2. Explore the family: run several 'try' probes (simple keywords or phrases of your family, --show 12 with different --seed values) and READ the examples. Look for sentences that really have the defect, then find the shape that separates the defective ones from the fine ones.
3. Write a candidate regular expression. It is case-insensitive and must be valid in BOTH Python and JavaScript: no (?P<name>), no inline flags like (?i), no \\A or \\Z, no lookbehind with variable length; use \\b, (?:...), |, \\d, \\s, [^.]{0,60} for "within the sentence" gaps. Test it with 'try' and READ at least 10 random examples (two different --seed values). Count how many are really defective.
4a. ATTRIBUTION TRAP (an independent audit of the first 118 rules found that about a quarter of them failed on this): a sentence that says WHO says it (the company's own website says, a careers page says, a named review site shows, a court record lists) AND carries a citation marker like [4] is properly attributed: for the families "no named source", "no basis", "no named document", "unattributed superlative", "own figure with no document" it is NOT a defect, however grand the claim. Your rule must therefore only catch sentences that LACK such an attribution (use a negative lookahead for says/states/reports/describes/according to/shows/lists plus a named source word), and when you read the 10 examples count how many are attributed-and-cited: if more than 1 of 10 is, the rule is wrong; tighten it or drop it. The same goes for a year or court that the sentence DOES give: do not catch sentences that already contain what the rule says is missing.
4. Add the rule ONLY when at least 9 of 10 examples you read are real defects of your family (not a fine sentence that merely contains the words). Use a short lowercase id with underscores, prefix ${kind}_ (for example ${kind}_vague_plural_suits), and a note of 40+ characters saying what is wrong with the sentences it catches. If it catches fine sentences, tighten it (require a context word nearby, exclude a safe form such as an attributed quotation of a court finding) and test again; give up on a candidate after 3 tries.
5. Aim for 8 accepted rules in all, and work FAST: at most 2 'try' probes per candidate, read the examples, add or drop it and move on (a worker that adds 1 rule in 15 minutes is too slow). Take the next candidate slice (offset + 40) as often as you need to reach 8. Rules that overlap (80%+) with an existing rule are refused automatically; a refusal means: move on to a different phrase family.
6. Report only: the ids you added and the count (one line).`

async function lane(i) {
  for (let n = 1; n <= MAXR; n += 1) {
    const kind = KINDS[(i + n) % KINDS.length]
    const angles = ANGLES[kind]
    // Every other round the worker mines the frequency list (goal raised to 1000 rules): python/lean/rule_book.py candidates prints 40 frequent phrases from sentences no rule flags yet,
    // each with an example; most are fine (a named source's attributed wording), the defects among them become rules. The offset differs per worker and round.
    const off = ((i * 37 + n * 101) % 61) * 40
    const angle = n % 2 === 0
      ? `MINING THE FREQUENT PHRASES: run  bash python/lean/dbc.sh py lean/rule_book.py candidates --offset ${off} --n 40  (a list of frequent phrases in the sentences no rule flags yet, with an example sentence each). Most phrases are fine: a named source's attributed wording is NOT a defect. Look for phrases that are a ${kind} defect in the sense of this kind (${kind === 'lawsuit' ? 'unsupported, vague, undated or unattributed legal matters' : kind === 'figure' ? 'unsupported, undated, unsourced or implausible numbers' : kind === 'logic' ? 'bad reasoning, filler, cliche, unattributed opinion, over-general claims' : 'references to our own search, results, sources, scoring or the absence of evidence'}); build a regular expression from the phrase and its close variants (alternation), probe it with 'try', and add it when 9 of 10 examples you read are real defects. If none of the 40 is a defect, take the next slice (offset ${off + 40}, then ${off + 80}) before giving up`
      : angles[(i * 3 + n) % angles.length]
    await agent(prompt(`${TAG}${i}-${n}`, kind, angle), { label: `rules ${TAG}${i}-${n} ${kind}`, phase: 'Write rules', model: 'haiku' })
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
