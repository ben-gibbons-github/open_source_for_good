"""Definitive claims about an employer's conduct or character (the owner, 2026-11-10: "definitive statements like 'this employer does favoritism'").
A sentence matching a rule of python/lean/definitive_rules.json with NO attribution word fails `npm run green` ("no definitive claims about conduct").

    python3 python/lean/definitive_rules.py audit [--json]
    python3 python/lean/definitive_rules.py test "a sentence"
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
SPEC = json.loads((HERE / 'definitive_rules.json').read_text())
ATT = re.compile(SPEC['attribution'], re.I)
RULES = {n: re.compile(p, re.I) for n, p in SPEC['rules'].items()}
MARK = re.compile(r'\[\d+(?:\s*,\s*\d+)*\]')


def definitive_hits(sentence):
    """Rule names a sentence breaks: it matches a rule and names no source/attribution for the claim."""
    body = MARK.sub('', sentence or '')
    if ATT.search(body):
        return []
    return [n for n, rx in RULES.items() if rx.search(body)]


def audit():
    import lean_db as L
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    per, ex, emp, bad = {}, {}, set(), 0
    for key, a, i, q in s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if key not in G:
            continue
        for t in (a, i, q):
            for x in L.split_sentences(t or ''):
                h = definitive_hits(x)
                if h:
                    bad += 1
                    emp.add(key)
                    for n in h:
                        per[n] = per.get(n, 0) + 1
                        ex.setdefault(n, []).append((key, x[:150]))
    return bad, len(emp), per, ex


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['test']:
        print(definitive_hits(a[1]))
    elif a[:1] == ['audit']:
        bad, emp, per, ex = audit()
        if '--json' in a:
            print(json.dumps({'sentences': bad, 'employers': emp, 'byRule': per, 'examples': {n: [{'key': k, 'sentence': x} for k, x in v[:3]] for n, v in ex.items()}}))
        else:
            print(f'{bad} sentences in {emp} employers: {per}')
            for n, v in ex.items():
                for k, x in v[:4]:
                    print(f'  [{n}] {k}: {x}')
    else:
        print(__doc__)
