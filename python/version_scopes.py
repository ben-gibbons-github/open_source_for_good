"""Each pipeline version's SCOPE: which stored answers it can change (the owner, 2026-10-24: "we don't need to re-grade every
time if the differences between versions doesn't affect that employer. So if a new version only affects hospitals, all non
hospital employers can be moved to the new version with no consequence.").

Kinds (what aligning a stored answer to the version takes):
  weights           points, refits, re-balances, caps and floors, layer rows: the server re-scores every stored answer, never a re-grade
  display           what the site or tray shows: never a re-grade
  in_place          code that reads stored answers differently on the server (or the overlay fixed them in place): never a re-grade
  question          a question added for some types (or every employer): aligned by a backfill from the answer's own evidence, or
                    a re-record; the census checks the question is held
  code_at_add       a rule `add` or the gate applies by code when an answer is recorded (levels set from items, sizes, pay): a
                    stored answer takes it at a mechanical re-add of its own compact, no reader; drycheck.py finds the answers
                    whose levels it would change
  record_check      a hand recording rule `add` enforces (a token, a band, a required question): drycheck.py finds the stored
                    compacts today's checks refuse; only those need a re-record
  record_judgement  a rule a reader applies that no check enforces: `touches` names the stored answers it can reach; those
                    recorded before it need a re-read
  model_ask         the model's prompt or asks: model answers only, and only through the questions it added (`question`)
  major             a new question set (9.0.0)

`writer`: 'hand', 'model' or 'all'. `types`: the organisation types it can touch (None: any). `fields`: the questions or
tokens it adds or rules on. `touches`: for record_judgement, the predicate's name in TOUCHES. `judged`: True where the scope
was read from the version's own PIPELINE_VERSIONS.md line by the alignment agent's judgement (every line was read by a
reader for (a) questions, (b) tokens and (c) recording rules; versions not in SCOPES were none of these and are classified
from their line by `auto`, also judged).

    python3 python/version_scopes.py            # the table: version, kind, writer, types, fields, judged
    python3 python/version_scopes.py --check    # every version in PIPELINE_VERSIONS.md has a scope (test_version_scopes.py)
"""
from __future__ import annotations

import re
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSIONS_MD = HERE.parent / 'PIPELINE_VERSIONS.md'

PURPOSE_35 = ('hospital_or_health_system', 'manufacturing_or_industrial', 'construction_or_real_estate', 'consumer_products',
              'military_or_defence', 'insurer', 'university_or_college', 'investment_or_financial_services', 'logistics_or_transport',
              'hospitality_or_travel', 'retail_or_grocery', 'professional_services')


def S(kind, writer='all', types=None, fields=(), touches=None, judged=True, note='', keyed=False, also=()):
    """`keyed`: the judgement rule's predicate reads the answer's key and savedAtMs too (KEYED_TOUCHES), and it reaches model
    answers as well as hand ones (census.py asks it of both writers). `also`: further rules of the same version, each a scope
    of its own (9.127.0: a code rule at add and a judgement rule); parts() lists them all."""
    return {'kind': kind, 'writer': writer, 'types': tuple(types) if types else None, 'fields': tuple(fields), 'touches': touches,
            'judged': judged, 'note': note, 'keyed': keyed, 'also': tuple(also)}


def parts(scope):
    """A version's scope and the further rules it carries (`also`)."""
    return [scope, *scope.get('also', ())]


