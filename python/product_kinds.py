"""What an employer mainly sells or provides: a tier list for every organisation type (pipeline 9.35.0).

The owner, 2026-10-12, on the audit of that day (experiments/2026-10-12_medal_category_audit.ipynb: 548 employers with no
Impact medal shared one signature, and blind readers put them from 18 to 84 by what they sell): "What about adding a 'what
kind of products do they sell' medal ranking list? Make it a big tier list just like the 'what kind of company is this?'
Have a unique 'what kind of product do they produce' list for each 'what kind of company is this' answer."

Nineteen types already had such a question, read by hand (`product_purpose`, `staffing_placement`, `purpose_<type>`: hand_score
TYPE_QUESTIONS), with points fitted to blind readings. PRODUCTS gives the other 28 theirs, as `purpose_<type>`: levels best
first, each in a tier. Until enough answers hold a level to fit its points (the shown half's Impact residual within the
type, as 9.23.0 did for retail), a level earns its tier's placeholder points (TIER_POINTS, my choice, on Impact's scale;
the fitted questions run from about +5 to -7).

    python3 python/product_kinds.py            # the lists, as the scorers see them
    python3 python/product_kinds.py --apply    # write the questions' rows and labels into layer.json (idempotent)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAYER = HERE.parent / 'server' / 'prompts' / 'company_ai_v8' / 'layer.json'   # 9.101.0: the one layer (was layer_hand.json)
SOURCE = 'product_kinds 9.35.0 (placeholder until fitted)'
# Impact points by tier: what the work is for, before anything about how well it is done.
TIER_POINTS = {'vital': 3.0, 'beneficial': 1.5, 'ordinary': 0.0, 'contested': -1.5, 'harmful': -4.0}
TIER_NAMES = {'vital': 'Vital', 'beneficial': 'Beneficial', 'ordinary': 'Ordinary', 'contested': 'Contested', 'harmful': 'Harmful'}

# {type: (what the tray asks, [(level, tier, shown name, what it takes)])}; the one `ordinary` level listed first among the
# ordinary ones is the default when no item settles it.
PRODUCTS = {
    'childrens_hospital': ('What kind of children\'s hospital is it?', [
        ('free_or_charity_care', 'vital', 'Care free to every family', 'it never bills families, or treats every child whatever the family can pay (a free or charity children\'s hospital)'),
        ('nonprofit_or_public_childrens', 'ordinary', 'A nonprofit or public children\'s hospital', 'a nonprofit, academic or public children\'s hospital or paediatric system'),
        ('investor_owned_paediatric', 'contested', 'An investor-owned paediatric chain', 'paediatric hospitals, urgent care or therapy centres owned by investors or a listed company')]),
    'community_health_or_clinic': ('What kind of care does it mainly provide?', [
        ('safety_net_or_free_clinic', 'vital', 'Safety-net or free care', 'a federally qualified or community health centre, a free clinic, a public-health or tribal clinic: care whatever the patient can pay'),
        ('primary_or_specialty_care', 'ordinary', 'Primary or specialty care', 'physician groups, clinics, urgent care, dental, eye, imaging or therapy practices serving the public'),
        ('investor_owned_practice_chain', 'contested', 'An investor-owned practice chain', 'practices bought up and run by private equity or a listed company (dental, dermatology, urgent-care or eye-care chains)'),
        ('elective_or_cosmetic', 'contested', 'Elective or cosmetic services', 'its main line is cosmetic surgery, med spas, weight-loss or hormone clinics, or other elective services sold direct to consumers')]),
    'senior_or_long_term_care': ('Who runs its homes?', [
        ('nonprofit_or_public_homes', 'beneficial', 'Nonprofit or public homes', 'nursing homes or senior living run by a nonprofit, a faith body, a cooperative or a public body'),
        ('senior_living_operator', 'ordinary', 'A senior-living or care-home operator', 'a company running nursing homes, assisted living or retirement communities'),
        ('investor_owned_nursing_chain', 'contested', 'An investor-owned nursing-home chain', 'a nursing-home chain owned by private equity or a property trust, or one that leases its homes from one')]),
    'home_or_disability_care': ('What does it mainly provide?', [
        ('hospice_disability_or_recovery_nonprofit', 'beneficial', 'Nonprofit hospice, disability or recovery care', 'a nonprofit or public hospice, disability-support, autism or addiction-recovery service'),
        ('home_care_or_therapy_provider', 'ordinary', 'Home care or therapy', 'home health, personal care, behavioural therapy or disability services as a business'),
        ('franchise_or_investor_chain', 'contested', 'A franchise or investor-owned chain', 'a home-care franchise, or therapy, hospice or autism centres rolled up by private equity')]),
    'mental_health_services': ('What does it mainly provide?', [
        ('crisis_or_community_services', 'vital', 'Crisis or community mental health care', 'crisis lines and crisis care, community mental health centres, public or safety-net behavioural health'),
        ('treatment_provider', 'ordinary', 'Mental health treatment', 'therapy, psychiatry, inpatient or outpatient treatment as a practice, a hospital or a company'),
        ('investor_owned_residential', 'contested', 'Investor-owned residential treatment', 'residential treatment centres, youth programmes or addiction facilities owned by investors or a listed company'),
        ('wellness_or_coaching_app', 'ordinary', 'A wellness or coaching product', 'meditation, coaching or wellness apps and employee-assistance products')]),
    'pharma_or_biotech': ('What does it mainly make?', [
        ('vaccines_or_essential_medicines', 'vital', 'Vaccines or essential medicines', 'vaccines, antibiotics, generics, insulin or other essential medicines, medicines for rare or neglected diseases, or global-health products'),
        ('novel_therapies', 'beneficial', 'New treatments', 'new medicines, cell or gene therapies or diagnostics it develops or sells for serious disease'),
        ('general_pharma_or_services', 'ordinary', 'Branded medicines or services to drug makers', 'a general branded portfolio, contract manufacturing, contract research or laboratory services'),
        ('lifestyle_or_aesthetic', 'contested', 'Lifestyle or aesthetic products', 'aesthetics, cosmetic injectables, supplements or weight-loss products as its main line')]),
    'medical_devices': ('What does it mainly make?', [
        ('life_sustaining_or_diagnostic', 'vital', 'Life-sustaining or diagnostic devices', 'implants, dialysis, ventilators, surgical systems, imaging or laboratory diagnostics'),
        ('general_medical_products', 'ordinary', 'General medical products', 'supplies, instruments, monitoring, dental, hearing, vision or mobility products'),
        ('cosmetic_or_wellness_devices', 'contested', 'Cosmetic or wellness devices', 'aesthetic lasers, cosmetic implants or consumer wellness gadgets as its main line')]),
    'health_insurer_or_benefits': ('What kind of health cover is it?', [
        ('public_programme_or_nonprofit_plan', 'beneficial', 'A nonprofit or public-programme plan', 'a nonprofit, provider-owned or public health plan, or one mainly serving Medicaid, Medicare or a national scheme'),
        ('commercial_insurer', 'ordinary', 'A commercial health insurer', 'health, dental or vision insurance or employer benefits sold commercially'),
        ('pharmacy_benefit_or_claims_review', 'contested', 'Pharmacy benefits or claims review', 'a pharmacy benefit manager, utilisation review, prior authorisation or claims-denial services')]),
    'health_tech_or_services': ('What does it mainly sell to health care?', [
        ('clinical_care_tools', 'beneficial', 'Tools or services for care itself', 'records and clinical software, telehealth care, diagnostics, clinical-trial services, expert review for patients'),
        ('admin_or_support_services', 'ordinary', 'Administrative or support services', 'scheduling, practice management, IT, consulting, outsourced non-clinical staff'),
        ('billing_collections_or_data_sale', 'contested', 'Billing, collections or data sale', 'revenue-cycle and medical billing, patient collections, record-copy fees or selling patient data')]),
    'school_or_district': ('What kind of schooling is it?', [
        ('public_or_free_schools', 'beneficial', 'Public or free schools', 'a public school district, a state school, or a nonprofit charter network free to its pupils'),
        ('independent_nonprofit_school', 'ordinary', 'An independent nonprofit school', 'a private or faith school run as a nonprofit'),
        ('tutoring_or_enrichment', 'ordinary', 'Tutoring or enrichment', 'tutoring, language lessons, test preparation or enrichment classes'),
        ('for_profit_school_operator', 'contested', 'A for-profit school operator', 'for-profit or investor-owned schools, online public schools run for profit, or an education company selling to schools')]),
    'childcare_or_early_education': ('What kind of childcare is it?', [
        ('subsidised_or_head_start', 'beneficial', 'Subsidised or free early education', 'Head Start, public pre-school, or a nonprofit centre mainly serving subsidised families'),
        ('childcare_provider', 'ordinary', 'A childcare provider', 'nurseries, preschools, after-school care or camps'),
        ('investor_owned_chain_or_franchise', 'contested', 'An investor-owned chain or franchise', 'a childcare chain owned by private equity or a listed company, or a franchise')]),
    'government_or_public_agency': ('What does the agency mainly do?', [
        ('care_safety_net_or_education', 'vital', 'Care, safety net or education', 'health, social services, benefits, housing, child protection, schools, veterans\' or emergency services'),
        ('public_works_or_environment', 'beneficial', 'Public works or the environment', 'transit, water, roads, parks, libraries, environmental protection, science or weather services'),
        ('general_government', 'ordinary', 'General government', 'administration, courts, revenue, licensing, elections or a general city, county or state government'),
        # The owner's ruling, 2026-10-12: "Police, prisons and immigration enforcement: these should earn bottom marks whenever
        # possible. One exception: if the policing is explicitly de-escalation & increasing of peace."
        ('peace_and_de_escalation', 'beneficial', 'De-escalation and peace work', 'a public body or unit whose stated main work is de-escalation and keeping the peace without force: unarmed crisis-response teams, violence interruption, mediation, restorative justice or re-entry support'),
        ('enforcement_or_corrections', 'harmful', 'Policing, corrections or immigration enforcement', 'police, sheriffs, prisons, jails, probation and parole, border or immigration enforcement, or a prosecutor\'s office, as its main work')]),
    'human_services_nonprofit': ('What does it mainly do?', [
        ('direct_basic_needs', 'beneficial', 'Food, shelter, safety or care', 'food banks, shelters, housing, domestic-violence services, child welfare, disaster relief or direct care'),
        ('community_programmes', 'ordinary', 'Community programmes', 'youth, arts, recreation, education or community-centre programmes, or grant-making'),
        ('membership_or_trade_body', 'contested', 'A membership or trade body', 'an association, chamber, club or professional body that mainly serves its own members')]),
    'international_aid_or_human_rights': ('What does it mainly do?', [
        ('emergency_or_health_aid', 'beneficial', 'Emergency or health aid', 'emergency relief, medical aid, food, water or refugee services delivered itself'),
        ('development_or_rights_work', 'ordinary', 'Development or rights work', 'long-term development, education, human-rights, veterans\' or legal work'),
        ('aid_contractor', 'contested', 'An aid contractor', 'a for-profit development contractor or a manager of donors\' grants')]),
    'conservation_or_animal_welfare': ('What does it mainly do?', [
        ('land_wildlife_or_rescue', 'beneficial', 'Protects land or wildlife, or rescues animals', 'a land trust, a wildlife or habitat organisation, an animal shelter, sanctuary or rescue'),
        ('zoo_education_or_advocacy', 'ordinary', 'A zoo, education or advocacy', 'a zoo or aquarium, environmental education, or campaigning'),
        ('veterinary_or_pet_business', 'contested', 'A veterinary or pet business', 'veterinary practices or pet services run for profit')]),
    'research_institute': ('What does it mainly research?', [
        ('health_or_climate_research', 'beneficial', 'Health, climate or food research', 'medical, public-health, climate, energy, agriculture or environmental research'),
        ('basic_or_general_research', 'ordinary', 'Basic or general research', 'basic science, social science, policy research or a general laboratory'),
        ('defence_or_contract_research', 'contested', 'Defence or contract research', 'research mainly for the military or intelligence, or contract research for companies')]),
    'religious_organisation': ('What does it mainly do?', [
        ('social_services_ministry', 'beneficial', 'Runs social services', 'a faith body whose main employment is in shelters, food, care or schools open to all'),
        ('worship_or_religious_education', 'ordinary', 'Worship or religious education', 'congregations, ministries, missions or religious teaching')]),
    'climate_or_clean_energy': ('What does it mainly do for the climate?', [
        ('carbon_free_power_or_removal', 'vital', 'Carbon-free power or carbon removal', 'builds, owns or runs renewable or other carbon-free generation, storage or grids, or removes and stores carbon'),
        ('electrification_efficiency_or_recycling', 'beneficial', 'Electrification, efficiency or recycling', 'electric transport and charging, heat pumps, building efficiency, batteries, recycling or circular materials'),
        ('climate_software_or_services', 'ordinary', 'Climate software, finance or advice', 'software, consulting, finance or brokerage for climate work'),
        ('offsets_or_crop_biofuels', 'contested', 'Offsets or crop biofuels', 'trading carbon offsets, biofuels from food crops, or fossil gas sold as a transition fuel')]),
    'utility': ('What kind of utility is it?', [
        ('water_or_public_power', 'beneficial', 'Water, or public or mostly carbon-free power', 'a water or wastewater utility, a municipal or cooperative utility, or one generating mostly carbon-free power'),
        ('electric_or_multi_utility', 'ordinary', 'An electric or multi-utility', 'an electricity, transmission or mixed utility'),
        ('gas_or_coal_heavy', 'contested', 'A gas utility, or coal-heavy power', 'a gas distribution utility, or one generating mostly from coal or gas')]),
    'fossil_fuels': ('What part of the fossil-fuel business is it?', [
        ('fuel_retail_or_delivery', 'ordinary', 'Fuel retail or delivery', 'filling stations, heating-oil or propane delivery'),
        ('pipelines_or_services', 'ordinary', 'Pipelines or oilfield services', 'pipelines, storage, drilling or oilfield services'),
        ('extraction_refining_or_coal', 'contested', 'Extraction, refining or coal', 'oil or gas production, refining, or coal mining')]),
    'mining_or_metals': ('What does it mainly mine or make?', [
        ('transition_minerals_or_recycling', 'beneficial', 'Minerals for the energy transition, or metal recycling', 'lithium, copper, nickel, rare earths or metal recycling'),
        ('aggregates_or_industrial_metals', 'ordinary', 'Aggregates, steel or industrial minerals', 'stone, cement, steel, aluminium or industrial minerals'),
        ('gold_gems_or_mine_contracting', 'contested', 'Gold, gems or contract mining', 'gold, diamonds or gems, or contracting to mines')]),
    'community_finance': ('What kind of community finance is it?', [
        ('cdfi_or_microfinance', 'beneficial', 'A community development lender or microfinance', 'a certified community development lender, microfinance or a loan fund for people banks turn away'),
        ('credit_union_or_mutual', 'ordinary', 'A credit union', 'a credit union or member-owned society')]),
    # 9.71.0 (the owner, 2026-10-17: "We could also add a unique question for fundraising platform: who does it fundraise
    # for?"): whom the money it raises or routes mainly goes to, so a platform moving money to commercial projects doesn't
    # read like one moving it to charities. How much it moves is Philanthropy's. Placeholder tier points until fitted.
    'fundraising_or_giving_platform': ('Who does it mainly raise money for?', [
        ('basic_needs_or_health_charities', 'vital', 'Charities for basic needs, health or relief', 'mainly charities and nonprofits for food, shelter, health care, disaster relief or human services, by its own figures or an outside source'),
        ('charities_and_nonprofits', 'beneficial', 'Charities and nonprofits', 'mainly registered charities and nonprofits of every kind (education, arts, faith, animals, community groups), or donor-advised fund grants to them'),
        ('public_good_projects', 'beneficial', 'Public-good projects', 'mainly public-benefit projects: medical research, renewable energy or climate projects, community projects, open-source or public-interest work'),
        ('schools_or_public_institutions', 'beneficial', 'Schools or public institutions', 'mainly schools, teachers\' classrooms, colleges, libraries or other public institutions'),
        ('not_shown', 'ordinary', 'Not shown', 'no item shows whom most of the money goes to'),
        ('personal_causes', 'ordinary', 'People\'s personal causes', 'mainly fundraisers for individuals: medical bills, emergencies, funerals, education costs'),
        ('mixed_or_general', 'ordinary', 'Any cause', 'any cause at all, charities, people and creative or commercial projects alike, with no main share shown'),
        ('mainly_commercial', 'contested', 'Mainly commercial projects', 'mainly products, creative projects, startups or investment (reward or equity crowdfunding), or commission fundraising that keeps a large share of what it raises')]),
    'bank_or_credit_union': ('What kind of bank is it?', [
        ('community_or_mutual_bank', 'beneficial', 'A community, mutual or development bank', 'a community or regional bank lending locally, a mutual or a public development bank'),
        ('commercial_bank', 'ordinary', 'A commercial bank', 'a national or international retail and commercial bank'),
        ('investment_or_private_bank', 'contested', 'An investment or private bank', 'investment banking, trading or private banking for the wealthy as its main line')]),
    'consumer_lending': ('What does it mainly lend for?', [
        ('fair_or_credit_building_loans', 'beneficial', 'Fair or credit-building loans', 'loans capped at a fair rate, credit-builder products, or a nonprofit or mission lender'),
        ('mortgages_or_small_business_loans', 'ordinary', 'Mortgages or small-business loans', 'home loans, car loans at ordinary rates or small-business credit'),
        ('pay_later_or_subprime', 'contested', 'Pay-later or subprime loans', 'buy now, pay later, subprime car loans, or personal loans at rates of 30% a year or more')]),
    'high_cost_lending': ('What kind of high-cost lending is it?', [
        ('pawn_or_rent_to_own', 'ordinary', 'Pawn or rent-to-own', 'pawnbroking or rent-to-own goods'),
        ('payday_or_title_loans', 'contested', 'Payday or title loans', 'payday, car-title or high-interest instalment loans')]),
    'gambling': ('What kind of gambling is it?', [
        ('lottery_for_public_funds', 'ordinary', 'A lottery for public funds', 'a state or charity lottery whose proceeds go to public causes'),
        ('casinos_or_venues', 'ordinary', 'Casinos or gaming venues', 'casinos, resorts or bingo halls'),
        ('online_betting_or_machines', 'contested', 'Online betting or gaming machines', 'online betting or casino apps, sports betting or gaming machines')]),
    'crypto': ('What does it do in crypto?', [
        ('infrastructure_or_compliance', 'ordinary', 'Infrastructure or compliance', 'custody, analytics, compliance or blockchain infrastructure'),
        ('exchange_tokens_or_lending', 'contested', 'An exchange, tokens or lending', 'a retail exchange, token issuing, or crypto lending or yield products')]),
    'restaurants_or_food_service': ('What kind of food service is it?', [
        ('institutional_meals', 'beneficial', 'Meals for schools, hospitals or care', 'meals for schools, hospitals, care homes or people in need, or contract catering mainly for them'),
        ('restaurants_or_cafes', 'ordinary', 'Restaurants or cafés', 'sit-down restaurants, cafés, bakeries or general catering'),
        ('fast_food_or_bars', 'contested', 'Fast food, bars or delivery-only kitchens', 'fast-food chains and their franchisees, bars and nightlife, or delivery-only kitchens')]),
    'alcohol_tobacco_or_cannabis': ('What does it mainly sell?', [
        ('alcohol', 'ordinary', 'Alcohol', 'brewing, wine, spirits or their distribution'),
        ('cannabis', 'ordinary', 'Cannabis', 'licensed cannabis growing or retail'),
        ('tobacco_or_vaping', 'harmful', 'Tobacco or vaping', 'cigarettes, tobacco, nicotine pouches or vaping products')]),
    'media_or_entertainment': ('What does it mainly publish or produce?', [
        ('news_or_public_interest', 'vital', 'News or public-interest journalism', 'news reporting, public broadcasting or investigative journalism as its main work'),
        ('education_books_or_arts', 'beneficial', 'Education, books or the arts', 'educational publishing, books, museums\' and arts organisations\' productions, children\'s learning'),
        ('general_entertainment_or_sport', 'ordinary', 'Entertainment or sport', 'film, television, music, games, live events or sport'),
        ('partisan_tabloid_or_ad_driven', 'contested', 'Partisan, tabloid or advertising-driven content', 'opinion-led or partisan outlets, tabloids, or content made mainly to carry advertising or collect data'),
        ('adult_or_betting_content', 'harmful', 'Adult or betting content', 'pornography or betting media as its main line')]),
    'telecom': ('What kind of telecom is it?', [
        ('rural_or_public_broadband', 'beneficial', 'Rural, municipal or cooperative broadband', 'a rural, municipal or cooperative network, or one built mainly to connect places without service'),
        ('network_operator', 'ordinary', 'A network operator', 'a mobile, cable, fibre or satellite operator'),
        ('resale_or_sales_agents', 'contested', 'Resale or sales agents', 'reselling others\' plans, door-to-door or call-centre sales of telecom contracts')]),
    # 9.100.0: the four types made from `other`. Public-serving levels take the tier `other`'s `public_good` had (Beneficial),
    # the rest Ordinary; a membership body serves its members, so every level of its question is Ordinary (it records the
    # kind of body for a later fit). Placeholder points until 5 graded employers stand behind a level (points()).
    'museum_library_or_heritage': ('What does it mainly open to the public?', [
        ('library_or_open_archive', 'beneficial', 'A library or an open archive', 'a lending library, or an archive or digital library anyone may use, by an item'),
        ('museum_or_heritage_site', 'beneficial', 'A museum, science centre or historic site', 'a museum, gallery, science or children\'s museum, or a historic site or heritage body open to the public'),
        ('not_shown', 'ordinary', 'Not shown', 'no item shows what it opens to the public'),
        ('members_or_scholars_only', 'ordinary', 'Open mainly to members or scholars', 'collections or sites open mainly to members, scholars or by appointment')]),
    'education_services': ('What does it mainly provide?', [
        ('free_curricula_or_programmes', 'beneficial', 'Free curricula or programmes', 'curricula, learning materials, courses or programmes given free to students, teachers or schools (free of charge or openly licensed), by an item'),
        ('exams_admissions_or_accreditation', 'ordinary', 'Exams, admissions or accreditation', 'exams and assessments, admissions or matching services, or accreditation of schools or programmes, paid by candidates or institutions'),
        ('paid_curricula_training_or_exchanges', 'ordinary', 'Paid curricula, training or exchanges', 'curricula, teacher training, school improvement, study abroad or exchange programmes sold to schools, families or employers'),
        ('not_shown', 'ordinary', 'Not shown', 'no item shows what it mainly provides or who pays')]),
    'advocacy_or_policy': ('What does its work mainly seek?', [
        ('health_safety_or_consumer_protection', 'beneficial', 'Public health, safety or consumers\' protection', 'laws, rules or practices that protect people\'s health or safety, or consumers (tobacco control, food safety, gun violence, health access, consumer rights)'),
        ('democracy_justice_or_accountability', 'beneficial', 'Democracy, justice or accountable government', 'voting access, fair elections, government oversight, criminal-justice or legal-system reform, access to justice'),
        ('workers_or_community_power', 'beneficial', 'Workers\' or communities\' rights', 'organising workers, tenants or communities, workers\' rights or economic fairness'),
        ('education_or_other_public_cause', 'beneficial', 'Education or another public cause', 'education policy or another public cause the levels above don\'t name'),
        ('not_shown', 'ordinary', 'Not shown', 'no item shows what its work seeks'),
        ('industry_or_party_interests', 'ordinary', 'An industry\'s or a party\'s interests', 'lobbying for an industry or its members, or electing a party\'s or a movement\'s candidates')]),
    'membership_or_professional_body': ('What kind of body is it?', [
        ('labour_union', 'ordinary', 'A labour union', 'a union of workers that bargains for or represents them'),
        ('professional_or_learned_society', 'ordinary', 'A professional or learned society', 'members of a profession or a field of study: journals, conferences, training, credentials'),
        ('association_of_institutions_or_trade_body', 'ordinary', 'An association of institutions or a trade body', 'colleges, schools, museums, public agencies or the businesses of an industry, as its members'),
        ('standards_accreditation_or_certification', 'ordinary', 'Standards, accreditation or certification', 'it mainly sets standards, or accredits or certifies facilities, products or people'),
        ('not_shown', 'ordinary', 'Not shown', 'no item shows what kind of body it is')]),
    # 9.109.0: emergency medical, ambulance and rescue services. An emergency service run by a public body, a nonprofit or a
    # charity answers every call whatever the patient can pay (Vital, as safety-net care and crisis services are); a company
    # running emergency ambulance or air ambulance service under contract or for profit is Beneficial; patient transport,
    # event first aid or standby alone is Ordinary. Placeholder points until 5 graded employers stand behind a level.
    'emergency_medical_or_rescue_services': ('Who runs its emergency service?', [
        ('public_or_nonprofit_emergency_service', 'vital', 'A public or nonprofit emergency service', 'emergency ambulance, air ambulance, rescue or emergency medical dispatch run by a public body, a nonprofit, a charity or a volunteer organisation, by an item'),
        ('contracted_private_ambulance', 'beneficial', 'A private emergency ambulance company', 'emergency ambulance or air ambulance service run by a company, under contract to public bodies or billed to patients'),
        ('non_emergency_transport_only', 'ordinary', 'Patient transport or first aid only', 'non-emergency patient transport, event first aid, standby or training, with no emergency (911/112) service'),
        ('not_shown', 'ordinary', 'Not shown', 'no item shows who runs it or whether it answers emergencies')]),
    'other': ('What is its work mainly for?', [
        ('public_good', 'beneficial', 'A public good', 'work none of the types names that mainly serves a public good, named in the evidence'),
        ('ordinary_business', 'ordinary', 'An ordinary business', 'an ordinary commercial or private activity'),
        ('contested_line', 'contested', 'A contested line of business', 'a line of business widely disputed for what it does to its customers or the public, named in the evidence')]),
}


def field(org_type):
    return f'purpose_{org_type}'


def levels(org_type):
    return tuple(level for level, *_ in PRODUCTS[org_type][1])


def default(org_type):
    """The level when no item settles it: its `not_shown` level where it has one (9.71.0), else its first ordinary one."""
    names = levels(org_type)
    return 'not_shown' if 'not_shown' in names else next(level for level, tier, *_ in PRODUCTS[org_type][1] if tier == 'ordinary')


def tier(name, level):
    """'Vital', 'Contested'... for a level of one of this module's questions, else ''."""
    kinds = PRODUCTS.get(name.removeprefix('purpose_'), (None, []))[1]
    return next((TIER_NAMES[t] for lv, t, _, _ in kinds if lv == level), '')


