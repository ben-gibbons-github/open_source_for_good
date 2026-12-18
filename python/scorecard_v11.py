"""Scorecard v11 (candidate; the owner's redesign, 2026-10-07): Impact scored for measured outcomes, not for what an employer
says about itself.

The owner: "Right now, we score for what the companies says instead of measurable outcomes... We're looking for hard
documented evidence analysis, not 'vibes'". And, on my questions: medals only (Baseline 0, Bronze to Titanium on counted
evidence, only Environment and Safety subtract); "final impact floor score 65 for employers that have no harm in their
portfolio. A typical business with nothing special should just get a basic score. The idea is to use as much evidence
based evaluation as possible to lift up the scores of exceptional companies. It's also alright to use things the companies
says as long as the company is talking about concrete products, metrics, or decisions, not vague 'goals or buzzwords'".

- Impact = BASE + the medal points of its categories - the points its harms take (impact_score below), from 10 to 100.
  Removed (the owner's list): Area of Impact, Cause, Mission Focus, Mission & Purpose, Impact Delivery, Depth of Need,
  Life-Changing Potential, Systemic Reach, Impact Track Record, Impact Story, Long-Term Potential, Approach, Harm Reduced
  (folded into Safety & Harm Reduction). Kept: Reach, Impact Measurement, Customers Empowered (the main category for
  schools, training and job programmes). Renamed: Safety of Those Served -> Safety & Harm Reduction (Gold and below kept,
  Platinum and Titanium for harm reduction); Environmental & Social Footprint -> Environmental Stewardship & Climate Action.
- Org Health: Openness -> Governance Transparency & Ethical Oversight; Executive Compensation & Pay Equity added; This
  Posting and Pay Model no longer scored (a cited scam or pay-to-work answer hides the employer, 8.56.0).
- Quality of Life: Economic Resilience & Worker Ownership added.
- A weapons, gambling, crypto, predatory-lending or surveillance business (Area of Impact's old harmful levels) is asked as
  `harmful_business`: not a category; it hides the employer on the live site, as before, and its Impact medals don't count.

Every medal has a counted threshold (THRESHOLDS below: the prompt's level definitions and the tray's text). What counts as
evidence (EVIDENCE_RULE): what an outside source reports, or what the employer states about a concrete programme, product,
number or decision; never a goal, pledge, value or slogan.
"""
from __future__ import annotations

from pathlib import Path

import medal_steps  # noqa: E402  (half-step levels of figure-set medals, 9.90.0)

# The switch for the whole pipeline (the owner's go-ahead for the full re-ask): the batch runner's impact call
# (ai_batch.IMPACT_CALL), the tier call's v11 set (top_tiers), and the export (export_scorecard: scorecard v11, the v11 main
# prompt). On since 2026-10-07; off, v10 would be live again (its files: server/prompts/company_ai_v10/).
ADOPTED = True   # the owner's go-ahead for the full re-ask, 2026-10-07: v11 is the live scorecard

MEDALS = ('bronze', 'silver', 'gold', 'platinum', 'titanium')
NONE_FOUND = 'none_found'
# Impact: an employer with no harm and nothing special scores BASE; each medal adds its points.
BASE = 65
# Bronze is worth little: a big employer collects Bronzes from routine disclosures (the labelled set, 2026-10-07).
POINTS = {'bronze': 0.5, 'silver': 1.5, 'gold': 3, 'platinum': 5, 'titanium': 8}
SCORE_RANGE = (10, 100)
# Impact's re-balance (the owner's 8.46.0 rule: one rank shows one number in every score): [x, y] knots, straight lines between,
# applied after the range. 9.4.0 (2026-10-08), fitted on the full re-ask's 1,451 v11 scorecards: 65 and below stay; each raw
# value above is sent to the mean of Org Health's and Quality of Life's numbers at its mid-rank (its employers share a run of
# ranks: Impact sits on a half-point grid), knots kept at round raw values so a raw point above 65 shows as 0.6-2.8 points
# (experiments/2026-10-08_impact_stretch.ipynb). v11 had compressed the top: 82 at the 99th percentile, now 90.
# 9.12.0 (the owner's "re-balance all the scores" once the experiments were done; python/rebalance.py,
# experiments/2026-10-08_rebalance_final.ipynb): fitted again the same way, but on the employers the live site shows (no red
# flag), as 8.46.0 fitted the other two: 9.4.0's fit on every employer had left Impact's upper half about 4 points under
# Org Health and Quality of Life on the live site (75th percentile 69.3 against 73.2).
# 9.13.0 (the size reading, Impact's category weights and the size-aware hiding): fitted again by rebalance.py on the employers
# the live site now lists (1,357 of 1,459 published, against 749 before).
IMPACT_REBALANCE = [[0, 0.0], [65.0, 65.0], [66, 69.1], [68, 73.9], [70, 76.0], [73, 78.4], [77, 81.6], [82, 85.6], [100, 100.0]]
# Org Health's and Quality of Life's re-balance under v11 (9.12.0; before it v10's, 8.46.0's knots fitted on v10's answers):
# their raw 10th, 25th, 50th, 75th, 90th and 97th percentiles on the live site's employers, each sent to the shown scores'
# average there (below the median, these two's alone: Impact's 65 there is by design), 0 and 100 staying (python/rebalance.py).
# 9.13.0: fitted again on the employers the live site now lists, as IMPACT_REBALANCE.
SIDE_REBALANCE = {'audit': [[0, 0.0], [41.56, 56.04], [52.13, 63.6], [60.4, 67.85], [65.79, 74.92], [70.62, 83.09], [75.68, 88.54], [100, 100.0]],
                  'qualityOfLife': [[0, 0.0], [55.54, 56.04], [58.78, 63.6], [65.29, 67.85], [72.86, 74.92], [80.24, 83.09], [86.43, 88.54], [100, 100.0]]}
# Org Health's and Quality of Life's new categories: shown points per medal (added to those scores' fitted points).
SIDE_POINTS = {'bronze': 1, 'silver': 2, 'gold': 3, 'platinum': 4, 'titanium': 5}

# 9.13.0 (the owner's goal, 2026-10-09: "get our evidence based pipeline to score as close as possible to the vibe pool";
# "adjust score / medal / category weights"; experiments/2026-10-09_vibe_aligned_version.ipynb). Each Impact category's
# medal points are its ladder (POINTS) times its weight, fitted to the vibe grades' impact on the tuning pool (771 employers):
# least squares pulled toward 1 (today) by a ridge penalty, every weight kept at a quarter of the average or more, the
# average weight 1, and Investment in Future Impact (the startups' category, 9.10.0: small companies gain through added
# categories) at 1 or more. What the vibes reward is what an employer does for people (civic infrastructure, research,
# essential needs, giving, human rights); how it runs itself (accessibility, inclusive hiring, its reach as a count) counts
# little beside it. Cross-validated rank agreement with the vibes' impact 0.66-0.69, against 0.52 before.
CATEGORY_WEIGHTS = {'essential_needs': 1.48, 'serving_vulnerable': 0.51, 'customers_empowered': 0.62, 'human_rights': 1.22,
                    'research_innovation': 2.36, 'inclusive_workforce': 0.23, 'accessibility': 0.23, 'tech_safety': 0.67,
                    'philanthropy': 1.5, 'ethical_supply_chain': 1.0, 'civic_infrastructure': 2.52, 'reach': 0.23,
                    'impact_measurement': 0.81, 'future_impact': 1.0, 'advocacy_impact': 1.22,
                    'nature_protected': 1.22, 'culture_access': 1.22, 'quality_outcomes': 1.22, 'affordable_access': 1.22,
                    'climate_solutions': 1.22, 'donation_transplant': 1.22}

# 9.15.0 (the owner's goal, re-issued 2026-10-09: rank agreement with the vibe pool above 0.85, checked on a hidden half;
# experiments/2026-10-09_vibe_085.ipynb). Every employer of the pool was graded again after reading its published summaries
# (vibe_informed_2026_10_09.py), and the scorecard is fitted to those informed grades on the shown half only. Impact's level
# points, every level of every question at once, under two constraints: a better level never earns less than a worse one,
# and Safety's and the environment's `none_found` stay 0 (a shift within a question changes no ranking). They replace the
# ladder times CATEGORY_WEIGHTS, and for Safety and the environment the size reading too (the fit read every size alike).
# Least squares on the informed Impact grades, pulled toward 9.14.0's points (ridge 30). What moved: civic infrastructure,
# research, essential needs and future impact keep most; Reach (a count, often of staff) and Impact Measurement earn little
# at the top; harm to the people it serves takes 7.9 when systemic (20 before, 3 for a large employer). Where the fit tied two
# levels, the higher earns 0.1 more (a higher medal never shows fewer points in the tray, ScoringLock.test.ts).
LEVEL_POINTS = {
    'essential_needs': {'bronze': 3.64, 'silver': 6.09, 'gold': 6.19, 'platinum': 7.6, 'titanium': 11.66},
    'serving_vulnerable': {'bronze': 2.47, 'silver': 3.6, 'gold': 3.98, 'platinum': 5.24, 'titanium': 7.03},
    'customers_empowered': {'bronze': 0.14, 'silver': 0.24, 'gold': 0.34, 'platinum': 1.53, 'titanium': 3.39},
    'human_rights': {'bronze': 0.38, 'silver': 2.2, 'gold': 4.17, 'platinum': 6.61, 'titanium': 10.27},
    'research_innovation': {'bronze': 3.81, 'silver': 4.45, 'gold': 6.36, 'platinum': 10.16, 'titanium': 16.88},
    'inclusive_workforce': {'bronze': 0.1, 'silver': 0.2, 'gold': 0.34, 'platinum': 0.8, 'titanium': 1.5},   # 9.35.0: Inclusion & Accessibility keeps these
    'accessibility': {'bronze': 0.2, 'silver': 0.3, 'gold': 0.4, 'platinum': 0.66, 'titanium': 1.35},
    'tech_safety': {'bronze': 0.1, 'silver': 1.37, 'gold': 2.38, 'platinum': 3.72, 'titanium': 5.73},
    'philanthropy': {'bronze': 0.13, 'silver': 1.8, 'gold': 6.09, 'platinum': 8.72, 'titanium': 13.23},
    'ethical_supply_chain': {'bronze': 0.8, 'silver': 1.8, 'gold': 3.0, 'platinum': 4.72, 'titanium': 7.72},
    'civic_infrastructure': {'bronze': 4.1, 'silver': 7.9, 'gold': 11.82, 'platinum': 16.6, 'titanium': 24.15},
    'reach': {'bronze': 1.01, 'silver': 1.83, 'gold': 2.58, 'platinum': 3.31, 'titanium': 3.41},
    'impact_measurement': {'bronze': 2.39, 'silver': 2.72, 'gold': 3.21, 'platinum': 5.34, 'titanium': 7.77},
    'future_impact': {'bronze': 2.31, 'silver': 5.11, 'gold': 7.31, 'platinum': 9.97, 'titanium': 12.97},
    # 9.32.0: Human Rights & Civil Access's points, until this category's own can be fitted (see CATEGORIES).
    'advocacy_impact': {'bronze': 0.38, 'silver': 2.2, 'gold': 4.17, 'platinum': 6.61, 'titanium': 10.27},
    # 9.33.0, as advocacy_impact; 9.90.0's half-steps and Diamond as climate_solutions'.
    'nature_protected': {'bronze': 0.38, 'bronze_2': 1.29, 'silver': 2.2, 'silver_2': 3.19, 'gold': 4.17, 'gold_2': 5.39,
                         'platinum': 6.61, 'platinum_2': 8.44, 'titanium': 10.27, 'titanium_2': 12.1, 'diamond': 13.93},
    'culture_access': {'bronze': 0.38, 'silver': 2.2, 'gold': 4.17, 'platinum': 6.61, 'titanium': 10.27},   # 9.33.0, as advocacy_impact
    # 9.34.0, as advocacy_impact (placeholders until enough answers hold them to fit their own).
    'quality_outcomes': {'bronze': 0.38, 'silver': 2.2, 'gold': 4.17, 'platinum': 6.61, 'titanium': 10.27},
    'affordable_access': {'bronze': 0.38, 'silver': 2.2, 'gold': 4.17, 'platinum': 6.61, 'titanium': 10.27},
    # 9.90.0 (the owner, 2026-10-20: half-steps and Diamond): the metals keep their points; a step 2 lies halfway to the next
    # metal, Diamond one Titanium step above it (placeholders, before the fit: python/experiments/2026-10-20_climate_check.ipynb).
    'climate_solutions': {'bronze': 0.38, 'bronze_2': 1.29, 'silver': 2.2, 'silver_2': 3.19, 'gold': 4.17, 'gold_2': 5.39,
                          'platinum': 6.61, 'platinum_2': 8.44, 'titanium': 10.27, 'titanium_2': 12.1, 'diamond': 13.93},
    'donation_transplant': {'bronze': 0.38, 'silver': 2.2, 'gold': 4.17, 'platinum': 6.61, 'titanium': 10.27},
    'harm_to_people_served': {'leads_harm_reduction': 6.9, 'reduces_harm': 4.33, 'none_found': 0.0, 'isolated': -0.1, 'serious': -1.46,
                              'systemic': -7.89},
    'environment': {'climate_leader': 3.77, 'stewardship': 1.54, 'none_found': 0.0, 'minor': -1.84, 'significant': -3.42, 'major': -9.37,
                    'severe': -9.37},
}
# 9.15.0: Quality of Life's fitted weights times these (the same multiplier at every size), from a coordinate search on the
# shown half against the informed grades (each weight x 0, 0.5, 1, 1.5 or 2): staff's overall rating and recommendation
# count more, the work-life-balance answer half, and the management rating, flexible hours and Great Place to Work less or
# not at all. Pay, pay transparency and benefits keep their weight (the search had zeroed them; the owner's pay rules make
# them part of Quality of Life, and keeping them costs nothing in agreement: hidden half 0.760 against 0.759).
# 9.16.0: Org Health's multipliers from the same search (operating history out, governance half, legal pattern and leadership
# half again) went: on a third set no fit had seen (every published employer outside the pool) and on the pool widened with
# half of it, Org Health agreed less with them (third set 0.63 -> 0.47; the wider hidden half 0.49 -> 0.38, overall
# 0.679 -> 0.711 without them). Employers with little on record are what they misread: operating history and governance are
# what tell them from established ones (experiments/2026-10-09_vibe_expanded.ipynb).
# 9.17.0: the work-life-balance answer back to its full weight, and a staff rating counted from fewer reviews
# (REVIEW_PRIOR_REVIEWS: a rating from n reviews counts n / (n + 5) of its distance from the ordinary 3.5, was n / (n + 20)),
# from the same search on the wider shown half (the pool and half the third set) against the informed overall grade
# (experiments/2026-10-09_vibe_qol_wider.ipynb). Searched against Quality of Life's own grade instead, it agreed far better
# but moved employers with no staff reviews against the rest, and the overall agreed less; not taken.
FEATURE_SCALES = {'qualityOfLife': {'work_life_balance': 1.0, 'review_rating': 2.0, 'rating_management': 0.0, 'recommend_pct': 1.5,
                                    'tag:flexible_hours': 0.0, 'tag:great_place_to_work': 0.5}}
REVIEW_PRIOR_REVIEWS = 5

# 9.13.0, the size reading: a big employer collects lawsuits, settlements, regulators' findings, recalls, breaches and
# safety citations by its size alone (66% of large employers answered a `serious` legal matter); the vibes read them against
# its size. SIZE_T: the share of an exposure answer's shortfall and red flag that counts (scorecard.SIZE_TEMPER was 0.5 and
# 0.875); SIZE_TEMPERED_MORE: exposure levels tempered besides scorecard.SIZE_TEMPERED's (a severe legal matter, serious
# worker-protection findings, recalls and regulator warnings, serious safety concerns). LARGE_READING: for 1,000+ staff only,
# a legal matter's seriousness factors (negligence, a business dispute and a technical matter weigh half what they did;
# deliberate wrongdoing and grave matters as before), the fitted weights of Org Health's and Quality of Life's question
# groups and their red flags' takes (a coordinate search on the tuning pool, each question keeping at least half its weight),
# and Impact's deductions for harm to the people it serves and to the environment (a fossil-fuel business, `severe`, aside).
SIZE_T = {'large_1000_plus': 0.15, 'medium_100_to_999': 0.4}
SIZE_TEMPERED_MORE = {'legal_severity': ['severe'], 'worker_protection': ['serious'], 'product_service_health': ['serious_problems'],
                      'physical_safety': ['serious_concerns']}
LARGE = 'large_1000_plus'
LARGE_READING = {
    'gravity': {'harm_to_people': 0.5, 'business_dispute': 0.25, 'technical': 0.125},
    'weights': {'audit': {'financial_health': 0.5, 'governance': 1.5, 'operating_history': 2, 'worker_protection': 0.5,
                          'third_party_auditing': 2},
                'qualityOfLife': {'benefits': 2, 'ceo_approval_pct': 2, 'complaint_themes': 0.5, 'overall_sentiment': 2,
                                  'physical_safety': 0.5, 'praise_themes': 0.5, 'career_growth': 0.5, 'job_freedom': 0.5,
                                  'recommend_pct': 2}},
    'takes': {'serious legal matter reported': 0.0, 'recurring legal matters reported': 1.5,
              'major recalls or regulator warnings reported': 3.375, 'poor treatment of staff reported': 0.0},
    'harm': {'harm_to_people_served': 0.15, 'environment': 0.3},
    # 9.14.0: their top levels at half (climate leader, stewardship, reduces or leads harm reduction): at a big employer they
    # are mostly its own operations' targets and programmes (DXC's verified emissions cut, a distiller's responsible-drinking
    # programme), which the vibes don't count as what it does (Impact agreement 0.669 -> 0.681 on the tuning pool, the climate
    # set's 0.655 -> 0.668).
    'top': {'harm_to_people_served': 0.5, 'environment': 0.5},
}