# The versions whose line names a question, a token or a recording rule (read from PIPELINE_VERSIONS.md, 2026-10-24).
SCOPES = {
    # 9.129.0 (the owner, 2026-10-28: "Once we have the final pipeline, let's rev the pipeline number & trigger a re-score of the whole site"):
    # the section-writer hand pipeline (manual 2.15.0) with its add-time checks and two review passes; every live answer is in scope and
    # is re-recorded under it (a full re-record each, score_queue.phase_for)
    '9.129.0': S('record_judgement', writer='all', touches='all',
                 note='the final hand pipeline of 2026-10-28 (manual 2.15.0: notes, three section writers, two check rounds, verify, review '
                      'pass 1, audit pass 2): every live answer is re-recorded under it (the owner: a re-score of the whole site)'),
    '9.0.0': S('major', note='v11 question set: a full re-ask'),
    '9.3.0': S('code_at_add', note='outside-rating medals cited to own page fall to lower_to'),
    '9.4.1': S('code_at_add', note='own-page strong_reputation fails; Glassdoor interview text'),
    '9.4.2': S('code_at_add', fields=('financial_health',), note='EBITDA no longer supports strong'),
    '9.5.0': S('code_at_add', fields=('exec_pay',), note='SEC CEO pay ratio'),
    '9.6.0': S('code_at_add', note='counted thresholds (product ratings, injuries, Civic Titanium)'),
    '9.8.0': S('code_at_add', fields=('research_innovation',), note='research floor from trials and grants'),
    '9.9.0': S('display', note='startup wording'),
    '9.10.0': S('question', fields=('future_impact',)),
    '9.14.0': S('model_ask', writer='model', fields=('organisation_type', 'ownership_structure')),
    '9.18.0': S('in_place', note='hand-answer overlay; posted-pay share and venture round in new prompts'),
    '9.18.2': S('record_check', writer='hand', note='every non-default level cites an item (cite_backfill applied)'),
    '9.18.3': S('in_place', writer='hand', note='uncited levels corrected (cite_by_hand)'),
    '9.19.0': S('record_judgement', writer='hand', touches='none', note="'found no' only after own searches: answers keep their versions"),
    '9.20.0': S('in_place', writer='hand', fields=('answered_by',)),
    '9.23.0': S('question', types=('retail_or_grocery',), fields=('purpose_retail_or_grocery',)),
    '9.23.1': S('question', types=('staffing_or_recruiting',), fields=('staffing_placement', 'worker_pathways')),
    '9.24.0': S('question', types=('professional_services',), fields=('purpose_professional_services',)),
    '9.25.0': S('record_check', writer='hand', fields=('helped:',), note='helped: line; Reach floor; Impact Measurement Bronze'),
    '9.27.0': S('in_place', types=('manufacturing_or_industrial',), note='clean_or_health_products clarified (x_backfill)'),
    '9.28.0': S('in_place', writer='hand', fields=('review_rating_few',), note='ratings on <10 reviews (overlay)'),
    '9.29.0': S('question', types=('staffing_or_recruiting',), fields=('agency_standing',)),
    '9.30.0': S('record_check', writer='hand', note='top levels on 13 questions; INDEPENDENT_ONLY levels need an outside item'),
    '9.31.7': S('record_check', writer='hand', fields=('--staff',)),
    '9.32.0': S('question', fields=('advocacy_impact',)),
    '9.33.0': S('question', fields=('nature_protected', 'culture_access', 'matter_tie', 'entity_kind'), note='and status=dismissed_or_cleared'),
    '9.34.0': S('question', fields=('quality_outcomes', 'affordable_access', 'climate_solutions', 'donation_transplant'), note='and rewordings'),
    '9.35.0': S('question', fields=('job_kind', 'labour_relations', 'nonprofit_status') + tuple(f'purpose_{t}' for t in PURPOSE_35),
                note='purpose questions for 28 more types; Philanthropy counts money only'),
    '9.35.1': S('record_check', writer='hand', types=('government_or_public_agency',), fields=('enforcement_or_corrections',)),
    '9.36.0': S('display', writer='hand', note='warnings only'),
    '9.39.0': S('question', fields=('depth_of_need',)),
    '9.42.0': S('question', types=('government_or_public_agency', 'human_services_nonprofit', 'commercial'),
                fields=('mandate_focus', 'direct_service_to_individuals', 'jurisdiction_scale', 'change_delivered_per_person',
                        'change_beyond_individual_cases', 'what_the_product_is_used_for', 'main_customer_and_end_use')),
    '9.49.0': S('question', types=('university_or_college',), fields=('trains_for_public_service_jobs',)),
    '9.52.0': S('in_place', fields=('reach',)),
    '9.61.0': S('question', types=('university_or_college',), fields=('tuition_band',)),
    '9.63.0': S('question', types=('university_or_college',), fields=('special_mission_designation',)),
    '9.65.0': S('in_place', writer='hand', note='the 7 newer medals answered for old hand answers (impact_medals_backfill)'),
    '9.67.0': S('question', types=('school_or_district',), fields=('pupils_served',)),
    '9.71.0': S('record_judgement', writer='hand', fields=('philanthropy',), touches='philanthropy_medal',
                note='new type fundraising_or_giving_platform; Philanthropy counts money raised for causes at a tenth'),
    '9.72.0': S('question', types=('fundraising_or_giving_platform',), fields=('funded_fraud',)),
    '9.72.1': S('code_at_add', fields=('organisation_size',), note='Form 990 payroll size is a floor'),
    '9.73.0': S('in_place', fields=('reach',), note='Reach uncapped'),
    '9.73.1': S('record_check', writer='hand', fields=('sent=',), note='sent= beside rate=, in the band; other refusals'),
    '9.74.0': S('record_judgement', fields=('climate_solutions',), touches='climate_medal', judged=True, note='widened to waste, water, land'),
    '9.75.0': S('question', types=('software_or_internet', 'it_services_or_consulting', 'business_services'), fields=('product_purpose',),
                note='saves_lives_or_prevents_grave_harm level'),
    '9.76.1': S('in_place'),
    '9.78.0': S('question', types=('university_or_college',), fields=('runs_hospital_or_medical_school',)),
    '9.79.0': S('question', types=('human_services_nonprofit',), fields=('main_human_service',)),
    '9.81.0': S('question', types=('research_institute',), fields=('research_main_use',)),
    '9.82.0': S('question', types=('other',), fields=('main_activity_other',)),
    '9.83.0': S('question', types=('university_or_college', 'hospital_or_health_system'), fields=('university_main_field', 'hospital_main_role')),
    '9.84.0': S('code_at_add', writer='hand', fields=('helped:',), note='helped total over a stated span counts total / years'),
    '9.85.0': S('in_place', note='unasked type questions backfilled'),
    '9.87.0': S('record_check', writer='hand', types=('manufacturing_or_industrial',), fields=('q=DEFAULT@0', 'manufacturing_product_line')),
    '9.88.0': S('record_check', writer='hand', fields=('philanthropy', 'reach', 'quality_outcomes', 'future_impact'),
                note='status-Golds removed; a re-record keeps backfills'),
    '9.89.0': S('in_place', writer='hand', note='every-employer questions backfilled; re-adds carry backfills'),
    '9.90.0': S('record_judgement', fields=('climate_solutions', 'nature_protected'), touches='climate_or_nature_medal',
                note='half steps; own report one level below verified; Platinum+ only for main work'),
    '9.92.0': S('record_check', writer='hand', fields=('subsrc=', 'rate=', 'comp=', 'size='), note='numbers-first review numbers, bands'),
    '9.122.0': S('question', writer='hand', fields=('chips',), note='user-facing category chips: at least 3 values, backfilled by code (chips_backfill.py)'),
    '9.122.1': S('question', fields=('reach_number', 'philanthropy_number', 'climate_solutions_number', 'nature_protected_number'), note='numeric medals: the figure beside each (medal_numbers.py backfill, by code)'),
    '9.123.0': S('weights', note='finding ladders: tied levels step down 0.25 below nothing found (layer.json typed rows, weights 1.1.0); no re-grade'),
    '9.124.0': S('display', note='balanced everywhere: search order, badges and tiles read the user-facing scores; no stored score changes'),
    '9.125.0': S('display', note='the category tiles bar (IMPACT_TILE_MIN_*); display only, no stored score changes'),
    '9.126.0': S('display', note='the impact badge bar (IMPACT_BADGE_MIN_*); display only, no stored score changes'),
    '9.128.4': S('record_check', writer='hand', fields=('considered',),
                 note='the legally separate claim is checked only where the item can be the employer\'s (an employer phrase, not a person\'s name) or the answer calls the entity a parent, subsidiary or affiliate; another company\'s item (another legal form and country) is set aside; no stored answer changes unless it is refused at its next add'),
    '9.128.3': S('record_check', writer='hand', fields=('considered',),
                 note='a considered or notme reason that says an entity is legally separate cites the item that states it (hand_claim_checks.legal_separation_problems); '
                      'a LARGE considered check is chunked (manual 2.0.0); no stored answer changes unless it is refused at its next add'),
    '9.128.2': S('record_check', writer='hand', fields=('qol', 'complain', 'praise'),
                 note='review numbers from a page that states 10 or more reviews (not a search, filtered, single-review, place or jobs page); '
                      'complaint and praise themes on two or more distinct reviews (hand_claim_checks, 9.128.2); drycheck.py finds the stored '
                      'answers these refuse; no stored answer changes unless it is refused'),
    '9.128.1': S('record_check', writer='hand', fields=('medals',),
                 note='accolade items read by title (awards, Top/Best Hospital, Healthgrades); a non-default programme medal needs an item that states a count '
                      '(scoringGuide 10.81); drycheck.py finds the stored answers these refuse; no stored answer changes unless it is refused'),
    '9.128.0': S('code_at_add', writer='hand', fields=('summaries', 'support:'),
                 note='claims with exact source spans: each summary sentence\'s cited items carry a hidden support line whose excerpt is in the item; '
                      'figures, proper nouns and qualifier words must be in the excerpts (warnings at add and update-check until the owner decides '
                      'hand_score.SUPPORT_REFUSES); hand answers gain support lines at their next full re-record or update; no stored answer changes'),
    '9.127.3': S('code_at_add', writer='hand', fields=('considered:', 'notme:'),
                 note='a notme or other_party reason on a serious-matter item must name the other party the item names, and say it is separate '
                      'where the item names the employer (add refuses otherwise); accepted markings go to the review report; no stored answer changes'),
    '9.127.2': S('code_at_add', writer='hand', fields=('summaries', 'considered:'),
                 note='narration refused at add and update-check; serious-matter items cited or listed in considered:; notme serious items warned; '
                      'no stored answer changes (the next update of a stored line applies the gates to it)'),
    '9.127.1': S('code_at_add', writer='hand', fields=('medals', 'helped:'),
                 note='the accolade rule narrowed to the item that IS a ranking, accreditation or certification (item_rules.accolade_item): '
                      'a stored answer whose medal cites such an item re-adds from its compact; the answers it no longer refuses are promoted',
                 also=(S('in_place', writer='hand', fields=('helped:',), note='the server accuracy check refuses event units '
                         '(accuracy_rules.json eventUnits, 1.1.0): a stored visits or uses line is re-answered before release'),)),
    '9.94.0': S('code_at_add', writer='hand', fields=('reach', 'treat'), note='Reach follows helped: both ways'),
    '9.94.1': S('record_check', writer='hand', fields=('scope=',), note='helped: scope=whole|part'),
    '9.95.0': S('question', types=('international_aid_or_human_rights',), fields=('main_way_it_works',)),
    '9.95.1': S('record_judgement', writer='hand', types=('logistics_or_transport', 'government_or_public_agency', 'childcare_or_early_education'),
                fields=('helped:',), touches='transit_helped', note='transit ridership sets no helped:'),
    '9.96.0': S('question', types=('hospital_or_health_system',), fields=('hospital_quality_rating',)),
    '9.97.0': S('question', types=('university_or_college',), fields=('college_graduation_outcome',)),
    '9.98.0': S('record_check', writer='hand', types=('school_or_district',), note='no school-district medal on College Scorecard'),
    '9.98.1': S('code_at_add', writer='hand', fields=('organisation_size',), note='answer_staff'),
    '9.99.0': S('question', types=('human_services_nonprofit',), fields=('services_free_to_people_served',)),
    '9.100.0': S('question', types=('museum_library_or_heritage', 'education_services', 'advocacy_or_policy', 'membership_or_professional_body'),
                 fields=('purpose_museum_library_or_heritage', 'purpose_education_services', 'purpose_advocacy_or_policy',
                         'purpose_membership_or_professional_body'), note='and `add` refuses type other'),
    '9.101.0': S('in_place', writer='model', note="model answers' questions backfilled; one layer"),
    '9.103.0': S('question', types=('climate_or_clean_energy',), fields=('early_stage_climate_technology',)),
    '9.105.0': S('question', types=('human_services_nonprofit',), fields=('fee_paid_membership_service',)),
    '9.108.0': S('question', types=('manufacturing_or_industrial',), fields=('clean_or_health_kind',)),
    '9.109.0': S('question', types=('emergency_medical_or_rescue_services',), fields=('purpose_emergency_medical_or_rescue_services',)),
    '9.111.0': S('question', types=('childcare_or_early_education', 'school_or_district'), fields=('runs_head_start', 'school_fee_band')),
    '9.112.0': S('question', types=('human_services_nonprofit',), fields=('survivor_or_legal_programme',)),
    '9.115.0': S('question', types=('conservation_or_animal_welfare',), fields=('iucn_member_or_red_list_work',)),
    '9.116.1': S('code_at_add', note='opioid and deleted-OSHA rules'),
    '9.116.2': S('code_at_add', fields=('organisation_size',), note='Form 990 profile headcount leads the size floor'),
    '9.116.3': S('record_check', writer='hand', fields=('subsrc=', 'rate='), note='Glassdoor category numbers in markdown-link form'),
    '9.116.4': S('code_at_add', fields=('organisation_size',)),
    '9.116.5': S('code_at_add', types=('government_or_public_agency',), note="an enforcer's own releases set no level"),
    '9.117.0': S('question', types=('membership_or_professional_body',), fields=('public_beyond_members',), note='and typed rungs (weights)'),
    '9.118.0': S('in_place', note='version alignment: backfills (overlay), the overlay fix, medal-flag re-records'),
    '9.119.0': S('record_check', writer='hand', types=('software_or_internet', 'it_services_or_consulting', 'business_services'),
                 fields=('purpose_customers',), judged=False,
                 note='`add` asks purpose_customers of a business product or service; scopes, the update matrix and the bulk updates'),
    '9.120.0': S('record_judgement', writer='all', fields=('allegation_gravity', 'legal_status', 'legal_severity', 'matter_tie',
                                                          'harm_to_people_served'), touches='grave_or_death', keyed=True,
                 note="the owner's grave rulings of 2026-10-23 (scoringGuide 8.8: an attacker in its care follows the outside-attacker "
                      "rule, a suicide with no outside finding is not grave, a subsidiary with its own legal identity is its own "
                      "record) and the grave table (scoringGuide's Seriousness table; the brief's grave lines): answers whose "
                      "allegation_gravity is grave, that hold a matter_tie, or whose cited legal or harm items name a death or abuse "
                      "(grave_audit_2026_10_24), until the grave audit has checked them"),
    '9.121.0': S('record_judgement', writer='all', fields=('allegation_gravity', 'legal_status', 'legal_severity', 'matter_tie',
                                                          'harm_to_people_served'), touches='grave_rulings_1024', keyed=True,
                 note="the owner's four grave rulings of 2026-10-24 (scoringGuide 8.9): staff's covert filming of people in its care "
                      "is abuse; a third party's killing on its premises or by a contractor's worker is harm only without a finding "
                      "of its own failure; a legally separate subsidiary's matters stay off the parent; a toxic-exposure, nuisance or "
                      "asbestos settlement with no death or finding is not grave. Reaches the answers the grave audit's second pass "
                      "names (out/rulings_population.json: the rulings' keys, the subsidiary screen's, the full-evidence screen's) "
                      "until checked (out/rulings_checked.json)"),
    '9.127.0': S('code_at_add', writer='hand', fields=('impact_measurement', 'helped:', 'medals', 'legal_status'),
                 note="the owner's rulings of 2026-10-27 (scoringGuide 10.80): Impact Measurement never from a count of people served "
                      "alone (its derivation removed: a re-add changes the levels); visits, admissions and other events refused as "
                      "people (helped units, a refusal); no medal from a ranking, accreditation or certification (a refusal); a DPA is "
                      "ruled_against_or_penalised (a refusal); labour_relations organising_unrecognised (a new level, no stored answer "
                      "holds it); a multi-year total is total / N a year (9.84.0, confirmed by the ruling)",
                 also=(S('record_judgement', writer='model', fields=('legal_status',), touches='dpa_criminal', keyed=True,
                         note="9.127.0: a model answer's legal_status criminal_conviction is re-read for a deferred prosecution "
                              "agreement (ruled_against_or_penalised unless its item names a plea or a conviction)"),)),
}

