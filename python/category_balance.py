"""The category balance (pipeline 9.106.0, a display layer since 9.107.0; the owner, 2026-10-22: "re-balance scores across
positive impact categories. So on average, things like healthcare, medical tech, climate, child protection etc all have
roughly the same score distributions"; 2026-10-23: "make it a layer applied on top of scores just like how we re-balance scores
when they go to the server. Calculate score alignment for our goal on the pre-balance scores, not post balance").

    python3 python/category_balance.py fit      # stage every stored answer (the stored, pre-balance scores), fit, write category_balance.json
    python3 python/category_balance.py check    # the same scores with the layer on top: each category's median Impact against the target

The rule (server/src/searching/scorecard/CategoryBalanceLayer.ts applies it where scores are shown: tiles, rankings, the
impact badge's bar, the tray's last step; stored scores, the floor, the lock, refits and agreement never see it):
  - an employer is in an impact category by its organisation type (scorecard.json `typeCategories`) or, for an impact
    business, by its checked purpose answer (`PURPOSE_RULES`, 9.107.0); everyone else gets nothing;
  - the target is the median Impact (0-100) of all of them pooled;
  - each impact type gets points = n / (n + K) x (target - the type's median Impact), K = 10, and each purpose category the
    same rule over the businesses it lets in; never below 0 in Climate (the owner, 2026-10-23: never pull climate down);
  - the points are added to the Impact visitors see for every employer of the type or purpose category (the board's total
    follows by Impact's weight). A constant per group: order inside it, every medal and finding are unchanged.
  - Earnings the owner set above the readers on purpose stay on top (`ON_TOP_FIELDS`, `ON_TOP_SOURCES`): the medians are
    taken without them.
Run `fit` again after any change of the layer, the questions or the rules."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FILE = ROOT / 'server' / 'prompts' / 'company_ai_v8' / 'category_balance.json'
K = 10.0
TOLERANCE = 1.5   # a category's median Impact after the balance is within this of the target (python/tests/test_category_balance.py)
# Impact rows of layer.json the owner set above the readers on purpose (9.103.0's early-stage climate technology, 9.104.0's
# climate and nature step): their points are left out of the medians, so they stay on top of the balance.
ON_TOP_FIELDS = ('early_stage_climate_technology',)
ON_TOP_SOURCES = ('climate step 9.104.0',)
_ON_TOP_ROWS = None


def on_top(layer_answers) -> float:
    """The Impact points this employer earns from the ON_TOP rows (vibe_server.layer_value, the server's layerValue)."""
    global _ON_TOP_ROWS
    if _ON_TOP_ROWS is None:
        layer = json.loads((ROOT / 'server' / 'prompts' / 'company_ai_v8' / 'layer.json').read_text())
        _ON_TOP_ROWS = [r for r in layer['scores']['impact']['rows']
                        if r.get('field') in ON_TOP_FIELDS or str(r.get('source', '')) in ON_TOP_SOURCES]
    if not _ON_TOP_ROWS:
        return 0.0
    sys.path.insert(0, str(HERE / 'experiments' / 'tools'))
    from vibe_server import layer_value
    return sum(r['points'] for r in _ON_TOP_ROWS if layer_value(r, layer_answers) in r['levels'])


def _stage():
    """{key: (type, impact, overall, on_top, purpose category)} of every stored answer, staged on the server's code (the
    stored scores: the balance is a display layer the scorer never reads)."""
    os.environ.setdefault('STAGE_DIR', os.environ.get('BAL_STAGE_DIR', '/tmp/category_balance_stage'))
    sys.path.insert(0, str(HERE / 'experiments' / 'consistency_2026_10_22'))
    import c22
    S, LA = c22.score_all(answers_out=True)
    return rows_from(S, LA)


def rows_from(S, LA):
    out = {}
    for k, r in S.items():
        la = LA.get(k) or {}
        t = (la.get('impact') or {}).get('organisation_type') or r.get('type') or 'unknown'
        out[k] = (t, min(100.0, max(0.0, r['scores']['impact'])), r['scores']['overall'], on_top(la), purpose_category(la.get('impact') or {}))
    return out


def points_for(impact: dict, balance: dict) -> float:
    """CategoryBalanceLayer.balanceFor: the type's points, else the purpose category's, else 0."""
    t = impact.get('organisation_type')
    if t in balance['types']:
        return balance['types'][t]['points']
    c = purpose_category(impact, balance.get('purposeRules'))
    return (balance.get('purposeCategories') or {}).get(c, {}).get('points', 0.0) if c else 0.0


def balanced_rows(rows: dict, balance: dict) -> dict:
    """The rows with the layer on top (Impact + points within 0-100, the overall by Impact's weight 0.9 / 2.3)."""
    out = {}
    for k, (t, impact, overall, top, pc) in rows.items():
        p = balance['types'][t]['points'] if t in balance['types'] else ((balance.get('purposeCategories') or {}).get(pc, {}).get('points', 0.0) if pc else 0.0)
        shown = min(100.0, max(0.0, impact + p)) if impact > 0 else impact
        out[k] = (t, shown, overall + (shown - impact) * 0.9 / 2.3, top, pc)
    return out


def type_categories():
    d = json.loads((ROOT / 'server' / 'prompts' / 'company_ai_v8' / 'scorecard.json').read_text())
    return d.get('typeCategories') or {}


CLIMATE = 'Climate, Energy & Animal Welfare'
# 9.107.0 (the owner, 2026-10-23): impact businesses join a category by their checked purpose answer. A rule matches an
# employer of `type` whose `field` holds one of `levels`; `climate: 'required'` matches only with a climate_solutions medal,
# `climate: 'moves'` puts it in Climate when it holds one (else `category`). The first rule that matches counts.
# 9.108.0 (the follow-ups agent): `clean_or_health_kind` splits the clean-or-health purpose level: a manufacturer whose main
# products its evidence shows serve health or the life sciences (Avantor, Agilent, Sartorius, Shimadzu) joins Health, ahead of
# the Climate rules; every other clean-or-health manufacturer stays in Climate as in 9.107.0.
# 9.108.1 (the coordinator's ruling, 2026-10-23: climate ranks higher; categories by what an employer makes): a manufacturer
# whose checked `clean_or_health_kind` is clean energy or efficiency joins Climate whatever its general purpose answer, and a
# safety-only maker is not climate work: it joins no impact category (a rule whose category is None stops the search).
PURPOSE_RULES = [
    {'type': 'manufacturing_or_industrial', 'field': 'clean_or_health_kind', 'levels': ['health_or_life_science'],
     'category': 'Health, MedTech & Mental Care'},
    {'type': 'manufacturing_or_industrial', 'field': 'clean_or_health_kind', 'levels': ['clean_energy_or_efficiency'],
     'category': CLIMATE},
    {'type': 'manufacturing_or_industrial', 'field': 'manufacturing_product_line',
     'levels': ['efficiency_or_electrification', 'recycled_or_circular_materials'], 'category': CLIMATE},
    {'type': 'manufacturing_or_industrial', 'field': 'clean_or_health_kind', 'levels': ['safety'], 'category': None},
    {'type': 'manufacturing_or_industrial', 'field': 'purpose_manufacturing_or_industrial', 'levels': ['clean_or_health_products'],
     'category': CLIMATE},
    {'type': 'utility', 'field': 'purpose_utility', 'levels': ['water_or_public_power'], 'category': CLIMATE, 'climate': 'required'},
    {'type': 'software_or_internet', 'field': 'product_purpose', 'levels': ['serves_public_good', 'saves_lives_or_prevents_grave_harm'],
     'category': 'Tech, AI & Media for good'},
    {'type': 'media_or_entertainment', 'field': 'purpose_media_or_entertainment', 'levels': ['news_or_public_interest'],
     'category': 'Tech, AI & Media for good'},
    {'type': 'construction_or_real_estate', 'field': 'purpose_construction_or_real_estate', 'levels': ['green_affordable_or_public'],
     'category': 'Social Safety, Housing & Community', 'climate': 'moves'},
    {'type': 'health_insurer_or_benefits', 'field': 'purpose_health_insurer_or_benefits',
     'levels': ['public_programme_or_nonprofit_plan'], 'category': 'Health, MedTech & Mental Care'},
]
NO_MEDAL = {None, '', 'none_found', 'none', 'unknown', '~absent', 'n/a', 'not_shown'}


def _level(v):
    return v.get('level') if isinstance(v, dict) else v


def purpose_category(impact: dict, rules=None):
    """The category an impact business joins by its purpose answer (ScoreLayer.purposeCategory), or None."""
    has_climate = _level(impact.get('climate_solutions')) not in NO_MEDAL
    for r in rules or PURPOSE_RULES:
        if impact.get('organisation_type') != r['type'] or _level(impact.get(r['field'])) not in r['levels']:
            continue
        if r.get('climate') == 'required' and not has_climate:
            continue
        return CLIMATE if r.get('climate') == 'moves' and has_climate else r['category']
    return None


def _groups(rows, tc):
    """{('type', t) or ('purpose', category): [impact without the on-top points]}"""
    by = {}
    for t, impact, _, top, pc in rows.values():
        if t in tc:
            by.setdefault(('type', t), []).append(impact - top)
        elif pc:
            by.setdefault(('purpose', pc), []).append(impact - top)
    return by


def fit_from(rows: dict, k: float = K) -> dict:
    """The balance from {key: (type, impact, overall, on_top, purpose category)} scored without it."""
    import numpy as np
    tc = type_categories()
    by = _groups(rows, tc)
    target = round(float(np.median([v for vs in by.values() for v in vs])), 2)

    def points(vs, climate):
        p = round(len(vs) / (len(vs) + k) * (target - round(float(np.median(vs)), 2)), 2)
        return max(0.0, p) if climate else p   # the owner, 2026-10-23: the balance never pulls climate down
    types, purpose = {}, {}
    for (kind, name), vs in sorted(by.items()):
        med = round(float(np.median(vs)), 2)
        if kind == 'type':
            types[name] = {'points': points(vs, CLIMATE in tc[name]), 'n': len(vs), 'median': med, 'categories': tc[name]}
        else:
            purpose[name] = {'points': points(vs, name == CLIMATE), 'n': len(vs), 'median': med}
    cats = {}
    for (kind, name), vs in by.items():
        pts = types[name]['points'] if kind == 'type' else purpose[name]['points']
        for c in (tc[name] if kind == 'type' else [name]):
            cats.setdefault(c, []).extend(v + pts for v in vs)
    from pipeline_version import VERSION
    return {'about': 'The category balance (python/category_balance.py; ScoreLayer.CategoryBalance): Impact points per organisation '
                     'type of the impact categories, and per category for the impact businesses its purpose rules let in, the same '
                     'for every employer of it; never below 0 in Climate.', 'pipelineVersion': VERSION,
            'target': target, 'k': k, 'n': sum(len(v) for v in by.values()),
            'onTop': {'fields': list(ON_TOP_FIELDS), 'sources': list(ON_TOP_SOURCES)}, 'neverLower': [CLIMATE],
            'types': types, 'purposeRules': PURPOSE_RULES, 'purposeCategories': purpose,
            'expected': {c: {'n': len(v), 'median': round(float(np.median(v)), 2)} for c, v in sorted(cats.items())}}


def within(category: str, median: float, target: float) -> bool:
    """A category's median Impact after the balance: within TOLERANCE of the target; Climate may sit above it (never lowered)."""
    off = median - target
    return off >= -TOLERANCE and (off <= TOLERANCE or category == CLIMATE)


def check_from(rows: dict, balance: dict) -> dict:
    import numpy as np
    tc = type_categories()
    by = _groups(rows, tc)
    cats = {}
    for (kind, name), vs in by.items():
        for c in (tc[name] if kind == 'type' else [name]):
            cats.setdefault(c, []).extend(vs)
    return {'target': balance['target'],
            'categories': {c: {'n': len(v), 'median': round(float(np.median(v)), 2), 'off': round(float(np.median(v)) - balance['target'], 2)} for c, v in sorted(cats.items())},
            'types': {f'{kind}:{name}': {'n': len(v), 'median': round(float(np.median(v)), 2)} for (kind, name), v in sorted(by.items())}}


def main(argv=None):
    sys.path.insert(0, str(HERE))
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['fit']:
        import fit_guard
        fit_guard.require_aligned(argv, 'category_balance fit')   # the owner, 2026-10-24: no fit on a mixed pool
        balance = fit_from(_stage())
        FILE.write_text(json.dumps(balance, indent=1, ensure_ascii=False) + '\n')
        for t, v in sorted([*balance['types'].items(), *(('purpose: ' + c, v) for c, v in balance['purposeCategories'].items())], key=lambda x: x[1]['points']):
            print(f"{t:44s} n {v['n']:5d}  median {v['median']:6.2f}  points {v['points']:+6.2f}")
        print('target', balance['target'], '->', FILE)
    elif argv[:1] == ['check']:
        balance = json.loads(FILE.read_text())
        out = check_from(balanced_rows(_stage(), balance), balance)
        for c, v in out['categories'].items():
            print(f"{c:40s} n {v['n']:5d}  median {v['median']:6.2f}  ({v['off']:+.2f} from {out['target']})")
        bad = {c: v for c, v in out['categories'].items() if v['n'] >= 100 and not within(c, v['median'], out['target'])}
        print('all within', TOLERANCE, 'of the target' if not bad else f'OUTSIDE: {bad}')
        return 1 if bad else 0
    else:
        print(__doc__)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
