"""The hand questions and layer rows of pipeline 9.35.0 (the owner's go-ahead, 2026-10-12, on the audit of that day:
"Do 1-6: merge medals, don't prune. Try to fix the levels by making the standards reasonable").

- `job_kind` (Quality of Life): what most of its advertised jobs are. Blind readers told employers apart by it and no
  question held it: commission-only agencies, gig funnels and pay-to-join offers shared a signature with salaried employers.
- `labour_relations` (Quality of Life and Org Health): a recognised union or works council, a recent strike, or a finding
  of unlawful conduct against organising. A fifth of the day's summaries spoke of it; one tag held it.
- `nonprofit_status` (Impact, set by code from the ownership answer): Philanthropy's Gold was "is a registered nonprofit",
  held by 737 of 904; the medal now counts giving, and the status keeps its points here.
- TOP_ROWS: the good end of Org Health's and Quality of Life's questions. No hand answer of 2,757 used a top level, and
  the hand layer read each as the level below it (its `map`), so it could earn nothing. Each now earns placeholder points.

Every point here is a placeholder of mine until enough answers hold the level to fit it (as 9.23.0 did for retail).
product_kinds.apply writes them, with the product tier lists, into layer.json (the one layer since 9.101.0).
"""
from __future__ import annotations

import product_kinds
import type_facts

SOURCE = '9.35.0 (placeholder until fitted)'

JOB_KIND = ('salaried_or_professional', 'skilled_trades_or_clinical', 'hourly_frontline', 'temporary_or_agency_placements',
            'commission_only_or_gig', 'pay_to_join', 'not_shown')
# 9.127.0 (the owner's ruling of 2026-10-27, scoringGuide 10.80): workers organised without recognition sit between a recognised
# union and Baseline. Its points are placeholders (the midpoint of the recognised and Baseline rows) until a labour refit fits them.
LABOUR = ('recognised_union_or_works_council', 'organising_unrecognised', 'none_shown', 'recent_strike_or_dispute',
          'unlawful_anti_union_finding')
# 9.39.0: how deep the need is that its main work meets. Among 895 worker-scored employers read blind twice, the largest misses
# left after 9.38.0 were of this kind: readers put childhood-cancer, HIV, refugee and extreme-poverty work above its score
# and ordinary local institutions below theirs. Sorted from their Impact summaries, the readers' gap is +1.8 to +2.7 for
# `life_or_extreme_need` and -0.9 to -3.3 for `serious_need` against `everyday_need`, on the shown half, the hidden half and
# the first 110 alike (experiments/2026-10-12_worker_layer.ipynb). Its points are in the workers' layer only, fitted there.
NEED = ('life_or_extreme_need', 'serious_need', 'everyday_need', 'commercial_or_other')
X_LEVELS = {'job_kind': JOB_KIND, 'labour_relations': LABOUR, 'depth_of_need': NEED}
X_DEFAULTS = {'job_kind': 'not_shown', 'labour_relations': 'none_shown', 'depth_of_need': 'commercial_or_other'}
# What the hiring-model answer must say beside a job kind (hand_score warns otherwise).
HIRING_MODEL_FOR = {'commission_only_or_gig': ('some_red_flags', 'mlm_or_pay_to_work'), 'pay_to_join': ('mlm_or_pay_to_work',)}
# Philanthropy Gold's worth to a hand answer before 9.35.0 (its base points times Impact's scale, plus its layer rows).
NONPROFIT_POINTS = 7.3


def _row(score, name, levels, points, part=None, missing='none'):
    return score, {'question': name, 'part': part or score, 'field': name, 'missing': missing, 'levels': list(levels), 'points': points, 'source': SOURCE}