# 9.14.0 (the owner, 2026-10-09: "combine [the employer categories] with the main call so there's no second pass & every
# employer gets categorized"; and the goal of matching the vibe pool): what kind of organisation it is, asked in the main
# call with the item it rests on, from the evidence that describes it. Each type is a level of a medal question in Impact
# ("What It Does"): a mission type adds its points (fitted on the tuning pool to the vibes' impact, cross-validated 0.669 ->
# 0.758; experiments/2026-10-09_vibe_aligned_version.ipynb), an ordinary one adds nothing; a harmful business voids them as
# it voids every medal. A fossil-fuel, gambling, crypto, military or high-cost lending business hides the employer (live_site,
# RedFlagHiding.ts), and the site's "for good" categories come from the type (TYPE_CATEGORIES), where a separate
# classification pass set them.
ORG_TYPE_KEY = 'organisation_type'
ORG_TYPES = [
    ('hospital_or_health_system', 'runs hospitals or a health system (a medical centre, an integrated system, an academic medical centre)'),
    ('childrens_hospital', 'a hospital or health system for children'),
    ('community_health_or_clinic', 'community health centres, clinics or physician groups serving the public (FQHCs, urgent care, specialty practices)'),
    ('senior_or_long_term_care', 'nursing homes, senior living, assisted living'),
    ('home_or_disability_care', 'home care, hospice, disability services, behavioural or addiction treatment, autism therapy'),
    ('mental_health_services', 'mental-health care or crisis services'),
    ('pharma_or_biotech', 'develops or makes medicines, vaccines, cell or gene therapies, diagnostics'),
    ('medical_devices', 'makes medical devices or health technology products'),
    ('health_insurer_or_benefits', 'health insurance, health plans, pharmacy benefits'),
    ('health_tech_or_services', 'software or services for health care providers and patients'),
    ('university_or_college', 'a university, college or community college'),
    ('school_or_district', 'a school, school district or charter network'),
    ('childcare_or_early_education', 'childcare, preschool, early education, tutoring'),
    ('government_or_public_agency', 'a government, public agency, city, county, state, regulator or public authority (not a military force)'),
    ('military_or_defence', 'a military force; a defence or intelligence contractor whose largest line of work is for the military or intelligence '
                            'agencies (weapons, defence electronics and vehicles, military IT and services); or a maker of firearms or ammunition'),
    ('human_services_nonprofit', 'a charity or nonprofit providing social services, relief, housing, food or community programmes'),
    ('international_aid_or_human_rights', "international aid or development, refugee services, human-rights work or veterans' services"),
    ('conservation_or_animal_welfare', 'a conservation, environmental or animal-welfare organisation (zoos and land trusts included)'),
    ('research_institute', 'a research institute, laboratory, observatory or science body'),
    ('religious_organisation', 'a church, ministry or faith-based organisation whose main work is religious'),
    ('climate_or_clean_energy', 'renewable or carbon-free power, energy storage, electric transport, recycling, carbon removal, climate software'),
    ('utility', 'an electric, gas or water utility, or a public power or transmission company'),
    ('fossil_fuels', 'extracts, refines, pipes, wholesales or distributes oil, gas, coal or propane, or supplies their extraction '
                     '(oilfield services and equipment, building refineries); not a convenience-store chain that also sells fuel'),
    ('mining_or_metals', 'mines metals, minerals, stone or aggregates, or contracts to mines (coal mining is `fossil_fuels`)'),
    # 9.71.0 (the owner, 2026-10-17: "add a new type of 'What It Does': 'fundraising platform for public benifit / nonprofit /
    # healthtech / renewables/ etc'"): an organisation whose main work is moving donors' money to causes it doesn't run.
    ('fundraising_or_giving_platform', 'a fundraising or giving platform for public-benefit causes: online donation, fundraising or '
                                       'payment tools for charities and nonprofits, donor-advised fund sponsors and giving platforms, '
                                       'workplace giving, or crowdfunding for public benefit or people in need (not a charity raising '
                                       'money for its own work, nor a foundation giving its own endowment)'),
    ('community_finance', 'a credit union, community development lender (CDFI), microfinance or other finance for people banks underserve'),
    ('bank_or_credit_union', 'a bank (a credit union or community lender is `community_finance`)'),
    ('insurer', 'an insurer (not mainly health) or insurance broker'),
    ('investment_or_financial_services', 'asset management, private equity, trading, brokerage, payments or other financial services'),
    ('high_cost_lending', 'payday, pawn, car-title or high-interest instalment loans, or rent-to-own, as its main business'),
    ('consumer_lending', 'mortgages, or consumer or small-business loans and credit that are not high-cost, as its main business'),
    ('gambling', 'casinos (a resort whose gaming is a large part of its revenue included), betting, lotteries or gaming machines, '
                 'or betting data and technology sold to gambling operators'),
    ('crypto', 'cryptocurrency, blockchain or digital-asset businesses'),
    ('retail_or_grocery', 'shops, supermarkets, e-commerce or convenience stores'),
    ('restaurants_or_food_service', 'restaurants, cafés, catering or food service'),
    ('hospitality_or_travel', 'hotels, resorts, travel, cruise or leisure venues'),
    ('consumer_products', 'makes consumer goods (food and drink, clothing, cosmetics, household products)'),
    ('alcohol_tobacco_or_cannabis', 'alcohol, tobacco, vaping or cannabis'),
    ('software_or_internet', 'software, internet services, apps, AI or data products'),
    ('it_services_or_consulting', 'IT services, outsourcing, management consulting'),
    ('professional_services', 'law, accounting, engineering design, architecture or other professional firms'),
    ('staffing_or_recruiting', 'staffing, recruiting, temp agencies, PEOs'),
    ('manufacturing_or_industrial', 'makes industrial goods, machinery, chemicals, materials, vehicles or electronics'),
    ('construction_or_real_estate', 'construction, property development, property management or real estate'),
    ('logistics_or_transport', 'freight, delivery, warehousing, airlines, transit or transport services'),
    ('media_or_entertainment', 'news, publishing, broadcasting, games, sport or entertainment'),
    ('telecom', 'telecom, internet or cable providers'),
    ('business_services', 'other services to businesses (facilities, security, cleaning, marketing, call centres)'),
    # 9.100.0 (the owner, 2026-10-22: "find the 'other' employers and build new classes for them"): four types for most of
    # what `other` held (museums and libraries, advocacy groups, education services, professional bodies and unions), each
    # with its own question (product_kinds) and no type points of its own until 30 graded employers can fit them.
    ('museum_library_or_heritage', 'a museum, gallery, science or children\'s museum, library, archive (digital included), historic site '
                                   'or heritage body that opens collections or heritage to the public (a library or museum a government '
                                   'runs as one of its departments is `government_or_public_agency`; zoos and botanical gardens are '
                                   '`conservation_or_animal_welfare`; theatres, orchestras and opera houses `media_or_entertainment`)'),
    ('education_services', 'education work that is not itself a school, college or tutor: exams and assessment, admissions and '
                           'matching services, curricula and learning materials, teacher training and school improvement, study '
                           'abroad and exchange programmes (tutoring, test preparation and courses taught to learners are '
                           '`school_or_district`)'),
    ('advocacy_or_policy', 'an advocacy, campaigning, organising, legal-advocacy or policy-research organisation working to change '
                           'laws, policies or practices: a think tank, watchdog, consumer organisation, voter, worker or community '
                           'organising group (one whose cause is the environment is `conservation_or_animal_welfare`; human '
                           'rights, civil liberties or refugees `international_aid_or_human_rights`)'),
    ('membership_or_professional_body', 'a professional, learned or trade association, an association of institutions, a labour union, '
                                        'or a standards, accreditation or certification body, whose main work serves its members or '
                                        'its field (journals, conferences, training, standards, representation)'),
    # 9.109.0 (the owner's rule of 2026-10-22: never `other`, a poor fit means a new type is needed; workers reported
    # ambulance and rescue services fitting no type, and the EMS row had put them under health technology and services):
    # emergency medical, ambulance and rescue services, in the care group, with its own question (product_kinds).
    ('emergency_medical_or_rescue_services', 'an emergency medical, ambulance or rescue service: ground or air ambulance and '
                                             'paramedic services, emergency medical (911/112) dispatch, mountain, sea and '
                                             'other search-and-rescue services, first-aid and patient-transport services (a '
                                             'fire department, or a government\'s general 911 or emergency-management office, '
                                             'is `government_or_public_agency`; a hospital running ambulances among its '
                                             'services stays a hospital)'),
    ('other', 'none of these'),
]
# Raw Impact points per type (fitted, rounded; 0 for every type not listed). Community finance rests on one employer of the
# tuning pool (Desjardins), so its points stay near zero until more are graded.
# 9.15.0: re-fitted with the other Impact levels (LEVEL_POINTS) to the informed grades on the shown half; utilities' points went.
# 9.17.0: every type's points fitted again, with Ownership's, to the informed OVERALL grade on the wider shown half (the pool and
# half the third set; least squares through the re-balance's slope at each employer's raw Impact, ridge-pulled toward 9.16.0's,
# none below 0). The overall grade leans on what an employer does harder than Impact's own grade showed: clean energy and
# medical devices gain, senior care loses some, and ordinary lines of work earn a little for the first time (making goods,
# shops, professional firms, building, software, transport, staffing, IT services), which the owner allowed on 2026-10-09 ("it's
# ok to reverse this rule! As long as we stay evidence based, ethical, and we don't say negative things about companies in the
# medals"): the rule had been that a typical business with nothing special shows Impact's basic score. The hidden types,
# alcohol and tobacco and `other` were held at 0. Wider hidden half 0.742 -> 0.756 (weighted, with the Quality of Life step
# above; experiments/2026-10-09_vibe_small_steps.ipynb, 2026-10-09_vibe_9_17_candidate.ipynb).
TYPE_POINTS = {'climate_or_clean_energy': 17.9, 'childrens_hospital': 14.9, 'hospital_or_health_system': 13.1, 'medical_devices': 12.8,
               'government_or_public_agency': 10.8, 'pharma_or_biotech': 10.4, 'human_services_nonprofit': 9.8, 'home_or_disability_care': 9.7,
               'university_or_college': 9.6, 'conservation_or_animal_welfare': 9.0, 'international_aid_or_human_rights': 8.6,
               'community_health_or_clinic': 7.7, 'health_tech_or_services': 7.2, 'mental_health_services': 7.1, 'school_or_district': 6.4,
               'childcare_or_early_education': 5.2, 'senior_or_long_term_care': 4.6, 'manufacturing_or_industrial': 3.8, 'research_institute': 3.2,
               'community_finance': 2.1, 'retail_or_grocery': 2.1, 'professional_services': 1.7, 'construction_or_real_estate': 1.5,
               'software_or_internet': 1.0, 'logistics_or_transport': 0.9, 'staffing_or_recruiting': 0.6, 'it_services_or_consulting': 0.3,
               'health_insurer_or_benefits': 0.2,
               # 9.71.0, a prior until graded employers can fit it: the mean of software's 1.0 and health technology and services'
               # 7.2 (software or services whose customers are a mission sector), the money it moves counted by Philanthropy.
               'fundraising_or_giving_platform': 4.1,
               # 9.109.0, a prior until graded employers can fit it: health technology and services' 7.2, the type whose
               # EMS row scored ambulance and rescue services until they had their own (howToGradeEvidenceBased 4.1).
               'emergency_medical_or_rescue_services': 7.2}
HIDE_TYPES = ['crypto', 'gambling', 'fossil_fuels', 'military_or_defence', 'high_cost_lending']
# The site's "for good" categories (server EmployerImpactCategory.ts labels) by type.
HEALTH, EDUCATION, SOCIAL, CLIMATE_CAT = 'Health, MedTech & Mental Care', 'Education, Skills & Opportunity', 'Social Safety, Housing & Community', 'Climate, Energy & Animal Welfare'
TYPE_CATEGORIES = {**{t: [HEALTH] for t in ('hospital_or_health_system', 'childrens_hospital', 'community_health_or_clinic', 'senior_or_long_term_care',
                                             'mental_health_services', 'pharma_or_biotech', 'medical_devices', 'health_tech_or_services',
                                             'emergency_medical_or_rescue_services')},   # 9.109.0: EMS joins Health
                   'home_or_disability_care': ['Disability & Accessibility', HEALTH],
                   **{t: [EDUCATION] for t in ('university_or_college', 'school_or_district', 'childcare_or_early_education', 'research_institute')},
                   **{t: [SOCIAL] for t in ('human_services_nonprofit', 'government_or_public_agency')},
                   'international_aid_or_human_rights': ['Veterans, Human Rights & Global Aid'],
                   **{t: [CLIMATE_CAT] for t in ('climate_or_clean_energy', 'conservation_or_animal_welfare')},
                   'community_finance': ['Impact Finance & Economic Inclusion'],
                   'fundraising_or_giving_platform': ['Impact Finance & Economic Inclusion'],
                   # 9.100.0: education work that is not a school, and museums, libraries and archives open to the public.
                   **{t: [EDUCATION] for t in ('education_services', 'museum_library_or_heritage')}}
# How the tray names each type (what it does, in its own words).
TYPE_SHOWN = {name: definition[0].upper() + definition[1:] for name, definition in ORG_TYPES}
ORG_TYPE_LABEL = 'What It Does'
ORG_TYPE_ASK = ("What kind of organisation it is: the one type its main line of work is in (by revenue or staff), from the evidence "
                "that describes it (what the employer is, its public records and filings). Cite the item that shows it.")


# 9.14.0: how the employer is owned, asked in the main call with the item that shows it (a filing, a register, its own
# description). An Org Health medal, "Ownership": a structure answerable to a mission, the public, its members or its
# employees adds points after the re-balance (as Executive Compensation's do), fitted to the vibes' org grade on the tuning
# pool's shown scores (Org Health agreement 0.47 -> 0.60, sealed half 0.26 -> 0.41); a privately held or listed company adds
# nothing, so no structure takes anything away.
# 9.17.0: the four structures' points fitted again with the types' (TYPE_POINTS), to the informed overall grade on the wider
# shown half; a privately held or listed company, or no evidence of either, still adds nothing.
OWNERSHIP_KEY = 'ownership_structure'
OWNERSHIPS = [
    ('nonprofit_or_charity', 'a nonprofit or charity (a registered charity, a 501(c)(3), a foundation-owned or mission-locked organisation)'),
    ('public_or_government', 'a public body: owned by a government (a public agency, a public hospital, a state university, a state-owned company)'),
    ('employee_owned', 'owned mostly by its employees (an ESOP or employee trust)'),
    ('cooperative_or_mutual', 'a cooperative or a mutual, owned by its members or customers (a credit union, a mutual insurer, a co-op)'),
    ('private_company', 'a privately held company (owned by its founders, a family or private equity)'),
    ('public_company', 'a company whose shares trade on a stock exchange, or a subsidiary of one'),
    ('unknown', 'no evidence item shows how it is owned'),
]
OWNERSHIP_POINTS = {'nonprofit_or_charity': 20.4, 'public_or_government': 10.1, 'employee_owned': 5.2, 'cooperative_or_mutual': 4.2}
OWNERSHIP_LABEL = 'Ownership'
OWNERSHIP_ASK = ('How it is owned, from the evidence that describes it (what the employer is, its filings and registers). Cite the item '
                 'that shows it; `unknown` when none does.')


def ownership_question():
    """Ownership as an Org Health medal question: every structure a level (best first)."""
    levels = sorted(((name, OWNERSHIP_POINTS.get(name, 0.0), definition) for name, definition in OWNERSHIPS), key=lambda level: -level[1])
    return {'key': OWNERSHIP_KEY, 'owner': 'audit', 'label': OWNERSHIP_LABEL, 'ask': OWNERSHIP_ASK,
            'levels': [{'name': name, 'points': points, 'medal': type_medal(points), 'shown': definition[0].upper() + definition[1:],
                        'takes': definition[0].upper() + definition[1:] + '.'} for name, points, definition in levels]
            + [{'name': NONE_FOUND, 'points': 0, 'medal': 0, 'shown': 'Baseline', 'takes': 'Not asked yet.'}]}


def type_medal(points):
    """The medal a type's points show as (Baseline to Titanium, by their size)."""
    return 0 if points <= 0 else 1 if points < 3 else 2 if points < 6 else 3 if points < 9 else 4 if points < 12 else 5


def org_type_question():
    """The organisation type as a medal question of Impact: every type a level (best first), and nothing found."""
    levels = sorted(((name, TYPE_POINTS.get(name, 0.0), definition) for name, definition in ORG_TYPES), key=lambda level: -level[1])
    return {'key': ORG_TYPE_KEY, 'owner': 'impact', 'label': ORG_TYPE_LABEL, 'ask': ORG_TYPE_ASK,
            'levels': [{'name': name, 'points': points, 'medal': type_medal(points), 'shown': TYPE_SHOWN[name], 'takes': definition[0].upper() + definition[1:] + '.'}
                       for name, points, definition in levels]
            + [{'name': NONE_FOUND, 'points': 0, 'medal': 0, 'shown': 'Baseline', 'takes': 'Not asked yet, or no evidence item showed it.'}]}


