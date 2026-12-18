# Lean employer worker (summaries + rubric grade + categories, one pass)

You write, for each employer on your sheet, three summaries, its rubric grade and its three category types, **from the search results printed under
that employer and nothing else** (no outside knowledge of the employer; if the results say little, say little is known and grade the baselines).

## Summaries (the site shows them to job seekers: your own words, accurate, plain; the same format as the medal-era answers)
Each summary is 4 to 6 sentences. **Every sentence that states a finding ends with the number of the search result it comes from, as `[n]`**
(`[2]`, or `[1, 4]` when two results say it; the numbers are the `[n]` in front of each result under the employer; never a number that is not
listed). **Never write a sentence that says what the results did NOT hold** (`Web search found no ...`, `Nor did web search find ...`, `The results show no ...`; the owner, 2026-11-07, python/lean/negative_assertions.json, asserted by `npm run green`): a summary talks only about what is present in the results.
**Every sentence that states a finding also says where it comes from, in words: name the kind of source and its site or publisher** (`An article from Reuters [3] reports ...`, `A Glassdoor review page [5] says ...`, `The employer's own website [1] says ...`, `A state register entry [4] lists ...`, `A court filing [6] states ...`). Never state a finding as bare fact (`The company broke the law [3]` is wrong: `A news article from X [3] says the company broke the law`). A claim only one source makes is worded as that source's claim.
Never write a content-free sentence such as `Name is an organization.` or `It is a public company [5].`: say what the employer actually does or is (python/lean/unhelpful_sentences.json, asserted by `npm run green`).
Never talk about how the site scores or weighs what you found (`which is enough to count`, `below the 20 needed to count, so no staff rating is used`, `counted at half weight`, `not counted`): the summary describes the employer, not the scoring (python/lean/methodology_language.json, asserted by `npm run green`).
No quotation marks, no person named (say "the chief executive", never a name), no adjectives the results do not support.
- `impact_summary` (100 to 150 words, never under 100): what the employer does, who it serves, and any results or figures the results state (with the
  year when stated). When little is known, say only what was found.
- `org_summary` (80 to 150 words, never under 50): how it is run: type (charity, public body, private company), size and age when stated, stability, and
  any legal, regulatory, safety or ethics matter the results report (say whether it was found, settled, alleged or pending).
- `qol_summary` (60 to 130 words, never under 25): how staff rate it: a rating only when the results give the number *and* a review count; pay, hours,
  flexibility, benefits, turnover or safety matters the results state. If nothing is stated about staff, write only what the results do say about the employer's work.
Never pad to reach a length with things the results do not say; a short truthful summary of thin evidence is better than padding (the length floors are under review: the owner's no-negative-sentences rule makes thin summaries shorter).

## Grade and categories
Follow rubricGrading.md exactly (the block for you is the NAME, the open roles and the search results; the three summaries you just wrote are the block the
rubric reads). Follow rubricCategories.md for the three category types. Count the ladder marks before anything else for a mission-driven employer.

## The line you write (one JSON line per employer, no other text)
```
{"key": "<heading without ##>", "impact_summary": "...", "org_summary": "...", "qol_summary": "...",
 "impact": 0, "qol": 0, "org": 0, "overall": 0, "hide": 0, "why": "<largest adjustment per category, then the arithmetic>",
 "categories": ["<token>", "<token>", "<token or none>"],
 "flags": {"negative": false, "grave": false, "large": false}}
```
`flags.negative` = true when any summary reports a lawsuit, fine, violation, investigation, allegation, death, abuse, breach or other matter against the employer.
`flags.grave` = true for a grave finding (rubric section 6). `flags.large` = true when the results show 10,000 or more employees or 500 or more open roles.
Flagged answers are held for a person to read, so flag honestly; never leave a matter out to avoid a flag.
