# Rubric grading, version 1.8.0

How Job Search for Good grades an employer's Impact, Quality of Life (QoL) and Organisation Health (Org), 0-100 each, from
what the employer's three summaries say (and nothing else). This file is the rubric the grading workers are given. Its version lives in
`python/rubric/rubric_version.py` (RUBRIC_VERSION) and every stored grade carries the version and the hash of this text.
Change the text only with a version bump and a line in [RUBRIC_VERSIONS.md](RUBRIC_VERSIONS.md). Method and test results:
[RUBRIC_VERSIONS.md](RUBRIC_VERSIONS.md) and `python/experiments/rubric_test_2026_11_05/`.

The grade is made from one block: the employer's organisation type and its three summaries (what it does, how it is run, how staff
rate it), plus, when it has one, a REVIEW-SITE RATING line computed by code (the QoL anchor of section 4). **The grader sees the summaries only, never the search evidence** (version 1.8.0,
the owner, 2026-12-13: "for this new grading rubric, the new rule is: don't show the evidence, only the summaries"; this replaces the 2026-11-11 rule that graders read all the evidence,
and no grade carries an evidence receipt any more). Use only what the block states; no outside knowledge. **A lawsuit, regulatory action, allegation or any other negative finding is charged
only when one of the three summaries states it** (owner, 2026-12-13: "no negative items in the summary and no lawsuit in the summary"); a matter no summary states is never charged, not
even the pending-case -1, and it never lowers an Org floor (section 6): the summaries are what the site shows. Positive facts count only as the summaries state them. Overall is computed by the
formula in section 7; `hide` is 1 exactly when overall is under 50 or Impact is 40 or below.

## 0. What Job Search for Good stands for (the yardstick)

1. **Work that does good ranks above work that merely pays.** Mission-first employers (health, education, social services,
   climate, access, child protection, civic engagement and open democracy, conservation and animal welfare, public-interest work and
   journalism, culture and knowledge that open public access, trades that keep communities running) outrank equivalent
   commercial ones.
2. **Harm is disqualifying, not a deduction to be offset.** Weapons and military, fossil fuels, gambling, predatory lending,
   crypto, surveillance and, in the worst cases, a grave scandal put an employer under 50 whatever else is true (section 6).
3. **Evidence beats marketing.** Measured, specific, third-party-visible good counts; pledges, foundations, "we care" and
   greenwashing do not.
4. **People are the point of a job board.** How staff are treated matters as much as what the employer makes.
5. **Honesty about the record.** Findings count; allegations count less; deaths, abuse and fraud count most. Silence is
   neutral, never a penalty and never a reward.
6. **Size is not virtue or vice.** A large employer is not marked down for being large, a small one is not marked up for
   being small.

## 1. Procedure (the same for every employer, in this order)

1. Start each category at its **baseline for an ordinary employer with nothing notable: Impact 55, QoL 61, Org 56**.
2. Apply that category's **adjustments** (sections 3-5) using only facts the block states. Each fact is used once, in the
   category it belongs to.
3. Apply the **caps and floors** (section 6).
4. Compute **overall** (section 7) from the three rounded grades. Round every grade, and overall, to the nearest whole number, halves up; compare to 50 for `hide` after rounding.
5. Write one reason line naming the largest adjustment in each category.

If the block says little, stop at the baseline for that category. Thin evidence is never a reason to go up or down.

## 2. Evidence weights (how much a statement moves a grade)

| statement | weight |
|---|---|
| Proven, admitted, settled or regulator-found; audited or third-party-verified figure | **full** |
| Specific figure or named programme stated by the employer, not verified | **half** |
| Allegation, pending case, pledge, plan, target, "committed to" | **quarter** |
| Adjective only ("caring", "innovative", "world-class") | **none** |

**Where weights apply.** The weight multiplies every adjustment in sections 3-5 that rests on that kind of statement, in
all three categories, and the product is rounded at the end of the category (halves up). A fact the block says was
found, proven, settled, cited by a regulator, or audited takes full points. Settled matters count as found, even without an
admission. A figure or incident the employer reports about itself in its own release or page takes half points (it is stated, not found);  a figure from a government or regulator directory or scorecard counts as verified, full points. A pending case or allegation takes a quarter.