def harm_scale(key, level, size=None):
    """How much of a Safety or environment level's (negative) points count for an employer of this size."""
    if size == LARGE and level != 'severe':
        return LARGE_READING['harm'].get(key, 1.0)
    return 1.0


def top_scale(key, size=None):
    """How much of a Safety or environment top level's (positive) points count for an employer of this size."""
    return LARGE_READING['top'].get(key, 1.0) if size == LARGE else 1.0

# 9.90.0 (the owner, 2026-10-20): the figure-set medals' levels in half-steps, each level's threshold from its ladder's lines
# (medal_steps.LADDERS): verified at the line, its own report one full level lower, the better of absolute and per staff.
_STEP_LEAD = {'climate_solutions': 'Climate or environmental harm prevented', 'nature_protected': 'Nature or animals protected'}
_STEP_EXTRA = {
    ('climate_solutions', 'bronze'): '; or any named climate or environmental product, project or service of its own in use '
                                     'with a counted result (MW, MWh, tonnes, homes, vehicles, chargers)',
    ('nature_protected', 'bronze'): '; or any named conservation, restoration, rescue or clean-up programme it runs with a '
                                    'counted result (acres, miles, animals, trees planted and surviving, tonnes removed)',
    ('nature_protected', 'platinum'): "; or, by an outside source, a species' recovery credited to it",
    ('nature_protected', 'titanium'): '; or a species brought back from near extinction and credited to it, with an '
                                      'independent evaluation',
}


def stepped_levels(question):
    """[(level, shown, takes)] best first, for a question medal_steps steps: Diamond, Titanium 2, ..., Bronze 1."""
    ladder = medal_steps.LADDERS[question]
    rows = []
    for i, level in enumerate(medal_steps.STEPS):
        main = next(iter(ladder))
        unit, lines = ladder[main]
        shown = f'{_STEP_LEAD[question]}: at least {lines[i]:,} {unit} a year found in search'
        verified = '; '.join(f'{lines_[i]:,} {unit_}' for unit_, lines_ in ladder.values())
        if level == 'diamond':
            takes = (f'Verified only, never by its own report or per staff: an outside source, or an audited or third-party-'
                     f'assured report, counts a year\'s figure from its own work of {verified}.')
        else:
            own = i if i <= medal_steps.SILVER_1 else i + 2
            own_lines = '; '.join(f'{lines_[own]:,} {unit_}' for unit_, lines_ in ladder.values())
            R = medal_steps.REFERENCE_STAFF[question]
            per = lines[i] / R
            takes = (f'A year\'s figure from its own work (a total over years counts as total / years when its span is stated): '
                     f'verified by an outside source, or an audited or third-party-assured report, {verified}; or by its own '
                     f'report alone, {own_lines}' + (' (Platinum and up from its own report need its method in the evidence)'
                                                     if own >= medal_steps.PLATINUM_1 else '') +
                     f'; or the same lines for each of its staff against a reference of {R:,} staff (about {per:,.{0 if per >= 10 else 2}f} '
                     f'{unit} for each), when the evidence states its staff and the figure reaches Bronze 1\'s line'
                     + _STEP_EXTRA.get((question, level), '') + '.')
        rows.append((level, shown, takes))
    return rows[::-1]


EVIDENCE_RULE = ('A medal needs an evidence item that shows its threshold: what an outside source (news, a regulator, government '
                 'data, an accreditor, a rating or certifying body, an evaluator, the public records) reports, or what the '
                 'employer itself states about a concrete programme, product, number or decision. A goal, pledge, value, '
                 'mission statement or slogan never counts, nor does a list of its products, a careers page or a job ad. Its '
                 'own annual report, 10-K or Form 990 is its own statement, not an outside source; the public records and '
                 "this site's measures are outside sources.")

