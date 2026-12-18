# Judge rubric, version 1.0.0

One rubric for every judge of a search result about an employer (the owner, 2026-11-18: "a judge yes or no rubric to be shared between all judges").
Every judge pool (agent/workflows/lean_itemjudge.js, lean_judgekeeper.js) reads the same text, printed at the top of its sheet with this version and the text's hash.
A judgement is stored only when it echoes both, and go green step 4 asserts that every stored judgement carries the latest version and hash (python/lean/judge_rubric.py).
Change this text only with a version bump in python/lean/judge_rubric.py (VERSION and LOCKED_HASH): every judgement made under an older version is then stale and is judged again.

A search result is one stored finding (title, source, text). You answer up to three things about it, in order.

## 1. Match: yes or no

YES only when the result is about THIS exact employer, the organisation named on the sheet.
NO when it is about another organisation: one with a similar name, a parent company, a subsidiary, a franchise or branch run as its own business, a client, a partner, the platform or directory it appears on, or any page where you cannot tell which organisation it concerns.
A directory, profile, job board, review-site page or news article still MATCHES when it is about this employer. Matching asks who the result is about, never whether it is good evidence.
When match is NO, stop: give no importance and no critical.

## 2. Importance: 1 to 10 (only when match is yes)

How much a reader of this employer's summaries (its impact, its quality of life for staff, its organisation health) needs this result.
- 9 to 10: a verified, specific, major fact. A measured result at scale, an accreditation, award or certification of national standing, a serious legal, safety or labour finding, a rating from a major review site with many reviews.
- 7 to 8: specific and checkable. A named programme with numbers, a dated award, a clear pay, benefit, leave, layoff or union fact, a stated rating with a review count.
- 5 to 6: ordinary. A programme, service or workplace fact stated plainly with some detail.
- 3 to 4: vague. A mission, vision or description of what it does, marketing, a job ad, a routine record, news with no outcome.
- 1 to 2: noise. Boilerplate, a bare mention, an address, a headcount, a number with no meaning.

## 3. Critical: yes or no (only when match is yes)

YES when a summary of this employer would be incomplete or misleading without this fact: a major accomplishment a reader would expect to see, a serious finding about how it treats its staff or the public, a rating the summary must state.
NO otherwise. Importance 8 or more is usually critical, but decide on the fact: a repeat of a stronger result, a minor detail or an old figure is not critical. Few results of one employer are critical.
When unsure, answer NO.

## How to answer

One JSON line for every result on the sheet:
- not about the employer: {"key": "...", "n": 12, "match": false, "rubric": "<version>", "rhash": "<hash>"}
- about the employer: {"key": "...", "n": 12, "match": true, "importance": 7, "critical": false, "rubric": "<version>", "rhash": "<hash>"}
Copy the version and hash printed at the top of the sheet into every line. Decide each result from its own text only.
