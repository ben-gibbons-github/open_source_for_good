"""Type facts (pipeline 9.42.0; the owner's goal of 2026-10-13: 0.85 agreement inside every sub type, evidence based).

Questions of fact asked of some organisation types only, found from what blind readers tell apart inside a type and kept
only when they raised the within-type Impact agreement on the half of the graded employers no fit saw
(experiments/tools/type_questions.py; files under experiments/track_batch/type_questions/):

- public agencies: `mandate_focus`, `direct_service_to_individuals`, `jurisdiction_scale` (hidden half 0.32 to 0.55);
- human-services nonprofits: `change_delivered_per_person`, `change_beyond_individual_cases` (0.43 to 0.52);
- businesses of every kind (GROUPS['commercial']): `what_the_product_is_used_for`, `main_customer_and_end_use`
  (inside their types 0.545 to 0.579; with the halves swapped 0.649 to 0.675).

Each level is a fact an evidence item can show, never a view of how good the employer is. Points are Impact points fitted
on the shown half, shrunk, and centred on the type (the mean employer of a type moves by nothing: the questions sort
employers inside a type, they do not lift or lower the type); a question's last level ("not shown") earns and costs
nothing. The registry is type_facts.json (`build` writes it from the fits); `apply` writes its rows and labels into the
hand layer and the workers' layer, replacing its own earlier ones.

    python3 python/type_facts.py build      # type_facts.json and the backfill of stored answers, from the experiments' fits
    python3 python/type_facts.py apply      # rows and labels into layer.json (the one layer since 9.101.0)
    python3 python/type_facts.py            # print the questions
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTRY = HERE / 'type_facts.json'
LAYERS = [HERE.parent / 'server' / 'prompts' / 'company_ai_v8' / name for name in ('layer.json',)]   # 9.101.0: the one layer
SOURCE = 'type_facts 9.42.0'
HAND_ANSWERS = HERE / 'experiments' / 'hand_answers'
# 9.47.0 (the owner, 2026-10-14: facts and evidence only, never summary scoring): stored answers' type facts are the ones Haiku
# workers answered from each employer's evidence items (type_facts_backfill_2026_10_14_evidence.jsonl, with the item behind
# each level; experiments/track_batch/pool_loop/loop8). `build`'s reading from the cited summaries is kept only as the
# experiment's record, outside hand_answers/, and is applied nowhere.
BACKFILL = HERE / 'experiments' / 'track_batch' / 'type_questions' / 'type_facts_summary_reading_2026_10_13.jsonl'
ROUNDS = HERE / 'experiments' / 'track_batch' / 'type_questions'
# (the round's directory, the questions kept from it)
KEPT = {'government_or_public_agency': ('mandate_focus', 'direct_service_to_individuals', 'jurisdiction_scale'),
        'human_services_nonprofit': ('change_delivered_per_person', 'change_beyond_individual_cases'),
        'commercial': ('what_the_product_is_used_for', 'main_customer_and_end_use')}


LOOP_QUESTIONS = HERE / 'loop_questions.json'   # 9.49.0: questions kept from the pool loop (experiments/track_batch/pool_loop)


def registry():
    out = json.loads(REGISTRY.read_text()) if REGISTRY.exists() else {'questions': []}
    if LOOP_QUESTIONS.exists():
        out = {**out, 'questions': out['questions'] + json.loads(LOOP_QUESTIONS.read_text())['questions']}
    return out


def questions(org_type=None):
    """The questions, or those asked of one organisation type."""
    return [q for q in registry()['questions'] if org_type is None or org_type in q['types']]


def asked_of():
    """{organisation type: (fields asked of it)}"""
    out = {}
    for q in questions():
        for t in q['types']:
            if t != 'other':   # 'other' is not known to be a business: its stored answers keep theirs, new ones are not asked
                out.setdefault(t, []).append(q['key'])
    return {t: tuple(keys) for t, keys in out.items()}


def x_levels():
    return {q['key']: tuple(lv['name'] for lv in q['levels']) for q in questions()}


def x_defaults():
    return {q['key']: q['levels'][-1]['name'] for q in questions()}


def layer_rows():
    return [{'question': q['key'], 'part': 'impact', 'field': q['key'], 'missing': 'none', 'levels': [lv['name']], 'points': lv['points'], 'source': SOURCE}
            for q in questions() for lv in q['levels'] if lv['points']]


def labels():
    def shown(name, last):
        return 'Baseline' if last else name.replace('_', ' ').capitalize()
    return {q['key']: {'label': q['key'].replace('_', ' ').capitalize(), 'ask': q['ask'], 'askedOf': q['asked_of'],
                       'names': {lv['name']: lv.get('shown') or shown(lv['name'], lv is q['levels'][-1]) for lv in q['levels']},
                       'details': {lv['name']: lv['takes'] for lv in q['levels']}} for q in questions()}


def apply():
    for path in LAYERS:
        layer = json.loads(path.read_text())
        rows = layer['scores']['impact']['rows']
        layer['scores']['impact']['rows'] = [r for r in rows if not str(r.get('source', '')).startswith('type_facts')] + layer_rows()
        layer['labels']['questions'].update(labels())
        path.write_text(json.dumps(layer, ensure_ascii=False, indent=1))
        print(f'{path.name}: {len(layer_rows())} rows of {len(questions())} questions')
        import pipeline_version   # a live layer changed: a new weights version (2026-10-24)
        if path.resolve() == (pipeline_version.config_dir() / 'layer.json').resolve():
            pipeline_version.bump_weights_if_changed('type_facts apply')


def build():
    """type_facts.json from the rounds' questions and fits, and the backfill of the answers read for stored hand answers."""
    sys.path.insert(0, str(HERE / 'experiments' / 'tools'))
    import numpy as np
    import pandas as pd
    import type_questions as tq
    out, fill = [], {}
    for round_, keys in KEPT.items():
        Q = {q['key']: q for q in json.loads((ROUNDS / round_ / 'questions.json').read_text())}
        A = tq.answers(round_)
        D = tq.employers(round_)
        D = D[D.index.isin(A)].copy()
        for key in keys:
            names = [lv['name'] for lv in Q[key]['levels']]
            D[key] = [A[k].get(key) if A[k].get(key) in names else names[-1] for k in D.index]
        # The kept questions of a round fitted together on the shown half (ridge), one indicator a level, the last level left out.
        X = pd.get_dummies(D[list(keys)]).astype(float)
        X = X[[c for c in X.columns if not any(c == f'{k}_{Q[k]["levels"][-1]["name"]}' for k in keys) and X[c].sum() >= 8]]
        shown = (D.half == 'shown').values
        Am = np.c_[np.ones(len(X)), X.values]
        R = np.eye(Am.shape[1]) * 10.0
        R[0, 0] = 0
        w = dict(zip(X.columns, np.linalg.solve(Am[shown].T @ Am[shown] + R, Am[shown].T @ D.resid.values[shown])[1:]))
        new = D.s_impact + sum(D[k].map(lambda v, k=k: w.get(f'{k}_{v}', 0.0)) for k in keys)
        hidden = D[~shown]
        check = (round(tq.within(hidden, 's_impact'), 3), round(float(new[~shown].corr(hidden.impact, method='spearman')), 3))
        types = sorted(set(D.type))
        for key in keys:
            names = [lv['name'] for lv in Q[key]['levels']]
            raw = {n: float(w.get(f'{key}_{n}', 0.0)) for n in names}
            mean = float(D[key].map(raw).mean())
            levels = [{'name': lv['name'], 'takes': lv['takes'],
                       'points': 0.0 if lv['name'] == names[-1] else round(raw[lv['name']] - mean, 2),
                       'n': int((D[key] == lv['name']).sum())} for lv in Q[key]['levels']]
            out.append({'key': key, 'ask': Q[key]['ask'], 'types': types,
                        'asked_of': 'businesses' if round_ == 'commercial' else round_.replace('_', ' '),
                        'levels': levels, 'hidden_half_within_type': {'round': round_, 'before': check[0], 'with_the_round': check[1]}})
            for k in D.index:
                fill.setdefault(k, {})[key] = D.loc[k, key]
        print(f'{round_}: {len(D)} employers, hidden half within-type Impact {check[0]} -> {check[1]}')
    REGISTRY.write_text(json.dumps({'about': __doc__.split('\n\n')[1], 'questions': out}, ensure_ascii=False, indent=1))
    BACKFILL.write_text(''.join(json.dumps({'key': k, 'answers': v}, ensure_ascii=False) + '\n' for k, v in sorted(fill.items())))
    print(f'{len(out)} questions -> {REGISTRY.name}; {len(fill)} stored answers -> {BACKFILL.name}')