# (key, score, label, ask, [(level, tray name, threshold)] best first). Positive categories: none_found is the Baseline.
CATEGORIES = [
    ('essential_needs', 'impact', 'Essential Needs & Health',
     'Its direct delivery or improvement of medical care, mental health care, medicine, clean water, food, sanitation, shelter and '
     'other basic survival needs. A health insurer or benefits manager pays for care rather than delivering it: Bronze at most, '
     'unless it runs care itself (clinics, pharmacies).', [
        ('titanium', 'Lifesaving work at national or global scale found in web search',
         'Outside-reported lifesaving results at national or global scale: 1,000 or more lives saved a year, or care, medicine or '
         'food for 10,000,000 or more people a year.'),
        ('platinum', 'Nationally ranked essential care found in web search',
         'A top national ranking for quality (a US News Honor Roll or top-50 specialty, the top 5% on a national outcome '
         'measure), or outside-reported delivery to 1,000,000 or more people a year.'),
        ('gold', 'Independently top-rated essential care found in web search',
         'It meets Silver, and an outside source rates its quality in the top tier (CMS 4 or 5 stars, a Leapfrog A, a '
         "regulator's Good or Outstanding), or reports it delivering to 100,000 or more people a year, or opening the "
         'service where people had none.'),
        ('silver', 'Essential care at scale found in web search',
         'Delivering one of these is its main work, and the evidence counts 10,000 or more patients, people, households or '
         'meals a year, or names a licence or accreditation for it (a hospital licence, Joint Commission accreditation, a '
         "regulator's registration)."),
        ('bronze', 'Essential goods or care delivered found in web search',
         'It directly delivers one of these as a line of its work, named in the evidence: medical or mental health care, '
         'medicine, food (a grocery store or supermarket, a food bank or a meal programme; not restaurants or convenience '
         'stores), clean water, sanitation, shelter or housing, or heat and power to homes.')]),
    ('serving_vulnerable', 'impact', 'Serving the Most Vulnerable',
     'Whether its products or services directly serve children, older people, people on low incomes, disabled people or '
     'historically marginalised groups, by counted numbers of the people it serves.', [
        ('titanium', 'Vulnerable groups served at national or global scale found in web search',
         'An outside source counts 1,000,000 or more such people served a year, with outcomes for them.'),
        ('platinum', 'Vulnerable groups served at state or national scale found in web search',
         'An outside source counts 100,000 or more such people served a year, or reports outcomes for them (health, schooling, '
         'homes kept); or $100 million or more a year of charity care or community benefit (Form 990 Schedule H or audited '
         'accounts).'),
        ('gold', 'Audited service to vulnerable groups found in web search',
         'An audited report or an outside source counts 10,000 or more such people a year, or 50% or more of the people it '
         'serves (government data, audited accounts); or $10 million or more a year of charity care or community benefit '
         '(Form 990 Schedule H or audited accounts).'),
        ('silver', 'Vulnerable groups served at scale found in web search',
         'The evidence counts 1,000 or more such people served a year, or 25% or more of the people it serves (Medicaid '
         'patients, pupils on free school meals, low-income tenants).'),
        ('bronze', 'A programme for vulnerable groups found in web search',
         'A named programme, product or service designed for one of these groups, described with what it does.')]),
    ('customers_empowered', 'impact', 'Customers Empowered',
     'How much it leaves the people it serves more capable: schools, colleges, training courses and job programmes, and the '
     'education any employer gives the people it serves.', [
        ('titanium', 'Education outcomes at national scale found in web search',
         "An outside source reports outcomes for 100,000 or more learners a year, or outcomes in the top 10% nationally on a "
         'government measure.'),
        ('platinum', 'Independently measured education outcomes found in web search',
         "An outside source reports its learners' outcomes (government graduation or earnings data, an inspector's Good or "
         'Outstanding, an independent evaluation) for 1,000 or more learners a year, or a top national ranking.'),
        ('gold', 'Accredited education or published outcomes found in web search',
         'Accreditation by a recognised accreditor or licensing body (a regional or national accreditor, a state licence, a '
         'registered apprenticeship), or published outcome rates (graduation, completion, exam pass or job placement), or '
         '10,000 or more learners a year.'),
        ('silver', 'Education or training at scale found in web search',
         'Education or training is a main service, or the evidence counts 1,000 or more people a year completing its courses '
         'or training.'),
        ('bronze', 'Courses or training for the people it serves found in web search',
         'A named course, class, training or free learning resource for the people it serves, described with what it '
         'teaches.')]),
    ('human_rights', 'impact', 'Human Rights & Civil Access',
     'Active support for voting rights, civil liberties, legal access and basic human rights, backed by third-party audits or '
     'legal filings. Checks of its suppliers count under the supply chain, not here.', [
        ('titanium', 'Rights protected nationally found in web search',
         'A court ruling or law it won that protects rights nationally, or outside-reported results for 100,000 or more people '
         'a year.'),
        ('platinum', 'Rights protected at state scale found in web search',
         'Rights or legal access is its core work, with an outside source reporting results for 10,000 or more people a year, or '
         'a court ruling it won that protects rights across a state or country.'),
        ('gold', 'A third-party human-rights audit or court results found in web search',
         "A third-party human-rights audit or assessment of its operations or suppliers, a court ruling or settlement it won "
         "for people's rights, or 1,000 or more legal cases a year with outside-reported results."),
        ('silver', 'Legal access or rights work at scale found in web search',
         'Legal help or rights work is a main part of its work, with 100 or more cases or 1,000 or more people helped a year '
         'counted, or a published human-rights impact assessment with its findings and actions.'),
        ('bronze', 'Concrete human-rights or legal-access work found in web search',
         'A named programme giving legal help or access to rights, a human-rights due-diligence process described with how it '
         'checks its own operations, or a court filing, brief or public campaign it made for voting rights or civil liberties.')]),
    ('research_innovation', 'impact', 'Impact Research & Innovation',
     'Investment in research and development in health, climate and clean energy, food and water, safety, education or '
     'accessibility, open patents or designs, and breakthrough social or climate technology, by its R&D and capital spending. '
     'Research for fossil fuels, weapons or other harmful businesses never counts.', [
        ('titanium', 'An innovation adopted nationally or globally found in web search',
         'An innovation of its own adopted nationally or globally with outside-reported results: a treatment or vaccine used by '
         '1,000,000 or more people, a technology standard, or a climate technology at 1 GW or 1,000,000 tonnes of CO2e a year.'),
        # 9.8.0 (the owner's ask for startups doing health, climate and social R&D): paths a small company can reach whatever
        # its size: trials it sponsors and grants it won (the public records set a floor from them, at most Gold:
        # research_records.py), an outside-tested prototype, and Platinum when R&D is its main work and has reached a late
        # stage (experiments/2026-10-08_startup_thresholds_benchmark.ipynb).
        ('platinum', 'Breakthrough impact innovation found in web search',
         "R&D of 15% or more of revenue, or $1 billion or more a year, in these fields, with a regulator's breakthrough or "
         'first-in-class approval; or capital investment of $1 billion or more in climate or health infrastructure with '
         "outside-reported results; or R&D in these fields is its main work (a treatment, device or climate technology in "
         "development as its main product) and it has a Phase 3 or pivotal trial, a regulator's Breakthrough, Fast Track, PRIME "
         'or Orphan designation, or its climate technology in first commercial use with outside-reported results.'),
        ('gold', 'Heavy impact R&D or an approved innovation found in web search',
         'R&D of 10% or more of revenue, or $100 million or more a year, in these fields; a regulator approval (FDA, EMA) of a '
         'new treatment, device or technology of its own in the last 5 years; a clinical trial of its own treatment or device '
         "in Phase 2 or later as lead sponsor (a trial registry: ClinicalTrials.gov, the EU's CTIS); $1 million or more in "
         'competitive public research grants in these fields since 2016 (NIH, NSF, DOE, ARPA-E, SBIR or STTR, Horizon Europe, '
         'the EIC, Innovate UK); a working prototype or pilot of its own technology in these fields tested or reported by an '
         'outside party (a national laboratory, a certification body, a utility); or an open-source project of its own in '
         'these fields used by 1,000 or more organisations.'),
        ('silver', 'Substantial impact R&D found in web search',
         'R&D of 3% or more of revenue, or $10 million or more a year, mainly in these fields (filings or an outside source); '
         'a registered clinical trial of its own treatment or device as lead sponsor; $250,000 or more in competitive public '
         'research grants in these fields since 2016; patents it opened for free use; or a peer-reviewed study of its own '
         "product's or service's results."),
        ('bronze', 'Impact research found in web search',
         'A named research project, patent or product in development in these fields, a competitive public research grant '
         'in them, or code, data or designs it opened for free use in them.')]),
    # 9.35.0 (the owner, 2026-10-12, on the audit of that day: "merge medals, don't prune"): Inclusive Workforce (91% of its
    # 227 holders at Bronze) and Accessibility (84% of 109) were one-step medals about one thing, who is let in. One ladder
    # now, by either route, with Gold open to an employer that shows both. The key stays `inclusive_workforce`;
    # `accessibility` stays below for the answers that hold it and is asked of nobody (MERGED_INTO).
    ('inclusive_workforce', 'impact', 'Inclusion & Accessibility',
     'Who it lets in, as workers and as users: direct employment of people facing barriers to work, second-chance hiring and '
     'living-wage guarantees across its workforce; and universal product design, adaptive technology, physical access to '
     'its places and digital accessibility (WCAG). Either route earns a level; the higher one counts.', [
        ('titanium', 'Inclusion at national scale found in web search',
         '100,000 or more people a year hired or placed in work through its programmes, with outside-reported outcomes; or '
         'accessibility technology of its own built into products used by 1,000,000 or more people, or adopted as a standard, '
         'with outside recognition.'),
        ('platinum', 'Inclusion at its core found in web search',
         'Half or more of its workforce from groups facing barriers (a work-integration social enterprise), with outside-reported '
         'outcomes, or 10,000 or more people a year hired through such programmes, with figures an outside source reports; or '
         'assistive or adaptive technology, or products designed for disabled people, as a main line of its business used by '
         '10,000 or more people a year; or a Disability Equality Index score of 100 with published conformance reports for its '
         'main products.'),
        ('gold', 'Inclusion with outside figures or ratings found in web search',
         '1,000 or more people a year hired through such programmes, or 10% or more of its workforce from these groups, with '
         'figures an outside source reports; or a living-wage accreditation and a named hiring programme together; or an '
         'outside accessibility rating or certification (a Disability Equality Index score of 80 or more, a certification or '
         'award from an accessibility body); or Silver by both routes (counted inclusive hiring or a living wage, and a '
         'published accessibility audit).'),
        ('silver', 'Counted inclusive hiring, a living wage or an accessibility audit found in web search',
         '100 or more people a year hired through such programmes (counted), or a living wage for all its staff: accredited by a '
         'living-wage body (the Living Wage Foundation) or a stated minimum of $20 an hour or more in the US (or the local '
         'living wage elsewhere); or a published conformance report (a VPAT or ACR), or a third-party accessibility audit of '
         'its main website, app, products or buildings.'),
        ('bronze', 'A named inclusive hiring programme or accessibility standard found in web search',
         'A named programme hiring people facing barriers (people with past convictions, disabled people, veterans, refugees, '
         'the long-term unemployed, young people from low-income areas), a registered apprenticeship, or a stated minimum pay '
         "for all its staff above the legal minimum; or an accessibility statement naming a standard or a law's standards "
         "(WCAG 2.1 or 2.2 AA, Section 508, EN 301 549, the ADA's or AODA's standards) for its website, app or places, or "
         'named accessibility features in its products.')]),
    ('accessibility', 'impact', 'Accessibility (answers before 9.35.0)',
     'Universal product design, adaptive technology, physical access to its places, and digital accessibility (WCAG).', [
        ('titanium', 'Accessibility used by millions found in web search',
         'Accessibility technology of its own built into products used by 1,000,000 or more people, or adopted as a standard, '
         'with outside recognition.'),
        ('platinum', 'Accessibility at its core found in web search',
         'Assistive or adaptive technology, or products designed for disabled people, as a main line of its business used by '
         '10,000 or more people a year; or a Disability Equality Index score of 100 with published conformance reports for its '
         'main products.'),
        ('gold', 'Independently rated accessibility found in web search',
         'An outside rating or certification: a Disability Equality Index score of 80 or more, a certification from an '
         'accessibility body, or an accessibility award from an outside body.'),
        ('silver', 'A published accessibility audit found in web search',
         'A published conformance report (a VPAT or ACR), or a third-party accessibility audit of its main website, app, '
         'products or buildings.'),
        ('bronze', 'An accessibility commitment to a named standard found in web search',
         "An accessibility statement naming a standard or a law's standards (WCAG 2.1 or 2.2 AA, Section 508, EN 301 549, the "
         "ADA's or AODA's standards) for its website, app or places (one country's site counts), or named accessibility "
         'features in its products.')]),
    # 9.34.0: 2 of 923 hand answers held this medal (the employers are hospitals, schools and charities, which make no
    # technology), though all of them hold their patients', students' and clients' records. An organisation's protection of
    # those records now counts at Bronze and Silver, by a certification or a named practice, never by a notice the law
    # requires; a breach of them leaves Bronze at most.
    ('tech_safety', 'impact', 'Tech Safety, Privacy & Security',
     'How the technology it makes or runs for others (software, devices, online services, AI) keeps people safe: safety '
     'benchmarks, AI safety work, open security audits, and never selling personal data. For an organisation that makes no '
     'technology but holds sensitive records of the people it serves (patients, students, clients), how it protects them '
     'counts at Bronze and Silver: with a breach of those records in the evidence, Bronze at most. A notice the law '
     'requires of every organisation of its kind (a HIPAA notice, a GDPR or cookie statement, a FERPA notice) never '
     'counts.', [
        ('titanium', 'Safety technology used by hundreds of millions found in web search',
         'Safety, privacy or security technology of its own used by 100,000,000 or more people or adopted as a standard (an '
         'encryption protocol, a certificate authority), with independent audits.'),
        ('platinum', 'Privacy or safety as its core product found in web search',
         'Privacy, security or safety is its core product, with independent audits published; or AI safety research it '
         'publishes with outside evaluations of its models.'),
        ('gold', 'Published independent audits of its technology found in web search',
         "Published independent audits of its technology's security or safety (open-source security audits, third-party AI "
         "safety evaluations), or end-to-end encryption by default; and no breach of people's data in the evidence."),
        ('silver', 'Certified security for its technology found in web search',
         'An independent security certification for the technology it offers or for the records it holds on the people it '
         'serves (ISO 27001, SOC 2 Type II, FedRAMP, HITRUST, Cyber Essentials Plus), a bug bounty, a transparency report on '
         'government data requests, or privacy, security or safety as its core product, described with what it protects and '
         'how.'),
        ('bronze', 'A concrete privacy or safety practice found in web search',
         'A stated policy never to sell personal data, a public vulnerability-disclosure programme, named safety features in '
         'its technology (parental controls, reporting tools for harmful content, content moderation figures), or named '
         'protections of the records it holds on the people it serves, described with what they do (records encrypted, '
         'two-factor access, yearly outside security tests).')]),
    # 9.35.0 (the owner's go-ahead on the audit of 2026-10-12): Gold was "a registered nonprofit or charity", held by 737 of
    # this medal's 904 holders, 99% of them already nonprofit or public by `ownership_structure`: the third most held medal
    # paid for a legal status that the ownership answer and the `nonprofit` tag also record. It counts giving now: money
    # given to others. The status keeps its worth to a hand answer in the layer's `nonprofit_status` (hand_questions.py),
    # and a top charity rating counts under Governance (`certified`). The giving thresholds are the old ones, with dollar
    # lines added at Gold and Platinum.
    # 9.71.0 (the owner, 2026-10-17: "Donorbox was rated low impact despite being used to help non profits collect 4b in
    # donations ... maybe it would be better to adjust the medal so that fundraising or helping others fundraise also counts"):
    # money it raises for causes it doesn't run, or helps others raise (donations processed for charities, grants paid out as
    # an intermediary or from donor-advised funds, public-benefit crowdfunding, checkout and round-up campaigns for named
    # charities), counts here too, at a tenth of its yearly amount against the giving lines: a platform that moves $4B
    # didn't give $4B: the donors gave it, and the platform keeps a fee of a few per cent (published fees 0-5%, notebook
    # 2026-10-17_fundraising_for_causes). A tenth credits it with two to three times its fee take, for the giving it makes
    # easier, while an employer that gives its own money stays a tier ahead of one that passes on the same sum (own $1M a
    # year is Silver; $10M a year routed is Silver). Own giving and a tenth of routed money add up; the same dollars count
    # once.
    ('philanthropy', 'impact', 'Philanthropy, Giving & Fundraising for Causes',
     'Money it gives to others, and money it raises or helps others raise for causes it does not run itself: verified '
     'grants and donations to charities and communities, the share of its profit or revenue it gives, ownership by a '
     'foundation that gives its profit away; and donations it processes for charities and nonprofits, grants it pays out '
     'from donors\' money (donor-advised funds, a giving platform, a federated campaign), crowdfunding for public-benefit '
     'causes or for people in need, and campaigns it runs for named charities (checkout, round-up or employee giving). '
     'Money raised or routed counts at a tenth of its yearly amount against the giving lines below, added to its own '
     'giving; a total over several years counts as the total divided by the years when the span is stated, else a tenth '
     'of it. Never counted: being a nonprofit or charity (its ownership answer records it), its own programme spending, '
     'money it raises for its own work, its own fees and revenue, ordinary payments for goods or services, crowdfunding for '
     'products, businesses, creative projects or investment, loans made for a return, political campaigns, sponsorship '
     'bought for marketing, a pledge, or any amount no item states. A grant-making foundation counts by the grants it pays.', [
        ('titanium', 'Giving of $100 million a year, or $1 billion raised for causes, found in web search',
         'Grants or donations of $100 million or more a year, or money raised or routed to causes of $1 billion or more a '
         'year, shown by filings or an outside source; or foundation ownership that gives $100 million or more a year.'),
        ('platinum', 'Giving or fundraising for causes at its core found in web search',
         'A business owned by a foundation or trust that gives 50% or more of its profit to charity, or giving of 10% or more of '
         'its profit a year, or grants of $10 million or more a year, or money raised or routed to causes of $100 million or '
         'more a year, shown by filings or an outside source.'),
        ('gold', 'Giving of 5% or more, or $50 million a year raised for causes, found in web search',
         'Giving of 5% or more of its profit a year, or $5 million or more a year in grants to charities, shown by its '
         "foundation's filings or an outside source; or money raised or routed to causes of $50 million or more a year, by "
         'its own stated figures or an outside source; or owned by a charitable or open-source foundation that receives its '
         'profit.'),
        ('silver', 'Giving of 1% or more, or $10 million a year raised for causes, found in web search',
         "Giving of 1% or more of its profit or revenue a year (1% for the Planet, Pledge 1%), or $1 million or more a year in "
         "grants to charities, shown by its foundation's filings or an outside source; or money raised or routed to causes of "
         '$10 million or more a year, by its own stated figures or an outside source.'),
        ('bronze', 'Counted giving or fundraising for causes found in web search',
         'Donations or grants of a stated amount of money to charities (named or counted) in the last 3 years, money of a '
         'stated amount raised or routed to causes in the last 3 years, or staff volunteering with counted hours.')]),
    # 9.34.0: 3 of 923 hand answers held this medal: its thresholds were written for makers and retailers. What a hospital,
    # a university, a school district or a charity buys (food, uniforms, equipment, building work) now counts, by a
    # counted share or a designation, never by a policy alone.
    ('ethical_supply_chain', 'impact', 'Ethical Supply Chain & Responsible Sourcing',
     'Fair trade, conflict-free minerals, labour audits of its suppliers, and sustainable raw materials throughout its supply '
     'chain; and, for an organisation that makes nothing, what it buys (food, uniforms, equipment, building work): '
     'purchasing from fair-trade, certified, local, diverse-owned or social-enterprise suppliers, counted.', [
        ('titanium', 'Fair trade as its business model found in web search',
         'Fair trade or responsible sourcing is its business model: all its core products Fair Trade certified or bought from '
         'producer-owned cooperatives, with outside-verified benefits to producers ($1 million or more a year in premiums).'),
        ('platinum', 'A fully traced, certified supply chain found in web search',
         '90% or more of its main raw materials certified, with its supplier list and independent audits published, or a top '
         'place in an independent supply-chain ranking (KnowTheChain, the Fashion Transparency Index at 60% or more).'),
        ('gold', 'Independently certified sourcing found in web search',
         '50% or more of its main raw materials certified by an outside body, Fair Labor Association accreditation, or its full '
         'supplier (factory) list published; or an outside count of 50% or more of its food or main purchasing from certified, '
         'local or sustainable sources (AASHE STARS, Practice Greenhealth, a government procurement report).'),
        ('silver', 'Counted supplier audits or certified sourcing found in web search',
         'Supplier audits with published numbers (how many suppliers, or what share of spending, were audited a year), a '
         'conflict-minerals report with its smelters checked, or 25% or more of a main raw material certified (Fair Trade, FSC, '
         'RSPO, Rainforest Alliance, organic); or 20% or more of its food or purchasing counted as from certified, local, '
         'diverse-owned or social-enterprise suppliers; or a Fair Trade University, College, School or Town designation.'),
        ('bronze', 'A supplier code with named standards found in web search',
         'A published supplier code of conduct naming labour and environmental standards (ILO conventions, no forced or child '
         'labour), or a modern slavery statement with the actions it took; or affiliation with the Worker Rights Consortium, '
         'the Fair Labor Association or Electronics Watch; or a purchasing programme with a counted result (what it spent '
         'with local, diverse-owned, fair-trade or social-enterprise suppliers).')]),
    ('civic_infrastructure', 'impact', 'Civic & Public Infrastructure',
     'Direct contributions to public goods: public services, transit, water, the power grid, broadband, open municipal tools, '
     'and open digital infrastructure that benefits society at large.', [
        ('titanium', 'National or global public infrastructure found in web search',
         'It serves 10,000,000 or more people or a whole country, with outside-reported performance in the top 10% of its peers, or '
         'open digital infrastructure used by 1,000,000 or more organisations.'),
        ('platinum', 'Public infrastructure at state scale with top performance found in web search',
         'It serves 1,000,000 or more people or a whole state, with outside-reported performance in the top quarter of its peers, '
         'or open digital infrastructure used by 100,000 or more organisations.'),
        ('gold', 'Public infrastructure with measured performance found in web search',
         "It serves 100,000 or more people or several counties, with performance figures an outside source reports (a "
         "regulator's reliability data, on-time rates, an audit), or open digital infrastructure used by 1,000 or more "
         'organisations.'),
        ('silver', 'Public infrastructure as its main work found in web search',
         'This is its main work, or it is a public body or public utility, serving 10,000 or more people (a number in the '
         'evidence) or a whole city or county (a city or county government, or one named as the area it serves).'),
        ('bronze', 'Public infrastructure work found in web search',
         'It builds, runs or maintains public infrastructure or a public service as a line of its work, named in the evidence '
         '(roads, transit, water, the power grid, broadband, public buildings, emergency services), or open-source tools other '
         'organisations use.')]),
    ('reach', 'impact', 'Reach',
     'How many people a year its work in the people-serving categories reaches (essential needs, vulnerable groups, '
     'customers empowered, human rights, inclusive workforce, accessibility, tech safety, civic infrastructure), not its '
     'customers in general.', [
        ('titanium', 'Reach of millions found in web search', '1,000,000 or more people a year, nationally or globally.'),
        ('platinum', 'Reach of 100,000 or more found in web search', '100,000 or more people a year, or several states or countries.'),
        ('gold', 'Reach of 10,000 or more found in web search', '10,000 or more people a year, or several counties, a state or a province.'),
        ('silver', 'Reach of 1,000 or more found in web search', '1,000 or more people a year, or a city or county.'),
        ('bronze', 'Reach of 100 or more found in web search', '100 or more people a year, or one site or town.')]),
    ('impact_measurement', 'impact', 'Impact Measurement',
     'How well the results of its work are measured.', [
        ('titanium', 'Repeated independent evaluations found in web search',
         'Two or more independent evaluations with comparison groups showing its results.'),
        ('platinum', 'An independent evaluation with a comparison group found in web search',
         'An independent evaluation of its results with a comparison group (a randomised or quasi-experimental study), or a '
         'certified impact assessment (B Corp certification).'),
        ('gold', 'Results checked by an outside source found in web search',
         'An outside source reports or checks at least one number for its results: an externally assured report, an evaluator, '
         'a regulator or government data (federal education or hospital quality data), an outcome-based accreditation, or a '
         'charity rating that measures results. A rating in the bottom half of its scale (CMS 1 or 2 stars, a Leapfrog D or F) '
         "doesn't count."),
        ('silver', 'An annual impact report with results found in web search',
         'A yearly impact, sustainability or community benefit report giving 3 or more numbers for the results of its work '
         '(people served, outcomes, emissions cut).'),
        ('bronze', 'A result number found in web search',
         'Its own report or pages give at least one number for the results of its work (people served, outcomes, emissions '
         'cut).')]),
    ('exec_pay', 'audit', 'Executive Compensation & Pay Equity',
     'Whether it publishes pay bands, has pay equity audits, or keeps a reasonable chief executive to median worker pay ratio '
     '(SEC pay ratio disclosures, state or national pay-gap filings). Pay posted on its job ads counts under pay transparency, '
     'not here.', [
        ('titanium', 'A pay ratio capped under 10:1 found in web search',
         'A chief executive to median worker pay ratio under 10 to 1, kept by a stated policy or cap, with published figures.'),
        ('platinum', 'A pay ratio under 20:1 or open salaries found in web search',
         'A pay ratio under 20 to 1, or the salaries or salary bands of all its roles published openly.'),
        ('gold', 'A pay ratio under 50:1 or an independent pay equity audit found in web search',
         'A pay ratio under 50 to 1, or an independent pay equity audit or certification (EDGE, Fair Pay Workplace, Equal '
         'Salary).'),
        ('silver', 'A pay ratio under 100:1 or a pay equity analysis found in web search',
         'A pay ratio under 100 to 1, a published pay equity analysis across wage levels with its results (an adjusted gap under '
         '2%), or salary bands published for its roles.'),
        ('bronze', 'Pay gap figures or a pay ratio under 200:1 found in web search',
         "A published pay-gap report with figures (by gender or ethnicity; the UK's mandatory reports count), or a pay ratio "
         'under 200 to 1.')]),
    ('worker_ownership', 'qualityOfLife', 'Economic Resilience & Worker Ownership',
     'Profit sharing for all staff, employee ownership (ESOPs, employee ownership trusts, worker cooperatives) and shares '
     'given beyond executives.', [
        ('titanium', 'A worker cooperative or full employee ownership found in web search',
         '100% employee-owned, or a worker cooperative whose workers are member-owners with a vote each.'),
        ('platinum', 'Majority employee ownership found in web search',
         '51% or more owned by its employees (an ESOP, an employee ownership trust or staff shares), or called an '
         'employee-owned company (not partly employee-owned) by an outside source.'),
        ('gold', 'Substantial employee ownership found in web search',
         'An ESOP, employee ownership trust or staff shareholding owning 30% or more of it.'),
        ('silver', 'Shares for all staff or set profit sharing found in web search',
         'Shares or options for all staff, not only executives, or profit sharing of a stated share (5% or more of profit) '
         'paid to all staff.'),
        ('bronze', 'Profit sharing or a staff share plan found in web search',
         'A profit-sharing or bonus plan for all staff, or a share purchase plan open to all staff, stated with what it '
         'gives.')]),
    # 9.10.0, the owner's direction (2026-10-08): "Small companies should be scored on existing metrics, but also given more
    # score for their plans for the future & investing / R&D ... have a investment for the future impact section that favors
    # small companies. Don't penalize large companies or artificially inflate small companies". It adds points and takes
    # none: by the share of its resources and by milestones an outside party confirms, a startup building a treatment or a
    # climate technology can reach Gold or Platinum, while a large employer's funded plans earn Bronze or Silver. Tested on 10
    # small R&D or climate employers, 40 labelled and 40 small or medium ones (experiments/2026-10-08_future_impact_category.ipynb):
    # Revolution Medicines, Immatics and Neuralink Platinum, Oklo Gold; the labelled set's other answers unchanged. Asked last.
    ('future_impact', 'impact', 'Investment in Future Impact',
     'What it commits now to impact it will deliver later, for work whose results it cannot count yet: dated or budgeted plans, '
     'money raised or granted for them, the share of its resources they take, and milestones an outside party confirms. A goal, '
     'pledge or mission statement without a date, a budget or funding never counts. For an organisation already delivering '
     '(a hospital, a school, a housing provider, a utility), new capacity counts by what it will add, counted (beds, clinic '
     'visits, school places, homes, megawatts): replacing or refurbishing what it has, a strategic plan with no budget, and '
     'a fundraising goal not yet met never count (9.34.0: 6 of 923 hand answers held this medal, one of them for a '
     'three-year plan).', [
        ('titanium', 'Future impact being scaled nationally found in web search',
         'Building future impact is its main work, and a pilot of it, with results an outside party evaluated, is being scaled by a '
         'national government or a major funder (a national contract, a programme adopted nationwide).'),
        ('platinum', 'Future impact at a late stage found in web search',
         'Building future impact in these fields is its main work (half or more of its spending, staff or capital), with a late-stage '
         "milestone an outside party confirms: a Phase 3 or pivotal trial, a regulator's Breakthrough, Fast Track, PRIME or Orphan "
         'designation, a commercial-scale facility under construction, or $10 million or more committed by outside funders.'),
        ('gold', 'Future impact as its main work found in web search',
         'Building future impact in these fields is its main work (half or more of its spending, staff or capital: a company developing '
         'a treatment, a climate technology or a service it has not scaled yet), and an outside party confirms its funding or progress '
         '(an investor, a grant-maker, a regulator, a trial registry, a news report).'),
        ('silver', 'Funded plans for future impact found in web search',
         'A plan for future impact in these fields that is funded: money raised, granted, lent or budgeted for it (a funding round, a '
         'grant, a contract, a capital project in its accounts) named in the evidence; or a pilot or first deployment of it underway. '
         'New capacity of an organisation already delivering: its funding is secured or building has begun, and the evidence '
         'counts what it adds.'),
        ('bronze', 'A dated or budgeted plan for future impact found in web search',
         'A named programme, facility, product or service it is building in these fields, with a date or a budget for it (what it '
         'will do and when, or what it will cost), not a goal or pledge.')]),
    # 9.32.0, the owner's direction (2026-10-12): "a new medal category: Impact/advocacy ... for organizations that advocate &
    # have measurable impact elsewhere. The example I'm thinking of is 350.org ... it could be any kind of advocacy, so we need
    # measurable types of impact across all the different 'for good' categories". An advocacy organisation serves nobody
    # directly, so the people-serving medals and Reach pass it by: 350.org's answer of the same day held no Impact medal but
    # its type. What can be counted is the change it won elsewhere, by the kind of change each field has: laws, rules and
    # budgets (health, education, poverty, housing), rulings (rights, justice), money moved and projects stopped (climate),
    # land protected (conservation), companies changing a practice (animal welfare, supply chains, technology). The change
    # must have happened and be tied to its work; effort (campaigns, petitions, reports, awareness) earns nothing, nor does
    # lobbying for itself. It adds points and takes none. Points: Human Rights & Civil Access's fitted ones, the nearest kind
    # of work (its top levels are rulings and laws won), until enough answers hold it to fit its own.
    ('advocacy_impact', 'impact', 'Advocacy & Systems Change',
     'What its advocacy has changed outside its own services: laws, rules, budgets, court rulings, treaties, and the policies or '
     'practices of companies and institutions, in health, education, poverty and housing, rights and justice, climate and the '
     'environment, animal welfare, safety, technology or civic life, tied to its campaigning, lobbying, litigation, organising '
     'or policy research. The change must have happened (passed, ruled, signed, funded, adopted, stopped): a campaign, a '
     'petition, a report, a bill introduced, awareness raised or followers gained never counts. Lobbying for its own commercial '
     'interest, a change that takes protections away from people, and getting a candidate or party elected never count. A '
     'rights ruling or law counted under Human Rights & Civil Access is not counted again here. "Moved" is money appropriated, '
     'awarded, committed or divested because of the change. A ruling, order or settlement in a case it brought or argued is '
     'tied to it by the court record itself, which counts as an outside source; welcoming or celebrating a change is not a '
     'claim to have won it.', [
        ('titanium', 'Landmark change across countries found in web search',
         'Outside sources credit it as a leading party in changes across 10 or more countries, or in a landmark national one (a '
         'national law, a treaty, a ruling of a highest court), with a counted result of 10 million or more people covered or '
         '$10 billion or more moved, and either wins in 3 or more separate years or an independent evaluation confirming its part.'),
        ('platinum', 'National change with counted results found in web search',
         'Advocacy is its main work, and outside sources credit it as a leading party in a national law, rule, ruling or treaty, or '
         'in changes across several states or countries, with a counted result: 1 million or more people covered, $1 billion or '
         'more moved, 100 or more companies or institutions changing a practice, or 1 million or more acres protected.'),
        ('gold', 'Change at scale credited by outside sources found in web search',
         'Advocacy is a main part of its work, and an outside source credits it with a change at state, provincial or national '
         'scale, or with a counted result: 100,000 or more people covered, $100 million or more moved, 10 or more companies or '
         'institutions changing a practice, or 100,000 or more acres protected.'),
        ('silver', 'A change credited by an outside source found in web search',
         'An outside source (news, a government or court record, the body that changed) credits its advocacy, litigation or '
         'organising with a named change that happened: a law or rule passed, a ruling won, funding secured, a project stopped, or '
         'a company or institution changing a policy; or its own report names 3 or more such changes with their dates.'),
        ('bronze', 'A named change it helped bring about found in web search',
         'Its own report or pages name one change outside itself that its advocacy helped bring about, with a date or a place: a '
         "law, a rule, a budget line, a ruling, or a company's or institution's policy.")]),
    # 9.33.0, the owner's go-ahead (2026-10-12: "go ahead and add 1-5", my list of what 910 hand answers of the day lacked).
    # Conservation groups were where advocacy groups had been: The Nature Conservancy, WWF, Audubon, Ocean Conservancy and the
    # Wildlife Conservation Society held the charity-status medal and little else, and the trial of Advocacy & Systems Change
    # gave WWF and The Nature Conservancy nothing, rightly: their work is the land and the animals themselves. The
    # environment medal reads an employer's own footprint, and nobody is served. Counted here: what its own work protected or
    # restored. Points as Advocacy & Systems Change's (Human Rights' fitted ones) until its own can be fitted.
    ('nature_protected', 'impact', 'Nature & Animals Protected',
     'What its own work has protected or restored in the natural world, counted: land, water and habitat conserved or restored, '
     'species recovered, animals rescued, treated or rehomed, and waste or pollution removed. Its own emissions and footprint '
     'count under Environmental Stewardship & Climate Action, and a law or commitment it won from others under Advocacy & '
     'Systems Change, not here. A goal, a pledge or a campaign never counts, nor land it holds for its business, animals kept '
     'for display, sale, food or research, paid veterinary care for owners\' pets, or farming, fishing, forestry or hunting '
     'for sale. Since 9.90.0 (the owner, 2026-10-20) also animals spared a year by its own products or services: plant-based '
     'or cultivated protein replacing animal products, humane alternatives replacing lethal methods, delivered and dated, by '
     'a stated method (animals-equivalent per unit sold); never offsets, pledges, or an animal-product company\'s own welfare '
     'improvements (its footprint). Levels in half-steps by the yearly figure (medal_steps).', stepped_levels('nature_protected')),
    # 9.33.0, the same go-ahead. Museums, libraries, archives and public media had no category: the Getty, the Cleveland
    # Museum of Art and the Smithsonian were answered with nobody counted, their visitors read as customers in general, and
    # arts and culture is one of the causes the vibe ranks are balanced by. Counted here: what it keeps and opens to the
    # public, and how freely. Points as the two above.
    ('culture_access', 'impact', 'Culture, Knowledge & Public Access',
     'What it preserves and opens to the public in culture and knowledge: collections, archives, heritage sites, performances, '
     'public media and open works, and how freely people can reach them (free or subsidised admission, school and community '
     'programmes, open-access use). Entertainment sold at market prices, a commercial publisher\'s, studio\'s or streaming '
     'service\'s catalogue, and marketing content never count. Schooling and training count under Customers Empowered, and '
     'the same count is not used for two categories.', [
        ('titanium', 'A national or world collection open free to all found in web search',
         'A national or world collection, archive or public broadcaster open to the public free of charge, with 10 million or '
         'more visits or uses a year reported by an outside source, or holdings a national or international body designates (a '
         'national library or museum, UNESCO World Heritage or Memory of the World).'),
        ('platinum', 'Culture or knowledge opened to a million people a year found in web search',
         'Preserving or opening culture and knowledge is its main work, and an outside source reports 1 million or more visits, '
         'audience members or open-access uses a year, with free general admission or free use for most of them.'),
        ('gold', 'An accredited or widely used public collection found in web search',
         'It is its main work, with a free or subsidised way in (free days, school visits, passes, open access), and either '
         "100,000 or more visits, audience members or uses a year given by an outside source or its audited report, or "
         "accreditation by its field's body (museum accreditation, an archive or library standard)."),
        ('silver', 'Counted public access to culture or knowledge found in web search',
         'Its own report counts 10,000 or more visits, audience members or uses a year, or 1,000 or more students or community '
         'members a year in free or subsidised programmes, or a collection or archive it has opened online free of charge.'),
        ('bronze', 'A collection, site or programme kept open to the public found in web search',
         'A named collection, site, programme, performance season, broadcast or open work it keeps open to the public, with at '
         'least one counted result or a stated free or subsidised way in.')]),
    # 9.34.0, the owner's go-ahead (2026-10-12: "Go ahead & build 1-3. It's ok to increase search cost & weave in free federal
    # data"), from my list of what the 923 hand answers of the day could not tell apart. Six in ten were hospitals, clinics,
    # care homes, schools and colleges, and nearly all held the same two medals (Essential Needs, the Most Vulnerable) at
    # levels set by how many people they see: a five-star hospital and a one-star one of the same size read alike, and so
    # did a college that graduates nine in ten and one that graduates three. Counted here: how well it does the work, by an
    # outside measure. Evidence comes from the federal files too (python/federal_quality.py: CMS stars, College Scorecard).
    # Points as Advocacy & Systems Change's (Human Rights' fitted ones) until its own can be fitted.
    ('quality_outcomes', 'impact', 'Quality of Outcomes',
     'How well it does its care or teaching, by measured results an outside body reports: hospital, nursing-home and clinic '
     'quality ratings (CMS stars, Leapfrog grades, inspectors\' ratings, Magnet), and school and college results (graduation '
     'and completion rates, test-score growth, inspectors\' grades). Essential Needs & Health and Customers Empowered count '
     'what it delivers and to how many; this counts how well. A rating that is the only ground for a level there is not '
     'counted again here. Accreditation or a licence every provider of its kind must hold never counts, nor a "best '
     'employer" or "best places to work" award, a ranking it paid for, patient or student testimonials, or a rating of one '
     'department given as the whole organisation\'s. For a system or chain, the rating of most of its sites, or their '
     'average, counts; one top site among weaker ones does not.', [
        ('titanium', 'Top national results year after year found in web search',
         'It meets Platinum, and outside sources place it at the top of its field nationally for 3 or more years (a US News '
         'Honor Roll hospital, CMS 5 stars with a Leapfrog A in each of 3 years, a national top-10 graduation or outcome '
         'measure for its kind of school), with published outcome figures better than the national benchmark.'),
        ('platinum', 'Top-tier results by two independent measures found in web search',
         'Two independent outside measures put it in the top tier: CMS 5 stars, a Leapfrog A, Magnet designation, a US News '
         'national ranking, an inspector\'s Outstanding (CQC, Ofsted), a National Blue Ribbon, a HRSA Gold quality award, or a '
         'graduation rate 20 points or more above the median for its kind of college or school.'),
        ('gold', 'Top-tier results by an independent measure found in web search',
         'One outside measure puts it in the top tier: CMS 5 stars (4 or 5 for a nursing home with 4 or 5 for staffing), a '
         'Leapfrog A, Magnet designation, an inspector\'s Outstanding, a state report card\'s top grade, a HRSA Health Center '
         'Quality Leader award, or a graduation rate 10 points or more above the median for its kind of college or school.'),
        ('silver', 'Above-average results by an independent measure found in web search',
         'An outside measure puts it above average: CMS 4 stars, a Leapfrog B, an inspector\'s Good, a graduation, completion '
         'or pass rate above the state or national median for its kind, or a quality designation beyond the licence that is '
         'earned on measured results (a verified trauma centre, a certified stroke or cancer centre, Baby-Friendly, NAEYC '
         'accreditation, Pathway to Excellence).'),
        ('bronze', 'Measured results published found in web search',
         'It publishes measured results of its own care or teaching with the figures (readmission, infection or recovery '
         'rates, graduation or job-placement rates, test-score growth, a satisfaction survey with its response count), or an '
         'outside body rates it at the middle of its scale (CMS 3 stars).')]),
    # 9.34.0, the same go-ahead. Serving the Most Vulnerable counts who is served and how many; nothing counted what it costs
    # them. A clinic that turns no one away and a college that charges low-income families nothing read like their
    # neighbours. Counted here: free and reduced-price access as a share and as a rule, never the dollar totals and head
    # counts that set a level in Serving the Most Vulnerable.
    ('affordable_access', 'impact', 'Affordability & Free Access',
     'How far people who cannot pay can still use what it offers: care free or priced by income, charity care as a share of '
     'its spending, free services, tuition-free places, the share of its students from low-income families and what they '
     'pay. Shares, prices and rules count here; the totals of people or dollars that set a level in Serving the Most '
     'Vulnerable are not counted again. A discount, sale, coupon, loyalty scheme, free trial or freemium tier of a '
     'commercial product never counts, nor a payment plan or a loan, nor insurance it accepts. An outside finding in the '
     'evidence that it sued or sent patients or students to collections over bills they could not pay, or denied care it '
     'owed, caps this at Bronze.', [
        ('titanium', 'Free to everyone it serves at national scale found in web search',
         'Everything it offers is free to everyone it serves, by rule (it never bills patients or families, charges no '
         'tuition, or is free at the point of use), and an outside source counts 100,000 or more people a year served that '
         'way.'),
        ('platinum', 'Free or income-priced for all found in web search',
         'Its main service is free, or priced by income for everyone, by rule (a free clinic or hospital, a federally '
         'qualified health centre that turns no one away, a tuition-free college or school, legal aid, a public library '
         'system), confirmed by an outside source; or it meets the full financial need of every student it admits; or '
         'charity care is 10% or more of its spending (Form 990 Schedule H, audited accounts).'),
        ('gold', 'A large share served free or at reduced price, by outside data, found in web search',
         'Government data, audited accounts or an outside source show a large share served free or cheaply: charity care of '
         '5% or more of its spending, half or more of its patients uninsured or on Medicaid with a sliding fee for the rest, '
         '50% or more of its undergraduates on Pell grants, an average net price of $5,000 a year or less for families '
         'earning under $30,000, or free tuition for every student under a stated family income.'),
        ('silver', 'Counted free or reduced-price access found in web search',
         'It counts what it gave free or at reduced price: a sliding fee or financial-assistance policy with its income '
         'limits and the people or share who used it, charity care of 2% or more of its spending, 35% or more of its '
         'undergraduates on Pell grants, scholarships or aid to half or more of its students, or a free programme with 1,000 '
         'or more people a year.'),
        ('bronze', 'A free or income-priced way in found in web search',
         'A named free or reduced-price way to use what it offers, with its terms: a sliding fee scale, a financial-'
         'assistance policy with its income limits, named scholarships or bursaries, a free clinic day, free admission or '
         'membership for people on low incomes.')]),
    # 9.34.0, the same go-ahead. The ten climate and clean-energy employers of the day averaged one medal, three in ten none:
    # the environment category reads an employer's own footprint, and its core-business clause stops at one level. Counted
    # here: what its products, projects or services have delivered for others.
    # 9.74.0 (the owner, 2026-10-17: "we should also add a question for carbon emissions avoided (or equivalant harm prevented
    # in other environmental areas)"): environmental harm its products or services prevent beyond carbon counts here too,
    # each measure at lines meaning about the same harm as the CO2e line of the level (python/experiments/
    # 2026-10-18_environmental_harm_equivalence.ipynb): waste diverted from landfill or prevented at about 1 t CO2e a tonne
    # (EPA WARM, a blend of materials), plastic avoided at about 2 t CO2e a tonne (WARM's plastics), air pollutants or hazardous substances
    # prevented by their damage per tonne against the social cost of carbon (EPA benefit-per-ton estimates: about 100 t of
    # NOx, SO2 or PM2.5 for the damage of 10,000 t CO2e), water saved or reused at about 10 million m3 for 10,000 t CO2e
    # (the energy of supplying and treating it gives about 29 million m3; the line is lower for scarcity, my choice,
    # flagged), and natural land kept from conversion at nature_protected's acreage lines. One measure sets the level,
    # never the sum of two counts of the same activity. Removal (a clean-up, waste taken out of nature) stays under Nature &
    # Animals Protected, and its own footprint under Environmental Stewardship & Climate Action.
    ('climate_solutions', 'impact', 'Climate & Environmental Harm Prevented',
     'What its products, projects or services have delivered against climate change and other environmental harm, counted: '
     'renewable or other carbon-free power built or run, energy stored or saved, emissions avoided by what it sells, carbon '
     'removed and stored, homes and buildings retrofitted or weatherised, electric vehicles, chargers or heat pumps put into '
     'use; and harm prevented beyond carbon by what it sells or runs for others: waste diverted from landfill or prevented '
     '(recycling, composting, reuse, refurbishment), plastic avoided, water saved, reused or recycled, air pollutants or hazardous substances '
     'kept out of the air, water or soil (emission controls, hazardous waste destroyed or recycled rather than dumped), and '
     'natural land kept from conversion. Delivered and counted: a pipeline, an order book, a target, capacity announced or '
     'under development, or offsets it bought never counts (funded plans count under Investment in Future Impact). Its own '
     'emissions, waste and water use count under Environmental Stewardship & Climate Action, which it may hold as well; '
     'waste or pollution removed from nature (a clean-up) and land it protects or restores itself count under Nature & '
     'Animals Protected; a law or commitment it won from others under Advocacy & Systems Change. Ordinary waste collection '
     'to landfill, drinking water supplied as a utility\'s ordinary service, fossil gas, "clean coal", and biofuels from '
     'food crops never count. One measure sets the level, never two counts of the same activity added up. Since 9.90.0 (the '
     'owner, 2026-10-20) levels go in half-steps by the yearly figure; a figure from its own report alone sits one full level '
     'below a verified one, and the better of the absolute and the per-staff level counts (medal_steps).', stepped_levels('climate_solutions')),
    # 9.34.0, the same go-ahead. Blood centres, organ procurement organisations, marrow registries, tissue, eye and milk
    # banks and transplant programmes serve patients they never see, through other hospitals: Essential Needs counted them
    # by their donors or not at all.
    ('donation_transplant', 'impact', 'Donation & Transplant',
     'What it makes possible through voluntary donation: blood, platelets and plasma collected and supplied, organs '
     'recovered and transplanted, tissue, corneas, marrow, stem cells and donor milk provided, and donors registered. '
     'Counted from an organisation that collects, recovers, matches, banks or transplants as its own work. Plasma bought '
     'from paid sellers for making medicines never counts above Bronze, and a donation drive it hosts for another '
     'organisation, or staff who give blood, never counts. The same patients are not counted again under Essential Needs & '
     'Health.', [
        ('titanium', 'A national blood, organ or marrow system found in web search',
         'Outside sources report a national system: 1 million or more units of blood a year, 5,000 or more organs '
         'transplanted or recovered a year, or a registry of 10 million or more donors, with results reported to a '
         'regulator or a national registry.'),
        ('platinum', 'Donation or transplant at national scale found in web search',
         'It is its main work or a leading programme of its kind, and an outside source reports 100,000 or more units of '
         'blood a year, 1,000 or more organs transplanted or recovered a year, 1 million or more registered donors, or the '
         "top tier of its regulator's performance measure (a CMS Tier 1 organ procurement organisation)."),
        ('gold', 'Donation or transplant at scale, reported by an outside source, found in web search',
         'An outside source (a transplant registry, a regulator, an accrediting body, news) or its audited report gives '
         '10,000 or more units a year, 100 or more organs transplanted or recovered a year, 1,000 or more tissue, cornea or '
         'marrow grafts a year, or transplant survival at or above the expected rate in registry data.'),
        ('silver', 'Counted donations or transplants found in web search',
         'Its own report counts 1,000 or more units of blood a year, 10 or more organs transplanted or recovered a year, 100 '
         'or more tissue, cornea, marrow or milk donations a year, or names its accreditation for the work (AABB, FACT, '
         'AATB, EBAA, HMBANA, an organ-procurement or transplant-centre certification).'),
        ('bronze', 'A donation or transplant programme with a counted result found in web search',
         'A named blood, organ, tissue, marrow or milk programme of its own, with at least one counted result (units, '
         'donors, transplants, patients supplied).')]),
]
BY_KEY = {key: (score, label, ask, levels) for key, score, label, ask, levels in CATEGORIES}
# 9.35.0: a category merged into another. It stays in CATEGORIES so the answers that hold it score as they did; it is
# asked of nobody (impact_call.questions, the hand tool's medals), and its level counts under the one it joined.
MERGED_INTO = {'accessibility': 'inclusive_workforce'}
IMPACT_KEYS = [key for key, score, *_ in CATEGORIES if score == 'impact']
# The categories whose work Impact Measurement measures: Measurement never stands above the best medal among these.
OUTCOME_KEYS = [key for key in IMPACT_KEYS if key not in ('reach', 'impact_measurement')]
# The people-serving categories whose people Reach counts (a big ordinary business doesn't earn Reach by its customers
# alone, nor by its research, giving or suppliers). Until 9.73.0 Reach also never stood above the best medal among these.
PEOPLE_KEYS = ['essential_needs', 'serving_vulnerable', 'customers_empowered', 'human_rights', 'inclusive_workforce',
               'accessibility', 'tech_safety', 'civic_infrastructure']

