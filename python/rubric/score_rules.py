"""The owner's chosen scoring rules (2026-12-15, rubricRuleChoices.json / rubricRuleChoices.md): deterministic floors and caps for Impact and Org.

32 of the 41 suggestions in ruleSuggestions.html were chosen. This module is where they live in code:

  - RULES is read from rubricRuleChoices.json (the chosen ones), so the list is never retyped.
  - A rule is IMPLEMENTED when it needs no fact the grades do not already hold (FREE below): it runs inside
    score_adjust.adjust() ONLY while the owner's switch file python/rubric/score_rules.on exists (never create it from a worker).
  - Every other rule WAITS for the facts list (rubricRuleChoices.md, step 1: fixed yes/no facts with source numbers, extracted by
    Haiku readers over all the search evidence). Its row below names the facts it needs, so the facts list can be built from this table.
  - Every application is returned as a note beginning with the rule id (M3: rule id, before, after) so the re-balance can log it.

    bash python/lean/dbc.sh py rubric/score_adjust.py rules      # chosen / implemented / waiting, and what the implemented rules would move now
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SWITCH = HERE / 'score_rules.on'
CHOICES = ROOT / 'rubricRuleChoices.json'

# facts each chosen rule needs (None = no new fact: the grades and the exceptional list already carry it).
NEEDS = {
    'I1': ['charity_evaluator_stars_or_pct'], 'I2': ['rct_or_independent_evaluation_of_core_programme'],
    'I3': ['leapfrog_grade', 'cms_stars'], 'I4': ['top_public_school_rating'],
    'I5': ['verified_climate_figure'], 'I6': ['b_corp', 'hide_category'],
    'I7': ['validated_sbt', 'verified_emissions_inventory', 'greenwashing_or_env_harm_found'],
    'I8': None,      # the exceptional list's minimums: already applied by score_adjust.adjust (exceptional minimum overall, chips)
    'I10': ['greenwashing_found_by_regulator', 'finding_withdrawn_or_overturned'],
    'I11': ['regulator_found_harm_to_users', 'mission_ladder_anchor'],
    'I13': ['form990_programme_share', 'charity_evaluator_stars_or_pct'],
    'I14': ['charity_evaluator_stars_or_pct'],
    'I15': ['found_harm_users_or_env', 'harm_remedied_and_closed'],
    'I16': ['hide_category_at_scale'],
    'I17': None,     # Impact and Org are on the grade itself
    'O1': ['audited_financials', 'unqualified_opinion', 'regulator_found_matter_count'],
    'O2': ['public_body_or_supervised_utility', 'qualified_opinion'],
    'O3': ['b_corp_or_employee_owned', 'regulator_found_matter_count'],
    'O4': ['listed', 'profitable', 'independent_board', 'regulator_found_matter_count'],
    'O5': ['charity_evaluator_stars_or_pct'], 'O6': ['iso_37001_or_27001', 'fraud_or_breach_found'],
    'O7': ['matter_status_dismissed_withdrawn_or_won'], 'O8': ['matter_status_pending_only'],
    'O11': ['found_matter_kinds_count', 'single_case'],
    'O16': ['retaliation_or_discrimination_found', 'settled_with_remedy_and_closed'],
    'O18': ['audited_financials', 'independent_board', 'regulator_found_matter_count'],
    'O19': ['non_staff_death_or_abuse_found', 'cause_remedied_per_regulator'],
    'M1': ['facts list itself'], 'M2': ['grader prompt change'], 'M3': ['rule log table'],
    'M4': ['go green check + one golden example per rule'], 'M5': ['facts stored with each grade, third-reading queue'],
}
FREE = ('I8', 'I17')


def enabled():
    return SWITCH.exists()


def chosen():
    try:
        return [r for r in json.loads(CHOICES.read_text())['rules'] if r.get('chosen')]
    except Exception:
        return []


def apply_free(key, i, q, o, exceptional=False):
    """The implemented rules on a grade's numbers. Returns (impact, org, [notes]) where a note is 'RULEID field before -> after'."""
    notes = []
    if not enabled() or exceptional:
        return i, o, notes
    if o < 40 and i > 70:      # I17: a claimed-impact employer with an Org score below 40 caps Impact at 70
        notes.append(f'I17 impact {i} -> 70')
        i = 70
    return i, o, notes


def status(grades=None):
    """{chosen, implemented, waiting, would_move} for the report; grades = {key: {impact, qol, org}} (the balanced export)."""
    ch = chosen()
    ids = [r['id'] for r in ch]
    impl = [x for x in ids if x in FREE]
    waiting = {x: NEEDS.get(x) for x in ids if x not in FREE}
    would = {}
    if grades:
        would['I17'] = sorted(k for k, g in grades.items() if g['org'] < 40 and g['impact'] > 70)
    return {'chosen': len(ids), 'implemented': impl, 'switchOn': enabled(), 'waiting': waiting, 'wouldMove': would}