# The version a question entered (for `aligned_to`): from SCOPES, then the questions no single line names.
QUESTION_SINCE = {f: v for v, s in SCOPES.items() if s['kind'] in ('question', 'model_ask') for f in s['fields']}
QUESTION_SINCE.setdefault('purpose_customers', '9.24.0')    # judged: purpose_customers_hand.py, the 9.2x business questions
QUESTION_SINCE.setdefault('main_activity_other', '9.82.0')


def vkey(v):
    m = re.match(r'(\d+)\.(\d+)\.(\d+)', v or '')
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def question_since(q):
    """The version a question was first asked (purpose_X of a type added later: 9.35.0 unless SCOPES names it)."""
    if q in QUESTION_SINCE:
        return QUESTION_SINCE[q]
    return '9.35.0' if q.startswith('purpose_') else '9.42.0'   # judged: type purposes 9.35.0, type facts 9.42.0 and after


@lru_cache(maxsize=1)
def lines():
    """{version: its PIPELINE_VERSIONS.md line} for every 9.x version."""
    out = {}
    for line in VERSIONS_MD.read_text().split('\n'):
        m = re.match(r'\| (9\.\d+\.\d+) \| ', line)
        if m:
            out[m.group(1)] = line
    return out


AUTO = [(r'refit|re-?balance|points|intercept|\bcap(?:ped|s)?\b|floor|layer|rows?\b|weights?|ridge|calibrat|knots', 'weights'),
        (r'tray|header|label|wording|shown|display|the site shows|medals window|page', 'display')]