# The two categories that can subtract (their lower levels asked in the main call, from the risk and safety searches; their
# Platinum and Titanium in the impact call). The tray's medals follow rank, as before: nothing found is Gold.
# The lower levels' points as v10's answers cost on the shown Impact score (2026-10-07_v11_benchmark: isolated about 0, serious
# about -7.5, systemic -18 to -35 with its red flag): the owner kept these levels as they were.
SAFETY = ('harm_to_people_served', 'Safety & Harm Reduction',
          'The safety of the customers, patients, children or clients it serves, and the harm its work prevents beyond its own '
          'operations.', [
              ('leads_harm_reduction', 8, 'Major harm reduction found in web search',
               'No safety matters found, and reducing serious harm is central to its work, with results an outside source reports '
               'for 100,000 or more people a year or at state, national or global scale (an evaluated violence-prevention or '
               'justice programme); or the top independent safety rating everywhere it is rated.'),
              ('reduces_harm', 5, 'Harm reduction with counted results found in web search',
               'No safety matters found, and a precautionary recall or warning before anyone was reported hurt, or a programme '
               'that reduces harm to people beyond its own operations (violence prevention, self-defence training, peace '
               'advocacy, overdose or suicide prevention, accident or injury prevention) with a counted result: 1,000 or more '
               'people a year, or several counties.'),
              ('none_found', 0, 'No safety matters found in web search', 'No safety matters involving the people it serves.'),
              # 9.6.0: a "major" case counted: a class action, or a suit with $1 million or more at stake (the class-action rule's line).
              ('isolated', -1, 'No regulator findings, class actions or $1M+ suits found in web search',
               'One incident or complaint of harm to the people it serves, with no regulator finding, no class action and no suit '
               'with $1 million or more at stake.'),
              ('serious', -8, 'No repeated incidents across sites found in web search',
               'A death, abuse or serious injury tied to its care, products or services, or a regulator finding, a class action or a '
               'suit with $1 million or more at stake about harm to the people it serves.'),
              ('systemic', -20, 'Baseline',
               'Harm to the people it serves as a pattern: 3 or more separate serious incidents, at 2 or more sites, or a '
               'regulator or court finding of systemic failure.')])
