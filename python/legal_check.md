# The legal double check: brief for the checker

The owner, 2026-10-25: a "legal / double check" date beside every employer, to make sure the medals and summaries are
accurate to the evidence and that anything negative we say about the employer is attributed to its source and not stated
by us. **This is not a re-score.** You change no answer unless you find an error, and then you fix it first and sign after.
The release server will not launch, and a running one stops, while any employer's check is dated before its evidence
score (design: `server/src/searching/scorecard/LegalChecks.ts`, `guardrails.md` section 10). Model: **sonnet** (a judgement;
haiku only for the code pre-screen, never opus).

## Per employer

1. `python3 python/legal_check.py next` (or take the key you are assigned), then `show KEY`. It prints the four summaries
   sentence by sentence, every medal or level other than "none found" with the item it cites, the cited items' excerpts
   and passages, the code pre-screen, and a DIGEST.
2. **Accuracy.** Read every summary sentence against the item it cites: the figure, the date, the name, the outcome, and
   that the item is about this employer and not a namesake. Read every medal and level against its cited item (the level
   must follow the item; a number-set level must agree with its figure). A sentence or medal the item does not support is
   an error.
3. **Attribution.** Every negative statement (a lawsuit, fine, citation, death, injury, harassment, layoff, breach,
   recall, scandal, unsafe or poor-pay finding, bad review theme) must say whose claim it is in the sentence itself ("a
   2024 OSHA citation found...", "a lawsuit alleges...", "reviewers say...", "the inspector general reported...") and
   carry its `[n]`. A flat sentence in our own voice ("Harm to the people it serves is systemic", "it mistreats staff") is
   our claim: reword it as the source's. "Web search found no..." lines are not negatives. Deaths and abuse stay stated
   (howToGradeEvidenceBased.md 0.6, "Grave findings must be stated"), but as the source's finding or allegation.
   People are never named (people-redaction rules).
4. **Count and grade.** `--negatives N` is the number of distinct negative matters stated in the summaries (one matter
   told in two sentences, or in both the audit and red-flag summaries, counts once). `--worst` is the gravest of them on
   the ladder `none < minor < moderate < serious < severe < grave`: the first four and `severe` are `legal_severity`'s
   levels (scorecard.json); `grave` is the grave table's (deaths, abuse, forced or child labour, endangering the public,
   a scam, misconduct naming a leader). Edge cases follow `scoringGuide.md` (grep by the kind of case, not the employer).
   The tool refuses a `worst` below what the answers already say (`legal_severity`, `allegation_gravity`).
5. **If anything is wrong, do not sign.** Fix it through the existing tools (`hand_score.py fix` / `update`; a reviewer's
   `reask` / re-record; a held answer follows CLAUDE.md's review rule: read it, then `release`). Then `show` again (the
   digest changes) and sign.
6. `python3 python/legal_check.py sign KEY --digest D --negatives N --worst LEVEL --model haiku --checker NAME --note "what you checked"`.
   The note says what you read (items, claims). `--prescreen-cleared "..."` is required while the pre-screen still flags a
   negative sentence as uncited or unattributed: say why each is fine (the code is crude: "poor", "concerns", "closed"
   also match benign sentences).

## What a signature means

The ledger (`python/experiments/legal_checks/ledger.jsonl`, append-only, tracked) records key, the answer's batch item and
`savedAtMs`, the check's date, checker, model, count, worst, digest and note. `sign` exports the latest row per employer to
`server/data/legal_checks.json`; the server stamps it into `legal_check_at`, `negatives_attributed`,
`worst_negative_severity` and compares `legal_check_at` with the scorecard's `savedAtMs`. A new answer (new `savedAtMs`)
makes the check stale; so does a hand fix to the same answer (`status` and `show` compare the digest; the server compares
dates only, so re-sign after any fix). `python3 python/legal_check.py status [--estimate]` counts them.