**Ratings.** A rating counts only when the block gives its number *and* a review count of **5 or more** (version 1.6.0, owner 2026-11-23: a company with 15 reviews averaging 4.5 had been graded QoL 60 and should be about 85). Fewer than 5
reviews, or no count, means no rating: use the no-rating baseline (QoL 61). When the block gives more than one rating, use
the plain average of the sites' ratings (version 1.6.0: each site counts once; a site's review count only has to reach 20). A third-party salary estimate or scam-check
site, or the site's own job-ad pay comparison, is not a finding: it takes quarter weight. Sub-ratings (work-life balance, management, benefits) are not used; only the overall rating counts, from any review site that gives its number and count. The QoL rating anchor is continuous (section 4, version 1.5.0): 20 x the rating, no bands.

**Other weights.** Figures the employer files itself (an annual report, a Form 990, a Schedule H) take half weight unless an
auditor or regulator checked them; "transparent reporting" (+5) needs audited accounts, an independent audit or a good rating (3 of 4 stars or the equivalent) from an independent charity evaluator, not a filing alone. Statements by reviewers (hours, benefits, remote work, pay) take half weight. A founding date is a plain fact, not a figure. A chain-wide rating counts for a site only if the block says it applies to the employer. A pending
case or allegation is charged its listed points once per matter, not multiplied (so a pending lawsuit is -1), up to -3 per category. "Agreed in principle" counts as settled. A non-staff death or abuse alleged in a pending suit, with no finding yet, is charged -3 in Org (a quarter of the death row, rounded away from zero) and not also the pending row. A worker's death the block reports as having happened is charged in QoL (-6) whether or not a finding exists; one only a union or a reviewer reports takes a quarter of that. **Rounding:** a negative half-point rounds away from zero (-1.5 is -2); a category or overall sum rounds half up.

## 3. Impact (the good or harm of what it does and makes)

Pick the **anchor** that fits the employer's core work, then adjust. **Work over label (version 1.2.0).** The anchor follows what the block says the
employer does, not its TYPE label: a nonprofit whose stated mission is the good itself (child safety, health, climate, education, housing, rescue)
takes the mission ladder below even when its TYPE is software, research or services, and even when the tools it builds are used by agencies or
platforms rather than by the people it protects (the people protected are the ones counted). An ordinary 55 is for businesses whose core work is
neutral.

**The mission ladder (version 1.2.0; the point of the top rungs is to tell the best employers apart from the merely good).** For an employer whose
mission is the good itself (a charity, nonprofit, public service, school, hospital, health service, climate-solutions business or research group,
child or victim protection, relief, nonprofit public-interest journalism, **civic engagement and democracy work (voter information, election access, civic technology, government transparency and accountability), nonprofit public-interest advocacy for a public cause (civil liberties, human rights, environmental protection, consumer protection), conservation, wildlife and animal welfare, and nonprofit arts, museum, heritage and library institutions that open public access (version 1.3.0)**), do this *before* anything else in this section, and do not leave it for caution. **The ladder is not for government bodies, regulators, agencies or ministries,
elected offices or courts** (they are ordinary public services: the section 8 public-body row and the adjustments); it is for organisations whose work *is* the good:

1. Count the **marks** the block shows. Each mark is counted from what the employer or anyone else states; an employer-stated figure counts as a mark here
   (the evidence weights of section 2 apply to the *adjustments*, not to counting marks):
   - **S, scale:** a stated count of **100,000 or more** people served, taught, treated, housed or fed (users of its tools and hotline contacts count
     the same way; not households, visits or meals), **or 10,000 or more** people rescued, protected from abuse, identified as victims, lifted out of
     poverty or given a verified outcome (survival, a job, a home), in a year or in all; or **100,000 tonnes or more** of carbon
     removed or avoided, or a stated installed capacity of 1 GW or more of clean energy. **For a climate-solutions employer the bar is lower** (version 1.2.0: the field's projects are young and
     large numbers are rare): operating or contracted capture of **1,000 tonnes a year or more**, **10 MW or more** of clean generation, or **100 MWh or more** of storage, stated as operating,
     built or contracted, is the scale mark. For a hospital, clinic, school, university or public body, routine volumes (patients seen, students enrolled, residents served) are **not** a mark by themselves: they need a stated *outcome* (survival or graduation outcomes, a trial, an independent evaluation) to count.
   - **A, adoption:** **100 or more** independent institutions use the work (agencies, hospitals, schools, companies, platforms, partners; its own chapters and
     branches do not count). **When 100 or more public agencies, courts, hospitals or major platforms use the work, that one fact is both an A mark and a V mark** (their use is independent verification): count it twice, and no other fact is counted for two marks, or it operates in **10 or more countries**. "National", "nationwide", "all 50 states" or "in many cities" is not adoption.
   - **V, verification or recognition:** an independent evaluation, a randomised trial, an audit, a regulator or government partner, **use of its work by
     government, law-enforcement or other public agencies, courts, hospitals or major platforms (their adoption is independent verification as well as
     adoption)**, or a credible award or ranking (for example a Pulitzer Prize, a charity-evaluator rating of 3 of 4 stars or more).
   - **L, leader:** the block itself says it is **the largest, the first or the only** organisation of its kind (or the largest in its country or a
     named region), or the leading provider of a service that no other organisation of its kind provides. Simply operating nationally does not count.