ENVIRONMENT = ('environment', 'Environmental Stewardship & Climate Action',
               'Its environmental record and measured climate action.', [
                   ('climate_leader', 8, 'Climate leadership with verified results found in web search',
                    'No environmental matters found, and a measured cut of 50% or more in its own emissions verified by an outside '
                    'party, a CDP A score, or its core business cuts emissions or restores nature at scale, by figures it or an '
                    'outside source reports: 1,000,000 tonnes of CO2e a year avoided or removed, 1 GW or more of renewable or other '
                    'carbon-free power (nuclear counts), or 100,000 hectares or more protected or restored, or $1 billion or more '
                    'invested in or lent to renewable or other carbon-free power.'),
                   ('stewardship', 5, 'Measured climate action found in web search',
                    # 9.34.0: 2 of 923 hand answers held an upper level. A validated target together with a measured cut was asked
                    # of everyone; either now counts, and so do the raters hospitals and universities are rated by.
                    'No environmental matters found, and measured action: a target validated by the Science Based Targets '
                    'initiative, a measured cut of 25% or more in its own emissions from a stated base year with the figures, 100% '
                    'renewable electricity, a CDP climate score of A-, ISO 14001 for all its main operations, or a high rating from '
                    'an outside sustainability rater (AASHE STARS Gold or Platinum, EcoVadis Gold or Platinum, a Practice Greenhealth '
                    'Top 25 or Emerald award, LEED Gold or Platinum for most of its buildings); or, with no environmental matters '
                    'found, its core business is a climate solution (renewable or other carbon-free power, energy storage, energy '
                    'efficiency, electrified transport, carbon removal, or financing them), with figures it or an outside source '
                    'reports (capacity installed or financed, tonnes avoided), at any scale.'),
                   ('none_found', 0, 'No environmental matters found in web search', 'No environmental matters in the evidence.'),
                   ('minor', -3, 'No environmental violations found in web search',
                    "An environmental allegation or lawsuit not yet resolved, or a regulator's or advertising authority's ruling "
                    'that its environmental claims misled.'),
                   ('significant', -8, 'No major environmental damage found in web search',
                    "An environmental violation or penalty under $1 million, a regulator's finding of environmental damage, or "
                    'selling road fuel as a main line of its business.'),
                   ('major', -20, 'Baseline',
                    "Major environmental damage: an environmental penalty of $1 million or more, or a court's or regulator's finding "
                    'of serious damage (a major spill, contaminated drinking water).'),
                   ('severe', -20, 'Baseline',
                    'Its core business is extracting or refining fossil fuels, or burning coal for power.')])
SUBTRACTING = {SAFETY[0]: SAFETY, ENVIRONMENT[0]: ENVIRONMENT}
UPPER = {SAFETY[0]: ('leads_harm_reduction', 'reduces_harm'), ENVIRONMENT[0]: ('climate_leader', 'stewardship')}

# Not a category: what hides the employer and voids its Impact medals (Area of Impact's harmful levels, 8.29.0 and the owner's
# 2026-10-06 decision; v10's `harm: severe`, which hid as well). Fossil fuels moved to the environment's `severe` (which hides,
# as v10's did); harm to the people it serves is Safety's.
HARMFUL_BUSINESS = ('harmful_business', [
    # 9.35.1 (the owner, 2026-10-12: "Police, prisons and immigration enforcement: these should earn bottom marks whenever
    # possible. One exception: if the policing is explicitly de-escalation & increasing of peace"; 8.49.0 had hidden armed forces
    # and police by the same reasoning): enforcement as an organisation's own main work is `core`.
    ('core', 'its core business is making weapons or weapon parts, predatory lending, gambling, crypto or surveillance, or '
             'harms children; or its main work is policing, running prisons, jails or immigration detention, probation or '
             'parole, or border or immigration enforcement (a body whose stated main work is de-escalation and keeping the '
             'peace without force is `none`)'),
    ('ties', 'its core business is none of those, but any part of it, however small, earns money from military, defence or police '
             'force: weapons or their parts, parts or equipment for military vehicles, aircraft, ships or satellites, military '
             'training, intelligence, surveillance or mission systems, maintaining military equipment, or being mainly a defence '
             'contractor; or from crypto or gambling (as a supplier too). Ordinary, non-violent goods or services the military '
             'buys like any customer (medical supplies, clothing, food, moving, general software or IT, facilities) count only '
             "when they are over 10% of its revenue; a university's or hospital's military research grants count only when they "
             'are over 30% of its grants or the research improves weapons'),
    ('none', 'none of these')])
HARMFUL_POINTS = {'core': -40, 'ties': -8, 'none': 0}
# 9.15.0: only a core harmful business voids the Impact medals. `ties` (a smaller part of the business) had voided them too,
# pinning 81 of the vibe pool's employers at Impact 50 whatever they do (a digital bank, a bird-strike radar maker, a tribal
# contractor funding its nation's services); it now takes 8 and keeps its medals (hidden half's Impact 0.757 -> 0.78).
HARMFUL_VOIDS = ('core',)

# Org Health's Openness becomes Governance (asked in the main call): (level, goodness, tray name, threshold), best first. The
# goodness ladder keeps Openness's (high 1.0, self_auditing 1.307) so its fitted points carry over: shown points over Reports =
# (goodness - 1) x 13.03 (Openness's points per unit x the stretch), so Certified +4 (Platinum), Exemplary +6 (Titanium) and
# Oversight +2 (Gold), as TOP_TIER_POINTS gives new medals.
GOVERNANCE = ('governance', 'Governance Transparency & Ethical Oversight',
              'Independent board oversight, published reports and filings, anti-corruption policies, and open disclosures to '
              'shareholders and stakeholders.', [
                  ('exemplary', 1.46, 'Exemplary disclosure found in web search',
                   'An outside check of its governance or ethics (as Certified), and it publishes its executive-to-worker pay '
                   'ratio and stakeholder reporting checked by an outside auditor (a GRI or ISSB report with external assurance).'),
                  ('certified', 1.307, 'Independently checked governance found in web search',
                   'An outside check of its governance or ethics: ISO 37001 anti-bribery certification, an Ethisphere World\'s Most '
                   'Ethical Companies listing, B Corp certification, a governance rating in the top quarter from a rating '
                   'agency, a nonprofit governance seal or rating (Candid Gold or Platinum, BBB Wise Giving accreditation, Charity '
                   "Navigator 4 stars or a score of 90 or more), accreditation by its field's standards body (the Council on "
                   'Accreditation, the Land Trust Accreditation Commission, a museum or zoo accreditor), or a regulator\'s top '
                   'grade for how it is led (a CQC "well-led" Outstanding).'),
                  ('oversight', 1.15, 'Independent board oversight found in web search',
                   'It publishes annual reports or filings, and has a board with a majority of independent members, a published '
                   'code of ethics or anti-corruption policy, and a whistleblower channel.'),
                  ('reports', 1.0, 'Published reports or filings found in web search',
                   'It publishes annual reports or accounts, or files them publicly (an SEC 10-K, an IRS Form 990, Companies House '
                   'or charity-register accounts).'),
                  ('named', 0.65, 'Named leadership found in web search', 'Its leaders or owners are named in public sources.'),
                  ('opaque', 0.05, 'Baseline', 'Neither its leaders nor its owners are named in public sources.')])
GOVERNANCE_TIERS = ('exemplary', 'certified')   # asked in the tier call, over `oversight` or `reports`
# v10's Openness levels as Governance's (reading v10 answers): high -> reports, moderate -> named, low -> named, opaque.
FROM_TRANSPARENCY = {'self_auditing': 'certified', 'high': 'reports', 'moderate': 'named', 'low': 'named', 'opaque': 'opaque'}

# The questions v11 removes from v10's Impact (the owner's list and my questions' answers), and the two Org Health
# questions it stops scoring (asked still: a cited scam or pay-to-work answer hides the employer).
REMOVED_IMPACT = ['impact_area', 'cause_legitimacy', 'mission_centrality', 'mission_first', 'immediacy', 'depth_of_need',
                  'life_changing', 'systemic_change', 'impact_legacy', 'impact_washing', 'potential_payoff', 'innovation',
                  'harm_reduced', 'scale_of_reach', 'quantified_impact', 'harm']
UNSCORED_AUDIT = ['posting_legitimacy', 'hiring_model']
# v10 keys that live on under v11 names.
RENAMED = {'scale_of_reach': 'reach', 'quantified_impact': 'impact_measurement', 'innovation': 'research_innovation',
           'harm': 'environment', 'transparency': 'governance'}


def thresholds():
    """{key: {level: threshold}} for every v11 level: the prompt's definitions and the tray's text."""
    out = {key: {level: text for level, _, text in levels} for key, _, _, _, levels in CATEGORIES}
    for key, _, _, levels in (SAFETY, ENVIRONMENT):
        out[key] = {level: text for level, _, _, text in levels}
    out[GOVERNANCE[0]] = {level: text for level, _, _, text in GOVERNANCE[3]}
    return out


def medal_rank(level):
    """A level's metal's place among MEDALS (-1 for none): a half-step counts as its metal, Diamond as Titanium (9.90.0; the
    caps compare metals, and Impact Measurement's top is Titanium)."""
    level = 'titanium' if level == 'diamond' else medal_steps.metal(level) if isinstance(level, str) else level
    return MEDALS.index(level) if level in MEDALS else -1


def is_level(key, level):
    """Whether a level is one of a medal question's: the metals, or for a stepped question (medal_steps) its half-steps."""
    return level in MEDALS or (key in medal_steps.STEPPED and level in medal_steps.STEPS)


# Reach's levels as counts (9.52.0's cap exception read them; kept as the levels' numbers, hand_score.REACH_FLOORS).
REACH_FLOORS = {'titanium': 1_000_000, 'platinum': 100_000, 'gold': 10_000, 'silver': 1_000, 'bronze': 100}
_NUMBER_WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
                 'eleven': 11, 'twelve': 12, 'fifteen': 15, 'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50, 'hundred': 100,
                 'a hundred': 100, 'half': 0.5}
_SCALES = {'billion': 1e9, 'bn': 1e9, 'million': 1e6, 'mn': 1e6, 'mio': 1e6, 'm': 1e6, 'thousand': 1e3, 'k': 1e3}


# 2026-10-14: digit groups split by a comma, a space (also no-break and thin spaces), an apostrophe or (European) a dot are one
# number: "203 379 residents" is 203,379, not 379; "203.379 Einwohner" is 203,379. A lone dot group before a scale word stays a
# decimal ("1.500 million" is 1.5 million). Groups: 1 grouped digits, 2 their separator, 3 a decimal tail, 4 a plain number, 5 scale.
_COUNT = (r"(?<![\d.,])(?:(\d{1,3}(?:([,. \u00a0\u202f\u2009'\u2019])\d{3})(?:\2\d{3})*)([.,]\d+)?|(\d+(?:[.,]\d+)?))(?!\d)"
          r'\s*(billion|bn|million|mn|mio|m|thousand|k)?\b')


def _count_number(grouped, sep, tail, plain, scale):
    if not grouped:
        return float(plain.replace(',', '.'))
    if sep == '.' and scale and not tail and grouped.count('.') == 1:
        return float(grouped)
    return float(grouped.replace(sep, '')) + (float('0.' + tail[1:]) if tail else 0.0)


def stated_count(text):
    """The largest count of people a fact states (MedalScorecard.ts statedCount), else None."""
    import re
    if not isinstance(text, str) or not text:
        return None
    found = []
    for m in re.finditer(_COUNT, text, re.I):
        scale = m.group(5)
        found.append(_count_number(*m.group(1, 2, 3, 4), scale) * (_SCALES[scale.lower()] if scale else 1))
    for word, scale in re.findall(r'\b(a hundred|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|hundred|half)\s+(?:a\s+)?(billion|million|thousand)\b', text, re.I):
        found.append(_NUMBER_WORDS[word.lower()] * _SCALES[scale.lower()])
    return max(found) if found else None




# Medals that never count above the best medal among others. Reach was held to the best people-serving medal (PEOPLE_KEYS)
# until 9.73.0 (9.52.0 let a cited count past it); the owner removed that cap on 2026-10-17.
CAPPED = {'impact_measurement': OUTCOME_KEYS}


def effective_levels(impact):
    """{key: level} of the Impact categories as they count: Impact Measurement no higher than the best medal among
    OUTCOME_KEYS; with a harmful business, no medal counts. Reach counts at the level its answer was given on the evidence
    (9.73.0, the owner, 2026-10-17: "Remove the cap & base the reach medals awarded based on the evidence only"): it is no
    longer held to the best people-serving medal."""
    impact = impact or {}
    levels = {key: impact.get(key) if is_level(key, impact.get(key)) else NONE_FOUND for key in IMPACT_KEYS}
    for key, under in CAPPED.items():
        best = max((medal_rank(levels[other]) for other in under), default=-1)
        if medal_rank(levels[key]) > best:
            levels[key] = MEDALS[best] if best >= 0 else NONE_FOUND
    if impact.get('harmful_business') in HARMFUL_VOIDS:
        levels = {key: NONE_FOUND for key in levels}
    return levels