def auto(line):
    for pat, kind in AUTO:
        if re.search(pat, line, re.I):
            return S(kind, note='auto from its line')
    return S('weights', note='auto from its line (no question, token or recording rule named)')


def scope(version):
    return SCOPES.get(version) or auto(lines().get(version, ''))


@lru_cache(maxsize=1)
def all_scopes():
    return {v: scope(v) for v in sorted(lines(), key=vkey)}


# Predicates for record_judgement scopes: does this rule reach this stored answer? (answers: the rubric as stored)
def _medal(a, *qs):
    imp = a.get('impact') or {}
    return any(imp.get(q) not in (None, 'none_found', 'not_shown', 'none') for q in qs)


TOUCHES = {
    'none': lambda a, t: False,
    'all': lambda a, t: True,   # 9.129.0: the whole site
    # 9.120.0 without a key (KEYED_TOUCHES['grave_or_death'] is what census.py asks): a grave matter or a matter_tie
    'grave_or_death': lambda a, t: (a.get('audit') or {}).get('allegation_gravity') == 'grave' or bool((a.get('impact') or {}).get('matter_tie')),
    'grave_rulings_1024': lambda a, t: False,   # 9.121.0: keyed only (KEYED_TOUCHES)
    'philanthropy_medal': lambda a, t: _medal(a, 'philanthropy'),
    'climate_medal': lambda a, t: _medal(a, 'climate_solutions'),
    'climate_or_nature_medal': lambda a, t: _medal(a, 'climate_solutions', 'nature_protected'),
    'transit_helped': lambda a, t: t in ('logistics_or_transport', 'government_or_public_agency') and _medal(a, 'reach')
                                   and 'transit' in str((a.get('impact') or {}).get('reach_fact') or '').lower(),
}