FITTED = HERE / 'product_kinds_fitted.json'


def points(org_type, level):
    """A level's Impact points: fitted to blind readings where 5 or more graded employers stood behind it (9.36.0,
    experiments/2026-10-12_product_tier_fit.ipynb: the hidden half's within-type rank agreement 0.47 -> 0.53), else its
    tier's placeholder."""
    fitted = json.loads(FITTED.read_text())['points'] if FITTED.exists() else {}
    tier_ = next(tier for lv, tier, _, _ in PRODUCTS[org_type][1] if lv == level)
    return fitted.get(f'{org_type}|{level}', TIER_POINTS[tier_])


def rows():
    """Impact rows for the hand layer: one per level that earns or costs points."""
    out = []
    for t, (_, kinds) in PRODUCTS.items():
        for level, tier, _, _ in kinds:
            value = points(t, level)
            if value:
                fitted = value != TIER_POINTS[tier]
                out.append({'question': field(t), 'part': 'impact', 'field': field(t), 'missing': 'none', 'levels': [level], 'points': value,
                            'source': 'product_kinds 9.36.0 (fitted to blind readings)' if fitted else SOURCE})
    return out


def labels():
    return {field(t): {'label': 'What it mainly provides', 'ask': ask, 'askedOf': t.replace('_', ' '),
                       'names': {level: shown for level, _, shown, _ in kinds},
                       'details': {level: takes for level, tier, _, takes in kinds}}   # the tier is for scorers (tier), not the tray
            for t, (ask, kinds) in PRODUCTS.items()}