def impact_points(impact, size=None):
    """[(key, level, points)] behind an employer's Impact score: its medals as they count (category_points), its two
    subtracting categories (read for its size: signed_points), and a harmful business."""
    impact = impact or {}
    out = [(key, level, category_points(key, level)) for key, level in effective_levels(impact).items()]
    harmful = impact.get('harmful_business') in HARMFUL_VOIDS
    for key, (_, _, _, levels) in SUBTRACTING.items():
        level = impact.get(key)
        points = signed_points(key, level, next((p for name, p, _, _ in levels if name == level), 0), size)
        out.append((key, level, min(points, 0) if harmful else points))
    kind = impact.get(ORG_TYPE_KEY) if impact.get(ORG_TYPE_KEY) in dict(ORG_TYPES) else NONE_FOUND
    out.append((ORG_TYPE_KEY, kind, 0.0 if harmful else TYPE_POINTS.get(kind, 0.0)))
    business = impact.get('harmful_business')
    if business in HARMFUL_POINTS:
        out.append(('harmful_business', business, HARMFUL_POINTS[business]))
    return out


def rebalanced(value, knots):
    """A value through re-balance knots (CompanyScorecard.ts rebalanced): straight lines between them."""
    if not knots or len(knots) < 2:
        return value
    for (x0, y0), (x1, y1) in zip(knots, knots[1:]):
        if value <= x1:
            return y1 if x1 == x0 else y0 + (value - x0) * (y1 - y0) / (x1 - x0)
    return knots[-1][1]


def impact_score(impact, knots=None, size=None):
    """BASE plus the points (impact_points), kept within SCORE_RANGE, then re-balanced (`knots`, default IMPACT_REBALANCE)."""
    low, high = SCORE_RANGE
    raw = float(max(low, min(high, BASE + sum(points for _, _, points in impact_points(impact, size)))))
    return float(rebalanced(raw, IMPACT_REBALANCE if knots is None else knots))


def side_points(answers):
    """{'audit': points, 'qualityOfLife': points}: Executive Compensation's and Worker Ownership's medal points."""
    out = {'audit': 0.0, 'qualityOfLife': 0.0}
    for key, score, *_ in CATEGORIES:
        if score in out:
            out[score] += SIDE_POINTS.get(((answers or {}).get(score) or {}).get(key), 0)
    out['audit'] += OWNERSHIP_POINTS.get(((answers or {}).get('audit') or {}).get(OWNERSHIP_KEY), 0.0)   # 9.14.0
    return out



# ── The exported scorecard (server CompanyScorecard.ts reads `medals`) ─────────────────────────────────────────────────────
MEDAL_NAMES = ['Baseline', 'Bronze', 'Silver', 'Gold', 'Platinum', 'Titanium', 'Diamond']   # server CompanyScorecard.ts MEDALS (9.90.0: Diamond)
# Safety's and the environment's levels as medals, best first (the tray's rule: nothing found is Gold; every shown level adds
# a share, so the worst shown level is the Baseline; a fossil-fuel business, `severe`, is hidden on the live site).
SIGNED_MEDALS = {SAFETY[0]: ['Titanium', 'Platinum', 'Gold', 'Silver', 'Bronze', 'Baseline'],
                 ENVIRONMENT[0]: ['Titanium', 'Platinum', 'Gold', 'Silver', 'Bronze', 'Baseline', 'Baseline']}
CONTEXT_KEYS = [HARMFUL_BUSINESS[0]] + UNSCORED_AUDIT
BASELINE_LINE = 'The starting level: each level above it adds points.'   # export_scorecard.BASELINE's   # asked and stored (they hide), never scored or shown as a medal


def category_points(key, level):
    """An Impact category's points for a level: 9.15.0's fitted points (LEVEL_POINTS), else its ladder times its weight (9.13.0,
    CATEGORY_WEIGHTS)."""
    if key in LEVEL_POINTS:
        return LEVEL_POINTS[key].get(level, 0.0)
    return round(POINTS.get(level, 0) * CATEGORY_WEIGHTS.get(key, 1.0), 4)


def signed_points(key, level, points, size=None):
    """Safety's and the environment's points for a level: 9.15.0's fitted points (LEVEL_POINTS, every size alike), else read
    for the employer's size: a deduction (harm_scale) or a top level (top_scale)."""
    if key in LEVEL_POINTS:
        return LEVEL_POINTS[key].get(level, 0.0)
    if points < 0:
        return round(points * harm_scale(key, level, size), 4)
    return round(points * top_scale(key, size), 4) if points > 0 else points


def medal_questions(size=None):
    """[{key, owner, label, ask, levels: [{name, points, medal, shown, takes}]}], best level first, for every question v11
    scores by medals: the categories (Impact's points, or the side points in Org Health and Quality of Life), Safety and
    the environment. size: an employer's organisation_size (a large employer's deductions read for its size)."""
    out = []
    for key, owner, label, ask, levels in CATEGORIES:
        points = (lambda level: category_points(key, level)) if owner == 'impact' else (lambda level: SIDE_POINTS[level])
        out.append({'key': key, 'owner': owner, 'label': label, 'ask': ask,
                    'levels': [{'name': level, 'points': points(level), 'medal': medal_steps.medal_index(level), 'shown': shown,
                                'takes': text, **({'step': medal_steps.step(level)} if key in medal_steps.STEPPED and medal_steps.step(level) else {})}
                               for level, shown, text in levels]
                    + [{'name': NONE_FOUND, 'points': 0, 'medal': 0, 'shown': 'Baseline', 'takes': ''}]})
    for key, label, ask, levels in (SAFETY, ENVIRONMENT):
        out.append({'key': key, 'owner': 'impact', 'label': label, 'ask': ask,
                    'levels': [{'name': level, 'points': signed_points(key, level, points, size), 'medal': MEDAL_NAMES.index(medal),
                                'shown': shown, 'takes': text}
                               for (level, points, shown, text), medal in zip(levels, SIGNED_MEDALS[key])]})
    out.append(org_type_question())
    out.append(ownership_question())
    return out


def medals_config(size=None):
    """The `medals` block of the exported scorecard: everything the server needs to score and show v11's medals (for an
    employer of this size: a large one's in bySize)."""
    key, levels = HARMFUL_BUSINESS
    return {'version': 'v11', 'base': BASE, 'range': list(SCORE_RANGE), 'noneFound': NONE_FOUND,
            'questions': [{'key': q['key'], 'owner': q['owner'], 'levels': [{'name': l['name'], 'points': l['points'], 'medal': l['medal'],
                                                                             **({'step': l['step']} if 'step' in l else {})}
                                                                            for l in q['levels']]} for q in medal_questions(size)],
            # Impact Measurement never stands above the best medal among these (effective_levels); Reach is uncapped since 9.73.0.
            'capped': CAPPED,
            'harmful': {'key': key, 'points': HARMFUL_POINTS, 'voids': list(HARMFUL_VOIDS)},
            # Not shown in the tray: the level it can't reach without hiding (environment `severe`).
            'hiddenLevels': {ENVIRONMENT[0]: ['severe']}}


def explain_impact(impact, knots=None, size=None):
    """(start, [(key, level, share)], floor, final): the Impact score as the tray shows it, the start and every share 0 or
    more. The start is BASE with each question's lowest level (Safety's and the environment's are below nothing found);
    each answer adds its points over its question's lowest. What a harmful business takes, or what lies above the range's
    top, comes out of the shares (scaled down); with too little to scale, the start comes down to the score (2026-10-07:
    a harmful business's points had made the start negative). Matches MedalScorecard.ts medalShares."""
    impact = impact or {}
    levels = effective_levels(impact)
    start = float(BASE)
    steps = []
    for q in medal_questions(size):
        if q['owner'] != 'impact':
            continue
        lowest = min(l['points'] for l in q['levels'])
        start += lowest
        if q['key'] in SUBTRACTING or q['key'] == ORG_TYPE_KEY:
            level = impact.get(q['key']) if impact.get(q['key']) in {l['name'] for l in q['levels']} else NONE_FOUND
            if impact.get('harmful_business') in HARMFUL_VOIDS:
                level = level if next(l['points'] for l in q['levels'] if l['name'] == level) <= 0 else NONE_FOUND
        else:
            level = levels[q['key']]
        steps.append((q['key'], level, next(l['points'] for l in q['levels'] if l['name'] == level) - lowest))
    low, high = SCORE_RANGE
    total = sum(share for _, _, share in steps)
    final = float(max(low, min(high, start + HARMFUL_POINTS.get(impact.get('harmful_business'), 0) + total)))
    if start + total > final:
        if total > 0 and final >= start:
            steps = [(key, level, share * (final - start) / total) for key, level, share in steps]
        else:
            start, steps = final, [(key, level, 0.0) for key, level, _ in steps]
    floor = max(0.0, final - start - sum(share for _, _, share in steps))
    # The re-balance: a lowering scales the start, shares and floor; a lift is a line of its own (not returned here).
    shown = float(rebalanced(final, IMPACT_REBALANCE if knots is None else knots))
    if shown < final and final > 0:
        scale = shown / final
        start, floor, steps = start * scale, floor * scale, [(key, level, share * scale) for key, level, share in steps]
    return start, steps, floor, shown


def candidate_config(v10, as_of=None):
    """Scorecard v11's exported config, made from v10's (export_scorecard.py's scorecard.json): Org Health and Quality of
    Life keep v10's fitted points (Openness's weight carries Governance; This Posting and Pay Model fold into the intercept
    at their ordinary answers, and their penalties go: a cited scam or pay to work hides instead); Impact is scored by its
    medals (`medals`), with none of v10's Impact points, penalties, floors or re-balance; the new categories are questions
    of kind `medal`, and the hiding-only answers of kind `context`."""
    import copy
    config = copy.deepcopy(v10)
    config['scorecardVersion'], config['promptVersion'] = 'v11', '9.0'
    if SIDE_REBALANCE:
        config['rebalance'] = {**(config.get('rebalance') or {}), **{score: [list(knot) for knot in knots] for score, knots in SIDE_REBALANCE.items()}}
    gov_key, gov_label, gov_ask, gov_levels = GOVERNANCE
    governance = {'key': gov_key, 'kind': 'ordinal', 'unknown': True, 'fallback': 'unknown',
                  'levels': [{'name': name, 'goodness': goodness, 'cite': name in GOVERNANCE_TIERS} for name, goodness, _, _ in gov_levels]}
    # Org Health: Governance in Openness's place (same weight per unit of goodness), This Posting and Pay Model as context.
    points = config['points']['audit']
    reference = config['reference']['questions']
    for key in UNSCORED_AUDIT:
        question = next(q for q in config['questions']['audit'] if q['key'] == key)
        goodness = next(l['goodness'] for l in question['levels'] if l['name'] == reference[key])
        for feature in (key, f'{key}?'):
            if feature in points['features']:
                i = points['features'].index(feature)
                points['intercept'] += points['weights'][i] * (goodness if feature == key else 0)
                del points['features'][i], points['weights'][i]
        question.update({'kind': 'context'})
    means = config.get('featureMeans', {})
    if 'audit' in means:
        names = v10['points']['audit']['features']
        means['audit'] = [m for name, m in zip(names, means['audit']) if name in points['features'] or name in ('transparency', 'transparency?')]
    points['features'] = [{'transparency': gov_key, 'transparency?': f'{gov_key}?'}.get(name, name) for name in points['features']]
    config['questions']['audit'] = [governance if q['key'] == 'transparency' else q for q in config['questions']['audit']]
    reference[gov_key] = FROM_TRANSPARENCY[reference.pop('transparency')]
    config['penalties'] = [p for p in config['penalties'] if p['score'] != 'impact' and not set(p['when']) & set(UNSCORED_AUDIT)]
    # The new categories and Impact: medal questions (no fitted points), and the hiding-only answer.
    medal_qs = medal_questions()
    for q in medal_qs:
        if q['owner'] != 'impact':
            config['questions'][q['owner']].append({'key': q['key'], 'kind': 'medal', 'unknown': False, 'fallback': NONE_FOUND,
                                                    'levels': [{'name': l['name'], 'goodness': l['points'], 'cite': l['name'] != NONE_FOUND} for l in q['levels']]})
    config['questions']['impact'] = [{'key': q['key'], 'kind': 'medal', 'unknown': False, 'fallback': NONE_FOUND,
                                      'levels': [{'name': l['name'], 'goodness': l['points'], 'cite': l['name'] != NONE_FOUND} for l in q['levels']]}
                                     for q in medal_qs if q['owner'] == 'impact']
    key, levels = HARMFUL_BUSINESS
    config['questions']['impact'].append({'key': key, 'kind': 'context', 'unknown': False, 'fallback': 'none',
                                          'levels': [{'name': name, 'goodness': HARMFUL_POINTS[name], 'cite': name != 'none'} for name, _ in levels]})
    config['points']['impact'] = {'intercept': float(BASE), 'features': [], 'weights': []}
    knots = IMPACT_REBALANCE
    config['featureMeans']['impact'] = []
    for name in ('floors',):
        config[name] = [rule for rule in config[name] if rule['score'] != 'impact']
    config['impliedLevels'] = [rule for rule in config.get('impliedLevels', []) if rule['score'] != 'impact']
    for name in ('rebalance', 'lift', 'neutral', 'trustAt', 'ceilingTop', 'stretch'):
        if isinstance(config.get(name), dict):
            config[name].pop('impact', None)
    if knots:
        config.setdefault('rebalance', {})['impact'] = [list(knot) for knot in knots]
    for name in ('agency', 'missionSources', 'harmfulIndustry'):
        config.pop(name, None)
    config['reference']['questions'] = {k: v for k, v in reference.items() if k not in REMOVED_IMPACT and k != 'harm_to_people_served'}
    config['reads'] = []   # v10's answers have no medals: v11 scores only its own
    config['medals'] = medals_config()
    # Words for the tray: each medal question's label, ask, its levels' thresholds and names ("... found in web search").
    labels = config['labels']['questions']
    for key in REMOVED_IMPACT + ['transparency', 'impact_area']:
        labels.pop(key, None)
        config['citationCues'].pop(key, None)
    labels[gov_key] = {'label': gov_label, 'ask': gov_ask, 'levels': {name: text for name, _, _, text in gov_levels},
                       'names': {name: shown for name, _, shown, _ in gov_levels}}
    config['citationCues'][gov_key] = {'ask': gov_ask, 'levels': {name: text for name, _, _, text in gov_levels}}
    for q in medal_qs:
        # A level below nothing found (Safety's and the environment's findings) is shown by what the research didn't find,
        # never by its finding (the tray's no-accusations rule); citationCues keep every definition, for the checks.
        shown_line = lambda l: l['takes'] if l['points'] >= 0 else (l['shown'] if l['shown'] != 'Baseline' else BASELINE_LINE)
        labels[q['key']] = {'label': q['label'], 'ask': q['ask'], 'levels': {l['name']: shown_line(l) for l in q['levels']},
                            'names': {l['name']: l['shown'] for l in q['levels']}}
        config['citationCues'][q['key']] = {'ask': q['ask'], 'levels': {l['name']: l['takes'] for l in q['levels']}}
    # (By name: `key` above was the loop's last removed label, which once filed these under Area of Impact's.)
    harmful_key, harmful_levels = HARMFUL_BUSINESS
    labels[harmful_key] = {'label': 'Line of business', 'ask': 'Whether its core business is one the scorecard leaves out (it hides the employer on the live site).',
                           'levels': {name: text for name, text in harmful_levels}, 'names': {}}
    # 9.14.0: the site's "for good" categories by organisation type (server EmployerImpactCategoryStore.ts).
    config['typeCategories'] = TYPE_CATEGORIES
    # 9.15.0: Quality of Life's fitted weights' multipliers, before the size reading copies them for a large employer.
    for score, scales in FEATURE_SCALES.items():
        part = config['points'][score]
        part['weights'] = [round(w * scales.get(f, 1.0), 10) for f, w in zip(part['features'], part['weights'])]
    # 9.17.0: a staff rating counts from fewer reviews.
    if config.get('reviewEvidence'):
        config['reviewEvidence'] = {**config['reviewEvidence'], 'prior_reviews': REVIEW_PRIOR_REVIEWS}
    return with_size_reading(config)


def feature_group(feature):
    """The question a fitted feature belongs to ('legal_severity=serious', 'legal_severity?', 'complaint_themes:pay-')."""
    return feature.split('=')[0].split(':')[0].rstrip('?')


def size_tempered_levels(tempered):
    """scorecard.SIZE_TEMPERED-style lists with SIZE_TEMPERED_MORE's levels added (in the ladders' order kept)."""
    out = {key: list(levels) for key, levels in tempered.items()}
    for key, levels in SIZE_TEMPERED_MORE.items():
        out[key] = out.get(key, []) + [level for level in levels if level not in out.get(key, [])]
    return out


def with_size_reading(config):
    """The exported config with 9.13.0's size reading: the size temper's t and levels, the red flags it tempers, and the
    parts a large employer is scored with instead (bySize, CompanyScorecard.ts configFor)."""
    import copy
    temper = config['sizeTemper']
    temper['t'] = dict(SIZE_T)
    temper['anchor'] = 'ordinary'   # a finding counts t of its shortfall from the ordinary answer (scorecard.TEMPER_TO_ORDINARY)
    temper['tempered'] = size_tempered_levels(temper['tempered'])
    for penalty in config['penalties']:
        penalty['sizeTempered'] = all(key in temper['tempered'] and set(levels) <= set(temper['tempered'][key]) for key, levels in penalty['when'].items())
    large = {}
    gravity = copy.deepcopy(config['gravity'])
    gravity['factors'] = {**gravity['factors'], **LARGE_READING['gravity']}
    large['gravity'] = gravity
    penalties = []
    for penalty in copy.deepcopy(config['penalties']):
        penalty['take'] = round(min(1.0, penalty['take'] * LARGE_READING['takes'].get(penalty['label'], 1.0)), 6)
        if penalty['take'] > 0:   # a red flag that takes nothing isn't one
            penalties.append(penalty)
    large['penalties'] = penalties
    points = copy.deepcopy(config['points'])
    for score, groups in LARGE_READING['weights'].items():
        part = points[score]
        part['weights'] = [w * groups.get(feature_group(f), 1.0) for f, w in zip(part['features'], part['weights'])]
    large['points'] = points
    large['medals'] = medals_config(LARGE)
    config['bySize'] = {LARGE: large}
    return config


