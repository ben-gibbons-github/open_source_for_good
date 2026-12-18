# Scoring guide: how to decide the hard cases

This guide records how we settle edge cases in employer scorecards, so the same case gets the same answer every time.
Use it when reviewing a held answer (`python3 python/ai_batch.py review`), when writing a re-ask note, and before
changing the rubric. How the system works end to end is in [scoringPipeline.md](scoringPipeline.md).

Each rule is marked by who set it:

- **Owner's decision**: set by the site's owner. Change it only with the owner.
- **Review precedent**: settled while reviewing real answers. Follow it, and raise it with the owner if a new case
  seems to need a different answer.

When you settle a new kind of case, add it here with the employer and date, and say in the release note which rule you
applied.

Every level's explicit threshold (what it takes, in numbers) is in [scoringThresholds.md](scoringThresholds.md). Where a
level's wording leaves room, settle it in these terms (*Owner's decision*, 2026-10-06: medals need "hard documented
evidence analysis, not 'vibes'", e.g. "management repeatedly praised across multiple reviews"):

- **A pattern in reviews** ("again and again", "repeatedly", "consistently") is 3 or more separate reviews; the top praise
  levels (leadership's and treatment's) need 5. One review is an anecdote, whatever it says.
- **A rating** is a review site's average and the thresholds are "about": 4.15 meets "about 4.2".
- **An outside source** is anyone but the employer. Its own pages count only where a level says so (a stated policy).

## 1. What counts as evidence

1. **Grade only what an evidence item states about this employer, and cite that item.** Knowledge outside the evidence
   can help read it, but can't stand in for it. *Review precedent.*
   **Cite all your evidence** (the owner, 2026-10-10): every scorecard level other than the nothing-found or ordinary
   default names the item it rests on, every medal and hand-read type question names its item, and every summary
   sentence cites the item behind it. The only exception is a "Web search found no ..." line, which cites nothing.
   `python/hand_score.py add` refuses an answer that leaves any of these out.
2. **The right entity.** An affiliate's, franchisee's or same-named organisation's record isn't the employer's. The
   European Commission's 2008 "Carglass" cartel case, named for the product (car-glass makers' fines), isn't Carglass's,
   Belron's repair brand (2026-10-08).
   - UofL Health (the hospital) isn't the University of Louisville.
   - A listed subsidiary isn't its parent: Bank of China Ltd.'s regulators' fines, its former chairman's arrest and its
     US branches' suits aren't Bank of China (Hong Kong)'s, whose evidence named no matter of its own (2026-10-06).
   - A franchisee's labour case isn't 7-Eleven's or Planet Fitness's, and a suit against an independently owned
     BP-branded station and its owners isn't BP's (2026-10-06). Chick-fil-A's franchise operators' Labor Department
     penalties and wage suits leave its answers and summaries; an OSHA record naming "Chick-Fil-A, Incorporated" is its own (2026-10-06).
     Wingstop's restaurants are about 98% franchisees': its franchisees' wage settlements and child-labour penalties
     (Clinton Lewis's $1.7M, Rick Ross's family's Boss Wings) and incidents at branded sites whose operator the item doesn't
     name (a manager's hot-oil assault, health-inspection citations) aren't its own (2026-10-08).
     Wendy's franchisees' child-labour penalties (Sinkula, GCWen Management, Philly LIV Bacon) and a franchisee's breach
     (Wend American Group) aren't Wendy's: its own record is a settled ADA class action (`serious`), the EEOC's suit over
     one worker (`minor` for its workers) and its card breach of unstated size (`minor`). Own searches (0.3.1) found more of
     its own record, Wendy's International LLC's: an \$18.2M BIPA class settlement over employees' fingerprints (2024), a
     \$3.95M Colorado meal-and-rest class (2025) and Massachusetts' \$400K child-labour settlement (2020), so its legal
     answer is that settlement and its workers `serious` (2026-10-10, 0ceac3). Circle K's "data breach class
     action" pages concern its franchisee Gas Express (the settlement page's address says so): `none_found`
     (2026-10-06).
   - When the brand's own company became its largest franchisee, its records count for the shops: Drybar's ads run
     through WellBiz Brands' Drybar Shops site, and since 2021 WellBiz is franchisor while Drybar Holdings LLC, the brand's
     company until then, runs 87 shops; its salon staff's settled wage class action and CARB's \$155,380 VOC settlement
     (2020, with Drybar Products) are graded as Drybar's. The products line Helen of Troy bought in 2020 is notme from then
     on. A blow-dry salon chain is `business_services`, `makers_and_places` (an on-site service to people, as the
     collision-repair and household-services rows) (2026-10-10, 1d914e; *flagged*: by the franchisee and pre-acquisition
     lines those records could be left out, leaving legal `none`).
   - A franchise brand whose ads on this site are its franchisees' studios' jobs is graded as the network a job seeker
     joins: Elements Massage (franchisor Elements Therapeutic Massage, LLC; 200+ independently owned studios) takes its
     size from the item counting the network's staff (3,500+ therapists) and its reviews and pay from the brand's
     pages. Its legal answers rest on matters whose items name the chain or the franchisor as defendant: two clients'
     suits over alleged sexual assault by therapists (`serious`, `grave`, `alleged_or_pending`; harm `serious`, two
     incidents at two studios) and two 2020 fee class actions naming the franchisor (product health `some_problems`).
     A studio owner's matters (a stop-work order for no workers' compensation cover, staff fired after a union drive)
     and an arrest at a studio whose operator the item doesn't name stay out of its levels, as Wingstop's do, and the
     summary states them as the studios' (2026-10-11, 932601).
   - Complaints about a brand's independently owned dealers aren't its product health: Bath Planet's network sells and
     installs through dealers, and the BBB's warnings, attorney-general complaints and criminal charges over unfinished
     jobs at Bath Planet of Atlanta and Bath Planet Missouri (since renamed Reflections Bath & Spa) concern those dealers
     and their owners, so its product health stays `normal` though the summary names them as dealers' (2026-10-10,
     1d914e, from 15a740's product sweep).
   - A franchised property's settlement isn't the brand's unless the item shows the brand was a party: the \$10M
     settlement over a teen's death in a Crowne Plaza's freezer names no role for IHG (People "reached out to IHG"), so
     IHG's legal answer rests on its own record, its franchisees' class action (a business dispute). A law firm's banner
     of its own case results on a page about an employer isn't the employer's record: "\$1,500,000 bedsore settlement" on
     nursinghomelawcenter.org's North Shore Healthcare page (2026-10-07).
   - An OSHA page that names no establishment isn't the employer's because its narrative has the employer's name in it:
     "Using a Jacobs ladder" (a rope ladder) at a vinyl-chloride reactor isn't Jacobs' fatality (2026-10-08).
   - A same-named company's record isn't the employer's even when a page puts the two names together: TFG Holding (the US
     owner of JustFab and ShoeDazzle) and its $4.8M deceptive-billing settlement aren't The Foschini Group's, and a summary
     calling it "a TFG subsidiary" is a false attribution, not a wording slip; Advent Health Partners' $500K breach
     settlement isn't AdventHealth's (2026-10-06, found by the claim check's wrong-entity verdicts).
   - A listed subsidiary it has since sold isn't it: Hitachi Metals' 2014 guilty plea over brake hoses (a separately
     listed company Hitachi held a majority of, sold in 2023) isn't Hitachi's, as Sulzer Medica's settlement isn't
     Sulzer's; Hitachi Ltd.'s own SEC settlement (\$19M) and EU cartel fine (EUR 26.9M) set its answers (`serious`,
     `significant`), and the plea's sentence left its summary. Nor is an affiliate's: the 2021 death at Vantec Hitachi
     Transport System. Hitachi-LG Data Storage's 2011 plea (a joint venture Hitachi holds 51% of, not cited) waits on the
     open question about majority-owned subsidiaries. *Review precedent (2026-10-07).*
   - A plan's trustee isn't its sponsor: Placht v. Argent Trust Company, Symbria's ESOP participants' class action against
     the plan's trustee alone, settled for \$5.9M (2025), is in neither Symbria's legal answer nor its worker protection.
     A university's separately incorporated hospital isn't the university, as UofL Health isn't UofL: Stanford Health
     Care's \$10M nurses' settlement and its OSHA inspection aren't Stanford University's (2026-10-08).
     Unless the key's own jobs are the health system's: Duke University's careers site lists Duke University Health
     System jobs under the university's name (its prompt's ophthalmic assistant job is a DUHS job), and Duke's HR pages
     describe Duke as the two organisations together, so the health system's record (its Meta-pixel class settlement, the
     hydraulic-fluid instrument suits) is graded with the university's, as the Forvis line grades the firm whose jobs we
     list. Check the prompt's job line and its ad items before applying the Stanford rule (2026-10-10, 1d914e).
   - An affiliated foundation isn't the employer: the Texas A&M Research Foundation's $750,000 False Claims settlement
     isn't the Texas A&M University System's (the DOJ calls the foundation independent); the System's own most serious
     matter is Lowery's class-action complaint over faculty hiring, `serious` though only filed (2026-10-06). Corrected
     2026-10-10 (0ceac3): Lowery was dismissed in 2023; its most serious matter is the \$2.1M settlement (2008) of the
     families' suit over the 1999 bonfire collapse that killed 12, `serious` and `grave` at any age.
   - A key named for a public university system is the system's governing board, so every campus's matters are its own:
     "University of Wisconsin" (its job at UW Oshkosh) is the Board of Regents, which the DOJ's 2019 False Claims release
     names "acting through" UW-Madison. UW-Madison's \$850,000 settlement (2019) of the wrongful-death suit over a windsurfer
     its Lake Safety boat killed is `serious` and `grave`, with `harm=serious` (section 4.1's bystanders), and hides it. A
     hospital run by a separate public authority (UW Health) and an affiliated foundation aren't the system (2026-10-11, 1d914e).
   - Work done by its contractors isn't its own: OSHA's fines on two firms the City of Austin hired aren't the city's
     enforcement; its own is the DOJ's 2014 consent decree over firefighter hiring (2026-10-06).
   - A branded site's owner or operator isn't the brand company unless the item names it. The $10M settlement over a
     teenager's death in a Crowne Plaza freezer named no IHG defendant (the reporter only asked IHG for comment), so it
     is in none of IHG's answers: not legal, not harm to people served, not physical safety (a guest isn't staff).
   - Harm in the employer's own service counts where it happened even when the suit names someone else: Vincent Nadon's
     sexual assaults of patients at a University of Ottawa health clinic make its harm to people served `systemic`,
     but the 2025 settlement, "between a former Ottawa doctor … and his former patients" in its item, isn't the
     university's legal matter (2026-10-06).
   - Lehigh Valley Health Network, Heritage Valley and Chesapeake Regional aren't Valley Health. A social-media page
     that joins several posts isn't one story: Valley Health's Facebook item set a Warren Memorial Hospital post beside
     the 604-plaintiff Perwaiz suit against Chesapeake Regional Medical Center. The Valley Hospital (New Jersey) isn't
     Valley Health (Virginia) either (2026-10-07).
   - The law firm Danaher Lagnese isn't Danaher.
   - An airline formed by merging earlier carriers carries their crashes: Envoy Air (American Eagle Airlines from 1998,
     which merged Simmons and Flagship) takes the 1994 Flight 4184 and Flight 3379 crashes into harm to the people
     served and product health at any age; with a ground worker killed at its jet's engine in 2022 and a 2025
     wrongful-death suit over a passenger, that is three or more death matters at separate sites (2026-10-11, 932601;
     *flagged for the owner*: whether 30-year-old predecessor crashes should count toward a carrier's pattern today).
   - A predecessor's cartel plea follows the group at any age: Degussa-Hüls's 2000 guilty plea over vitamin B3
     price-fixing is Evonik's criminal resolution (legal and enforcement `severe`), `recurring` with the EU's methionine
     and calcium carbide fines; alleged deaths in neighbours' pending suits go to `harm` and the summary, and a
     predecessor's wartime conduct sets no level and is stated once in the audit summary (2026-10-11, 932601;
     *flagged for the owner*: whether a 26-year-old predecessor plea should outrank pending death suits).
   - A predecessor in the same corporate line counts: Willis Group's 2007 settlement is WTW's. A former name is the
     same employer: Dana Corporation became Dana Holding Corporation in its 2008 reorganisation and Dana Incorporated in
     2016, so the claim check's wrong-entity flags on DANA Inc's filings were wrong and the 2004 OSHA inspection of
     "Dana Corporation" counts; the Dana-Farber Cancer Institute's NIH settlement in its matter list doesn't
     (2026-10-06). Its jobs then take the current name (`server/data/employer-renames.txt`).
     A buyer of another company's business isn't its predecessor's tortfeasor, but a settlement it pays over claims
     against it as successor is its own matter: Brenntag's US units bought Whittaker, Clark & Daniels' operating assets
     in 2004, excluding the asbestos liabilities, and later agreed to a settlement of about \$535 million over talc
     claimants' successor liability (mesothelioma) claims, which the Third Circuit kept in place in 2026. That is legal
     `serious`, `settled`, its own matter as successor; since the owner's ruling of 2026-10-24 an asbestos settlement with
     no death named and no finding is not `grave` (`harm_to_people`), so it no longer hides Brenntag on gravity; the seller's talc
     isn't the people Brenntag serves, so `harm` stays on its own record (2026-10-11, 1d914e; gravity revised 2026-10-24).
   - A bank whose listed holding company operates principally through it is graded as one enterprise where an
     item's own words join them: its releases' ticker sets `public_company` ("First Horizon Bank (NYSE: FHN)"), and
     an employees' benefit-plan class action against the holding company is the bank's worker matter; a
     regulator's suit naming only the holding company "and related companies" is stated but sets no level
     (First Horizon Bank; 2026-10-11, 52644d; *flagged for the owner*: `public_company` or `private_company` for
     such a bank).
   - A physician group or clinic company wholly owned by a not-for-profit health system is `own:
     nonprofit_or_charity`, cited to the item calling its owner not-for-profit beside one showing the purchase, and
     Philanthropy Gold takes the owner's register record (the level's "owned by a nonprofit"). The owner's legal,
     layoff and review record stays the owner's. Florida Medical Clinic Orlando Health (bought August 2023;
     2026-10-11, 52644d; *flagged for the owner*: whether a for-profit-form LLC owned by a not-for-profit system
     should earn the nonprofit ownership points).
   - A company's private foundation can carry the company's own name in the IRS file: the ProPublica and Charity
     Navigator records named "Frost Bank" (EIN 74-2058155, a private foundation) are the bank's charitable
     foundation, not the bank. They go on `notme` so that no rule reads the bank as a nonprofit or dates it from the
     foundation's exemption, and Philanthropy takes only what an item says the foundation or the bank gave
     (2026-10-11, 52644d).
   - Brand vs group follows the hiring entity: Randstad Professional is graded as the brand, Robert Half Limited as
     the group.
   - A network's other member firms are other organisations: Grant Thornton LLP (the US firm) isn't graded for
     Grant Thornton UK's FRC fines or Grant Thornton Ireland's settlement. A wholly owned subsidiary's record is the
     group's: MOL Petrochemicals' fine after a fatal explosion is MOL Group's (2026-10-05).
     The other way round, a parent's record isn't its subsidiary's when the subsidiary is the employer: BAE Systems plc's
     2010 plea isn't BAE Systems, Inc.'s (the DOJ said none of the conduct was the US unit's); its own State Department
     settlement is (2026-10-06). So is a church's: UnitingCare Queensland's page acknowledging that some children in the
     past care of the Uniting Church and its predecessor churches were abused, where it helps survivors seek redress,
     records the church's care, not the agency's; it sets no legal or harm answer unless an item ties the care to the
     agency itself, and the summary may say it helps survivors (2026-10-10, 15a740).
     Baker Tilly's are too: Baker Tilly UK Audit's FRC fine (2019), Baker Tilly Hong Kong's SEC order (2014), Baker Tilly
     Middle East's ADGM fine (2024) and Baker Tilly International's Glassdoor page aren't Baker Tilly US's. The employer
     is the firm whose jobs we list: Forvis Mazars' are the US firm's (forvis.avature.net), so the UK firm's FRC fine, the
     Dutch firm's AFM fine and the Group's accounts, supplier code and network-wide Glassdoor page (2,789 reviews) aren't
     its record, and joining the network while its own partners still own it isn't being bought (2026-10-07).
     So it goes for a national office: Michael Page International (Belgium)'s record is its Belgian company's filings,
     not its US sibling's wage class action, Page Group Europe's Spanish data-protection case or the Singapore and India
     sites' programmes; World Vision's jobs here are World Vision International's (its Workday site's field offices), so
     World Vision Inc.'s (US) Form 990, charity ratings and McMahon settlement and World Vision UK's Charity Commission
     case aren't its record; and Shriners Children's isn't the Shriners fraternity, whose temple's parade-car suit and a
     chapter official's embezzlement plea were in its answers (2026-10-08).
   - A company that took a name another company used keeps its record apart: Everpure (Pure Storage, renamed in May 2026)
     isn't Everpure LLC, the water-filter maker of the 2008 Proposition 65 complaint and a distributor's suit (2026-10-08).
   - Same-named companies turn up in the evidence and the matter list: Mitsui O.S.K. Lines' car-carrier cartel cases
     aren't MOL Group's; Westlake Financial's repossession suits aren't Westlake Corporation's (2026-10-05). Review pages
     too: Glassdoor's "Vistra" pages (Mumbai and Hong Kong reviewers, the Finance industry, CEO Kim Jenkins) are the
     corporate-services firm's, not the Texas power company Vistra Corp's (2026-10-06).
     One page can hold two: Glassdoor's "Peak Energy" (E2295442) gives the defunct Chagrin Falls oilfield firm's
     headquarters and size beside the sodium-ion battery maker's recent reviews, and its 3.9 from 9 ratings with 26%
     recommending mixes both. Its numbers are no one's; the reviews whose text plainly describes the employer (a
     startup with a clean-energy mission) can still set levels. Indeed's and SimplyHired's "Peak Energy" pages are the
     oilfield firm's alone, so they go on notme (2026-10-10; flagged).
   - An ATS tenant's label in our discovery lists can be another employer's: the `uasys` Workday tenant (site UASYS)
     was listed as "University of Alaska", but its 770 ads are the University of Arkansas System's (Little Rock,
     Fayetteville, UAMS, Pine Bluff). Grade the employer the evidence is about, re-point the work file's role lines to one of
     its own ads (the MTC line), and move the other employer's jobs with a renames line (2026-10-17, R2).
   - A company the employer only partly owns is an affiliate: Toyota Boshoku's EEOC suit and Toyota Industries'
     forklift-emissions settlement aren't Toyota's, while a unit the evidence calls Toyota's is (Hino Motors' 2025 plea,
     "a Toyota Motor Corp unit"). Valmont (WA) Pty Ltd, a Perth builder, isn't Valmont Industries (2026-10-05).

   *Review precedent.*
3. **The employer describing itself.** Its own site, careers pages, annual reports, curated testimonials and job ads
   can't set favourable judgements about how it treats staff: culture, job freedom, work-life balance, interview
   experience, management, or a praise theme. Facts it states can be used: benefits it lists,
   shift rules, pay ranges, named training programmes. An unfavourable admission ("scripted calls", "rigid shifts")
   is believable and stands. Its job ads' "advancement opportunities at every turn" (Mayo) or onboarding paths
   (T-Mobile) don't make growth or leadership opportunity strong, and its fact sheet doesn't make jobs secure. A
   rule enforces this (`claim_check.rule_checks`). *Review precedent, made a rule with the
   owner's go-ahead (2026-10-03).*
4. **Pages a chatbot wrote are not evidence.** Built In's company "FAQ" pages summarise "responses generated by popular
   LLMs" and are dropped at research (Woodforest). *Owner's go-ahead (2026-10-03).*
   - A campaign site's list of allegations is evidence of allegations, not of legal matters. Boikot's Carrefour page
     ("multiple people have been beaten and killed by store security guards", a child electrocuted in a store, slave
     labour and Amazon deforestation in its supply chains, each with a footnote the item doesn't carry) sets harm to the
     people it serves `serious` and environment `minor`, cited to it, and its summary names it as a campaign site's
     allegations; the legal answers stay with the matters the evidence shows (2026-10-10, 0ceac3). *Review precedent;
     flagged for the owner.*
5. **Reviews.** The rating comes from the review site with the most reviews (UofL: Indeed's 547 reviews). One review is
   one review. Not "reviewers consistently", not a theme.
   - An aggregate rating outweighs a few reviews for a level answer. WTW's 3.8 work-life rating from 8,090 reviews
     means busy, not heavy. `sustainable` needs about 4.0 or better (Booz Allen's 4.3); 3.7-3.9 is `busy` (GDIT,
     GE Vernova), and so is 3.0-3.6 (Mayo's 3.6, M&T's 3.4); 2.4-2.9 is `heavy`, as management's `poor` band (Kimley-Horn's 2.7 from 1,586 reviews, though one
     review page's summary said burnout was common).
   - Glassdoor's "Summarized by Glassdoor AI" block sums up that site's own reviews, unlike Built In's chatbot pages.
     It can show a recurring theme, but the aggregate ratings decide levels. A line followed by a job title is one review's headline,
     not that block: Atrium Hospitality's "Training opportunities are strong, but communication needs improvement",
     then "Exec[utive …]", is one review, so no theme (2026-10-06). Nor is a site's comparison line naming its highest-rated
     category ("most highly rated for Work/life balance", Indeed's company comparisons): it restates a sub-rating
     (Amerit Fleet Solutions, Old Dominion, 2026-10-06). ASSA ABLOY's summary praised "great
     work-life balance" while its ratings were work-life 3.4 and culture 3.2: neither `sustainable` nor `respectful`.
   - The review numbers come from that one site, including CEO approval when it shows one (Indeed's 52% for ASSA
     ABLOY). When its page with the most reviews hides the sub-ratings behind sign-in, the same site's page of the
     same review set on another country's domain gives them: ALS Global's glassdoor.co.nz (1,500 reviews) beside .ca's
     1,509, HDR's 1,821 beside 1,852, Zoox's glassdoor.sg (365) beside .co.in's 374. A page filtered to one country is
     another review set, so it doesn't (HDR's US-only 1,045). So is one business unit's own page: CSL's rating is its
     own Glassdoor page's 3.4 (706 reviews), and CSL Plasma's 2.9 on Indeed (3,467) and 3.0 on Glassdoor (2,131) are
     quoted in the summary as the unit's (2026-10-10, 1d914e; *flagged*: counted as the employer's, the unit's larger
     page would make it 2.9, `negative`). An overall score must be the page's overall: Indeed's
     "Rating is calculated based on 243 reviews" page for Global Partners shows only category ratings, so its 2.4
     work-life rating isn't one (2026-10-07).
   - Craft.co's human-capital pages show the same placeholder ratings for every employer (4.6 from 600 ratings; career
     4.3, pay 4.7, culture 4.4, management 4.1, work-life 4.0): they are no reviews. Code clears review numbers taken from
     them and fails summary sentences and answers that cite only them (9.1.4, after Texas A&M University System, Minor
     International, ACCO Engineered Systems and Milton CAT had used them).
   - A site's own shares and grades are its numbers. With no Glassdoor or Indeed page in its evidence, Huntington
     Ingalls' 130 Comparably reviews (78% positive, culture C+) set its sentiment `mixed`, over Lensa's 3.6 from 55
     ratings (lensa.com is a job board, and code reads its page as the employer's profile). *Review precedent (2026-10-05).*
   - A division's own review page doesn't set the group's sub-rating answers when the group's page has more reviews:
     Sime Darby's page (397 reviews, 3.5, no sub-ratings shown) sets its numbers and a `mixed` treatment; the Sime Darby
     Motors page (106 reviews, management 2.7) doesn't make it `poor`. *Review precedent (2026-10-05).*
   - Glassdoor's snippet "Employees also rated X 4.0 out of 5 for …" gives its sub-ratings (work-life balance first), not
     the overall rating. Cut off before the sub-rating is named, it sets no review number: Sage Hospitality's 4.0 was
     cleared, its "84% would recommend" kept. *Review precedent (2026-10-05).*
   - A thin count is a few reviews, not an aggregate. Fielmann had 11 Glassdoor reviews for 23,800 staff, so its
     level answers stayed ordinary (work-life `busy`, management `mixed`) despite 2.7 and 2.9 ratings; the numbers
     still count, weighed for their 11 reviews (item 6).
   - A single student-assistant review doesn't make schedules "highly flexible" for the employer (UGA).

   *Review precedent.*
6. **Review answers count for the reviews behind them** (scorecard v6). *Owner's decision (2026-10-03): "The more
   reviews we find, the more it multiplies the other review scores. Fewer reviews found: scores in either direction
   count less."*
   - A single review, or a review page filtered by a word, a job title or a place, stands for no one else. Research
     leaves it out, and an answer citing one counts as uncited (`python/evidence_meta.py`, `EvidenceMeta.ts`). Such
     pages had set Jobgether's 100% recommend and Mavis Tire's 5.0. A summary sentence citing only such pages fails a
     rule.
     A Glassdoor page filtered to a country is kept (`evidence_meta.GLASSDOOR_PLACE`): Yale's and US Steel's United
     States pages count (2026-10-05).
   - Review numbers (rating, sub-ratings, shares) count only from a review site's main page for the employer. Indeed's
     company comparison page ("Wingstop vs Buffalo Wild Wings", 3.2 from 4,410) isn't one; Wingstop's came from its
     Glassdoor page (2026-10-08).
   - Each review answer counts n / (n + 20) of its points, n being the review count its page states (or another page
     of the same site), else 20: 20 reviews count half, 180 count 90%, Fielmann's 11 about a third. The rating is
     pulled toward 3.5 the same way before the sentiment is read from it.
7. **Truncated records.** When an excerpt cuts off, grade only what is visible, and never assert the worse reading.
   Velux's OSHA table cut off at "11 | 2". The full record later showed 11 serious violations and $0 penalties in
   every other column, so the 2 weren't willful. Government pages now keep longer excerpts. *Review precedent.*
   What the excerpt doesn't show can't be added from outside knowledge either: China Development Financial's 2022 FSC
   sanction stays `minor` though the Taipei Times reported a NT\$20M fine and the chairman's suspension, as its item stops
   at 536 characters (principle 1); and "Major Enforcement Actions" is the Banking Bureau's heading for every sanction it
   publishes, not a size (2026-10-08).
   An appeals board's record that gives only what the regulator alleged in its citation, with its decision cut off,
   doesn't show the violations standing: Ledcor's 1993 Washington Board of Industrial Insurance Appeals record (two
   willful, two serious and two repeat violations alleged, \$50,780 assessed) is graded by its amount, worker protection
   `minor` and safety `some_concerns`, not `serious` (which would have hidden it). OSHA's own release naming the
   employer is the regulator's statement and counts (Dollar General, section 6.7). *Review precedent (2026-10-08).*

## 2. Dates

1. **An issue counts if it happened, whenever it happened.** Scorecard v6 dropped `issue_recency` and the issue
   questions' time windows: legal matters, enforcement, harm to the people served, data breaches and layoffs count at
   any age. *Owner's decision (2026-10-03): "we shouldn't care when issues happened, only if they happened."*
2. **Only `ownership_changes` looks back a fixed time: 3 years**, since it is about who owns the employer now. Use the
   event's date, not the page's: a 2024 article about a 2019 acquisition is a 2019 change (Virtua: the Lourdes deal is
   outside 3 years). An undated item takes the latest date its text states, but read the text yourself when it
   matters; the review report lists an ownership answer that cites an undated item. *Review precedent.*
   A deal's date is its completion: Bain's purchase of Fogo de Chão (announced 15 August 2023, closed that September) and
   the Faurecia takeover of FORVIA HELLA (completed early 2022) are outside 3 years on 2026-10-08, whatever an item's
   file date. A takeover cleared to close, every approval given, counts as `bought_by_another_company` though the
   evidence doesn't show it closed (Paramount Skydance's \$111B takeover of Warner Bros. Discovery after the court
   approved the states' settlement on 30 September 2026; both models answered so). *Review precedent, flagged.*
   An agreed takeover not shown cleared or closed isn't a change yet: Grant Thornton's \$5.0B agreement to buy CBIZ (July
   2026) leaves it `stable` (2026-10-08).
   A merger with a sister company under the same parent, or a parent's going-private by a company of its own group, isn't
   a new owner: The Raymond Corporation's April 2026 merger with Toyota Material Handling into Toyota Material Handling
   North America, while Toyota Fudosan took its parent Toyota Industries private, leaves it `stable`, its summary naming
   both (2026-10-10, 0ceac3; flagged).
   A private-equity fund's minority stake is an open question for the owner (Wipfli's 40% to New Mountain Capital, set
   `private_equity_rollup`; the weekly file's question 14).
   A company's stake with no votes isn't a change of owners: Meta's 49% non-voting stake in Scale AI (June 2025, with its
   chief executive hired away) leaves it `stable`; the turnover counts under leadership (2026-10-10, 1d914e; flagged
   beside question 14).
   A private-equity-owned consolidator that is itself the roll-up is `private_equity_rollup` whatever the age of the fund's
   purchase: the level reads "bought by private equity, or part of a roll-up", and its staff work in the roll-up now.
   National Veterinary Associates (JAB-owned since 2019, "a nation-wide consolidator of local veterinary hospitals" in
   a DOJ brief) is `private_equity_rollup` though the 2019 purchase is outside 3 years (2026-10-10, 27f644; flagged with
   question 14).
   The level's second clause needs no private-equity owner: a venture-backed consolidator its own investor calls a roll-up
   is `private_equity_rollup` too (Ouihelp: Future Positive Capital's "tech-enabled rollup in France's fragmented home care
   market", three brands, a Series B; 2026-10-10, 1d914e's case, 27f644's call).
   A serial acquirer whose latest deal PitchBook lists as a fund continuation transaction ("Fund - Cont Trans": a fund
   that holds it moved it to a continuation vehicle) is fund-owned and itself the roll-up: Big Brand Tire & Service, 8
   acquisitions on Tracxn, from 170 service centres in 2022 to 530+ and an agreed purchase of Belle Tire, seven
   financing rounds, is `private_equity_rollup` though no item names the fund (2026-10-10, 1d914e; *flagged*: the
   reading of PitchBook's deal type is the reviewer's).
   A private-equity owner's broad-based equity programme doesn't make the company employee-owned: Groundworks, a KKR-backed
   foundation repair consolidator with 25 acquisitions in under six years, says every employee holds an ownership stake
   and paid a dividend to nearly 5,000 "employee-owners", but KKR holds control. It is `private_equity_rollup`,
   ownership `private_company` (howToGrade 4.2: PE-backed even when called employee-owned) and gets no `employee_owned`
   tag; the programme goes in the staff summary (2026-10-10, 1d914e; *flagged*: whether such a programme earns the
   Quality of Life tag is the owner's call).
3. **A summary gives the event's date**, as its source does: a page dated 2025 about a suit filed in February 2026
   reports a 2026 suit (UGA). *Review precedent.*
4. **Answers written under the old windows** (v5 and before: 10 years for legal matters and harm, 5 for breaches, 3
   for layoffs) may have left an older matter out. `python3 python/ai_batch.py reapply` scores them again without the
   windows, so an old matter the answer did grade now counts. The completeness rules (section 9) add records an
   answer left out. A reviewer re-asks the rest where it matters.

## 3. Legal record and enforcement (Org Health)

### `legal_severity`

| Level | What it covers | Examples |
|---|---|---|
| `severe` | Criminal fraud or abuse, deaths, or findings of systemic wrongdoing. Criminal resolutions (deferred prosecution agreements, pleas) are severe, and severe for `regulatory_enforcement` too. A company's own external committee finding fraud across the group isn't a regulator's or court's finding: Nidec's
2026 accounting scandal leaves its legal answers to its resolved matters (`serious`), though it makes the controversy
`major` (2026-10-06). An investigation that laid no charges isn't a resolution: the RCMP's inquiry into a Cargill worker's death leaves Cargill at `serious` (the death counts under worker protection and safety). Nor is an OSHA accident record or fatality inspection that shows no citation: Lineage's forklift deaths (2021, 2022) count under worker protection and safety, and its wage class actions set `serious` (2026-10-05); but its 2021 Gaston, South Carolina fatality inspection (1565119) does show two serious citations, \$3,500 standing, a fine after a death: `serious` and `grave` (corrected 2026-10-08). A citation from another inspection isn't a fine after the death: Foundation Building Materials' 2026 forklift-platform citation (inspection 1829403) beside its fatality record (inspection 1736993) leaves its legal answers to its employment suits (2026-10-06). Deaths by the kind of matter (2026-10-05): a criminal conviction over a worker's death is `severe` (Veolia's UK HSE prosecutions; Dematic's guilty plea in the Ontario Court of Justice after a worker was crushed in 2016 is the same kind of health-and-safety prosecution; so is a care regulator's criminal prosecution ending in a guilty plea over a patient's death: Cygnet's £1.53M in the CQC's 2023 case over a suicide on its Ealing ward, `severe` and `criminal_conviction`, 2026-10-06); a health-and-safety prosecution's guilty plea with no death is graded by its fine, like a regulator's penalty, as UK safety enforcement is criminal by design (GEA's UK pleas, £40,000 and £75,000: `minor`; GEA Mechanical Equipment's £90,000, Stagecoach Devon's £380,000 and Diageo's £500,000 HSE fines: `moderate`, 2026-10-07), and so is a plea where a country fines companies only through criminal proceedings (Alfa Laval's Danish subsidiary, DKK 100,000 in 2025 for dual-use centrifuge parts sold to a Russian sister company, put down to human error: `minor`; its summary states the plea, 2026-10-06); a regulator's fine after one, with no criminal resolution, is `serious` (MOL's fatal explosion, as Cargill), and so is
OSHA's citation for failing to report it within eight hours, which states the fatality (Kleinfelder's Century
Engineering, Delaware, 2025: `grave`, safety `serious_concerns`, 2026-10-06); a civil negligence or wrongful-death suit is `serious` and `grave` since 8.32.0 (UGA's; Aggreko's chiller death; PACS and Inspira; EvergreenHealth's over a woman killed by a man its ER had released in a mental health crisis; Dermota v. GBMC over a patient's suicide after untreated surgery complications; all 2026-10-08; it was `moderate` before); an indictment over deaths that ended in acquittal isn't a resolution (Xcel's Cabin Creek, 2026-10-05); a federal court's findings that a government failed the people in its custody across a system are findings of systemic wrongdoing, `severe`, `grave` and `ruled_against_or_penalised` without any criminal case: Jensen v. Thornell's 2022 findings that Arizona's prisons gave unconstitutional medical and mental health care, with a receiver appointed in 2026 (State of Arizona, 2026-10-10, 15a740) | ING, J.P. Morgan, Deutsche Bank, Société Générale, TD Bank |
| `serious` | Major enforcement, class, collective or representative actions, systemic allegations, or a settlement, judgment or penalty of $1 million or more. Class and collective actions are serious whether proposed, certified or settled (owner's decision, 2026-10-03), and a California PAGA representative action is one (owner's decision, 2026-10-03). A large settlement is serious whether or not it admits fault (owner's decision, 2026-10-03; v7 draws the line at $1 million) | Woodforest's overtime collective action; WTW's proposed ERISA class actions; NTT DATA's and Adecco's PAGA actions; UofL's ~$1.6M settlement with a fired professor; Tractor Supply's $5.1M judgment with California prosecutors |
| `moderate` | A settlement, judgment or penalty from $100,000 to under $1 million, or one suit alleging serious misconduct | Mavis Tire's $215,000 attorney-general settlement; a bankruptcy trustee's malpractice suit over Wipfli's accounting work for NRIA (2026-10-08) |
| `minor` | Routine disputes, fines under $100,000, one person's suit or complaint (pending, dismissed or settled for little) | A TTAB trademark opposition (Wayve); OSHA citations with small penalties (Velux) |

### Seriousness: what the most serious matter is about

`legal_severity` grades the kind of case; the Seriousness meter grades what that matter accuses the employer of.
*Owner's decision (2026-10-03): "there's no measure of how serious the allegations were".*

| Seriousness | What it covers | Its matter's answers and red flags weigh | Examples |
|---|---|---|---|
| `technical` | Paperwork, notices, letters, disclosures, filings, licensing or procedure | a quarter | Genpact's debt-collection letter class actions |
| `business_dispute` | Contracts, intellectual property, trade secrets or competition with other companies | half | BladeRoom's trade-secrets suit against Emerson |
| `harm_to_people` | Harm to workers, customers, patients or the public: pay, discrimination, safety, privacy, misleading consumers | in full | AHS's overtime class action; Banner's tracking pixels |
| `deliberate_wrongdoing` | Deliberate fraud, price-fixing, bribery, cover-ups or retaliation | in full | Booz Allen's False Claims Act billing; Cargill's price-fixing |
| `grave` | Deaths, abuse, forced or child labour, or endangering the public | in full | Boeing's 737 MAX |

A civil sanctions settlement with no wilfulness stated is `technical`: Toll Holdings' \$6.1M with OFAC over 2,958 apparent
violations in payments routed through the US for shipments tied to sanctioned countries (2022); it endangers no one
(not `grave`) and alleges no intent (2026-10-06). So is FTI Consulting's \$1.05M with OFAC (2026) over six indirect
dealings in a sanctioned Russian bank's debt that OFAC called non-egregious: `serious` by its size, `technical`, so it
doesn't hide (2026-10-08). *Review precedent; flagged for the owner.*
So is a federal settlement over failing to account for research grants when the allegation is lax oversight, not fraud
by the institution: Northeastern University's \$2.7M with a five-year compliance agreement (2015), over nine years of
poorly documented NSF spending under one professor, is `serious` by its size but `technical`, so its Mills students'
\$1.25M misrepresentation class settlement (`harm_to_people`) is the named matter; the compliance agreement still sets
enforcement `significant` (2026-10-10, 1d914e).
A settlement shared among several defendants is graded by the employer's own share. When no item gives that share, the
total doesn't make it `serious`: Dialysis Clinic, Inc. was one of nine dialysis providers paying \$9.5M together in EDNY's
2023 Medicaid double-billing False Claims Act settlements, so its matter is `moderate`, `deliberate_wrongdoing`, `settled`.
An inspector general's audit recommending a refund (OIG's 2022 estimate of \$14.2M in improper Medicare payments) sets
enforcement `significant`, but it isn't a settlement or a ruling (2026-10-11, 1d914e; *flagged for the owner*: should
an unstated share count at the average, total ÷ defendants?).

**Matters that aren't harm don't hide (9.1.0).** *Decided under the owner's standing go-ahead (2026-10-07, "make as many
automated decisions as you can without my approval"), from the weekly file's question 9a.* A `serious` legal answer whose
matter the Seriousness meter calls `business_dispute` or `technical` lowers Org Health but doesn't hide the employer (HDR's
\$12M bridge-design settlement with its design-build partner; University Hospitals' \$2.1M settlement with Bedford over the
hospital site it closed). A government's action isn't a business dispute (OhioHealth's DOJ antitrust suit is
`harm_to_people`), and a `severe` matter hides whatever its kind. A suit many people bring together, rather than as a class
action ("Over 200 workers sue Alberta Health Services"; the 604 plaintiffs suing Chesapeake Regional over Dr. Perwaiz), is read as a class action: spared
while pending, hidden once settled or proven and about harm or \$1M+. A matter alleging deaths or abuse hides on its
gravity (`grave`) either way. The rule reads the cited item's title and first 500 characters, and these count as
class wording there: a complaint's caption ("on behalf of all others similarly situated", 9.1.1); the Private Attorneys
General Act spelled out, a PDF's line numbers between its words (9.1.2, Autodesk's settled PAGA claims); a "class suit"
or "class lawsuit" (9.1.3, Quanta Services' 401(k) suit); and any page on a site given over to class actions,
classaction.org or topclassactions.com, however its snippet reads (9.1.5, Transformco's refrigerator complaint). Since 9.2.4
the rule reads the item's first 2,000 characters, so a caption past 500 (The Judge Group's) is read too, and so is a
final approval's class of hourly employees (Graybar's, which hides). So are a caption "on behalf of himself and all
others", or with a PDF's ')' between its words (9.3.1, Pitell v. EvergreenHealth), a securities complaint's "lead
plaintiffs" (9.3.2, Huron), an FLSA collective action's "opt-in plaintiffs" (9.3.4, Bunger v. Surge Staffing's
notice order, pending, so spared) and a suit "on behalf of a class" (9.3.5, UND v. Whelan's flight instructors), "a certified class of shareholders'
lawsuit" (9.3.6, DocuSign's) and workers who "filed a lawsuit" well after their number is given (9.3.6: Wikipedia's "In 2008
181 employees, believing they were not receiving fair working conditions, ..., filed a lawsuit against Elior"). A
settlement the court declined to approve doesn't make the item settled unless it says approval came later (9.3.5,
Little v. Unilever). A sentence saying there is no settlement isn't one
("No settlement exists", Coast Medical), and in a privacy matter (a breach, a tracking pixel, data shared without
consent, or unwanted calls and texts under the TCPA since 9.3.6, whose name's "Consumer" isn't harm: Integrity Marketing
Group's TCPA class actions, settled on undisclosed terms) "injuries", "negligence" and identity "fraud" are the data's, so its settlement hides only at \$1M+ (the
weekly file's question 12: Southern Illinois Healthcare's MyChart pixel settlement is visible again).

**Grave matters (8.32.0).** *Owner's decision (2026-10-05): a lawsuit "where someone was killed is very different from a
back wages lawsuit"; "yes, this should additionally disqualfiy and drop the employer from the site".* A matter alleging
deaths, abuse, or forced or child labour (Seriousness `grave`) is at least `serious`, whatever its kind (a single
wrongful-death suit included, which was `moderate`), keeping its citation. A family's suit alleging staff abused their
7-year-old disabled daughter is one (Fort Bend ISD's, 2024; 2026-10-08). Its answers and red flags weigh 1.5x, and the
employer is hidden on the live site. The tray names it only as "a matter of the gravest kind".

- It grades the matter `legal_severity` names, with its status, and only that one: enforcement and worker
  protection already say what kind of wrong they are. *Owner's decision.*
- A federal hospital inspection that cites it for failing to protect patients from abuse, neglect included (CMS
  tags A0115/A0145), is abuse: `serious`, `grave`, `ruled_against_or_penalised` (the regulator's finding, with no penalty
  shown), enforcement `minor`, and harm to the people served `serious` (a regulator's finding of dangerous care). Case:
  Corewell Health's Farmington Hills hospital, where seven of ten ventilated patients lacked mouth care and one developed
  maggots; it outranks the system's pending debt-collection class action (`harm_to_people`). At 60,000+ staff it lowers
  scores without hiding (2026-10-10, 31be2f). *Settled while reading; flagged for the owner*: an inspection deficiency
  with no penalty is graded as a found matter here, because it is the regulator's own finding.
- A coroner's prevention-of-future-deaths report (Regulation 28, England and Wales) addressed to the employer follows an
  inquest into a death, so it ties a death to its care: `serious` and `grave`, and harm to the people served `serious`
  (a coroner's concerns, more than one suit's allegation): Nuffield Health's response to an Essex coroner's 2026 report on
  a surgical patient at one of its hospitals (2026-10-08). *Review precedent.*
- A placement agency placing someone with a substantiated abuse record, with no abuse alleged during the placement and no
  finding against the agency, is a vetting failure: `harm_to_people`, not `grave`; an open inquiry or complaint is
  `moderate`, `alleged_or_pending`, and harm to the people served `isolated`. Case: Kreyco, a preK-12 teacher staffing
  firm (50-80 staff), which the New York Post reported in 2026 had placed a temp teacher in two New York City schools who
  had been forced out of the city's schools in 2014 over substantiated sexual misconduct with a student; the school
  investigator received a complaint and Kreyco contests it (2026-10-10, 31be2f). Abuse alleged during the placement is
  `grave` as usual. *Settled while reading; flagged for the owner* (grave would hide this small firm).
- Abuse by a contractor's staff at a service the employer hosts for its own workers, which the employer reported to the
  police itself, is a controversy, not its legal matter or harm to the people it serves: the crèche on Capgemini's
  Bengaluru campus, run by a third-party provider, where videos in July 2026 showed toddlers abused, five caregivers were
  arrested on Capgemini's complaint and India's child-rights commission opened an inquiry. Its summary states it; press
  takes it, and the legal answers stay with Capgemini's own matters (2026-10-10, 0ceac3). A finding or suit against the
  employer itself over the provider (its vetting or oversight) would be its matter, as Kreyco's. *Settled while reading;
  flagged for the owner.*
- A child's death in the care of a childcare organiser's own or affiliated childminder is a death tied to its care
  (harm to the people it serves `serious`; three such deaths at two or more sites would be `systemic`) even when no
  report gives a cause or alleges a fault, and it is stated neutrally in the audit and impact summaries. With no suit,
  charge, fine or inspection finding it sets no legal answer, as a fatality record without a citation doesn't, and
  press coverage that alleges no misconduct is a `minor` controversy at most. A death whose report names no organiser
  isn't its own. Ferm: two three-month-old babies, at affiliated childminders in Tienen (January 2025) and
  Bilzen-Hoeselt (January 2026), reported by VRT and Flemish papers with no cause given; a Kampenhout death naming no
  organiser was left out (2026-10-11, 52644d; *flagged for the owner*: whether an infant's death of unstated cause,
  possibly cot death, should lower a childcare organiser's Safety as a death an OSHA narrative puts down to natural
  causes doesn't lower a workplace's).
- Three separate serious incidents at three of a school district's campuses are harm to the people it serves
  `systemic` by the level's own words (3 or more separate serious incidents, at 2 or more sites), whatever the
  district's size, each stated as its item states it (alleged, charged, reported): Fort Bend ISD's 2024 suit
  alleging staff abused a disabled seven-year-old at one elementary school, a former teacher's 2025 arrest over a
  relationship with a middle school student, and staff leaving after an autistic boy with a broken femur lay two
  hours on the floor at another middle school. A teacher's arrest over a case elsewhere, or with no student of the
  district named, isn't counted. The abuse suit sets the legal answers (`serious`, `grave`, pending); the arrest is
  the accused's, not the district's legal matter (2026-10-11, 52644d; *flagged for the owner*: whether three
  incidents among 83 campuses and 78,000 students should read as `systemic` or `serious`).
- A fair-lending (redlining) consent order with the Justice Department or a state attorney general is `serious` by
  its amount, Seriousness `harm_to_people`, status `settled`, enforcement `significant` and product health
  `serious_problems` (an attorney general's action with a settlement of \$100,000 or more); harm to the people
  served stays `none_found`, since the harm is financial (F.N.B. Corporation, \$13.5M, 2024; 2026-10-11, 52644d;
  *flagged for the owner*: whether redlining, which alleges no deception of existing customers, should set
  product health).
- An employee's suicide at the workplace, with no item tying it to the work or alleging a fault of the employer, is
  read as a death from natural causes is: it sets neither worker protection nor safety, and the summaries leave
  it out (a headline on a Frost Bank employee's death at a San Antonio branch; 2026-10-11, 52644d; *flagged for
  the owner*).
- An armed force's firefighting-foam (PFAS) contamination is graded where each finding falls: a court's damages
  award for a contaminated drinking-water source is environment `major` and legal `serious`, `harm_to_people`,
  `ruled_against_or_penalised` (the environmental appeals court's 37 million kronor for Uppsala's water company,
  leave to appeal refused); a supreme court's holding that residents with raised PFAS in their blood suffered
  personal injury, beside their claim against the force, is harm to the people it serves `serious`, and stays
  `serious` while the injury finding covers one site (Kallinge). Soldiers' and conscripts' deaths at exercises set
  worker protection and safety, not the legal answers, with no prosecution in the evidence; an ombudsman's
  repeated criticisms are repeated citations (enforcement `significant`). A neighbouring country's force with the
  same name in the same language is a namesake (the Finnish Defence Forces' Swedish pages). Försvarsmakten
  (2026-10-11, 52644d).
- A renovation contractor's individual homeowner suits over defects or delays are customers' lawsuits over
  warranties: product health `some_problems` even beside a 4.0+ rating from 100+ verified reviews, legal `minor`
  when the amounts are small, Seriousness `harm_to_people` (Camif Habitat; 2026-10-11, 52644d; *flagged for the
  owner*: whether three small suits in about 20 years should cost a builder its `strong_reputation`).
- A Superfund site from the employer's own past operations, where the regulator's profile states contaminated
  groundwater and homes needing vapour mitigation, is a regulator's finding of serious damage: environment `major`
  at any age (General Mills' Minneapolis research site, waste disposal 1947 to 1962; 2026-10-11, 52644d; *flagged
  for the owner*: whether a 60-year-old site should still be `major`).
- Deaths at a supplier's factory are the supplier's workers': they are stated in the summaries and count as a
  controversy, but set neither worker protection, safety nor harm to the people served. A training programme the
  employer runs for supply-chain workers and community women counts under Customers Empowered and Reach by its
  counted participants (Gap Inc.: the 2010 Bangladesh fire, P.A.C.E.; 2026-10-11, 52644d; *flagged for the owner*).
- A hospital system's harm is `systemic` on three separate serious matters at two or more sites even when two are
  pending suits: Grady Health System's 2025 suit and arrest over a patient's sexual assault and death in its
  hospital, the 2026 suit over a 15-year-old who died waiting for its ambulance, and its 2016 EMTALA settlement
  (a regulator's finding). Two death matters at one hospital with nothing else stay `serious` (the Americare
  line; GBMC HealthCare). (2026-10-11, 52644d; *flagged for the owner*.)
- A certification body's complaints panel isn't a regulator: complaints it upholds about community consent set
  harm to the people served `isolated`, not `serious`, with no suit or regulator's finding (Golden
  Agri-Resources and the RSPO and HCSA panels; 2026-10-11, 52644d). Executives of its subsidiary convicted of
  bribery done for the subsidiary are the group's criminal resolution where the evidence ties it to the group (the
  First Quantum line).
- A top court's ruling that the employer's negligence exposed a worker to asbestos and is liable for the
  resulting death is `serious`, `grave`, `ruled_against_or_penalised`, and sets worker protection `serious` and
  safety `serious_concerns`, at any age (Sienkiewicz v Greif (UK) Ltd, UK Supreme Court 2011; 2026-10-11, 52644d).
- Deception about the safety of a product tied to injuries and deaths is `grave`, as Boeing's 737 MAX: Merck's 2011
  misdemeanor plea over its Vioxx promotion, whose \$950M resolution covered false statements about the drug's
  cardiovascular safety, beside 27,000 injury and death suits (2026-10-06). A plea over destroying records, with no death
  in that matter, stays `deliberate_wrongdoing` (Fresenius Kabi). *Review precedent; flagged for the owner (it hides
  Merck on the live site).*
- Of two `serious` matters, or two `severe` ones, the legal answers name the one about a death, whenever it happened
  (Toyota's 2014 DPA over unintended acceleration, tied to fatal crashes, over Hino Motors' 2025 plea; Veolia ES
  Sheffield's 2016 plea after a welder's death over Veolia's \$53M Flint settlement, 2026-10-08): no question but
  ownership has a time window (section 2.1). ThedaCare's 2013 suit over a resident with dementia who died locked out
  of its assisted living in the cold outranks its ERISA settlement; Kokosing's 2015 OSHA settlement after the I-75
  overpass death outranks its 2026 \$17.5M False Claims Act settlement, which stays in enforcement; so do Victaulic's
  2010 and Sonoco's 2012 citations after workers' deaths, and the fatality penalty of DNV's subsidiary. *Review
  precedent, corrected 2026-10-06: the first readings had applied a ten-year window the rules dropped on 2026-10-03.*
  A fatality inspection whose citation was deleted sets no legal matter (Faith Technologies' 2010 Green Bay inspection,
  as Lineage); the death still counts for safety and worker protection.
  An OSHA fatality page naming a staffing brand exactly, with the temp-help NAICS code (561320) and a site in a region
  where the firm has a branch, is read as the firm's own even when its mailing address isn't the headquarters: a 2015
  grain-engulfment death at a Friona, Texas site (inspection 1016288, one serious citation deleted in an informal
  settlement) counts for Elwood Staffing's safety and worker protection, with its legal answers left on its other
  matters (2026-10-11, 932601; *flagged for the owner*: the page's mailing address is Bayou Vista, Texas, so a
  namesake isn't ruled out).
  Among matters at the same level with no death, the kind decides (2026-10-08: Grupo Mateus' legal answer moved from Brazil's
  federal tax notices over ICMS credits, `technical`, to the Maranhão prosecutor's pending suit over sealed emergency exits
  at 41 of its stores, `harm_to_people`; Natera's from Guardant's \$292.5M false-advertising verdict, a business dispute, to
  the DOJ's \$11.4M False Claims Act settlement, `deliberate_wrongdoing`; both now hide): Baptist Memorial's settled FLSA collective action for
  EMS staff's unpaid overtime (Ellis, approved 2021, `harm_to_people`) outranks its \$420,566 FCRA background-check class
  settlement (`technical`), so the answer was re-cited and the employer hides under the class-action rule; Jabil's
  settled wage class and PAGA action outranks a pending one (2026-10-07).
- A suit accusing it of misleading consumers about child labour on its suppliers' farms is `harm_to_people`, not
  `grave`: the deception is the employer's, the labour its suppliers'. Its supply chain still makes core-business `harm`
  `significant` and its sourcing claims `significant` impact washing (Lindt's 2026 International Rights Advocates suit,
  2026-10-06). One supplier's child-labour fine makes it `minor`: Mar-Jac Poultry's \$385,000 (2025), one of Chick-fil-A's
  main chicken suppliers, reported by Investigate Midwest (2026-10-06). A suit accusing it of benefiting from forced labour itself is `grave`: Xu Lun v.
  Milwaukee Tool (2024), by a former prisoner who says he made its gloves in Chishan Prison (2026-10-06). A recall
  after one reported injury is `serious` harm to the people served (Milwaukee Tool's 2025 chainsaw recall).
- Pets hurt in the employer's care are harm to the customers who brought them, scoped as people's injuries are, and an
  animal's death isn't a death for `grave` or the hide rules: Pet Supplies Plus's groomers (a 2022 Texas criminal
  investigation after a dog nearly died, 2012 neglect charges in Brooklyn) are `isolated`; a whistleblower's report to
  PETA of sick and dead animals arriving from its supplier is a controversy (`minor`), not harm to customers
  (2026-10-10, 1d914e).
- A labour regulator's finding of child-labour violations at the employer's own sites is child labour, `grave`,
  `ruled_against_or_penalised`, whatever the fine (unstated here), and it outranks a `serious` matter of
  `harm_to_people`. US law counts letting minors run hazardous machinery as oppressive child labour. Case: the US Labor
  Department's 2022 finding that four of Ridley's Family Markets' Idaho stores let minors run a power-driven baler and
  compactor, which outranks the DOJ's opioid-dispensing suit. Worker protection is `notable`; at 100+ staff the finding
  lowers scores and doesn't hide (2026-10-10, 27f644). *Open question for the owner*: hazardous-machinery violations
  with no one hurt might instead be `harm_to_people`, since for an employer under 100 staff `grave` hides it.
- Safety violations a regulator fined, with no one shown hurt, are `harm_to_people`, not `grave`: the FDA's blood-safety
  fines of the American Red Cross, after which it found no evidence patients were endangered. A worker's death in the
  matter makes it `grave` whatever its kind (Airgas's fatal Cantonment explosion, fined \$12,471). A regulator's penalty
  for failing to report a product defect that hurt people is `harm_to_people`, not `technical`: the CPSC's \$1M penalty
  on Brunswick over bicycle forks that injured 31 riders. *Review precedent (2026-10-05).*
- A UK council's workplace-safety prosecution follows the fine rule in the `severe` row above (UK safety enforcement is
  criminal by design): Superdrug's 2012 guilty plea to two offences after an employee fell on a store staircase, £8,000,
  is `minor`, Seriousness `harm_to_people`, status `ruled_against_or_penalised`, enforcement `minor`, worker protection
  `minor` (2026-10-10, 15a740; an earlier bullet here calling it `severe` contradicted the 2026-10-07 rule and was withdrawn).
- So does a French correctional court's (*tribunal correctionnel*) fine for commercial-code offences, which France
  prosecutes criminally by design: Carrefour's \$2.69M at Evry for false advertising, selling below cost and collusion
  with suppliers is `serious` by its amount, Seriousness `deliberate_wrongdoing` (the collusion), status
  `ruled_against_or_penalised`, enforcement `significant`, not `severe` (2026-10-10, 0ceac3; first graded `severe` and
  corrected).
- A wholly owned subsidiary's guilty plea is the group's criminal resolution (`severe`, `criminal_conviction`), whatever
  the claim check says about the entity: NextEra's ESI Energy, 2022, for killing eagles at its wind farms. An
  environmental crime with no person harmed is `harm_to_people` (in full), not `technical`: the Seriousness meter has no
  category for wildlife or the environment. *Review precedent (2026-10-06).*
- A criminal court's conviction of a wholly owned subsidiary's managers for an environmental crime, with the subsidiary
  ordered to pay, is the group's criminal resolution too (`severe`, `criminal_conviction`, enforcement `severe`,
  Seriousness `harm_to_people`), and the court's finding of a contaminated drinking-water reserve is environment
  `major`: a Seville court gave three managers of Cobre Las Cruces about a year in prison for contaminating an
  aquifer and ordered the mine to pay about EUR 300,000, while First Quantum Minerals wholly owned it. Its later
  agreement to sell the mine doesn't move the record (the HP line: a resolution reached while it owned the unit stays
  with the parent). The summary says whose managers they were (2026-10-11, 52644d; *flagged for the owner*: whether
  managers' convictions at one subsidiary mine should set the whole group's legal answers to `severe`).
- A regulator's penalty that a court later set aside sets no level: the matter is stated in the summary with its
  outcome, and legal and enforcement rest on the matters that stood (Grant Thornton: a bank regulator's 2006 penalty
  vacated on appeal in 2008; its SEC and audit-regulator penalties of 2015 and 2017 carry `significant`; 2026-10-11,
  52644d). A member firm of an accounting network is graded as its own country's firm, never by another member's
  record (the Forvis Mazars line).
- A cartel fine upheld by the EU's top court is legal `serious` with `deliberate_wrongdoing` and enforcement
  `significant` at any size of company (Groupe Roullier: nearly 60 million euros, animal feed phosphates, upheld
  2017). A criminal court's fine is graded by its amount like any penalty: a 10,000 euro fine for exceeding emission
  limits and a 40,000 euro fine over a worker trapped in a silo are `minor` for workers and no more for legal. A
  regional authority's order to clean up polluted land is a regulator's finding while the employer contests it in
  court: environment `major`, and harm `serious` when residents' homes stand on the land (the prefect's 2026 order
  at Tonnay-Charente; 2026-10-11, 52644d; *flagged for the owner*: whether a contested order should wait for the court).
- A security firm's own commentary on other organisations' breaches (its newsroom, threat reports) isn't its breach:
  list those items under `notme` or leave them uncited. A vendor's breach that exposed the firm's own employees'
  data is `minor` (GuidePoint Security: a benefits vendor's file-transfer flaw, 2023; 2026-10-11, 52644d).
- A company a private equity firm formed by combining businesses takes its history from its formation
  (`under_2_years`) and `private_equity_rollup`, and its record starts there. Selling surveillance, signals and
  targeting systems to armed forces and intelligence agencies is `military_or_defence` with
  `forces_or_intelligence` and harmful business `core` (GRVTY, formed 2025; hidden on the live site; 2026-10-11, 52644d).
- A regulator's case against a client that used an expert network sets no legal or enforcement answer for the
  network; a newspaper's report of the regulator's criticism of it is a controversy, `minor` (Guidepoint:
  Massachusetts' 2011 insider-trading case against a hedge fund). An appeals court reviving one employee's
  retaliation claim that cites her complaint about the chief executive's conduct was read as leadership
  `serious_concerns` by the line on allegations naming a current leader (*flagged for the owner*: one complaint, outcome
  unknown). A modern slavery statement earns the supply-chain Bronze only when its item shows actions taken; one
  whose item shows only its reporting policy earns none (2026-10-11, 52644d).
- A public health agency's outbreak finding linked to food bought in a grocer's stores, with the recall after the
  illnesses, is harm `serious` and product health `serious_problems` at any age; a later precautionary recall with no
  illness tied to its goods adds nothing (Hannaford: the CDC's 2011 Salmonella finding, 20 cases in seven states;
  2026-10-11, 52644d; *flagged for the owner*: whether a 15-year-old outbreak with no deaths should still hold both).
  OSHA citing the same hazard at two sites in consecutive years, settled together under $100,000, is enforcement
  `minor`, not repeated citations.
- One site's bargaining unit doesn't earn the whole employer `unionised`: about 250 distribution-centre workers of
  27,000 staff, in a 2018 item, leave the tag off and the summary may name the unit (Hannaford), as a foreign
  unit's Great Place to Work list doesn't earn the group's tag. Give the tag when an item shows a collective
  agreement covering a main body of its staff (its store workers, its nurses, its teachers) or a sector agreement
  that covers them all (2026-10-11, 52644d; *flagged for the owner*).
- Bystanders killed by a contractor's truck hauling the employer's goods set harm `serious` when the survivors' suit
  names the employer and its own trucking arm: it is its delivery operation, not someone else's act; the suit also
  stays in the legal answers (H-E-B: four people killed in 2025, suit pending; 2026-10-11, 52644d; *flagged for the
  owner*: whether this should wait for a ruling). A contract worker's death at a foreign subsidiary's store through
  coworkers' alleged act, under a prosecutor's investigation with no charge naming the company, is a controversy
  only. A grocer's USDA grant of inspection for its own food plant is "a regulator's registration" for Essential
  Needs Silver when food retail is its main work (*flagged for the owner*).
- A staff member's crime on its premises against someone who isn't in its care sets the legal answers when the
  victim sues the employer (`serious`, `grave`), but not harm to the people served
  (Halifax Health: a nurse's 2024 conviction, the victim's 2026 suit; 2026-10-11, 52644d; *flagged for the owner*). A
  corporate integrity agreement with the health department's inspector general is a compliance agreement:
  enforcement `significant`, not a monitor imposed. A public hospital district's community benefit figure in its
  filed annual financial report counts for Serving the Most Vulnerable as Schedule H does, though that section of
  the report is marked unaudited (*flagged for the owner*).
- A US Attorney's agreement that "resolves potential criminal liability" for a payment and a compliance period,
  with prosecution on breach, is a non-prosecution agreement in substance though the release doesn't name it one:
  legal `severe`, `criminal_conviction`, enforcement `severe` (Health Connect America: $4.6M over Medicaid billing
  for children's services not provided, five years of oversight, 2023; 2026-10-11, 52644d; *flagged for the owner*:
  no charge was filed and no admission is stated). Billing its main payer for services not provided is product
  health `serious_problems`; with no client reported hurt, harm stays `none`.
- An OSHA accident or inspection page that a search returns without its establishment's name sets nothing and goes
  on `notme`, however well the work fits (Hanson Professional Services: a bridge inspector's 2023 death, "an
  engineering services firm"; three further searches found no name; 2026-10-11, 52644d; *flagged for the owner*).
  Other firms' OSHA pages a search brings in go on `notme` too, or the code rules read their fatality inspections as
  the employer's. A complaint OSHA closed without inspecting ("Scope: No Insp/Process Inactive") is no record.
- A competition regulator's cartel fine for fixing the prices charged to its own customers is product health
  `serious_problems`, by the line on a regulator's action over harming customers (Hays: the UK regulator's 2009
  fine for fixing recruitment fees, £5.88M after appeal; Groupe Roullier's feed-phosphates fine re-read the same
  way; 2026-10-11, 52644d). A settlement in another currency is read in US dollars for the worker ladder, as
  Eiffage's euros were: A$1.325M for casual coal miners is under $1M, `notable`. A recruiter's home-country
  operating company that carries the group's own name is graded as the group (Hays Specialist Recruitment, as Robert
  Half Limited). Headcount cut by 10% or more in three successive years is layoffs `repeated_or_mass` even when the
  company calls it attrition and performance management.
- A wrongful-death suit over a shooting at a charter school that also names the authorising district, and that the
  district settled, is the district's legal matter (`serious`, `grave`, settled); it doesn't count toward harm to the
  people served when the shooters were other students (Douglas County School District, Colorado; 2026-10-11,
  52644d). When one name covers several districts, the ads' own site, school names and NCES number decide which is
  graded, and the others' items go on `notme`. A voter-approved school bond with named projects is Future Impact
  `silver` (a funded capital project); a published salary schedule for its teachers is Executive Pay `silver`, and
  `platinum` needs every job class (*both flagged for the owner*).
- Citations still standing on a fatality inspection are the named legal matter ahead of larger business-dispute
  settlements, by the deaths-first line (Eaton: electrocutions in 2013 and 2017, $7,000 and $34,870, over a $500M
  antitrust settlement and a $147M trade-secrets one). A regulator's decades-old warning naming the employer as
  maker of a part tied to a reported death is harm `serious` at any age (its 1975 bat grips; *flagged for the
  owner*). A groundwater consent order with private wells affected is environment `major` though its off-site goals
  were later met (Kearney, Nebraska, 2012; 2026-10-11, 52644d).
- A staffing agency whose own pages say it specialises in recruiting workers abroad to move for hands-on jobs is
  `private_or_cross_border`: its ad titles show the work, not where the workers come from (Absolute Jobs, Belgium;
  *flagged for the owner*). A takeover of its holding company undone inside the three-year window is still
  `bought_by_another_company`. When `next` hands out a branch key whose jobs were renamed to a brand key (no jobs
  left under it in the search index), the brand key is the one to grade and the branch is dropped (2026-10-11, 52644d).
- Until the owner answers the False Claims question (section on open questions), a hospital's or a pharmacy's
  settlement over what it billed Medicare or Medicaid is product health `some_problems` by the DCH line (the payer
  isn't the people it serves, no patient deceived), and enforcement `significant`: Eisenhower Health's $8M over cost
  reports (2005), Halifax Health's $85M under the physician referral law (2014) and H-E-B's $12M Medicaid
  prescription overcharges (2014) are read alike. It is `serious_problems` where the government is its main customer
  or the people it serves went without the service billed (Health Connect America: Medicaid billed for children's
  services not provided). A state health department's immediate-jeopardy document naming the hospital is a
  regulator's finding about harm to the people it serves, `serious`, even when the item doesn't describe the event
  (Eisenhower Health, 2018; *flagged for the owner*). A referee's or judge's finding that it retaliated against a
  staff member, with $1 million or more awarded, is legal `serious`, `deliberate_wrongdoing`, ruled against, and
  worker protection `serious` (2026-10-11, 52644d).
- A guilty plea to product-safety charges that the court fines "without conviction" is graded by its fine like a
  regulator's penalty, not as a criminal resolution (Electrolux Home Products, Victoria: A$55,000, 2026). Work-related
  deaths counted in the employer's own sustainability report are its workers' deaths: worker protection `serious`,
  safety `serious_concerns`, though no regulator's record names them (three in 2019 and 2020; *flagged for the
  owner*: this counts against a company for reporting them). A multiemployer pension fund's withdrawal-liability
  award upheld by a court is a worker matter at its amount. A news item on a death suit that doesn't name the
  defendants goes on `notme`, as the unnamed OSHA page does (2026-10-11, 52644d).
- A franchisor whose stores are all franchisees' is graded as the network when the ads are the stores' jobs (the
  Elements Massage line): a regulator's penalties on named franchisees are stated as theirs and set no level, while
  penalties on the franchisor or its subsidiaries do (Harvey Norman: a court's A$35M penalty in 2026 over its
  interest-free advertising, legal `serious`, product health `serious_problems`). A judge citing a current
  leader's public comments as a reason for a higher company penalty is leadership `some_concerns`, not a finding
  against the leader. Keeping a lawful wage subsidy after record profits, though widely criticised, isn't alleged
  misconduct and sets no press level on its own. A modern slavery statement that counts its supplier audits for
  the year is supply-chain Silver by the level's words, however few (six; *flagged for the owner*; 2026-10-11, 52644d).
- A health privacy regulator's settlement of $100,000 to under $1 million over a security failure the employer
  itself reported is legal `moderate`, enforcement `significant`, breach by the number of people, and product health
  `some_problems`: a compliance failure, not deception of its customers (HealthFitness: $227,816 and a two-year
  corrective plan, 2025; 2026-10-11, 52644d; *flagged for the owner*: the general line on a regulator's action over
  harming customers would make it `serious_problems`). A student newspaper's report of staff dismissed without
  warning, with no complaint, suit or finding after it, is a `minor` controversy and no worker-protection level.
- A monitor or trustee appointed to oversee a divestiture under a merger order isn't "a monitor imposed":
  enforcement stays `significant` (Hearst: the FTC's 2001 case, a $4M civil penalty, $19M disgorged, a drug database
  divested; it is the named legal matter as a government antitrust action, and product health `serious_problems`
  at any age). A media group's own news stories about other people's deaths, abuse cases and settlements go on
  `notme`, as do its founder's separate foundations. A pedestrian seriously injured by a carrier delivering its
  newspapers is harm `serious` once a court holds the carrier's employee status triable (*flagged for the owner*).
  A division president's resignation after reports of misconduct, carried by national outlets, is press `major`
  and leaves leadership `steady` when the group's chief executive is unchanged. A diversified media and information
  group whose own description leads with media is `media_or_entertainment` (2026-10-11, 52644d).
- A penalty tracker's row attributing a regulator's cartel fine to the employer carries the legal and enforcement
  levels when the regulator's own release is in the evidence but its stored text stops before the employer's name:
  cite the tracker row (Hellmann Worldwide Logistics: the European Commission's 2012 freight-forwarding cartel,
  about $5.7M; product health `serious_problems`, as for Hays). A subsidiary's workplace-safety conviction with no
  death is graded by its fine (A$100,000 after a forklift broke a worker's leg), and safety penalties in two
  countries add up for the worker ladder. Cost-saving job cuts the employer confirms, with no number and no loss
  shown, are layoffs `small` and finances `uncertain` by the level's "budget cuts" (*flagged for the owner*;
  2026-10-11, 52644d).
- An overtime case filed as a collective action that ends in a small judgment for its named plaintiffs is worker
  protection `notable` and one matter toward the pattern (Heartland Dental: about $28,000 for three office managers,
  2017). A free-care day earns Serving the Most Vulnerable only when an item says whom it is for: "free dental care
  to 6,364 patients" alone doesn't (2026-10-11, 52644d).
- A suit against a subsidiary later sold as a legal entity stays with that entity when an item shows the sale: it
  goes on `notme` (Heidelberger Druckmaschinen: its former US web-press unit, sold in 2004). A machinery maker that
  takes a first defence project and sets up a drone joint venture is harmful business `ties` from the item naming
  the defence line, at any share; not `core` while printing equipment is its main business (2025-26; *flagged for
  the owner*). A small full-year profit beside a quarterly loss, a cancelled dividend and a savings programme is
  finances `uncertain` (2026-10-11, 52644d).
- A wrongful-death suit naming both a county and its hospital subsidiary, settled by the county alone, is the
  subsidiary's legal matter too when its staff's care is what the suit alleges (Hennepin Healthcare: a 2022 jail
  death, $3.4M in 2024; with a pending detainee-suicide suit and the FDA's 2021 finding on its sedation research,
  harm `systemic` by the Grady line; *flagged for the owner*). Programme closures, layoffs and frozen retirement
  contributions made under a stated financial crisis are finances `distressed`, even after a rescue deal is
  announced with no terms in the evidence. A parent government removing the whole board to govern directly is
  leadership `some_concerns`; allegations against the removed board aren't about a current leader. A county's
  subsidiary hospital corporation that also files a Form 990 is `public_or_government`, and its own IRS record
  still earns Philanthropy Gold (2026-10-11, 52644d).
- A private-equity firm's minority stake of under 20% in a listed company, with board seats, leaves ownership
  changes `stable`; the board and executive changes that follow count under leadership (Henry Schein: KKR, 2025;
  *flagged for the owner*). A distributor named in the national opioid litigation that has settled counties' suits
  is harm `systemic` by the nationwide line even where it states opioids are a negligible share of sales (*flagged
  for the owner*). An FTC consent order over a subsidiary's false security claims to its customers is product
  health `serious_problems` ($250,000, 2016). A Violation Tracker page listing an environment-related offence group
  with no legible amount is a resolved environmental row, `significant`. A distributor of dental and medical
  supplies to practitioners is `health_tech_or_services`, earns no Essential Needs medal and takes `helped: none`
  (2026-10-11, 52644d).
- A suit against an employer's earlier legal form in its founding state is its own when other items show that
  name and that state for the company; the summary says what the link rests on (HighLevel: a 2021 TCPA class action
  against "HighLevel LLC" in Oregon, known from a docket listing, `serious` and pending by the class-action line;
  *flagged for the owner*). A customer's class action over how the customer used the employer's messaging tool is
  the customer's matter: `notme`. Job cuts known only from a staff review, with no number and no announcement, are
  layoffs `small`, stated as a reviewer's account (*flagged for the owner*). A private-equity firm's minority growth
  investment stays `private_equity_rollup` by the Wipfli precedent until the owner answers question 14 (2026-10-11,
  52644d).
- Among a lender's `serious` matters, a government fair-lending settlement is the named one over a larger
  loan-underwriting settlement with no admission, as the graver kind, and it sets product health `serious_problems`
  (Hilltop Holdings: PrimeLending's $2M with the Justice Department, 2010, over rates charged to Black borrowers). A
  court fight inside the controlling family over its stake, with the founder off the board, is leadership
  `some_concerns` and a `minor` controversy when one national outlet reports it. A headline's victim count for a
  mass hacking campaign isn't the employer's breach size. A listed financial holding company that names banking as
  its primary line is `bank_or_credit_union`, though its mortgage and broker-dealer arms place most of the ads
  (2026-10-11, 52644d).
- A law firm that combines with a much smaller firm and keeps its own leadership is the buyer: ownership changes
  `stable`, the merger stated in the summary, and the smaller firm's record read as a predecessor's (Hogan Lovells
  and Cadwalader, 2026). A law firm's own pro bono filings and proposed settlements for its clients go on `notme`,
  except the item cited for a Human Rights medal. Undated small redundancy rounds in separate practice groups count
  as separate rounds toward layoffs `repeated_or_mass` (*flagged for the owner*; 2026-10-11, 52644d).
- A sport's governing club that fines its own licensed jockeys and trainers is acting as a regulator: those fines
  are the other party's and go on `notme`, as a government's prosecutions do (Hong Kong Jockey Club). An employee
  convicted of taking bribes and of false expense claims to the employer is the employee's crime: stated in the
  summary, no legal or enforcement level. A gambling operator's surplus paid to its own charities trust is
  Philanthropy Gold by the giving clause, cited to the item stating the share; the trust's beneficiaries aren't
  people helped. An IT failure that voided some customers' bets on three races is product health `some_problems`,
  below a failure that halted operations (2026-10-11, 52644d).
- A False Claims settlement over a safety product the employer allegedly knew was defective is product health
  `serious_problems` and `deliberate_wrongdoing`; it is `grave` and a harm level only when an item ties an injury
  or death to its product (Hexcel: $15M in 2007 over ballistic fabric for bullet-resistant vests, liability denied).
  A state's natural-resource-damages suit over groundwater at a former plant, settled with no amount stated and no
  drinking water shown affected, is environment `significant` (2026-10-11, 52644d).
- A travel staffing firm's travellers are its employees, so a headcount that includes them sets its size; a
  multi-year fall in that headcount is fewer assignments, not layoffs, without an item saying staff were cut (Host
  Healthcare). The share of a wage settlement allocated to the state under a private-attorneys statute is part of
  the settlement, not a regulator's penalty: enforcement stays `none_found` (2026-10-11, 52644d).
- Meals donated per purchase through a food charity aren't "a stated amount of money": no Philanthropy Bronze
  without a dated sum (Hot Topic's BoxLunch). An air regulator's consumer-products penalty is environment
  `significant`, as a product-registration penalty is ($5,600). A breach-notification service's count of accounts
  sets the breach level (56.9 million: `major`) while the class actions over it are pending (2026-10-11, 52644d).
- A lawsuit-tracker page that shows the employer's name beside another party's breach headline sets no breach
  level (Hormel Foods). A recall that food-safety officials tie to an outbreak is harm `serious` and product health
  `serious_problems` for the processor (Jennie-O's 2018 ground turkey, the Hannaford line). An estate's death suit
  that ended in summary judgment for the employer is stated and not counted. Layoffs follow the share of staff
  when it is known: 385 jobs of 20,000 is `small`, under the 5% line. A branded food company whose own filing says
  it remains a meat processor is `consumer_products`, `meat_or_commodity_agri` (2026-10-11, 52644d).
- A vendor's own advisory for a critical flaw in its product, with no exploitation reported, isn't a breach and
  sets no product-health level (Illumio, 2023). A PAGA representative action settled for $85,000 is legal `serious`
  by the representative-action line and worker protection `minor` by its amount (*flagged for the owner*;
  2026-10-11, 52644d).
- A state education agency replacing a district's elected board and superintendent with its own is enforcement
  `severe`: a sanction beyond money, stronger than a monitor (Houston ISD, 2023; *flagged for the owner*). An
  official convicted of taking bribes from a vendor is the official's crime even when several officials took
  payments: stated, a `minor` controversy, no legal level. A state finding that its special education overhaul broke
  federal requirements is product health `serious_problems`. A district's state report card giving outcomes for
  100,000 or more students is Customers Empowered Titanium by the level's words; public school districts are not
  given Civic Infrastructure (2026-10-11, 52644d).
- A breach notice or safety penalty filed under a bare name the employer shares ("Huron, Inc.") belongs to
  whichever company other items show uses that legal name: here a Michigan parts maker, so both go on `notme`
  (Huron Consulting Group). Where a class action and a regulator's penalty cover the same conduct, severity follows
  the larger sum and status the regulator's penalty. A sector joint committee's page that doesn't name the employer
  earns no `unionised` tag (i-mens). A home care association (home nursing, family care, cleaning help) is
  `home_or_disability_care`, and its Belgian register record earns Philanthropy Gold as Ferm's did (2026-10-11, 52644d).
- A chief executive replaced with immediate effect within two years of a private-equity buyout is leadership
  `some_concerns`, not a planned succession (IDnow, 2026). An identity verification and fraud prevention platform
  for regulated businesses is `software_or_internet` with product purpose `serves_public_services`, read as the
  rubric's cybersecurity (*flagged for the owner*; 2026-10-11, 52644d).
- Managers jailed for an environmental crime at its plant, with no item showing the company charged or ordered to
  pay, are stated in the summary and set no criminal resolution: the First Quantum line needs the company's own
  order (Huntsman: Port Arthur, 2002; *flagged for the owner*). A contractor's worker killed in an explosion at its
  plant is worker protection `serious` and safety `serious_concerns` at any age, with no legal matter when OSHA's
  record shows no citation. A chemical supplier's settlement over PFAS that a customer's mill discharged is an
  environmental legal matter, not harm to the people it serves (2026-10-11, 52644d).
- Staff laid off when a government order closed its sites in 2020 count at their number like any layoff: 3,137 at a
  gym chain is `repeated_or_mass` (In-Shape Health Clubs; *flagged for the owner*). A bankruptcy resolved by a sale
  as a going concern leaves finances `stable`. County prosecutors' settlement over deceptive membership promotions
  ($23M restitution, $3M fines, a five-year order) is legal `serious`, enforcement `significant` and product health
  `serious_problems`; the harm was financial, so harm to the people served stays `none_found`. Money its yearly
  campaign raises with its members for named charities is Philanthropy Bronze (2026-10-11, 52644d).
- A consent decree requiring an independent audit of a compliance system is enforcement `significant`, not a monitor
  (Ingredion: a Clean Air Act decree with a $1,139,600 penalty, 2023: environment `major`, legal `serious`). A
  confirmed malware attack with no data shown taken is a `minor` breach. Two firefighters hospitalised with minor
  injuries at a fire at its plant are harm `isolated` by the first-responders line (*flagged for the owner*). A corn
  refiner selling starches and sweeteners to food makers is `consumer_products`, `meat_or_commodity_agri`, with no
  Essential Needs medal (2026-10-11, 52644d).
- An employer whose named company is in creditors' voluntary liquidation is finances `closing`, cited to the
  register's insolvency page, even where a newer company of nearly the same name carries on the brand; the summary
  states both and characterises neither (Insite Public Practice Recruitment Limited, 2025). Ads still placed under
  the liquidated company's name are postings `minor_doubts`; a business moved to a new company held by the same
  people leaves ownership changes `stable`; directors leaving weeks before the liquidation are leadership
  `some_concerns` (2026-10-11, 52644d).
- An IT services firm that also sells staffing and places contractors at client sites is `it_services_or_consulting`
  when its own description and outside profiles lead with IT services (Intelliswift; *flagged for the owner*: its
  ads here are contract placements). A settlement document a search returns with no party named sets no amount for
  the employer's case and goes on `notme`. After a takeover that splits a group, a former subsidiary's filed
  accounts are a sister company's, not its own: governance `named`, not `reports` (2026-10-11, 52644d).
- A newspaper's passing "employee-owned" doesn't earn Worker Ownership Platinum where other items show funds holding
  large stakes: an equity plan for every full-time employee beside three private equity investors is Silver, with no
  `employee_owned` tag (Integrity Marketing Group). The FTC's cease-and-desist demand to a unit over income claims
  to recruits, with no penalty, is enforcement `minor`. An insurance marketing organisation that distributes
  carriers' life and health products is `insurer`, `broker_or_services`; selling Medicare plans to seniors isn't
  Serving the Most Vulnerable on its own (2026-10-11, 52644d).
- A wholly owned subsidiary's safety conviction over a worker's death follows the group though it predates the
  purchase, since the legal entity came with its record (Iberdrola: ScottishPower's 2006 conviction over a linesman
  electrocuted in 2003, bought 2007: legal and enforcement `severe`, `criminal_conviction`; its 2010 plea over a
  member of the public killed by a fallen cable is harm `serious`; *flagged for the owner*). A regulator's fine
  annulled by a court sets no level, and one still in litigation is stated only. An integrated grid and renewables
  group is `utility`, and its own "supplies energy to N people" is the people-helped count (2026-10-11, 52644d).
- A regulator's settled charge against the current chief executive personally, for lapses in insider-trading
  controls, is leadership `serious_concerns` by the line on a current leader (Infosys, 2024; *flagged for the
  owner*: a small sum for a controls lapse). Trainees dismissed for failing assessments count as layoff rounds. One
  reading serves two keys of the same employer: the main key takes the answer from the same evidence, and a renames
  line moves the other key's ads to it. A professional employer organisation is `business_services` graded on its
  own record: it is a party to a client's workers' class action when the settlement names it, and a client's suit
  that mentions it only as payroll vendor goes on `notme` (Insperity) (2026-10-11, 52644d).
- A fund manager's settled regulator order over market timing, however large, is legal `serious` and
  `deliberate_wrongdoing`, not a court's finding of systemic wrongdoing (Invesco: $325M in 2004, $110M of it civil
  penalties); four government actions over misleading or short-changing its investors are `recurring` and product
  health `serious_problems`. A compliance consultant required by a recordkeeping order is a compliance agreement,
  not a monitor. A separately listed trust an asset manager runs under its brand is another registrant: its filings
  go on `notme`. A vendor-risk site's automated malware flag isn't a breach report (2026-10-11, 52644d).
- A plan to divest whole country businesses, reported as jobs shed, isn't layoffs: only redundancies an item shows
  count (ISS: 13 countries divested from 2018, `small` on one Swedish contract loss). National companies trading
  under the group's name, wholly owned, are graded as the group. A cleaner struck and killed at a client's site,
  with an OSHA general-duty citation, is legal `serious` and `grave`, worker protection `serious`, though no penalty
  amount is in the evidence. An integrated facility services group is `business_services`, `makers_and_places`;
  hospital meals it serves under contract are Essential Needs Bronze (*flagged for the owner*) (2026-10-11, 52644d).
- A regulator's cartel decision addressed to the employer as parent of a jointly controlled venture is its legal
  matter; with the venture's own fine unstated it is `moderate`, enforcement `significant`, and product health
  follows the venture's customers, not the parent's (Ipsen and Linnea, the European Commission, 2023; *flagged for
  the owner*). A medicine withdrawn worldwide after trial participants developed serious illness is harm `serious`,
  and product health `some_problems` when the withdrawal was voluntary (Tazverik, 2026) (2026-10-11, 52644d).
- A retail brand run by an operating subsidiary takes that subsidiary's matters that name the brand; the listed
  parent's securities suits and group-wide closures stay the parent's (Jared and Sterling Jewelers: the $175M class
  arbitration over women's pay and promotion, legal and worker protection `serious`; the regulators' $11M settlement
  over credit cards opened without consent, `deliberate_wrongdoing` and product health `serious_problems`). A store
  worker killed by the store's own security guard during an attempted robbery is a worker's death by workplace
  violence: safety `serious_concerns`, and no legal level without a suit or citation. Sworn accounts of women
  pressured into sex for advancement are read as harassment, not abuse: not `grave` (*flagged for the owner*)
  (2026-10-11, 52644d).
- An all-volunteer organisation's size is its count of active unpaid members, and the summary says they are unpaid
  (JerseySTEM: about 140). A refundable deposit to start an unpaid role is hiring `some_red_flags` by the existing
  line. A programme whose every participant belongs to a vulnerable group meets the 25% clause of Serving the Most
  Vulnerable Silver without a counted share (*flagged for the owner*). A charity running after-school education with
  volunteer instructors is `human_services_nonprofit` (2026-10-11, 52644d).
- An NGO's criminal complaint over arms exports, with no charge found, is legal `moderate` and pending; a court's
  suspension of the government's export licences is a controversy (`major` when two national outlets carry it), not
  enforcement on the maker (John Cockerill, turrets for Saudi Arabia, 2019-20) (2026-10-11, 52644d).
- Of two criminal resolutions, a safety plea over a worker's death is the named legal matter ahead of a larger fraud
  agreement, by the deaths-first line; the fraud agreement still sets enforcement and product health
  (Kimberly-Clark: its 2011 UK plea over a worker killed in a cutting machine in 2007, named over the 2025 deferred
  prosecution agreement of $40.4M on adulterated surgical gowns, which sets enforcement `severe` and product health
  `serious_problems`). A fatality-or-catastrophe inspection whose items don't say anyone died is stated as an
  inspection, never as a death. A verdict overturned on appeal sets no level. A maker of diapers, tissue and
  incontinence products is `consumer_products`, `essentials_or_outdoor`, with Essential Needs Bronze by the Essity
  precedent (2026-10-11, 52644d).
- A county's deputy killed on duty by a third party is a worker's death under the thresholds: worker protection
  `serious`, safety `serious_concerns` (Johnson County, Kansas, 2016; *flagged for the owner*). A wrongful-death
  suit over a person shot by its deputies, with dismissal refused and no outcome found, is legal `serious`, `grave`,
  pending, and harm `serious`; a shooting its prosecutor found justified sets nothing. A pandemic furlough counts as
  a layoff at its share of staff. A state consent order putting a wastewater plan in place, with no penalty, is
  `significant` for enforcement and environment. A state-appointed election commissioner isn't the county's leader.
  A government's ambulance service's count of residents covered is its people-helped line (2026-10-11, 52644d).
- An OSHA citation for not reporting a fatality in time, on the unit's own inspection page, is a citation after a
  worker's death: legal `serious`, `grave`, penalised, worker protection `serious`, safety `serious_concerns`,
  though the item shows only the reporting citation (Kleinfelder's Century Engineering, Delaware, July 2025;
  *flagged for the owner*). A private-equity-owned engineering consolidator sold from one fund to another is
  `private_equity_rollup` whatever the sale's age, by the consolidator line (2026-10-11, 52644d).
- A resident's death at an operator that later became an affiliate and brand of the employer follows the employer,
  stated in both summaries as predating the deal (Kisco Senior Living and Balfour: a resident who froze to death in
  2022, the family's 2023 suit pending: legal `serious`, `grave`; harm `serious`; *flagged for the owner*). A state
  care licence naming the employer as licensee of one home meets Essential Needs Silver's licence clause when care
  is its main work. Apartments are units, not people (2026-10-11, 52644d).
- A county revoking a hospital's stroke-receiving designation after state findings is enforcement `significant` and
  product health `serious_problems`; a 911 ambulance suspension with no reason in the evidence sets no harm level
  (KPC Global Medical Centers). A certified class action alleging its founder, still chairman, sold the company to
  the staff stock plan at an inflated price is leadership `serious_concerns`, by the line on allegations naming a
  current leader, and four such suits are `recurring`. A founder's earlier bankrupt company of a similar name is
  another entity: `notme`. A hospital group whose ads span all its hospitals is graded as the group (2026-10-11,
  52644d).
- A competition authority's fine for imposing resale prices is `deliberate_wrongdoing` and product health
  `serious_problems`, as a cartel fine on its own customers is (Kärcher: Poland's 26 million zloty, about $5.9M,
  2023; a national subsidiary under the group's name is graded as the group). A wholly owned unit making
  decontamination, water and field-camp systems for armed forces is harmful business `ties` at any share of staff
  (*flagged for the owner*: 122 of 17,000). A labour court dissolving a site's works council at a union's request is
  a `minor` controversy and no collective agreement (2026-10-11, 52644d).
- A settlement page naming the party only by a short defined name that a namesake shares goes on `notme` when a
  search can't tie it to the employer (Kurt Geiger and "Geiger"). A chief executive's warning that a tax change
  could force job cuts isn't a layoff without an item showing cuts made. A free academy taught at its headquarters
  by its own staff is its own work though it sits under its foundation; certificates for its learners aren't
  accreditation of the provider (Customers Empowered Bronze, not Gold). A foundation whose register shows donations
  received but no charitable spending doesn't show the grants Philanthropy Silver asks for (2026-10-11, 52644d).
- A federal criminal indictment of the company with no outcome in the evidence is legal `serious` and pending,
  enforcement `minor`, and not a criminal resolution; where it charges fixing the prices its own customers paid,
  product health is `serious_problems` (Kwik Chek Food Stores: a 2008 indictment over retail fuel prices; *flagged
  for the owner*). A convenience chain whose every store sells motor fuel is `fuel_tobacco_or_liquor`, with
  environment `significant` for selling road fuel as a main line (2026-10-11, 52644d).
- A national data protection authority's fine under $100,000 for breaching processing principles is legal and
  enforcement `minor`, `harm_to_people`, penalised, and not a breach (La Risorsa Umana.it: 40,000 euros, 2023). An
  Italian employment agency's ministerial authorisation and its number on the agencies' register is
  `agency_standing=vetted`; its register headcount includes temps on its payroll. A gender-equality certification
  that no item says covers pay earns no Executive Pay medal (*flagged for the owner*) (2026-10-11, 52644d).
- A customer's death during a gig platform's service, with the platform admitting responsibility and settling with
  the family, is legal `serious`, `grave`, settled, and harm `serious`; the contractor driver's conviction is the
  driver's, not the company's criminal resolution (Lalamove, Changsha, 2021; *flagged for the owner*). A market
  regulator's order to stop rate-suppressing algorithms and refund fees to a platform's contractor drivers is
  product health `serious_problems` and enforcement `significant`, not worker protection, unless a matter says they
  are its workers (*flagged for the owner*). An on-demand delivery app using contractor drivers is
  `logistics_or_transport`, `gig_or_parts_resale` (2026-10-11, 52644d).
- Pages on look-alike domains copying the employer's site go on `notme`; fake apps that stole its users' crypto are
  third parties' crimes and set nothing (Ledger). Where a class action and a regulator's fine cover the same breach,
  severity follows the class action and status the fine. Four separate cases about customer-data security, each a
  class action or a regulator's, are `recurring` (2026-10-11, 52644d).
- A separately listed affiliate in which the employer holds a minority or bare-control stake is another registrant:
  its guilty pleas and deaths go on `notme` (LG Electronics and LG Display, LG Innotek, LG Energy Solution, LG Chem;
  *flagged for the owner* for the consolidated one). Company-wide voluntary resignation schemes opened as earnings
  weaken count as layoff rounds. A product-safety penalty for knowingly not reporting fires is product health
  `serious_problems`, and with a later recall after fires and injuries, harm `serious`. Tonnes of CO2 avoided by its
  certified products, counted on a government efficiency programme's page, earn the environment medal `stewardship`
  as an EV-charging network's tonnes avoided do (*flagged for the owner*) (2026-10-11, 52644d).
- A death at a café carrying the employer's brand isn't attributed without an item naming the employer as its
  operator, by the branded-site line (Lindt & Sprüngli and the 2014 Sydney siege; *flagged for the owner*: whether a
  worker killed in an attack on the premises should count against an employer at all). Cocoa farmers counted in its
  own sourcing programme are people its training reaches (Customers Empowered Bronze and the people-helped line, by
  the Gap line). Prosecutors' fines over deceptive packaging of $100,000 or more are product health
  `serious_problems`. A premium chocolate maker is `consumer_products`, `food_and_apparel` (2026-10-11, 52644d).
- A partner's criminal conviction for an assault after a firm social event, with no claim against the firm in the
  evidence, is stated in the summary and sets no legal level, by the Halifax condition that the victim sues the
  employer (Linklaters, Munich, 2018; *flagged for the owner*). An appeal court's ruling for a former client in a
  negligence claim, damages still to be assessed, is legal `moderate`, ruled against, and product health
  `some_problems`. A breach notice a law firm filed as a client's counsel isn't its breach. Check an undated layoff
  snippet's year against a dated item before citing it (2026-10-11, 52644d).
- A guest's serious injury from a hazard on its premises, with a verdict, is harm `serious` by the level's own words
  though the employer's share of the verdict isn't stated (Loews Hotels: a fractured ankle at its Philadelphia
  hotel, 2022; *flagged for the owner*). A guest's drowning for which a jury and an appeals court cleared the hotel
  is stated and not counted. A state supreme court's ruling against it in a wage class action is the named legal
  matter over a settled one, as a ruling. A parent's filing about a sister company, and the parent's own review
  page, go on `notme`; governance is `named` when the filings are the parent's (2026-10-11, 52644d).
- A university's settled wrongful-death suit over a student-athlete is legal `serious`, `grave`, settled, and harm
  `serious`, at any age (Loyola Marymount: a 1990 death, $545,000 in 1992; *flagged for the owner*). Trustees
  withdrawing recognition of a certified faculty union, with a labour-board complaint pending, is worker protection
  `minor` and a controversy, and earns no `unionised` tag. A law school clinic's client pages and faculty media
  alerts go on `notme`, except the item cited for a Human Rights medal; a client's convictions vacated through its
  clinic are Human Rights Gold, as a law firm's civil rights win is (*flagged for the owner*). A voluntary
  civil-rights-office agreement on website accessibility is enforcement `minor` (2026-10-11, 52644d).
- A university's settlement with students over mishandled sexual-assault reports is legal `serious`, `grave`, and
  product health `some_problems`; where the assailants were other students, harm is `serious`, not `systemic`, by
  the Douglas County line (Louisiana State University: $1.9M to ten women, 2024). Sanctions by a sports association
  are a controversy, not enforcement. A hazing-death suit against it allowed to proceed, with no outcome found and
  the verdict against others, is stated and isn't the named matter. A public flagship whose ads span its campuses is
  graded as its board's system, and its system-wide enrolment is the people-helped count (2026-10-11, 52644d).
- An OSHA search-results page listing the employer's inspection among other firms' rows goes on `notme` when its own
  row shows no violations, so no code rule reads theirs as its own (MACOM). An inspection opened on a referral and
  closed with no citation shown is safety `some_concerns` and no worker-protection level. A penalty tracker's
  records whose kind the stored text doesn't state set enforcement by their sum and no worker or environment level
  (2026-10-11, 52644d).
- An employee benefit trust holding under 30% is Worker Ownership Silver, with ownership `private_company` (Lush:
  10%; *flagged for the owner*: no level's words fit exactly). Staff covered by a living-wage accreditation are
  people its Inclusive Workforce work reaches, as workers whose minimum wage was raised are. A regulator's
  enforceable undertaking with back pay is enforcement `significant`. Yearly campaigns it requires its shops to run
  for civil liberties are Human Rights Bronze. An air regulator's settlement rules out the environment medal
  (2026-10-11, 52644d).
- A differently spelled namesake that a news item misspells as the employer goes on `notme` when its dates predate
  the employer's founding (MaintainX and Tampa's MaintenX, 2015). A closed suit with no outcome in the evidence
  takes status `alleged_or_pending`, and the summary says it closed. A just-acquired subsidiary's parent's earnings
  releases go on `notme`, so no rule reads the parent's figures as its own (2026-10-11, 52644d).
- A staffing group's national subsidiary under its own legal name is graded on that country's record: the group's
  penalty-tracker page, another country's franchise breach and worldwide review pages go on `notme` (Manpower
  Servicios Integrales, Chile, by the Michael Page Belgium line). A national brand page on a local jobs site with
  the most reviews is the review source for that country's operating company (Computrabajo's "Manpower Chile", 3,848
  evaluations; *flagged for the owner*) (2026-10-11, 52644d).
- An OFCCP conciliation agreement with no admission and no back pay shown is legal, enforcement and worker
  protection `minor`, `technical` (Markon). A contractor's own bid protests, sustained or denied, aren't legal
  matters against it. A federal consultancy whose contract data puts nearly all its volume at the Defense Department
  is `military_or_defence`, `services_and_it`, `harmful=ties`, by the LMI row (2026-10-11, 52644d).
- A regulator's enforcement table whose stored text doesn't tie a penalty to the employer sets nothing (Marina Bay
  Sands). A subsidiary's parent's penalty-tracker page, annual reports and shareholder suit go on `notme`, so no
  rule reads the parent's penalties as its own. A payment to a patron who alleged staff moved his money on forged
  forms is legal `serious`, `deliberate_wrongdoing`, settled. Inquiries by prosecutors with no outcome found are a
  controversy and no enforcement level (2026-10-11, 52644d).
- When a key joins namesakes and the stored role is a minority firm's, grade the main source's employer from own
  searches, set every other firm's item aside on `notme`, and correct the prompt's role lines to one of the main
  employer's ads, keeping the original work file (Magic, Inc., 150 of the key's 157 ads; the work file had been
  researched from a London fitness-mirror maker's ad). Contractors a staffing firm counts as its workers set its
  size (2026-10-11, 52644d).
- A staffing group's national company with its own register record and site is graded on its own record, and the
  brand's worldwide review page is stated as such and never used for `nsrc` (Manpower (Belgium) NV; three local
  reviews carry the numbers, stated with their count). A temp agency's named course programme for its own temps is
  `worker_pathways=yes` and Customers Empowered Bronze (*flagged for the owner*: the item doesn't say the courses
  are free) (2026-10-11, 52644d).
- Closing a fifth of a chain's stores in bankruptcy, with staff laid off and no headcount stated, is layoffs
  `repeated_or_mass` by the share of stores (Mattress Firm, 2018; *flagged for the owner*: `significant` is the
  stricter reading). A former parent's accounting scandal and a sister company's death suit go on `notme`. A recall
  reporting collapses and no injuries, with a class settlement over the defect, is harm `isolated`. A chief
  executive leaving a week after a takeover, with an interim and a new one within six months, is leadership
  `some_concerns`. A merger challenge by a competition regulator isn't enforcement (2026-10-11, 52644d).
- A state health department's fine for failing to stop resident-on-resident sexual abuse is an abuse citation: legal
  `serious`, `grave`, penalised, whatever its amount, and it stays with the group after it sells the home
  (Masonicare: $1,590, 2014; *flagged for the owner*). Four fined care lapses at two homes with no death are harm
  `serious`, not `systemic`, and as repeated citations about its care, product health `serious_problems`. A holding
  company's own Form 990 payroll isn't the system's headcount: set those items aside when other items count the
  system's staff, or the filings rule stores the holding company's size. One unit's above-average Medicare quality
  measure earns Impact Measurement Gold though its flagship holds two stars (*flagged for the owner*) (2026-10-11,
  52644d).
- A staffing firm's statement that it is "E-Verify certified" isn't `agency_standing=vetted`: E-Verify is an
  employment-eligibility check any employer can enrol in, not a staffing licence, registration or audited
  accreditation; nor is a jobs site's "verified job source" label a trade body's (MDA Edge). An agency of about 57
  staff placing 350 ads is normal for its trade: postings `consistent` without an item showing stale or fake
  openings (2026-10-11, 52644d).
- One contractor-driver ad repeated across hundreds of markets, well beyond the area the firm says it serves, is
  postings `minor_doubts` (standing driver-pool recruitment), not a ghost job (Meals Now; *flagged for the owner*).
  Openly advertised per-order contract delivery with no start fee is hiring `normal`: it needs a claim or finding of
  misclassification to be `some_red_flags`. A catering delivery coordinator using contractor drivers is
  `logistics_or_transport`, `gig_or_parts_resale` (2026-10-11, 52644d).
- A state transport regulator's stipulated settlement with no amount shown is enforcement `minor` (MedSpeed). A wage
  class and representative action settled for under $1 million is legal `serious` by the class-action line, and
  worker protection `notable` by its amount ($640,000) (2026-10-11, 52644d).
- A renamed holding company keeps its entity's history, unlike a newly formed combination (Mauser Packaging
  Solutions, formerly BWAY). Repeat OSHA lockout citations after an amputation are worker protection `serious` and
  safety `serious_concerns`; a fatality report OSHA did not inspect sets nothing. Layoffs follow the share of staff
  when known (409 on notices of 11,000: `small`) (2026-10-11, 52644d).
- A worker's suicide that an item attributes to work pressure is a worker's death for safety (`serious_concerns`),
  stated as the item's account and with no legal level when no claim or finding followed; without that attribution
  it sets nothing, by the Frost Bank line (McKinsey, Mumbai, 2024; *flagged for the owner*). Of two criminal
  resolutions the larger deferred prosecution agreement is the named matter when neither involves a death (its 2024
  opioid agreement of $650M over its South African subsidiary's $122M one). A learning programme it designs and
  delivers through its own nonprofit arm is its own work, not giving (2026-10-11, 52644d).
- A Facebook page's public rating isn't a staff review source for `rate` and `nsrc`: it is stated in the summary
  with its count (Mestarit Henkilöstöpalvelut). A trade body's member list whose stored text stops before the
  employer's name doesn't show membership (`agency_standing=none_shown`). A safety authority's notice of a
  conviction that names no company goes on `notme`. Ads saying workers can move to client companies are a
  possibility, not a stated pathway model (`worker_pathways=no`) (2026-10-11, 52644d).
- A parent rated in the CCC range after a completed distressed debt exchange is still finances `distressed`, by the
  threshold's own wording (Medical Solutions, 2026). Two announced layoff rounds plus separate reviewers' accounts
  of later rounds are read as three, `repeated_or_mass` (*flagged for the owner*: `significant` is the stricter
  reading). A healthcare staffing firm earns no Essential Needs medal and takes `helped: none` (2026-10-11, 52644d).
- An OSHA fatality inspection is the employer's own when its establishment name and a mailing address match the
  employer's known offices (MEI Rigging & Crating: a worker killed by a forklift at a hospital site in 2012, one
  serious citation, $14,000 standing: legal `serious`, `grave`, penalised; worker protection `serious`; safety
  `serious_concerns`). A carrier's crash counts with no finding of responsibility set no harm level and are stated
  only (2026-10-11, 52644d).
- A university's applied engineering centre whose main customer is a military base, and whose work includes
  improving a weapons part, is harmful business `ties` by the research rule, and its research spending earns no
  Research medal when the weapons share can't be separated (Mercer University; *flagged for the owner*). A ruling
  that only describes a pending assault suit by a former student, with no outcome found, is stated and sets harm
  `isolated`, not `grave`. A breach under 100,000 people stays `minor` when a class action over it settles; the suit
  sets legal `serious` and product health `some_problems` (2026-10-11, 52644d).
- A health system with mixed safety grades earns Essential Needs Gold on an A at one hospital, by the line that A
  grades at some hospitals still count, and its summary states every grade (MemorialCare: A, B and a C at its
  flagship; *flagged for the owner*). A union representing the nurses at two of a system's four hospitals is a main
  body of its staff: `unionised` (*flagged for the owner*: about 13% of all staff). A unit chief's retirement after
  a leave of absence amid layoffs and a strike is leadership `some_concerns` though the system's own succession was
  orderly. An affiliate's page reporting industry-wide breach figures goes on `notme`. A rating cut citing weak
  operating results, beside three rounds of job cuts, is finances `uncertain` though the rating is still strong
  (2026-10-11, 52644d).
- A consulting engineer's work-zone crash settlement of $1 million or more is legal `serious` and harm `serious`:
  road users are the people its work serves (Michael Baker International: $13M over a 2018 crash that permanently
  injured a child, known from an insurer's coverage suit). Independent engineering awards keep product health
  `strong_reputation` beside a single injury settlement counted under legal and harm. A stale, undated
  self-description naming intelligence or security work doesn't make a harmful-business tie when the employer's
  current pages list its federal services without it: state it and flag (*flagged for the owner*). Border-barrier
  engineering is stated and not counted as a tie, the same open question as immigration-enforcement services
  (2026-10-11, 52644d).
- A docket showing only a personal-injury product-liability nature of suit, with no outcome, is harm `isolated` at
  any age and sets no legal level (Milton CAT). An equipment dealer's named technician class for its customers is
  Customers Empowered Bronze; its own trainee hiring isn't. When the two largest review pages are near-tied in count
  and fall in different bands, the most-reviews rule still picks the source and the summary gives both ratings
  (2026-10-11, 52644d).
- Staff who leave under a state vaccine mandate aren't a layoff (Mohawk Valley Health System, 180 in 2021). The
  operating hospital corporation's Form 990 loss sets finances `uncertain`; a parent's small filing doesn't. A
  nursing college the system runs earns Customers Empowered by its accreditation. A same-named body whose revenue
  exceeds the system's whole budget is another entity: `notme`. Three separate matters at more than one site make
  harm `systemic` by the Grady line even when one is a suit brought by the person who did the harm, alleging a
  discharge that should not have happened (*flagged for the owner*) (2026-10-11, 52644d).
- A business directory's profile relaying the employer's own description isn't an outside report for Essential Needs
  Gold or Platinum: the medal falls to what its own figures support, Silver (Mehiläinen: "more than a million
  customers" on a directory page). Residents' Covid-19 deaths at a care home it runs, reported by a national outlet,
  are harm `serious` without a finding, and legal stays `none_found` without a suit or penalty (*flagged for the
  owner*). When two review sites tie on count, the numbers come from one, the other is stated with its count in the
  first sentence, and sentiment sits between them (2026-10-11, 52644d).
- An energy department's penalty over an appliance's energy or water-conservation standard is product compliance
  (product health `some_problems`, enforcement by its amount), not an environmental matter (Miele: $100,000). For a
  German employer, kununu is the review source when it holds the most reviews. An ISO certificate "with the
  locations according to the annex" doesn't show a standard for all main operations unless the annex is in the item.
  A recall earns the harm-reduction medal `reduces_harm` when no injury appears anywhere in the evidence (*flagged
  for the owner*: the item doesn't say outright that no one was hurt). Three competition-authority decisions on
  resale prices in three countries are `recurring` for a group graded as one (2026-10-11, 52644d).
- A state licensing survey citing a care provider for failing to protect clients while an abuse, neglect or
  exploitation allegation was investigated, with no penalty and no finding on the allegation in the item, is graded
  as the abuse-citation lines: legal `serious`, `grave`, ruled against, enforcement `minor`, and harm `isolated`
  when it is one facility among many; the summaries say only what the survey found (Monarch, North Carolina, 2024;
  *flagged for the owner*: a procedural citation, and the harm ladder's `isolated` wording says no regulator
  finding). A care provider's type follows the line that serves most of its people: behavioural health over
  disability care here (2026-10-11, 52644d).
- A final foreign conviction of its serving chief executive for bribery done for the company is a criminal
  resolution (`criminal_conviction`, legal and enforcement `severe`, leadership `serious_concerns`), by the
  question's own words on the organisation or its leaders, even when the home country's court refuses to recognise
  it; the summary states both (MOL Group, Croatia, 2021; *flagged for the owner*; unlike Huntsman's plant managers,
  he leads the company). A fatal plant explosion with a safety authority's fine is `grave`, worker protection
  `serious` and safety `serious_concerns`. An oil company's municipal waste concession earns Essential Needs and
  Civic Infrastructure Bronze as a line of its work. A search on its initials brings in a shipping line and labour
  ministries: all `notme` (2026-10-11, 52644d).
- A French temp agency's membership of an alliance of independent agencies is a business network, not a trade body
  with a code of conduct: `agency_standing=none_shown` unless an item names its financial guarantor or its
  membership of the national staffing federation (Motiv Interim La Clayette; *flagged for the owner*: few small
  French agencies publish their guarantor). When a network site's legal notice names one agency company as its
  publisher, other agencies' ads placed under that company's name are postings `consistent` (2026-10-11, 52644d).
- A guilty plea by the same legal entity under its earlier name is its criminal resolution at any age, by the Evonik
  line (Morgan Advanced Materials, then Morgan Crucible: obstruction in 2002, its subsidiary to price fixing: legal
  and enforcement `severe`, product health `serious_problems`; *flagged for the owner*). Company restructuring
  programmes years apart, each closing sites, count as separate layoff rounds. A directory profile titled for the
  employer whose description is another firm's goes on `notme`. An annual-report site's usefulness score isn't an
  employee rating. Defence at a small share of revenue, with its armour business sold, is harmful business `ties`,
  not `defence_supply` (2026-10-11, 52644d).
- A central bank's order to a named bank or fintech to stop onboarding customers is a sanction beyond money,
  enforcement `severe`, even when temporary and issued to several firms at once; legal severity follows the fine's
  amount (Moniepoint: a five-week freeze in 2024 and a fine of about $634,000, `moderate`; *flagged for the owner*).
  A class action that claimants say they plan to file, not shown filed, is a controversy, not legal `serious`. A
  venture round led by a private-equity firm with no stated stake leaves ownership changes `stable`. A neobank on a
  microfinance licence whose main line is payments is typed by payments, as Paytm and SumUp are (2026-10-11,
  52644d).
- A hospital's debt-collection suits against its own patients, reported by national outlets and a Senate inquiry,
  are a `major` controversy stated in the summaries; they aren't its legal answer (suits it brought) nor harm to the
  people served (financial, not bodily), and debts it then wrote off aren't a count for Serving the Most Vulnerable
  or for people helped (Mosaic Life Care, 2009-2014). A health system whose main hospital holds a B earns Essential
  Needs Gold on Medicare's 4 or 5 stars at one of its certified units, with every grade stated (*flagged for the
  owner*, as for MemorialCare). Two pending patients' class actions over data sharing and a vendor's breach are
  legal `serious`, pending (2026-10-11, 52644d).
- A rating agency's securities-regulator penalties over disclosure, conflicts and recordkeeping are legal `serious`,
  enforcement `significant`, pattern `recurring`, and product health `some_problems` when none found deception of
  its own customers (Morningstar and its DBRS unit, 2021-2023). An announced future donation is a pledge until it is
  paid: no Philanthropy medal. Free online lessons with no count take Reach Bronze. A ratings and
  investment-research firm is `investment_or_financial_services`, `capital_markets_and_advice` (2026-10-11, 52644d).
- A systems integrator and reseller with cybersecurity as one line among several (data centre, cloud, AI) for mostly
  enterprise clients is `it_services_or_consulting`, `business_services`, `general_operations`;
  `serves_public_services` needs security as the main line or mainly public clients. Unlimited paid time off with no
  stated days doesn't count toward `generous` benefits, and a workplace list built on an outside firm's staff survey
  is outside audit `some` (Inc's Best Workplaces). A majority private equity investment announced days earlier is
  `private_equity_rollup` when the firm is itself buying others, though its founder's team stays in charge
  (Myriad360: One Equity Partners, October 2026; two purchases in 2026). Layoffs known only from staff reviews on
  two sites, with no number or announcement, are `small` (2026-10-11, 52644d).
- A venture firm's growth financing with no change of control leaves ownership changes `stable`, a withdrawn IPO is
  stated only, and a filed S-1 is governance `reports` even after withdrawal. An accident investigator's finding
  about a product (logging devices easy to falsify) that the regulator declined to act on sets no enforcement or
  harm level when the report puts the crash down to the driver and the carrier, but it bars a Reduces Harm medal
  resting on the firm's own estimate of accidents prevented. A rival's suit accusing the chief executive personally
  is leadership `serious_concerns` by the line on allegations naming a current leader. A $21.4M class settlement
  over prerecorded calls is legal `serious`, `harm_to_people` (privacy); a $30.3M false-advertising arbitration
  award to a rival is a business dispute, stated, and product health `some_problems`. A users-in-general figure from
  a legal press release is not a people-helped count (Motive) (2026-10-11, 52644d).
- A state auditor's finding that a prison contractor staffed below its contracts' minimums while paid in full, with
  money repaid ($5.1M, and $7.4M more demanded), is enforcement `significant` and product health `serious_problems`;
  beside an inspectorate's lowest rating and children moved out of a youth custody centre it ran, the legal level is
  `severe`, `grave`, and harm `systemic`. Deaths at facilities it operates are stated, each cited to the item naming
  the facility; an item naming no operator is not cited. An operator's count of people in its custody treated by its
  medical arm is a people-helped count (the NaphCare row); Reach counts at the level that count gives (since 9.73.0
  no longer held at its best people-serving medal). A work file researched from a namesake's single ad is re-pointed at the main organisation's
  ad, the namesake's items go on `notme`, and the namesake's ad is renamed apart by its board's address (MTC: 347 of
  348 Oracle ads are Management & Training Corporation's; the Metropolitan Transportation Commission's one ad is on
  another Oracle tenant) (2026-10-11, 52644d).
- A state IT contractor whose public contracts are staff augmentation but whose own description and most profiles
  lead with IT services stays `it_services_or_consulting`, with `serves_public_services` when its clients are state
  agencies (the Intelliswift line; *flagged for the owner*). Supplying IT work and staff to agencies that run
  Medicaid or child-support services is not Civic Infrastructure. A suit the employer filed as plaintiff over a
  contract is stated and sets no legal level, and a government list of violators that doesn't name the employer goes
  on `notme`. Review pages of fewer than ten reviews are each stated with their count (My3Tech) (2026-10-11,
  52644d).
- Ofsted 'Concern/Complaint: actions taken' summaries whose contents aren't in the evidence: enforcement `minor`,
  legal `minor`, `technical`, `settled`, pattern `several` at four or more, product health `some_problems`, harm
  `none_found`; not repeated citations unless an item shows a notice, a grade or a child hurt. A trade magazine's
  table of Ofsted grades (first of the 25 largest groups, 62.5% of inspected nurseries Outstanding) is an outside
  result for Customers Empowered Platinum, by the line on state accountability ratings. Nursery 'places' are
  capacity, like beds, never a people-helped count, so Reach goes by place. A register's 'accounts overdue' on one
  group entity is stated in the audit summary and sets nothing alone (N Family Club) (2026-10-11, 52644d).
- A WARN Act class action for laid-off staff is a workers' class action (worker protection `notable` while
  unsettled), and the class's share of staff sets the layoff level (about 300 of 3,000: `significant`); an anonymous
  former employee's post alleging an unannounced round is stated as alleged and sets no level. A members' class
  settlement shared among several defendants ($20M, with a subclass for the employer's own notices) after a
  vendor-software breach of 3 million records is breach `major`, legal `serious`, `harm_to_people`, settled. A
  stated HITRUST certification is Tech Safety Silver even beside a breach (only Gold's wording excludes one). A
  growth investment older than three years leaves ownership changes `stable` unless the firm is itself a roll-up
  (NationsBenefits) (2026-10-11, 52644d).
- A nonprofit affordable-senior-housing operator that also runs care homes is `senior_or_long_term_care`; with
  housing counted at Silver (its own yearly count), Medicare's 4 or 5 stars at its nursing homes meet Essential
  Needs Gold by the level's words, with every grade stated (U.S. News' 3 of 5 too). Small federal fines at a
  top-rated nursing home ($1,637 from two actions, minimal-harm fire-safety deficiencies, none from complaints or
  incidents) are enforcement and legal `minor`, harm `none_found`, and product health `some_problems` by the line on
  penalties under $100,000 (the fork's `normal` was corrected in review). A federal agency's case study counting the
  older adults its service coordinators reach is the outside source for the Most Vulnerable Gold. Suits the employer
  brought (a collection suit against a resident's relative, tenant cases) set nothing; a suit it won at trial counts
  toward the pattern as a minor matter (National Church Residences; *flagged for the owner*) (2026-10-11, 52644d).
- A care provider's technician and analyst roles listed town by town across the states it serves, thousands more
  than its staff (8,630 to 16,003 openings against 101-250 staff), are postings `minor_doubts` when the work is real
  and paid: one job listed many times (the Prolific line), not `likely_ghost_or_stale`. When a parent's own review
  page is smaller than a page of a brand it runs, the most-reviews rule takes the brand's page for the rating (3.8
  from 71 over the parent's 4.7 from 32) and the summary states each page with its count; a same-named facility in
  another state goes on `notme`, and a state's Medicaid rate cut that names no provider sets nothing. A provider
  whose every client is an autistic child is the Most Vulnerable Silver; with no licence, accreditation or count
  found, Essential Needs stays Bronze and Reach goes by place (BK Healthcare Management, trading as BK Behavior)
  (2026-10-11, 52644d).
- A parent that already controls a listed subsidiary and buys out the minority leaves ownership changes `stable`,
  and the subsidiary becomes `private_company` (NTT's 2025 tender offer for NTT DATA). A record follows a unit moved
  between sister companies: the FTC's 2020 no-money Privacy Shield consent order against a data-centre unit sets
  product health `serious_problems` and enforcement `significant` by the level's words (an order over misleading
  customers; the Henry Schein line). Client data held for the employer on its own vendor's servers is the employer's
  breach at the stated size (300,000 people, `major`; the WTW line); a sister company's breach goes on `notme`. Two
  data-protection fines under $100,000 and a no-penalty order are pattern `several`, not `recurring`. A climate A
  List score stated only on the employer's own pages earns no environment medal, and an accessibility consulting
  team working to a named law is Accessibility Bronze. A medal's fact never repeats a figure the item cuts off (NTT
  DATA) (2026-10-11, 52644d).
- When a review site holds a frozen page under the employer's former name beside a current one, and the former
  company has since split, the numbers come from the current page though it has fewer reviews, and the old page is
  stated in the summary (NCR Voyix's 2.8 from 446 beside NCR Corporation's 3.4 from 7,602). A consent decree to
  clean up a Superfund site from its own past operations is environment `major`, legal `serious`, `harm_to_people`,
  `settled`, enforcement `significant`, at any age and whatever it sells now. A ransomware outage of a business
  product with no data reported taken and its customers still trading is product health `some_problems` with no
  breach level. A certification of one product to a standard version since retired, known only from the employer's
  release of eleven years ago, earns no Tech Safety medal: the medal needs a certification the technology holds now
  (withdrawn in review). A chief executive's departure the board treats as termination without cause is leadership
  `some_concerns` (2026-10-11, 52644d).
- A holding company whose ads on this site are all its staffing subsidiary's placements is typed and graded by that
  subsidiary (`staffing_or_recruiting`), with the holding's other lines stated in the summary and its size taken
  from the holding's headcount, so `agency_standing` isn't asked at 1,000 or more. An OSHA index page listing
  several establishments, where the employer's own row shows no violations and another firm's row is a fatality,
  goes on `notme`; so does a wrongful-death suit naming a same-named equipment renter. Pro se suits with no outcome
  are stated and count for nothing, and a law firm's marketing page about overtime claims sets nothing (NESCO Inc,
  graded by Nesco Resource) (2026-10-11, 52644d).
- An asset manager's $17M settlement of a class action by members of its own staff retirement plan is legal
  `serious`, `harm_to_people`, settled, and worker protection `serious` (a benefit-plan settlement over $1M, the
  Lockheed line). An SEC order that an adviser charged its own staff costs to funds (about $2.7M in all) is product
  health `serious_problems` and enforcement `significant`, with harm `none` because it was financial. A news site's
  topic page for the employer that carries another firm's headline goes on `notme` once a search shows whose case it
  is, and so does the record of a business it has agreed to take on but not yet closed. A fund that may hold a small
  share (5%) in cryptocurrency investments is not a crypto tie; a dedicated crypto product or trading service is.
  '100% employee-owned' on its own pages, where a footnote counts former staff and transferees and a minority of
  staff hold shares, is Worker Ownership Platinum when an outside source calls it employee-owned, not Titanium
  (Neuberger Berman) (2026-10-11, 52644d).
- An FTC consent order over resale price-fixing with no money is enforcement `significant` and product health
  `serious_problems` at any age (1996), by the resale-price line; consumer class actions over advertising alone
  would be `some_problems`, and four of them over twelve years are legal `recurring`. A consumer boycott over an
  executive's political remark, nationally reported but alleging no misconduct, is controversy `minor`. A plant
  closure counts only the jobs cut (110 of 7,700: `small`); workers moved to an enlarged plant nearby are not
  layoffs. A repeat OSHA citation still on the inspection record holds worker protection `serious` and safety
  `serious_concerns` at any age. A foundation's count of people served through its grants is giving, not a
  people-helped count, and revenue growth alone leaves finances `stable` (New Balance) (2026-10-11, 52644d).
- A hospital named after a corporate donor, and a same-named building society abroad, are separate organisations:
  their OSHA, death and fine items go on `notme`, and so does an item using the name as an adjective. A Great Place
  to Work profile last updated more than a year before the answer doesn't show a current certification, so the tag
  is withheld. A regulator's finding of an intentional rule breach with no customer loss stated sets status and
  enforcement, not gravity, beside a larger class settlement ($140M: legal `serious`, `harm_to_people`). Three
  company-wide layoff rounds are `repeated_or_mass` though eight years apart. A stated US minimum of $20 or more is
  Inclusive Workforce Silver, and the employees it lifted are a people-helped count (the Lush line). An insurer's
  non-renewal of 100,000 pet policies, reported nationally with complaints in one outlet, is controversy `minor`
  (Nationwide Mutual) (2026-10-11, 52644d).
- A city department is graded on matters naming it or its programmes: a class action naming it over students with
  diabetes, settled, is legal `serious`, harm `serious` and product health `some_problems` (the line on people a
  government serves). Deaths in an outbreak traced to buildings other city bodies run, where families sued the city
  and a news analysis found the department's inspections had fallen beforehand, are stated in both summaries and set
  no `grave` level against the department (*flagged for the owner*). Repeated critical audits by a city or state
  comptroller with no money ordered are enforcement `significant` (the ombudsman line) and outside audit `some`; the
  same audits are the outside-reported figures of Civic Infrastructure Gold (the level names an audit) and Impact
  Measurement Gold, whose bottom-half exclusion covers ratings, not audit findings (*flagged*). A city health
  department is Essential Needs Silver, with the residents an item says its staff serve as its people-helped count,
  Reach at the level that count gives (9.73.0: no longer held at its best people-serving medal). Prosecutions of people who bribed or defrauded it,
  and a sister agency's breach and layoffs, go on `notme` (NYC Department of Health and Mental Hygiene) (2026-10-11,
  52644d).
- A field-operations contractor's driver and data-collector roles repeated town after town (665 open jobs against
  350 staff) are postings `minor_doubts`, by the Prolific and BK Behavior line; a register mirror showing figures
  taken from its filed financial statements and naming its shareholder is governance `reports`. Its largest review
  page (4.8 from 28) sets the rating and the levels read from it, with the one low review from a freelance driver
  stated; with field roles on freelance contracts and no market comparison, benefits and pay stay `unknown`. An
  investment adviser's disclosure report with a regulatory event that a search filed under a shared abbreviation
  goes on `notme` (Terry Soot Management Group) (2026-10-11, 52644d).
- A shareholders' derivative suit over an executive's bonus, settled, is legal `moderate` by the line above and
  gravity `deliberate_wrongdoing` (alleged self-dealing), and with the chairman's departure and a chief executive
  leaving with no successor named it is leadership `some_concerns`. A decades-old EEOC suit with no outcome in the
  evidence is read as the pending-suit rule reads a new one (enforcement and worker protection `minor`), and a
  labour board judge striking down workplace policies after one worker's charge is `minor` too. A trade-press
  snippet that mentions layoffs under the employer's headline without saying whose they are sets no layoff level and
  is left uncited. Rankings by size, or known only from its own releases, leave product health `normal` (Newmark)
  (2026-10-11, 52644d).
- A group's home-country main brand under its own operating company is graded as the brand: the home parent's fine
  for that brand's own conduct counts (the competition authority's resale-price case over its shelf prices: legal
  `serious`, `deliberate_wrongdoing`, enforcement `significant`, product health `serious_problems`, though only the
  round's total is in the evidence), foreign sister companies' fines go on `notme`, and the parent's accounts set
  neither governance `reports` nor finances `strong`. When the page with the most reviews shows no score in the
  evidence after a site search, the next-largest page with a score is the source and the summary says so. A grocer's
  apprentices in training are a floor for its people-helped count, with Reach by place for its stores; a complaint
  by a charity about suppliers' workers with no decision is controversy `minor`. A Top Employer certification of its
  group is an outside source for career growth `strong` (REWE) (2026-10-11, 52644d).
- A mortgage servicer's multistate consent order over force-placed insurance ($15.5M, 4,200 borrowers) follows the
  fair-lending consent-order line: legal `serious`, `harm_to_people`, settled, enforcement `significant`, product
  health `serious_problems`, harm to people served `none_found` because the harm is financial; an attorney general's
  foreclosure settlement is read the same way (*flagged for the owner*). With a state's pending charges and borrower
  class actions the pattern is `recurring`, a successor answering for a servicer it bought. Two rating agencies'
  servicer evaluations are two independent checks (outside audit `strong`). A SkillBridge fellowship for
  servicemembers is a named veterans' programme for Inclusive Workforce Bronze. A subsidiary of a listed company is
  `private_company` with governance `named`, the filings being the parent's. An overtime collective action concluded
  with no amount shown is worker protection `notable` (Newrez) (2026-10-11, 52644d).
- A recruiter's named disability recruitment practice is `worker_pathways=yes` and Inclusive Workforce Bronze; its
  yearly recruitments in general are not a people-helped count, though its own placement figures (recruitments a
  year, trial periods validated) are Impact Measurement Bronze. A review aggregator's star rating with its count
  (4.7 from 462) is the outsiders' rating for `agency_standing=member_or_rated` and, at 100 or more reviews, product
  health `strong_reputation`. A recruitment firm with a team recruiting for defence-sector clients stays
  `harmful=none`: recruiting for clients is not defence work of its own, and the fact is stated. A review site's
  summary line with no rating or count sets a praise theme only, never sentiment or treatment. A company-data site
  linking its filed accounts is governance `reports` (NEXTGEN RH) (2026-10-11, 52644d).
- A hospital's settlement with patients abused by a doctor later convicted ($750M with a university, 576 patients)
  is legal `severe`, `grave`, settled; with other doctors convicted of abusing patients at other campuses, and a
  state attorney general's finding of a repeated pattern of failures in psychiatric emergency care ($500,000 with
  reforms and monitoring: enforcement `significant`, product health `serious_problems`), harm is `systemic`. The
  summaries state the abuse without naming anyone. When a health system's 'patients a year' figure matches one its
  own pages call visits, the outside source's outpatient count is recorded as `visits`. When the most-reviewed page
  hides sub-ratings, another page of the same site may set the level answers, cited to that page, while `nsrc` stays
  with the page giving the overall rating. Staffing arbitration awards, a pending wage class and a labour-board
  ruling under $1M in all are worker protection `notable`; a nurses' contract covering about 9% of staff still earns
  `unionised` (the MemorialCare line). A regulator's privacy penalty of $1M or more is breach `major`
  (NewYork-Presbyterian) (2026-10-11, 52644d).
- A Leapfrog Top Hospital named in an outside publication's list is Essential Needs Gold, as a Leapfrog A is; US
  News specialty rankings known only from the hospital's own pages, or from a Congressional Record floor statement
  repeating its description, are not an outside source and earn nothing. A children's hospital meets the Most
  Vulnerable Silver from its own patient counts; Gold needs an outside or audited count. A pending wrongful-death
  and negligence suit over a child's death after treatment is legal `serious`, `grave`, `alleged_or_pending`; with a
  second malpractice case settled confidentially (a child permanently injured) harm is `serious` and product health
  `some_problems`; neither summary names the child or the family. A teaching hospital's residency programme trains
  its own staff and earns no Customers Empowered medal (Nicklaus Children's Health System) (2026-10-11, 52644d).
- A retailer sued with its subsidiary over a gun sold to a prohibited buyer and used in a killing, settled, is legal
  `serious`, `grave`, settled, and harm `serious` (the member-of-the-public line); civilian gun sales stay
  `harmful=none` and `general_merchandise` while the owner's question is open. An EEOC hiring-discrimination consent
  decree of $10.5M reported by two national outlets is enforcement `significant`, worker protection `serious` and
  controversy `major`. Matters of different kinds (discrimination, benefits, wrongful death, privacy, price-fixing,
  warranty) are pattern `several`, not `recurring`. A retailer's namesake public charity counts as its foundation
  for Philanthropy Silver when a grants database reports its grants (*flagged*: largely customers' round-ups). Free
  in-store children's events teaching an outdoor skill are Customers Empowered Bronze, and donated goods are never a
  people-helped count. A unit's fine from before it was bought is stated and sets enforcement only (Bass Pro Shops)
  (2026-10-11, 52644d).
- A stock exchange's special-alert designation sets no enforcement level (an exchange is not a government regulator)
  and is stated in the audit summary; enforcement then rests on what regulators did (a $115,000 settlement with a
  state energy regulator: `significant`). Quality misconduct confirmed only by the employer's own outside panel
  (falsified test results) leaves product health at what recalls and regulators' actions give (`some_problems` on
  two recalls; *flagged for the owner*). An auditor's withheld opinion, a large loss and a junk rating without a
  going-concern warning are finances `uncertain`. Site-level cuts under 1% of staff are layoffs `small` even at
  three rounds, when none is company-wide. A small federal reporting penalty is environment `significant` and rules
  out a climate medal resting on its own A List claim. An acquired company's price-fixing penalty from before the
  purchase is stated as that company's and sets no level (Nidec) (2026-10-11, 52644d).
- A health system's False Claims Act settlement over a Medicaid supplemental payment ($4.5M), shared with its own
  hospital and former foundation, is the employer's in full: legal `serious`, `deliberate_wrongdoing`, settled,
  enforcement `significant`, product health `some_problems` (the Medicaid-billing line). When the largest review
  page shows no sub-ratings, the next-largest page's sub-ratings set work-life, career and treatment, while the
  rating, recommend and chief-executive figures stay with the largest. A regional catchment figure its own page
  words as people it serves is its people-helped count (the Centra Health line), and does not lift Serving the Most
  Vulnerable, since it is everyone in the region. A hospital system's own ground ambulance service stays inside
  Essential Needs (the EMS row) and earns no Civic Infrastructure medal. A referendum rejecting its new hospital
  alleges no misconduct and sets no controversy; a lost accreditation at one centre reported by a local paper is
  controversy `minor`. Another health system of a similar regional name (a veterans' system) goes on `notme`
  (Northern Arizona Healthcare) (2026-10-11, 52644d).
- A cargo airline's crash with wrongful-death suits naming it and no probable cause yet is gravity `grave` and harm
  `serious` for the people killed on the ground, each count cited to the item that states it (a news count and the
  investigator's earlier count may differ). A worker's death a safety regulator tied to heat, with a fine, is safety
  `serious_concerns`; a death the medical examiner put down to a heart condition is left uncited. A breach at
  franchised stores is the franchisees' and sets no level. A manager's guilty plea under a labour code, with charges
  against the company withdrawn, is not a conviction of the organisation. Treatment `harassment_or_discrimination`
  follows the level's words (two EEOC consent decrees, a jury verdict) though the ratings alone would give `mixed`.
  Hires over many years through a disability programme are a `total`, so Reach stays empty at 50 a year. A
  foundation filing showing contributions received, not grants, leaves Philanthropy at Bronze (UPS) (2026-10-11,
  52644d).
- An OSHA accident report whose injury table says 'Fatality' while its narrative describes hospital treatment and
  the worker's own later statement is a hospitalised injury, not a death: the narrative decides, and the summary
  states the injury (*flagged for the owner*: the code rule would read the table). A precautionary recall before
  anyone was reported ill is harm `reduces_harm` by the level's words, and with a dismissed consumer class action
  over a recycling claim it is product health `some_problems` (legal `serious`, `alleged_or_pending`, the
  dismissed-class-action line). Single-site layoff notices adding to 2-3% of staff are `small` (the Atrium line). A
  city weighing penalties on its largest water customer under drought restrictions is environment and controversy
  `minor`. Two certifications named on its own awards page (LEED Gold, a zero-waste certification) are two
  independent checks for outside audit `strong` (Niagara Bottling) (2026-10-11, 52644d).
- The record follows the entity both ways: safety inspections and a clean-up page for a subsidiary the employer
  later sold as a legal entity go on `notme` when an item shows the sale, as a suit against it does (the
  Heidelberger line), even for years the employer owned it (*flagged for the owner*). An officer's insider trading
  in the employer's own shares, charged against him alone, is stated and counts as a `minor` controversy, not a
  legal matter of the employer's. When a review site's largest page hides sub-ratings and its smaller dated page
  shows a different overall figure, the largest page gives the headline numbers and the smaller one only the levels
  read from sub-ratings. A small Superfund cost-reimbursement payment as one of many parties is environment
  `significant` at any age (the Sherwin-Williams line). A wage class action settled with no amount stated is legal
  `serious`, settled, and worker protection `notable`. A penalty tracker page showing only a total sets nothing
  (Nordson) (2026-10-11, 52644d).
- A judgment for a rival over poached recruiters' non-competes and trade secrets is legal `serious` by its amount
  ($6M), `business_dispute`, `ruled_against_or_penalised`; the company's own court plea that enforcement could mean
  loan default and bankruptcy is finances `uncertain` without a going-concern warning. A suit naming the chief
  executive among the defendants, with fraud, discrimination, harassment and wage claims listed and no outcome, is
  leadership `serious_concerns` by the line on allegations naming a current leader; the summary names no one. A
  headcount fall with no item reporting staff cut sets no layoff level (the Host Healthcare line). 'Employee-owned'
  stated only on its own pages, with no investor shown, is ownership `employee_owned` and Worker Ownership Silver,
  never Platinum. Staff-survey workplace awards and a growth list are not an outside body vouching for a staffing
  firm (`agency_standing=none_shown`), and an outsiders' rating under 100 reviews leaves product health `normal`
  (Jobot) (2026-10-11, 52644d).
- A card issuer charging its market's ordinary revolving rates is typed `bank_or_credit_union` though it holds no
  banking licence at home, not `high_cost_lending`, unless an item makes high-cost credit its main business
  (*flagged*); buying cryptocurrency in its app is harmful business `ties`, by the line above naming it. A
  government body's pending collective consumer suit over card charges is read as an attorney general's suit: legal
  `serious`, `harm_to_people`, pending, product health `serious_problems`, harm `none` because it is financial.
  People given their first credit card in a year are the count for Serving the Most Vulnerable and the people-helped
  line; customers in general are not. Three company-wide rounds on a layoff tracker are `repeated_or_mass` though
  they total a few hundred. When the code's national-news rule lowers a controversy the scorer read as `major`, the
  row takes the stored level and the outlets are flagged (Nubank: three Brazilian national papers not on the list)
  (2026-10-11, 52644d).
- A law firm named as co-defendant in a predecessor's discrimination and equal-pay suit takes the joint settlement
  as its own matter (about $3M: legal `serious`, `harm_to_people`, settled, worker protection `serious`). A verein
  member firm that has left takes its own matters with it (`notme`, the demerger line), and a former lawyer's
  personal regulatory fine is his own (the DLA Piper line). One pending client malpractice suit is product health
  `some_problems` despite directory rankings (the Gibson Dunn line). Three regional pandemic rounds are layoffs
  `repeated_or_mass` (the Hogan Lovells line; *flagged*: the largest is about 2% of staff). An outside profile
  stating that its pro bono work won a case for a torture survivor is Human Rights Gold by the level's words (a
  ruling or settlement it won for people's rights), with Reach by place (*flagged*: one sentence, cut off after the
  outcome). A partner-funded charitable foundation's spending on a charity register is Philanthropy Bronze. An
  imitation website using the employer's name goes on `notme` (Norton Rose Fulbright) (2026-10-11, 52644d).
- A consulting engineer sued in wrongful-death actions over a neighbouring building's collapse, as geotechnical
  engineer on the tower built beside it, is legal `serious`, `grave`, and harm `serious` (the bystanders line and
  the Michael Baker precedent); a global settlement that leaves another firm as the only remaining defendant is
  `settled` though its own share isn't shown, and the summary says so. Engineering-society awards keep product
  health `strong_reputation` beside such a suit (the Michael Baker line; *flagged*). Geospatial contracts for
  defence and intelligence agencies are harmful business `ties` at any share, read as intelligence work (*flagged
  for the owner*: the other reading needs over 10% of revenue). A buyer's completed purchase is
  `bought_by_another_company`, with governance and finances read from its last own annual report. A bridge
  inspector's death in an item naming no establishment goes on `notme` (NV5) (2026-10-11, 52644d).
- Pandemic layoffs an employer confirms with no number in the evidence are `small`; a higher level needs a count or
  a share. A franchisor's brand awards to a hotel manager, known only from the manager's own releases, leave product
  health `normal`. A LEED certificate on one of its buildings is one independent check (outside audit `some`). A
  docket showing only the parties sets no legal level, and a contract dispute it brought itself sets nothing; both
  are stated. Same-named companies in other trades (a car-parts chain, a publisher) go on `notme`, and an unnamed
  hotel's layoff item is left uncited (O'Reilly Hospitality Management) (2026-10-11, 52644d).
- A provincial fatality report naming the employer's unit as the work site owner, beside a contractor it had hired,
  counts as a death at its site even where the victim's employer isn't stated: worker protection `serious`, safety
  `serious_concerns`, no legal matter without a citation (the contractor's-worker line), and the summary says whose
  site it was and that a contractor is named. A criminal inquiry by fiscal investigators reported years ago with no
  outcome found stays legal `moderate`, `deliberate_wrongdoing`, pending; a later prosecution settlement naming only
  sister companies goes on `notme`. A food-safety regulator's warning letter to a feed maker it bought, after
  animals died from recalled feed, is product health `serious_problems` and enforcement `minor`, with harm to people
  served `none` (animals aren't people served). A measured cut in its own emissions reported by trade press from its
  report earns the environment medal against a target its pages name. Smallholder farmers its projects trained in a
  year are its people-helped count (Nutreco) (2026-10-11, 52644d).
- A bank's guilty plea (currency rigging, 2015) is legal `severe`, `criminal_conviction`, and its deferred
  prosecution agreements enforcement `severe`, at any age. Its class settlement with women abused by a client whose
  trafficking it was accused of enabling is gravity `grave` and harm `serious` by the member-of-the-public line, and
  the summaries name no one. A suit naming the chief executive as co-defendant over the institution's own decision
  (closing a customer's accounts) is leadership `some_concerns`, not `serious_concerns`: the items allege the bank's
  conduct, not his (*flagged*). Many company-planned layoff rounds, each under 1% of staff, are `repeated_or_mass`
  (the site-level exception doesn't fit). Campaign groups' rankings of a bank's fossil-fuel financing set no
  environment level and are stated; a regulator's penalty order with no amount is environment `significant`.
  Customers of an account designed for people on low incomes are a people-helped count; its customers in general are
  not. A review page titled for one city that states the company-wide count and shows the sub-ratings may be the
  rating source when the main page hides them (JPMorganChase) (2026-10-11, 52644d).
- A defence advisory contractor whose own pages say it serves the warfighting ecosystem across the weapon system
  life cycle, with all its federal contract volume at the defence department, is `military_or_defence`,
  `services_and_it`, harmful business `ties` (the LMI and Markon lines), though it makes no weapon; a contract
  tracker's product code ('ammunition manufacturing') is a contract code, not what it does. Its medical research
  contracts for a military research institute earn Research Bronze as health research. A veterans-employer list
  placement is not a named hiring programme for Inclusive Workforce. One person's old discrimination suit closed by
  stipulation is legal `minor`, and its own bid protests set nothing. When the largest review page shows no
  sub-ratings, treatment stays `unknown` unless another page gives them (Odyssey Systems) (2026-10-11, 52644d).
- A research laboratory's defence tie follows the research-grants line (over 30% of its spending, or weapons
  research), not the 10% goods line: national security work at about 22% of spending, with no weapon named, is
  harmful business `none`, and a defence-funded computing centre and a defence-components partnership are stated
  (*flagged for the owner*). An energy-department notice of violation or consent order counts as a regulator's
  safety citation: five across twenty years are pattern `recurring` and enforcement `significant`, and workers
  seriously injured are safety `serious_concerns`. An EEOC settlement over religious exemptions from a vaccine
  mandate ($2.8M) is legal `serious`, settled, worker protection `serious`; charges stemming from one policy leave
  treatment on the ratings. The owning department's own statement of legacy contamination is environment
  `significant` and rules out the environment medal. A proposed budget cut is not an enacted one (finances
  `stable`). A former employee's conviction in which the laboratory was the victim is left out of the summaries (Oak
  Ridge National Laboratory) (2026-10-11, 52644d).
- Safety records naming the employer's sites for workers' deaths, with no citation on the inspection pages, set
  worker protection `serious` and safety `serious_concerns`, not the legal answer; a suit over a crash that killed
  members of the public, known from a law firm's news page with no outcome, is legal `serious`, `grave`, and harm
  `serious`, and the summary says where the report comes from. A lessor's or maintainer's injury suits over trucks
  it maintained are product health `some_problems`, even beside a regulator's efficiency award. An air regulator's
  settlement split between a penalty fund and a funded project is graded on the penalty share ($773,000: environment
  `significant`). Two EEOC suits at two sites set treatment `harassment_or_discrimination` (the UPS line; *flagged*:
  fifteen years apart). Veterans hired 'since' a year are a `total` for the people-helped line. A securities class
  settlement naming executives is leadership `some_concerns` beside a planned handover (Ryder) (2026-10-11, 52644d).
- A satellite maker is `manufacturing_or_industrial`, `general_industrial`, with harmful business `ties` when its
  annual report names military reconnaissance satellites among its products (the Airbus line). Satellites delivered
  to a customer that never became operational are product health `serious_problems` (a product failure that halted
  operations), with no enforcement or legal level; delay penalties a public body charged as its customer are stated
  only. Building a public navigation system's satellites as prime contractor earns Civic Infrastructure Bronze,
  Reach by place (*flagged*: a hardware supplier). A private equity firm's minority investment beside a controlling
  family is `private_equity_rollup` by the Wipfli line until the owner answers question 14. A works council's wage
  suit known only from a headline is legal and worker protection `minor`. A rating a business-data site gives
  without naming its source is stated and never the rating (OHB) (2026-10-11, 52644d).
- A regulator's denial of a licence application without prejudice, for missing information and with no safety
  finding, is stated as the gravest finding and sets no legal, enforcement or product level. Going public by merging
  with a blank-check company leaves ownership changes `stable` (a listing, not a sale). A pre-revenue carbon-free
  power developer earns no environment medal until capacity is installed or financed; its plants under construction
  go to Future Impact. A net loss keeps a listed company's finances `uncertain` whatever cash it holds, and the cash
  is stated. A senator's letter, reported by a wire service, alleging a conflict of interest around a former
  director now in government is controversy `minor`. Audited accounts plus a government department's safety
  authorisation of its test reactor are two independent checks (*flagged*: `some` is the cautious reading). Equity
  listed in ads for an ordinary role, with a registered stock purchase plan, is Worker Ownership Silver (Oklo)
  (2026-10-11, 52644d).
- A municipal engineer sued by the estate of a contractor's worker killed on a project it oversaw, and reported to
  have joined the settlement, is gravity `grave` and harm `serious` (the wrongful-death and NV5 lines), with no
  worker-protection level, since neither the worker nor the site was its own; the summary gives no year the items
  don't state and names no one. A jury's fraud verdict with punitive damages for a contractor ($1.14M and $325,000,
  affirmed on appeal) is legal `serious` and `ruled_against_or_penalised` even when settled during a further appeal;
  status follows the worst outcome and gravity the gravest matter (*flagged*). Clients' suits and a judgment for a
  city are product health `some_problems` beside a state engineering award. A firm owned by elected
  shareholder-partners is `private_company`, not `employee_owned`, and a profit-sharing plan stating eligibility is
  Worker Ownership Bronze. A workplace-certification profile last updated five years ago earns no tag (OHM Advisors)
  (2026-10-11, 52644d).
- Fatality inspections of its own terminals that ended in citations set legal `serious`, `grave`,
  `ruled_against_or_penalised`, worker protection `serious` and safety `serious_concerns` (the fatality-citation
  line), each death stated with what the inspection found. A carrier's wrongful-death suits over collisions with its
  trucks set harm `serious`; a death claim a trial court dismissed is stated and doesn't count toward `systemic`,
  and a regulator's crash counts are stated only. A reported job-cut count is measured against the last stated
  headcount: 4.9% is `small` even beside an earlier single-site notice, and a headcount fall with no item saying
  staff were cut sets nothing. A court ruling for the EEOC with a jury award, and a reasonable-cause finding, set
  treatment `harassment_or_discrimination` by the level's words (the UPS line; *flagged*: two single-worker
  matters). A quality ranking known only from its own releases leaves product health `normal` (Old Dominion Freight
  Line) (2026-10-11, 52644d).
- A regulator's multi-million penalty after a worker's death at its laundry, settled with other safety cases, is
  legal `serious`, `grave`, `ruled_against_or_penalised` (the fine-after-a-death line), not `severe` without a
  criminal resolution (*flagged*: willful citations across several plants). An OSHA injury line reading 'Fatality'
  with no narrative found is stated as what the record lists and sets a death level only beside other evidence; a
  narrative, where one exists, decides. A state labour department's statement that some of its sites hold VPP Star
  status earns the tag and counts as an independent check even where other sites had deaths (*flagged*). Public
  agencies' class settlement over their contracts ($45M) is customers' class action: product health `some_problems`.
  A since-year training total (a million people certified since 2016) meets Customers Empowered Silver, never Gold's
  yearly figure, and is a `total` for the people-helped line. EEOC and Labor Department consent decrees set
  treatment `harassment_or_discrimination` by the level's words (Cintas) (2026-10-11, 52644d).
- A course provider's freelance teacher roles posted per course and region, for work done from home, are postings
  `minor_doubts` (one job listed many times) and hiring `normal` when no fee or commission-only term is shown. A
  recognition by a body the employer's director chairs, or whose website carries its vacancies, is not an
  independent check; with one certificate stated on its own page beside such recognitions, outside audit is `some`,
  not `strong` (lowered in review). Registration in a quality register for short vocational courses counts toward
  outside audit but is not the accreditation Customers Empowered Gold asks for. Customer complaints on a consumer
  organisation's page and a low rating from a handful of reviewers are product health `some_problems`. With no staff
  rating anywhere, sentiment, treatment and pay stay `unknown`; a sister association under the same director is a
  separate entity (Ondernemersschool BV) (2026-10-11, 52644d).
- Evergreen 'all languages' listings for per-minute freelance interpreters are postings `minor_doubts` (the Prolific
  and Terraboost lines). Conflicting headquarters addresses with no registry record leave identity `consistent`, not
  `verified`, and the summary states the conflict. Sign-language interpreting by qualified interpreters is Serving
  the Most Vulnerable Bronze, without an Accessibility medal for the same fact; clients that are businesses are not
  a people-helped count, so Reach goes by place and is Bronze when no place of delivery is stated. With freelance
  per-minute roles and no market comparison, pay and benefits stay `unknown` (One World Global Services)
  (2026-10-11, 52644d).
- Employees killed at work by a colleague are workers' deaths by workplace violence: safety `serious_concerns`,
  stated in the summaries without names, and no legal or worker-protection level when the suits name only third
  parties and no citation names the employer (the fork's worker protection `serious` was removed in review). A
  private fair-housing group's redlining settlement ($27M of loans, $3M of programmes) is legal `serious`,
  `harm_to_people`, settled, but not the government action product health `serious_problems` needs; an overdraft
  class settlement makes it `some_problems`. A banking regulator's consent order with a $500,000 penalty is
  enforcement `significant`, and a penalty on a bank that merged into it counts as its own. A regulator's
  Outstanding community-reinvestment rating is Impact Measurement Gold (Impact rule 28); a disability-index score
  known only from its own pages and wires leaves Accessibility at Bronze (rule 21). A look-alike site on another
  domain goes on `notme` (Old National Bank) (2026-10-11, 52644d).
- A staffing firm's own page saying it complies with a health accreditor's staffing standards, without saying it is
  certified, is `agency_standing=none_shown` and no outside audit; growth-list rankings and its own staff-survey
  claims don't count, and a travellers' rating under the bar leaves product health `normal`. A travel-nurse overtime
  class action settled for $525,000 is legal `serious`, `harm_to_people`, settled, and worker protection `notable`
  (under $1M). A headcount fall with no layoff item sets no layoff level. Its own suit as plaintiff and a suit known
  only by its title are stated and set nothing. A healthcare staffing agency earns no people-serving medal for the
  care its travellers give (`helped: none`) (OneStaff Medical) (2026-10-11, 52644d).
- A non-prosecution agreement with the Justice Department is a criminal resolution like a deferred prosecution
  agreement (`severe`, `criminal_conviction`, enforcement `severe`), when the company admits the conduct or forfeits
  money to settle criminal allegations: Brink's Global Services USA's 2025 NPA and \$50.4M forfeiture, on its own
  admissions, for running an unlicensed money transmitting business, beside FinCEN's \$37M penalty for willful Bank
  Secrecy Act violations, makes The Brink's Company's legal answers `severe` (a wholly owned subsidiary's, as above).
  A brand licensee isn't the employer: Brinks Home (a separate company using the name) and its 2026 breach are
  `notme` for Brink's (2026-10-10, 27f644).
- Sexual abuse alleged against a leader (assault or abuse, not harassment alone) is abuse, so `grave`: GUESS?'s settled
  harassment claims against co-founder Paul Marciano [Fortune], beside a 2026 suit alleging his "decades-long pattern of
  sexually abusing and harassing" models [Bloomberg Law] (both models had said `harm_to_people`). Workplace harassment
  without assault or abuse alleged stays `harm_to_people` (discrimination); with it alleged, no leader needed, it is
  `grave`: the EEOC's suit charging that male workers at Monro's Car-X stores were subjected to "physical abuse of a
  sexual nature", settled for \$200,000 in 2023, is `serious`, `grave`, `settled`, named first (2026-10-10, 27f644;
  *flagged*: it hides Monro). For leadership's "current leader", the
  employer's own recent pages count: its 2025 sustainability report opens with "a message from our co-founder and Chief
  Creative Officer, Paul Marciano", so `serious_concerns` stands (the second opinion's `some_concerns` read him as gone
  since he left the chair in 2018). *Review precedent (2026-10-06).*
  Groping alleged against a senior executive counts as physical sexual misconduct, so `grave`: Carta's 2023 Rogers suit
  alleged its chief revenue officer groped a sales manager twice before she was fired, which both denied; settled in
  2025, beside other women's discrimination suits: `serious`, `grave`, `settled` (2026-10-10, 1d914e; *flagged*:
  whether groping is "assault or abuse" or harassment alone; it hides Carta).
- Physical hazing alleged against a former manager is abuse, so `grave`: Business Insider's 2023 report that a former
  manager at an agency zapped agents with a dog's shock collar as hazing (several agents said so), beside the EEOC's
  revoked dismissal of two sexual-harassment claims. Abuse alleged is physical abuse, whatever the word "hazing"; the
  harassment claims alone would stay `harm_to_people` (American Income Life, 2026-10-26, RL214; *flagged for the owner*:
  whether hazing with a device should be read as abuse, or harassment alone).
- A law firm's receipt of client funds from a Ponzi scheme is a matter of its clients, not its own deliberate
  wrongdoing, unless an item states the firm knew or took part: a settled $65M claim that the firm "helped" the scheme
  (alleged involvement) is not `deliberate_wrongdoing`; the grade moves to a judge's sanction of the firm for wilful
  mishandling of evidence in a Ponzi case (Greenberg Traurig, 2026-10-26, RL214).

- A civil emissions case settled without an admission (CARB's ~\$197M over Volvo Group North America's undisclosed
  emission control devices, excess NOx) is `harm_to_people`, not `grave`: no deaths or abuse are alleged. A fraud plea
  is `deliberate_wrongdoing` (Stellantis). Syndicated copies of one wire story are one outlet: AP's story on Volvo's
  \$130M NHTSA order and the Seattle Times' AP copy keep controversies `minor`. *Review precedent (2026-10-06).*
- A serious matter that is technical or a business dispute isn't notable harm: Impact's no-harm floor of 50 holds.
- **A COVID-19 tuition-refund class action is a contract claim**: students seeking partial refunds of spring 2020
  tuition and fees after the pandemic moved classes online allege breach of contract, not harm or deception, so it is
  `business_dispute`, `serious` as a class action, and doesn't hide when settled: American University's \$5.4M Qureshi
  settlement (2024), as e47e63's Touro row has the kind (2026-10-11, 1d914e). *Flagged for the owner*: students are
  customers, and reading it as `harm_to_people` would hide every university that settled one.
- **Suits between a company and its business partners are business disputes**, even when they allege fraud: the
  franchisees' class action against IHG over "anti-competitive and fraudulent practices" is `business_dispute`, as
  BladeRoom's trade-secrets suit against Emerson (the legal check said `deliberate_wrongdoing`; the reviewer stored
  `business_dispute`). Fraud on customers, investors or the public stays `deliberate_wrongdoing`: ICON's securities
  fraud class action. A government antitrust suit isn't a dispute with another company: the DOJ's suit over
  OhioHealth's insurer contracts alleged higher costs for consumers and employers, so it is `harm_to_people`. Fees
  charged to customers (M&T's pay-to-pay fees) are `harm_to_people`, not `deliberate_wrongdoing`, unless deliberate
  fraud is alleged. Purchasers' price-fixing class actions are `deliberate_wrongdoing`, not business disputes: the
  purchasers are its customers, as Cargill's (International Paper's Kleen Products settlement, 2026-10-05). So is a regulator's cartel fine, and its status is
  `ruled_against_or_penalised`: the European Commission's 2016 truck-cartel settlement with PACCAR's DAF and the
  follow-on claims PACCAR has set aside \$950 million for are `serious`, not `severe`, with no criminal resolution (2026-10-06).
  Competition fines on a group's own units in several countries are one pattern, `recurring`: Essity's in France,
  Spain, Chile, Mexico and Poland (about \$116M on Violation Tracker Global since 2010), with enforcement
  `significant` and product health `some_problems`; a fine on a company it then held half of (Familia, Colombia, 2016)
  is stated in the summary with that relationship and carries no level (2026-10-11, 932601).
  A regulator's antitrust consent decree over sharing rivals' sales information is the same kind, `settled`, though it
  carries no money: TEGNA's 2019 Justice Department Final Judgment (seven years' ban on sharing competitively sensitive
  information, after charges that station groups coordinated local ad sales) is `serious`, `deliberate_wrongdoing`,
  `settled`, and hides; the advertisers' price-fixing class action over the same conduct, still pending against it, is
  spared (2026-10-10, 1d914e; flagged: a no-money consent decree hiding a 64-station broadcaster). A securities class action over misleading statements isn't `technical` even though it is about
  disclosures: investors claim they lost money (Vertiv's, stored as `deliberate_wrongdoing` like ICON's; Estia Health's
  A\$38.4M settlement of its shareholder class action, which hides, 2026-10-08). A class
  action whose subject the evidence doesn't give keeps the full weight (Schulte, TravelCenters). *Review precedent
  (2026-10-03), flagged for the owner.*
- An audit client's negligence suit against its auditor is a dispute between companies: Aqua Finance's \$50M jury verdict
  against Baker Tilly (2012) is `serious` and `business_dispute`, and doesn't hide (9.1.0); so is a bankruptcy trustee's
  malpractice suit for the auditor's failed client (Wipfli's NRIA suit, `moderate`, 2026-10-08), and so is the FDIC's
  as a failed bank's receiver: it brings the bank's own claim, not a government action, so Crowe's \$60M settlement over
  its internal audits of Colonial Bank (2018) is `serious`, `business_dispute`, `settled` and doesn't hide, while the
  SEC's \$1.5M penalty over its audits of another client sets enforcement `significant` (2026-10-11, 1d914e; *flagged
  for the owner*: whether a receiver's suit should count as the regulator's). Customers suing over
  their contract aren't companies: SeaWorld's annual passholders' class action (Herman v. SeaWorld, \$11.5M settled) is
  `harm_to_people` (customers' money) and hides (2026-10-08). A condominium owners' association's construction-defect
  suit against the builder is a contract and warranty claim over the building's quality, from owners who weren't its
  customers (the developer was): Ledcor and its insurer's \$2.7M settlement over defective windows is `serious` and
  `business_dispute`, no one hurt and no one deceived out of money, and doesn't hide (2026-10-08). A competition authority's
  fine for collusive bidding is `deliberate_wrongdoing`, as a cartel fine is: Eiffage's €960,000 (\$1.26M) over bids for
  a prison contract (2013) is `serious` and hides. Environmental penalties alleging no deaths, abuse or forced labour
  aren't `grave`: Global Partners' EPA penalties (\$500,000 in 2005, \$190,000 in 2019) are `harm_to_people`, and legal
  stays `moderate` on the largest single one. A nursing-home operator's CMS abuse citations are abuse a regulator found:
  `grave`, legal at least `serious`, and the employer hides (North Shore Healthcare: abuse icons at one or two of its
  57-59 homes, beside \$1.5M of federal fines). *Review precedent (2026-10-07).* The rule reads the same for a single
  icon at a highly rated chain: Acts Retirement-Life Communities, a nonprofit whose 27 skilled nursing centres average
  4.7 stars with \$15,440 in federal fines, has one abuse icon on CareRecords, so its legal answer is `serious`, `grave`
  and ruled on that citation, ahead of its \$1M breach settlement, harm `isolated` (one home), and it hides
  (2026-10-10, 31be2f). *Flagged for the owner*: whether one abuse citation among many highly rated homes should need
  more (two homes, or a low group rating) before it hides.
- Since scorecard v6 the prompt asks it, right after `legal_severity` (dropping and merging questions made room in
  Gemini's response schema). When the check of the `legal_severity` answer upholds the matter, the check's seriousness
  replaces the model's. A reviewer reads it in the report's "Seriousness" line and settles it like any other answer.
  Answers from before it count in full.

### Not legal matters against the employer

These don't count for `legal_severity`, `regulatory_enforcement`, `legal_pattern` or `public_controversies`:

- **Matters it isn't accused in.** It loses points only as the one sued, charged, cited, investigated or penalised: not
  for suits, complaints or claims it brought (Delinea Inc. v. Saviynt, AIT Worldwide v. Pacific Coast Container, WTW v.
  Lockton, UGA v. a former player, DP World's claim against Djibouti), nor as the victim, nor for settlement money it
  receives (HH Health System's hospitals in Alabama's opioid payouts). Its own officers' or staff's misconduct in their
  jobs counts even when it later sued them: UofL's suit against its former president keeps the Ramsey-era scandal on
  UofL's record, and Sime Darby's 2025 judgment against its former CEO and four executives (RM350M of wrongful
  payments) keeps theirs on Sime Darby's: `serious`, `deliberate_wrongdoing`, a `minor` controversy in business press.
  So does a clinician treating its patients in its clinic whoever pays the salary: SEARHC's chiropractor, a federal
  employee assigned to the tribal consortium, charged with sexually assaulting patients there over 2014-2020 and resigning
  "from SEARHC", is its matter (`serious`, `grave`, `alleged_or_pending`; harm to the people served `serious`), a 100+
  employer's grave record that lowers its scores without hiding it (2026-10-10, 31be2f). A suit about a contractor's own
  staff elsewhere, or a visiting doctor's private practice, isn't.
  So does an executive's trading on its own unreleased results: the 2026 indictment of the president of HEICO's parts
  and repair groups, alleging \$1.8M made on its quarterly figures over 2022-2025, is `serious`, `deliberate_wrongdoing`,
  `alleged_or_pending`, a `minor` controversy (2026-10-10, 0ceac3). A separately incorporated fundraising foundation's
  staff aren't its staff: the 2025 kickback charge against an executive of the Jackson Health Foundation, a 501(c)(3)
  that raises money for Jackson Health System, is named in Jackson's summary as the foundation's and sets none of its
  answers (2026-10-10, 0ceac3; *flagged for the owner*: the foundation exists only to fund the hospitals).
  A business it demerged takes its later matters with it: Sime Darby Plantation's forced-labour import orders aren't
  Sime Darby Berhad's, nor are Siemens Energy's (spun off in 2020) 2024 fatality inspection and its Siemens Gamesa unit's
  £600,000 fine Siemens AG's (2026-10-08). So do matters whose items accuse only that business: the faulty hip and knee implants of Sulzer
  Medica's unit Sulzer Orthopedics, a separately listed company Sulzer AG spun off in 2001, settled for \$1 billion in
  2002, aren't today's Sulzer's, in its answers or its summaries (2026-10-06; open question below). An investigation of
  investors over their stakes in it doesn't accuse it either (the Swiss FDF's 2010 Sulzer case against Pecik, Stumpf and
  Vekselberg). *Review precedent (2026-10-05).*
  A company split three ways goes by entity and business: E. I. du Pont de Nemours and Company is now EIDP, Inc.,
  Corteva's, so the 2014 La Porte deaths at its insecticide unit, OSHA's 2015 wilful and repeat citations and the 2023
  guilty plea (indicted 2021 as E. I. du Pont) aren't today's DuPont de Nemours, Inc.'s, nor is the 1802-2017
  company's Wikipedia page; the PFAS settlements DuPont de Nemours signed (New Jersey 2025, the 2023 water-systems
  settlement) and its DuPont Specialty Products plants' own records are (2026-10-06; open question below).
  A pre-2019 matter whose items name only E. I. du Pont goes with that entity when no item shows the plant passed to
  DuPont de Nemours: the 2010 Tonawanda (Yerkes plant) death, the CSB's 2011 report and EPA's 2015 settlement, OSHA's
  Yerkes record under "E.I. Dupont De Nemours Company", and the 2017 C8 settlement of 3,550 personal injury claims
  are `notme` for DuPont de Nemours; its own 2025-26 PFAS settlements (North Carolina \$455M, Hoosick Falls \$27M, Ohio
  \$110M) are its own (hand answer, 15a740, 2026-10-11).
  The half that kept the old legal entity under a new name keeps its record: HP Inc. is Hewlett-Packard Company renamed
  at the 2015 split (the same SEC filer, CIK 47217), so the 2014 FCPA resolutions of Hewlett-Packard's Russian, Polish
  and Mexican subsidiaries are its own (`severe`, `criminal_conviction`), while Hewlett Packard Enterprise, the half
  spun off, doesn't take them; their joint later settlements (the 2019 \$25M sales-pay deal) count for both (2026-10-10, 27f644).
  The prompt says so, and the check of the most serious matter fails one it isn't accused in (`not_accused`).
  *Owner's decision (2026-10-03): "Companies should only lose points when they're the ones accused of misconduct."*

- **Merger matters**: a regulator reviewing, conditioning or suing to block a deal, or a dispute between companies or
  shareholders over one. "They don't harm employees or the public", so the DOJ's suit to block Aon–WTW doesn't count.
  A deal that harms workers or the people served still counts: the Newfront suit over noncompetes imposed on 650+
  workers. Leave merger matters out of the summaries too: ASSA ABLOY's rewritten summary brought back the DOJ's
  Spectrum suit, and the lines were dropped. *Owner's decision (2026-10-03).*
- **A law firm's "investigation" advert, or a list of cases against a whole industry.** *Review precedent.*
- **A former owner's conduct, or a ruling for its staff:** Swiss regulators' 2017 finding that HNA gave partly false
  information in its bid for gategroup is HNA's, not gategroup's (no controversy); Santos v. Kisco (2016), which held
  its director immune for investigating suspected financial elder abuse, isn't a matter against Kisco (2026-10-08).
  *Review precedent.*
- **Pages that name no matter** (2026-10-08): a docket title alone ("Ramirez Rodriguez et al v. Harper et al" for
  University of Minnesota Physicians, "Armenta v. WillScot Holdings Corporation", "Guirguis v. NCR Voyix") says nothing
  of what is alleged; a legal-information page naming no case, court or filing (lawfold.com's "Team Select Home Care
  Lawsuit 2026": "Wage theft and fraud ... 4,000+ ... Active litigation"); a claimant's own blog describing a claim with
  no record of its filing (court-corruption.com on UAMS); a plaintiffs' firm's case page naming no court, case number or
  filing (zlk.com's "Oklo Inc. Class Action Lawsuit", beside the same firm's same-day "investigation" release); a law firm's banner of its own results on a page about the
  employer ("Court-approved settlement · 2024. \$4,265,000" on jsilvermanlaw.com's Sharp HealthCare layoffs page, as the
  North Shore line); a lawyer's bio listing "\$13.5 million from Hilltop Holdings, Inc. to settle claims" with no case, court
  or subject; a docket and a court's settlement notice that name only the parties (Aghdaei v. Envista Holdings
  Corporation, settled 2026; 2026-10-08). None sets a legal answer (principle 7). *Review precedent.*
- **A law firm's list of named suits with their allegations** does name matters, unlike a banner of its results: Miller &
  Zois's page on GBMC lists Dermota v. GBMC and four more malpractice suits (2026-10-08). *Review precedent.*
- **Asbestos injury suits disclosed in its own annual reports** are one matter, `serious` (many people's suits alleging the
  same harm from its products: systemic allegations), `harm_to_people` (no deaths named in the item), `settled` when the
  filing reports settlements; they count even when the asbestos came in a supplier's component and insurance paid. Harm to
  the people it serves is `serious` (a major set of suits), not `systemic` unless deaths or a regulator's finding are named:
  IDEX's 2004 and 2016 10-Ks, "a number of lawsuits claiming various asbestos-related personal injuries" against it and
  four to nine subsidiaries, most settlements covered by insurance (hand answer, 27f644, 2026-10-10). *Review precedent.*
  A suit brought by a person's estate names a death: Alfa Laval's own 2026 reports carry an asbestos-lawsuits section,
  and in Suprey v. Alfa Laval (Rhode Island, 2017) the personal representative of a man's estate defeated its summary
  judgment motions, so the suits are `serious` and `grave`, and they hide it. Harm to the people served is `serious`,
  not `systemic`, with one death named (2026-10-10, 1d914e; *flagged*: the item names the estate, not the cause of death).
- **A professional association's suit for its members over pay is a representative action:** `serious` for legal
  severity, and worker protection `notable` when it ends in agreed fixes with no amount stated (the educators'
  association's suit over a year of payroll errors at Gaston County Schools, settled 2023; 2026-10-11, 52644d).
- **A law firm's own record is what courts did to the firm, not what it did for clients:** a punitive damages award
  against it (Montana's Supreme Court upholding \$9.9M against Gibson Dunn in 2007 over a suit it filed for a
  client) is `serious`, `deliberate_wrongdoing`, `ruled_against_or_penalised`; a judge's sanctions for bad-faith
  litigation conduct (\$925,078 with Meta, 2023) count by their amount; a disqualification is a matter with no
  amount. Judges' sanctions aren't regulatory enforcement. Clients' malpractice suits are customers' lawsuits
  (product health `some_problems`). Its client alerts and news of clients' wins describe other parties' breaches,
  settlements and monitors: they go on `notme` so no rule reads them as the firm's record (2026-10-11, 52644d;
  *flagged for the owner*: whether a 19-year-old punitive award should still set a firm's legal answers).
- **A pending EEOC suit is a labour regulator's action with no penalty yet:** enforcement `minor`, worker protection
  `minor`, and not a discrimination pattern beside an older suit the employer won (GBMC HealthCare; 2026-10-11,
  52644d).
- **A software vendor's class settlement with the users of a customer's service** over recording their
  communications without consent is a privacy legal matter (`serious` at \$1M+, `harm_to_people`, `settled`), not a
  data breach, a customers' product complaint or harm to the people served (Genesys and the National Domestic
  Violence Hotline's callers, \$2.5M, 2026; 2026-10-11, 52644d; *flagged for the owner*: whether intercepting a
  crisis hotline's calls should weigh more).
- **A telecom regulator's penalty of \$100,000 or more for automated marketing calls to consumers without consent**
  is a regulator's action over how it treats its customers: product health `serious_problems` and enforcement
  `significant` at any age (GoodLife Fitness, CRTC, \$300,000, 2011; 2026-10-11, 52644d; *flagged for the owner*).
- **A court's show-cause proceeding over a lawyer's AI-fabricated citations that ends with the firm unsanctioned**
  (fees repaid, the lawyer reprimanded) is a matter for the pattern count and a `minor` controversy, not a penalty
  or enforcement against the firm (Gordon Rees Scully Mansukhani, Alabama bankruptcy court, 2025; 2026-10-11,
  52644d).
- **A dismissed class action** keeps `serious` (a class action) at `alleged_or_pending`, and is spared from hiding:
  DocuSign's certified shareholder class action, tossed in January 2026 (2026-10-08). *Review precedent.*
  A wrongful-death suit dismissed against the employer on the merits isn't `grave` and doesn't hide it: Dos Santos v.
  STV Engineers (2004), where the courts held a site consultant's general oversight wasn't enough for liability
  (affirmed, leave to appeal denied), is at most one person's dismissed suit, `minor`. The 8.32.0 rule covers suits
  still pending or settled (2026-10-10, 1d914e; flagged).
- **Suits the employer brings** aren't matters against it: UAMS's debt-collection suits against 8,000+ former patients
  (CNN, 2019-23) are a controversy and, in a full read, a question of harm to the people it serves, not its legal
  answer; Symbria's suit against former partners ("a business fallout") isn't either (2026-10-08). *Review precedent.*
- **A proposed settlement** the employer agreed to is settled while the court considers it (Sun Life's \$213.5M premiums
  settlement, 2026), but not once the court declines to approve it: Little v. Unilever's \$3.6M dry-shampoo settlement,
  denied preliminary approval in 2026, is pending (2026-10-08). *Review precedent.*
- **Liability admitted in court** is `ruled_against_or_penalised` while damages are still to be set: the Justice
  Department's December 2025 filing that the government "owed a duty of care ... which it breached" in the U.S. Army
  Black Hawk's collision with American Eagle Flight 5342 (67 killed) makes the families' wrongful-death suits `serious`,
  `grave`, ruled (2026-10-10, 1d914e). *Flagged*: an admission isn't a court's ruling; `settled` and
  `alleged_or_pending` were the alternatives.
- **A government's settlement over a killing by its officer** is a civil death settlement like any other: `serious`,
  `grave`, `settled`, with harm `serious` to the public it serves, so the government hides (State of Georgia: \$4.8M in
  2022 to the widow of a man a state trooper shot dead in a 2020 traffic stop; first read as `harm_to_people` when its
  item didn't name the death, corrected after a follow-up search; 31be2f, 2026-10-10). Search each settlement to its facts:
  a news item that names only the amount can hide a death. *Flagged for the owner*: any state or city with a police
  force will usually have such a settlement, so this rule hides most of them as employers.
- **One employee's alleged crime unrelated to their job**: a UofL physician's arrest. Leave it out of the summaries
  too. *Review precedent.* So is a co-founder's charge over her own charity: Ann Gloag's 2023 trafficking charges
  aren't Stagecoach's controversy (2026-10-06). A tribunal's fine on one partner over his own emails isn't the firm's
  enforcement: the Solicitors Disciplinary Tribunal's £15,000 on a DLA Piper partner (2016) leaves its
  `regulatory_enforcement` at `none_found` and its summary (2026-10-06).

### The other legal questions

- **`legal_status`** describes the matter `legal_severity` names. A deferred prosecution agreement takes
  `criminal_conviction`, as code maps every criminal resolution, though no one was convicted; the tray shows that level
  as Baseline, so nothing is claimed (Flowserve's 2008 Oil-for-Food DPA for its French subsidiary, 2026-10-06). Of two `serious` matters, name the one about deaths:
  US Steel's OSHA citations after the fatal Clairton explosion over its \$40M securities settlement (`grave`; citations
  OSHA has issued are `ruled_against_or_penalised`). *Review precedent (2026-10-05).* The same goes for any graver
  kind: Vaco's \$1.5M wage class action with Google (`harm_to_people`) over its larger \$3.1M settlement over Washington
  job ads without pay ranges (`technical`), and with a PAGA settlement and a recruiters' overtime collective action its
  pay cases are `recurring` (2026-10-06).
- **`legal_pattern`** counts distinct matters, relative to size, with no window. Small OSHA penalties don't make a
  pattern `recurring`: Sulzer's three ($6,000, $6,000, $16,550) leave it `several`, while Alfa Laval's ($477,900,
  $226,500, $172,700, $122,000) make it `recurring` (2026-10-06). For 1,000 or more staff, 1-3 matters
  are `isolated` (Accenture's two for 569,000 staff; Mastercard's three) and 4 or more unrelated ones `several`; for a
  smaller employer, 1-2 and 3 or more. The same kind of matter (wage, discrimination, safety, consumer deception,
  fraud) in 3 or more separate cases is `recurring`: Cracker Barrel's three EEOC disability suits and older
  discrimination cases; Northrop's and Lockheed's False Claims Act settlements. Several actions over one incident (one
  breach, one recall) are one matter. *Review precedent; the counts are v7's (2026-10-03).* A case that ended in
  acquittal or dismissal doesn't count toward `recurring`, nor does a \$0 OSHA entry (Xcel's Cabin Creek trial;
  Valmont's 2019 Columbus citations). *Review precedent (2026-10-05).* A stockholders' class action against a company's
  directors over its own sale (fiduciary duty, a misleading recommendation statement) is the company's matter, as a
  derivative suit is, and follows it through a later rename: the 2017-19 Delaware suits over NCI, Inc.'s sale to a
  private equity firm are Empower AI's, read like a securities class action, at `alleged_or_pending` when dismissed or
  with no outcome in the items (2026-10-11, 932601; *flagged for the owner*: whether routine merger suits should be
  `business_dispute`). A derivative settlement counts as a matter (its
  officers' conduct, the Sime Darby line): F5's 2007-10 options-backdating settlement, beside its securities class
  action, Radware's \$6.4M wilful-infringement verdict, a pregnancy-discrimination suit and its 2025 breach, makes it
  `several` at about 6,600 staff. A shareholders' derivative suit over an executive's bonus, settled with the company's
  insurers paying it back, is one suit alleging serious misconduct, `moderate`, not a class action (Newmark's over its
  former chairman's \$50M bonus; 2026-10-08).
- **`regulatory_enforcement`**: government enforcement for its conduct. Penalties or settlements with a regulator of
  $100,000 or more are `significant` (Hilton's $700,000 with two attorneys general, re-graded 2026-10-03; Northrop's
  $126,000 OSHA settlement); under $100,000 in all, `minor`. A Justice Department citizenship-status settlement counts
  its civil penalty and its back-pay fund together: eTeam's \$232,500 and \$325,000 (2024) are `significant`, legal
  `moderate` and worker protection `notable` (2026-10-11, 932601). OSHA citations ending in a ~$6,500 penalty
  are `minor`, and so is a voluntary resolution agreement with no penalty or admission (the Education Department's Office
  for Civil Rights and Fort Bend ISD, over a family's complaint; it is a customer complaint for what it sells, so
  `some_problems`, 2026-10-06). Several such agreements are repeated citations, `significant`: four Office for Civil
  Rights resolution agreements with Fort Bend ISD (2016 to 2021) and a 2018 federal letter on racial gaps in its
  discipline rates, none with a penalty or admission (2026-10-11, 52644d; *flagged for the owner*: whether
  voluntary agreements should ever add up past `minor`). A subsidiary's or predecessor's matter counts when the evidence ties it to the employer (GE Vernova's
  Alstom Power bribery conviction is `severe`). A DEA settlement, a Medicaid audit settlement and an AG civil-rights suit together are `significant`
  (Virtua). A civil settlement, however large, is `significant`: Booz Allen's $377M False Claims Act settlement.
  A consent order or consent decree with a regulator is `significant` whatever its amount, as the prompt's level says
  (a court-enforceable undertaking is one, below): Arcadis's 2011 consent order with Ohio's attorney general and EPA,
  First Watch's 2006 EEOC consent decree (2026-10-10, 27f644, at 15a740's ask). A merger consent order isn't one: the FTC's
  divestiture orders on BrightSpring's, Giant Eagle's and National Veterinary Associates' deals are a regulator
  conditioning a deal, left out under the merger line unless they harm its workers or the people it serves (2026-10-10,
  27f644 and 15a740; e47e63's Omnicom read the same).
  A Violation Tracker page showing only a total, with no record's kind or agency, isn't a regulator's penalty: private
  suits count there too (Main Line Health's one \$1.03M record, 2026-10-05; AIT Worldwide's \$45M total of two records
  for companies it now owns, 2026-10-08). Since 9.4.1 code holds it (`claim_check.violation_tracker_total`): a legal,
  enforcement or worker-protection answer cited to such a page falls to its fallback; a page listing records (year and
  agency) or its kinds of offence with their amounts names matters and stands (37 of the stored v11 answers fell).
  `severe` needs a criminal resolution against the employer, a debarment, or a sanction beyond money. When only its
  former managers resolved criminal charges and the company settled civilly, the matter is `serious`, not `severe`
  (Booz Allen's simulator case). A regulator's suspension of enrollment is a sanction beyond money, `severe`: CMS
  suspended Elevance Health's Medicare enrollment in 2026 until corrective action (2026-10-05). Its own record shows the
  suspension imposed on 27 February 2026 (CMS's enforcement list) but never in effect: CMS's 13 July 2026 letter says
  Elevance completed the corrective steps, after a \$342M overpayment remittance, so "the intermediate sanctions will not
  take effect" (hand answer 2026-10-10, 0ceac3, kept `severe` by this line; *flagged for the owner*: whether a
  sanction imposed but closed before it took effect is beyond money, or `significant`). So is a federal-contract
  bar: a Labor Department judge's 2019 order against Enterprise Rent-A-Car's Baltimore unit, \$6.6M to 2,336 Black
  management-trainee applicants on a finding of a ten-year pattern and practice of discrimination, which also barred it
  from federal contracts until it showed improvement, is `severe` for enforcement and, with that pattern finding, for
  `legal_severity` (Seriousness `harm_to_people`, `ruled_against_or_penalised`); a wholly owned unit's order is the
  group's (2026-10-10, 0ceac3). So is an audit ban an audit firm accepts in settlement: PwC's 2026 Hong Kong Evergrande
  resolution, about \$166M plus a ban on audit work, is `severe` for enforcement; with no criminal resolution or pattern
  finding its legal answer stays `serious` (2026-10-10, 27f644). So is a state's ban from operating: New York's
  Attorney General barred NaphCare for five years after three jail deaths (2026), `severe` for enforcement and, with its
  findings over the deaths, for `legal_severity` (2026-10-05). So are national privacy regulators shutting down its core operation:
  Colombia's SIC ordering the permanent shutdown of Tools for Humanity's iris-data processing (2026), beside the
  Philippines' cease-and-desist order and Brazil's ban, `severe` for enforcement and, with their findings, for
  `legal_severity` (2026-10-06). So is an education regulator's bar on new admissions until it complies: India's UGC
  barred SVKM's NMIMS from taking new students into its distance and online programmes from 2023 until August 2024,
  `severe` for enforcement, as Elevance's enrollment suspension (2026-10-10, 27f644; *flagged*: it hides NMIMS, though
  the ban covered one line of its teaching and was lifted). So is a care regulator's order halting new admissions at a
  home: Ontario's Ministry of Long-Term Care stopped move-ins at Extendicare Countryside (Sudbury) in 2026, after 120
  non-compliance findings in 18 inspections over two years, `severe` (2026-10-10, 0ceac3; *flagged* with NMIMS: one
  home of its 99). "\$100,000 or more in all" adds up a Violation Tracker page's
  agency rows (WHD, OSHA, EEOC, state agencies), not its private-lawsuit rows, which go to the worker and legal answers:
  PVH's WHD (\$153,240, \$57,498), OSHA (\$50,500) and California (\$46,000) rows are `significant` beside its \$3.25M and
  \$1.85M private wage settlements; Lam Research's are `significant` from Novellus's \$168,000 EEOC row (2008, before Lam
  bought it; the pre-acquisition open question). A total-only page still counts for nothing (above): Allegion's eight
  records totalling \$159,167 leave its enforcement at OSHA's \$7,000 citation, `minor` (2026-10-10, 27f644). Repeated citations are `significant` without a dollar total: FutureCare's Canton Harbor home cited 33 times,
  over four times the national average, and OSHA citing the Northern Arizona VA system in 2025 for the workplace-violence
  failures it cited in 2019 (2026-10-10, 27f644). OSHA's placing it in its Severe Violator
  Enforcement Program (follow-up inspections after willful citations) isn't: International Paper's 2015 Ticonderoga
  citations are `significant` (2026-10-05). A merger challenge is no enforcement (the states' suit over Paramount Skydance's
  takeover of Warner Bros. Discovery, 2026-10-08). A state attorney general's assurance of discontinuance with no payment
  isn't a consent order: Washington's 2018 one with Wingstop over the no-solicitation clause in its franchise agreement is
  `minor` (2026-10-08). A regulator's own suit that is filed and still pending, with no penalty, order or settlement yet,
  is `minor` too, and its allegation counts in the legal and worker answers at its own level: the EEOC's September 2026
  suit over one applicant a catering unit of Elior North America refused to hire; it becomes `significant` only with a
  consent decree or \$100,000 or more (2026-10-11, 932601). An SEC settled order is one, though it imposes no penalty: CBIZ's over shares sold under its
  employee stock purchase plan beyond those registered is `significant` (2026-10-08). So is a regulator's
  court-enforceable undertaking: the ACCC's accepted from Hungry Jack's (2025, section 87B) beside eight infringement
  notices totalling A\$150,240 over a Garfield toy's button batteries is `significant`; amounts are read in their own
  currency, as written (A\$150,240 is about US\$97,000), and the undertaking settles it either way (2026-10-10, 1d914e). A state prosecutor's suit isn't a
  class action, so a pending one isn't spared by the class-action rule: Grupo Mateus' (Maranhão's Ministério Público,
  R\$20M sought over safety failures at its stores) is `serious` and hides it, and as an action over endangering its
  customers it is `serious_problems` for what it sells (2026-10-08). A routine PCAOB inspection report whose visible text shows no finding isn't enforcement (Wipfli). Its own self-report to the SEC and its
  late-filing notice aren't enforcement either (ICON). One OSHA inspection (3 serious items, ~$24,000 after
  settlement) and an FDA warning letter with no penalty are warnings and small fines, `minor`, for a $30B
  manufacturer (Jabil). *Review precedent.*
- **`worker_protection`** (towards its own workers, applicants included) is graded by the amounts involved, whether or
  not it admitted fault. *Owner's decision (2026-10-03): "a large settlement with no finding of fault is serious"; v7
  draws the line at $1 million.*
  - `serious`: $1 million or more in settlements, penalties or back pay (WTW's $8.5M pay-discrimination class
    settlement; UofL's $1.6M retaliation settlement; Walmart's $20M EEOC settlement; H&R Block's $35M wage settlements;
    Aerotek's $3.5M EEOC conciliation), wilful or repeat violations, or a worker's death.
  - `notable`: $100,000 to under $1 million (AutoZone's $600,000 EEOC verdict), many serious safety citations (11 at a
    Velux plant), or a workers' class or collective action not yet settled (Woodforest's overtime collective action).
  - `minor`: a single inspection or complaint, citations or payouts under $100,000 in all, or one person's suit.
  - The amounts add up across separate matters: the ladder is one scale, its bottom rung says "in all", and Violation
    Tracker's parent totals we cite are cumulative. Each matter counts at any age (no time window). Life Time's DOL
    back-wage recovery of $976,000 (2025) and its 2017 trainer settlements of $940,000 make about $1.9M, so `serious`
    (2026-10-10, 15a740 and e47e63). Environment's `major` is a different scale: there, add up one case's penalties
    (howToGradeEvidenceBased 4.4).
  - A strike call over pay isn't a violation: Iberdrola's 2025 strike over wages against inflation leaves `none_found`
    (2026-10-08).
  - A data breach that exposed staff records isn't a worker matter, though staff are the class: Arcis Golf's \$950,000
    settlement (2025) stays in the breach and legal answers, not here, or one matter is graded twice. The ladder covers
    how it treats its workers (pay, hours, discrimination, safety, benefits, retaliation). A hack that cost workers pay
    is a wage matter and counts: UMass Memorial's \$1.2M Kronos settlement (2026-10-10, e47e63's reading, 0ceac3).
  - The line holds for any kind of matter, a paperwork one included: Target's $2.2M class settlement over Washington job
    ads without pay ranges is `serious`. *Owner's decision (2026-10-03): "1m no matter what".* (Its Seriousness, when it
    is the most serious legal matter, still weighs a technical matter at a quarter: section 3.)
  - Since 8.42.7 code holds `serious` for wilful or repeat violations and a worker's death, as it does for safety at
    work (section 6.7): OSHA's release stating them, an inspection page whose current penalty row shows them, or a
    fatality inspection raise a found level too (Alfa Laval's `notable` beside OSHA's three repeat violations, 2026-10-06).
  - Since 2026-10-04 code holds the lines for the item the answer cites: a sum of $1 million or more in its title makes
    a `minor` or `notable` answer `serious`, $100,000 or more makes a `minor` one `notable` (completeness.py; never
    lowered; a Violation Tracker page's total doesn't count, it mixes every kind of matter). The model had answered
    Target `minor` in 3 of 3 runs while citing its $2.2M settlement.
  - A Violation Tracker page's own rows do (2026-10-04): each lists company, offence type, year, agency and amount, and
    its worker offences (wage and hour, benefit plan, workplace safety, employment discrimination, labour relations,
    family leave, child labour, whistleblower, prevailing wage) set the level at the same lines wherever the page is in
    the evidence, cited or not; a consumer-protection or False Claims row doesn't. Advance Auto Parts' $1.7M
    benefit-plan settlement (2024) is `serious`, as Trinity Health's $107M (Saint Francis Hospital) and Lockheed's $62M
    401(k) settlement are. Never lowered (completeness.violation_tracker_worker_level). *Owner's line, applied by code.*
    A page listing offence types without rows shows a record of at least the type's total over its count: two
    wage-and-hour records totalling \$3,050,000 include one of \$1.5M or more (Tapestry), three totalling \$8,572,445 one
    of \$2.8M or more (TopBuild): `serious` (2026-10-08, by review; not in code).
    The same reading sets the legal answer when a listed row's own amount is cut off: North Mississippi Health Services'
    page lists two records totalling \$2,894,683, one a 2012 DOJ civil False Claims Act resolution for its Tupelo hospital,
    so one record is \$1.45M or more: legal `serious`, `deliberate_wrongdoing`, settled, enforcement `significant`, product
    health `some_problems` by the Medicare-billing line (2026-10-17, R2; *flagged*: the row's amount isn't visible).

  A fine for agreeing not to hire competitors' staff is a matter against its workers, graded by the line: Romania's
  2026 no-poach fines on Renault (about 9 million euros) and its Dacia unit are `serious` (2026-10-05). A death at a
  joint venture it then co-owned isn't its own record (the 2017 death at the Renault-Nissan plant near Chennai).
  A death at its own facility whose victim's employer the item doesn't state isn't shown to be its worker's: Myer's 2024
  Ravenhall distribution-centre death counts under physical safety, not worker protection (2026-10-05), as do migrant
  workers' deaths reported on a developer's own megaproject (Qiddiya Investment Company, the Business and Human Rights
  Resource Centre's reports, 2025), which are also a `minor` cost of what it does (2026-10-06).
  Its own workers: a contractor's crew killed at its plant isn't (Xcel's Cabin Creek, RPI's workers; a self-employed
  contractor crushed at the Old Oak Common depot Siemens PLC ran, though its guilty plea is Siemens' criminal resolution
  and the death counts for safety, 2026-10-08; a worker who fell at SpaceXAI's Colossus II data centre, whose employer
  no item states, as Myer's, 2026-10-08), but a volunteer
  doing the work at its camp is (Young Life's 2024 vehicle death, OSHA-cited). *Review precedent (2026-10-05).* Nor are
  the crews of the contractors a firm oversees, unless the item says they were its employees: the Kingston ash-spill
  cleanup workers' health suits that Jacobs settled in 2023 are a legal matter, not its worker protection (2026-10-08).
  A temp agency's own placed worker is its worker wherever the work is: a worker Temporis placed at Decathlon's warehouse
  died on his first day (2023), so its worker protection is `serious` and its safety `serious_concerns`. The
  investigations and the coverage concern the client's site, and the agency says it wasn't told the job meant driving a
  forklift, so the legal answers and controversies don't count against it (owner's rule: only the accused). *Review
  precedent (2026-10-06); part of the owner's open question on temp agencies' safety.*
  A ruling on liability in a workers' class action, with no settlement, amount or finding of wilfulness, is `notable`:
  Thomas v. TEKsystems (2026) found its recruiters weren't exempt from overtime but left wilfulness to trial (Bloomberg
  Tax), though a trade headline said its record "strengthens willfulness finding". Its legal answer stays `serious`
  (ruled against it, about overtime), so it still hides. So is a wage class action with no settlement shown (Gonzales v.
  Fresenius Medical Care). *Review precedent (2026-10-07).*
  A class action saying a platform's users are its unpaid workers counts here, as a misclassification suit does
  (Mercor's): Roblox's proposed 2026 class action under the Fair Labor Standards Act, brought for children who built
  games paid through its Developer Exchange, is `notable`, not yet settled (2026-10-10, 1d914e).

  Not a violation: a union vote, an NLRB representation case (20-RC), or hiring a union-avoidance firm (Wikimedia).
  Those belong under controversies at most. *Review precedent.*
- **`public_controversies`**: `major` is alleged misconduct reported by two or more national general-news outlets
  (AP, Reuters' news desk, CNN, NPR, the BBC, a national paper's news desk), such as UofL's Ramsey-era foundation
  scandal (the university's own suit, a forensic audit, AP coverage) or Walgreens' opioid dispensing (AP, CNN, NPR).
  One national outlet is `minor` (Walmart's CNBC coverage). `minor` is limited or local coverage, such as
  student-paper reports (UGA) or an AG suit covered only in legal press (Virtua). An undated advocacy-site article of
  anonymous workers' accounts (the World Socialist Web Site on Dana's Pottstown plant) isn't one: nothing places it in
  time or shows anyone else reported it (2026-10-06). A securities settlement reported by
  Reuters' legal desk and law-firm notices is `minor` however large; the suit itself is graded as a legal matter
  (Danaher's $172.5M). A product warning or a merger
  falling through is no controversy. *Review precedent.*
  A charity evaluator's advisory naming an allegation, with no item saying who was harmed or naming a case, is a
  `minor` controversy, not a legal matter or harm to the people served; the summary states it as the evaluator's notice.
  Charity Navigator's "Proceed with Caution — Alleged Sexual Abuse/Harassment" on Intermountain Health, citing a 2024
  Salt Lake City TV report (2026-10-10, 15a740). *Flagged for the owner:* say if an abuse advisory alone should be
  graded as a grave legal matter.
  Since 2026-10-04 code holds `major` to this: it stands only when the cited item is a national general-news outlet's
  and the evidence holds two or more such outlets (`completeness.NATIONAL_NEWS`: wires, public broadcasters and national
  papers' news desks in the countries we cover; business, trade, legal and local press and tabloids aren't on it).
  An outlet counts once under two domains or a subdomain: the BBC's reports on Spire Healthcare at bbc.com and bbc.co.uk
  are one outlet, so `minor` (9.3.3, 2026-10-08).
  A press release on an outlet's site isn't its news desk: a company release on The Globe and Mail's investing pages
  beside AP left Xcel Energy's Marshall Fire coverage at one outlet, so `minor` (9.3.5, 2026-10-08).
  An answer citing the regulator's report instead of the press loses `major` to that rule though the outlets are there:
  Cygnet's patient deaths and children's unit, in the Guardian, the BBC and the Independent, are `major`, re-cited to
  the Guardian's item (2026-10-06).
  Else it's `minor`. The model had answered `major` 21 times on the benchmark, 18 wrongly, from attorneys general's
  pages, the FTC, a law firm's notice, a security blog, CNBC or one Reuters story. `major` hides an employer on the
  live site, so this matters beyond the score.
  CBS's local stations publish on cbsnews.com/<market>/ but are local press (CBS Pittsburgh for US Steel; CBS Colorado
  and Minnesota for Xcel), as are Axios's city editions on axios.com/local/ ("Axios Richmond" for VCU Health; code since
  9.2.5), and Business Insider isn't on the list (Young Life). TJX's data-breach settlements on ABC
  News and CBC, and Stellantis's emissions-fraud plea on Reuters and the WSJ, are `major`. *Review precedent (2026-10-05).*
  A breach it suffered, reported with no wrongdoing alleged, isn't alleged misconduct however national the coverage:
  the WSJ and Reuters on a breach at Verisure's partner leave it `minor` (its collusion fine is in legal press only).
  *Review precedent (2026-10-06).*
  Attorneys advertising an investigation of possible claims, with no suit filed, aren't a legal matter or a
  controversy: classaction.org's KnitWell Group "email arbitration" notice (2026) leaves its legal answers at `none_found`.
  *Review precedent (2026-10-07).*
  A reference work stating that national outlets investigated it counts as their reporting: the American Red Cross's
  Wikipedia entry on NPR's and ProPublica's 2014 investigations of its Sandy relief, beside ProPublica's own report on
  its FDA fines, is `major`. One national outlet on alleged misconduct (the WSJ on Alcon's bribery settlement) is
  `minor`, and a news report on a patent settlement is a business dispute, not misconduct (Reuters on Alcon and J&J).
  *Review precedent (2026-10-05).*
  Each outlet must report misconduct: Reuters on the ICO's GBP 18.4M fine over Marriott's Starwood breach, beside the NYT
  on Marriott's strikes ending, is `minor` (code counts any two national outlets in the evidence, so the reviewer
  settles this). Suits alleging it negligently exposed and secretly collected its contractors' data are alleged
  misconduct, not a bare breach: Mercor's, in the WSJ and the Times of India, are `major`. *Review precedent (2026-10-07).*
  A regulator's defect investigation isn't alleged misconduct: AP and CNN on NHTSA's preliminary evaluation of Zoox's
  unexpected braking leave controversies `minor`; it counts under product health (2026-10-07).
- **`data_breaches`**: a breach notice a law firm filed as a client's counsel isn't its own breach (Linklaters on Maine's
  list, "Relationship to entity whose information was compromised: Legal Counsel", 2026-10-06). A vendor's breach of the employer's data counts (MOVEit via PBI for WTW), however long ago
  (v6). A breach of 100,000 or more people's data, or a privacy penalty of $1 million or more, is `major` (Marriott's
  Starwood breach; Target's 2013 breach and its $18.5M settlement); a smaller one is `minor` (Walgreens' 72,000). With no
  size stated, it is `minor`: "reams" isn't a count (Vetco). A threat actor's bare claim is `minor` (UGA), but a
  claim whose data was published and counted is a breach of that size: Eiffage's NextSend leak, 175,942 people, is
  `major`. An intrusion that took source code and technical documents, with no count of people's data, is `minor`
  however wide its coverage: F5's 2025 nation-state breach (its "600,000" counts exposed devices, not people; 2026-10-08).
  *Review precedent.*
  A regulator's privacy penalty of \$1M or more is `major` though the breach's size isn't stated (Tiffany's \$1.85M in
  South Korea; New York's \$1.55M on Travelers). A private suit over how it collected or shared data (CSL Plasma's
  fingerprint class settlement; Cape Cod Healthcare's tracking-tool suit) is a legal matter, not a breach; and a
  ransomware attack that reports no data taken isn't one either (UHS's 2020 Ryuk attack). *Review precedent (2026-10-06).*
  A privacy regulator's fine for marketing to people without their consent is a privacy penalty, graded by the same
  line: the ICO's £30,000 PECR penalty on Halfords for ~500,000 emails is `minor`. *Review precedent (2026-10-05).*
  A threat-intelligence vendor's page counting a domain's "exposure events" (lunarcyber's 52,000 for dana.com) reports
  no breach of the employer's data: `none_found` (Dana, 2026-10-06).
- **`leadership`**: present leadership. Turnover and public disputes are `some_concerns`; misconduct allegations
  against current leaders are `serious_concerns`. A shareholder suit over the company's disclosures that names its
  executives is `some_concerns`: it alleges no personal misconduct (Danaher). A former president's scandal is graded
  as a controversy, not current leadership (UofL). So are allegations about a former leader's private life: a
  co-founder who had left, accused of rape and abuse by his estranged wife, in a report about Rippling's leave
  complaints, isn't Rippling's legal matter or an abuse finding (not in his job, not its staff or the people it
  serves); at most a `minor` controversy, and he goes unnamed (2026-10-10, 15a740). Low CEO approval is review sentiment, not a leadership finding
  (Woodforest). The item must name a current leader: the ICE release on Hobby Lobby's artifacts names none, so it
  sets no leadership answer. One planned CEO succession isn't turnover (ICON's 2025 transition); a CEO put on leave
  during a conduct inquiry and replaced is (Jabil), and so is a board member made chairman and CEO "effective
  immediately" in an announced leadership transition (Dana, November 2024; 2026-10-06). A suit alleging misconduct against its board of directors as a body
  is `some_concerns`, as a shareholder suit naming executives is; it names no current leader, so it isn't `serious_concerns`
  (the American Red Cross's 2024 Haiti-donations class action, 2026-10-05). Nor does a suit naming its founder when no
  item gives the founder a current post: Nidec's shareholders' 2026 suit against Shigenobu Nagamori and a former
  executive, with Mitsuya Kishida named CEO, is `some_concerns` (2026-10-06). A suit naming a governor and agency heads as
  defendants over an institution's conditions alleges the institution's failure, not their personal misconduct:
  Montana State Hospital's 2023 suit against Gov. Gianforte and DPHHS director Brereton is `some_concerns`
  (2026-10-06).
  Allegations naming a current leader count whatever employer they concern: UTHealth Houston's new president is named in
  a Virginia RICO suit over UVA Health, her previous employer, so `serious_concerns`. A court's finding that its founders,
  among them its current CEO, breached their duty of loyalty to their former employer is `serious_concerns` too
  (VitalCaring); the legal matter itself is a `business_dispute`. *Review precedent (2026-10-06).*
  *Review precedent.*
- **`posting_legitimacy` and `hiring_model`**: `likely_scam` and `mlm_or_pay_to_work` rest on signs that agree, not on
  one anonymous post alone. Destination Knot: a firm of 10-50 staff listing 1,373 remote "no experience, uncapped
  earnings" travel roles at once, a forum report that applicants were asked to pay for credit reports, and a business
  database profiling its domain as an online-gambling review site (identity `doubtful`: details conflict). Its own
  "licensed travel agency" pages don't outweigh those. *Review precedent (2026-10-05).* A job board's repost of another
  employer's real opening under its own name (RiseMe's Janus Henderson role on ZipRecruiter) is `minor_doubts`, not
  `likely_ghost_or_stale`. *Review precedent (2026-10-05).*
  A job-posting tracker's count of long-open roles shows slow or evergreen hiring, not filled or fake openings: gategroup's
  third of 239 roles open 90 days or more (a 13.7% median) and one warehouse role at 1,501 days are `minor_doubts`
  (2026-10-06).
  An ad that says it is a talent pipeline or talent pool, "not tied to an immediate vacancy", is the same evergreen
  hiring in the employer's own words: Keywords Studios' GameSim "Talent Pipeline" artist ads are `minor_doubts`, not
  `likely_ghost_or_stale`, as the studio is real and hiring (2026-10-10, 1d914e). A union whose members were all laid off
  doesn't earn `unionised`: its 13 unionised Edmonton QA testers lost their jobs when BioWare ended their contract in 2023,
  and no item shows its staff represented now.
  A foreign unit's Great Place to Work list doesn't earn the group `great_place_to_work`: Raymond James Ltd., the
  Canadian subsidiary of 2,000 staff, was named a Best Workplace in 2025, but nothing shows the US firm of 19,500
  certified, so its summary names the unit and the tag stays off (2026-10-10, 1d914e). Glassdoor's Best Places to Work
  is a review-site award, not the certification.
  The company that owns Great Place to Work doesn't earn the tag: UKG bought it in 2021 and its own report says it is
  ineligible for Certification-based rankings from then on; an earlier list (its 2020 Fortune #6) may be named in a
  summary, never tagged (2026-10-10, 1d914e).
  A firm too small to fill what it lists, reposting the same titles state after state, is `likely_ghost_or_stale`:
  Openkyber (founded 2024, 16 staff on LinkedIn, 1-10 in a contact database) shows 889 to 1,377 openings at once on an
  aggregator, the same IT titles posted for one state after another within minutes through a staffing ATS. Those are
  listings, not distinct jobs. With no fees, credential requests or other agreeing signs it isn't `likely_scam`, which
  alone hides; its certified H-1B filings show a real employer (2026-10-10, 27f644).
  The same holds for a product company's own roles: BJAK, a Malaysian insurance platform of about 281-366 staff
  (PitchBook, Crustdata), shows about 3,100 openings on TrueUp and 2,973 in 90 days on Clera, its Founder's Office and
  AI-app titles reposted remote, country after country, so postings are `likely_ghost_or_stale` (2026-10-10, 1d914e).
  Neither covers a talent marketplace whose listings are the paid contracts it fills: Mercor (a few hundred staff) lists
  about 5,000 hourly expert contracts for AI-training work, distinct by field and rate, 398 of 400 posting pay ($140-$190
  an hour for a medical safety expert), and a research note counts over $2 million a day paid to its contractors. Those
  are real paid engagements, its product, so postings stay `consistent`; a misclassification suit over them goes to
  worker protection, not posting legitimacy (2026-10-10, 15a740).
  The line needs distinct engagements: copies of one participant or expert gig posted city by city are one job listed
  many times, so postings are `minor_doubts` even when the work is real and paid (Prolific Academic's 3,963 listings,
  390 of 400 posting pay; 2026-10-10, 15a740 for 0ceac3).
  Temp ads posted under the wrong entity's name are postings `minor_doubts`: Temporis Fundation, the endowment fund
  (fonds de dotation, 2018) of the Temporis franchise network, carries about 400 temporary trades ads across 46 French
  departments under its Sirene sector of health and social action, rather than the agencies that employ the temps. The
  jobs look real, but a candidate can't tell who the employer is. The fund's own status is graded as found (`own:
  nonprofit_or_charity`, philanthropy gold); the network's reviews and headcount are described as the network's, not set
  as the fund's size (2026-10-10, e47e63).
  Franchise recruitment posted as jobs is `hiring_model` `some_red_flags`, with postings `minor_doubts`: Bras Droit des
  Dirigeants, a network of part-time outsourced executives, runs about 1,000 "Directeur Général (H/F)" style ads across
  90+ French departments whose contract type is "Franchise" with no pay stated. They are real offers to join as a
  franchisee, not ghost listings and not employment; with no fee or credential requests in the items it isn't
  `mlm_or_pay_to_work` or `likely_scam` (2026-10-10, 27f644).
  A franchise entry fee that directories disclose doesn't change that: Experts-Gestion GCL (franchisor of 3-5 staff,
  about 80 consultants) posts 278 "Expert en gestion d'entreprise" ads as "Profession libérale" with no pay, and franchise
  directories give an €18,500 entry fee within about €32,000 to start. A disclosed fee to open a franchised practice is a
  business investment, not a hidden fee for a job, so it stays `some_red_flags` and `minor_doubts`, with the fee in the
  summary (2026-10-11, e47e63).
  When franchise offers are only a small share of a recruitment network's ads, postings are `minor_doubts` and its
  `hiring_model` stays `normal`: Lynx RH (Mistertemp' group) lists 296 client placements and franchise offers, 16 of them
  "Directeur commercial en reconversion" invitations to open an office (2026-10-11, e47e63).
  So is commission-only contractor recruitment posted as jobs: Terraboost Media (165-236 staff) lists 1,218 "Advertising
  Sales Contractors" roles state after state, paid \$800-\$1,500 per sale with "up to \$20k/month" headlines and \$0
  floors. Contractors can be taken on without limit, so the listings are real offers, not `likely_ghost_or_stale` (unlike
  Openkyber's staff titles); with no fee, kit purchase or recruiting of recruiters it isn't `mlm_or_pay_to_work`
  (2026-10-10, 27f644).
  So is a recruiter's commission sales recruitment dressed as salaried support work: Spade Recruiting, which calls itself
  an American Income Life recruiting partner selling "commission-ready insurance candidates" to agencies, posts "Customer
  Service Rep" and "Benefits Representative" ads (some titled $50k-60k a year) that describe AIL as the hiring
  organisation. Its own site contradicts the titles, so `some_red_flags` and `minor_doubts` hold; with no fee it isn't a
  scam. Its ads name AIL as the hiring organisation, so its jobs may belong under a middleman line, but the agency each
  candidate reaches isn't named (2026-10-10, 1d914e; flagged).
  So is a tutoring marketplace's sign-up for self-employed tutors posted as jobs: Superprof (over 200 staff) lists
  "Teachers for private lessons" town after town, but tutors list free, set their own prices and are paid by their
  students, who pay Superprof a monthly Student Pass. Postings are `minor_doubts` (one sign-up listed many times); an
  optional paid Premium Pass for more visibility isn't a fee to work, so it isn't `mlm_or_pay_to_work`. Typed
  `school_or_district` by howToGrade 4.1's tutoring row (scorecard_v11's one-line gloss lists tutoring under
  childcare; the 4.1 row wins, e47e63's catch); reviews from its tutors stand as its reviews
  (2026-10-10, 0ceac3; *flagged for the owner*: whether such marketplaces should be filed as boards and not graded).
  A school posting its partner companies' work-study openings under its own name, to recruit students into its
  courses, gets postings `minor_doubts` (the employer goes unnamed: "recherche pour son entreprise partenaire") with
  `hiring_model` `normal`: ISCOD, a French online business school and apprentice training centre (100-199 staff),
  lists about 1,100 "Alternance ..." roles. France's apprenticeship contracts are paid jobs whose tuition the
  employers' training bodies fund, so this isn't pay-to-train (unlike MileHigh's course fees) and isn't
  `mlm_or_pay_to_work`; it is graded as the school, `university_or_college` with purpose `for_profit_or_online`
  (2026-10-10, 31be2f). *Settled while reading; flagged for the owner*: say if school-posted work-study ads should
  instead be filed as a board (middlemen.txt) and not graded.
  Job ads presenting a coaching platform as the employer while its own terms say it isn't one are a `likely_scam`:
  Placements24 (founded March 2025, 11-50 staff, a \$2.99 paid membership) has 125,300 live listings under its name, ads
  saying it "seeks a Chemical Research Scientist to join its R&D team" in Bloemfontein, and terms stating it is "Not an
  Employer or Recruitment/Placement Agency". It hides with its 534 jobs here (the owner's rule on scams, 2026-10-07).
  A platform listing other employers' roles as its own openings ("VP of Product Management — SpotOn" on its own site), calling
  itself "commission-based" and funnelling job seekers to surveys, clinical trials and cash advances, whose careers page leads
  with "you could qualify for a government grant of up to \$7,395", is a `likely_scam`: the signs agree (NoGigiddy, the third
  set's hand scorecard, checked 2026-10-10 before 9.18.0 put it live).
  An MLM-software vendor's article saying an insurer "uses a multi-level recruitment model for its sales agents" "like many
  insurance companies", with an anonymous forum post calling it a scam, isn't two agreeing signs of `mlm_or_pay_to_work`;
  reporting that its agencies' salespeople are likely misclassified as contractors is `some_red_flags` (American Income Life,
  2026-10-10: the hand scorecard's `mlm_or_pay_to_work` not taken).
  So do sign-ups for paid studies advertised as jobs: Apex Focus Group's portal of 101,443 remote "data entry" and
  assistant "jobs" joins an email list of third-party offers its terms say it neither runs nor pays for, and Focus Group
  Panel's "Remote Online Data Entry" and "Entry-Level Research Assistant" ads are focus-group sign-ups for listings of
  others' studies: `likely_scam`, both hidden with their jobs (2026-10-08). A placeholder posting on its own board
  (Family Resource Home Care's "Zingage Test", text "Test") is `minor_doubts`, not a ghost job for the employer, and
  the job filter should drop it (2026-10-08).
  A refundable deposit to start an unpaid volunteer role at a registered charity is `some_red_flags`, not pay-to-work:
  JerseySTEM's \$100, returned after six months of membership (2026-10-08).
  A training school whose job ads recruit students for its paid courses is `likely_ghost_or_stale` for posting and
  `some_red_flags` (pay-to-train) for hiring, not `likely_scam` or `mlm_or_pay_to_work`, when its ads say so: MileHigh
  Adjusters Houston's thousands of town-by-town "Independent Insurance Claims Adjuster" ads invite newcomers "through
  licensing and professional training", its own FAQ says an adjuster's employment is with adjusting firms, and an outside
  profile says its revenue is tuition (course financing on its pages). A real school with a facility, disclosing the
  training path, isn't the Placements24 pattern (terms denying it is an employer, ads for specific roles it doesn't have).
  Typed `school_or_district` (adult courses); its instructor ads are its own jobs (2026-10-10, 31be2f).
- **`product_service_health`**: `serious_problems` takes a regulator's or attorney general's action over deceiving or
  harming its customers (an order, a suit, or a penalty or settlement of $100,000 or more: H&R Block's FTC order, Mavis's
  attorney-general settlements, the opioid-dispensing settlements of Walgreens, Albertsons and Walmart), an FDA warning
  letter (CVS), repeated safety citations about its products or care (Trinity Health), or a product failure that halted
  operations (GE Vernova's Vineyard Wind blade). Customers' own class actions (Macy's thread counts), a recall, a
  health-inspection closure or a penalty under $100,000 are `some_problems`, even beside awards for what it sells:
  Baystate Health's patients' Meta and Google data-sharing class action, which survived dismissal in 2026, beside three
  hospitals' Healthgrades patient-safety awards (2026-10-06). A state attorney general's antitrust settlement over harm to
  patients is `serious_problems` beside strong patient ratings: Florida Cancer Specialists' \$20M settlement over its
  treatment-allocation conspiracy, beside 4.8 from 2,093 Trustindex reviews (2026-10-06). `strong_reputation` needs independent
  awards, rankings or ratings of what it sells (Accenture's Gartner leader rating; Actalent's ClearlyRated awards), not
  its own claims, investor awards or its size. *Review precedent; the lines are v7's (2026-10-03).* Since 9.4.1 code holds
  it (`scorecard.INDEPENDENT_ONLY`, `claim_check.WIRE_IS_OWN`): `strong_reputation` or above cited to its own page or a
  press release falls to `normal` (83 of 245 stored v11 answers; the fix made most often by hand).
  A regulator's finding that it was slow to recall unsafe vehicles is about its customers' safety, not compliance:
  NHTSA's 2020 consent order with Daimler Trucks North America (up to \$30M) is `serious_problems`. With no one
  reported hurt it isn't harm to the people served (section 4.1), and recalls a regulator found late earn no
  `precautionary` credit: `none_found` (2026-10-06).
  Since 2026-10-05: a regulator's penalty over a product's compliance rather than its customers (CARB's \$525,000 over
  Greif's fuel containers' emissions specs) and purchasers' price-fixing class actions (Westlake's PVC pipe) are
  `some_problems`; a state insurance regulator's \$24M settlement over a marketing scheme that defrauded payers is
  `serious_problems` (AbbVie); a hospital's self-disclosed Medicare billing settlement is `some_problems`: the payer
  isn't the people it serves, and no patient was deceived or harmed (DCH Health System's \$384,901 with HHS-OIG,
  2026-10-06); an NRC notice of nonconformance, weaker than a notice of violation, is `some_problems`
  (Flowserve's 2018 actuator finding, 2026-10-06); a temporary outage of a safety-critical service that a regulator
  looks into at its customers, with no one hurt and no action against the vendor, is `some_problems` even beside high
  customer ratings, and rules out the harm-reduction medal while harm to the people served stays `none_found`
  (Everbridge's alerting outage of 26 June 2026, which the NRC reviewed at five nuclear plants; 2026-10-11, 932601;
  *flagged for the owner*: whether it is `serious_problems`, "a product failure that halted operations"); an FDA untitled letter, weaker than a warning letter, is `some_problems` (AbbVie's
  Ubrelvy ad); a Gartner "Visionary" placement isn't a leader rating (AVEVA). A PCAOB penalty over an audit firm's
  quality control (Baker Tilly's \$500,000, 2025) is about its product's compliance with standards: `some_problems`,
  Seriousness `technical`. A software failure that made a robotaxi operator pause all its driverless service is a product
  failure that halted operations: Zoox's April 2025 Las Vegas collision and recall, beside three more recalls, is
  `serious_problems` (2026-10-07). Avantor's \$5.3M False Claims Act
  settlement over overcharging federal agencies was graded `serious_problems` as Lockheed's sheet is (so was BP Energy's
  \$102M settlement with California over overcharging the state for natural gas, 2026-10-06), pending the
  owner's False Claims Act question below, and so was Huntington Ingalls' \$9.2M settlement over overbilling the Navy and
  Coast Guard for labor (99% of its sales are military, 2026-10-05).
  A government agency's consumer-protection penalty of $100,000 or more on the employer's Violation Tracker page sets
  `serious_problems` in code (section 9). False Claims Act settlements aren't read by that rule: Lockheed Martin's sheet
  counts them (the US government is its main customer), Northrop Grumman's doesn't. *Open question for the owner.*
  Yale's \$308K Controlled Substances Act settlement over controls that let a nurse refill patients' fentanyl vials
  with saline is `serious_problems`: the failure reached patients, unlike a specification-compliance penalty. The
  people a government serves bringing their own class actions is `some_problems` (State of Oregon's prisoners' COVID
  and foster-care class actions). *Review precedent (2026-10-05).*
  A subsidiary's old recalls count at any age while the evidence ties the unit to it: TRUMPF Medical Systems' 2012 and
  2014 FDA device recalls make TRUMPF's product health `some_problems`, and the 2012 CPSC recall after a reported injury
  makes its harm to people served `isolated` (corrected 2026-10-06; the first reading had applied a window).
- **Org Health facts.**
  - Independent audited accounts are one independent check (`some`); add a LEED or AAAHC certification and it is
    `strong`. Since 8.25.7 code holds `strong` to it: it stands only when an item in the evidence names a
    certification, accreditation or rating, else `some` (74 published answers fell, Pernod Ricard's credit-rating upgrade
    among them; `completeness.overstated_auditing`). The check must be stated: its own sustainability report, or audits it runs on its suppliers, aren't an
    independent check of it (ASSA ABLOY), and neither is a list of its penalties (Violation Tracker, Danaher). A
    subsidiary's page saying it follows ISO 45001 isn't a certification (Eiffage), and a local business-enterprise
    registration isn't an independent check (Kimley-Horn's DC CBE).
  - `operating_history` counts the businesses it is made of, not its listing date: Huntington Ingalls listed in 2011 as
    Northrop Grumman's shipbuilding spin-off, but its shipyards have built ships for over a century, so it is
    `over_20_years`; our SEC item's "at least 16 years" is a lower bound. *Review precedent (2026-10-05).*
  - An EcoVadis medal is an independent check like a B Corp rating: beside a listed company's audited accounts it makes
    `third_party_auditing: strong` (Johnson Electric's gold, 2026-10-06).
  - `financial_health: strong` needs a reported profit or surplus, strong cash reserves or a strong credit rating.
    Nationwide's A+ from S&P and A.M. Best is one (2026-10-06); the ratings are also one independent check of it
    (`third_party_auditing: some`), not two.
    Revenue or size alone is `stable`: a company profile page with a headcount doesn't show strength (Wistron NeWeb),
    and neither does large revenue (18 of the 45 hand-scored answers had taken it as strong). A summary sentence
    calling the finances strong from sources that state none of these fails a rule. *Owner's decision (2026-10-03).*
    Since 2026-10-04 code holds the answer to it too: with no filing behind it, `strong` becomes `stable` unless its
    cited item states a profit, surplus, earnings, cash reserves or a credit rating (`own_data.SHOWS_STRENGTH`). The
    model had called finances strong from Tracxn profiles (Citi, Synergie, Tata Capital), Wikipedia (Intermarché), an
    Indeed careers page (Circle K) and About pages. Benchmark Org Health gap 4.45 -> 4.31, sealed set 3.38 -> 3.09.
    Our own IRS 990 item states revenue and expenses, not the word: revenue over expenses is the reported surplus
    (8.33.1). Code had made 11 nonprofits `stable` for citing a 990 surplus (Loyola Marymount's $79.8M on $679.8M,
    Dana-Farber's, NYU's), unless the 990 is too small to be the whole employer. One year's surplus is `strong`, not
    Titanium (experiments/2026-10-05_990_surplus.ipynb).
  - `transparency: high` is "named leadership plus annual reports, audited accounts or regulatory filings". The
    evidence must show one: our own SEC, IRS 990 or Charity Commission items, or an item stating an annual, integrated
    or annual impact report, audited accounts, a 10-K or similar, an investor-relations page (by its title: a site
    menu's "Investor Relations" on every page doesn't count, Start People's on recruit-holdings.com), or a charity's
    GuideStar or Charity Navigator profile; a ProPublica 990 line counts by the figures it states, so a same-named
    club's bare listing doesn't (Circle K, 8.24.1). Without one it's `moderate`. A listed parent's reports don't make its staffing
    subsidiary `high` (CRIT INTERIM, micro1, Reed), nor any other subsidiary: Air Liquide's integrated report about Airgas
    leaves Airgas `moderate` (2026-10-05). NTT DATA's Integrated Report and LifeWise Academy's financials page
    count. Code applies this (`own_data.filing_in_evidence`, 2026-10-04): on the runs alone, Org Health's gap fell
    from 3.55 to 3.48 on the development set and from 3.09 to 2.92 on the sealed set. *Review precedent.*
  - A public company's net income in its latest annual report (SEC figures) sets `financial_health`: a profit is
    `strong`, a loss `uncertain`, unless the evidence shows distress or a closure (section 9). A profit stated as
    NPAT (ALS Global's record FY26 result, underlying NPAT up 25.8%), or as net profit in another language (Eiffage's
    чистая прибыль, résultat net, Jahresüberschuss, beneficio neto, utile netto, lucro líquido, nettowinst) counts
    (9.1.2, 9.1.3). This replaces the
    precedent that kept ICON `stable` through its revenue restatement; the restatement is still graded as a legal
    matter. *Owner's decision (2026-10-03).* "Latest" is the newest fiscal year in any of its filings: Alcon's item had
    stated its 2010 US GAAP profit though its IFRS figures run to 2025, and an annual report over two years old (a
    company bought or taken private) shows nothing about its finances now (8.25.13). Nor is a year behind the latest
    annual report: Broadcom's item had stated FY2024 beside its FY2025 10-K's headcount (8.25.14). The same goes for an auditor's report: Singing River's
    FY2022 audit mentioning substantial doubt is four years old, so its finances are `stable` on what is current (review
    precedent, 2026-10-05). So is a bankruptcy since resolved: In-Shape Health Clubs' 2020 Chapter 11, after which it was sold
    as a going concern and merged, is `stable`, not `distressed` (2026-10-06). An operator whose business went to a buyer
    in its bankruptcy is no longer the employer: CarePoint Health's hospitals went to Hudson Regional Health in its 2024
    Chapter 11 ("CarePoint Health is now Hudson Regional Health"), so the current ads on its careers board are renamed to
    the buyer (data/employer-renames.txt, as Karman for AMRO), and its own held answer was discarded, not graded
    (2026-10-06).
    A rating agency's default rating is `distressed` though the company keeps trading: S&P moved Xerox to selective default
    ('SD') in June 2026 after it bought back notes below face value, Moody's had cut it to Caa2, and it lost \$1.0B in 2025
    and \$1.3B in 2024 (2026-10-11, 1d914e).
  - `ownership_changes` is about who owns the employer. Its level for a sale or merger is `bought_by_another_company`
    (v6; it was `acquired_or_merged`), and buying another company doesn't count: "Mavis Tire acquires Midas" and GI
    Group buying Kelly's European business had been answered as the employer being bought. A rule fails an ownership
    answer that cites an item in which the employer is the buyer. ICON's 2021 purchase of PRA is outside 3 years
    anyway. *Owner's decision (2026-10-03).* An agreed purchase awaiting a government's approval isn't a change yet:
    Apollo's deal for Prosol, Grand Frais's main fresh-produce wholesaler, announced in late 2025 and subject to French
    approval, leaves Grand Frais `stable`, its summary saying the deal is pending (2026-10-08).
  - A parent entity's Form 990 deficit doesn't make a hospital system `uncertain` (Virtua), nor does a parent
    corporation's own small 990 show the system's finances either way (Bryan Health's; Cayuga Health System's 2.6M USD:
    `stable`, 2026-10-08). An agency's ad citing its parent's A.M. Best A+ isn't the agency's finances (Globe Life AIL -
    Lisa Russel: `stable`).
  - Adjusted EBITDA isn't a reported profit: Loews Hotels' \$372M leaves its finances `stable` (2026-10-06). Since 9.4.2
    code holds it: EBITDA is no longer among the words that let `strong` stand (`own_data.SHOWS_STRENGTH`; 5 stored answers).
  - `layoffs` are measured against the whole staff: 600 roles by 2028, largely by attrition (~5% of Swiss Life's 11,000),
    and 160 at one Valmont plant (1.5%) are `small` (2026-10-05), as is Linklaters' consultation over up to 270 of about 6,000 (2026-10-06), and so is a third of the American Red Cross's 3,000
    headquarters jobs against a staff of more than 10,000 (2008). Two plant cuts, over 100 at Auburn Hills and 81 at a
    closed Illinois plant, are under 1% of Dana's 26,900: `small`, and two rounds aren't "several" (2026-10-06). Six WARN
    notices in six states over almost five years (Atrium Hospitality, 2020-2024: 748 workers, 125 on average, of nearly
    10,000) are single-site notices adding to a notable share: `significant`. `repeated_or_mass` is the company cutting
    jobs in several rounds (Stripe's 14% and then 300 more; Baystate Health's third round in April 2025 after a first of
    134 leadership posts, and more in June 2026), however small each, or most of the workforce (2026-10-06). Three rounds
    at one plant within a year (PACCAR's Sainte-Thérèse plant, 300 in the third, late 2025) are `significant`: repeated, but
    one plant's cuts, not the company's (2026-10-06). Two
    company-wide rounds are judged by their share: Sharp HealthCare's 315 and about 260 of its 21,000+ staff (2025,
    2026) are `small` (2026-10-06).
  - A distributor's catalogue isn't a `strong_reputation`; outside rankings and awards are (UofL's R1, Military
    Friendly Gold). An investor award isn't about what it sells (ASSA ABLOY's stock-market awards prize), and
    neither is its CEO quoting its own satisfaction surveys (Fielmann), nor a school district's own word that its students
    outperform state averages (Fort Bend ISD, 2026-10-06), nor one client's best-supplier award (Genius Auto Finance's
    to Chubb Fire & Security, 2022: a customer's thanks, not a rating of what it sells, 2026-10-06).

  *Review precedent.*

### Top tiers above "nothing found" (scorecard v9)

*Owner's decision (2026-10-05): "org health can only go up to a maximum of 85 points. Let's add a few more platinum tiers
so it can score higher."* With every Org Health answer at its best v7 level an employer scored 85.0; v9's tiers take the
ceiling to 93.9. A Platinum earns 4 points over the level below it, a new Gold 2 (before the soft ceiling).

| Tray label | Level | Medal | The bar |
|---|---|---|---|
| Customer Reputation | `exceptional_reputation` | Platinum | Among the best at what it does by independent measure: a top national ranking or rating (a top-ranked hospital, a #1 J.D. Power or ACSI ranking), or consistently top ratings across independent sources. One award or a "best of" list is `strong_reputation`. |
| Workplace Practices | `exemplary_practices` | Platinum | No violations toward its workers, and outside signs of strong preventive practices: OSHA's VPP Star or SHARP, an ISO 45001 certification, or safety or fair-labour awards from an outside body. |
| Regulatory History | `exemplary_compliance` | Platinum | No enforcement, and strong outside signs it goes beyond the rules: a regulator's recognition or partnership award, an ISO 37301 or ISO 14001 certification, or an independent ethics ranking (Ethisphere). |
| Press Coverage | `positive` | Gold | No controversy, and press coverage praising how it treats its staff, customers or community. |
| Press Coverage | `very_positive` | Platinum | No controversy, and two or more national general-news outlets praising it (the same outlets that make a controversy `major`). |
| Ownership | `family_or_generational` | Gold | The same owners, and family-owned: its founding family's, or run by one family for generations; not private equity. |
| Workforce Steadiness | `exceptional_retention` | Platinum (8.31.0) | No layoffs, and documented efforts to keep its staff through exceptional treatment and support: a stated no-layoff or job-security policy, named retention programmes, or low turnover or retention awards from an outside source. |
| Data & Privacy | `strong_protection` | Gold (8.31.0) | No breach, and an outside source showing strong data protection: an independent security or privacy certification or audit (ISO 27001, SOC 2 Type II) or recognition of its privacy practices. |
| Data & Privacy | `exceptional_protection` | Platinum (8.31.0) | No breach, independent certifications or audits together with outside recognition of its privacy practices, or a privacy record praised by regulators or independent reviewers. |
| Leadership | `exceptional` | Gold (8.31.0) | Stable, and an outside source showing highly dedicated and skilled leadership: leaders recognised for their record, a long tenure with a strong record, or 90%+ CEO approval on a review site with many reviews. |

- Every one cites its evidence, and all but family ownership and Workforce Steadiness need an outside source: the
  employer's own site, careers pages or job ads can't set them (`claim_check`, `scorecard.INDEPENDENT_ONLY`). Its own
  site saying it is family-owned, or stating a no-layoff policy, is a fact it can state. *Owner's decisions (2026-10-05:
  the first five; 8.31.0: "Workforce Steadiness platinum ...", "Data & Privacy: Gold ... Platinum ...", "Leadership: Gold
  ...").*
- A record lowers a Platinum as it lowers "nothing found": an OSHA penalty or a worker offence on Violation Tracker
  makes `exemplary_practices` and `exemplary_compliance` what the record sets (`completeness.ABOVE_NOTHING`).
- Its own sustainability report, its press releases, an investor award or the audits it runs on its suppliers aren't
  outside signs.

### Titanium, and the 8.33.0 ranks

*Since 8.35.0 every tier in this section and the one above is asked in a call of its own (`python/top_tiers.py`),
from the identity section, our public records and the strengths search, and stands only where the main answer allows
it (scoringPipeline.md layer 5). The bars below are that call's.*

*Owner's decisions (2026-10-05): "Add a new rank above platinum: Titanium. There's an existing issue where there's a
platinum medal above a platinum medal. Transform the rank above to Titanium", and the ranks below.* The tray's medals
run Baseline, Bronze, Silver, Gold, Platinum, Titanium, one per distinct worth from the bottom of each question
(`CompanyScorecard.MEDALS`). Before, they stopped at Platinum, so Treatment's `very_respectful` showed a second Platinum
above `respectful`. A Titanium earns 2 points over the Platinum below it (6 over the old top where that Platinum is new
too); a new Platinum 4 and a new Gold 2 over the old top, as before. All of them need an outside source
(`scorecard.INDEPENDENT_ONLY`): its own reports, press releases and pages can't set them.

| Tray label | Level | Medal | The bar |
|---|---|---|---|
| Customer Reputation | `world_class_reputation` | Titanium | The best at what it does by every independent measure: the top national or international ranking in its field, held year after year, or the highest independent ratings everywhere it is rated. |
| Finances | `exceptional_strength` | Titanium | Exceptional financial strength by independent measure: a top credit rating (AAA or AA), or years of strong profits or surpluses with large reserves and no debt trouble, shown by filings or an outside source. A filing's `strong` doesn't lower it (`own_data`). |
| Press Coverage | `praised_for_the_vulnerable` | Titanium | No controversy, and national news coverage praising it for serving the most vulnerable or underserved communities, preventing deep harm, or widely employing vulnerable people. *"press coverage noting serving the most vulnerable / underserved communites / preventing deep harm / widely employering the vulnerable".* |
| Openness | `self_auditing` | Platinum | Named leadership and published reports, and it audits itself in public: it publishes its own audits (impact, pay equity, safety, supply chain) and has independent third parties audit it, with their reports or verifications published. *"signals publicly self auditing + invites 3rd parties to audit".* |
| Safety (Quality of life) | `strong_safety` | Gold | No safety findings, and safety above and beyond the norm shown by an outside source: an ISO 45001 certification or safety awards. |
| Safety (Quality of life) | `exceptional_safety` | Platinum | No safety findings, and exceptional, independently recognised safety: OSHA's VPP Star, industry-leading injury rates or major safety awards. |
| Depth of Need (Impact) | `desperate` | Titanium | A desperate need among the most desperately vulnerable: people facing death, starvation, homelessness, violence or abuse with no other help (refugees in crisis, the dying, children at risk). *"Signals a desperate need of the most desperately vulnerable populations".* |
| Environmental & Social Footprint (Impact) | `positive_footprint` | Platinum | No harm from its core business, and solid outside signs it goes above and beyond for a positive environmental or social footprint: an independent certification such as B Corp, verified emission cuts, recognised community programmes. |
| Environmental & Social Footprint (Impact) | `exceptional_footprint` | Titanium | No harm from its core business, and exceptional, independently recognised efforts: verified net-zero or regenerative operations, a top B Corp score, major independent awards. |
| Safety of Those Served (Impact) | `exceptional_care` | Titanium | Exceptional efforts to keep the people it serves safe, recognised by an outside source (a Leapfrog A or Top Hospital, a regulator's highest rating), with no one reported hurt. |

- The new levels count wherever the level below them does: the Impact floor's "no notable harm" and the implied levels
  take `positive_footprint` and `exceptional_footprint` as `none`, `exceptional_care` as `precautionary`, and both
  Safety tiers as `low_risk` (`_v9_overrides`, `above`).
- **100 is still the best possible score, and it needs every highest medal** (*"re-balance scores so that 100 is still
  the best possible score (requires every highest medal)"*). The bend's top is the best answers' points, so it rises
  with each new tier and an employer with every top medal scores exactly 100, the worst answers 10
  (`test_every_score_runs_from_10_to_100`). An employer below the new tops dips a little when they rise
  (experiments/2026-10-05_titanium_ranks.ipynb).

### Reading the large employers' ranks (2026-10-05)

*Review precedents* from the hand read of 257 ranks the tier call found for large employers
(experiments/2026-10-05_large_tiers_review.ipynb: 188 kept, 3 lowered, 63 dropped, 3 left to their re-research after a
rename). A dropped rank leaves the main answer as it was.

- **A ranking is current or it doesn't show a reputation now.** Customer Reputation's ranks need recognition still held:
  Gundersen's 2008-2017 and Mosaic Life Care's 2015 awards show nothing current (dropped), where Drury's 2014 item stands
  because the same evidence has its J.D. Power award running to a 17th straight year in 2022. The same holds for a 2015
  Leapfrog A (Safety of Those Served) and a predecessor's 2014 employer seals (Press Coverage).
- **Every hospital it is rated at, or not:** a system's Leapfrog A grades at all its rated hospitals lead harm reduction;
  A grades at some of them don't, though they still count for its care's quality (2026-10-08). Both of the systems this
  was settled on, VCU Health and Tufts Medicine, had their grades only on their own news pages, so neither medal stood
  (section 10, item 21; corrected the same day).
- **A state, regional or one-specialty ranking isn't a top national one** (Nebraska Medicine, St. Elizabeth,
  ChristianaCare, EvergreenHealth; Stanford Health Care's #9 in one specialty); "nationally ranked" with no ranking named
  isn't one either. A specialist ranked in its own field is (Dana-Farber among cancer centres, Boston Children's).
  A place among Healthgrades' America's 50 Best Hospitals, stated on Healthgrades' own page for the hospital, is a top
  national ranking for quality, so Essential Needs `platinum`; the hospital's own news pages about it don't count
  (EvergreenHealth's Kirkland medical centre; 2026-10-11, 932601; *flagged for the owner*: whether a commercial
  rater's award should rank with the US News Honor Roll).
- **Its own words about an outside ranking are its own claims.** Hospital for Special Surgery's US News #1 appears only
  on its own site, X account and Indeed page; The Christ Hospital's ratings only in its own presentation to a
  legislative committee. Both dropped until an outside item states them; the ranking body's own list, a news report or
  a rating site counts.
- **Customers empowered: the item must say what is taught or given, to whom.** Ranking pages (US News, Times Higher
  Education) aren't programmes (Cornell, NYU, Yale dropped), but an accreditor's record, the College Scorecard's outcomes
  or a state accountability rating are outside results for `transformative` (Northeastern, Colorado State, Houston ISD).
  Training future staff (Familiehulp's care-worker courses, Phoebe Putney's high-school pathway) isn't for the people it
  serves; classes a store sells are its product (Michaels); a marketing whitepaper isn't a programme (SentinelOne).
  Free product training for its users counts as `some` (Autodesk, Celonis, ServiceNow).
  Government outcome data below the expected level: France's InserJeunes reports Aureïs Formation's apprentices at 57%
  employed against 60% expected for comparable schools. That is outside-reported outcome data (impact measurement
  `gold`), but its Customers Empowered medal was held at `gold` (published outcome rates) instead of the `platinum`
  line's "outside-reported outcomes", since the outcome itself falls short (2026-10-11, e47e63; *flagged for the
  owner*: should the medal's top levels need outcomes at or above the comparison, as CMS ratings in the bottom half
  don't count for impact measurement?).
- **Harm reduced `major` needs reducing serious harm to be central to its work.** Boys & Girls Clubs' evaluated fall in
  juvenile crime is `significant`: an outcome of its youth work, not its aim. Crisis care with volumes but no reported
  results is `some` (Connections Health Solutions).
- **Depth of need `desperate` describes whom it mainly serves**, not one programme of a broad provider: a hospital's
  hospice, a council's domestic-abuse support or a health department's homeless outreach leave it at its main level
  (eight dropped); World Vision's humanitarian aid stands.
- **Leadership needs the leaders it has now.** An award to a chief executive who has since stepped down (Dick's, 2017;
  T-Mobile, 2021) doesn't show the current leadership, and one functional executive's regional peer award (a CISO's or
  CTO's ORBIE) isn't the company's leadership.
- **A medal over a known research gap waits.** Target's evidence has none of the widely reported 2023 and 2025 boycotts,
  so its "no controversy in the evidence" rests on what the search missed: its Press Coverage rank is held back.
- **Pace & Hours `short_week` is a policy for most staff**: Medivet's four-day week is for its vets (dropped); full
  benefits from 30 hours a week is "the choice to work fewer hours keeping its benefits" (Presbyterian Homes).
- **Career Growth's capped reimbursement (the owner's decision, 2026-10-07):** it counts, from $10,000 a year: "capped
  reimbursement should absolutely count, but the amount is what should matter. If it's just like 5000, then that's not
  quite enough, but 10k maybe?" So Amazon, MultiCare, Sentara, Texas Roadhouse and Presbyterian Homes ($5,250) and HSHS
  ($4,000) are Gold, not Platinum; full tuition, $10,000 or more, or a named programme with leadership training and paid
  certifications stands (`completeness.overstated_tuition` in code: Ascension, UMB and Hannaford, at $5,250, go to Gold
  at the next reapply).

### Reading the large employers' rule changes (2026-10-06)

*Review precedents* from the hand read of the code rules' changes to 361 large employers' published answers
(experiments/2026-10-06_large_reapply_review.ipynb). Of 82 raised findings, 77 stood as the rules set them; five didn't:

- **A sum counts when it is paid, not when it is claimed or escaped** (8.39.1, now code): "Carter's Escapes $12M Wage Theft
  Class Action" (dismissed), "contractor sues NSW Government for $4 million" (sought), a client's \$180 million malpractice claim against DLA Piper (pending, so one suit: its pending suit alleging an
  applicant was wronged sets `moderate`, 2026-10-06), "Deutsche Bank and former banker
  settle $176 million lawsuit for undisclosed sum" (the claim, not the payment). A citation by a labour agency is a sum
  assessed (Marriott's $12.5M worker-recall citation stands).
- **An OSHA fatality report OSHA didn't inspect ("Scope: No Insp") is no record** (8.39.1, now code; Mauser Packaging),
  as Sage Hospitality's precedent already said.
- **An OSHA record under a near name isn't the employer's without more** (Clark Construction Co., Inc., in OSHA's
  southeast region, for Clark Construction Group, LLC): left as published. Nor is a citation under construction
  standards (29 CFR 1926) to a same-named "Johnson Electric, Inc." in 1990 the motor maker Johnson Electric's (its
  US unit is Johnson Electric North America): worker protection and enforcement `none_found`, safety `low_risk`
  (2026-10-06; completeness would raise them again on a reapply, see agent/ideas.md).
  Nor a 1994 citation to "Samaritan Health System, Inc.", a name the Phoenix system that became Banner Health also
  bore, for Watertown's Samaritan Health: its legal, enforcement and worker answers `none_found` (2026-10-06).
- **Matters from before an acquisition stay on the parent's Violation Tracker page** (TRW's 2001 benefit-plan settlement on
  Northrop Grumman's, a year before it bought TRW; Covidien's 2014 wage settlement on Medtronic's): the rule counts a
  subsidiary's rows, so they stand. *Open question for the owner, below.* The same goes for a subsidiary's customer
  class action: the dentists' class action over Nobel Biocare's NobelDirect implant (filed 2010, settled; the unit
  joined Danaher in 2014 and Envista in 2019) sets Envista's legal answer, product health and harm to the people
  served (2026-10-11, 932601; *flagged with the same open question*: a \$1.3M settlement by a since-acquired unit
  weighs on a 12,000-person group).

## 4. Harm to the people served (Impact)

1. **Bodily or health harm only.** Financial, fraud, billing, fee, privacy and consumer cases belong in the legal
   questions, and so does property damage (Kimley-Horn's Miramar suit over corroded pipes). So do consent and discrimination cases (Virtua's drug-testing suit; Loews Hotels' 2026 ADA class action over scented air and chemically sensitive guests, 2026-10-06). Clerical errors don't count, and
   animals aren't "people served" (Vetco), so a recall of animal feed isn't harm to people (Cargill's Nutrena feed).
   *Owner's decision (2026-10-02).* Bystanders hurt by its operations aren't the people it serves either: the hotel
   guests hurt by an Airgas truck's ammonia leak go under core-business `harm` and the legal answers (2026-10-05).
   Since v11 (9.0.0) there is no separate core-business harm answer: the hand answer's one `harm=` field takes it. So
   people outside its customers who are killed or hurt by its own operations (its vehicles, aircraft, plants, sites or
   structures) set `harm=` by the same levels as the people it serves, and the legal answers carry the suits. Airgas's
   hand row is `harm=serious` on the leak victims' suit; a carrier's crash, a building it put up collapsing on a
   motorist and a fire at its site go the same way. Harm that came through someone else's act doesn't: a dram-shop suit
   over a crash by a driver it had served (Dave & Buster's, 15a740) or a suit over a shooting with a gun a straw buyer
   bought from it stays in the legal answers with `harm=none` (2026-10-11, 27f644, at 31be2f's ask; *flagged for the
   owner*: graders had split on whether bystanders count in Impact at all). So do
   first responders killed at its site when no item says its staff are accused: the ten firefighters and rescue workers
   killed in the 2014 fire at Iron Mountain's Buenos Aires archive set `harm` `serious`, and the audit summary names the
   fire and the pending trial of 18 accused (so the death rule hides it), but the legal answers stay on its own matters
   (its \$44.5M False Claims Act settlement), since police experts point to arson and no item names its staff among the
   accused (2026-10-10, 27f644; *flagged for the owner*: say if a fatal fire at its own warehouse should count against
   it before a court says who is to blame). Nor
   are people its staff dealt with for a client: CACI's 2024 \$42M verdict for contributing to the abuse of Abu Ghraib
   detainees, whom its interrogators questioned for the US military, is legal `serious`, `grave`, `ruled_against_or_penalised`,
   with harm to the people served left `none_found` (2026-10-10, 15a740). A
   driverless-vehicle service is the exception: its product is the driving, so the people on the road around it meet the
   service itself. Zoox's crashes count, but minor injuries to a scooter rider and to motorcyclists, with recalls and
   NHTSA's preliminary evaluation and no finding or major case, are `isolated`: `serious` needs a death, a serious
   injury, a regulator's finding or a major case (2026-10-07). A
   docket line that gives only a case type (Law360's "Personal Injury: Other" naming Sage Hospitality's management
   company) doesn't say who was hurt, so it isn't harm to the people served; the suit stays in the legal answers.
   A private enforcer's Proposition 65 notice alleging a missing chemical warning reports no one hurt: it isn't harm to
   the people served, and it is `some_problems` for products (Lush's 2025 notice over diethanolamine, 2026-10-06).
   A class action alleging it knowingly sold a contaminated product is `isolated` though no one is reported ill
   (Diageo's Aspergillus niger suit), while a regulator seizing its products with no one reported hurt stays under
   product health (India's 2026 seizure of Diageo bottles, 2026-10-06).
   *Review precedent (2026-10-05).*
   Distress in a consumer case isn't bodily or health harm: Natera's \$8.25M class settlement over its prenatal tests' false
   positives (anxiety) and a suit over lost embryo-test samples stay in the legal answers (2026-10-08).
   A suit pleading "wrongful death" over embryos isn't a person's death, so it isn't `grave` and doesn't hide; a miscarriage
   it blames on the employer is bodily harm to the patient, so harm `isolated` while it's pending, and its legal answer goes
   by its size (Baystate Health: a 2025 suit alleging poor storage and shipping of donated embryos led to a miscarriage,
   pending; its legal answer rests on a \$2M disability-discrimination verdict; 31be2f, 2026-10-10). *Flagged for the
   owner*: whether a wrongful-death claim over embryos should count as a death matter.
   Settling with IVF patients over embryos its product destroyed is a legal matter about harm to its customers,
   `harm_to_people`, so once settled it hides, though embryo loss doesn't set `harm=`; that rests on bodily injury claims
   (CooperCompanies: CooperSurgical's ~\$272M settlements over recalled LifeGlobal embryo culture media, 2026, legal
   `serious`, `harm_to_people`, `settled`; `harm=serious` on the pending Paragard IUD litigation, where 4,000+ women allege
   fragments left in the body, a major case alleging serious injury, not `systemic` while the defence won the first trial;
   2026-10-11, 1d914e). *Flagged for the owner*: whether embryo loss should count as health harm to the people served.
   A staff member's crime against someone in its care is harm to the people served, not the employer's legal matter
   (only the accused): a Vinfen counselor charged in 2022 with drawing nearly \$10,000 from a resident is abuse tied to its
   care, `serious` (financial exploitation of a vulnerable adult is abuse, unlike a billing or fee case), as St.
   Elizabeth's patient-abuse indictment; a local report that it hired her knowing her history is a `minor` controversy
   (2026-10-08). *Review precedent.*
   Since 9.64.0 (2026-10-15) the answer is unchanged, but for a school or district the same `harm_to_people_served` level also
   costs Organisation Health in code (`serious` -0.9, `systemic` -2.5; layer rows typed to `school_or_district`): blind readers
   count a district's harm to its pupils against how it is run. Keep answering it as harm, never as the district's legal matter.
2. **Precautionary recalls count for the employer.** A recall or safety warning issued before anyone was reported hurt
   is `precautionary`, the top level before 8.33.0 ("that's wrong because no one was actually harmed"). Since 8.33.0 it
   also takes "other outstanding efforts to increase safety of customers noted in web search" (the owner's wording), and
   `exceptional_care` (Titanium) sits above it for exceptional, independently recognised efforts (section 3's Titanium
   table). A recall after people were
   hurt or made ill is harm: Philips's CPAP recall is `systemic`, and so are Smith+Nephew's metal-on-metal hip recalls
   after patients reported metallosis, fractures and dislocations, with mass suits (2026-10-06).
   - *Owner's decision (2026-10-03), from Velux.* Velux's pane-breakage programme and shock-risk warning had hurt no
     one, but took Impact from 50 to 15.
   - Effect: +3 points before the 50-point no-harm floor and the squeeze near the top, so about +1 for a mission
     employer and nothing visible for an ordinary business at the floor.
   - The recall may still be a product problem under Org Health's `product_service_health`.
3. **Judge the pattern, not the count.** A big chain's unrelated suits are `isolated` or `serious`; `systemic` needs
   the same harm repeated, a regulator's systemic finding, or deaths or widespread injury. *Owner's decision
   (2026-10-02).*
   About 20 malpractice suits alleging the same harm (an employed neurologist's repeated multiple-sclerosis
   misdiagnoses), beside two wrongful-death suits, are `systemic` (Singing River Health System, 2026-10-05).
   A Swedish provider's lex Maria reports (its legal duty to report each serious care injury to the inspectorate IVO, and
   to publish the cases) are serious injuries, so `serious`, but unrelated self-reports across a large system aren't a
   pattern finding: Västra Götalandsregionen's hospitals (1.8 million residents; IVO's handling of a Sahlgrenska
   report, published cases at Södra Älvsborg) are `serious`, not `systemic`. A discrimination ruling about a patient
   is a legal matter, not bodily harm (2026-10-11, 1d914e; *flagged for the owner*: whether published self-reports
   should count against a provider at all, since they reward transparency).
   Deaths across several matters are `systemic`: the State of Oregon's (prisoners' COVID deaths, a suicide, a death in
   state-hospital seclusion), Xcel's two wildfires (five deaths), Toyota's sudden-acceleration deaths and suits. TJX
   knowingly selling recalled infant sleepers is `serious`: no death is tied to its own sales. *Review precedent
   (2026-10-05).* A product sold under the employer's own brand is its product, though a supplier made it: Sysco's
   Sysco Imperial frozen supplemental shakes, made at a supplier's plant for hospitals and care homes and recalled in
   2025 after a Listeria outbreak with 38 illnesses and at least 12 deaths, make its harm `systemic` and its press
   `major`. An outbreak traced to another firm's goods that it only stopped buying isn't its harm (the 2026 cyclospora
   outbreak, traced to Taylor Farms lettuce served at Taco Bell) (2026-10-10, 1d914e). A nursing-home chain rated 1 star by CMS across its facilities, with immediate-jeopardy citations at
   five, a state's abuse citations at two and a resident's death is `systemic` (Accura HealthCare, 2026-10-06). A
   disaster at a home after the employer handed it to a new operator isn't its matter, but the citations from its own
   years there are: CommuniCare ran Bristol Health & Rehab (Pennsylvania) from 2021 until Saber took over on 1 December
   2025, three weeks before the deadly gas explosion; its citations for unsafe building conditions and substandard care
   there make product health `serious_problems`, and the explosion goes unnamed. With one other resident's death in a
   neglect suit, its harm is `serious`, not `systemic` (2026-10-10, 0ceac3). So is a
   Justice Department finding of a district-wide pattern that included inappropriate seclusion and restraint of
   disabled students (Wichita Public Schools' 2024 settlement); its discrimination findings stay in the legal answers
   (`harm_to_people`, not `grave`) (2026-10-06). One
   customer's death with a major lawsuit is `serious`: a Maynard man killed in a 2021 gas explosion at his home, whose
   family sued Eversource for \$450 million (2026-10-06). A regulator's finding that it ran a service dangerous to the public is
   `serious`: the Traffic Commissioner on Stagecoach Devon after a 2019 crash injured 37 (2026-10-06). A hospital system's single malpractice suit over a patient's
   death stays `isolated`: Sharp Grossmont's ER case over a 4-year-old (2026-10-06).
   Two residents' deaths in separate wrongful-death suits years apart, with no regulator's finding across its homes, are
   `serious`, not `systemic`: Americare Senior Living (100+ communities), whose management company a Tennessee jury found 50%
   at fault for a 2013 death through understaffing, beside a 2020 suit at another facility (2026-10-10, 27f644). Deaths in
   three or more matters, or two with a pattern finding (Accura), stay `systemic`.
   A coroner's finding that a resident died after a care error is a death tied to the employer, `serious` harm, though no
   suit or penalty follows; it isn't a legal matter (no ruling against it): Estia Health's 92-year-old Altona resident,
   who died in 2021 after being given another resident's medication (Coroners Court of Victoria), beside a staff member's
   assaults on residents and another's financial abuse of one (2026-10-10, 1d914e; it hides Estia).
   A regulator's inadequate judgment of a council's children's services, finding serious failures across them, during an
   inspection in which three children in its care system died, too soon to say whether preventably, is `systemic` (a
   regulator's finding of failure across services, with deaths). In the legal answers it is `serious` (a matter involving
   deaths), gravity `grave`, status `ruled_against_or_penalised` (the regulator's judgment), and not `severe`, since no
   finding ties the deaths to its failures. An ombudsman's fault finding that it didn't properly investigate neglect
   complaints at a care home it commissioned, about a resident who died, is enforcement `minor` (Lancashire County
   Council: Ofsted 2015, LGSCO; 2026-10-10, 15a740).
4. **A nationwide opioid suit or settlement is `systemic`** harm to the people served for the company accused or
   paying: CVS, Walgreens, Walmart, AmerisourceBergen, McKinsey. A completeness rule sets it when the evidence holds
   one (section 9). Receiving opioid settlement money is no harm (HH Health System, section 3). *Owner's decision
   (2026-10-03).*
   Its Seriousness is `harm_to_people`, as the published opioid answers have it (J&J), not `grave`: Viatris' \$335M
   settlement (2026-10-06). So is a DOJ civil suit over one chain's pharmacies filling forged opioid prescriptions,
   which is `serious` harm to the people served as a major suit (Ridley's Family Markets, 2020, 2026-10-06). *Open question
   for the owner*: the suits allege an epidemic's overdose deaths, which would make them `grave` (1.5x weight).

## 5. Impact

1. **An ordinary business is `ordinary_commercial`**, whatever its CSR: daylight windows, banking, consulting, and
   industrial equipment whose efficiency is a product feature (Alfa Laval's heat exchangers, separators and pumps for oil
   and gas, marine, chemical and food customers; 2026-10-06), unlike GE Vernova, whose wind and grid businesses make
   climate a major part of it. A maker of solar modules only has climate as its core mission, but its own
   deployment figure (First Solar's 60 GW) is `significant` systemic change and payoff, the scale's own example, not
   `transformative` (2026-10-06). Funded
   CSR or donations make it a `side_program`, not the mission (Velux, Woodforest, WTW). *Review precedent.*
2. **Foundation ownership doesn't make a business a mission** (Velux's owners' foundations). *Review precedent.*
3. **`harm` (what its core business does) takes fines or suits over its own supply chain.** Cargill's deforestation
   fine, child-labour cocoa fine and Brazil's human-rights suit over its soy suppliers make `significant`, even though
   it's an ordinary business. Making fossil-fuel power equipment is `significant` too (environmental damage), and so is
   making pumps, valves and seals mainly for oil, gas and chemical plants in an `ordinary_commercial` area (Flowserve,
   2026-10-06), not
   `severe` (that is extraction): GE Vernova's ~7,000 installed gas turbines, though it also builds wind, grid and
   nuclear. *Review precedent; the gas-turbine call is flagged for the owner (2026-10-03).* A carmaker's combustion
   vehicles are `significant` the same way, and a carmaker isn't a harmful industry (Stellantis, Toyota, 2026-10-05;
   flagged with the gas turbines); so are a truck maker's diesel trucks and engines (PACCAR, 2026-10-06). A parts supplier whose axles, driveshafts, seals and thermal products go into
   combustion, hybrid and electric vehicles alike is `minor`: a step from the vehicle (Dana, 2026-10-06; flagged with
   them). Steelmaking with air-quality penalties is `minor`, a polluting operation; steel isn't
   a fossil-fuel product (US Steel). Stellantis's clean-mobility claims beside its own US unit's emissions-fraud plea
   are `deceptive` impact washing; Toyota's, the fraud at a unit and affiliates, `mild`. A Christian youth ministry
   (mentoring, camps, teen parents) is `community_support`, a registered nonprofit believed about its mission (Young
   Life). *Review precedent (2026-10-05).*
   An industrial contractor whose services include oilfield pipeline, compressor-station and well-site construction beside
   data centres, mining and water plants is typed `construction_or_real_estate`, purpose `general_building`, not
   `fossil_fuels`: it builds for producers but neither extracts, refines nor operates pipelines, and no item gives its
   oil and gas share (Loenbro, whose buyer's 2025 release calls it a data-centre and critical-infrastructure provider;
   2026-10-10, 1d914e; *flagged*: a contractor shown to work mainly in the oilfield would take `homes_rentals_or_fossil`).
4. **Area of Impact: money from hurting people takes every point away.** *Owner's decision (2026-10-05), replacing
   2026-10-02's "a defence supplier that makes no weapons is ordinary":* "Any defense contracting, anything to do with
   crypto, gambling, (even if tangental) disqualifies them from any points from 'Area of Impact'. Basically, if the
   company gets it's money from hurting people in any way, it's disqualifed."

   | Area of Impact | Who | Points over the Baseline | Other effects |
   |---|---|---|---|
   | A mission area (health, education, community support...) | its mission, from an independent source | +23.1 | the mission questions count |
   | `ordinary_commercial` ("a commercial business outside controversial industries") | an ordinary business with no defence, military, police, crypto or gambling tie | +14.5 | the 50-point Impact floor when it does no notable harm |
   | `harmful_ties` (Baseline) | its core business is none of the harmful industries, but any part of it earns money from the military, defence or police use of force (contracts, products, services, maintenance, IT, logistics, engineering, training, parts), from crypto or gambling (as a supplier too), or otherwise from hurting people | 0 | no Impact floor; the rest of its Impact answers count as they are |
   | `harmful_industry` (Baseline) | its core business is weapons or weapon parts, predatory lending, fossil extraction, gambling, crypto or surveillance | 0 | severe harm, no mission (HARMFUL_INDUSTRY), no floor |

   - Any share of defence work counts: weapons or their parts, parts or equipment for military vehicles, aircraft, ships
     or satellites, military training, intelligence or mission systems, maintaining military equipment, or being mainly
     a defence contractor. A drone maker selling 10% of its drones to the military or police is `harmful_ties`, however
     much of the rest saves lives (the owner's example). So is a public-safety technology maker whose items show police
     surveillance products: Motorola Solutions sold FaceSearch facial recognition and a booking-photo gallery to law
     enforcement through Vigilant, beside radios and body-worn cameras for police, fire and EMS. That is `ties` (it hides),
     not `core`, since mission-critical communications is its main line, and its R&D earns no medal because the police
     share can't be separated out (2026-10-10, 27f644).
   - Ordinary, non-violent goods or services the military buys like any customer (medical supplies, clothing, food,
     moving, general software or IT, facilities) count only over 10% of revenue: ZOLL's ECG cables, Nuffield Health's MoD
     fitness tests, New Balance training shoes and U-Haul military moves don't. Military research grants at a university
     or hospital count only over 30% of its grants, or for research that improves weapons. *Owner's decisions (2026-10-05:
     "non harmful goods sold to the military is fine, as long as it doesn't exceed 10%"; research grants "fine as long as
     miliatry research grants don't exceed 30% of grants, and the work isn't researching the improvement of weapons
     systems").* The evidence must show the share to pass the line; when it doesn't, they aren't ties. So general
     cybersecurity for the DoD and intelligence agencies (GuidePoint Security), legal work for defence clients (Hogan
     Lovells) and power a pre-revenue reactor firm hopes to sell to "defense facilities" (Oklo) aren't ties, and a repair
     centre called "Mission Systems Division" with a CAGE code shows no military money by itself (Eaton; 2026-10-08).
   - The tie must be the employer's own business, shown by an item it cites: its own site stating defence customers,
     a filing, news. A job ad mentioning veterans, a "defense attorney" or a customer's industry isn't one.
   - StandardAero (military engine maintenance), AAR, KBR and Serco (defence services) are `harmful_ties` from 8.29.0.
     So is Peraton, "a next-generation national security company" and mission integrator by its own job ads: a business
     database's one-line "provider of electronic warfare and communication systems" doesn't show it makes weapons, so not
     `core` without an item naming a weapon it builds (2026-10-10, 27f644).
   - Care for the military as its main business is over the 10% line: Spectrum Healthcare Resources' Defense Health Agency
     contract for active-duty and retired personnel and families, its business for 35+ years by its own site. Frontier AI
     offered to government "from the department to the front lines", purpose-built for government missions, is defence
     work by its own words (SpaceXAI). A "military and marine" business line is equipment for warships (Victaulic).
     Gambling among its core businesses makes it `core`: Terrible's, "a retail and gaming company" with gaming lounges in
     its stores and casinos (2026-10-08). A hotel manager running a hotel-and-casino for its owner is `ties`, though
     hotels are its line (`stays_and_fitness`): Highgate Hotels' job site lists the Embassy Suites by Hilton San Juan
     Hotel & Casino among its properties, and its own ads there seek a Casino Table Games Manager and a Casino Security
     Officer (2026-10-10, 1d914e). *Open question for the owner*: a manager's fee from one casino hotel among 500
     properties hides it, as the owner's "even if tangential" reads.
   - Arabelle Solutions (nuclear steam turbines) is `harmful_ties` for the turbines of France's new aircraft carrier's
     nuclear propulsion, though nearly all its work is civil nuclear power; propulsion isn't a weapon part, so its `harm`
     is `minor`, as StandardAero's (2026-10-06).
   - Equipment for warships counts at any share: Johnson Controls' unit's \$156M Navy contract for 350-ton shipboard
     air-conditioning chiller plants is `ties` (the cited item named only a Navy contract; trade press says what it
     buys). An employee profile of a developer specialising in Defence & Security doesn't show defence work: Deloitte's
     IT and consulting for the military would count only over 10% of revenue, so `none` (2026-10-07). The same 10%
     rule reads data and IT services for an immigration-enforcement agency: Capgemini Government Solutions' skip-tracing
     contract with US ICE, a small US unit of a 340,000-staff group that it planned in 2026 to sell after public outcry,
     leaves Capgemini at `none`; the outcry is a controversy and its summary states the contract (2026-10-10, 0ceac3).
     *Flagged for the owner*: whether services that locate people for immigration enforcement should count as police
     ties at any share.
   - A consultancy's own engineering on military aircraft is `ties`, though its consulting alone wouldn't be: Guidehouse's
     careers page lists avionics airworthiness engineers (computer systems and software) beside Air Force cost estimators
     and acquisition programme managers at Wright-Patterson, and its aerospace practice offers systems engineering and
     test and evaluation. The cost, acquisition and financial-audit consulting for the DoD falls under the 10% rule
     (Deloitte); the airworthiness engineering is engineering on military aircraft, as Actalent's on missile defence
     (section 10 item 17), so it hides (2026-10-10, 31be2f). *Settled while reading; flagged for the owner.*
   - Weapons among its core businesses make it `core` however large the rest: RTX's Raytheon missiles business, as
     Lockheed Martin's Missiles and Fire Control and Northrop Grumman's advanced weapons. Airbus's Defence and Space
     division beside its airliners is `ties` (2026-10-07). So is a spacecraft readied for a national-security mission,
     however civil the rest: Blue Origin's Blue Ring, beside its tourist flights, NASA work and launch business. Equipment
     for military satellites counts at any share, and a large employer's `ties` lowers Impact without hiding it
     (2026-10-10, 15a740, found in the cross-session sweep).
   - A military exchange that sells ordinary goods, meals and services to service members and their families isn't
     defence work: the Army & Air Force Exchange Service, the Defense Department's retailer, is `retail_or_grocery`,
     `public_or_government`, harmful business `none` (its customers are people, not the military's use of force), so
     its type doesn't hide it (2026-10-10, 15a740). *Flagged for the owner.*
   - A pawn lender's core business is high-cost lending (`core`): FirstCash's pawn loans, which the CFPB's suit says often
     exceed 200% APR (2026-10-07; the second opinion had said `none`).
   - A buy now, pay later lender whose own pages cap its rates at 36% APR is `consumer_lending`, not `high_cost_lending`
     (which hides): Affirm's US loans at 0-36% APR "based on credit", Canada's at 0-31.99%, with no late fees. With no item
     showing rates above 36%, its consumer class actions count under product health and harm, not its type (2026-10-10,
     0ceac3). *Flagged for the owner*: whether 36% is the line for high-cost lending.
   - So is a nonprime installment lender whose own pages cap its loans at 35.99% APR, even when regulators call it
     high-cost: OneMain Financial (11.99-35.99% fixed APR, origination fees up to 10%) stays `consumer_lending` though
     13 states' 2026 suit calls its loans "high-cost installment loans" and New York's attorney general a "predatory
     lender". The add-on scheme counts where it falls: legal (the pending suit), enforcement (the CFPB's \$20M consent
     order), product health `serious_problems` (2026-10-10, 1d914e). *Flagged for the owner*: a lender at the line
     whose add-ons push borrowers' real cost above it.
   - A government's own armed force is `military_or_defence`, purpose `forces_or_intelligence`, harmful business
     `core`, so it hides: the owner's 8.49.0 ask ("any defence, the military or police ... now causes the employer to be
     hidden") settled it, the Swedish Armed Forces hid under it, and scorecard_v11 defines the type as "a military
     force". The U.S. Army is so graded (Wikipedia and USAGov describe the land force; 2026-10-10, 1d914e). Still open:
     research universities with defence research grants.
   - A whole national government that runs its armed forces beside its civil services is `government_or_public_agency`
     with harmful business `ties`, not `core`: the United States Government (federal agencies' civilian ads under one
     label; the Government Manual lists the Department of Defense among its departments), read like Airbus's defence
     division beside its airliners, so the military lowers its Impact without its type hiding it; its death matters hide
     it anyway (2026-10-11, 15a740). *Flagged for the owner*: state and city governments with police forces were graded
     `none` (State of Georgia, City of New York), so say whether a national military should count where police don't.
   - Open: a retailer selling firearms to civilians. The rubric's `core` is *making* weapons and its `ties` list is income
     from military, defence or police force, so a farm-and-home chain with a gun shop (Rural King's R.K. Guns) reads
     `none` as written. Graded `none` until the owner decides whether civilian gun sales should count (2026-10-10, 27f644).
     A maker of firearm sights for civilians is read the same way, and only for what it makes now: ZEISS's US export
     cases (2004 "optical sighting devices", 2014-15 items under ECCN 0A987) show such sights, but no item shows it makes
     them today, so `none` (2026-10-10, 1d914e).
5. **A staffing agency, recruiter or job board is `ordinary_commercial`**, whatever its clients do: it has no social
   mission of its own. Code sets its mission answers to ordinary when `server/data/middlemen.txt` lists it or its name
   has a staffing word, unless it is a registered nonprofit (item 7). *Owner's decision (2026-10-03).*
6. **A mission needs a source besides the employer's own description.** When every citation for its mission (impact
   area, mission-first, quantified impact, systemic change, potential payoff) is to its own site, careers pages, ads
   or other self-description, the mission falls back to ordinary. A registered nonprofit (item 7) and a public body
   (its own site on a government or education domain) are believed about their own mission. *Owner's decision
   (2026-10-03).* Its own site is any site named for it, three-letter names included (ohb.de is OHB's; WSP, JLL), and
   a press release on a wire (PR Newswire, Business Wire, GlobeNewswire...) is its own words too: OHB's sustainability
   report and alan's funding announcement don't make a mission (2026-10-05, 8.25.0). For a care provider this is the
   open question below.
7. **Nonprofit status comes from the registers**: the IRS's record (via ProPublica) or the Charity Commission for
   England and Wales's register, and only when the answer cites it. A charity counts only when one registered charity
   is clearly the employer: its exact name, and a UK job or its website on the employer's own domain. Never a guess
   between charities sharing a name (`python/charity_register.py`). *Owner's decision (2026-10-03).*
8. **What its core business does (v7, from the hand-scoring rules).** An ordinary business's `harm` is `none` unless
   the evidence shows a specific cost of what it does; the ordinary footprint of any business isn't harm. Selling road
   fuel as a main business is `significant` (Circle K: ~10,800 of its ~14,200 stores), like fossil-fuel power equipment
   (item 3), and so is a grocer whose 2,369 points of sale are "grocery and gas" and whose results are reported
   excluding fuel (Intermarché, 2026-10-07). `mission_first: profit_heavy` takes a federal regulator, or two or more state regulators, alleging a
   practice of deceiving or overcharging its customers (H&R Block's FTC case; Mavis's attorney-general settlements), and
   price fixing that federal prosecutors and two or more states pursued is one (Sandoz: the DOJ's \$195M criminal penalty and
   48 attorneys general's \$400M settlement over inflated generic-drug prices, 2026-10-06); that
   practice makes `harm` minor. A hospital system or care provider is a `core_mission`; a retail pharmacy chain whose
   stores also sell general goods is a `major_part` (CVS, Walgreens). An ordinary business's `potential_payoff` is
   `modest`. *Review precedent, in the prompt since v7 (2026-10-03).*
   Since 2026-10-04, code holds answers to two of these lines.
   - `profit_heavy` makes `harm` at least `minor`, and so does `exploitative`. This applies when scoring
     (`scorecard.IMPLIED_LEVELS`), so a dropped `profit_heavy` takes the raised harm with it. The model had answered Mavis
     Tire profit-heavy with no harm in all 3 runs, and H&R Block in 1 of 3.
   - An opioid suit or settlement is harm to the people served (section 4.4), not core-business `harm` or a profit-heavy
     practice. An answer citing one for either falls back to `none` or `ordinary_business` (`claim_check` rule 7). The
     model had cited Walgreens' and CVS's opioid settlements for both.
   Development Impact gap 2.25 -> 2.08 (experiments/2026-10-04_harm_against_guide_rules). The sealed set has no such case.
9. **The no-harm floor steps down instead of falling away.** Impact is at least 50 with no notable harm; 40 with a
   serious legal matter (one that is technical or a business dispute keeps 50); 35 with serious harm to the people
   served. Before v6 either one removed the floor. *Owner's go-ahead (2026-10-03).*

## 6. Quality of life

1. **Folded questions.** `job_security` and `rating_trend` are gone (v6), and **job freedom** replaces creative
   agency and schedule flexibility: how much say people have over how and when they work. `high` and `very_high` need
   reviews or independent reporting saying so; the employer's own description can't set them (section 1.3). In v7,
   **treatment** (how managers and colleagues treat people) replaces culture and management, **career growth**
   replaces leadership opportunity and growth and training, and tenure moved into the themes (`high_turnover`,
   `long_tenure`): the evidence settled it for 1 of the 45 hand-scored employers. Answers from before are read through
   the old answers (job freedom: their steps added up; treatment and career growth: their mean rounded down, or the
   worst when one is below the ordinary answer). *Owner's decision (2026-10-03).*
2. **Pace & Hours' Platinum (`short_week`, 8.30.0)** is a working-hours fact: a four-day work week, or a full-time week
   shorter than the usual one where it works (under 40 hours in the US; 35-37.5 hours is the usual week in much of Europe,
   so Ayvens' UK 37.5 isn't one), as a policy for most staff, or the choice to work fewer hours keeping benefits. Its own
   pages may state it, and it stands whatever the work-life rating. One review mentioning a four-day week isn't enough
   (FAB Group), and long-shift patterns (three 12-hour shifts) aren't one. *Owner's decision (2026-10-05): "Pace & Hours:
   platinum (4 hour work week or under 40 hours flexibility)".*
   **Career Growth's Platinum (`exceptional_investment`, 8.31.0)** is the same kind of fact: documented deep investment in
   its people, with specifics (tuition covered in full or a large stated amount, management or leadership training
   programmes, paid certifications), on its own pages or from outside sources. A general mention of training or growth
   isn't enough, and it stands whatever the career rating. *Owner's decision (2026-10-05): "Career Growth platinum.
   Documented signals of deep investment into employees including deep tuition / training support, management training,
   and certification".*
3. **`interview_experience`** comes from candidates' own reviews. Virtua's 77% positive on Glassdoor is `positive`, as Stellantis's 71% and Yale's 72% are; US Steel's 64% and Sage Hospitality's 68% stay `mixed` (2026-10-05): the line is 70%. Arcis Golf's 54.6% is `mixed`,
   not `poor`: most candidates were positive (2026-10-07). Above `mixed` needs
   a share of positive interviews or praise of the process in the item it cites; a Glassdoor interview page that only
   describes the format ("structured, multiple stages", "three rounds", "the STAR method") isn't `positive`, while a summary
   saying candidates appreciate it is praise (Kleinfelder's "conversational and low-stress ... candidates appreciate the
   informal atmosphere", 2026-10-06), and one candidate's "quite chill" isn't a share (DLA Piper); Glassdoor's label
   "Mostly positive interview experience" gives no share either (`mixed`: F5; since 9.4.1 code lowers such an answer to
   `mixed`, 42 stored answers), and Indeed's "Average" from 3 interviews is `mixed`, not `poor` (Grand Frais, 2026-10-08)
   (Actalent, Marriott, NTT DATA, Walmart). A rule enforces this (2026-10-04, claim_check rule 6). *Review precedent,
   made a rule.*
   Curated testimonials (UGA's executive searches) and pages describing only interview formats (UofL) don't count.
   *Review precedent.*
4. **`compensation` follows the pay rule.** The employer's own US ads with posted pay set the level. Otherwise the
   source must compare its pay with the market; reviews ("pay could improve") and the employer's own claims don't,
   and the answer becomes `unknown`. *Owner's decisions (2026-10-02; kept 2026-10-05: "We can back things up with our
   own data, but it's good to use gemini / the web too", after 8.27.0 had made it our data only).*
   `compensation_transparency` is measured, not asked (v6): the share of the employer's ads on this site that post
   pay. Half or more is `ranges_published`, a tenth or more `some`, less `hidden`. Only whole ads (800+ characters) or
   ads from sources that reliably fill the pay field count; they must be a quarter of its ads and number at least 10,
   or it isn't measured. The model had answered `hidden` for 38 of 45 hand-scored employers, 9 of whose ads post pay.
   *Owner's decision (2026-10-03).*
5. **Complaint and praise themes** must recur in reviews (stated by several reviews in the evidence, or by a review
   site's own summary of them), and the employer's own ads are never praise. Since v7 code keeps a theme only when it
   cites an employee review site's page, or a class, collective or representative action its workers brought: a 2016
   EEOC suit isn't "repeated harassment complaints in reviews" (Texas Roadhouse), nor a 2015 OSHA release "unsafe
   conditions" (Advance Auto Parts). The `understaffing`
   theme needs reviews, not another facility's union item (Virtua), and not one review saying "overworked" (Alberta
   Health Services). One "higher pay" headline isn't a `good_pay` theme. A suit brought by many of its own workers does
   show a recurring complaint: AHS's 200-worker overtime suit gives `long_hours` and `unpaid_overtime`. News of
   layoffs isn't a complaint theme; the `layoffs` and `job_security` answers carry it (Booz Allen). *Review
   precedent.* A rule enforces the recurrence (2026-10-04, `claim_check.theme_recurs`): on the review page a theme
   cites, a passage summing up the reviews must mention it (Glassdoor's AI summary, Indeed's "There are concerns with
   management and communication, scheduling and staffing..." for Circle K, its "What people like" list), or two
   separate reviews must. A sub-rating isn't a theme (H&R Block's "4.1 out of 5 stars for Work-life balance", Kotak's
   "highly rated for Job security with 3.6/5"), nor one review's list of grievances (Target's "underpaid, play
   favorites") or one Glassdoor headline (Citi's "Good pay and flexibility", Accenture's "Good work-life balance, but
   promotion paths need improvement"). Three Breakroom reviews blaming Target's managers are a `poor_management` theme.
   The stars shown beside one Glassdoor review are that review's, not the page's averages (Oklo's five 5.0 sub-ratings;
   the averages need sign-in, 2026-10-08).
   *Review precedent, made a rule.*
   A news report on one family's wrongful-death suit isn't a complaint theme, however serious (Stellantis's
   `unsafe_conditions`, unset on reopening, 2026-10-05); the deaths stay in physical safety and worker protection.
6. **Review levels follow the ratings.** Since v7 code sets them from the sub-ratings the answer took from the review
   page: treatment from the management and culture ratings' average (3.6 or more `respectful`, 3.0-3.5 `mixed`, under
   3.0 `poor`), work-life balance (4.0 or more `sustainable`, 3.0-3.9 `busy`, under 3.0 `heavy`) and career growth from
   the career rating (4.0 or more `strong`, 3.0-3.9 `some`, under 3.0 `limited`). A level a rating can't show stays as
   given: hostility, harassment, burnout, and a standout in the top band. The model had answered CVS's 2.8 management
   `mixed` and H&R Block's 3.8 `mixed`. Before v7, culture and management followed the aggregate ratings plus what
   reviews say. A 3.7 culture rating with "coworkers
   and managers treat everyone with respect" is `respectful` (Wikimedia). Management ratings use the sentiment bands:
   3.0-3.5 with complaints is `mixed` (Banner's 3.1), 2.4-2.9 is `poor` (Woodforest's 2.6, AHS's senior management
   2.8). Culture uses the same bands: Indeed's 3.5 with one "great culture" headline is `mixed`, not `respectful`
   (IQVIA). *Review precedent.*
   With no management or culture rating behind it, `respectful` and `very_respectful` count as `mixed`, whether the
   model gave them or they were read from an older answer's culture and management (`UNRATED_CAPS`, 2026-10-04). The
   model gave them in 15 of 135 benchmark runs on an overall rating, a few reviews or a branding page; no hand sheet
   did. Levels at or below `mixed` stand as given: a page can show hostility without a rating. It brought the
   benchmark's mean gap from 3.35 to 3.21 and the sealed set's from 3.54 to 3.34. *Measured change.*
   The same holds for work-life balance and career growth (2026-10-04 evening): with no work-life rating `sustainable`
   counts as `busy`, and with no career rating `strong` and `very_strong` count as `some`. The model gave an unrated
   `sustainable` in 8 of 189 runs across both hand-scored sets, the sheets once. Quality of life's gap fell from 2.71
   to 2.68 (development) and 4.56 to 4.30 (sealed), measured on the model's answers alone too. *Measured change.*
7. **`physical_safety` needs this employer's own record.** `some_concerns` takes injury reports, safety complaints or
   citations about it (ASSA ABLOY's OSHA citations), and an OSHA inspection of it opened on a complaint, a referral or
   an accident, or that found violations: since v7 a completeness rule raises a `low_risk` answer beside one (the model
   had answered `low_risk` for Albertsons, CVS, Michaels, Target and Walgreens beside their OSHA records). A planned
   inspection that found nothing isn't a concern, and neither is an OSHA index row of a fatality or catastrophe report
   OSHA didn't inspect ("Fat/Cat, No Insp"): it shows no death at work and no finding (Sage Hospitality's 2024 hotel
   report; review precedent 2026-10-05, put to the owner with the COVID-death question). A worker's death or wilful or repeat violations are
   `serious_concerns`; at 100,000 or more staff, one serious injury among routine citations is `some_concerns`. A
   worker killed by violence at work is a worker's death: a nurse shot in DCH Regional Medical Center's parking lot
   walking to her car after her shift (2026-10-06). A serious injury prosecuted with a large fine, with no death and no
   wilful or repeat violations, is `some_concerns`: Diageo's £500,000 HSE fine after an engineer's life-altering burns,
   Stagecoach's £380,000 after a worker was crushed in a depot (2026-10-06). Since 8.25.12
   code holds the first: an OSHA "Fat/Cat" inspection of the employer raises its safety to `serious_concerns` (Broadridge),
   and since 8.41.0 so do wilful or repeat violations: a standing wilful or repeat penalty on an inspection page, or
   OSHA's own release naming the employer (Dollar General's blocked exit "again": one wilful, two repeat). A release names
   it in its title or, since 9.2.5, on its "Employer name:" line (GroundWorks' release is titled only "Grand Junction
   foundation repair company"; a US state between the name and a company suffix, "Groundworks Colorado LLC", is the
   employer's unit there).
   Since 9.3.6 code also reads an injury table whose last row is the death ("Degree of Injury | Fatality" with no closing
   bar: Eaton Corporation's inspection 314225285, 2026-10-08).
   An accident inspection whose narrative records the worker's death is one too, though code doesn't read it yet (Air
   Products' 2009 Liberal, Kansas inspection, set by review 2026-10-05). So is one opened after a worker's COVID-19 death, with
   no citation shown (Huntington Ingalls' 2020 Virginia Beach inspection, the only one in 1,662 stored answers; an open
   question for the owner, experiments/2026-10-05_covid_fatality_inspections). One whose every investigation summary says the
   worker died of natural causes isn't a death the work caused: its citations count as any inspection's (`some_concerns`),
   nothing more (Whataburger's 2022 inspection: a heart problem while delivering food, one "Other" citation; 9.2.0, decided
   2026-10-07 under the owner's standing go-ahead, experiments/2026-10-07_natural_causes_fatalities). A COVID-19 death
   still counts: it can be caught at work. So does a worker killed on shift by an outsider's violence: workplace violence
   is a hazard of the work, so Five Below's employee fatally shot at a Las Vegas store in 2026, with no suit or citation
   shown, sets worker protection `serious` and safety `serious_concerns` (2026-10-10, 27f644). `low_risk` takes low-hazard work or a good record. An
   industry-wide statistic isn't its record, even on its own page ("healthcare workers are four times more likely to
   face violence", AHS). Hospital work with no record either way is left unknown (Virtua). Since 2026-10-04, code applies
   this: an uncited `low_risk` at an employer answered as a care provider (health, mental health, child protection or
   disability) becomes `unknown` (`claim_check` rule 8). Staffing agencies are left to the model. Temp agencies are
   `unknown` on the sheets and office recruiters `low_risk`, and nothing in the answers yet tells them apart. A landlord's building
   problem the employer moved its staff out of and sued over doesn't make its office work unsafe (Kimley-Horn's
   Reston air quality). *Review precedent.*
   Psychological harm from the work is a safety complaint about it: Scale AI's 2025 class action by contractors who
   reviewed violent and sexual material to train AI, saying it gave them no safeguards, sets `some_concerns` though
   pending; the same suit isn't graded again under worker protection beyond its amounts (2026-10-10, 1d914e).
   A state government whose work includes prisons and a state hospital, with no record of its own staff's safety, is
   `unknown`, not `low_risk` (State of Oregon). *Review precedent (2026-10-05).*

## 7. Summaries

1. **Every sentence cites the evidence item that states it**, except a plain line saying what the research didn't find
   ("Web search found no reports of layoffs."). These go, through a rule needing no model:
   - an uncited closing verdict, overall assessment or advice to applicants ("Overall…", "Applicants should…",
     "Consequently, it is an ordinary commercial…");
   - a cited sentence saying something doesn't exist ("Public records show no penalties [12]");
   - "public records / registries / independent research checked" claims that the evidence doesn't back.

   The not-found line may open with a connective or qualify the search: "Furthermore, web research found no …",
   "Independent research identified no …", "Public records search found no …" stay (24 such lines on the benchmark
   were dropped before 2026-10-04), and so do up to three words for where or how we searched: "Online search …",
   "Media searches …", "Review platform searches …", "General news inquiries …" (8 of the 24 uncited lines the
   1,000-employer run's first job dropped, 2026-10-05). Its subject must be our search: "Public records show no …" and
   "No indications of … appear" claim nothing exists, and go; so does a search of a source we don't search ("Legal
   database searches …", "Regulatory filing searches …"). *Owner's go-ahead (2026-10-03); wording widened 2026-10-04
   and 2026-10-05.*
   Such a line given citations ("Research found no evidence of insolvency proceedings [1, 2]", citing company profiles)
   loses them before the checks, when the whole sentence is that line: no contrast ("…, but reviewers report") and no
   number, which would be findings needing their citations (`claim_check.uncite_not_found`, 2026-10-04). Since the same
   day the prompt asks for that form outright (the search as subject, no citation, with the two wrong forms shown): on
   the prompt test set the dropped judgements and cited denials went from 0.67 an answer to none.
2. **Attribute findings to their source**: "court records show", "reviewers report". Credit this site's pay measure as
   this site's, never as an "independent benchmark". *Owner's decision (2026-10-02).*
3. **Dates and numbers as the source gives them.** Don't turn a $753M economic impact into "hundreds of millions in
   assistance" (UGA), or a 2026 filing into 2025. Keep the order of events: ICON's securities suit was filed in
   early 2025, before its 2026 restatement, so it didn't "follow" it. One device report is one report (Jabil).
   *Review precedent.* A case's outcome too, when its item gives it: an employee's discrimination suit the Sixth
   Circuit decided for Dana "ended in Dana's favour"; "an action alleging …" left it reading as open or lost
   (2026-10-06).
4. **When dropping sentences leaves a summary too short** (half its sentences gone, or under 80 words), it is written
   again and the new sentences checked (since 2026-10-04 by the rules needing no model too); don't release a gutted
   summary. *Owner's decision (2026-10-02).*
5. **Plain verbs that fit the source.** Reviewers mention, describe or say; records and reports show or say; a lawsuit,
   complaint or charge alleges. Never that reviewers, employees or posts "allege", "assert" or "accuse": those are words
   for legal filings ("Some employee accounts allege ... favoritism" came from one Glassdoor review, Wikimedia
   Foundation). Name the record a sentence rests on as it is: "court filings show" or "public court dockets show" fits
   only when a cited item is a court record; Wikimedia's litigation sentence cited the Foundation's own news and
   Wikipedia. *Owner's decision (2026-10-04), in the prompt.*
6. **No verdicts on an ordinary business's mission.** Describe what it does and what its sources report; don't add that
   it "operates without an overarching social mission", or that its giving is "peripheral" or "secondary": no source
   says so, and the scorecard's impact answers record it. Such sentences were all of the claim check's failures on the
   prompt test set (7-Eleven, Kyndryl, StandardAero); asked not to write them, failures fell from 11 to 6.
   *Measured change (2026-10-04), in the prompt.*
7. **Recurrence words need recurrence; details need their item.** One review is "one reviewer": "often", "frequently",
   "repeatedly" or "consistently" need several reviews in the evidence or the review site's own summary ("Reviewers
   repeatedly cite understaffing" from one KinderCare review isn't). Nothing from the model's own knowledge: every
   name, date, figure and cause in a sentence must be in an item it cites ("Royal Philips", "a MOVEit incident", "in
   May 2026" weren't). On the prompt test set unsupported sentences fell from 6 to 2. *Measured change (2026-10-04),
   in the prompt.*
8. **Name the source as it is.** A record-type phrase ("court records", "regulatory filings", "corporate registry records")
   needs a cited item of that kind: a court-record site, a government site or Violation Tracker, or a filing (SEC, a
   registry, an annual report). Code renames a phrase whose citations hold none. It becomes "the company's own
   materials", "review sites" or "business databases" when every cited item is one of those, else "reports" ("Court
   records document a settlement" citing a news story becomes "Reports document a settlement"). A phrase naming its
   cited site ("Glassdoor data") stays (`claim_check.named_sources`). The model had misnamed about half of its record-type
   openings on the benchmark (217 of 433). A prompt line cut them only 27 -> 23 on the prompt test set.
   *Owner's note on Wikimedia Foundation (2026-10-04); code since 2026-10-04.*

## 8. Reviewer mechanics

1. **Read every held answer against its sources** before release, never in bulk, and say in the note what you checked
   (CLAUDE.md). Use `--dry-run` first.
2. **Choose the lightest fix that makes it right:**
   - `release` with `--drop` / `--drop-failed` / `--unset`, when what's wrong can be removed;
   - `fix`, when a summary would be cut too far;
   - `reask --note`, when an answer needs a different level that `--unset` can't give, a fact is wrong (a year, an
     entity), or the summaries miss the main finding;
   - `reopen`, for a released answer that a new decision changes (Deutsche Bank, Velux).
3. **A re-ask note must restate everything already settled.** The re-ask starts from the base prompt and doesn't see
   the previous answer (CHS's second round lost settled points). *Review precedent.*
4. **Check the fallback before `--unset`.**
   - `third_party_auditing` falls back to `none_found` and `mission_centrality` to `core_mission`.
   - When the fallback is further from the truth than a one-level overstatement, keep the answer and say so in the
     note (Wikimedia's `strong` auditing should be `some`).
   - Since 2026-10-05, `fix KEY --set score.question=level[@N]` sets the level the reviewer settled from the evidence,
     with the item it rests on; every set is named in the release note (Iberdrola's auditing `some`, AVEVA's finances
     `stable`).
     A theme is set one item at a time: `--set qualityOfLife.praise_themes=good_pay@51` re-cites it (or adds it),
     `=good_benefits@-` drops it, and the rest of the list stays (built after US Steel's pay theme went with its list).

   *Review precedent.*
5. **Second-opinion differences must each be settled in the note**, saying which answer stands and why.
6. **Answers the negative-findings gate held** (`python/negative_gate.py`) are read like a large employer's. Settle each
   reason the report gives: a grave finding against its sources, and a finding only one model gave (the check upheld it;
   decide whether it stands, at what level). The report also lists what the gate would have changed; take those changes
   or say in the note why not. *Owner's decision (2026-10-03): "any time we say anything negative / serious about a
   company ... we need to be really sure we get it right."*

7. **Cases from the 2026-10-17 review of held hand answers (R3).** *Review precedents.*
   - ROYAL COMMISSION: A royal commission's finding that the employer failed to protect children in its institutions over decades and that abuse was concealed is a finding of systemic wrongdoing (the Jensen v. Thornell line): legal `severe`, `grave`, `ruled_against_or_penalised`, and harm `systemic` (an official finding of systemic failure), at any age. The Salvation Army (Australia), Royal Commission into Institutional Responses to Child Sexual Abuse, 1940-1990 (2026-10-17, R3; *flagged for the owner*: a royal commission is an inquiry, not a court).
   - AFFILIATE'S BRAND-WIDE REVIEW PAGE: an affiliate with its own board doesn't take the worldwide brand's Indeed or Glassdoor numbers (10,318 reviews across every territory): `review_rating` unset, the page stated as the brand's. The Salvation Army (Australia) (2026-10-17, R3).
   - OWN-RELEASE QUALITY MEDALS: a hospital system's Essential Needs Gold or Quality of Outcomes level resting on its own press release about a Leapfrog, CMS or Magnet rating, or on one hospital of several, is lowered (Atlantic Health, VHC, Christus, FMOL, Integris, Presbyterian; 2026-10-17, R3).
   - FINANCIAL-ASSISTANCE POLICY: a policy with income limits and no count or share of people who used it is Affordable Access Bronze, not Silver; a charity-care dollar figure with no share of spending is Bronze too (Guthrie, Integris; 2026-10-17, R3).
   - WRONGFUL-DEATH SUIT REVERSED: a death suit whose verdict a top court reversed (immunity) is `cleared_or_dismissed`; the legal answers move to the next live matter (INTEGRIS Health, Burgess, 2026-10-17, R3).
   - MISUSE OF FUNDS: former leaders' misuse of funds found by its own investigation is `deliberate_wrongdoing` at most and sets leadership `some_concerns`, never `grave` (Kettering Health, 2026-10-17, R3).
   - SCHOOL STAFF INDICTED, DISTRICT SETTLES REPORTING CLAIMS: when former staff are indicted for concealing a teacher's abuse history and the district itself only settles a False Claims matter over false mandatory-reporting certifications, the indictment is the individuals' (the Fort Bend line) and the district's legal answer is its settlement, by its amount ($14,308: `minor`, `harm_to_people`, `settled`); abuse alleged at its school keeps harm to the people it serves `serious` and is stated in both summaries (Forney ISD, 2026-10-17, R3).
   - AFFILIATE OR THE GROUP: when our jobs come from a group's own careers site (one Workday tenant for every state), the employer is the group, not the state affiliate the sample job names; an answer graded on the affiliate (Centerstone of Indiana) that leaves out the group's grave record (Centerstone of Florida's $6M wrongful-death settlement) is discarded for a group-level re-score (Centerstone, 2026-10-17, R3).
   - THREE ABUSE INCIDENTS AT DIFFERENT SITES: a disability provider's driver's guilty plea to abusing a client, a resident's abuse suit at one group home and a manager filmed abusing a resident at another are three separate serious incidents at two or more sites: harm `systemic` (the Fort Bend line; AHRC Nassau, 2026-10-17, R3; *flagged*).
   - GLASSDOOR CATEGORY RATINGS: on a Glassdoor snippet the number comes before its label ("3.8 Compensation and benefits 3.7 Diversity & inclusion 3.5 Culture & values ..."); pairing each label with the number after it shifts every category by one and drops senior management. Check each `rating_*` against the pair it cites (UMass Boston, Moffitt, UNICEF; 2026-10-18, R3).
   - SERVICE-AREA POPULATION ISN'T A COUNT SERVED: "serves more than one million residents in a 26-county region" or "provides healthcare to over 400,000 people" in the employer's own words describes its area, not people it treated; Reach is set by place (several counties: Gold), not Titanium or Platinum (MidMichigan, PIH Health, NHS Ayrshire & Arran; 2026-10-18, R3). A count that runs through hospitals it doesn't own (a medical school's "one million patients" across county and children's hospitals) is the same (USC).
   - CIVIL COMPLIANCE AGREEMENT ISN'T A CRIMINAL RESOLUTION: a US Attorney's voluntary ADA compliance agreement that ends a criminal investigation, with civil settlements to the victims, is not a plea, DPA or NPA: legal `serious` and `grave`, not `severe` (Weill Cornell, 2026-10-18, R3).
   - AN OFFICER'S CRIME AGAINST THE EMPLOYER: a former president's guilty plea to padding his own pay is his matter, not the employer's (the Forney line); it sets leadership `some_concerns`, and the legal answers go to the employer's own live matter (Upstate Medical University, 2026-10-18, R3).
   - OWN OVERSIGHT OFFICE'S REPORTS: a UN agency's internal audit and investigations office reporting cases, losses or a death caused by staff ignoring security rules is the organisation's own finding, not a court's or regulator's matter: legal answers unset, the findings counted under worker protection and harm (UNICEF, 2026-10-18, R3).
   - A UTILITY STILL BURNING COAL: `environment: severe` ("its core business is ... burning coal for power") holds for a power group whose own unit's business is lignite power generation and lignite mining and whose own climate page says it is "phasing out coal by 2030", even beside a large renewables arm, so it hides as a sized employer (RWE, 2026-10-18, R3; *flagged for the owner*: whether a utility in a dated coal phase-out should hide).
   - A THIRD PARTY'S MOTION ISN'T A BREACH RECORD: a private party's motion in a regulator's docket alleging an old breach (1.9M emails "stolen" in 2017, three years before the employer existed) sets no `data_breaches` level; only a notice, a regulator's or court's finding, or news reporting of the employer's own breach does (Ziply Fiber, 2026-10-18, R3).
   - STAFF HIRED AREN'T PEOPLE REACHED: second-chance hires (171 people released from prison) are Inclusive Workforce, never Reach, which counts the people its work serves (Liberty Tire Recycling, 2026-10-18, R3).
   - A LICENCE ISN'T AN AUDIT: a state's child-welfare-agency licence for one affiliate is a regulator's permit, not an independent audit; `third_party_auditing` needs audited accounts or an outside certification (Volunteers of America, 2026-10-18, R3).
   - A LAW'S ACCESSIBILITY STANDARDS COUNT AT BRONZE: the Bronze level names "the ADA's or AODA's standards", so an AODA accessibility policy or multi-year plan for its website or places earns Bronze even though Ontario law requires it; the "a notice the law requires never counts" line belongs to Tech Safety, not Accessibility (R3's correction, 2026-10-18: Rippling and LTM had been unset wrongly).
   - A BARE LEGAL-FORM NAME ISN'T AN EMPLOYER: "LTd" with thousands of roles stands in for unnamed employers; its answer (not identified, evidence of namesakes such as LTD Broadband) is discarded, not published, and its jobs need the employer named from each ad (2026-10-18, R3).
   - REVIEWING A MODEL ANSWER'S ITEMS: a `jsfg-company-ai-*` answer cites the evidence of its own stored prompt (`ai_batch_items.prompt`); `hand_score.py view KEY --items` prints the key's current hand evidence pack, whose numbers differ, so read the model answer's items from its prompt. And check first whether a newer hand answer is already published for the key: if so the held model answer is superseded and is discarded, never released (R3's error, 2026-10-18).
   - A DEFERRED PROSECUTION AGREEMENT ISN'T A CONVICTION: a hospital's DPA with the US Attorney over systematic Medicare billing ($8M, monitoring, the court accepting it) keeps legal `severe` and `deliberate_wrongdoing`, but `legal_status` is `ruled_against_or_penalised`, never `criminal_conviction` (WakeMed, 2026-10-18, R3).
   - A DEATH CAUSED BY A CONTRACTOR, WITH NO SUIT OR FINDING: a home-care patient's death after a private pharmacy's machine-dispensing error, announced by the public care provider that used the service, sets harm `isolated` and is stated, but sets no `allegation_gravity` or `matter_tie` (rule 55; Satakunnan hyvinvointialue, 2026-10-18, R3).
   - A CULTURE REVIEW AND A GOVERNMENT TAKEOVER AREN'T A SUIT: an independent review finding widespread discriminatory and abusive behaviour, and ministers handing the authority's governance to commissioners, set treatment `harassment_or_discrimination`, worker protection, leadership and enforcement, while gravity and status follow the legal matter that sets severity (an unfair-dismissal ruling: `harm_to_people`) and `matter_tie` stays empty (South Wales Fire and Rescue Service, 2026-10-18, R3; the British Council line).
   - A FUNDING AGENCY DOESN'T DELIVER ITS GRANTEES' CARE: a federal agency whose 3,000 grantees' health centres served 32.7M patients takes Essential Needs and Most Vulnerable Bronze (the PPFA line) and Reach by place (nationwide: Platinum), the patients stated as the centres' (HRSA, 2026-10-18, R3). So does a national membership body whose office "does not provide direct services": the network's 16M people, 45,000 staff and the brand-wide Glassdoor page (city pages of local agencies) aren't set as its own (Catholic Charities USA).
   - A BELOW-AVERAGE OUTSIDE RATING EARNS NO QUALITY MEDAL: a CQC overall "Requires improvement" (third of four) sets no Quality Outcomes medal, as rule 15 does for Impact Measurement (Barts Health, 2026-10-18, R3).
   - OWN PATIENT COUNTS AT A TENTH STILL CLIMB THE COUNT TABLE: 1.2M unique patients or 1M visits a year in the employer's own words count as 120,000 or 100,000: Reach Platinum, not Gold (Providence Swedish, MUSC; R3 restored both after lowering them, 2026-10-18). A population figure ("1.5 million people rely on us", "the two million people of east London") is the area's, set by place.
   - A STAR BREAKDOWN THAT CONTRADICTS ITS RATING: when a Jobstore page's star counts sum to a different total and average (97 reviews at 3.2) than the page states (93 at 3.7), its rating, sentiment and sub-ratings are unset (MUSC, 2026-10-18, R3).

8. **The owner's rulings of 2026-10-23** (asked directly; they settle four questions the reviews left open). *Owner's
   decisions.*
   - ATTACKERS IN ITS CARE: a student's, patient's or resident's attack is treated like an outside attacker's (rule 31): grave
     against the employer only when an outside source (court, regulator, official or independent inquiry) finds it failed its
     duty of care. A settlement alone is its legal matter by amount (`harm_to_people`, `settled`), not grave. Its own internal
     investigation is not an outside finding.
   - A SUICIDE IN ITS CARE with no outside finding of failure is not grave and doesn't hide a small employer (not a death tied
     to it); a harm matter only with an outside finding of failure. A family's suit is a legal matter by amount and stage.
   - OWN COUNTS OF UNIQUE PEOPLE: an employer's own count of unique people served a year counts in full (`helped:` with
     `scope=`); only cumulative or undated totals are cut (the review lead records them at a tenth, as visits). This
     supersedes R3's "own patient counts at a tenth" line above for dated yearly counts of people; visits, encounters and
     cases stay at a tenth.
   - OWN LEGAL IDENTITY: a hospital, college or subsidiary with its own legal identity (own EIN or Form 990, own company or
     charity register number) is graded on its own record; its parent's matters count only where an item names it. Units
     without legal identity (a dba, a division, a campus, a bureau, one school of a trust) stay under the parent.

9. **Cases settled in the grave audit (9.120.0, 2026-10-24)**, which read every live answer with a grave mark, a matter_tie
   or a death or abuse in its cited legal or harm items against 8 above and the Seriousness table
   (python/experiments/grave_audit_2026_10_24/: out/decisions.tsv has every key's case). *Review precedents.*
   - OUTSIDE FINDINGS THAT KEEP GRAVE: an OCR or Education Department Title IX violation finding (Holmdel, Terrell ISD,
     Alpine), a jury verdict (AltaPointe), an OSHA or Cal/OSHA citation after a worker was killed or attacked by a resident
     or patient (Cascadia, Zuckerberg SFG, North Suffolk), a coroner's Regulation 28 report to prevent future deaths
     addressed to the employer (NHS England, Nuffield, National Trust), a county governor's or regulator's finding that it
     broke the law before a death (Oslo kommune), a regulator's abuse or neglect citation or abuse icon at a home it runs
     (Cura, Ascension Living, Franciscan Ministries, Tallahassee Memorial): `finding_of_fault`.
   - NOT AN OUTSIDE FINDING: its own inquiry, a report it commissioned or a lex Maria self-report (MSF, Hebrew Union,
     Norrköping); a regulator's police report alleging a work-environment crime after an outsider's attack (Region
     Gävleborg); a settlement alone over a pupil's, patient's or outsider's attack or a hazing death (Cornell, MIT, Dubuque,
     Virginia Tech's $11M, Montgomery County); a suicide suit or settlement (Fraser Health, Kitsap, Stanford, Greenwich).
   - FAILURE TO PROTECT FROM STAFF stays grave (a suit or settlement naming it over a teacher's, coach's, director's or
     doctor's abuse: Philadelphia, Cleveland Clinic, Kodiak, Simmons); from pupils it follows ruling 1 (Lake Washington,
     Orangeburg). When the item doesn't say who the assailant was, the update reads the evidence for it (Atlanta, Hillside).
   - A MATTER'S PARTY: a settlement paid by doctors, not the hospital, is not its matter until an item shows the hospital a
     party or payer (MGH); an individual's licensing case or arrest is the individual's (NSW Health, Fresno Unified's nurses,
     Petersburg); a hospital or unit with no legal identity of its own (a dba, a division) counts for its group, a legally
     separate subsidiary or hospital does not (the owner's ruling 3 of 2026-10-24 below).
   - NOT GRAVE BY THE TABLE: harassment or retaliation without assault (Ryan Companies' EEOC conciliation, Adelaide, Brock),
     an amputation or brain-damage injury suit (UC Irvine, MidMichigan), a pet's death (Elanco), a near-death (GNC, Donor
     Network West), a recall with deaths but no suit, settlement or finding (Edwards), the seller named in another maker's
     outbreak suit (Schnucks).
   - GRAVE BY THE TABLE, cited first: a death suit or settlement on a non-grave answer (Bridgestone's tyre deaths, Pilgrim's
     listeria, Emerson's mesothelioma verdict, Duke Energy's electrocution suit, ABB, Inc.'s workplace death suit), a
     criminal charge for endangering the public (Radius Recycling), knowingly selling recalled infant sleepers tied to deaths
     (TJX).
   - THE OWNER'S RULINGS OF 2026-10-24 on the audit's questions (*owner's decisions*): (1) covert filming of people in the employer's care by its staff is abuse: grave (Johns Hopkins, Northwell, Region Kronoberg); (2) a death suit over a third party's killing on its premises, or by a contractor's worker, is harm only (`harm_to_people`, no matter_tie) unless a finding names the employer's own failure (Costco, Best Buy); (3) a legally separate subsidiary's matters stay on the subsidiary's own record: the parent is graded on its own matters and on those naming the parent or the group's leadership (ScottishPower's fine is not Iberdrola's, ABB, Inc.'s suit is not ABB's); (4) a toxic-exposure, public-nuisance or asbestos settlement with no death named and no finding is not grave (Sherwin-Williams' lead paint, Medline's ethylene oxide, Brenntag's and Trane's asbestos settlements). (5) The 9.120.0 audit's group reading (a subsidiary's or a group hospital's matter set against the parent: Iberdrola, ABB, FirstEnergy, Airgas, U-Haul, Bridgestone/Firestone, health systems' separately incorporated hospitals) is reversed by (3); 9.120.1 re-checks them.
   - STILL OPEN (kept as stored): an executive's indecent exposure (Sierra Club); a council-commissioned independent inquiry after staff's convictions (City of Edinburgh); repeated restraint of a child as punishment (East Hartford).

## 9. Answers set by code (v6 and v7)

These run on every new answer (`python/ai_batch.py`) and, through `reapply`, on published ones. For a large employer,
the review report lists what they set; check each like any other answer.

1. **Size, age and finances from filings** (`python/own_data.py`). A filing's headcount replaces the model's size:
   the largest count an SEC annual report states (Citigroup's 10-K also gives a subset), else the Charity
   Commission's annual return, else a Form 990's salaries over $60,000 a head (rough). A filing raises its age, never
   lowers it: the first SEC filing, the IRS ruling or the charity's registration shows it was at least that old.
   Finances: section 3. *Owner's decision (2026-10-03).*
   A 990 must be the employer's (2026-10-04): about 20 of 58 matches were another organisation of the name (Enterprise
   Center for Enterprise, Emerson Hospital for Emerson, a Nebraska club for Circle K), and their payrolls would have
   made Enterprise 43 staff. No match without filed figures of $100,000 or more a year; a short or one-word name needs
   the job's state; a company the SEC lists gets none; and the IRS facts go when the 990 pays under 100 staff while the
   evidence states 1,000 or more, or this site holds more of the employer's ads than that. Lost with them: MultiCare,
   ProMedica and Verland's real 990s, whose sample jobs give no state ("Unknown"; ProMedica's "Oregon" is a town in
   Ohio). Left: a sub-entity's 990 can still stand for a whole system (Sanford Health's is its Wheaton hospital's).
   9.72.1 (2026-10-18): a 990's payroll estimate is a floor, never a ceiling. When the employer's own evidence or the
   item its size answer cites states more staff than the estimate, at a larger size level (a directory's "1001 to 5000
   Employees" counts at its lower bound), the size follows that count (Guthrie Clinic's 6,500 caregivers beside a 990 of
   about 970; RHA Health Services); an SEC annual report's own headcount still leads.
   *Review precedent, flagged for the owner.*
2. **Completeness rules** (`python/completeness.py`). An OSHA penalty, an EEOC or attorney-general settlement, or a
   Violation Tracker entry that names the employer as the party raises a "none found" answer to `minor`, citing it
   (the record proves a matter, not its seriousness). A nationwide opioid matter sets harm to the people served
   `systemic` (section 4). Answers that already report a finding aren't changed. The employer must be the party, by
   strict name matching: the insurer Alan isn't "Attorney General Alan Wilson"; a row on Fastenal's Violation Tracker
   page isn't Danaher's; "Philips Entertainment Lighting settles" is a subsidiary's matter. On published answers it
   made 13 changes, among them Tenet, Rockwell, Tapestry, Denny's, Hitachi, Randstad and American Tire Distributors.
   *Owner's decision (2026-10-03).*
   The item a `legal_severity` answer cites sets `serious` when the answer graded it lower: a class, collective,
   representative or PAGA action (filed, certified or settled), or a sum of $1 million or more the employer pays, in its
   title or opening, naming the employer (`completeness.understated_legal_severity`, 2026-10-04). Not a law firm's
   investigation advert, a dismissal, or another business sharing a word of the name (Waddell & Reed isn't Reed). It is
   read before the records above, so Randstad's $50,000 EEOC record doesn't stand in for its cited $1.25M class action.
   On published answers it raises 48, most written before the prompt stated the line: Hannaford's "agrees to settle
   class action lawsuit for nearly $9 million" was `moderate`. *Owner's line (section 3), applied by code.*
   A Violation Tracker row counts when it is on the employer's own page, named in the page's address (`/parent/kohls`,
   `?parent=h-and-r-block`, punctuation aside; thermo-fisher-scientific is Thermo Fisher's), its subsidiaries' rows
   included; elsewhere only a row naming the employer counts (BP's page in TravelCenters of America's evidence). Pages
   of other businesses that read as the employer's are listed by hand (`VT_OTHER_BUSINESS`: Heico Companies LLC isn't
   HEICO), and so are rows a parent's page files for a business it had demerged (`VT_OTHER_BUSINESS_ROWS`, 9.2.3: Time
   Warner Entertainment-Advance/Newhouse Partnership, Time Warner Cable's and Bright House's, on Warner Bros. Discovery's
   page with a 2013 wage suit). On those rows, a government agency's (not a private lawsuit's) consumer-protection penalty of $100,000 or more
   sets `product_service_health` to `serious_problems` (2026-10-04): Advance Auto Parts' New York attorney-general
   penalty, Kohl's FTC penalty, Sysco's $19.4M California settlement, M&T Bank's and JPMorgan Chase's CFPB penalties.
   *The prompt's line (section 3, `product_service_health`), applied by code.*
3. **The matter list** (large employers). A cheap model lists every legal or regulatory matter in the evidence, and
   the review report marks those no legal answer cites. Settle each marked one in the note: graded, not the employer's
   (section 1.2), or not a matter against it (section 3). *Owner's decision (2026-10-03).*
4. **v7's code rules** (2026-10-03): review levels from the sub-ratings, and no treatment above `mixed` without one
   (2026-10-04); themes only from review pages or a workers' class action (section 6); and the OSHA inspection rule
   for safety at work (`completeness.py`, section 6.7).

### Harm reduced and customers empowered (Impact, 8.37.0)

*The owner's categories (2026-10-05): "harm reduced (via violence prevention, social justice, environmental harm reduction
etc)" and "customers empowered (via education, resources, self defense, certifications, etc)".* Asked in the tier call
(scoringPipeline.md layer 5). Every level needs an item describing a programme, product or service that does this for
the people it serves, and what it does: a list of its products, a store, home or careers page, a job ad, its staff's
volunteering or a ranking isn't one (the first version cited all of these: Advance Auto Parts' shop page, BJAK's job
openings, Mastercard's staff volunteering). The two highest levels need an outside source. The Red Cross's first-aid
and lifesaving courses are customers empowered `significant`; Adecco's free forklift certification and Randstad's
reskilling programme `some` (experiments/2026-10-05_impact_questions_strict). *Review precedents.*

## 10. Scorecard v11's medals (live since pipeline 9.0.0, 2026-10-07)

*The owner's redesign (2026-10-07): "we score for what the companies says instead of measurable outcomes".* Every medal's
threshold is in [scoringThresholds.md](scoringThresholds.md). These rules settle what the thresholds leave open; they
come from labelling 40 employers by hand before any model answered (python/experiments/v11_labelled/labels.json, R1-R18)
and from reading the benchmark's disagreements.

**Owner's decisions (2026-10-07):**

- **What counts:** an outside source, or the employer's own statement about a concrete programme, product, number or
  decision. A goal, pledge, value, mission statement or slogan never counts.
- **An employer with nothing found and no harm scores 65.** Medals lift it; only Safety & Harm Reduction and the
  environment take points away; a harmful business hides it and its Impact medals don't count.
- **Nonprofit hospitals and public bodies are believed about their missions:** their legal form and their measured
  results decide, as for anyone.

**Review precedents (2026-10-07, the labelled set):**

1. **One item must show the level.** Two items can't add up to it (Apple's 60% emissions cut is its own figure; the
   verification is in another item, so Stewardship, not Climate Leader).
2. **An employer's own 10-K, annual report or Form 990 is its own statement**, not an outside source; the public records
   and this site's measures are outside sources. So is its case study in the UN Global Compact's case library: Iberdrola's
   29% emissions cut there is Impact Measurement Bronze (2026-10-08).
3. **Food means a grocery store or supermarket, a food bank or a meal programme**, not restaurants or convenience stores
   (Essential Needs Bronze).
4. **Paying for care isn't delivering it:** a health insurer or benefits manager earns Essential Needs Bronze at most,
   unless it runs care itself (Centene; CVS's Caremark).
5. **A state's or city's main work isn't food or care:** a public body's meal programme is Bronze, not Silver (Kentucky).
6. **A city or county government reaches Civic Silver** without a population number (City of Austin).
7. **Checks of its suppliers count under the supply chain, not Human Rights**, which needs its own operations' checks,
   legal help or rights work.
8. **A conflict-minerals report with its smelters checked is supply-chain Silver**; an own sourcing programme (Starbucks'
   C.A.F.E. Practices) counts as certified only when the item says an outside body checks it.
9. **Research for fossil fuels, weapons or other harmful businesses never counts** (BP's $301M R&D).
10. **Pay posted on job ads is pay transparency (Quality of Life)**, not Executive Pay; a published salary schedule for
    every job class is (Kentucky: salary bands of all its roles).
11. **Scholarships to students aren't gifts to charities** (KinderCare); a stated amount to named or counted charities is
    Philanthropy Bronze, $1M+ a year from an outside source Silver (7-Eleven's $14M to 113 children's hospitals). The
    giving must fall in the last 3 years: an undated fact sheet's "since 2019" total with no legible later year shows none
    (DocuSign, 2026-10-08). Gold's nonprofit status needs a register item (section 5, item 7: the IRS's record or a
    charity register): a partner university's page calling a health system "private not-for-profit" can show its
    ownership, but not the medal (Cape Fear Valley Health, 2026-10-10, 15a740). A Charity Navigator, GuideStar or IRS
    mirror page showing the employer's own EIN and 501(c)(3) status reproduces the IRS record and counts (Centerstone,
    IRSC; 27f644's reading, 2026-10-10). The employer's own report or profile ("a non-profit 501(c)(3)") doesn't (YMCA of
    Metro Atlanta).
12. **Reach counts only the people of the people-serving categories**, at the level its own evidence gives (since 9.73.0,
    the owner, 2026-10-17: "Remove the cap & base the reach medals awarded based on the evidence only"; until then it never
    stood above their best medal); patient
    encounters aren't people (Tenet's 8.5M encounters). Since 9.25.0 a hand answer records that count as its internal `helped:`
    line (howToGradeEvidenceBased 0.4.1; the owner, 2026-10-11: "reach is a bit lacking, so make sure it keeps up with
    other medals"): the count sets Reach's floor by Reach's own numbers; a count of events stands for fewer people (visits,
    encounters and admissions a tenth, meals and rides a hundredth: Tenet's 8.5M encounters show 850,000 people, Platinum,
    not Titanium); and a medal for work delivered to people (essential needs, the most vulnerable, customers empowered,
    human rights, civic infrastructure) never stands beside an empty Reach: with no count, Reach takes its place clause,
    cited to the item showing where the work is delivered. Counts of customers in general, sites, beds, providers and
    products stay out (52644d; the divisors are *flagged for the owner*).
13. **Charity care or community benefit counts for Serving the Most Vulnerable:** $10M+ a year Gold, $100M+ Platinum (Form
    990 Schedule H or audited accounts).
14. **Climate Leader's core-business clause takes the employer's own reported figures** (1 GW, 1 Mt CO2e a year); its own
    50% cut needs outside verification. (What it delivered for others is Climate & Environmental Harm Prevented, where
    since 9.90.0 its own figures climb the same half-step ladder one full level below verified ones: 10.59.) Carbon-free power counts, nuclear included (Constellation; *flagged for the
    owner*).
15. **A rating in the bottom half of its scale earns no Impact Measurement medal** (Tenet's CMS 2.2 of 5, Appalachian
    Regional's 2 stars).
16. **An organisation of a similar name isn't this one:** World Vision Canada's Charity Intelligence rating isn't World
    Vision's. The World Vision whose jobs this site lists is World Vision International (its Workday site's field offices
    in some 40 countries; corrected 2026-10-08 from "(US)"), so World Vision Inc.'s (US) Charity Navigator and
    CharityWatch ratings, Form 990 and McMahon settlement, and World Vision UK's Charity Commission case, are members' of
    its partnership, not its own (the Forvis Mazars line).
17. **Military or defence ties are money earned now from its own work:** a 1983-87 contract of a subsidiary sold since
    isn't (Emerson); a weapons maker among a software firm's customers isn't, under the 10% rule (Chainguard); a
    staffing firm's own engineering on missile-defence systems is (Actalent).
18. **To settle when the re-ask's large employers are read:** continuing education for an insurer's provider network as
    Customers Empowered (Centene); a public school district's IRS public-charity record as nonprofit status (Anchorage);
    a school's pupils earning both Customers Empowered and Serving the Most Vulnerable (*flagged for the owner*).
19. **An awards body's own profile page is an outside source**, as a ranking body's own list is, though its words echo
    the employer's: Inspiring Workplaces' profile calling Ledcor "a privately-held, employee-owned company" earns Worker
    Ownership Platinum ("called an employee-owned company by an outside source"); Ledcor's own figure, 800+ employee
    shareholders of 9,000 staff, wouldn't show 51% (2026-10-08, *flagged for the owner*).
21. **Its own words about an outside rating don't earn a medal that needs one** (the Hospital for Special Surgery line
    above applies to every v11 medal): Leapfrog grades, U.S. News rankings, CMS stars, a Disability Equality Index score or
    a CDP A announced only on its own pages, in its own annual report or on a wire don't show Essential Needs Gold or
    Platinum, Impact Measurement Gold, Accessibility Gold or harm reduction's lead; the medal falls to what the evidence
    shows otherwise. Tufts Medicine (2023 grades, not current either) and Vitruvian Health went to Silver and Bronze,
    Shriners Children's (a 2021 ranking) and VCU Health from Platinum to Silver, and VCU's harm reduction to nothing found
    (2026-10-08). Its own statement of a certification it holds (ISO 27001, SOC 2) or a conformance report it publishes is
    a fact it can state (Tech Safety Silver, Accessibility Silver), and an externally assured report on its site is the
    assurer's check (Impact Measurement Gold: Kyndryl's limited assurance). Since 9.3.0 code holds this
    (`claim_check.OWN_RATING_LEVELS`): such a medal falls to Bronze (essential needs, measurement) or nothing found
    (accessibility, harm reduction's lead). The line holds for Governance Certified too: Eaton's Ethisphere listing is only
    on its careers pages and its own release on 3BL Media's wire (Oversight, 2026-10-08); and for Customer Reputation:
    Huron's KLAS #1 and Surge Staffing's Forbes list are their own words (`normal`).
20. **Building for oil, gas, pipeline and mining clients is neither a harmful business nor an environmental finding:**
    v11's environment levels name violations, regulators' findings, road fuel and extraction or refining, and the
    ordinary footprint isn't a finding. Ledcor's ZoomInfo sector list cited for harmful-business ties and its values
    page cited for a `significant` environment went to `none` and `none_found` (2026-10-08). The v7 `harm` lines on
    fossil-fuel equipment (Flowserve, GE Vernova, section 5 item 3) aren't v11 environment levels.
22. **An investor's page isn't an outside report for Gold:** Bain Capital Double Impact's 639,273 visits for ConvenientMD
    meet Essential Needs Silver's count, not Gold's outside report (2026-10-08).
23. **Training its own staff isn't Customers Empowered:** Ofsted's report on Barchester's apprenticeships for its care
    staff is workforce training (Inclusive Workforce Bronze), neither education for the people it serves nor a measure
    of its care (2026-10-08).
24. **A franchisee's, affiliate's or foreign sister company's page is another entity:** an independent Beltone
    franchisee's breach and a franchised centre's accessibility statement aren't Beltone's; Carglass France's Indeed page
    and Carglass Italy's Glassdoor page aren't Carglass GmbH's reviews (2026-10-08).
25. **Emergency services earn Civic Bronze** (Bronze's own words): a Level 1 trauma centre (Children's Wisconsin) or an
    emergency department with 52,000 visits a year (Ellis Medicine); Silver needs public infrastructure as its main work
    or a public body (2026-10-08).
26. **Running the homes people live in is "shelter or housing" (Essential Needs Bronze, Bronze's own words), whoever
    pays the rent:** ZRS Management, which operates more than 120,000 market-rate apartments for their owners, earns
    Bronze and nothing higher (Silver needs housing as a counted or licensed essential service). An estate agency that
    sells and lets homes doesn't run them (Spicerhaart: no medal). Affordable or senior housing goes further through
    Serving the Most Vulnerable (United Church Homes, Presbyterian Homes). *Settled while reading (2026-10-10, 31be2f);
    flagged for the owner, since it gives every apartment operator a medal.*
27. **A healthcare staffing agency supplies clinicians and doesn't deliver care:** no Essential Needs medal from its
    placements; its `care_education_public` placement answer carries that (FlexCare Medical Staffing; 2026-10-11,
    52644d).
28. **A bank's Community Reinvestment Act performance evaluation is a regulator's check of its results:** a rating of
    Outstanding or Satisfactory (the top half of the four) earns Impact Measurement Gold and counts as an independent
    check, as CMS stars do; Needs to Improve or Substantial Noncompliance doesn't (item 15). Flagstar Bank: the OCC's
    Satisfactory of October 2023 (2026-10-11, 52644d; *flagged for the owner*: most banks are rated Satisfactory, so
    say if only Outstanding should count).
29. **A cut in emissions per employee isn't the "measured cut in its own emissions" the Stewardship medal needs,**
    even beside an SBTi-validated target: FTI Consulting (45% per employee, 2019 to 2023) earns Impact Measurement
    Gold for its verified inventory, not the environment medal (2026-10-11, 52644d).
30. **Advocacy & Systems Change (`advocacy_impact`, 9.32.0; the owner, 2026-10-12: medals "for organizations that advocate
    & have measurable impact elsewhere", 350.org the example).** What earns it is a change that happened outside the
    organisation and is tied to its work, by the kind each field has: a law, rule or budget (health, education, poverty,
    housing, civic life); a ruling (justice); money moved or a project stopped (climate: a divestment commitment, a
    pipeline or plant cancelled); acres protected (conservation); companies or institutions changing a practice (animal
    welfare, supply chains, technology). Settled with the category:
    - **Effort never counts:** a campaign, a march, a petition, a report, testimony, a bill introduced, awareness raised,
      members or followers. Nor does a change still promised and not made.
    - **Whose win:** a coalition's win counts for a member the source names among those credited; Platinum and Titanium
      need a source calling it a leading party. Its own claim of a win is Bronze (one) or Silver (three, dated).
    - **Not here:** lobbying for its own commercial interest (a trade body, a company's subsidy), a change that takes
      protections away from people, an election or appointment won. A rights ruling or law counted under Human Rights &
      Civil Access is counted there only; a rights organisation's other policy wins count here.
    - **A service provider that also advocates** (a hospital lobbying for coverage, a food bank for a nutrition law) can
      hold it beside its people-serving medals: Bronze or Silver without advocacy being a main part of its work, Gold
      upward only when it is.
    - **Contested moral questions** (abortion, guns, immigration enforcement): record the change the evidence credits
      to it in neutral words and flag it; *the owner has not ruled on these.*
    - It is not a people-serving medal: no `helped:` count, no Reach, and Impact Measurement may stand on it.
    - **A court record is outside credit** (9.33.0, from the trial on 24 employers): a ruling, order or settlement in a
      case the organisation brought or argued is tied to it by the record itself, so Earthjustice's wolf ruling is Silver or
      better, not Bronze. Welcoming or celebrating a law is not a claim to have won it (International Justice Mission's
      page on the REPORT Act earns nothing by itself).
31. **How a death or abuse matter is tied to the employer (`x: matter_tie`, 9.33.0; the owner's go-ahead, 2026-10-12).**
    Ninety-odd of the first 350 hand answers of 2026-10-12 were marked `grave`, on anything from a coroner's finding of
    neglect to a student's death with no suit, a staff member killed at home, or a case the employer won. Every answer
    with `grav=grave` now names the tie, citing its item, and `add` refuses a grave level the tie doesn't carry:
    - `finding_of_fault`: a court, coroner, regulator or its own investigation found fault. Grave.
    - `settled`: it settled a claim over the death or abuse. Grave.
    - `alleged_or_pending`: a suit, charge or complaint alleges it, with no outcome. Grave (the owner, 2026-10-04: a death
      tied to the employer hides it, alleged or found).
    - `third_party_attack_at_work`: a worker killed or attacked at work by an outsider (a nurse shot in a car park, aid
      staff killed at their camp). Its staff were the victims of a third party: stated in the summary, never `grave`, and
      it sets no worker-protection or safety finding by itself (the coordinator's ruling, 2026-10-20; before it, such a death
      counted under the thresholds). It is grave only when an outside source (an inquiry, a court, a regulator) finds the
      employer failed its duty of care: that is `finding_of_fault`, citing that finding.
    - `cleared_or_dismissed`: a jury cleared it, the suit was dismissed on the merits or ended in judgment for it. Stated in
      the summary and not counted: never `grave` (Dos Santos; Denver Health's 2026 verdict).
    - `not_tied_to_its_work`: a death the evidence doesn't tie to its work (a staff member killed at home, a leader's
      illness, a private accident, a crime by a stranger on its grounds, an attacker's stated motive). Stated at most, never
      `grave`.
    A legal status the scale lacked goes with it: `status=dismissed_or_cleared@ITEM` for a most serious matter that was
    dismissed, dropped or decided for the employer. The scorecard still reads it as `alleged_or_pending` (the standing
    convention), and the answer keeps the outcome for the day the scale gains the level; the audit summary must say how it
    ended. *Not yet done: the live site's own death check reads the summaries, not this answer.*
32. **What kind of entity the key names (`x: entity_kind`, 9.33.0), asked of every employer.** `independent`; or
    `affiliate_with_own_board`: a section, chapter, member or hospital with its own board or legal identity inside a larger
    movement or system (a Médecins Sans Frontières section, a Planned Parenthood affiliate, a member hospital): its levels
    rest on its own record, and a finding, death or settlement of the parent, the movement or a sister body is stated in
    the summary as theirs and sets no level, nor are their staff, people-served or review numbers its own (*my reading,
    flagged for the owner*: seven MSF keys were answered both ways on 2026-10-12); or `branch_or_unit`: a
    department, site, office or brand of a named parent, which is not graded by itself: `drop` it, naming the parent. **A campus of a multi-campus university or college system that has its own chancellor or president and does its own hiring** (a University of California campus, a state university's regional campus) is `affiliate_with_own_board`, graded on its own record, though it has no board of its own: its jobs, staff, students, findings and reviews are its own, and the system's or a sister campus's are stated as theirs (2026-10-13: five such campuses were dropped in one day and their jobs left unscored; a site, department, school office or brand is still dropped).
33. **Nature & Animals Protected (`nature_protected`, 9.33.0).** What its own work protected or restored, counted: acres,
    miles of river or coast, animals a year rescued, treated or rehomed, tonnes removed, a species' recovery. Since 9.90.0
    also animals spared a year by what it sells (plant-based or cultivated protein, humane alternatives to lethal methods,
    by a stated method; never offsets, pledges or an animal-product company's own welfare improvements), and its levels go
    in half-steps, own reports one level below verified ones, the better of absolute and per staff (10.59). Land it buys
    and keeps as a reserve counts (that is its work); a law or designation it won from others is Advocacy; its own footprint
    is the environment medal. Never: animals kept for display, sale, food or research (a zoo's or aquarium's collection
    earns it only through rescue, rehabilitation or release), paid veterinary care, farming, fishing or forestry for sale.
34. **Culture, Knowledge & Public Access (`culture_access`, 9.33.0).** What it preserves and opens to the public, and how
    freely: a museum's, library's or archive's holdings and visits, a public broadcaster's audience, an open archive's
    use. Visits count here though they are not people served (`helped:` and Reach are unchanged). Never: entertainment
    sold at market prices, a commercial catalogue, marketing. A public library's lending as a public service may hold
    Civic Infrastructure as well, on a different count.
35. **Quality of Outcomes (`quality_outcomes`, 9.34.0; the owner's go-ahead, 2026-10-12).** How well it does its care or
    teaching, by an outside body's measure. The federal lines in the public records are outside sources and are cited as
    items: CMS Care Compare's stars (hospitals, nursing homes) and the College Scorecard's graduation rate beside the
    median for its kind of college.
    - **One rating, one category.** A rating that is the only ground for an Essential Needs level (its Gold by "CMS 4 or 5
      stars") stays there; give this medal on a second, different measure, or move the rating here when a count carries
      the Essential Needs level by itself.
    - **Systems and chains** take the rating of most of their sites or their average (the CMS line gives it): one
      five-star hospital among two-star ones earns nothing here. A matched line names the facility and its town: when
      it is not this employer's (a namesake in the same state), put it on `notme:` and do not use it.
    - **Never:** accreditation or a licence every provider must hold (Joint Commission, a state licence, regional college
      accreditation), a "best employer" award, a ranking the employer paid for, testimonials, one department's rating
      given as the whole organisation's.
    - **A health system's line** (9.37.0) gives the stars of all the hospitals AHRQ's Compendium lists under it: the
      average and the spread set the level, as the systems rule above says. Its second line gives **uncompensated care**
      as a share of operating expenses. That is charity care plus bills patients did not pay, so it is not the
      charity-care share Affordability asks for: cite it as context, and set Affordability's charity-care levels only
      from an item that gives charity care itself (Schedule H, audited accounts).
    - A low rating earns no medal and takes no points here; a regulator's finding of poor care is Safety's and the
      audit's, as before.
36. **Affordability & Free Access (`affordable_access`, 9.34.0).** Shares, prices and rules: care free or priced by income,
    charity care as a share of spending, Pell share, net price for low-income families, tuition-free places. The dollar
    totals and head counts that set a Serving the Most Vulnerable level are not used again: "$40 million of charity
    care" sets that medal, "charity care is 6% of its spending" sets this one, and the same item may give both figures.
    - A federally qualified health centre's sliding fee is required by law, and still counts: the rule is what serves
      people. A HIPAA-style notice is different (it gives nobody anything).
    - **Never:** discounts, coupons, free trials or freemium tiers of a commercial product, payment plans, loans,
      accepting insurance or Medicaid as such.
    - **Capped at Bronze** when an outside source in the evidence found it suing patients or students, or sending them to
      collections, over bills they could not pay, or denying care it owed. Say so in the summary.
37. **Climate Solutions Delivered (`climate_solutions`, 9.34.0).** What its products, projects or services delivered,
    counted: MW built or run, tonnes avoided or removed, homes retrofitted, vehicles, chargers, heat pumps. Capacity
    announced, under development or in a pipeline is Investment in Future Impact, never this. A pledge's progress figure
    is delivered, not planned (Trane's "331 million t CO2e reduced from customers' footprints since 2019" toward its
    gigaton goal); a lifetime projection ("expected to avoid 463 Mt over their lifetime") is not. Since 9.90.0 the levels
    go in half-steps, its own figures one full level below verified ones, the better of absolute and per staff (10.59). A climate company may hold
    the environment's upper level as well (that medal reads its own record and footprint). Never: fossil gas, "clean
    coal", biofuels from food crops, offsets bought. A utility counts only its carbon-free capacity, and its fossil
    generation is the environment's as before.
38. **Donation & Transplant (`donation_transplant`, 9.34.0).** Blood, organs, tissue, corneas, marrow, donor milk, donors
    registered: an organisation that collects, recovers, matches, banks or transplants as its own work. A hospital's
    transplant programme counts by its transplants (registry data is an outside source). Paid-plasma collection for
    medicine making is Bronze at most. A blood drive it hosts, or staff who donate, never counts. It needs no `helped:`
    count, and the same patients are not counted again under Essential Needs.
39. **The four medals few answers held (9.34.0: 2, 2, 3 and 6 of 923 hand answers).** Their thresholds were written for
    companies; the employers answered are mostly hospitals, schools, colleges, charities and agencies.
    - **Environment's upper level** (`environment=stewardship`): a validated science-based target OR a measured cut of 25%
      with its figures (both were asked together before), or AASHE STARS Gold, EcoVadis Gold, a Practice Greenhealth Top
      25 or Emerald award, LEED Gold or Platinum for most of its buildings. One LEED building is not most of them.
    - **Tech Safety** counts how an organisation protects the records of the people it serves, at Bronze (named
      protections, described) and Silver (HITRUST, SOC 2 Type II, ISO 27001, Cyber Essentials Plus). A breach of those
      records in the evidence leaves Bronze at most; a notice the law requires never counts.
    - **Ethical Supply Chain** counts what an institution buys: Bronze a purchasing programme with a counted result or
      Worker Rights Consortium, Fair Labor Association or Electronics Watch affiliation; Silver 20% of food or spending
      from certified, local, diverse-owned or social-enterprise suppliers, or a Fair Trade campus or town designation;
      Gold 50% by an outside count.
    - **Investment in Future Impact** counts new capacity of an organisation already delivering (a hospital wing, a
      clinic, a school, homes), by what it adds, counted, with its funding secured or building begun for Silver.
      Replacing or refurbishing, a strategic plan with no budget and an unmet fundraising goal never count.
40. **What it mainly provides: a tier list for every type (9.35.0; the owner, 2026-10-12, on the audit of that day).**
    Every organisation type now has its own question, `x: purpose_<type>=LEVEL@ITEM` (19 types had one; the other 28 are in
    `python/product_kinds.py`). `python3 python/hand_score.py kinds TYPE` prints the levels, their tier (Vital, Beneficial,
    Ordinary, Contested, Harmful) and what each takes.
    - **The main line decides**: what most of its revenue, staff or sites are in, by an item that says so. A side line
      never sets the level. With no item, the type's Ordinary default at `@0`.
    - **It is what the work is for, never how well it is done.** A safety-net clinic with a bad record is still
      `safety_net_or_free_clinic`; its record is the audit's and Safety's. A top level is not praise.
    - **Ownership words in a level** ("investor-owned", "nonprofit or public") follow the ownership answer and its item.
    - **Policing, prisons and immigration enforcement take the bottom marks** (the owner's ruling, 2026-10-12: "these
      should earn bottom marks whenever possible. One exception: if the policing is explicitly de-escalation &
      increasing of peace"; 9.35.1). A body whose main work is policing, a sheriff's office, prisons or jails, probation
      or parole, border or immigration enforcement, or prosecution is `enforcement_or_corrections` with
      `harmful=core@ITEM` (the same item): Harmful tier, its medals void, hidden on the live site, as an armed force has
      been since 8.49.0. `add` refuses the level without `harmful=core`.
      - **The exception**: `peace_and_de_escalation`, `harmful=none`, only when an item states that its main work is
        de-escalation and keeping the peace without force (an unarmed crisis-response team, violence interruption,
        mediation, restorative justice, re-entry support). A police department with a de-escalation unit or training
        programme is still enforcement: the main line decides.
      - **A general government is not its police.** A city, county or state that runs a police force or a jail among its
        services is `general_government` (or the level of its main services), `harmful=none`; the department itself,
        hiring under its own name, is enforcement. Courts, public defenders, fire and emergency medical services, child
        protection and victim services are not enforcement.
      - **Companies**: one whose main line is running prisons, jails or immigration detention, electronic monitoring,
        bail bonds, or locating people for immigration enforcement is `harmful=core` and takes the lowest level of its
        type's own question; such work as a side line is `ties` at any share (this settles the flag of 2026-10-10 on
        services that locate people for immigration enforcement).
      - Firearms retail stays in general merchandise until ruled on.
    - Points are placeholders by tier until enough answers hold a level to fit it.
41. **Kind of job and labour relations (`x: job_kind`, `x: labour_relations`, 9.35.0), asked of every employer.**
    - **Hourly and temporary work cost nothing** (the owner, 2026-10-12: "I like this idea actually. We know if a job is
      hourly or not"). Since 9.35.1 the "Pay on its job ads" item of this site's measures says how many of its ads pay
      by the hour: cite it for `hourly_frontline` or `skilled_trades_or_clinical` when most do, and for
      `salaried_or_professional` when few do.
    - `job_kind` is what most of its advertised jobs are, from its ads' titles and pay lines, its own description or
      reviews: `salaried_or_professional`, `skilled_trades_or_clinical`, `hourly_frontline`,
      `temporary_or_agency_placements`, `commission_only_or_gig`, `pay_to_join`, or `not_shown@0`. Only the last two
      cost points: an hourly or temporary job is not a worse employer for it. `commission_only_or_gig` needs
      `hiring=some_red_flags` beside it, `pay_to_join` needs `hiring=mlm_or_pay_to_work` (`add` refuses otherwise).
      A sales role with a base wage plus commission is not commission-only.
    - `labour_relations`: `recognised_union_or_works_council` (give the `unionised` tag too),
      `recent_strike_or_dispute` (a strike, lockout or impasse in the last 5 years: neutral, a dispute is not a fault;
      settled counts: Charter's IBEW Local 3 strike ended in a May 2022 settlement and keeps the level while that date is
      within 5 years — four reviewers blocked on the word "recent", 2026-10-28, but the level is the definition's window,
      not a claim the answer makes),
      `unlawful_anti_union_finding` (a labour board, tribunal or court found it broke the law against staff who
      organised; a charge or complaint not yet decided is not a finding), or `none_shown@0`. A finding outranks a
      recognised union when both stand.
    - **Staff discrimination, harassment and retaliation matters move `treat`** (they were in 40% of summaries and moved
      it in 10%): a settled or upheld matter brought by staff is `treat=mixed` at least; a class action, an agency
      finding (EEOC, a tribunal) or 3 or more such matters is `treat=harassment_or_discrimination`. One unresolved
      claim leaves it as the reviews say. The legal answers still count the matter in Org Health.
42. **Philanthropy & Giving counts giving (9.35.0).** Money given to others: grants, donations, a share of profit, a
    foundation owner. Never the nonprofit status (737 of 904 holders had Gold for it; the code now records it as
    `nonprofit_status` from `own=nonprofit_or_charity`, worth what that Gold was), nor its own programme spending,
    money it raises, or marketing sponsorship. A grant-making foundation counts by grants paid. A nonprofit's top charity
    rating (Charity Navigator 4 stars, Candid Gold or Platinum, BBB Wise Giving) is `gov=certified`.
43. **Merged, not removed (9.35.0).** Accessibility is part of **Inclusion & Accessibility** (`inclusive_workforce`): either
    route earns a level, and Silver by both routes is Gold. `accessibility=` is no longer given. Seven tags joined a tag
    of their kind: women-, veteran- and Indigenous-owned are `minority_owned`; a four-day week is `flexible_hours`; a
    public benefit corporation, 1% for the Planet and Fair Trade are `b_corp` (`add` records an old name as the new).
44. **The good end of Org Health and Quality of Life (9.35.0).** No hand answer of 2,757 had used a top level, and the
    hand layer paid nothing for one. They earn points now, and their standards name what care, education and public
    employers are rated by. Go down them for every employer with a clean answer on that question:
    `prod=exceptional_reputation` (CMS 5 stars, a Leapfrog A, an inspector's Outstanding, a top national ranking),
    `gov=certified` (a charity rating or seal, accreditation by its field's standards body, B Corp, ISO 37001),
    `enf=exemplary_compliance` (a regulator's top inspection grade, a survey with no deficiencies),
    `workers=exemplary_practices` (Magnet, Pathway to Excellence, Investors in People Gold, Living Wage accreditation,
    VPP Star), `lay=exceptional_retention` (turnover under 10%, or 15% in care, retail or hospitality),
    `breach=strong_protection` (HITRUST, SOC 2, ISO 27001), `press=positive`, `lead=exceptional`,
    `career=strong` or above, `safety=strong_safety`. Each needs an outside source and cites its item; one rating may
    set a top level here and a Quality of Outcomes medal, since they are different scores.
45. **What the summary tells, a level should hold (9.36.0).** `add` warns when the summaries speak of something and its
    question sits at its default: remote, hybrid or flexible work (`free=high` when it is a stated policy or praised in
    3 or more reviews), named training or tuition support (`career=strong` or above), a private equity owner
    (`owners=private_equity_rollup`, never `stable`), a leader forced out or a no-confidence vote (`lead=some_concerns`
    or `serious_concerns`), staff discrimination or harassment matters (`treat`, 10.41). A warning is a prompt to look,
    not an order: leave the level when its threshold is not met, and the summary still tells the fact.
47. **Depth of need (`x: depth_of_need`, 9.39.0), asked of every employer.** The need its MAIN work meets, never how well it
    meets it: `life_or_extreme_need`, `serious_need`, `everyday_need`, `commercial_or_other`. Cite the item that says what
    its main work is. A general hospital is `serious_need`; a cancer centre, a transplant programme, a children's hospital
    for the gravely ill or an emergency-relief agency is `life_or_extreme_need`; a university is `everyday_need` though its
    medical school does research (the main line decides). Readers of 895 worker-scored employers put the first above its
    score and ordinary institutions below theirs; its points are fitted in the workers' layer.
46. **FDA recall records (9.36.0).** The public records may hold an "FDA recall records (openFDA)" line for a maker of
    medicines, devices or food: recalls it filed in the last 5 years by class. A Class I recall (a reasonable chance of
    serious harm or death) is `prod=serious_problems` and `harm=serious` when the item ties harm to people to it,
    `harm=isolated` otherwise; Class II alone is `prod=some_problems`; a voluntary Class II or III recall before anyone
    was hurt may count for Safety's `reduces_harm` only with no other safety matter. The count is of recall records (one
    recall can list several products), so say "recall records", never "N recalls".

51. **Leapfrog's ratings page is not always a safety grade.** "This hospital scored 120.00 out of 120.00 possible points" on
    ratings.leapfroggroup.org is one section of its Hospital Survey, not the A-F Hospital Safety Grade: it sets no
    quality_outcomes or Essential Needs level and a summary says "full marks on a section of Leapfrog's hospital survey"
    (Broward Health North, HonorHealth Scottsdale Shea; 2026-10-17, R2). The grade itself is on hospitalsafetygrade.org or in
    news of the grades.
52. **New capacity already open is no longer Future Impact.** A hospital, wing or ED expansion that opened or was completed
    before the answer (Temple's Jeanes ED, 2024; Children's Healthcare of Atlanta's Arthur M. Blank Hospital, 2024;
    TriHealth's Bethesda North expansion, 2025) earns no `future_impact`: it is capacity the Essential Needs and Reach counts
    now carry (2026-10-17, R2).
53. **Niche's reviews are students', not staff's.** A college's Niche page (Iowa State's 3.9 from 4,131) holds students' and
    parents' reviews of the school, so it never sets `review_rating`, `nsrc` or sentiment; the staff numbers come from the
    largest employee review page (Glassdoor's 4.3 from 2,347). A summary may state the Niche figure as the students' view
    (2026-10-18, R2).
54. **Buying clean power for its own use isn't Climate Solutions Delivered.** A university's solar power purchase agreement
    (Texas A&M's 50 MW at peak) or an off-site solar project that offsets its own electricity (University of Denver's
    3.28 MW) is its own footprint: it can feed the environment level through a measured cut, never `climate_solutions`,
    which counts what its products, projects or services deliver to others (2026-10-18, R2).
55. **Gravity names the legal matter, not the worst event.** `allegation_gravity`, `legal_status` and `matter_tie` describe
    the same matter as `legal_severity`. An employer's own self-report to an inspectorate (Jönköpings kommun's report to
    IVO over a disabled child's treatment), an abuse allegation with no suit or charge against the employer (Williston
    Basin's Wilkinson Elementary), or a death in its own bus where the suits named only the maker and a bus company
    (Abilene Christian, 2011) sets harm to the people served, not the legal answers, which stay on the actual legal matter.
    When that matter is dismissed or cleared (a time-barred death suit at Cookeville, a cleared OIG audit at WGU, a
    dismissed FLSA suit at SYNERGY HomeCare), the legal answers move to the next live matter, by the INTEGRIS line
    (2026-10-18, R2).
56. **A strike or strike vote over pay is no worker-protection finding.** A nurses' strike authorisation over alleged unfair
    labour practices (University of Michigan, 2026) or a subsidiary's pay strike (Vivantes, 2026) sets `labour_relations`;
    worker protection is `minor` at most until a board or court finds a violation (2026-10-18, R2).
57. **One case's pattern-of-misconduct verdict isn't a system-wide finding.** A jury's finding, in one malicious-prosecution
    suit, that a police department kept a custom or pattern of misconduct ($750,000, Suffolk County, 2023) is graded as that
    case's verdict, not as a court's findings of systemic wrongdoing (Jensen v. Thornell's prison-care findings with a
    receiver). With a settled civil suit over a police killing ($2.1M) beside it, the legal answers are `serious`, `grave`,
    `settled`, on the death (2026-10-18, R2).
58. **A death claim ended by immunity, with an apology, is still dismissed.** When an appeals court upholds an international
    body's immunity against a class action over deaths it is linked to (the Haiti cholera suit, Second Circuit, 2016), the
    suit is `cleared_or_dismissed` (the INTEGRIS line) even though the body later apologised and accepted moral
    responsibility: an apology is not a finding or a settlement. The legal answers move to the next live matter (none, for the
    United Nations: sexual-abuse allegations with no suit stay in harm), and the deaths stay in its harm answer and summary,
    with the dismissal stated (2026-10-18, R2).
59. **A state agency under a federal court's foster-care order is graded on that case.** When a court found the state's
    foster-care system failing children, put it under court-appointed monitors, ordered daily fines, and the monitors'
    filings still report unsafe homes and a child's death, that case is the agency's gravest matter: legal `severe`,
    `grave`, `ruled_against_or_penalised`, matter_tie `finding_of_fault`, harm `systemic` (the Jensen v. Thornell line). It
    outranks a larger settlement over program administration ($15.3M SNAP quality-control False Claims Act settlement),
    and two news reports of the same case may be cited for severity and gravity (Texas Health and Human Services
    Commission, 2026-10-18, R2).
60. **A campus graded by itself takes no city-filtered review page.** When an employer is one campus of a university
    (Indiana University Bloomington) and the only review pages in the evidence are the university's Glassdoor and Indeed
    pages filtered to the campus's city, those are filtered pages and set no rating, sentiment or category levels; the
    university's whole-system page isn't the campus's own either (10.32). The QoL summary is written from staff facts
    (headcounts, layoffs, records) and says no campus-only review page was found (2026-10-18, R2).
61. **A college's Customers Empowered isn't only its head count, and one Scorecard measure counts once.** By the
    thresholds, government outcome data for 1,000+ learners (College Scorecard's graduation rate or graduates' median
    earnings) is Platinum; accreditation, *published* outcome rates (its own graduation or placement rate) or 10,000+
    learners a year is Gold; Silver needs only that teaching is a main service. So a 14,290-student university is Gold on
    its count (Toledo), a 13,661-student one is Platinum on Scorecard earnings (Trine), and a school district publishing
    its graduation rate is Gold (St. Cloud 742). When the same Scorecard figure would ground both Customers Empowered and
    Quality of Outcomes, it counts in one of them only ("a rating that is the only ground for a level there is not
    counted again here"): put CE on the count or on a different Scorecard measure (earnings), and Quality on the
    graduation rate (UT Austin, Chicago, Oregon) (2026-10-18, R2; R2 had wrongly read CE as a count alone, and corrected
    six answers).
62. **Quality takes a middle outside rating at Bronze.** CMS 3 stars, or an AHRQ/CMS system average of 3.2 or 3.5, is
    Quality of Outcomes Bronze ("an outside body rates it at the middle of its scale"); it is not Impact Measurement
    (Community Health Network's CMS average had been filed as Impact Measurement Gold) and it is not nothing (IU Health,
    restored). A graduation rate 20+ points above the median is Platinum by itself, 10+ points Gold (Michigan State,
    82% v 59%) (2026-10-18, R2).

## 11. Size and hiding (9.13.0, the owner's goal of 2026-10-09)

- **An employer of 100 or more staff isn't hidden for its record.** Settle its legal, enforcement, press, worker-protection
  and safety answers as before (they lower its scores, read for its size); they don't hide it. What still hides it: a
  harmful business, a fossil-fuel business, a scam or pay to work. So in a review of a large employer, the hide question is
  only `harmful_business` and `environment: severe` (and a cited scam or pay to work): check those first and in full.
- **A tie that is only crypto** (a payments firm or bank offering crypto trading, Nubank, PayPal, Stripe) doesn't hide a
  100+ employer: the cited item must be about crypto alone. Since 9.14.0 no `ties` answer hides a 100+ employer, military,
  defence, police and gambling ties included (Jabil's Defense Innovation Unit award); what hides one is such work as its
  main business, `harmful_business: core` or a hiding organisation type (`live_site.py`: SIZED_RULES and the `ties`
  exemption). Genius Sports, whose main business is betting data, still hides.
- **The vibe grades are a yardstick, not evidence.** They were graded without evidence (experiments/vibe_grades_*.py) and
  revised only where an employer's stored evidence showed a fact the grade hadn't weighed (`REVISIONS`, each with the fact).
  Never settle an answer by what a vibe grade says; settle it by its source, as everywhere in this guide.

## Open questions for the owner

- **A platform sued nationwide for harming children** (2026-10-10, 15a740): `harmful_business: core` includes a core
  business that "harms children", and it hides. TikTok faces multi-state attorneys general suits alleging its app harms
  children's mental health, with children hurt or killed in viral challenges, a wrongful-death suit by four families, and
  settlements (Alabama, $100M+; three teen suits). Hand-graded as harm to the people served `systemic` and legal `serious`,
  `grave`, with harmful business left `none`: these are allegations, not a finding that its core business harms children.
  Say if pending nationwide child-harm suits against a social platform should make it a harmful business (it would hide).

- **A government agreement ending gender treatments for minors** (2026-10-10, 15a740): Cleveland Clinic's 2026 agreement
  with the Justice Department and Ohio's attorney general ends puberty blockers and cross-sex hormones for minors, with a
  \$308,000 penalty and \$2 million for detransition care. Graded by the penalty alone, as a civil government resolution
  (`moderate`, enforcement `significant`). It isn't harm to the people served: no item reports a patient hurt, and the
  government's description of the care isn't a finding. The summaries state it in neutral words. Say if such agreements
  should count as harm (another hospital has one, per the Advocate's report in Cleveland Clinic's evidence).

- **Deaths at work the work didn't cause** (2026-10-07): *decided under the owner's standing go-ahead (9.2.0)*: an
  inspection whose narrative says natural causes no longer counts as a death at work; COVID-19 deaths still do. Say if
  COVID-19 deaths shouldn't count either (Huntington Ingalls' and O'Reilly Auto Parts' 2020 inspections; both employers
  hide on other answers anyway). Novolex is the first to hide on one: Washington DOSH's 2021 investigation of two Novolex
  Shields employees' COVID-19 deaths at its Yakima plant, opened to find whether the work caused them, set its safety
  `serious_concerns` and worker protection `serious` by review (2026-10-08; its state-plan record names a subsidiary, so code
  doesn't read it).

- **Former staff's crimes against children outside its programme** (2026-10-07): LifeWise Academy (released-time
  religious classes for public school pupils) had three former teachers or volunteers charged with, or pleading guilty
  to, child sex crimes in 2026 (WOSU, NBC4: "unrelated" cases; two had left it before their arrests), and fired a
  director over a past alleged sexting scandal. No item ties the victims to its programme, so the review left its
  safety at `none_found` and its legal answer on its own record (only the accused). Should an organisation serving
  children carry such matters (a safeguarding concern), and at what level?

- **Fines for refusing to censor** (2026-10-07): Russia fined the Wikimedia Foundation 15.9 million roubles (2022 onward)
  for not deleting Wikipedia content its courts deemed prohibited (about \$170,000-\$200,000). Under the rules as written
  they are a legal matter and enforcement (legal `moderate`, Seriousness `technical`, enforcement `significant`), and the
  review left them so. Should a penalty for refusing a government's censorship count against an employer at all?

- **DuPont's split** (2026-10-06): the review gave the 2014 La Porte deaths and the 2023 plea to Corteva (its EIDP was
  the company indicted, and the insecticide business went with it), not to today's DuPont de Nemours, which kept the
  name. That takes DuPont off the grave list (it was hidden on the live site). Keep it so, or count the pre-2019
  E. I. du Pont's matters against every company carrying the DuPont name?

- **A demerged business's matters from before the split** (2026-10-06): Sulzer AG held a majority of Sulzer Medica, a
  separately listed company, when its unit's faulty hip and knee implants were sold (2000); it spun Sulzer Medica off in
  2001, before the \$1 billion settlement (2002). The review left the implant litigation out of today's Sulzer, as only
  Sulzer Medica was accused. Should a parent carry a majority-owned listed subsidiary's matters from while it held it?
  Hitachi is the same case (2026-10-07): Hitachi Metals' 2014 plea (listed, majority-owned, sold in 2023) was left out,
  and so was its 51% joint venture Hitachi-LG Data Storage's 2011 plea; neither changes whether Hitachi hides.

- **A subsidiary's matter from before the parent bought it** (2026-10-06): Violation Tracker files TRW's $48.5M 2001
  benefit-plan settlement under Northrop Grumman (bought TRW in 2002) and Covidien's $2.5M 2014 wage settlement under
  Medtronic (bought it in 2015), and the worker-protection rule makes both `serious`. Count a business's past matters
  against its later parent, or only matters from while it owned the business?
  KnitWell Group is the same case (2026-10-07): Wikipedia calls it formerly Ascena Retail Group, whose 2020 bankruptcy
  closed all Catherines and many Justice stores before Sycamore bought the brands and formed KnitWell in 2023; the review
  left its layoffs at `none_found`.
  So is AbbVie (2026-10-10, 1d914e): Allergan pleaded guilty in 2010 over off-label Botox promotion ($375M criminal,
  $600M in all), ten years before AbbVie bought it. The hand answer left the plea out, which would have made legal
  `severe`, and rests on the Biocell implant suits pending against Allergan under AbbVie (the FDA's 2019 recall request
  tied the implants to deaths: `serious`, `grave`), beside its own TriCor False Claims Act settlement and the opioid
  settlement it paid as owner.
  So is Broadcom (2026-10-10, 31be2f): Computer Associates took a 2004 deferred prosecution agreement over accounting
  fraud (\$225M restitution), fourteen years before Broadcom bought it as CA Technologies; that would make legal `severe`
  and hide Broadcom. Also left out: Broadcom Corporation's 2008 SEC backdating penalty (\$12M; the chipmaker Avago
  bought in 2016 and took the name of) and VMware's \$75.5M False Claims Act settlement (2015) and \$8M SEC settlement
  (2022), both before the 2023 takeover. The hand answer rests on Broadcom's own record: South Korea's 19.1bn won fine for
  coercing Samsung, upheld on appeal in 2026 (`serious`, `deliberate_wrongdoing`). The summary names the earlier
  matters as the acquired companies'. Symantec's \$55.1M False Claims Act judgment went to Gen Digital, which kept the
  Symantec company, so it isn't Broadcom's either way.
  So is Constellation Energy (2026-10-10, 0ceac3), where the employer is the buyer's unit wearing the bought company's
  name: Exelon bought Constellation Energy Group in March 2012, and Exelon Generation, renamed Constellation Energy
  Generation, was spun off in 2022 as today's Constellation. Left out: Constellation Energy Group's \$245M FERC
  manipulation settlement (signed days before the merger closed) and its 2008 \$54M fly-ash settlement. Kept: what
  Exelon Generation did under its own name, which is the employer's own legal entity: the Braidwood tritium leaks (Illinois
  violation notice 2005, its environment answer) and FERC's 2013 order, where Exelon admitted the violations. The hand
  answer rests on its own record: the 2025 NRC confirmatory order at Quad Cities (`significant`) and a pending 2023
  class action over its retail arm's service charge (`serious`, `harm_to_people`).
  Jacobs is a further variant (2026-10-11, 0ceac3): Sinclair Knight Merz paid bribes in the Philippines and Vietnam
  before Jacobs bought it in 2013, but the plea came in 2020 and the A\$3.375M sentence in 2024, both while Jacobs owned the unit and
  had renamed it Jacobs Group (Australia). Unlike AbbVie's and Broadcom's pleas, which were entered before the purchase, this
  conviction was entered under the employer's ownership and name. The hand answer counts it (`severe`, `criminal_conviction`,
  so it hides), beside its own Kingston coal-ash worker settlement and the pending Qatar forced-labour suit; *flagged*.

- **How deep is "deep investment" (Career Growth Platinum)?** Settled by the owner, 2026-10-07: $10,000 a year or more,
  capped or not (above, and scorecard.MEDAL_THRESHOLDS).


- **A listing in the UN human rights office's database of businesses in Israeli settlements (Heidelberg Materials,
  2026-10-10, 15a740):** harmful ties, a controversy, or neither? OpenSanctions links Heidelberg Materials, by inference, to
  the OHCHR list of companies tied to settlements in the West Bank. Set as a `minor` public controversy for now (a UN
  listing, not a ruling or press coverage); its business (cement, aggregates) stays ordinary.

- **Private prisons, immigration detention and offender tagging (Serco, 2026-10-05):** harmful industry or ordinary? Set
  ordinary for now (the list in section 5.4 doesn't name them); harm to the people held is graded on its own record.

- **A betting supplier and the harmful-industry line.** Genius Sports creates in-game betting odds and betting
  experiences for sportsbooks and runs a prediction market; weapon parts count as weapons (5.4), so its odds might
  count as gambling. Left ordinary with harm `minor`, as both models answered (2026-10-05).

- **False Claims Act settlements and `product_service_health`.** Lockheed Martin's sheet counts its $70M False Claims Act
  settlement as `serious_problems` (deceiving its main customer, the US government; fixed 2026-10-04 at the owner's
  request); Northrop Grumman's sheet is `normal` beside $325M, $111M and $80M ones. Either Northrop's sheet follows
  Lockheed's, or the rule is "only where the government is the main customer" and both need that check. Until then the
  Violation Tracker rule leaves these rows out.
- **Class actions graded `moderate` before 2026-10-03.** Published answers that graded a class or collective action
  `moderate` now disagree with section 3. `reapply` raises the 48 that cite one (section 9, 2026-10-04), and every one
  of those employers would then be hidden on the live site: Publix, Petco, LG Electronics, Thermo Fisher, Highmark
  Health, Leidos, Randstad... (experiments/2026-10-04_class_actions_in_evidence). Answers that left their class action
  uncited still need a re-ask.
- **A reviewer `--set`** (built 2026-10-05, `fix --set`, for the 1,000-employer run's review): it gives the level the
  reviewer settled from the evidence instead of a wrong fallback or a whole re-ask. Every use is named in its release
  note; say if reviewers should only drop, unset and re-ask, and those answers can be reopened.
- **Carmakers' core-business harm** (2026-10-05): Stellantis and Toyota were released with `harm: significant` for
  combustion vehicles (section 5.3), extending the gas-turbine call (GE Vernova) and selling road fuel (Circle K). Say if
  a carmaker's products should count as its harm; the two answers can be reopened. Nissan's hand answer (2026-10-10,
  27f644) makes the same call.
- **An employer's own child-labour finding with no one hurt** (section 3, 2026-10-10): Ridley's Family Markets is
  `grave` for the Labor Department's finding that minors ran a baler and compactor at four stores. At 100+ staff it
  lowers scores; under 100 staff `grave` hides the employer. Say if hazardous-machinery violations with no injury
  should instead be `harm_to_people`.
- **Size of the precautionary-recall credit** (section 4.2): it shows only for employers above the 50-point floor.
- **UK companies' finances and headcounts**: Companies House's API needs a key the owner registers for. Until then
  only charities (the Charity Commission) and SEC filers get them from filings.
- **A nonprofit hospital citing only its own site for its mission** (2026-10-04). Since 8.25.0 press releases count as
  its own words too, which at reapply also sends four care providers' missions back to ordinary: Prime Healthcare (90
  -> 40), Community Medical Services (96 -> 50), Health Connect America (85 -> 40), Kisco Senior Living (89 -> 50). Section 5.6 sends a mission cited
  only to the employer's own site back to ordinary, unless the answer cites a register (5.7). The own-site test missed
  hyphenated and longer domains (ohm-advisors.com, trinity-health.org, accelleron-industries.com); widening it corrects
  five inflated businesses on the live site (Accelleron, DEME, Fielmann, OHM Advisors, eBay) but also demotes Trinity
  Health, a Catholic nonprofit health system whose answer cites only trinity-health.org (no IRS record matched by name
  either). Held until the owner decides: widen the test as it is, or believe a nonprofit hospital or care provider about
  its mission from its own .org site too (python/experiments/2026-10-04_own_site_hyphens.ipynb).
  **The owner's decision (2026-10-07): believe them** ("whether to believe nonprofit hospitals and public bodies about their
  missions: yes I do"). A plain ".org own site" test is too loose to carry it: CVS Health is cvshealth.org, and job boards
  on .org domains (careers.apha.org, nyjobzone.org) count as own pages. It lands with scorecard v11 (the Impact redesign),
  whose evidence rules mark an item on the employer's own domain apart from job boards and take nonprofit status from a
  register or an outside source's description.

### 10.48 Type facts (9.42.0)

Some types are asked questions of fact that sort employers inside the type (`python3 python/hand_score.py kinds TYPE`; `python/type_facts.py`). Answer what the evidence shows the employer does and for whom, by the item that shows it; never how well it does it, and never from its size or name. A public agency: its mandate (one protective mission, a broad named function, a general-purpose government), what it mainly delivers (care or protection of individuals, regulation or stewardship, infrastructure, internal support) and the scope of its authority. A human-services nonprofit: what its core service gives each person (a lasting change of circumstances, ongoing care, short programmes) and whether it also changes the wider system (a named litigation or policy result, housing or enterprises it built). A business: what its main products are used for and who its main customers are. When two levels fit, take the one its MAIN work fits. With no item, give the last level at `@0`: it earns and costs nothing. The points sort employers inside a type and are centred on it; they were fitted to blind readings on one half of the graded employers and kept only where the other half agreed.

### 10.49 Salvation Army bodies, and membership or weekly counts as `helped:` (2026-10-16, a worker's question)

- **Salvation Army.** In the US the Salvation Army is incorporated once per territory ("The Salvation Army, a Georgia
  Corporation" is the Southern Territory's own legal body, with its own board): grade it as
  `affiliate_with_own_board`, on its own record, with the international movement's findings stated as the movement's. A
  division, area command or corps inside a territory has no legal identity of its own: `branch_or_unit`, `drop` it and
  name the territory. The same test holds for any federated charity: its own board or registration makes it an affiliate.
- **`helped:` from members or a weekly count.** A membership count (a YMCA's members, a credit union's) counts as people
  reached a year when the item says they are members of its people-serving programmes; a gym or club membership is the
  service itself, so it counts too. A weekly or daily count (meals a week, visits a day) is never multiplied up: record a
  yearly figure only when an item states one, else the weekly count as the floor (`helped: 1200` for "1,200 people a
  week"), never double-counted with a yearly figure for the same work.

### 10.50 Fundraising for causes in Philanthropy, and fundraising or giving platforms (9.71.0, the owner, 2026-10-17)

The owner: "Donorbox was rated low impact despite being used to help non profits collect 4b in donations", then "adjust
the medal so that fundraising or helping others fundraise also counts", and "a unique question for fundraising platform:
who does it fundraise for?".

- **What counts.** Philanthropy & Giving (now "Philanthropy, Giving & Fundraising for Causes") counts, besides the money an
  employer gives, the money it raises or helps others raise for causes it does not run: donations processed for charities
  and nonprofits, grants paid out from donors' money (donor-advised funds, a giving platform, a federated campaign),
  crowdfunding for public-benefit causes or for people in need (medical bills, disasters), and checkout, round-up or
  employee campaigns it runs for named charities (a retailer's register campaign for a children's hospital network).
- **At a tenth.** Money raised or routed counts at a tenth of its yearly amount against the giving lines, added to its
  own giving. The medal's routed lines already apply the tenth, so the money raised a year itself is compared with them:
  Silver $10M a year, Gold $50M (its own figure is enough), Platinum $100M (outside source or filings), Titanium $1B (the
  same). A platform's own figure stops at Gold. A
  platform that moves $4B did not give $4B: its fees are a few per cent of what it moves, and an employer giving its own
  $10M a year stays level with one routing $100M. A tenth credits a platform with two to three times its fee take (published
  platform fees run 0-5%) for the giving it makes easier (python/experiments/2026-10-17_fundraising_for_causes.ipynb).
- **Yearly.** A total over years is the total divided by the years when the span is stated ("since 2014"), else a
  tenth of it, as `helped:` converts totals; the period must reach into the last 3 years. Other currencies at a rough
  dollar rate.
- **Never.** Money a charity raises for its own programmes (its programmes earn their own medals), its own fees and
  revenue, ordinary payments for goods or services, crowdfunding for products, businesses, creative projects or
  investment, loans for a return, political campaigns or candidates, sponsorship, a pledge, or an amount no item states.
  Software whose customers raise money by other means (a CRM) counts only the money that passes through its own payment
  service or platform, by an item that says so.
- **Software and services around giving (settled on the first 20 platforms, 2026-10-17).** Grants a foundation or company
  pays from its own money through software it licenses (grants management, CSR or matching-gift tools) are that funder's
  giving, never the vendor's: the vendor raised nothing. Matching gifts a tool "identified" or "unlocked" are not money it
  raised. Payment figures that mix donations with ordinary payments (franchise fees, event tickets as purchases) count
  only by a stated donation share.
- **Fraud by those it funds counts against a fundraising or giving platform** (the owner's decision, 2026-10-17: "For
  fundraising platform, I think fraud of the companies it funds should count against it"; it replaces this guide's first
  precedent of the same day, which put such cases on `notme:`). A platform typed `fundraising_or_giving_platform` answers
  `x: funded_fraud=LEVEL@ITEM` (9.72.0): `none_found@0`; `isolated_cases` (one or two cases, each cited: one fraudulent
  campaign among very many stays here); `repeated_cases` (several separate cases, each named by a charge, conviction,
  finding or outside report); `systemic_pattern` (its own fraud statistics showing a recurring share, outside reporting of
  fraud on it as a pattern, or a regulator's or attorney general's action over fraud by those it funds). It reads the
  pattern, never the platform's size. Impact points, priors until graded platforms can fit them: -0.5, -1.5, -4.0 (the
  product tiers' contested and harmful points). No double counting: an action against the platform itself (its fees, its
  own conduct) is its own legal matter, recorded under `legal`/`enf`, and is not counted again here; the funded parties'
  cases stay out of its legal answer. Those cases are this employer's evidence, so they are cited, not put on `notme:`.
  Other types keep the old rule: users' crimes on a marketplace name it only as a venue.
- **Once.** The same dollars count once: a foundation's grants from its own endowment are its giving; grants from
  donors' accounts it holds are money routed, at a tenth. When an item does not split them, count them as routed.
- **Not Reach.** Philanthropy is not a people-serving medal: money routed sets no Reach and no `helped:` count.
- **The type.** `fundraising_or_giving_platform`: online donation, fundraising or payment tools for charities and
  nonprofits, donor-advised fund sponsors and giving platforms, workplace giving, crowdfunding for public benefit or
  people in need. Not a charity raising money for its own work, nor a foundation giving its own endowment, nor a
  community foundation or United Way (they keep their types and may hold the medal). Its type points (4.1, a prior: the
  mean of software's and health technology and services') sit between an ordinary software firm and a mission-sector
  service; the money it moves is the medal's.
- **Its own question: whom it raises money for** (`purpose_fundraising_or_giving_platform`, what most of the money goes
  to, by an item): `basic_needs_or_health_charities` (Vital), `charities_and_nonprofits`, `public_good_projects`,
  `schools_or_public_institutions` (Beneficial), `not_shown@0`, `personal_causes`, `mixed_or_general` (Ordinary),
  `mainly_commercial` (Contested: reward or equity crowdfunding, or commission fundraising keeping a large share). It
  is what the money is for, never how much: a platform moving much money to commercial projects does not read like one
  moving it to charities. Placeholder tier points until fitted.

### 10.52 What `add` refuses and warns at intake (9.73.1, the reviewers' findings of 2026-10-17)

Three reviewers released none of their first 80 held worker answers unchanged (agent/questions/2026-10-17-review-R1.md
to -R3.md). The mechanical mistakes now stop at `add` (hand_score.intake_checks; python/tests/test_hand_intake.py):

- **Refused:** `sent=` against the rating's band (4.2+ very_positive, 3.6-4.1 positive, 3.0-3.5 mixed, 2.4-2.9 negative,
  under 2.4 very_negative; 3.5 is mixed), or missing beside `rate=`; review numbers, levels or themes cited to a single
  review or to a page filtered by a word, a job title, a city or a state (a country page is kept: section 1); a QoL
  sentence resting only on such pages; summary sentences that narrate the scoring ("earns the Bronze medal", "is set at
  Gold", "the count rule records", "helped:"); an Impact summary opening with "It".
- **Warned** (a parse can be wrong): a legal level under its cited item's amount ($1M serious, $100,000 moderate) or a
  class or collective action (ERISA, FLSA, wage) below `serious`; enforcement `minor` beside $100,000 or more, or
  `significant` under it; a harm level resting on a money matter (fraud, billing, theft, wages, discrimination) or a
  data breach or privacy case with nothing bodily in it; Quality of Outcomes, Essential Needs Gold or above, or an
  exceptional product reputation cited to its own page or a press wire (10.21); a care or education type with no
  people-serving medal.
- **A Leapfrog survey score is not a safety grade.** "120 of 120" on one Leapfrog survey measure is a survey result,
  not the Hospital Safety Grade (A to F); only the grade, from Leapfrog's own page, sets a quality level (Broward Health,
  Freeman Health System, Honorhealth, 2026-10-17).
- **A merger order is not enforcement:** an FTC or competition authority's divestiture consent order sets no `enf=` and
  no `prod=` level (BrightSpring, 2026-10-17; the merger-challenge line above).
- **Required searches:** before the legal answers, every worker runs `NAME settlement million`, `NAME lawsuit`,
  `NAME scandal OR investigation` and `NAME fined` (Johns Hopkins Medicine's $190M settlement was one search away).

### 10.53 Cases settled in reviewer R1's read of held answers (2026-10-17/18)

- **A franchisee's key isn't graded on the brand's network pages.** Amada Senior Care NorthShore (North Shore Senior
  Care LLC, a franchisee): the brand-wide Indeed page (4.0 from 1,505) and the franchisor's Great Place to Work
  certification are the network's; state them as the brand's, set no review numbers or tag from them (the reverse of
  10.24's franchisee-page line; the Elements Massage line covers a brand key whose ads are its franchisees').
- **A worker killed at work by someone it serves, with the family's suit dismissed.** Dallas ISD: a teaching assistant
  died after a student's attack (2021); the suit against the district was dismissed (2024, appeal 2025), so it sets no
  legal level, but the death is a worker's death by violence at work: worker protection `serious`, safety
  `serious_concerns` (the Five Below line).
- **A complaints commission's prosecution of an individual clinician is the clinician's matter.** NSW Health: the
  Health Care Complaints Commission's tribunal cases against two nurses (one touching a 16-year-old patient, one
  falsifying observations of a patient found dead) are not the employer's legal answer (only the accused), and set
  harm only when the item names the employer's facility (these name "a hospital in Sydney"); its own junior doctors'
  \$229.8M underpayment class settlement is the named matter.
- **A regulator's order the regulator later dismissed sets no level.** Navy Federal Credit Union: the CFPB's 2024
  overdraft order (\$80M refunds, \$15M penalty), dismissed by the bureau in July 2025, is stated with its outcome;
  the standing 2016 \$28.5M CFPB order is the named matter (the set-aside line).
- **A staff member's criminal charge is never the legal answer's grave matter.** Granite School District: teachers
  charged with child sexual abuse (2022, 2026) set harm `serious` (Fort Bend line); the legal answers name the families'
  pending wrongful-death suit against the district itself (Douglas County line).
- **Big hospital systems and state governments need one search for their best-known grave matter.** Worker answers
  missed Johns Hopkins Hospital's \$190M 2014 settlement with 8,000+ patients a gynecologist secretly recorded
  (grave, settled, harm systemic) and the State of South Carolina's \$6M settlement after the 2018 Lee Correctional riot
  that killed seven inmates; one query found each.
- **A university's 990 grants line is not Philanthropy.** University of Chicago: a grants database's "contributed
  \$789M in grants" from the 990 is mostly its own student aid and research subawards, programme spending (rule 42,
  the KinderCare scholarship line): no Philanthropy medal unless an item names gifts to outside charities.
- **A university's enrolment of 10,000+ students is Customers Empowered Gold** (University of Miami, 19,000+), and a
  College Scorecard graduation rate in its evidence makes it Platinum (University of Chicago, 95% for 7,540
  undergraduates); a graduation rate used for Customers Empowered earns no Quality of Outcomes medal too (Orange
  County Public Schools, 10.35).
- **A national federation whose affiliates run the clinics doesn't deliver their care.** Planned Parenthood Federation
  of America (its ads are its national office's): the 2.09M patients are the 49 independent affiliates'; Essential
  Needs Bronze by guide line 4 (paying or supporting isn't delivering). *Flagged for the owner*: `helped:` still counts
  the network's patients.
- **Own-page rankings lower product reputation too.** A U.S. News, Focus or Newsweek ranking cited only to the
  employer's own news page sets no `prod=strong_reputation` or `exceptional_reputation` (UZ Leuven, UCLA Health,
  Charité, OHSU, UNC), as 10.21 already keeps it from Gold+ medals.
- **A county department isn't sized by the county's band.** San Bernardino County Preschool Services: Glassdoor's
  10,000+ band is the county's; its own figure (a ~500-worker bargaining unit) sets it medium.
- **A regulator's citation over a worker's death is the legal matter it names** (deaths first, rule 55): USPS's OSHA
  heat-death citation, UCLA's 2008 lab-fire fine, Dartmouth's 1997 mercury citation (`serious`, not `severe`: a civil
  citation or settlement is never `severe`).
- **Big systems, one search each (2026-10-18):** Texas HHSC's foster-care class action (injunction; 2024 contempt fines,
  vacated on appeal) and Atrium Health's 2018 DOJ antitrust settlement and 2017 \$6.5M FCA settlement were missing
  from worker answers; BJC, RATP and Rochester searches found nothing new.
- **Research Gold has a grants route.** $1 million or more of competitive public research grants since 2016 (NIH, NSF,
  Horizon Europe and the rest) is Gold, as is R&D of $100 million a year: Avera McKennan's $70M of NIH/NSF awards, Texas
  Tech HSC's $24.5M NIH grant and Charité's 28 ERC grant holders are Gold, not Silver (R1 lowered two by mistake and
  restored them, 2026-10-18).
- **A report's national figure isn't the employer's.** A GAO or inspector's report on one employer often quotes
  nationwide data for comparison: the GAO's "about 1,064 rapes or attempted rapes in 726 schools" (2017-18) in its
  report on the Department of War Education Activity is the national public-school figure (it runs 160 schools). State
  only what the report finds about the employer (2026-10-18).
- **One national test, one medal.** A school system's NAEP results ahead of every state carry Quality of Outcomes Gold;
  its Customers Empowered level then rests on its pupil count (10,000+ learners: Gold), not the same test (Department
  of War Education Activity, 2026-10-18).
- **A federal-sector EEOC class settlement is the employer's worker matter:** \$7.7M to class members sets worker
  protection `serious` and legal `serious`, `settled` (Department of War Education Activity, 2026-10-18).
- **An item missing from `hand_score.py view` may only be collapsed.** The compact view folds job-board pages
  (Indeed "Jobs" pages, Jooble) into the job-ad list and drops repeated titles, so a cited number seems absent; read
  it with `view KEY --items N --chars 4000` before calling a claim unsupported (R1 wrongly removed Lifeways' Glassdoor
  category ratings from [57] and restored them, 2026-10-18).
- **Trips, population and a whole town's pupils aren't people it served.** A transit system's 32.3 million trips, a
  municipality's population and the pupils of every school in the town (99 of Västerås's 248 units are independent)
  set no count; Reach goes by place (a city or county: Silver) (Halifax, Borås, Västerås, 2026-10-18).
- **A tribal nation's casinos** (primary NAICS 713210 in its SAM record, a casino resort it owns and operates) put
  gambling among its core businesses, the Terrible's line; whether that should hide a tribal government is the
  owner's call: Choctaw Nation of Oklahoma is fixed to `core` and left held (2026-10-18, *flagged for the owner*).

### 10.51 Reach without the cap (9.73.0, the owner, 2026-10-17)

The owner: "re: the reach cap. Remove the cap & base the reach medals awarded based on the evidence only. If it throws off
the scores, we can re-weight the reach medals based on what type of organization it is". Reach no longer counts at most
at the best people-serving medal (scorecard_v11.effective_levels, MedalScorecard.countedLevels); 9.52.0's exception for a
cited count is moot. Reach is given exactly as its own definition takes: the people a year its people-serving work
reaches, by a cited count or the place clause; Titanium always a count; never raised because a medal beside it is high,
and never capped down by a reviewer to the best people-serving medal. Kept, as rules of evidence in themselves: `add`
refusing an empty Reach beside a people-serving medal, the `helped:` count setting Reach's floor, its warnings for a count
with no people-serving medal and for a Reach above its count, a harmful business voiding every medal, and Impact
Measurement's own cap. On the staged copy: 1,292 of 7,554 hand answers and 34 of 501 stored model answers count a higher
Reach; hidden-half agreement 0.875 to 0.874 (every pool still passes). Typed Reach weights fitted per type on the shown
half (2026-10-18_reach_uncapped.ipynb) kept three types by +0.001 to +0.003 on the judging half, but their rows gave
higher Reach levels fewer points than lower ones, which the order guard forbids; none was adopted. The medal audit's Reach
inversions are gone (0 out-of-order pairs).

### 10.54 Environmental harm prevented beyond carbon (9.74.0, the owner, 2026-10-17)

The owner: "we should also add a question for carbon emissions avoided (or equivalant harm prevented in other environmental
areas)". Climate Solutions Delivered is now **Climate & Environmental Harm Prevented** (`climate_solutions`, points
unchanged). Besides power, CO2e avoided or removed, homes and vehicles, it counts harm prevented by what the employer
sells or runs for others, a year's figure against lines of about the same harm as each CO2e line
(python/experiments/2026-10-18_environmental_harm_equivalence.ipynb):

Since 9.90.0 (10.59) these are the verified lines of each metal's step 1; its own report sits one full level lower, step 2
is at 3x, Bronze 1 at a tenth of Silver's line and Diamond at ten times Titanium's.

| Level | CO2e avoided | Waste diverted or prevented | Plastic avoided | Air or toxic pollutants prevented | Water saved or reused | Land kept from conversion |
|---|---|---|---|---|---|---|
| Silver (its own report; 9.90.0: either) | 10,000 t | 10,000 t | 5,000 t | 100 t | 10 million m3 | 1,000 acres |
| Gold (outside or audited; 9.90.0: own report at Platinum's line) | 100,000 t | 100,000 t | 50,000 t | 1,000 t | 100 million m3 | 100,000 acres |
| Platinum (outside, main work) | 1 million t | 1 million t | 500,000 t | 10,000 t | 1 billion m3 | 1 million acres |
| Titanium (verified) | 10 million t | 10 million t | 5 million t | 100,000 t | 10 billion m3 | 10 million acres |

- Factors: waste about 1 t CO2e a tonne diverted (EPA WARM, a blend of materials), plastic about 2, pollutants by damage
  per tonne against the social cost of carbon (EPA benefit-per-ton), water by the energy of supply and treatment (about
  29 million m3 for 10,000 t; the line is lower to credit scarcity, my choice, *flagged for the owner*), land at Nature &
  Animals Protected's acreage lines.
- **One measure sets the level**, never two counts of one activity added (a recycler's tonnes and the CO2e derived from
  them). Recyclers, composters, reuse, resale and refurbishment businesses, water-efficiency and water-reuse firms,
  emission-control and hazardous-waste firms (destroyed or recycled, not dumped) are the usual holders.
- **Never:** ordinary waste collection to landfill; a utility's ordinary drinking-water supply; its own emissions, waste
  and water (Environmental Stewardship & Climate Action); waste or pollution removed from nature and land it protects
  itself (Nature & Animals Protected); offsets, plans or capacity not yet running.
- **A recycler is `climate_or_clean_energy`, scrap metal included** (the type list names recycling; purpose
  `electrification_efficiency_or_recycling`). `mining_or_metals`' recycling level is for a miner or smelter that also
  recycles. Two scrap-metal recyclers re-scored on 2026-10-18 had been typed `mining_or_metals`, which cost them about 19
  Impact points against their earlier answers; both were re-typed (Radius Recycling, SA Recycling).

### 10.55 Technology that saves lives or prevents grave harm: product_purpose Titanium (9.75.0, the owner, 2026-10-18)

The owner, on Thorn: "So there's one specific job that I think should be scored at least impact 95, but right now is 88 on
the client: Thorn. They use software to protect kids from s*xual abuse. They've protected 1000s of children, but they only
get a mid platinum 'What It Does'. I think we need a new titanium 'What It Does' medal. Software that directly saves lives
or prevents horrible harm".

- **The level.** `product_purpose` (asked of software, IT and business-services employers) gains
  `saves_lives_or_prevents_grave_harm` above `serves_public_good`, shown as Titanium ("Technology that saves lives or
  prevents grave harm"). Its usual holders: child-safety tools that identify child victims and find illegal images of
  them for removal, tools against human trafficking, crisis and suicide-prevention lines and platforms, emergency
  dispatch, emergency location and disaster-warning systems, medical-alert, fall-detection and overdose-response
  technology.
- **Two conditions, both cited.** (1) It is the MAIN work, by the item saying what the employer is (not one product line
  of a general software company, not a safety feature of an ordinary platform). (2) An outside source, not its own pages
  or a press wire, shows the tool in use for it: counted cases, children or victims identified, calls or texts answered,
  people warned or located, or use by law enforcement, a public body or an emergency service. That item is cited on the
  medal that counts the use (`serving_vulnerable`, `reach`, `impact_measurement`, `human_rights`,
  `civic_infrastructure`); `add` refuses the level without one. Its own impact report alone keeps it at
  `serves_public_good`.
- **Stays below.** General cybersecurity, backup and fraud software (`serves_public_services`); content moderation sold
  beside other services; wellness, meditation and coaching apps; family-location apps marketed for convenience; ordinary
  public-warning features of a general platform (`serves_public_good` at most).
- **Other types.** The level is a software, IT and services level. A crisis line or hotline run as a service (counsellors,
  volunteers) keeps its type (`mental_health_services`, `human_services_nonprofit`), which already carries a mission
  type's points; a nonprofit whose main work is building such technology for others is `software_or_internet` (Thorn),
  and then this level is open to it.
- **Points.** A prior until graded employers holding the level can fit them: in each layer, what `serves_public_good`
  earns plus the question's own top step once more (`serves_public_good` over `serves_public_services`): +6.30 Impact
  points over `serves_public_good` for workers' answers, +6.59 for sessions' and model answers'
  (`product_purpose_hand.apply`, rows marked `9.75.0 prior`). Not tuned to any employer.
- **The tray.** The new level's medal is fixed at Titanium (`medals` in the layer labels and tray_wording.json); the
  other levels' medals are their shares of the best level without it, so none moves. "What It Does" (the type's medal,
  its share of the best type's score at this employer) follows the score.

### 10.56 Cases settled in reviewer R4's read of held answers (2026-10-18)

- **A works council's own funds misused by staff representatives isn't the employer's legal matter.** Randstad Inhouse
  (France): a 2024 preliminary inquiry into 13 former members of its CSE, suspected of sharing about EUR 1.5M of the
  council's funds, accuses the representatives, not the company (only the accused lose points): legal answers left at
  their defaults, a `minor` public controversy (the works-council line above).
- **A matter settled by a company before the employer bought it stays the bought company's** (the AbbVie and Broadcom
  line, for a settlement as for a plea): Evoqua's \$8.5M SEC accounting settlement (March 2023) predates Xylem's purchase
  of Evoqua (May 2023), so Xylem's legal answer rests on its own OSHA willful case.
- **A commercial building programme isn't Investment in Future Impact.** QTS Data Centers' \$1.5B, 222 MW New Albany
  campus is commercial data-centre capacity, not new capacity "in these fields" (care, teaching, homes, clean power...):
  no `future_impact` (2026-10-18).
- **A death suit that names the employer only as a later buyer of the employer of the dead isn't its grave matter.**
  Casella Waste Systems: the 2020 Chautauqua County landfill death suit brings a Casella unit in as a third-party
  defendant (indemnity) because it bought the contractor's assets after the accident; its own 2005 recycling-centre
  worker death and OSHA's citations set the legal answers instead (deaths first).
- **An environmental penalty of \$1 million or more is `environment: major`**, by the threshold, not `significant`
  (Casella's \$1.9M New Hampshire landfill penalty; `major` lowers Impact, it doesn't hide).
- **A record civil abuse settlement is `serious`, not `severe`; a government's custody findings are `severe`.** County of
  Los Angeles: the \$4B settlement of 6,800+ childhood sexual-abuse claims (2025) is a civil settlement; the legal
  answers rest instead on the Justice Department's 2015 court-enforced jail agreement with a monitor after federal
  findings that its jails failed mentally ill inmates (the Jensen v. Thornell line), and a state corrections board's
  repeated findings that its juvenile halls were unsuitable, with an order to empty two (enforcement `severe`, product
  health `serious_problems`, the Houston ISD line). A county of about ten million is `state_or_large_region`, and its
  mandate `general_purpose_government` (2026-10-18).
- **Defence work left out of business answers.** A company whose items show military customers or products takes
  `harmful_business: ties` at any share (the 2026-10-05 line): TTM Technologies (largest PCB supplier to the US military,
  aerospace and defence 46% of end markets), Rolls-Royce Power Systems (one of its largest defence contracts, mtu
  PowerPacks for military vehicles), StandardAero (military engine MRO). None is `core` without an item naming a weapon
  it builds, and at 100+ staff ties doesn't hide.
- **A regulator review the regulator accepted isn't a finding against a government.**
  New Zealand Government: WorkSafe's acceptance of a review that it should have enforced faster before the Whakaari
  eruption isn't the government's legal matter; the Abuse in Care Royal Commission's finding is (the Royal Commission
  line). A class-action win later overturned on appeal and settled is stated with its outcome (the kiwifruit PSA case).
- **A half-HCA hospital partnership is `for_profit`.** Methodist Healthcare System (San Antonio) is a taxable Ltd.
  L.L.P., 50% owned and run by HCA Healthcare, the other half held by a nonprofit ministry: purpose `for_profit`, though
  its own pages call it a ministry's co-ownership.
- **Commercial video security with facial recognition is `surveillance_force_or_betting` for its product, not yet a
  harmful core business.** Verkada (cloud cameras, access control, facial recognition; the press calls it a surveillance
  company): product purpose and use set to surveillance and contested, `harmful_business` left `none` because no item
  shows police, state or targeting work. *Flagged for the owner*: should a commercial camera maker count as a
  surveillance core business, which hides it?
- **A defence department's contract-management agency is `military_or_defence`.** Defense Contract Management Agency
  (its stated work: making the defence industry deliver the equipment warfighters need) is typed as the Defense Logistics
  Agency was (R3), purpose `services_and_it`; the type hides it under the owner's military rule (2026-10-18).
- **A bought company's pre-purchase layoffs, and a parent's foreign breach, aren't the employer's.** Superhuman
  (formerly Grammarly): the 2022 cut of 23 staff at the Superhuman email startup came before Grammarly bought it, so
  layoffs rest on Grammarly's own 2024 cut of about 230. Toyota Motor North America: the 2.15M-user T-Connect breach is
  the Japanese parent's service; its own 2024 US leak with no count is `minor`.
- **Pallet reuse and recycling is a recycler's work.** 48forty Solutions (73 company-owned pallet recycling plants) is
  `climate_or_clean_energy` with purpose `electrification_efficiency_or_recycling` (the 10.54 recycler line); 553M
  pallets managed with no tonnage stated is Climate & Environmental Harm Prevented Bronze, not Silver.
- **A national public-warning and critical-event company can take `saves_lives_or_prevents_grave_harm`** (10.55) when
  public bodies' own pages show it in use: Everbridge (county flood, tornado and emergency alert systems in Florida and
  Utah), cited on Civic Bronze (2026-10-18).

### 10.57 Stored-medal rule corrections (goal agent 8, 2026-10-19)

Settled while correcting stored medals that broke rules already written (goal agent 7's code screen,
python/experiments/goal8_2026_10_19/; each cited item read, the large employers' by the reviewing session itself).

- **Nonprofit status never earns Philanthropy, old answers included.** howToGradeEvidenceBased.md keeps the pre-9.35.0
  rule ("every nonprofit got Gold for its register record") as history: it explains the Golds stored before 9.35.0, it
  doesn't keep them. A re-recorded answer follows today's rule (42): the register, tax-exemption or rating record comes
  off Philanthropy, and the status is `nonprofit_status`, which code sets from `own=nonprofit_or_charity` (9.35.0's
  "worth what that Gold was"), so the employer keeps the status once and only once. A charity's top rating cited on the
  rater's own page (Charity Navigator four stars, CharityWatch top-rated, Charity Intelligence five stars, a CBF seal)
  moves to `gov=certified` with the same item (rule 42) when its Governance level is lower.
- **A charity's 990 "total giving" or grants line is its own programme spending** unless an item names gifts to outside
  charities: charity: water's $77M to the local partners that build its water projects, a hospital's or a children's
  hospital's grants line, Johns Hopkins University's $1.3B (the university 990 line of 10.53). No Philanthropy medal.
- **Foundation ownership stays Gold without a giving figure:** KSB (the KSB Stiftung's holding), VELUX (VILLUM FONDEN),
  Patagonia (the Holdfast Collective's 98%), Great Minds (wholly owned by its nonprofit), Zeppelin (the Zeppelin
  Foundation): the level's "owned by a charitable foundation that receives its profit". A nonprofit hospital group owning
  a hospital is the status, not this clause (Agaplesion).
- **Rankings in Quality of Outcomes.** A university or business-school ranking (QS, THE, US News Best Colleges or Best
  Medical Schools, Bloomberg, Times league tables, WSJ, Washington Monthly, NIRF, DAUR, Niche), a magazine "best
  hospitals" list (Newsweek/Statista, Focus, F.A.Z.-Institut, Le Point, WirtschaftsWoche's customer survey) and a paid
  award (Women's Choice) earn nothing here; a US News Best Hospitals national ranking on usnews.com is one top-tier measure
  (Gold), a state or regional one above average (Silver); an outcome figure printed beside a ranking (UCLA's 85% four-year
  graduation rate) sets the level on its own. A ranking stated only on its own pages, a wire or an advert is neither an
  outside measure nor "its own published results with figures": no medal (rule 21).
- **Future Impact counts what is still to come.** A building, wing, clinic or programme that opened before the answer's
  date is dropped from it whatever its budget (rule 52); phase two of a project, a clinic announced and funded but not
  yet open, or construction under way with a budget keeps Bronze (Silver when the evidence counts what it adds).
- **Organ, blood, marrow and tissue services are health care** (the coordinator's ruling (c), 2026-10-19): a nonprofit
  organ procurement organisation, blood service, marrow registry or eye and tissue bank is `community_health_or_clinic`,
  `purpose_community_health_or_clinic=safety_net_or_free_clinic` (a public-health service reaching patients whatever
  they can pay), not `other` and not `health_tech_or_services` (which keeps EMS and contractors delivering care in
  facilities they don't run). *Flagged for the owner:* the Vital tier for blood services that bill hospitals.
- **Funeral and cemetery operators are `business_services`** (the same ruling): product_purpose `business_services`,
  purpose_customers `makers_and_places`, an on-site service to people as the collision-repair and salon rows (Service
  Corporation International, Everstory Partners); there is no consumer-services type.

### 10.58 Grave-matter ties, re-records and backfills (goal agent 9, 2026-10-20)

Settled while making goal agent 8's 375 refused re-records valid (python/experiments/goal9_2026_10_20/; each grave matter's
cited items read by the reviewing session; grave ones re-recorded and held for review, never released).

- **A re-add carries the backfills of the answer it replaces** (9.89.0, `hand_score.carry_backfills`): every answer a
  `*_backfill_*.jsonl` holds for the key that the row does not give itself goes into the row (a medal question onto
  `medals:`, any other onto `x:`, with its item), so a re-record never drops a backfilled medal to none_found or a read
  type question to its default. A backfilled answer citing an item the row's prompt no longer holds is not carried.
- **The tie is read from the cited item, as 10.31 says**, and when the tie can't be grave the gravity moves (rule 55):
  - Staff killed by an outside attack while working (Action Against Hunger's 17 staff in Muttur, 2006; two Catholic Relief
    Services staff shot in Ethiopia, 2023; a Médecins du Monde colleague killed by bombardment in Gaza; a Thresholds
    worker killed on the job) are `third_party_attack_at_work`. *Superseded by the coordinator's ruling of 2026-10-20 (rule
    31):* not grave against the employer unless an outside source finds it failed its duty of care; goal agent 10 re-graded
    the four (gravity moved to the legal matter, as `not_tied_to_its_work` does).
  - A staff member who died in detention after being detained off duty (Save the Children International's Yemen
    security director) is `not_tied_to_its_work`: gravity moves to the legal matter (the Charity Commission's official
    warning over safeguarding, `harm_to_people`).
  - A worker's collapse and death at work with only social-media allegations about it (Children's of Alabama, 2026) is no
    legal matter: no gravity, no status (rule 55, the contractor-death line).
  - A family's own website about a patient's death, with no suit (Capital Caring), sets harm only; gravity names the legal
    matter, a Medicare billing False Claims settlement (`deliberate_wrongdoing`, the Booz Allen line).
  - An assault allegation in a blog against a former apprentice outside its work (National Audubon Society) is no matter
    of the employer's: gravity names the NLRB consolidated complaint alleging retaliation (`deliberate_wrongdoing`).
  - Death claims dismissed (Harvard's 2015 student suicide suit; MultiCare's Bozung claims, dismissed on summary judgment,
    appeal outcome not in the item) are `cleared_or_dismissed`; the legal answers move to the next live matter (the
    INTEGRIS line): Harvard's morgue-theft suits (`harm_to_people`), MultiCare's $3.7M settlement over unnecessary surgeries.
  - A student death announced by the college with no suit (Middlebury) is `not_tied_to_its_work`; gravity names the
    early-decision price-fixing class action (`deliberate_wrongdoing`).
  - The employer's own investigation finding the allegations credible or dismissing staff (American School for the Deaf,
    MSF and Artsen zonder Grenzen in Chad, Berklee's eleven terminations) is `finding_of_fault`; a regulator's fine or
    substantiated complaint (Sheltering Arms, Masonicare, Monarch, Kamaaina Kids) and a CMS or OSHA citation after a death
    (Corewell, Vanderbilt, Baptist Health Kentucky, Children's Hospital Los Angeles) are `finding_of_fault`; a jury verdict
    against it is `finding_of_fault` even when later settled (Emory).
  - A coroner's prevention-of-future-deaths report the employer answered, with no finding against it in the item (the
    National Trust's Cock Marsh drowning) is read as `alleged_or_pending` (it names a risk, not liability: kept by the
    coordinator's ruling of 2026-10-20).
  - Falsified radiation test data at a public site (Tetra Tech, Hunters Point, $57M) endangers the public: `grave`,
    `settled`.
  - A settlement paid by a county for a jail death, with the item naming only the county (Hennepin Healthcare), was not
    tied: left for its writer (the item must name the employer).
- **Gravity and status cite the legal matter's own item** (rule 55): where a row's gravity or status cited a sister item of
  the same case, the token moved to the item legal cites (Howard University, Montage Health, Aroostook Mental Health
  Center, Louisiana Organ Procurement Agency); where they cited another case, the status was read for the case legal names
  (Grady, Singing River, Shepherd Center).
- **A subsidiary company with its own legal identity is an affiliate** (the brief's rule, applied to goal agent 8's branch
  candidates): Hitachi Energy, First Onsite (FirstService), Mercy Medical Center Cedar Rapids (MercyCare), Apis Services
  (Inperium), the Mozilla Corporation, Fundação Bradesco, Agaplesion Diakonieklinikum Rotenburg gGmbH, CHOC (its own
  boards inside Rady Children's Health), the Puyallup Tribal Health Authority (chartered by the tribe, its own board),
  UNESCO (a UN agency with its own governing bodies). A hospital of a system shown only as "part of" it (Baylor University
  Medical Center), a brand over a university's health enterprise (Duke Health), a location page (Emmanuel Hospice under
  Trinity Health), a centre of a school (Yale Cancer Center), a physician group operating under its new owner's name
  (Florida Medical Clinic Orlando Health), a state programme of a foundation (LifeLink of Georgia) and "an independent
  division" (APM Terminals) are units: dropped, their stored answers live until the chiefs fold their jobs into the parent.

### 10.59 Figure-set medals in half-steps: own reports one level below, per staff, Diamond (9.90.0, the owner, 2026-10-20)

The owner, on climate employers: "overall impact for climate companies seems to be trending a little bit low. I noticed
that a climate company self-reporting gigatons of CO2 removed didn't seem to count for anything." Then, the same day:
self-reported figures "climb the same ladder as verified ones, one level below"; "add more medals for even more
emissions ... I want more scoring tiers!"; "have a silver 1 and silver 2"; "bigger companies need bigger impacts to
achieve the same goals" (option B: the better of the two levels, so no level falls); and "the main goal is to raise the
impact of small companies who are doing large climate impacts relative to their size. This should apply to all forms of
pollution, climate impact, and animal harm reduction."

- **Which medals.** Climate & Environmental Harm Prevented (`climate_solutions`, every column of 10.54's table plus
  power, CO2 stored and homes, vehicles, chargers or heat pumps) and Nature & Animals Protected (`nature_protected`:
  acres, miles, animals rescued, treated or rehomed, waste removed from nature, and the new column below). Judgement
  medals ("What It Does" and the like) stay whole. `python/medal_steps.py` holds every ladder and the one function that
  turns a figure into a level (`level_for`); Reach can use it next.
- **Levels, lowest first:** `bronze` (Bronze 1), `bronze_2`, `silver` (Silver 1), `silver_2`, `gold`, `gold_2`,
  `platinum`, `platinum_2`, `titanium`, `titanium_2`, `diamond`. A plain metal is its step 1, so answers written before
  9.90.0 read as they did. Step 2 is 3x its metal's line (half a power of ten); Bronze 1 is a tenth of Silver's line
  (any named solution or programme in use with a counted result still holds Bronze 1, as before, so no small employer
  loses it); Diamond is ten times Titanium's line, verified only.
- **The CO2e column (t a year), verified / its own report:** 1,000 Bronze 1 / Bronze 1; 3,000 Bronze 2 / Bronze 2;
  10,000 Silver 1 / Silver 1; 30,000 Silver 2 / Silver 1; 100,000 Gold 1 / Silver 1; 300,000 Gold 2 / Silver 2; 1 million
  Platinum 1 / Gold 1; 3 million Platinum 2 / Gold 2; 10 million Titanium 1 / Platinum 1; 30 million Titanium 2 /
  Platinum 2; 100 million Diamond / Titanium 1; 300 million Diamond / Titanium 2. Every other column moves on its own
  lines the same way (scorecard_v11 prints them: `python3 python/hand_score.py levels`).
- **Verified** means an outside source (a regulator, a grid operator, a registry, a verifier, news that measured it) or
  its own report with third-party assurance that covers that figure (read the item for the assurer and its scope). Its
  own site, report, press release or a wire repeating it is self-reported: one full level (two half-steps) below, never
  under Silver 1 once Silver 1's line is reached, at most Titanium 2. Verification is always worth exactly one level.
- **Guardrails for a self-reported figure:** delivered, not pledged or planned (a pledge's progress figure counts: Trane
  below); from its own products, projects or services, not its own operations and not offsets bought; a number with a
  year or a stated span (a total over years is total / years, as 9.84.0's span rule); no credible outside item disputes
  it (one that disputes it: a full level lower; one that disproves it: nothing); and a figure far above what its size
  could deliver needs its method published in the evidence before it can reach Platinum.
- **Per staff (the better of two).** The same ladder read on its yearly figure for each evidenced staff member, every line
  divided by a reference staff count R (the median evidenced staff of the ladder's usual holders in the graded pool:
  875 for `climate_or_clean_energy`, 458 for `conservation_or_animal_welfare`, 2026-10-20). It counts only with an
  evidenced count (`own_data.evidenced_staff`: a stated headcount, else the largest any item states, else a directory
  band's lower bound) and an absolute
  figure at Bronze 1's line or more; it stops at Titanium 2 (Diamond is absolute and verified only); a self-reported
  figure is one level below here too. The fact quote says which path set the level ("about 3,300 t a year for each of
  its 12 staff, its own report").
- **Animals spared by what it sells (`nature_protected`, new column).** Plant-based or cultivated protein replacing
  animal products, and humane alternatives replacing lethal methods, counted as animals spared a year by its own
  products, delivered and dated, by a stated method (animals-equivalent per unit sold); self-reported one level below,
  the plausibility rule applies. Never offsets, pledges, or an animal-product company's own welfare improvements (its
  footprint, scored elsewhere). Its lines are the rescued-animals column's until the stored evidence holds enough such
  figures to set its own (2026-10-20: too few; see the notebook).
- **Trane Technologies (the case behind the report).** Its evidence: "Reduced 331 million metric tons of CO2e from
  customers' carbon footprints since 2019" (its 2025 Sustainability Report, toward the Gigaton Challenge). Its answer held
  no medal: the worker read the 1-gigaton goal and stopped. The progress figure is delivered; 331 Mt over 2019-2025 is
  about 47 Mt a year, which reaches the verified Titanium 2 line, so its own report gives Platinum 2 when its method is in
  the evidence, else Gold 2.
- **Points.** Each half-step's points lie between its neighbours' (scorecard_v11 LEVEL_POINTS: step 2 halfway to the next
  metal, Diamond one Titanium step above), strictly increasing (order_guard), until enough answers hold them to fit.

- **Main work for the top levels** (the owner, 2026-10-20): Platinum and above only when climate or the environment is the
  employer's main line of work (`medal_steps.main_work`: type `climate_or_clean_energy` or `conservation_or_animal_welfare`,
  or a purpose of carbon-free power, electrification, efficiency or recycling, clean products, environmental public works,
  land and wildlife). Others top out at Gold 2 whatever the figure: Trane (47 Mt a year, general industrial), Evonik, IFF,
  WM, Copart, M-KOPA and USDA's conservation acres were capped at Gold 2 on adoption; wind makers typed manufacturing with
  a clean-products purpose (Nordex, Enercon) keep Platinum 2.

### 10.60 Grave matters read again: the large re-records' review (goal agent 10, 2026-10-20)

Settled while reviewing goal agent 9's 102 held grave re-records (python/experiments/goal10_2026_10_20/; every summary
sentence and scorecard answer read against its item by this session or its reviewer subagents, each release noted).

- **A suit whose items state no death or abuse claim is not grave on the facts** (rule 55): an estate's pressure-ulcer suit
  (Montefiore's McDonald case), a birth injury with no death (Benefis), a misdiagnosis and unnecessary hysterectomy (Main
  Line's $35M verdict), an injury award over mould with no death claim (Seattle Children's), a malpractice suit whose snippet
  mentions only a disputed autopsy (Adventist HealthCare's Mattingly case), a federal suit over pressure ulcers, weight loss
  and falsified records with no deaths (ProMedica). The legal answers name the most serious matter the evidence does hold:
  Montefiore's $5.7M malpractice verdict (`harm_to_people`, `ruled_against_or_penalised`), ProMedica's settled wrongful-death
  claim (`grave`, `settled`). An estate as plaintiff is not by itself a death claim.
- **A staff member's own criminal charge sets harm, not the legal answers** (the Vinfen line, rule 55), unless a suit or
  charge names the employer: a nurse charged with assaulting a patient (Inova, legal to its $2.38M Medicaid settlement), a
  care worker charged with assaulting a resident (Bethany Care Society: no legal matter), SEARHC's chiropractor charged with
  assaulting patients (legal to its settled workers' compensation claims; *this reverses the SEARHC line under "Matters it
  isn't accused in" above, flagged for the owner*). Suits that name the employer itself stay its grave matter: Northwell's
  filming suits, Providence's Kadlec OB-GYN suits, UMMS's suit over a pharmacist's spying, Jefferson's co-worker shooting
  (a co-worker is not an outside attacker).
- **Staff killed by outside attackers** (the coordinator's ruling, rule 31): Action Against Hunger, Catholic Relief Services,
  Médecins du Monde and Thresholds re-graded: gravity moved to the legal matter or back to its default, the worker-protection
  and safety levels that rested on the attack removed (MSF's Tigray and North Kivu deaths likewise set no safety level).
- **A dismissal or summary judgment is read in full before a death suit is called pending**: NYU Langone's Matthews suit
  (summary judgment for it, `cleared_or_dismissed`), Wellstar's Lewis suit; a dismissal vacated by a higher court and
  remanded with no outcome in the evidence is still `alleged_or_pending` (LCMC Health's Neville suit).
- **An OSHA or CMS citation after the death makes the tie `finding_of_fault`** even when a suit over the same death is
  pending (Young Life's 2024 ATV death: Oregon OSHA's four serious citations).
- **A university is not its health system**: Stanford University's answer had told Stanford Health Care's suits, strike,
  settlement and layoffs as the university's; they are stated as Stanford Health Care's (its own answer) and set no level.
- **Units left for the chiefs**: Cooper University Hospital (part of The Cooper Health System, which the DOJ settlement
  names d/b/a Cooper University Hospital) and Lehigh Valley Health Network (part of Jefferson Health since 2024) are units by
  10.58's lines; Save the Children International's pattern and press levels rest on the 2018 Forsyth complaints and the 2020
  Charity Commission inquiry, which the items name only as "Save the Children" (the UK member's, as far as is known): held.
- **Duplicate keys seen**: intermountain health / intermountain healthcare, nationwide-children / nationwide children's
  hospital inc, nyu langone health / nyu langone medical center, boston children's hospital (straight and curly apostrophes).

### 10.61 Numbers first: a level that rests on a number follows it (9.92.0, the owner, 2026-10-20)

The owner: "the numbers don't quite line up with the cited facts. We should have those numbers hard coded into the medals
matrix & then the medal is derived from the number." Every number-set level is derived from its number by the bands in
`python/number_levels.py` (the review bands are scorecard.json's own; pay from `pay_level.LEVELS`; size from
`own_data.SIZE_BANDS`; Reach from the people-helped floors; the environmental ladders from `medal_steps.py`), and the tray
shows the number beside its band ("3.6 out of 5 on glassdoor.com, 12,192 reviews (positive: 3.6 to 4.1 out of 5)"; "the
median posted pay of 110 of its US job ads is 12% above market pay (at market: from 15% below to 19% above market pay)").

- **Record every number the cited review page states**: its rating, every category rating, the recommend share, the chief
  executive's approval. A page that states them and a row that leaves them out is refused at `add`.
- **The category ratings may come from their own page (`subsrc=ITEM`)** when the page with the most reviews states none
  (Glassdoor's search snippet often gives only the overall rating) and another main review page the answer cites does. That
  page must be titled for the employer itself (not a subsidiary's page, "CSL Plasma, part of CSL"; not a namesake's,
  "Riverside Health services" for Riverside Health), state 10 or more reviews, and not be narrowed to a place, department,
  job family, topic or title (Indeed's `fjobcat=`, `ftopic=`, `floc=`, `/locations/`; Glassdoor's city pages, `_DEPT`,
  `filter.`): a country page counts (scoringGuide 1). The overall rating, recommend share and CEO approval stay the most-
  reviewed page's.
- **An nsrc page narrowed to one place, department, job family or topic is refused** (Kimley-Horn's Orange page, Banfield's
  Orlando page, Temporis's HR-only Indeed page): take the employer's main or country page.
- **Glassdoor prints each category rating before its label** (10.52's rule): 49 answers had been one label off; this pass
  found and corrected the rest it could re-record (UMass Boston's work-life 3.7 was its culture's; its own is 4.0).
- **The sentiment band reads the weighed rating at one decimal.** Unrounded, a rating at a band's edge above 3.5 always fell
  a band: Tesla's 3.6 from 12,192 reviews weighed 3.59996 and showed "mixed" beside "3.6"; every 4.2 showed positive. A
  rating with few reviews still counts as less (4.2 from 20 reviews reads 4.1, positive), and the tray says so.
- **Pay from this site's measure**: `comp=` citing the pay item takes the item's level, and the item's percentage is stored
  beside it (`pay_vs_market_pct`). +12% is at market (the band runs from 15% below to 19% above); a higher level needs an
  outside source that compares its pay with the market.
- **Not fixed by this pass, listed for reading**: a size below the employer's own stated staff count (the parser takes
  counts from partners' quotes: Abridge's item gave Northwell's 104,000 staff), and Reach above its `helped:` count (the place
  clause) or below it (Reach's cap by the best people-serving medal). Both are rules of their own, not number mismatches.
- **Not banded (no level of their own):** pay and benefits, job security, recommend share and CEO approval are shown as
  numbers; the layer scores them as numbers.
- **9.94.0 (the coordinator, from the owner's rules, 2026-10-20).** *Reach follows its `helped:` count*, both ways, by the
  bands (100 Bronze, 1,000 Silver, 10,000 Gold, 100,000 Platinum, 1,000,000 Titanium); the place clause answers only when the
  count is `unknown`. A count under 100 people keeps Reach at Bronze beside a people-serving medal (the owner, 2026-10-11: a
  people-serving medal never stands beside an empty Reach). A count of one programme reads as that programme: give the
  largest yearly count of people the people-serving work reaches, or `helped: unknown` when none covers the whole of it.
  *Treatment's floor*: a treatment level cited to an item other than the review page (a settled or upheld discrimination,
  harassment or retaliation matter brought by staff, 10.41) stands when it is worse than the management and culture band;
  the tray says "held at mixed by a matter brought by staff". Pay-and-benefits and job-security ratings stay numbers only.
- **9.94.1 (the coordinator's correction, 2026-10-20): a partial count only raises Reach.** Every counted `helped:` line
  says its scope: `scope=whole` (the employer's own total of people served a year, from its own or an outside source) sets
  Reach both ways; `scope=part` (one programme, site, service line or region: Trinity Health's 6,000 west-Michigan pharmacy
  patients, one hospital's ER visits, inpatient discharges only, one vaccine programme) can only raise it: Reach is the
  higher of the place clause's level and the count's band, and the tray says "at least 6,000 ..., one part of its work".
  A count with no scope (rows before 9.94.1) only raises. Of 9.94.0's 131 moves down, 117 were partial counts (restored)
  and 14 whole (kept: Ouihelp, Mercer, NAMI San Diego, Georgia College, Goodwill Mid-Michigan, Cannon Valley, North Bay
  Children's Center, Northcoast Children's Services, n-Lorem, Habitat Durham, Habitat Portland, Ascend Justice, Mercy
  House, Orca Bio). Inpatient discharges or admissions alone are a service line, so partial.

### 10.62 Childcare and research rules enforced (goal agent 13, 2026-10-20)

Settled while enforcing existing rules on goal agent 12's close-read of childcare and research (every cited item read;
python/experiments/goal13_2026_10_20/out/rerecord_*.jsonl).

- **Income-tested Head Start is safety-net aid: `depth_of_need=serious_need`** when Head Start, Early Head Start or a state
  pre-school for income-eligible families is the employer's main work on its items (Luzerne County Head Start, Plaza de la
  Raza, The Leaguers, Oregon Child Development Coalition, Kidango, Columbia Child Development Program); Plaza de la Raza's
  purpose `subsidised_or_head_start`. A pre-K provider whose items don't say its places are income-tested (UVSO) keeps
  `everyday_need`.
- **A childcare chain is `investor_owned_chain_or_franchise` only on an item stating private-equity, listed or fund
  ownership, or a franchise** (Cadence Education: Apax Partners). Family-owned groups stay `childcare_provider` (Norlandia,
  Sunshine House, Fennies). *For the coordinator:* `add` (4.1) takes the purpose only from 'What the employer is', public
  records, this site's measures and mission, and ownership usually sits under governance, lawsuits or own searches: La
  Maison Bleue (TowerBrook, item 57), KinderCare (NYSE: KLC, items 47 and 31), Babilou Family (S&P and Antin items) and
  LSK's franchise network were left at `childcare_provider` for that reason; the hospitals' exception (the item `own=`
  cites) would need extending to childcare.
- **A research institute's budget is its R&D**, so a health, climate or agricultural institute with $100M or more a year
  is Research Gold and competitive NIH/NSF grants of $1M or more since 2016 are Gold (10.53): the close-read's "medals on
  budgets or grant counts" were all right (INSERM, NREL, DKFZ, Texas Biomed, Mind Research Network, Stowers, SRI) and AWI's
  Silver on about $200M a year was raised to Gold. A 990's total expenses that include regranting and advocacy are not
  shown to be R&D (World Resources Institute stays Silver). An award alone is not Research Bronze (CIMMYT re-cited to its
  open germplasm and research centre).
- **Agricultural research for food security is `health_or_climate_research`** (the level names agriculture), with
  `research_main_use=food_or_poverty` (IITA, CIMMYT). **Contract research for government agencies and companies is
  `defence_or_contract_research`** (SRI International); its civilian NIH/NSF grants keep their Gold, and its defence work
  counts against it only when an item shows a share over 30% or weapons research.

### 10.63 Pandemic deaths a care home reports, and transit trips (the coordinator's rulings, 2026-10-21; goal agent 14)

- **Pandemic deaths a care home reports about itself aren't a harm matter against it** unless an outside source (a
  regulator, inspector, court, coroner or an outlet reporting such a finding) finds fault: Saint Elizabeth Community's
  2021 newsletter saying some residents passed away after contracting COVID-19 (its own item 25, no outside finding)
  sets no `harm` level, so it doesn't hide the employer; the summary may still say it. Re-recorded under its writer
  without `harm=serious@25`. Read with the 52644d line in 3 (residents' COVID deaths reported by a national outlet are
  `serious` without a finding, *flagged for the owner*): that line is about an outside report, this one about the
  employer's own words.
- **Transit trips aren't people helped** (the 2026-10-18 ruling, restated; it overrides the older Deutsche Bahn line in
  howToGradeEvidenceBased.md 0.4.1, now reconciled): a rail, bus, metro or ferry operator's ridership, passengers or
  trips set no `helped:` count (`helped: unknown`), and Reach goes by the place clause; Titanium is always a count, so
  a ridership Titanium falls to the place. A service area's population ("serving a population of 15.3 million") is a
  population, not people served. Re-recorded 2026-10-21: Deutsche Bahn (Platinum, the national network), RATP
  (Titanium -> Platinum, systems in several countries), NMBS-SNCB (Titanium -> Platinum, the national railway), the
  MTA (Platinum, New York State and Connecticut), Edmonton and Halifax (Platinum -> Silver, one city or municipality),
  Community Transit (Gold -> Silver, one county), Sarasota County, Region Värmland, Park City, NYC DOT and Wyandotte
  County/KCK (Silver, one county or city), Seldovia Village Tribe (its ferry's partial trip count dropped; Reach by
  place). Hamburger Hochbahn already had `helped: unknown` and Silver for one city.
- **Airport and airline passengers are journeys too** (the coordinator's ruling to goal agent 15, 2026-10-21): an
  airport operator's, an aviation regulator's or an aid flyer's passenger count sets no `helped:` count, and Reach goes
  by place. Re-recorded under their writers: the FAA (2.9 million airline passengers a day, item 95: Platinum by place,
  the national air traffic system, item 2; held as large and released after reading), the Port Authority of NY & NJ
  (142.7 million airport passengers, item 18: Gold, the bistate Port District of 17 counties in two states, item 18),
  Mission Aviation Fellowship International (120,000 passengers flown, item 124: Silver -> Platinum, the 12 countries it
  serves, item 2). The same scan of the hand rows found two transit ridership counts goal agent 14's scan missed, now
  re-recorded the same way: Pace Suburban Bus (17.9 million unlinked trips: Gold, six counties, item 1) and Mountain
  Empire Older Citizens (131,742 unlinked trips on transit open to the public, item 74, so not rides of a known group:
  Silver -> Gold, three counties and a city). Air ambulance missions (STARS, ADAC Luftrettung) are patients cared for,
  not journeys: left as they are.
- **A third-party attack can't make a matter grave**: re-recording RATP for its Reach met rule 31's check: a bus driver
  shot by an outsider in Charlotte (item 37, `matter_tie=third_party_attack_at_work`, no finding that the operator
  failed its duty of care) is stated and not counted, so `grav`/`status` describe the matter `legal` names (item 17,
  a Title VII suit: `harm_to_people`, pending). Edmonton's gravity and status likewise moved to the matter `legal`
  names (item 159).

### 10.64 A hospital's below-standard outside quality rating (9.96.0; goal agent 15, 2026-10-21)

- **`hospital_quality_rating=below_standard`** (a type fact of hospitals and health systems, asked in the `x:` line): an
  outside rater or inspector rates the hospital's overall quality below standard: a CMS overall hospital star rating of
  1 or 2 (a system: its hospitals' average under 2.5, the federal line federal_quality.py writes), a Leapfrog Hospital
  Safety Grade of D or F, the CQC's or another national inspector's overall "Requires improvement" or "Inadequate", a
  national certification refused or given with major reservations (the HAS not certifying a French hospital). It is a
  finding: it costs Impact (-2.64) and never earns. Everything else is `not_shown` (item 0): 3 stars or more, a Leapfrog
  A, B or C, Good or Outstanding, one department's or service's rating, a patient-survey (HCAHPS) star rating, the
  hospital's own claim, a rating of a namesake or of another hospital in a list (a Becker's list naming "Holy Cross
  Hospital (Taos)" isn't Holy Cross Medical Center's rating), a third-party aggregator's own score.
- **Not a rating:** a single compliance inspection or an immediate-jeopardy citation is a regulatory matter for the
  audit's enforcement and safety answers, not an overall rating. The blind checker kept two such answers (a 1995
  accreditation inspection, a 2011 CMS termination threat); both were set back to `not_shown` by this line before
  adoption (81 hospitals below standard).
- High ratings stay with Quality of Outcomes (CMS 3 stars Bronze, 4 Silver, 5 Gold, scoringGuide 9.34.0's medal): the new
  fact only lets a low rating cost, which the medal could not.
- **Harassment by a leader without assault or abuse alleged isn't grave** (the coordinator's ruling of 2026-10-21, chief b
  run 48; re-recorded by goal agent 15 under its writer): Bergen Community College's settled 2021 suit ($145,000; a former
  executive vice president's repeated requests to meet outside work, sexual and personal questions and an attempted kiss,
  item 37) is `harm_to_people`, not `grave`, by the GUESS?/Monro line in 3.
- **A leader's own fraud, embezzlement or theft is `deliberate_wrongdoing`; `grave` is for deaths, abuse, forced or child
  labour** (the coordinator's ruling of 2026-10-21, chief a run 80, as the Winnebago Tribe, Omaha Tribe and Met Council
  lines already read): Université d'Orléans' former director of its science faculty, convicted in February 2025 of
  embezzling the university's public funds (18 months suspended and a EUR 20,000 fine, items 104, 106, 110), is
  `deliberate_wrongdoing` with status `criminal_conviction`, not `grave`; re-recorded by goal agent 15 under its writer.

### 10.65 A college's graduation rate well below the median for its kind (9.97.0; goal agent 16, 2026-10-21)

- **`college_graduation_outcome=below_median_without_more_pell`** (a type fact of universities and colleges, asked in the
  `x:` line, answered by code for stored answers): the College Scorecard line in the evidence (US Department of Education,
  written by federal_quality.py) gives a graduation rate 10 or more points below the median for its kind of college
  (four-year, or two-year and shorter) **and** a Pell share not above that kind's median; a name with several lines takes
  their averages. It is a finding: it costs Impact (-2.39) and never earns. Everything else is `not_shown` (item 0): a
  rate less than 10 points under, a Pell share above the median (an open-access college serving low-income students is
  not marked down for its rate alone: those colleges gave readers' agreement nothing, 44% of folds up), no Scorecard line
  (every non-US college), a rate the college states itself, or a namesake's line (`notme:`).
- High rates stay with Quality of Outcomes (10+ points above the median Gold, 20+ Platinum, rule 35): the new fact only
  lets a low rate cost, which the medal could not. A low rate is never also a Customers Empowered or Quality of Outcomes
  ground.
- **"Its kind" is the college's predominant degree** (9.99.2; the coordinator, 2026-10-21, from chief a's worker on Hudson
  Valley Community College): certificate, associate's (two-year) or bachelor's (four-year), as the College Scorecard's own
  midpoints are (its PREDDEG). Lines written before 9.99.2 print one median for every college that is not a four-year
  institution, "the median two-year or shorter college: 61%", which the certificate schools set (cosmetology, trades: their
  median is 68%); the associate's colleges' median is 34% (Pell 32%), the bachelor's 56% (Pell 32%), the certificate
  schools' 68% (Pell 47%). `add` and the stored answers' code reading (federal_quality.line_gaps) compare each line with its
  college's own kind, whatever median the stored line printed; a new line prints it ("the median two-year (associate's)
  college: 34%"). The same comparison holds for Quality of Outcomes' rule 35 (10+ points above the median of its own kind):
  a summary or a medal that quotes the old 61% for a community college is wrong and goes when its writer re-records it.

### 10.66 A school district's College Scorecard record, and CMS home-health stars (9.98.0; goal agent 17, 2026-10-21)

- **A school district's College Scorecard record is its adult programme's, not the district's** (the coordinator, chief a
  run 81): Morris County Vocational School District has a Scorecard record of its own (32 adult undergraduates, against
  1,312 high school students), and BOCES list their practical nursing programmes. federal_quality.college() no longer
  matches a record whose name, or the employer's, marks a K-12 body (school district, BOCES, public schools, board of
  education, vocational school), or a programme of another body (a hospital's school of nursing or imaging); and `add`
  refuses a `school_or_district` medal resting on a College Scorecard item. Career and technology centres (Oklahoma's
  CareerTech districts, EVIT) keep the line in their evidence, since the record is the centre itself, but as school
  districts their medals may not rest on it either: the line covers only their adult students. Eight districts whose
  Quality of Outcomes, Affordability, Customers Empowered or Impact Measurement medals rested on it were re-recorded
  under their writers without them (Morris County VSD, Orleans-Niagara, Erie 2-Chautauqua-Cattaraugus and Orange-Ulster
  BOCES, Tulsa, Moore Norman and Great Plains Technology Centers, EVIT, whose Customers Empowered was re-cited to its own
  programme page at Silver); sentences that gave the line's rate as the district's now say it covers its adult students.
- **CMS home-health stars are evidence, not yet a fact:** public records now carry Care Compare's quality of patient care
  star rating for a home-health agency under the employer's own name in its own state (`cms_home_health`; no state, no
  line; a name one agency holds in another state is a namesake). A `home_health_quality_rating` below-standard fact (2
  stars or fewer) was screened and cut: only 34 of 726 home care employers match an agency, 3 at 2 stars or fewer, none
  on the shown half. High stars may ground Quality of Outcomes as CMS hospital stars do (3 Bronze, 4 Silver, 5 Gold;
  half stars round down).
- **A held answer whose size came from a namesake** (Mainline Health Systems, an Arkansas FQHC, held as large on Main
  Line Health's 14,000 Pennsylvania staff): put the namesake's item on `notme:`, keep the size its own items give (its
  Form 990's 381 employees), read every sentence, and release it.

### 10.67 A human services nonprofit's services free to the people it serves (9.99.0; goal agents 18 and 19, 2026-10-21)

- **`free_to_people_served` takes an item stating that THIS organisation's main services, or all or most of its
  programmes, cost the people who receive them nothing**: a food bank's free groceries, free legal aid, a shelter at no
  cost, free counselling for survivors, "our programmes are completely free to attend". Its own site saying so counts:
  it is a plain fact of what it charges, not a claim of effect.
- **Not it (`not_shown`):** fees, sliding-scale or income-based fees, insurance or Medicaid billing, a membership fee; one
  minor programme, event, webinar, first consultation, assessment or trial that is free; services free to employers or
  donors rather than to the people served; "free" meaning something else (toll-free, drug-free, tax-free, free-standing);
  a namesake's, parent's or partner's services. The blind check set back 77 of 321 worker answers on these grounds.
- It only earns (the neutral level costs nothing), and is asked of human services nonprofits only; an organisation that
  charges is never marked down for it.

### 10.68 No employer is typed `other`; four types made from it (9.100.0; the owner, 2026-10-22)

The owner: "One easy win: can you find the 'other' employers and build new classes for them?", then "Work until there are no
more 'other' types. You can create as many new types as you need to." and "we should never 'other' an employer. Going to
the 'other' class is a signal we need a new class."

- **`add` refuses `other`** (hand_score.other_type_refusal). When no type fits, the answer is not recorded: the worker
  reports what the employer is and the item that shows it, and a type is added first (definition in scorecard_v11.ORG_TYPES,
  its question in product_kinds, its group in pool_loop.GROUPS). An employer with no identity item is reported as such.
  `other` stays in the schema only as the model's fallback.
- **The four types** (howToGradeEvidenceBased 4.1 has the rows): `museum_library_or_heritage` (learning group),
  `education_services` (learning), `advocacy_or_policy` (public good), `membership_or_professional_body` (business, as
  `other` was: it serves its members and field). Each asks `purpose_TYPE` (product_kinds): public-serving levels are
  Beneficial, the tier `purpose_other`'s `public_good` had (a library or open archive; a museum or historic site; free
  curricula or programmes by an item; an advocacy body's public cause), the rest Ordinary (exams, admissions, paid
  training; an industry's or a party's interests; every kind of membership body). No type points of their own and no typed
  rows: they read the pooled rows until 30 graded employers in a fit part can fit them (howToVibeGrade 14.3).
- **Precedents settled with them:** zoos and botanical gardens are `conservation_or_animal_welfare`; theatres, orchestras
  and opera houses `media_or_entertainment`; a library or museum a government runs as a department stays
  `government_or_public_agency`; environmental or climate advocacy is `conservation_or_animal_welfare` (the type list's
  "environmental organisation"); human-rights advocacy `international_aid_or_human_rights`; a private foundation giving
  its own endowment `human_services_nonprofit`; a fundraising foundation or society for a hospital or university it does
  not run `fundraising_or_giving_platform`; a disease charity `research_institute` when research funding is its first
  stated work, else `human_services_nonprofit`; an automobile club `business_services`.
- **What the re-types lose:** `other`'s own questions (`purpose_other`, `main_activity_other`, whose advocacy and free
  learning levels earned +2.33 and +1.85) and `other`'s typed rows go with the type; the new type's own question takes their
  place. A fact correction, kept whatever the agreement numbers do (PIPELINE_VERSIONS 9.100.0 has them).

### 10.69 The last `other` answers, and employers a new type covers better (9.100.3; the new types follow-up, 2026-10-22)

- **An employer known only from job-board ads, with no identity item after a register and own-site search, is dropped**
  (`hand_score.py drop`), never typed from its name or its ad's self-description: six therapy practices posting remote
  clinician ads (their NPI, register and own-site searches found only namesakes) and a sexual assault centre whose state
  register lists it Inactive. Their live answers are retired by the coordinator.
- **A register mirror that shows one company a page counts as a register** (hand_score.REGISTERS): Spain's empresia,
  axesor, einforma, infoempresa and librebor, Romania's listafirme.ro, termene.ro and risco.ro, EMIS company profiles and the
  US NPI register; a gazette page listing hundreds of companies (BORME) does not. `register_names` still keeps namesakes out.
  Found this way: Mimo SRL (Sighetu Marmatiei: metal facades, doors and windows, `manufacturing_or_industrial`) and Técnica
  Auxiliar de Automoción (motor-trade tools and parts, CNAE 4531 wholesale: `manufacturing_or_industrial` by the distributor
  row).
- **A model answer with empty items whose own ads recruit for clients** ("onze klant", "notre client", "our client") is
  `staffing_or_recruiting` at source 0 by 4.1's agency row, the ads blind-checked; one with namesake items and own-job ads, a
  job board, a label or a lead site is listed for the coordinator, not typed.
- **Settled in the sweep:** a professional or medical society or college (American Academy of Pediatrics, AACR, American
  College of Cardiology, Royal College of Anaesthetists), a primary care association or other association of health centres
  or clinics, a state council of nonprofits, a labour union local, and a professional membership body for a group (National
  Black MBA Association, NSBE, NAEYC) are `membership_or_professional_body`; a credential evaluator (World Education
  Services), an exchange programme operator (IIE) and a civics curriculum provider (Bill of Rights Institute) are
  `education_services`; a justice or community-reinvestment policy body (Vera Institute, Greenlining, NCRC, Brennan Center)
  is `advocacy_or_policy` (Brennan's, and four others', tracked answer files were lost on 2026-10-17: settled, left typed as stored for a rebuild); a museum run by its own board or trust, even federally chartered or county-partnered (National
  Gallery of Art, US Holocaust Memorial Museum, Natural History Museum of Los Angeles County), and an independent library
  (The New York Public Library) are `museum_library_or_heritage`. Kept as typed: an umbrella of local service programmes whose
  item calls it a service provider (JCC Association, National CASA/GAL Association), city and county public libraries, the
  Library of Congress and the National Archives (government departments), and a museum whose items name it an aquarium first
  (California Academy of Sciences: the zoos and aquariums row, left for its writer).
- **On a re-type, the old type's own questions go with it**, as `other`'s did (9.100.0): `hand_score.TYPE_QUESTIONS[old]`
  not asked of the new type are dropped from the `x:` line. `ai_batch.py fix` refuses to leave a hand answer typed `other`.

### 10.70 One scoring per category, never by writer (9.101.0; the owner and the consistency agent, 2026-10-22)

- **The same answers score the same, whoever wrote them.** Until 9.100.x a hand answer took `layer_hand.json`, a scoring
  worker's `layer_worker.json` and a model answer `layer.json`, so two hospitals with identical answers could differ by up
  to 14 points, and their trays listed different questions. Since 9.101.0 one layer scores every answer; a writer's
  systematic gap is closed by reading its answers again, never by its own rows (howToGradeEvidenceBased 0.13).
- **A clean record counts for any answer** (the `handClean` row): no legal matter, worker-protection finding or harm to
  the people it serves earns the same start points in a model answer as in a hand answer.
- **A question asked of one type is read for that type alone.** A stored answer re-typed since it was written may still
  hold its old type's fields (a human-services nonprofit with `purpose_hospital_or_health_system`): they score nothing and
  are not listed (ScoreLayer.askedOfType, type_questions.json). Staffing firms' own rows (size, posted pay and rating bands)
  are a staffing firm's alone; for every other employer their points are in the start and they are not listed.
- **A model answer never asked a type question** is read from its own stored prompt (`model_questions_backfill_2026_10_22_
  evidence.jsonl`, bound to its `savedAtMs`): its item numbers are the model prompt's, so the backfill never carries into a
  hand re-record of the same employer (hand_score.backfilled skips `answer: model` rows). With a grave matter, `matter_tie`
  is read among its three grave levels only; a reader who finds the matter cleared, untied to the work or a third party's
  attack lists it for review and nothing is written (two: a casino shooting by an outsider, a state's overdose figures).


### 10.71 One lawsuit costs once across the legal questions (9.102.0; the owner's ruling, 2026-10-22)

- **A single matter is counted once.** Since 9.76.0 a matter several Org Health finding questions cite (legal severity,
  status, gravity, a regulator's action, the press, the workplace) costs once, at its costliest question. From 9.102.0 the
  same item cited by `legal_pattern` at `isolated` (the pattern IS that one matter) and by Impact's `matter_tie` joins it, so
  one lawsuit does not cost again as a pattern and as its tie. It still costs what its costliest question costs: a finding
  always costs.
- **A pattern of several matters is never folded in** (`several`, `recurring`): it counts other matters than the cited one.
- **Edge:** a legal answer citing a roundup item that lists several suits, with `legal_pattern=isolated` citing the same
  roundup, is one group by the rule; write `legal_pattern=several` when the roundup states two or more matters.

### 10.72 Early-stage climate technology earns (9.103.0; the owner, 2026-10-22)

- **What earns:** a climate employer whose MAIN technology is not yet commercial AND whose items name a concrete step for it:
  a demonstration or pilot plant, a working prototype, a regulator's licence, permit or design-review step, or a named
  funding round or public grant for that technology. +3.16 Impact (Future Impact Gold's step), on top of its Future Impact
  and Research medals. Never a cost: pre-commercial climate keeps full credit for its other medals.
- **Not it:** a technology already sold or operating (Climeworks' plants, Form Energy's shipped batteries count by their
  delivered figures under Climate Solutions instead); plans or goals with no named step; offset sellers (atmosfair),
  recyclers and policy, finance or software firms; another company's project.

### 10.73 A climate or nature medal earns a fixed step on the overall (9.104.0; the owner, 2026-10-22)

- **Every type alike.** A Climate Solutions or Nature Protected medal (half-steps included) earns, beside its own points, a
  step on the overall of 0.2 x the category's level points (Bronze +0.08 ... Platinum +1.32 ... Diamond +2.79), carried
  by the Impact score. Set by rule so a Platinum holder ranks in the board's top quartile and a Gold holder above its median;
  never fitted down by readers. A climate and a nature medal each earn their own step.
- **Small employers:** the medal's level already reads per staff where the ladder does, so the same level earns the same step.
- **Edge:** a medal set on a self-reported figure stays one level below the verified one (the self-reported ladder), and its
  step follows the level it holds.

### 10.71 A better answer never earns less, inside every type (9.107.2; the coordinator and the consistency agent, 2026-10-23)

- **A higher staff rating never scores lower.** A refit may fit a type's rating bands against the readers (a human-services
  nonprofit's career rating band 1 +0.63, band 5 -0.43), but the order guard pools them so a higher rating, recommend or
  approval share, pay against the market or posted-pay share earns at least as much (order_guard.guard_bands). Staff
  numbers are not better or worse and are left alone.
- **An unanswered question never earns more than nothing found** (a medal question an old answer was never asked, a
  finding question), nor more than the neutral level of depth of need or labour relations.
- **Labour relations has an order**: a recognised union or works council, none shown, a strike or dispute (never a fault,
  never above none shown), an unlawful anti-union finding.
- **An employer's size is neither better nor worse**: the tray shows what each size earns without medals, and no
  "better size" test applies to it; the kind of job advertised, an entity's kind and a nonprofit's status are unordered
  too (their points differ by type).


### 10.74 Health makers join Health; duplicate keys keep the better-evidenced answer (9.108.0; the follow-ups agent, 2026-10-23)

- **A manufacturer whose main products serve health or the life sciences is in Health, not Climate, for the category
  balance.** `clean_or_health_kind` (manufacturers' type question, no points) asks what its MAIN products serve, by an item
  about THIS company: laboratory, analytical or diagnostic instruments, life-science research tools, bioprocessing,
  medical supplies -> `health_or_life_science` (Avantor, Agilent, Sartorius, Shimadzu Europa); clean energy, efficiency,
  water treatment or recycling -> `clean_energy_or_efficiency`; protective, detection and security products -> `safety`.
  One product line among many, a pledge or general sustainability wording is `none` (Siemens Energy's innovation platform,
  Sonoco's recycled-paperboard unit, Vertiv's efficient-cooling bullet were set back by the checker). Only the health level
  moved anyone in 9.108.0. **Since 9.108.1 (the coordinator's ruling):** a manufacturer answered `clean_energy_or_efficiency`
  joins Climate whatever its general purpose answer (BorgWarner, Trane, Johnson Controls), and a `safety`-only maker joins
  no impact category; a clean-or-health manufacturer answered none stays in Climate.
- **Two keys of one employer: one answer, under the key its ads land on.** Confirm from each key's identity items (the
  register number, the address, "d/b/a", the site) that they are one employer, add the renames lines, and keep the
  better-evidenced answer: the one holding the gravest matter, else the canonical key's. When that answer sits on the key
  being renamed away, it moves with the evidence it was written from (the work file copied to the target key, re-recorded
  word for word under its writer with `add` passing; large or grave ones held): Reading Health System's Tower Behavioral
  Health suit to Tower Health System, LE001 Richmond Medical Center's chokehold-death settlement to Richmond University
  Medical Center, mhnetwork's answer to Marshall Health Network. When the target's answer is better but misses one grave
  matter the other held, the other's cited items are copied into the target's evidence and the matter added (UPenn's Taser
  wrongful-death suit into the University of Pennsylvania). Or rename toward the key with the better answer when its name is
  a true name of the employer (UTMB Health -> UTMB, NMBS-SNCB -> NMBS, which held the McCollum heat-death suit and the
  Buizingen conviction). The other key is dropped (`hand_score.py drop`) and a held answer of it discarded with the note.
- **A shared name of separately incorporated local bodies is split ad by ad** (an address-prefix line per ad, named with
  the ad's place: Sozialdienst kath. Frauen e.V. (Dortmund), Die Brücke e.V. (Fulda)); when the ads give no place or the
  board is one tenant's, it stays dropped until an identity item shows whose ads they are.

### 10.75 Emergency medical, ambulance and rescue services are their own type (9.109.0; the EMS type agent, 2026-10-23)

The owner's rule (2026-10-22): never type an employer `other`; reaching for a poor fit means a new type is needed. Workers
reported ambulance and rescue services as fitting no type (Chatham Emergency Services failed on it), and 4.1's EMS row had
put them under `health_tech_or_services`, whose question (what it sells to health care) has no level for them.

- **`emergency_medical_or_rescue_services`** (care group; Health, MedTech & Mental Care): ground and air ambulance and
  paramedic services, emergency medical (911/112) dispatch, mountain, sea and other search and rescue, first aid and
  patient transport. Its question `purpose_emergency_medical_or_rescue_services` asks who runs its emergency service:
  a public body, a nonprofit, a charity or a volunteer body (a gGmbH, an e.V., a vzw, a 501(c)(3), a registered charity, a
  foundation, a county EMS agency) `public_or_nonprofit_emergency_service` (Vital tier, as safety-net and crisis care);
  a company's emergency ambulance or air ambulance `contracted_private_ambulance` (Beneficial); patient transport, event
  first aid or standby alone `non_emergency_transport_only`; `not_shown`. Its type points are health technology and
  services' (7.2, with that type's pooled layer rows copied as its own, source `emstype 9.109.0 prior`): the type its
  answers were scored under until now, a prior until graded employers can fit its own. Its usual medal is Essential Needs
  from patients carried.
- **Settled:** a Red Cross, Johanniter or ASB Rettungsdienst gGmbH, an air ambulance charity or company (ADAC, DRF, Rega,
  STARS, Ornge, Air Methods, PHI), the RNLI, a first-aid and patient-transport vzw (Het Vlaamse Kruis), a county EMS agency
  with its own board (Mecklenburg EMS Agency, Medic) and a state emergency medical service (ZZS Bratislava) are it.
  **Not it:** a fire department or fire district (Tualatin Valley Fire & Rescue), and a police-and-fire 911 centre (South
  Sound 911): `government_or_public_agency`; a hospital running ambulances among its services stays a hospital; a
  welfare association or Red Cross society running rescue beside care homes, childcare and social services (DRK
  Kreisverbände, Johanniter-Unfall-Hilfe, Malteser, ASB regional bodies, Österreichisches Rotes Kreuz) stays
  `human_services_nonprofit` unless an item shows rescue is its largest line (an item that only names rescue first in a
  list of services does not); a disaster-medicine NGO (UK-Med) `international_aid_or_human_rights`.
- **Two re-type checks settled with it:** an approved air-quality observatory run as an association (Atmo Occitanie) is
  `research_institute` (environmental research), not a public agency; a social enterprise running city shelters and
  second-chance work, now a company's subsidiary (Bayaud Works), stays `human_services_nonprofit`: the type follows its
  main work, and its ownership answer (`own=private_company`) records the legal form.

### 10.76 Head Start, school fee bands and the learning types' routine record (9.111.0; goal agent 30, 2026-10-24)

- **`runs_head_start` (childcare):** `runs_head_start` only when an item states THIS organisation runs or operates Head Start
  or Early Head Start (Migrant and Seasonal, American Indian and Alaska Native included), is a grantee or delegate agency,
  or delivers Early Head Start places itself in a Child Care Partnership. **Not it:** a job ad that only wants Head Start
  experience (or an ad for "an Early Head Start teacher" with no item saying the employer runs the programme), a provider
  list naming the centre, Head Start as another organisation's programme or a referral, a state or private pre-K that is not
  Head Start (KinderCare named in another body's annual report: not shown). A filing summary or a name alone (Umatilla-Morrow
  County Head Start Inc) is not enough without an item stating the programme is run.
- **`school_fee_band` (schools):** the school's OWN published yearly fee before aid, converted at the question's fixed rates
  (per term x 3, per month x 10, the day fee, the highest year group). A directory listing (privateschoolreview, niche,
  usnews) that gives this school's fee counts. **Not it:** fees for extras, camps, before- and after-school care,
  out-of-district transfers or adult classes; a sister school's or one member school's fee for a network; fees that straddle
  two bands (record the band only when the item settles it); "private" or "independent" with no amount (not shown since
  9.111.0: only a figure places a band); zero-tuition schools (Cristo Rey work-study schools whose family share depends on
  income are tuition charged, but band only from a stated figure). The bands 15,000-30,000 and 30,000+ cost alike (they
  were out of order fitted apart); under 15,000 costs nothing.
- **Routine record (universities, schools):** the 9.110.0 rung, typed: universities take legal_severity minor or moderate as
  routine, schools minor only; worker_protection minor and harm isolated in both. Nothing changes in how a matter is graded:
  grade the matter's level as before and the rung follows from the levels.

### 10.77 Affordable Access counts more in senior care and home care (9.114.0; the care question hunter, round 2, 2026-10-24)

- **What changed:** in `senior_or_long_term_care` and `home_or_disability_care`, any Affordable Access medal adds a fixed number of
  Impact points (typed rows, the same on every medal level: +5.01 and +3.64). Readers ranked these providers well above the
  score: their medals rest on charity care or financial-assistance funds, PACE for low-income elders, low-income senior housing
  and services given free.
- **Grade as before.** Award Affordable Access by its own rule (36 above; a financial-assistance policy or a charity-care figure
  with no share is Bronze): nothing about the grading changed, and a medal is never raised because this type now earns more for it
  (howToGradeEvidenceBased 0.14's rule: the layer does that, by rule, for every employer of the type alike).

### 10.78 A general-purpose government's purpose earns what general government earns (9.116.0; the question hunter for the lagging sub types, 2026-10-24)

- **What changed:** for a government answered `mandate_focus` = general_purpose_government (a council, kommun, county or city), the
  purpose answer no longer moves Impact: care, safety-net or education, public works, peace and enforcement purposes each earn what
  general_government earns (typed two-field rows on the mandate). Readers ranked councils answered with a care purpose below the score,
  and councils answered general_government above it, though they run the same services: the label split them, not a fact.
- **Grade as before.** Answer the purpose by its own rule (the main thing the body does); never pick general_government or care
  to move a council's score: for a general-purpose government the two now count alike.

### 10.79 The clean record's ladder in software, membership bodies and construction; membership bodies that serve the public (9.117.0; the question hunter for the lagging sub types, 2026-10-24)

- **What changed:** the 9.110.0 routine-record rung now also counts in `software_or_internet` (minor legal matters, minor
  worker-protection findings, isolated harm) and `membership_or_professional_body` (minor or moderate legal matters), +3.52 Org
  Health each, under the clean record's 3.83 less the 0.3 margin; a clean record in `construction_or_real_estate` earns 3.14 less
  (0.69 left, still above any finding). New type question `public_beyond_members` for membership and professional bodies:
  `public_beyond_members` when an item shows the body's own main work protects or serves people beyond its members (public safety,
  quality or medicine standards; accrediting hospitals, programmes or buildings; a union's bargaining; public-health, child-health
  or consumer-protection work; support for free clinics), else `not_shown@0`.
- **Grade as before**, and answer the new question only from what an item says the body does: a mission slogan is not enough;
  conferences, journals, credentials and lobbying for the profession are member work (`not_shown`).

### 10.80 The owner's rulings of 2026-10-27 (owner questions, answered in five rounds)

These settle the open owner questions of agent/questions/2026-10-14-loop16.md and replace any earlier line that says
otherwise. Rulings that change code need a pipeline version (PIPELINE_VERSIONS.md); until then reviewers apply them by hand.
- **Subsidiaries:** ruling 3 (2026-10-24) wins over the older "a wholly owned subsidiary's record is the group's"
  (2026-10-05, MOL, NextEra). A legally separate subsidiary's matters stay on its own record, even when it is wholly owned. A
  parent is charged only when an item shows the parent itself acted or was named.
- **When a death counts against an employer** (confirms the coordinator's settlement of question 98): when the employer's
  own act or omission is alleged or found, through its staff, its care or custody, the condition of its premises, its
  vehicles or its operations. Such a death hides the employer and is grave by the table; alleged counts. It does not count
  when an outsider or another company acted, or when no one alleges fault.
- **Contested citations:** a regulator's citation the employer still contests counts as alleged, so it ties a death under
  the rule above. It is not a finding of fault until it is upheld or settled.
- **Deferred prosecution agreements:** `ruled_against_or_penalised`, never `criminal_conviction` (the 2026-10-18 WakeMed line stands;
  the 2026-10-06 line is withdrawn).
- **Tribal casinos:** typed `gambling`, the same as any casino. The tribe's services count only as the evidence shows them.
- **People helped:** enrolment counts in full as people served a year, with its scope. Visits, admissions, encounters
  and other events never count as people; a hospital needs a count of unique patients.
- **Multi-year totals:** a total over N stated years counts as total ÷ N a year. A total with no stated span counts at a tenth,
  like other undated figures.
- **Rankings, accreditations, certifications** (Magnet, U.S. News, JCI, HAS and the like) earn no medal in any category.
  Medals need measured outcomes or counts.
- **Impact measurement** needs the employer to measure results: outcomes, evaluations or published impact data. A count of
  people served alone earns nothing.
- **Pending civil suits with no stated amount:** the legal level follows what the suit alleges (deaths, contamination, fraud),
  marked alleged or pending. The amount is not needed.
- **Unions formed without recognition:** a new labour-relations level for workers organised without recognition. It is
  neither a recognised union nor `none_shown`.
- **Glassdoor:** use the page for the country of the employer's headquarters, or its .com page if there is none. Never mix
  figures from several country pages.
- **Units of a larger employer** (a federal bureau, a university campus, a hospital in a group): a unit that posts its own jobs
  gets its own answer from its own evidence. The parent's matters count only where the item names the unit.
- **Cases:**
  - Sharp HealthCare: grave rests on the 2021 state fine for staff secretly recording patients (abuse, ruling 1). The death
    suit is listed as alleged. Hidden.
  - TJX: grave for the settled suits over deaths in its stores. Hidden.
  - Teleperformance: grave, alleged, for the moderator's death in Kenya and the allegation of training on child sexual abuse
    material. Hidden.
  - Tetra Tech: the Hunters Point False Claims Act settlement over falsified radiation-safety data stays grave.
  - Anthropic Limited: re-score it on its own UK company's record (item 237).
  - Weatherford: discard the held "writer: test" answer and re-record it under the new process.
- **Refused releases** (the 15 the permission system refused for chained commands): re-review each under the new process,
  then release it as a single command.
- **Implemented as pipeline 9.127.0 (2026-10-27):** the rulings above are code: `add` refuses event units (`helped:`), accolade
  medals (python/item_rules.py) and DPA `criminal_conviction` (the same module); Impact Measurement is not derived from a people
  count; `organising_unrecognised` is a labour level (layer rows at the midpoint of its recognised and Baseline points, clamped to
  the recognised points where Baseline scores higher, so M2 holds; placeholders until a labour refit); the model's DPA matters read
  their item (scorecard.apply_matters). Scopes and the update matrix: PIPELINE_VERSIONS.md 9.127.0; version_scopes.py.

### 10.81 Accolade items by their title, and programme medals that state a count (9.128.1, the coordinator's rulings 3, 2026-10-27)

- **An accolade is the item itself.** An item IS a ranking, award or accreditation when its title names it: "Leapfrog Top Hospital",
  "Healthgrades ... award", "R&D 100 Awards", "Quality Leader Award", "named a top employer", "honored with the Gold Award". A
  grant, aid or payment called an award ("NIA awards $4.6 million", "Student Awards and Financial Aid", "Community Project Funding
  award of $..."), a contract award, a verb ("Taos County awards ...") and "award-winning" in a headline are not accolades. Such an
  item earns no medal (10.80), whatever its category. The rule reads the title, and the lead only with an announcing word.
- **A programme medal needs its count.** A non-default level of Essential Needs, Affordable Access, Customers Empowered or Quality
  of Outcomes cites an item that states a count, an amount or a measured outcome: a number with a unit word (patients, students,
  visits, locations, hospitals, $, %), up to three words apart ("42,431 currently enrolled students", "11 Aurora hospitals", "94% of
  patients"). A year alone, a date, a bare listing (a CMS provider page: "4 of 5 stars") or a programme described with no figure
  earns Baseline. `add` refuses the level and names the medal (hand_score.build, COUNT_MEDALS; item_rules.states_count).
- **Measured:** python/experiments/accolade_2026_10_27 (flags before 1,478, after 1,644 medal citations; 166 new, none dropped) and
  python/experiments/count_medals_2026_10_27 (16,267 programme-medal citations, 7,301 refused, most of them bare listings and
  programme pages with no figure; the sampled refusals that carried a number were addresses, phones or years).
- **Open for the owner:** a page titled "Awards & Recognitions" or "Awards, Highlights and Achievements" on the employer's own site
  counts as an accolade by its title; "Essentia Health recognized for ..." (no award word) does not.

### 10.82 Two Glassdoor employers in one answer (the coordinator, 2026-10-27, from rv-batch8)

The Glassdoor items an answer cites must be one Glassdoor employer: the id in the page's address (`-E855027`, `_IE855027`). Hargrove's
answer cited its own pages (E855027, 223 reviews) and a namesake's (E23122, "Hargrove", 56 reviews, a lower work-life rating), and the
reviewer had to reask it. When two pages are the same employer under two names (CHU LILLE and CHRU de Lille; Parkhill and Parkhill
Smith and Cooper), cite the one with more reviews: two pages give two sets of numbers. A page whose title names the employer but whose
address is another company's profile (Weston Public Schools on a "Palo Alto Staffing" id) is not the employer's. `add` refuses an
answer citing two ids (hand_claim_checks.glassdoor_id_problems).

### 10.83 A review number its source page does not state (the coordinator, 2026-10-27, from rv-batch8)

Each review number on the qol: line is stated by its source item: rate, rec and ceo by nsrc; a sub-rating by subsrc, else nsrc. Boldr's
answer gave five sub-ratings from a Glassdoor page that said "Sign in to unlock all ratings". On the 400 latest answers, 8 stated a
number their source does not (Thrivent's recommend 65% and CEO 73%; Array Technologies' CEO 48% where the page says 47%). A page's
markdown escapes (3\.5) and a split decimal (4 .1) are read as the number. `add` refuses it (hand_claim_checks.qol_number_problems).

### 10.84 Owner rulings of 2026-10-30: subsidiaries, generic names and split keys (the owner's answers to the held-hand questions, 2026-10-30)

Six questions the add checks and the queue could not settle were put to the owner on 2026-10-30; every answer was the recommended option.

- **A subsidiary's matter counts against the parent unless a source says it is legally separate.** A fine against a company whose name holds every word of the employer's name (Valmont (WA) Pty Ltd, an Australian contractor) is counted against Valmont. The add check refuses `affiliate_unproven` or `other_party` for it without a source that says so.
- **Two deaths under the brand's own name count unless a source says the company is separate.** Airgas Doral Inc (2008 stevedore deaths) and So-Cal Airgas (1995 fatality) are counted against Airgas.
- **A grave matter must be cited under the lawsuits, so the harm level can be set.** Valeo's 2006 homicide indictment (its own-searches item) is re-cited as a serious matter under the lawsuits section, and the affiliate death at Valeo Foods UK counts against Valeo unless a source shows it separate.
- **A generic place name covering two cities is split by place, not graded as one.** City of Pasadena is split into `city of pasadena tx` and `city of pasadena ca`. Their lawsuits, deaths and headcounts cannot be attributed to one employer until the split is in place. Until then the key is held out of the queue.
- **An abbreviation covering several named companies is graded as its parent group.** MUFG is graded as Mitsubishi UFJ Financial Group, Inc., and the named subsidiaries count under it. The 1,518 jobs under the bare key `mufg` are not yet re-keyed, so the key stays out of the queue until they are.
- **A generic government name is graded as the federal agency it names.** "Department of Labor" is graded as the U.S. Department of Labor (dol.gov); state labour departments are separate keys.

Still to do (not done yet): the Pasadena split and the MUFG and Department of Labor re-keying move stored jobs, so they go through the name-clash process (data/employer-renames.txt, and a read of the ads before any split). Until then those keys stay out of the queue.

### 10.85 Best-call decisions of 2026-10-30, with no version bump (the owner: decide without asking, do not raise the pipeline version)

- **Valeo and Horace Mann stay queued at the back, unchanged.** Their add checks still refuse the grave matters (Valeo's homicide indictment and affiliate death; Horace Mann's abuse matters naming the school under its full name). The check change is not made yet: it cannot be validated without a worker's evidence session, so it waits for one. They were moved to the back with `to-end`, not dropped.
- **City of Pasadena and Department of Labor are parked out of the queue** (`done ... --dropped`) until each is re-keyed (Pasadena by place; Department of Labor to the U.S. Department of Labor). Parking, not dropping: re-keying restores them.
- **NYC Department of Buildings and Community Health Care Inc were dropped by the close:** a city department grades under its City of New York parent, and the Community Health Care name covers two unrelated organisations.
- **Liberty University and the other handed-off keys** went back to the queue through the hbt16 close (failed slots requeued).
- **No pipeline version bump.** These decisions and the hbt16 close change which keys are queued, not the scoring rules.

### 10.86 Sequoia Hospital, the owner's answers of 2026-10-30

- Item 31's lawsuit names the hospital as a defendant for failing to protect staff from its security guard's abuse: the matter is grave, so Sequoia Hospital's answer is grave and hidden (the owner: "Yes, it names the hospital").
- "Dignity Health Sequoia Hospital dba Sequoia Hospital" is its own legal entity (the owner: "Own legal entity"): graded alone, not under Dignity Health.
- The held answer (hand-2026-10-30-rw1gm8wrtx9ns0a, 1 of 2 approvals) must be re-recorded with these two rulings; it is not released as it stands.

### 10.87 Reviewers may judge a score on the evidence (the owner, 2026-10-30: "Allow judgement")

- The owner ruled that a reviewer, reading the evidence behind a score as a whole, may say a higher or a lower score is better, and correct it
  with `ai_batch.py fix --set` and receipts for the supporting items. This overrides the facts-only rule of 2026-10-14 for the review step only.
- A correction is approved by a second reviewer like any other. It never removes a grave matter or a cited death.
- Recorded in `agent/manual/review_full.md` (manual 2.30.0) and `scoringPipeline.md` 8a. It is a process rule for reviewers; it does not change the scoring formulas.

### 10.88 Deaths in a county-run facility or service count against the county (the owner, 2026-10-30)

- **Arlington County (Virginia):** a death in the county jail that the Sheriff's Office runs counts against the county as a grave matter, even though the suit and the settlement name the sheriff and the medical provider. The answer (hand-2026-10-30-rwou66hmvamdvm) stays held; its grave mark stands.
- **Monroe County (Florida):** a 2016 suit over an EMS death (item 54) counts against the county, though it gives no place and the EMS runs through Fire Rescue. Under the any-death rule this hides the employer. The held answer (hand-2026-10-30-rwyglhg6o1buf1) must be re-reviewed under this ruling.
- Recorded as an owner ruling; the rule is that a county-run death counts when the county runs the facility or service, even where the named defendants are its agencies or contractors.

### 10.89 A group's operating subsidiaries are graded under the group when the group is the employer (the owner, 2026-10-30)

- **Gilbane:** the owner ruled the key grades the group, Gilbane, Inc. The grave Philadelphia excavation death and the subsidiary's legal matters count against the group, and the group's staff figure applies. The held answer (hand-2026-10-30-rw16ct562dtbvk8) must be re-reviewed under this ruling before release.

### 10.90 A parent's grave finding counts against its subsidiary's key (the owner, 2026-10-30)

- **SeaWorld Parks & Entertainment:** the grave finding (item 300) names SeaWorld Entertainment, Inc., the parent, and it counts against this subsidiary's key, as with the Gilbane group ruling (10.89). The held answer (hand-2026-10-30-…, SeaWorld) must be re-reviewed under this ruling.