# (score, question, levels that earn it, points). A higher level is listed in every row below it, so its points add up.
TOP_ROWS = [
    ('audit', 'product_service_health', ('exceptional_reputation', 'world_class_reputation'), 2.0),
    ('audit', 'product_service_health', ('world_class_reputation',), 1.0),
    ('audit', 'layoffs', ('exceptional_retention',), 1.5),
    ('audit', 'worker_protection', ('exemplary_practices',), 2.0),
    ('audit', 'governance', ('certified', 'exemplary'), 1.5),
    ('audit', 'governance', ('exemplary',), 1.0),
    ('audit', 'leadership', ('exceptional',), 1.5),
    ('audit', 'regulatory_enforcement', ('exemplary_compliance',), 2.0),
    ('audit', 'public_controversies', ('positive', 'very_positive', 'praised_for_the_vulnerable'), 1.0),
    ('audit', 'public_controversies', ('very_positive', 'praised_for_the_vulnerable'), 1.0),
    ('audit', 'public_controversies', ('praised_for_the_vulnerable',), 1.0),
    ('audit', 'data_breaches', ('strong_protection', 'exceptional_protection'), 1.0),
    ('audit', 'data_breaches', ('exceptional_protection',), 1.0),
    ('audit', 'financial_health', ('exceptional_strength',), 1.0),
    ('qualityOfLife', 'physical_safety', ('strong_safety', 'exceptional_safety'), 1.0),
    ('qualityOfLife', 'physical_safety', ('exceptional_safety',), 1.0),
    ('qualityOfLife', 'career_growth', ('strong', 'very_strong', 'exceptional_investment'), 1.0),
    ('qualityOfLife', 'career_growth', ('very_strong', 'exceptional_investment'), 1.0),
    ('qualityOfLife', 'career_growth', ('exceptional_investment',), 1.0),
    ('qualityOfLife', 'work_life_balance', ('short_week',), 2.0),
    ('qualityOfLife', 'treatment', ('very_respectful',), 1.0),
]


def layer_rows():
    out = {'audit': [], 'qualityOfLife': [], 'impact': []}
    for score, name, levels, points in TOP_ROWS:
        out[score].append(_row(score, name, levels, points, missing='missing')[1])
    # The x answers are stored with Impact's, whatever score reads them.
    out['qualityOfLife'].append(_row('qualityOfLife', 'job_kind', ('commission_only_or_gig',), -5.0, part='impact')[1])
    out['qualityOfLife'].append(_row('qualityOfLife', 'job_kind', ('pay_to_join',), -10.0, part='impact')[1])
    # 9.36.0: by the `unionised` tag of 1,809 graded hand answers, a recognised union goes with a blind Org Health grade 0.7
    # above the score within its type and size, on both halves, and with no higher Quality of Life grade (-0.2): its
    # point moved from Quality of Life (+1, my guess) to Org Health (experiments/2026-10-12_product_tier_fit.ipynb).
    out['audit'].append(_row('audit', 'labour_relations', ('recognised_union_or_works_council',), 0.7, part='impact')[1])
    out['audit'].append(_row('audit', 'labour_relations', ('unlawful_anti_union_finding',), -3.0, part='impact')[1])
    out['impact'].append(_row('impact', 'nonprofit_status', ('registered',), NONPROFIT_POINTS)[1])
    out['impact'] += type_facts.layer_rows()   # 9.42.0: fitted, with their own source mark
    return out


