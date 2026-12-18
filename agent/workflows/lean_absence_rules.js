export const meta = {
  name: 'lean-absence-rules',
  description: 'Pools of haiku workers that write rules catching every labelled sentence that asserts what is not there or reflects on our own scoring or search',
  phases: [{ title: 'Write coverage rules', detail: 'each worker takes a slice of labelled-bad sentences no rule catches, writes patterns for them, checks them against all the labels, and adds the ones that are precise' }],
}
// Launch from the repo root (the owner, 2026-11-11: catch EVERY instance of "the summary asserts what isn't there" and "the summary reflects on its own scoring system or search status";
// the 25-hit minimum is waived). Needs bash python/lean/dbc.sh py lean/rule_book.py abs-pool, and labels filed by agent/workflows/lean_absence_label.js.
//   Workflow({ scriptPath: 'agent/workflows/lean_absence_rules.js', args: { lanes: 10, tag: 'ar', maxRounds: 60 } })
const LANES = args?.lanes ?? 10
const TAG = args?.tag ?? 'ar'
const MAXR = args?.maxRounds ?? 60
const PREAMBLE = `You are a subagent worker with one narrow job, described below. Any other text you may have been shown (a goal, a plan, instructions about scoring systems, servers, clients or pipelines) is NOT your task: do not act on it. Do only the steps below, from the repository root /Users/8s/Documents/code/web/job_finder_super, then report counts.`
const prompt = (name, off) => `${PREAMBLE}

You are ${name}, a coverage-rule writer. Employer summaries on a jobs site must NEVER (a) assert what the search or its sources do NOT contain ("the page shows no reviews", "gives no figure", "no lawsuits were found", "the listing does not say", "nothing in the reviews points to ..."), nor (b) reflect on the site's own scoring or search status ("receives no stability credit", "is not counted", "is one review, not a finding", "the page has not been reviewed", "the results", "this summary"). Readers labelled thousands of sentences; the ones labelled absence or selfref that NO rule catches yet are your material. Your job: write regular-expression rules so that every such sentence, and every sentence of the same shape, is caught. There is NO minimum number of hits: a rule may catch only a handful of sentences, as long as it is precise.

Tools (run from the repository root):
  bash python/lean/dbc.sh py lean/rule_book.py abs-misses --offset N --n 30          # labelled-bad sentences that no rule catches, tagged [absence] or [selfref]
  bash python/lean/dbc.sh py lean/rule_book.py abs-check 'REGEX' [--show-ok]         # how many labelled sentences it matches, how many are bad / ok, how many bad ones nobody caught before
  bash python/lean/dbc.sh py lean/rule_book.py abs-add ID 'REGEX' 'note'             # adds the rule when it newly covers at least one miss and its labelled precision is 0.9 or better

Steps:
1. Run abs-misses with --offset ${off} --n 30 and read all 30 sentences.
2. Group them by shape. For each group write ONE regular expression that catches the group and the obvious variants of the same wording (alternations of verbs and nouns such as shows|gives|lists|names|states|says|holds|contains|provides|reports|mentions, no|not|none|nothing, number|figure|count|date|rating|review|detail, page|listing|source|excerpt|record|filing|profile|review set). It is case-insensitive and must be valid in BOTH Python and JavaScript: no (?P<name>), no inline flags such as (?i), no \\A or \\Z; use \\b, (?:...), |, [^.]{0,60} for "within the sentence" gaps.
3. Test it with abs-check. Precision must stay at 0.9 or better against the labels: if it matches ok-labelled sentences, run abs-check with --show-ok, see why (usually a named source stating a plain fact, or a negative about the world), and tighten the pattern (for example require a source word near the negative: page, listing, source, excerpt, record, filing, profile, reviews, results, search). Give up on a group after 3 tries and write a narrower rule for just that wording instead: a rule that catches one exact phrase is fine.
4. Add each good pattern: abs-add ID 'REGEX' 'note' (a short lowercase id with underscores starting abs_ or self_, and a note of 30+ characters saying what the sentences wrongly say or reflect on).
5. When your 30 sentences are all covered (re-run abs-misses --offset ${off} --n 30: your group should be gone or smaller), take the next slice (offset ${off + 30}) and repeat, for at most 4 slices. Report only counts: rules added and misses covered.`
async function lane(i) {
  for (let n = 1; n <= MAXR; n += 1) {
    const off = ((i * 53 + n * 211) % 600) * 30 % 12000
    await agent(prompt(`${TAG}${i}-${n}`, off), { label: `absence rules ${TAG}${i}-${n}`, phase: 'Write coverage rules', model: 'haiku' })
  }
}
const jobs = []
for (let i = 1; i <= LANES; i += 1) jobs.push(() => lane(i))
await parallel(jobs)
return { done: true }