# 9.120.0 (the grave audit, 2026-10-24): the answers the grave rulings and the grave table can reach are the grave audit's
# population (python/experiments/grave_audit_2026_10_24/out/population.json: grave, a matter_tie, or a cited legal or harm item
# naming a death or abuse, gathered from every live answer when the version was adopted); an answer leaves the scope once the
# audit has checked it (out/checked.json: {key: {savedAtMs, class, how}}, bound to the answer it checked) or is recorded again
# at 9.120.0 or later (the version test above).
GRAVE_AUDIT = HERE / 'experiments' / 'grave_audit_2026_10_24' / 'out'


@lru_cache(maxsize=4)
def _grave_audit(pop_name='population.json', chk_name='checked.json'):
    import json
    pop = GRAVE_AUDIT / pop_name
    chk = GRAVE_AUDIT / chk_name
    keys = set(json.loads(pop.read_text())) if pop.exists() else set()
    checked = json.loads(chk.read_text()) if chk.exists() else {}
    return keys, checked


def _unchecked(key, saved, checked):
    c = checked.get(key)
    return not (c and int(c.get('savedAtMs') or 0) == int(saved or 0))


def _grave_or_death(a, t, key, saved):
    keys, checked = _grave_audit()
    if not (key in keys or TOUCHES['grave_or_death'](a, t)):
        return False
    return _unchecked(key, saved, checked)