LABELS = {
    'job_kind': {
        'label': 'Kind of Job', 'ask': 'What are most of the jobs it advertises?',
        'names': {'salaried_or_professional': 'Salaried or professional roles', 'skilled_trades_or_clinical': 'Skilled trades or clinical roles',
                  'hourly_frontline': 'Hourly frontline roles', 'temporary_or_agency_placements': 'Temporary or agency placements',
                  'commission_only_or_gig': 'Commission-only or gig work', 'pay_to_join': 'Pay-to-join offers', 'not_shown': 'Baseline'},
        'details': {'salaried_or_professional': 'most of its ads are salaried office, professional, technical or management roles',
                    'skilled_trades_or_clinical': 'most are licensed or skilled roles paid by the hour or the shift: nurses, therapists, electricians, mechanics, drivers with a licence class',
                    'hourly_frontline': 'most are hourly roles in shops, warehouses, kitchens, call centres, cleaning or care assistance',
                    'temporary_or_agency_placements': 'most are temporary, seasonal or contract roles, or placements with another employer',
                    'commission_only_or_gig': 'most pay by commission alone, by the task or as self-employed contractors, with no wage or salary',
                    'pay_to_join': 'the applicant pays to start: a franchise or licence fee, stock to buy, paid training, or recruiting others',
                    'not_shown': 'no item shows what most of its jobs are'}},
    'labour_relations': {
        'label': 'Labour Relations', 'ask': 'Do its staff bargain together, and how has it met them?',
        'names': {'recognised_union_or_works_council': 'A recognised union or works council',
                  'organising_unrecognised': 'Workers organised without recognition', 'none_shown': 'Baseline',
                  'recent_strike_or_dispute': 'A strike or bargaining dispute in the last 5 years',
                  'unlawful_anti_union_finding': 'A finding of unlawful conduct against organising'},
        'details': {'recognised_union_or_works_council': 'a union it recognises, a collective agreement in force, or an elected works council, with no finding below',
                    'organising_unrecognised': 'its staff have formed or joined a union or an organising group that it does not recognise (no bargaining, no agreement): an item says the workers organised and the employer did not recognise them, and no finding below',
                    'none_shown': 'no item shows a union, an agreement or a dispute',
                    'recent_strike_or_dispute': 'a strike, a lockout or a bargaining impasse reported in the last 5 years (a dispute is not a fault: it earns and costs nothing)',
                    'unlawful_anti_union_finding': 'a labour board, tribunal or court found it broke the law against staff who organised (retaliation, refusal to bargain, unlawful firings)'}},
    'depth_of_need': {
        'label': 'Depth of Need', 'ask': 'How deep is the need its main work meets?',
        'names': {'life_or_extreme_need': 'Life-saving work or the most extreme need', 'serious_need': 'A serious need',
                  'everyday_need': 'An everyday public need', 'commercial_or_other': 'Baseline'},
        'details': {'life_or_extreme_need': 'its main work keeps people alive or lifts them out of the most extreme need: life-threatening disease and research on it, transplant and donation, emergency relief, hunger, refugees, extreme poverty or care in low-income countries, people fleeing violence, crisis lines',
                    'serious_need': 'its main work meets a serious need of people who would be badly off without it: general hospitals and clinics, mental-health and addiction treatment, disability and elder care, housing, child protection, safety-net and legal aid',
                    'everyday_need': 'its main work meets ordinary needs of the general public: schools, colleges, childcare, general government, public works, transit, parks, libraries, museums, conservation, community programmes, public media',
                    'commercial_or_other': 'an ordinary business, or work that meets none of these needs'}},
    'nonprofit_status': {
        'label': 'Nonprofit Status', 'ask': 'Is it a registered nonprofit or charity? (from its ownership answer)',
        'names': {'registered': 'A registered nonprofit or charity', 'none': 'Baseline'},
        'details': {'registered': 'its ownership answer is nonprofit or charity (IRS 501(c)(3), a charity register): counted here since 9.35.0, when Philanthropy & Giving stopped counting the status itself',
                    'none': 'not a registered nonprofit'}},
}


def apply_layer():
    about = ('9.35.0: placeholder rows, unfitted (product_kinds.py, hand_questions.py): a product tier list for the 28 types that had '
             'none, job_kind and labour_relations, nonprofit_status (Philanthropy Gold\'s former worth, set from the ownership answer) and '
             'points for the top levels of Org Health and Quality of Life that the layer had read as the level below.')
    tops = {}
    for score, name, levels, _ in TOP_ROWS:
        tops.setdefault((score, name), set()).update(levels)
    return product_kinds.apply(layer_rows(), {**LABELS, **type_facts.labels()}, about, [(score, name, sorted(levels)) for (score, name), levels in tops.items()])