def unmap(layer, score, name, tops):
    """A top level the layer read as the level below it (its rows' `map`) reads as itself: it keeps what that level earns
    (every row naming the level below names it too) and can earn rows of its own."""
    rows_ = [row for row in layer['scores'][score]['rows'] if row.get('field') == name and row.get('part', score) == score and 'source' not in row]
    for top in tops:
        below = next((row['map'][top] for row in rows_ if top in (row.get('map') or {})), None)
        for row in rows_:
            (row.get('map') or {}).pop(top, None)
            if below is not None and below in row['levels'] and top not in row['levels']:
                row['levels'].append(top)


# 9.107.2: the `source` marks this module writes (its rows, hand_questions' and type_facts'); any other agent's marked rows
# (9.104.0's climate step) are left in the layer, not replaced.
OWN_SOURCES = ('product_kinds', '9.35.0', 'type_facts')


def own_row(row):
    return str(row.get('source', '')).startswith(OWN_SOURCES)


def apply(extra_rows=None, extra_labels=None, about='', tops=()):
    """Writes this module's rows and labels (and any passed in, by score) into layer.json, replacing its own earlier ones."""
    layer = json.loads(LAYER.read_text())
    add = {'impact': rows()}
    for score, more in (extra_rows or {}).items():
        add[score] = add.get(score, []) + more
    for score, name, levels_ in tops:
        unmap(layer, score, name, levels_)
    for score, new in add.items():
        kept = [row for row in layer['scores'][score]['rows'] if not own_row(row)]
        # A new row of an existing question reads its answer as that question's rows do (their `map` and default).
        for row in new:
            like = next((old for old in kept if old.get('field') == row['field'] and old.get('part', score) == row['part']), None)
            if like is not None:
                row.update({k: like[k] for k in ('map', 'missing', 'question') if k in like})
        layer['scores'][score]['rows'] = kept + new
    layer['labels']['questions'].update({**labels(), **(extra_labels or {})})
    if about and about not in layer.get('about', ''):
        layer['about'] = layer.get('about', '') + ' ' + about
    LAYER.write_text(json.dumps(layer, ensure_ascii=False, indent=1))
    import pipeline_version   # a live layer changed: a new weights version (2026-10-24)
    if LAYER.resolve() == (pipeline_version.config_dir() / 'layer.json').resolve():
        pipeline_version.bump_weights_if_changed('product_kinds apply')
    return {score: len(new) for score, new in add.items()}


if __name__ == '__main__':
    if '--apply' in sys.argv:
        import hand_questions
        print(hand_questions.apply_layer())
    else:
        for t, (ask, kinds) in PRODUCTS.items():
            print(f'{field(t)}: {ask}')
            for level, tier, shown, takes in kinds:
                print(f'   {level} [{tier} {points(t, level):+.2f}]: {takes}')