class sized_scoring:
    """Python's fitted scorer (scorecard.py, rubric_eval.Scorer) set up as the exported config scores an employer of this
    size, for the parity cases: the size reading's temper and levels for all, and a large employer's parts (with_size_reading)
    while the block runs."""

    def __init__(self, sc, scorer, size):
        self.sc, self.scorer, self.size = sc, scorer, size

    def __enter__(self):
        import copy
        sc, scorer = self.sc, self.scorer
        self.saved = (sc.SIZE_TEMPER, sc.SIZE_TEMPERED, sc.GRAVITY, sc.PENALTIES, scorer.weights, sc.TEMPER_TO_ORDINARY, sc.REVIEW_EVIDENCE)
        if sc.REVIEW_EVIDENCE:   # 9.17.0, as candidate_config exports it
            sc.REVIEW_EVIDENCE = {**sc.REVIEW_EVIDENCE, 'prior_reviews': REVIEW_PRIOR_REVIEWS}
        sc.SIZE_TEMPER = dict(SIZE_T)
        sc.TEMPER_TO_ORDINARY = True
        sc.SIZE_TEMPERED = size_tempered_levels(sc.SIZE_TEMPERED)
        # 9.15.0's multipliers at every size (Python's v10 features name Governance as Openness, should one be scaled again).
        weights = copy.deepcopy(scorer.weights)
        for score, scales in FEATURE_SCALES.items():
            names = [{'transparency': 'governance', 'transparency?': 'governance?'}.get(f, f) for f in sc.feature_names(score)]
            weights[score] = weights[score].copy()
            weights[score][1:] = weights[score][1:] * [scales.get(f, 1.0) for f in names]
        scorer.weights = weights
        if self.size == LARGE:
            if sc.GRAVITY:
                sc.GRAVITY = {**sc.GRAVITY, 'factors': {**sc.GRAVITY['factors'], **LARGE_READING['gravity']}}
            sc.PENALTIES = [(score, condition, min(1.0, factor * LARGE_READING['takes'].get(label, 1.0)), label)
                            for score, condition, factor, label in sc.PENALTIES if factor * LARGE_READING['takes'].get(label, 1.0) > 0]
            weights = copy.deepcopy(scorer.weights)
            for score, groups in LARGE_READING['weights'].items():
                names = sc.feature_names(score)
                # Python's v10 features name Governance as Openness (`transparency`).
                scale = [groups.get('governance' if feature_group(f) == 'transparency' else feature_group(f), 1.0) for f in names]
                weights[score] = weights[score].copy()
                weights[score][1:] = weights[score][1:] * scale
            scorer.weights = weights
        return self

    def __exit__(self, *_):
        (self.sc.SIZE_TEMPER, self.sc.SIZE_TEMPERED, self.sc.GRAVITY, self.sc.PENALTIES, self.scorer.weights, self.sc.TEMPER_TO_ORDINARY,
         self.sc.REVIEW_EVIDENCE) = self.saved



CANDIDATE_DIR = Path(__file__).resolve().parents[1] / 'server' / 'prompts' / 'company_ai_v11_candidate'
PARITY_FIXTURE = Path(__file__).resolve().parents[1] / 'server' / 'src' / 'searching' / 'scorecard' / 'v11_parity.json'


def parity_cases(extra=()):
    """[{name, impact answers, expected: impact score, start, shares, floor, side points}] for MedalScorecard.test.ts: the
    edge cases (nothing found, every top medal, a harmful business, Reach above its categories, below the range) and any
    `extra` (name, impact answers) given, e.g. the benchmark's answers."""
    every_top = {key: 'titanium' for key in IMPACT_KEYS}
    cases = [('nothing found', {}), ('every top medal', {**every_top, 'harm_to_people_served': 'leads_harm_reduction', 'environment': 'climate_leader'}),
             ('harmful core with harms', {'harmful_business': 'core', 'harm_to_people_served': 'systemic', 'environment': 'severe', 'essential_needs': 'gold'}),
             ('harmful ties keeps its medals and takes 8', {'harmful_business': 'ties', 'harm_to_people_served': 'reduces_harm', 'environment': 'minor', 'reach': 'titanium', 'philanthropy': 'gold'}),
             ('reach above its categories', {'reach': 'titanium', 'philanthropy': 'platinum', 'essential_needs': 'silver', 'impact_measurement': 'titanium'}),
             ('reach with no people medal', {'reach': 'gold', 'research_innovation': 'gold'}),
             ('serious harm, mid medals', {'harm_to_people_served': 'serious', 'environment': 'significant', 'essential_needs': 'gold', 'serving_vulnerable': 'silver', 'reach': 'gold', 'impact_measurement': 'gold'}),
             ('unknown levels count as nothing found', {'essential_needs': 'excellent', 'environment': 'unknown', 'harmful_business': 'none'}),
             # 9.13.0 read a large employer's deductions for its size; since 9.15.0 they count as at any size (LEVEL_POINTS).
             ('large employer, harms as at any size', {'organisation_size': LARGE, 'harm_to_people_served': 'systemic', 'environment': 'major',
                                                      'essential_needs': 'gold', 'civic_infrastructure': 'silver'}),
             ('large fossil-fuel business', {'organisation_size': LARGE, 'environment': 'severe', 'harm_to_people_served': 'serious'}),
             # 9.14.0 halved a large employer's top levels; since 9.15.0 they count as at any size.
             ('large employer, top levels as at any size', {'organisation_size': LARGE, 'environment': 'climate_leader', 'harm_to_people_served': 'reduces_harm',
                                                    'research_innovation': 'gold'}),
             # 9.14.0: what it does (Impact) and how it is owned (Org Health's side points).
             ('a children\'s hospital owned by a nonprofit', {ORG_TYPE_KEY: 'childrens_hospital', OWNERSHIP_KEY: 'nonprofit_or_charity', 'essential_needs': 'gold'}),
             ('a fossil-fuel business, listed', {ORG_TYPE_KEY: 'fossil_fuels', OWNERSHIP_KEY: 'public_company', 'environment': 'severe'}),
             # 9.15.0: `ties` no longer voids, so a mission type keeps its points beside the take.
             ('ties with a mission type', {'harmful_business': 'ties', ORG_TYPE_KEY: 'hospital_or_health_system', 'essential_needs': 'platinum',
                                           'civic_infrastructure': 'gold', 'harm_to_people_served': 'serious'}),
             # 9.71.0: a fundraising or giving platform whose routed money earns Philanthropy.
             ('a fundraising platform routing money to causes', {ORG_TYPE_KEY: 'fundraising_or_giving_platform', 'philanthropy': 'platinum',
                                                                'reach': 'gold'})]
    out = []
    example_knots = [[0, 0], [50, 45], [65, 65], [75, 82], [85, 94], [100, 100]]   # lifts and lowers, as a stretch would
    for name, given in [*cases, *extra]:
        size = given.get('organisation_size')
        impact = {k: v for k, v in given.items() if k != 'organisation_size'}
        start, steps, floor, final = explain_impact(impact, knots=[], size=size)
        side = side_points({'audit': {'exec_pay': impact.get('exec_pay'), OWNERSHIP_KEY: impact.get(OWNERSHIP_KEY)},
                            'qualityOfLife': {'worker_ownership': impact.get('worker_ownership')}})
        k_start, k_steps, k_floor, k_final = explain_impact(impact, knots=example_knots, size=size)
        audit = {key: impact[key] for key in ('exec_pay', OWNERSHIP_KEY) if impact.get(key)}
        out.append({'name': name, 'knots': example_knots,
                    'withKnots': {'impact': impact_score(impact, knots=example_knots, size=size), 'start': k_start, 'floor': k_floor, 'final': k_final,
                                  'shares': {key: share for key, _, share in k_steps}},
                    'impact': {k: v for k, v in impact.items() if k not in ('exec_pay', 'worker_ownership', OWNERSHIP_KEY)},
                    'audit': {**audit, **({'organisation_size': size} if size else {})},
                    'qualityOfLife': {'worker_ownership': impact['worker_ownership']} if impact.get('worker_ownership') else {},
                    'expected': {'impact': impact_score(impact, knots=[], size=size), 'start': start, 'shares': {key: share for key, _, share in steps},
                                 'levels': {key: level for key, level, _ in steps}, 'floor': floor, 'final': final, 'side': side}})
    return out


def write_candidate(extra=()):
    """The v11 candidate's scorecard.json (from the live v10 export) and the parity fixture."""
    import json
    # v10's export: the live one before v11's adoption, its frozen copy since (the live files are v11's).
    v10 = json.loads((CANDIDATE_DIR.parent / ('company_ai_v10' if ADOPTED else 'company_ai_v8') / 'scorecard.json').read_text())
    CANDIDATE_DIR.mkdir(parents=True, exist_ok=True)
    (CANDIDATE_DIR / 'scorecard.json').write_text(json.dumps(candidate_config(v10), indent=1, ensure_ascii=False) + '\n')
    PARITY_FIXTURE.write_text(json.dumps(parity_cases(extra), indent=1) + '\n')



def as_v11_case(case, sc, scorer):
    """A parity case (export_scorecard's golden answers) under v11: the rubric as a v11 answer (Openness as Governance; Impact
    with only Safety of v10's questions) and what v11 scores it, from Python's fitted v10 scorer on the v10 answers v11 reads
    the same (Openness `low` as Named; This Posting and Pay Model at their ordinary answers; no Impact questions but Safety),
    Impact from impact_score, and no Impact penalties."""
    import copy
    same = copy.deepcopy(case['rubric'])
    audit = same.setdefault('audit', {})
    if audit.get('transparency') == 'low':
        audit['transparency'] = 'moderate'
    for key in UNSCORED_AUDIT:
        audit[key] = sc.REFERENCE[key]
        audit.pop(f'{key}{sc.SOURCE_SUFFIX}', None)
    same['impact'] = {key: value for key, value in (same.get('impact') or {}).items()
                      if key.split(sc.SOURCE_SUFFIX)[0] == SAFETY[0]}
    gated, dropped = sc.gate(same, case['evidenceCount'])
    size = (gated.get('audit') or {}).get('organisation_size')
    # Org Health and Quality of Life through v11's own knots (SIDE_REBALANCE), as the exported config has them, and read for
    # the employer's size as it does (9.13.0, sized_scoring).
    rebalance = sc.REBALANCE
    sc.REBALANCE = {**(rebalance or {}), **(SIDE_REBALANCE or {})}
    try:
        with sized_scoring(sc, scorer, size):
            scores = scorer.scores_p1(gated)
    finally:
        sc.REBALANCE = rebalance
    rubric = copy.deepcopy(case['rubric'])
    v11_audit = rubric.setdefault('audit', {})
    openness = v11_audit.pop('transparency', None)
    source = v11_audit.pop(f'transparency{sc.SOURCE_SUFFIX}', None)
    if openness in FROM_TRANSPARENCY:
        v11_audit[GOVERNANCE[0]] = FROM_TRANSPARENCY[openness]
        if source is not None:
            v11_audit[f'{GOVERNANCE[0]}{sc.SOURCE_SUFFIX}'] = source
    rubric['impact'] = same['impact']
    impact_penalties = {label for score, _, _, label in sc.PENALTIES if score == 'impact'}
    return {**case, 'rubric': rubric,
            'expected': {'audit': scores['audit'], 'impact': impact_score(gated.get('impact'), size=size), 'qualityOfLife': scores['qualityOfLife'],
                         'auditLimited': bool(scores.get('audit_limited')), 'qualityOfLifeLimited': bool(scores.get('qualityOfLife_limited')),
                         'penalties': [label for label in scores['penalties']   # a matter's seriousness follows in brackets
                                       if not any(label == name or label.startswith(f'{name} (') for name in impact_penalties)],
                         'dropped': dropped}}


SCORE_TITLES = {'impact': 'Impact', 'audit': 'Org Health', 'qualityOfLife': 'Quality of Life'}


def thresholds_markdown(as_of='Oct 7, 2026', live=False):
    """scoringThresholds_v11.md: every v11 medal with what it takes and its points, from this module (the owner's ask: medal
    thresholds "explicitly documented as part of the scoring"). Shown names end "as of <date>" on the site. live: the
    opening of the live scoringThresholds.md (export_scorecard.thresholds_document adds the questions v11 kept from v10)."""
    def table(rows):
        out = ['| Medal | Shown as | What it takes | Points |', '|---|---|---|---|']
        for medal, shown, text, points in rows:
            out.append(f'| {medal} | {shown} | {text.replace("|", "/")} | {points} |')
        return out + ['']
    head = (['# Scoring thresholds', '',
             '<!-- Generated by python/export_scorecard.py from python/scorecard_v11.py (the medals) and python/scorecard.py (the '
             'questions v11 kept); edit those, not this file. -->', '',
             'Scorecard v11 (live since 2026-10-07): what every medal and level takes, as the model is asked it and as the employer '
             'page shows it, with its points ([scoringPipeline.md](scoringPipeline.md)). Every level needs evidence the answer '
             'cites. Scorecard v10, which v11 replaced, is kept in server/prompts/company_ai_v10/.', '']
             if live else
             ['# Scoring thresholds: scorecard v11 (candidate)', '',
              '<!-- Generated by python/scorecard_v11.py thresholds_markdown(); edit that module, not this file. -->', '',
              'Not live: the site scores with [scoringThresholds.md](scoringThresholds.md) (v10) until v11 is adopted.', ''])
    lines = head + ['## How the scores use the medals', '',
             f'- **Impact** = {BASE} + the medal points of its Impact categories - the points its harms take, kept within '
             f'{SCORE_RANGE[0]}-{SCORE_RANGE[1]}. An employer with nothing found and no harm scores {BASE}.',
             '- **Medal points:** ' + ', '.join(f'{m.title()} +{p:g}' for m, p in POINTS.items()) + '; Baseline (nothing found) 0.',
             '- **Reach** counts at the level the evidence gives it (since 9.73.0; it counts the people a year its people-serving '
             'work reaches, by its own levels); **Impact Measurement** never stands above the best medal of any other Impact category.',
             '- **Only Safety & Harm Reduction and Environmental Stewardship subtract.** A harmful business (below) hides the '
             'employer on the live site and its Impact medals don\'t count.',
             '- **Org Health and Quality of Life** keep their fitted points; Governance replaces Openness on the same ladder, and '
             'Executive Compensation (Org Health) and Worker Ownership (Quality of Life) add ' +
             ', '.join(f'{m.title()} +{p:g}' for m, p in SIDE_POINTS.items()) + '.',
             f'- **Evidence:** {EVIDENCE_RULE}',
             (f'- **Shown as:** each medal\'s name on the employer page ends "as of" the day its web search ran ("as of {as_of}").'
              if live else f'- **Shown as:** each medal\'s name on the employer page ends "as of {as_of}" (the date of the web search).'), '']
    for score in ('impact', 'audit', 'qualityOfLife'):
        lines += [f'## {SCORE_TITLES[score]}', '']
        for key, owner, label, ask, levels in CATEGORIES:
            if owner != score:
                continue
            points = SIDE_POINTS if owner != 'impact' else POINTS
            lines += [f'### {label} (`{key}`)', '', ask, '']
            lines += table([(medal_steps.shown_name(level) if key in medal_steps.STEPPED else level.title(), shown, text,
                             f'+{category_points(key, level) if level not in points else points[level]:g}') for level, shown, text in levels]
                           + [('Baseline', 'Baseline', '', '0')])
        if score == 'impact':
            for key, label, ask, levels in (SAFETY, ENVIRONMENT):
                ranks = ['Titanium', 'Platinum', 'Gold', 'Silver', 'Bronze', 'Baseline']
                hides = ' (hidden on the live site)' if key == ENVIRONMENT[0] else ''
                rows = []
                for i, (level, points, shown, text) in enumerate(levels):
                    medal = ranks[min(i, len(ranks) - 1)] if len(levels) <= 6 else (ranks + ['Baseline'])[i]
                    rows.append((f'`{level}` ({medal})' + (hides if level == 'severe' else ''), shown, text, f'{points:+g}'))
                lines += [f'### {label} (`{key}`)', '', ask, ''] + table(rows)
            key, levels = HARMFUL_BUSINESS
            lines += ['### A harmful business (`harmful_business`)', '',
                      'Not a category: either level hides the employer on the live site, and its Impact medals don\'t count.', '']
            lines += table([(f'`{level}`', 'Hidden (live site)' if level != 'none' else '', text[:1].upper() + text[1:] + '.',
                             f'{HARMFUL_POINTS[level]:+g}' if HARMFUL_POINTS[level] else '0') for level, text in levels])
        if score == 'audit':
            key, label, ask, levels = GOVERNANCE
            rows = [(level, shown, text, f'{(goodness - 1) * 13.03:+.1f} (over Reports)') for level, goodness, shown, text in levels]
            lines += [f'### {label} (`{key}`, replaces Openness)', '', ask, ''] + table(rows)
            lines += ['This Posting and Pay Model are no longer scored: a cited scam or pay to work hides the employer instead.', '']
    return '\n'.join(lines).rstrip() + '\n'


if __name__ == '__main__':
    (Path(__file__).resolve().parents[1] / 'scoringThresholds_v11.md').write_text(thresholds_markdown())
    print('wrote scoringThresholds_v11.md')