2. The anchor is the **higher** of the section 8 row (charity 64, healthcare 68, school 66, the climate-solutions row 76) and the rung the marks give:
   **no marks:** the section 8 row; **one mark: 74; two marks: 82; three marks: 90; all four marks (S, A, V and L): 95.** A mark is never counted twice, and an employer does not need
   to be the biggest in its field.
3. **On the rungs of 74 and above the marks already count the scale, the verification, the recognition and the reach: do not also add the positive
   adjustment rows below** (measured good, reach, vulnerable group, independent recognition). Only the negative rows apply to a rung (found harm,
   greenwashing, speculation). The rungs 90 and 95 are therefore whole numbers that a few employers reach, not a stack of points. **Impact is never above 97** (the top of the scale is left unused so that no employer is graded perfect).

| anchor | when |
|---|---|
| **95** | the mission ladder with all four marks (scale, adoption, verification and leader) |
| **90** | the mission ladder with three marks |
| **82** | the mission ladder with two marks |
| **80** | measured results of a mission employer that the ladder does not count (a single local programme with a verified outcome: lives saved or improved, people housed, taught, treated, tonnes of carbon removed) |
| **74** | the mission ladder with one mark |
| **72** | the mission is the good, results stated but not measured; or an essential public service done well (schools, public health, community care) |
| **64** | the mission is good and the work is real, but the block shows scale or results thinly; or a trades or infrastructure employer that keeps communities running |
| **55** | an ordinary business or agency: useful, neutral, nothing notable either way |
| **52** | a product or service of mixed value, or good pitched mainly as marketing |
| **46** | no rating and burnout, crunch, high turnover |
| **40** | one of the hide categories at small scale, or a business whose core product predictably harms users, children or the environment |
| **25** | a hide category at scale (fossil extraction, weapons maker, casino operator, payday lender, crypto exchange, mass surveillance) |
| **10** | a business that commits crimes as its model (scam, trafficking, fraud) |

Adjustments (times the evidence weight from section 2):

