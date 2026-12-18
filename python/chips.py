"""User-facing category chips (the owner, 2026-10-25: "each employer has at least 3 user facing category chips assigned to
them. This is a separate system from the medal category, and is purely for user sorting. One of the legal categories can be
'none', but it needs at least 3 tokens"). Pipeline 9.122.0.

The chips are the site's employer impact categories (server/src/searching/EmployerImpactCategory.ts, the filter tiles of
client/src/EmployerCategoryFilter.tsx) plus the token `none`. Every evidence-scored employer's answer holds `impact.chips`: a
list of at least 3 legal values, the real categories it fits from its evidence first, padded with `none`. `none` is never
shown as a filter chip. The medal category (what the medals window names at its top) is a different thing.

    python3 python/chips.py check VALUES...     # legal? (exit 1 when not)
"""
from __future__ import annotations

import sys

CATEGORIES = ('climate_energy_animal_welfare', 'health_medtech_mental_care', 'tech_ai_media_for_good', 'education_skills_opportunity',
              'veterans_human_rights_global_aid', 'social_safety_housing_community', 'disability_accessibility',
              'impact_finance_economic_inclusion')
NONE = 'none'
LEGAL = CATEGORIES + (NONE,)
MIN_CHIPS = 3
LABEL_TO_VALUE = {'Climate, Energy & Animal Welfare': CATEGORIES[0], 'Health, MedTech & Mental Care': CATEGORIES[1],
                  'Tech, AI & Media for good': CATEGORIES[2], 'Education, Skills & Opportunity': CATEGORIES[3],
                  'Veterans, Human Rights & Global Aid': CATEGORIES[4], 'Social Safety, Housing & Community': CATEGORIES[5],
                  'Disability & Accessibility': CATEGORIES[6], 'Impact Finance & Economic Inclusion': CATEGORIES[7]}

HEALTH_TYPES = ('hospital_or_health_system', 'childrens_hospital', 'community_health_or_clinic', 'senior_or_long_term_care', 'mental_health_services',
                'pharma_or_biotech', 'medical_devices', 'health_tech_or_services', 'emergency_medical_or_rescue_services', 'home_or_disability_care')
EDU_TYPES = ('university_or_college', 'school_or_district', 'childcare_or_early_education', 'research_institute', 'education_services')
FINANCE_TYPES = ('community_finance', 'fundraising_or_giving_platform', 'investment_or_financial_services')
TECH_TYPES = ('software_or_internet', 'it_services_or_consulting', 'media_or_entertainment')
# medal -> category (a medal at any level above none_found shows the employer does that work)
MEDAL_CHIP = {'climate_solutions': CATEGORIES[0], 'nature_protected': CATEGORIES[0], 'donation_transplant': CATEGORIES[1],
              'human_rights': CATEGORIES[4], 'essential_needs': CATEGORIES[5], 'serving_vulnerable': CATEGORIES[5],
              'civic_infrastructure': CATEGORIES[5], 'inclusive_workforce': CATEGORIES[6], 'culture_access': CATEGORIES[3]}


def _held(v):
    return isinstance(v, str) and v not in ('', 'none_found', 'none', 'unknown')


def derive(otype, impact, type_categories=None, classified=()):
    """The chips code can read from a stored answer: its type's categories (scorecard.json typeCategories, labels), a stored
    classification's, and the medals it holds, real categories first and `none` padding to 3. Deterministic; a scorer's own
    `chips:` line outranks it."""
    out = []

    def add(v):
        if v in CATEGORIES and v not in out:
            out.append(v)
    for label in (type_categories or {}).get(otype, ()):
        add(LABEL_TO_VALUE.get(label))
    for label in classified:
        add(LABEL_TO_VALUE.get(label))
    imp = impact or {}
    for q, chip in MEDAL_CHIP.items():
        if _held(imp.get(q)):
            add(chip)
    if _held(imp.get('quality_outcomes')) or _held(imp.get('affordable_access')):
        add(CATEGORIES[1] if otype in HEALTH_TYPES else CATEGORIES[3] if otype in EDU_TYPES else None)
    if _held(imp.get('customers_empowered')):
        add(CATEGORIES[3] if otype in EDU_TYPES else CATEGORIES[7] if otype in FINANCE_TYPES else None)
    if otype in TECH_TYPES and (_held(imp.get('tech_safety')) or imp.get('product_purpose') in ('serves_public_good', 'saves_lives_or_prevents_grave_harm')):
        add(CATEGORIES[2])
    return pad(out)


def pad(values):
    out = [v for v in values if v in CATEGORIES]
    out = list(dict.fromkeys(out))
    while len(out) < MIN_CHIPS:
        out.append(NONE)
    return out


def problems(values):
    """[] when `values` is a legal chip list: at least 3 entries, each legal, real categories not repeated."""
    if not isinstance(values, (list, tuple)):
        return ['chips: not a list']
    out = []
    if len(values) < MIN_CHIPS:
        out.append(f'chips: {len(values)} entries, at least {MIN_CHIPS} needed (real categories it fits, padded with none)')
    bad = [v for v in values if v not in LEGAL]
    if bad:
        out.append(f'chips: not legal: {", ".join(map(str, bad))} (legal: {" ".join(LEGAL)})')
    real = [v for v in values if v in CATEGORIES]
    if len(set(real)) != len(real):
        out.append('chips: a category is given twice')
    return out


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == 'check':
        p = problems(sys.argv[2:])
        print('\n'.join(p) or 'ok')
        sys.exit(1 if p else 0)
    print(__doc__)