def overlay():
    """hand_answers/summary_backfill.json: every summary backfill (hand_answers/*_backfill_*.jsonl but product kinds', applied
    when read) for the stored hand answer it was read for, in x_backfill.json's shape; tools/vibe_server.py backfill merges it
    into server/data/hand_answers.json. A field the stored answer holds is left alone."""
    sys.path.insert(0, str(HERE / 'experiments' / 'tools'))
    sys.path.insert(0, str(HERE / 'experiments'))
    import vibe_frame as vf
    cards = vf.stored()
    out = {'_': {'about': 'Questions defined after an employer was answered, read by blind readers from the stored hand answer\'s own cited '
                          'Impact and record summaries (no item number: the summary sentence cites its items). Written by python/type_facts.py overlay.'}}
    for file in sorted(HAND_ANSWERS.glob('*_backfill_*.jsonl')):
        if file.name.startswith('product_kinds'):
            continue
        for line in file.read_text().split('\n'):
            if not line.strip().startswith('{'):
                continue
            row = json.loads(line)
            card = cards.get(row['key'])
            if not card or not card.get('savedAtMs'):
                continue
            # 9.101.0 (one scoring per category): a model answer takes the backfill read for it (`savedAtMs`), a hand answer the rest.
            if row.get('savedAtMs'):
                if int(row['savedAtMs']) != int(card['savedAtMs']):
                    continue
            elif (card['answers'].get('audit') or {}).get('answered_by') != 'hand':
                continue
            fields = row.get('answers') or {'depth_of_need': row['level']}
            new = {f: v for f, v in fields.items() if f not in (card['answers'].get('impact') or {})}
            if new:
                entry = out.setdefault(row['key'], {'savedAtMs': card['savedAtMs'], 'answers': {'impact': {}}, 'why': {}})
                entry['answers']['impact'].update(new)
                how = ('answered from this employer\'s evidence items by a scoring worker' if 'evidence' in file.name
                       else 'read from this answer\'s cited summaries by a blind reader')
                entry['why'].update({f'impact.{f}': f'{how} ({file.name})' for f in new})
    path = HAND_ANSWERS / 'summary_backfill.json'
    path.write_text(json.dumps(out, ensure_ascii=False, sort_keys=True, indent=0))
    print(f'{len(out) - 1} stored hand answers -> {path.name}')


if __name__ == '__main__':
    if 'build' in sys.argv:
        build()
    elif 'overlay' in sys.argv:
        overlay()
    elif 'apply' in sys.argv:
        apply()
    else:
        for q in questions():
            print(f"{q['key']} [{q['asked_of']}]: {q['ask']}")
            for lv in q['levels']:
                print(f"   {lv['name']} [{lv['points']:+.2f}, n={lv['n']}]: {lv['takes']}")