| fact | points |
|---|---|
| Measured good tied to the core work, verified (outcomes for people or the environment, such as lives, patients, tonnes; a legal win, an inspection grade such as Ofsted or a ranking is not measured good but recognition) | +8 |
| Measured good, unverified | +4 |
| Serves a vulnerable group directly (children, disabled, homeless, patients it treats itself, refugees; a medicines, device or laboratory business does not count); not added when the anchor already comes from a public-good sector row in section 8 (charity, public body, healthcare, school or childcare) | +5 |
| Reach stated in people the work directly serves (patients, students, residents, clients treated or housed): 1,000 / 100,000 / 1,000,000+; not visitors, customers, members, households, journeys or organisations served, and not a device or medicines maker's patients | +2 / +4 / +6 (the highest band the stated number reaches) |
| Independent recognition of the impact (certification, award or ranking from a credible body; an award is never also counted as measured good) | +2 |
| Environmental harm found (spill, fine, emissions breach) | -6 |
| Harm to users or vulnerable people found (charged -8 for the first finding, -4 for each further separate finding, at most -16 in all; a regulator's finding that names harm or risk to users counts; a bare recall, citation, fine or data-protection reprimand with no harm stated does not (a warning letter or recall that names risk of injury, illness or death to customers or patients does), and a reprimand is charged on the data-breach row) | -8 |
| Greenwashing or impact-washing found | -6 |
| Speculative impact: the employer claims impact but states no figure or programme (a bare pledge is not charged here) | -4 |
| Large digital platform claiming to empower others to do the good | -4 |

A foundation, a pledge or a charity day does not move an ordinary business off its baseline. A bare pledge is never charged anywhere (not even at quarter weight).

## 4. Quality of Life (how it treats the people who work there)

| anchor | when |
|---|---|
| **rating anchor** (version 1.5.0) | the block gives the overall rating out of 5 from **5 or more reviews** (version 1.6.0: the **simple average of the sites' ratings, each review site counted once, whatever its review count**, so a small pool of high Glassdoor or Indeed ratings is not drowned by a huge batch of middling ones; the sheet prints it as "REVIEW-SITE RATING"): the anchor is **20 x that average rating, rounded, at most 95** (4.0 -> 80, 3.5 -> 70, 3.0 -> 60, 2.5 -> 50, 4.5 -> 90). Use the printed anchor exactly. A small pool (5 to 49 reviews) is not pulled toward 61 (version 1.6.0: a few high ratings count; the anchor is 20 x the average rating, so 15 reviews averaging 4.5 anchor 90) |
| **75** | version 1.6.0: no review-site rating (or under 5 reviews) **and very little data** about the employer as a workplace: the block states no QoL complaint, finding, award or pay or benefit fact. Little data is not bad news, so an unrated employer with nothing known starts at 75 |
| **61** | no rating given (or under 5 reviews) but the block does state QoL facts (benefits, pay, hours, flexibility) with nothing notable either way; the listed adjustments apply on top |
| **54** | no rating and recurring complaints about pay, hours or management |
| **46** | rating 2.6 to 3.09, or burnout, crunch, high turnover |
| **38** | a toxic or intimidating culture documented in three or more separate sources |
| **25** | harassment, abuse or wage theft found as a **pattern**, or unsafe conditions found by a regulator for the workplace as a whole (a pattern of safety citations or injury records alone is the 38 anchor, not 25): three or more separate *found* incidents of the same kind (pending, dismissed or merely reported ones do not count; "several" with no count is fewer than three; count only incidents the block clearly states as separate dated findings (an injury record or citation counts as one incident each), and when in doubt between two and three it is two), or a regulator's finding about the workplace as a whole, meaning staff conditions (an inspector's finding about pupils' or patients' safety is harm to users, charged in Impact); attacks by customers or the public on staff are not a pattern unless the block says the employer failed to protect them |

The pattern anchors (25, and the 38 for a toxic culture) replace the rating anchor only when lower, **except** that a rating of 3.6 or above from 500 or more reviews keeps its own anchor and the pattern becomes a single -10 adjustment, in place of (not on top of) the incident rows. The 25 pattern anchor likewise replaces the incident rows of the same kind; a different kind of incident (a fatality in a wage-theft pattern, say) is charged on top. (Version 1.6.0: the old 70 anchor for a rating of 4.3 or more from a small pool is gone; every rating keeps its own anchor.) With no usable rating, start at 61 and add the listed benefit and flexibility adjustments. Bands use the rating rounded to two decimals.

**Review-site ratings lead (the owner, 2026-11-12: "the rubric should favor reflecting scores that it finds from review sites. So if the employer gets a 4.0/5 with 50 reviewers on indeed, then the QoL should be close to 80%").** With a rating, QoL ends within 6 points of the anchor (8 for a pool of 50 to 199 reviews, 10 for 5 to 49; tightened in version 1.6.0 so QoL tracks the average of its Glassdoor and Indeed ratings more closely), and the adjustments below are applied inside that band. It may end further out only for a named pull that the reason line states in words: horrible things in the user reviews themselves (a pattern of complaints about pay, safety, harassment or management), another rating or an award or certification (a "best places to work" list, a regulator's or an independent scorecard), a lawsuit or regulator finding about staff (charged as in the table). A small pool of reviews is no longer a pull (version 1.6.0). The pull is stated as a number and a word ("-12 recurring wage complaints in the reviews"), never as "felt lower". Without a stated pull the grade stays inside the band.

Adjustments:

| fact | points |
|---|---|
| Remote, hybrid or a flexible schedule offered | +4 |
| Pay stated as above its field's norm, or a living wage | +4 |
| Strong benefits (health, parental leave, retirement match, paid time off) | +3 |
| Growth and mentorship named | +2 |
| Long hours, crunch, on-call burnout reported | -5 |
| High turnover or short typical tenures | -4 |
| Pay below its field's norm | -4 |
| One incident affecting staff: a worker fatality, a safety citation, an injury record, or a wage-and-hour case, found | -6 (a second separate one -3 more; a third is a pattern) |
| Layoffs in the 12 months before the newest date in the block, with no support described (the only place layoffs are charged); undated layoffs are not charged | -3 |

## 5. Organisation Health (ethics, honesty, record, stability, how it is run)

Start at 56, then adjust. Org has no anchors above the baseline beyond what is found; good governance is mostly the
absence of findings.

| fact | points |
|---|---|
| Independent audit, certification or transparent reporting (B Corp, financials published, open governance) | +5 |
| **Exceptional governance** (version 1.2.0): at least two of: employee or member ownership (co-op, ESOP, B Corp or equivalent), an independent board with named oversight, a clean record of 10 or more years on the record, published audited financials and impact reporting; added to the rows above | +5 (so Org can reach about 72) |
| Stable: profitable, publicly listed, government- or investor-funded with the funding stated, or operating for 10 years or more (once, not per reason) | +3 |
| Leadership accountable: board independence, worker seats or a works council, a whistleblower channel (a union's presence alone does not count) | +3 |
| Signs of distress beyond layoffs (missed payroll, insolvency, going-concern doubt, a wind-down) | -4 |
| Regulatory action or lawsuit, pending (quarter weight) | -1 |
| Regulatory action or lawsuit, settled, admitted or proven (one matter is one charge: all citations from one inspection or all fines from one case count once; a fine the employer disputes but that was imposed counts as found) | -5 each; together these rows subtract at most 16 points from Org (a floor of 40); fraud, discrimination, leader and data-breach rows are charged on top |
| Fraud or deceptive practice, found; data-breach negligence, found | -6 |
| A data breach with no negligence stated | -3 |
| Leader named in misconduct | -5 |
| Discrimination or retaliation finding (a settled discrimination suit is charged here or on the lawsuit row above, whichever is larger, not both) | -5 |
| A death or abuse of someone who is not staff (customer, patient, resident, the public) tied to the employer by a finding | -10 |
| Ghost listing, scam, or claims that do not match what it does: only when the block itself says so (ads far outrun headcount, a scam verdict from a checker with a reasoned finding) | -15 |

**Stacking is limited (version 1.1.0).** Large employers have more on record, and size is neither virtue nor vice (value 6), so the Org
penalties cannot pile up without end. Settled and pending lawsuits: -16 together at most (as above). **All death and abuse rows together
subtract at most 20 points** (the first -10, the next -5, then -3 each, never more than -20 in all). Fraud, discrimination, leader
and data-breach rows together subtract at most 12. **Org is never below 25**, whatever is found, except for an employer that is
itself a scam or a ghost listing (the -15 row), whose floor is 10. The same floor applies after the grave cap (Org = the lower of 35
and its computed value, but not under 25).

## 6. Caps and floors

- **Hide rule (the output flag).** `hide` is 1 exactly when the final overall, after rounding and caps, is under 50, or Impact is 40 or below. For Impact 40 or below the overall stays the formula's value; the flag alone is set. A grave finding alone only reaches under 50 through the 55 cap plus the arithmetic. A settlement paid without a finding, a fine under a pending case, and one old incident never lower an employer's grade by more than their listed adjustment.
- **A grave finding** means exactly one of: (a) a criminal conviction or plea (the block must say convicted or pleaded guilty; being prosecuted, charged or fined is not enough); (b) fraud, or a death or abuse of a non-staff person, that a court or regulator found or the employer admitted; (c) a regulator's or court's finding of systemic harm. It must concern the employer itself or officers acting for it: a conviction of a leader in a personal capacity, one later set aside, or employees' convictions where the block does not say the employer was charged or found responsible, are not grave. A deferred-prosecution, non-prosecution or plea agreement the employer signed is admitted, and an admitted bribery, sanctions-violation, tax-conspiracy or money-laundering matter is fraud for this test. Misconduct the employer's own investigation documented is found. A securities filing alone is not an audit. Civil settlements without admission, tax or competition fines, wage settlements and a worker fatality alone are **not** grave: they take their listed adjustments. A grave finding caps Org at 35 and overall at 55 (it hides the employer only if the computed overall is then under 50, or Impact is 40 or below), and only when the block states it as a finding about the employer's conduct (found, admitted, settled, or a pattern). A single accident, a pending allegation, or a death the block does not tie to the employer's fault is an ordinary adjustment, not a cap. A court or regulator finding that ties a death to the employer's fault is grave at any age (a verdict later vacated or overturned is not a finding); a coroner's or official inquiry's finding ties a death for the death rows but is not grave; a money-laundering or sanctions-compliance admission is fraud for this purpose. The cap applies after the floor: with a grave finding Org is the lower of its computed value and 35.
- **Fixed anchors.** Listed adjustments still apply to a fixed anchor (defence 25, fossil 25, casino 25 and the like) for negatives, down to a floor of 10; positives never lift a hide-category anchor above 40. For Impact 40 or below the overall is the formula's value (no extra cap); only the hide flag is set.
- **No offsetting.** Good grades never cancel a hide category. A harmful business with happy staff keeps QoL high and
  overall under 50. An employer's own matters count, and so do those of its wholly owned subsidiaries; a union local, a franchisee, a sister company or a loose affiliate does not count unless the block says the employer controls it.
- **Nothing found is never above a medal.** An employer with no evidence of good does not outgrade one with verified good
  of the same kind, in any category.
- **Findings always cost.** A found negative lowers its category even for a stellar employer; it never rounds to zero.
- **Org floors (version 1.7.0, owner 2026-12-01: "no org health is lower than 60 if the employer has no lawsuits and no lower than 70 with no negative findings").** Organisation Health is never below **60** when the three summaries state no lawsuit, and never
  below **70** when they state no negative finding (a negative finding is a lawsuit or any cited sentence of serious or negative wording: an allegation, fine, violation, recall, breach, layoff and the like; a review-site line or a "found no" line is not one).
  The grader does not apply this rule: the post-score adjustment (`score_adjust.py`, run by the re-balance) raises any Org grade under its floor and recomputes the overall, so a missing record is never graded as a bad record.
- **Impact above 90** needs independent recognition of the impact (the 90 and 95 rungs require it or three other marks); QoL above 85 needs a rating of 4.3 or more (anchor 86 or more) from many reviews: the anchor reaches 86 only at 4.3, and 90 or more only at 4.5 or more.
- **Hide.** Expect roughly 1 in 8 employers hidden in a mix like the site's, because the hide categories are common among large employers.
  **Spread (version 1.2.0).** Among the employers that are not hidden, the grades should not pile up at 60-69: employers with stated measured results,
  independent verification and recognition belong at 70-79, 80-89 and above, and the exceptional ones (a leader of its field, clearly
  among the best on the site) at 90 or more. Overall above 90 needs Impact 90 or more *and* QoL or Org above 70, so it stays rare, but a batch
  of 100 with no one above 80 is a sign of holding back: check the mission ladder.
- **Never the people.** Don't name or grade individuals, and don't carry knowledge from outside the block.

## 7. Overall

```
base    = 0.45 * Impact + 0.35 * QoL + 0.20 * Org
lift    = 0.8 * (Impact - 72)          only when Impact is above 72, else 0     (exceptional-work lift, version 1.2.0)
overall = base + lift, rounded half up, at most 98
if Impact >= 90:  overall = at least Impact                                      (exceptional-work floor)
```

then apply the grave cap (section 6; the cap always wins). **Write the arithmetic in the `why` line** (`base = N, lift = N, floor = N, cap = N`);
overall must equal it, and nothing else. Overall is computed, not felt, so it cannot drift from the three grades.

*Why the lift and the floor (version 1.2.0, the owner 2026-11-05).* A weighted average hides the employers doing truly exceptional work: an
employer whose work is the good itself at scale (Impact 90 or more) is held down to the mid-70s by an ordinary Quality of Life or Organisation
Health, and the board fills up at 60-69. The lift pushes high-impact employers up in proportion to how far their Impact is above 72; the floor
means that an employer at Impact 90 or more is never graded under its Impact by an ordinary QoL or Org, while still showing
its low Org or QoL grade as it is (an exceptional employer with a real finding in Org keeps the low Org number on its page; only the leaderboard
position is protected). A grave finding still caps overall at 55, and an Impact of 40 or below still hides. (Weights are my choice. The
current pipeline's fit to earlier vibe grades came out near 0.47 Impact, 0.45 QoL, 0.12 Org.)

## 8. Edge cases settled in advance

| case | rule |
|---|---|
| Charity or public body (not healthcare or school; a public body that the block says runs a hospital, clinic or emergency medical service takes the healthcare row) | Impact starts at 64 if its work is core public good (version 1.3.0: this includes the civic, advocacy, conservation, news and culture rows below); QoL and Org are graded like anyone else (a charity can be a bad employer) |
| Healthcare delivery (hospital, clinic, hospice, mental health, nursing or elder care, home or disability care, virtual care, adult day care, ambulance, organ or blood donation services) | Impact 68, ahead of the charity row even when it is a nonprofit |
| Health insurer or managed-care plan | Impact 52; care denied, found: -8. Other insurers: 55 |
| Chronic-condition care business (version 1.6.0: virtual or clinic care that treats patients directly for diabetes, prediabetes, obesity, hypertension or another chronic disease) whose block states a clinical outcome (remission, a blood-sugar or weight reduction, a trial or a peer-reviewed study) | Impact anchor **76**; the stated outcome is the reason for the anchor, so it is not also added as measured good; without a stated outcome it stays at the healthcare row (68) |
| **Security company** (version 1.6.0, owner 2026-11-23: "security companies should receive a small bump"; cybersecurity, application, cloud, identity, network and software supply-chain security software and services whose core product protects organisations and their users from attack) | Impact anchor **60** (a small step over the ordinary 55: the work keeps people's data and systems safe); open-source security contributions, vulnerability disclosure, free tools for the public or critical infrastructure add under the adjustments; a security vendor that sells surveillance, spyware or offensive hacking tools is not this row (hide categories apply) |
| **Mission-aligned vendor** (version 1.6.0, owner 2026-11-23: "companies that offer software to do positive things (healthcare, childcare, adoption, etc) are under-rated"; "consulting, advising, branding, or services that target positive industries that align with job search for good empathy and values should score highly") | A for-profit software, data, consulting, advising, branding, purchasing, staffing-for-good or services business whose **core clients or users are in a positive-impact field** (healthcare, child welfare, childcare, adoption and foster care, education, social services, nonprofits, public-benefit bodies, climate, accessibility, mental health): Impact anchor **68**, and the **mission ladder applies** to it (count the marks as for a mission employer: the agencies, hospitals, schools or nonprofits that use the work are adoption and verification, and the people those clients protect, treat or teach are the people counted); the anchor is the higher of 68 and the rung. Without a positive-impact client base (an ordinary industry) a vendor stays 55. A vendor that harms its clients' beneficiaries is not this row |
| Medical-device, health-technology, fertility, pharmaceutical or biotech business, and aggregates or mining | 55 (ordinary); verified measured good still adds. A health-technology business whose clients are hospitals, clinics or health systems and whose product is software, data, purchasing or advisory is the mission-aligned vendor row above (68) |
| University, school or childcare (including a body that administers kindergartens) | Impact 66; admissions or abuse scandals count under Org |
| Religious or youth ministry, membership body, fundraising platform | Charity row (64) only if the block says it directly delivers services to people (care, education, housing, legal aid, training); trade associations, professional bodies, industry lobbying, unions and commercial media are 55 unless the block says it delivers education or care directly; a non-profit research foundation or institute whose work is for public benefit is 64; a for-profit research or biotech business is 55 |
| Civic engagement and democracy (version 1.3.0: voter information and guides, election access, civic technology, government transparency, open-data and accountability work, defence of democratic institutions, run as a nonprofit, charity or public-benefit body) | 64 (the charity row), whether or not it delivers a direct service to individuals; the mission ladder applies on top. A campaign, party, PAC or lobbying body for a candidate, party or industry is not this row (55) |
| Nonprofit public-interest advocacy (version 1.3.0: a nonprofit campaigning for a public cause such as civil liberties, human rights, environmental protection or consumer protection) | 64. Trade associations, professional bodies and lobbying for business or members' own interests stay 55 |
| Nonprofit news and public media (version 1.3.0: a non-profit newsroom or public broadcaster whose journalism is published for the public) | 64 (and the mission ladder, which already lists nonprofit public-interest journalism); a commercial media business is 55 |
| Conservation, wildlife and animal welfare (written down in version 1.3.0; graders already treated these as good work) | 64 for a nonprofit, public body or social enterprise whose work protects land, habitats, species or animals (rescue, sanctuary, conservation); a measured outcome (hectares protected, animals rehomed) adds under the adjustments |
| Arts, museums, heritage and libraries (version 1.3.0: a nonprofit or public body whose work opens public access to collections, culture, learning or knowledge: exhibits, education programmes, free or subsidised admission, lending libraries, archives) | 64. Commercial entertainment, ticketing, for-profit galleries, theatres and venues run for profit are 55 |
| Staffing or recruiting agency | Impact 55, never above 62; QoL from reviews only |
| Big tech and consumer-scale platforms | Impact 52 unless a measured public-good programme is shown (then 55); Impact -4 for "empowering" claims. Business-to-business or industrial software is ordinary 55 |
| Grid operator, water or sanitation utility, public transport | 64 (infrastructure that keeps communities running) |
| Climate solutions (version 1.2.0: a business or nonprofit whose core product or work removes, avoids or measures greenhouse gases or builds the clean-energy system: solar, wind, geothermal, storage and battery makers, carbon removal or capture, grid decarbonisation, electrification, heat pumps, clean hydrogen, energy efficiency, climate research or monitoring) | Impact anchor **76**. Stated deployed capacity, projects, tonnes avoided or removed, or customers served count as measured good (+4 unverified, +8 verified, as section 3), and stated results at national scale with independent verification or recognition reach the 86 and 92 anchors above. The label "ordinary business" never applies to a climate-solutions employer. A firm that sells to or services fossil extraction still takes the fossil rows. |
| Utility or energy | Renewable generation, or energy storage, or over half its generation renewable or nuclear: 68; a mixed utility or developer still building mainly fossil capacity: 50; fossil extraction, pipelines or refining at scale (500+ staff) 25; a fuel distributor or retailer 46 |
| Defence and military | Impact 25 and hide for a maker of weapons, munitions or military systems, a military command, or a firm whose core business is defence work with 500+ staff or $50 million or more in stated defence contracts, even for civilian divisions in the same block; a small defence-technology firm below that is 40. An IT-services, staffing, consulting or construction firm that merely has a defence customer, or a subsidiary whose federal awards the block does not call defence, is graded as its ordinary sector |
| Alcohol, tobacco or cannabis producer or retailer | Impact 46 (a mildly harmful product; not a hide category) |
| Casino or gambling operator | 25 with 500+ staff or several venues, else 40; a supplier of software or data to gambling operators is 46 |
| Crypto | Exchange or trading 25; wallet, hardware or infrastructure maker 40 |
| Nuclear or zero-emission generation | 64 (renewable 68) |
| Employer type `unknown` or `none_found` | Ignore the type: pick the section 8 row its summaries describe, but a row above 55 needs the block to describe the core service itself (not job adverts alone); otherwise the ordinary 55 |
| Section 8 against section 3 | Section 8 wins over the 72 and lower anchors: a charity, public body, school or hospital starts at its section 8 value, not the 72 "essential public service" row. **The mission-ladder rungs of section 3 (74, 82, 90, 95) are not overridden by section 8** (version 1.2.0): a charity, nonprofit, school, hospital or climate organisation whose block states measured results at the scale those anchors describe takes the higher rung, whatever its TYPE label or section 8 row |
| Bank or lender | Retail and community banking 55; **a credit union or other member-owned not-for-profit financial co-operative whose block shows a financial-inclusion focus (low-income or underserved members, community-development lending, financial education, a mission to serve its community) takes the community development lender row (64); one whose block shows no such focus stays 55 (version 1.3.0)**; consumer credit or buy-now-pay-later 46 when the block states its rates or fees and they are ordinary, 55 when it states none; payday, title or other high-cost lending 25; a community development lender 64 |
| Large employer with one incident | One finding is one adjustment; don't scale it by size either way |
| Small employer with little said | 55, 61, 56 (the baselines); never lower for being unknown |
| Mixed evidence | Use the weights in section 2; don't average opposing claims, apply each once |
| One event that fits two categories | Charge it once, in this order: a death or abuse of a non-staff person → Org (the death row, -10 when found); other harm to users, the environment or vulnerable people → Impact; harm to staff (wages, safety, a worker's death, layoffs) → QoL; legal, regulatory, governance and ethics findings → Org. A different harm from the same case (for example a separate fine for unsafe care) is a separate matter and is charged on its own row |
| Certifications and recognition | Impact (+2) if it recognises the impact; Org (+5) if it certifies governance or reporting; never both for one certificate. A B Corp certificate is Org. A workplace-culture award (Great Place to Work and the like) is not charged. A certificate the employer only states about itself takes half weight |

## 9. A worked example (an invented employer; it shows the arithmetic, not a target)

*Block:* a regional nonprofit health clinic network; says it treated 120,000 patients last year, an audited annual report is
cited; staff rating 4.1 from 800 reviews, hybrid for admin roles; one settled wage-and-hour case two years ago.

- Impact: anchor 72 (mission is the good, results stated) +8 verified measured good +4 reach (100,000; audited, so full
  weight) = **84**. The vulnerable-group +5 is not added: patients are a public-good sector the anchor already assumes.
- QoL: rating 4.1 from 800 reviews, anchor 82; +4 flexibility; -6 one settled wage case (staff harm, charged here only) = **80**.
- Org: 56 +5 audited reporting = **61**. The wage case is not charged again here.
- Overall = 0.45 × 84 + 0.35 × 68 + 0.20 × 61 = 37.8 + 23.8 + 12.2 = 73.8, rounded **74**. No cap applies.