def _grave_rulings_1024(a, t, key, saved):
    # 9.121.0: only the keys the audit's second pass names (the rulings reach no answer by its levels alone)
    keys, checked = _grave_audit('rulings_population.json', 'rulings_checked.json')
    return key in keys and _unchecked(key, saved, checked)


# 9.127.0 (scoringGuide 10.80): a model answer with criminal_conviction may rest on a deferred prosecution agreement, which is
# ruled_against_or_penalised; only a re-read of its item tells. (Hand answers are judged by the refusal of `add`, drycheck.py.)
TOUCHES['dpa_criminal'] = lambda a, t: (a.get('audit') or {}).get('legal_status') == 'criminal_conviction'
KEYED_TOUCHES = {'grave_or_death': _grave_or_death, 'grave_rulings_1024': _grave_rulings_1024,
                 'dpa_criminal': lambda a, t, key, saved: TOUCHES['dpa_criminal'](a, t)}


def touching(recorded, answers, otype, writer, newest=None, key=None, saved=None, keyed_only=False):
    """[(version, why)] of the versions after `recorded` whose scope can reach this answer and that only a reader closes
    (record_judgement): question, record_check and code_at_add scopes are judged by the census and drycheck instead.
    `key`, `saved`: the answer's employer key and savedAtMs, for a keyed scope (9.120.0); `keyed_only`: only keyed scopes
    (census.py asks those of model answers)."""
    out = []
    for v, scope in all_scopes().items():
        if vkey(v) <= vkey(recorded) or (newest and vkey(v) > vkey(newest)):
            continue
        for s in parts(scope):
            if s['kind'] != 'record_judgement':
                continue
            if keyed_only and not s.get('keyed'):
                continue
            if s['writer'] not in ('all', writer) or (s['types'] and otype not in s['types']):
                continue
            if s.get('keyed') and key is not None:
                hit = KEYED_TOUCHES[s['touches']](answers, otype, key, saved)
            else:
                hit = TOUCHES[s['touches']](answers, otype)
            if hit:
                out.append((v, s['note'] or s['touches']))
                break
    return out


if __name__ == '__main__':
    A = all_scopes()
    if '--check' in sys.argv:
        valid = ('weights', 'display', 'in_place', 'question', 'code_at_add', 'record_check', 'record_judgement', 'model_ask', 'major')
        bad = [v for v, s in A.items() if any(p['kind'] not in valid for p in parts(s))]
        print(len(A), 'versions;', len(bad), 'without a valid scope')
        sys.exit(1 if bad else 0)
    import collections
    print(collections.Counter(s['kind'] for s in A.values()))
    for v, s in A.items():
        print(f"{v:9s} {s['kind']:17s} {s['writer']:5s} {','.join(s['types'] or ('any',))[:40]:40s} {','.join(s['fields'])[:50]:50s} "
              f"{'judged' if s['judged'] else ''} {s['note'][:60]}")
