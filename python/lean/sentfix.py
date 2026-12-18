"""Drops or edits ONE named sentence of a summary (the owner, 2026-11-23: "scan & fix everything yourself"): the manual audit's fixes, through the daemon and the same vetting as every other edit.

    bash python/lean/dbc.sh py lean/sentfix.py apply FILE.json
FILE.json: [{"key": "...", "field": "org|impact|qol", "find": "a substring of exactly one sentence", "drop": true | "sub": ["old words", "new words"] | "new": "a whole replacement sentence", "why": "..."}]
A pure removal (a drop, or a substitution whose words are all in the old sentence) is tool 'auditfix' (mechanical: may only remove words; word floors do not stop it, vet.py MECHANICAL); an edit that adds words is
tool 'handfix' (full vetting). Nothing is written when the vetting rejects the employer's edit; the reasons are printed.
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))


def _words(t):
    return re.findall(r"[a-z0-9']+", re.sub(r'\[\d+\]', ' ', (t or '').lower()))


def apply(path):
    import lean_db as L
    import vet
    import style_rules as SR
    fixes = json.loads(Path(path).read_text())
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    d = sqlite3.connect(str(L.DB), timeout=120)
    by_key = {}
    for fx in fixes:
        by_key.setdefault(fx['key'], []).append(fx)
    out = {'written': 0, 'rejected': 0, 'not_found': 0, 'ambiguous': 0, 'details': []}
    for key, lst in by_key.items():
        old = SR._texts(sdb, key)
        if not old:
            out['not_found'] += len(lst)
            out['details'].append(f'{key}: no summaries')
            continue
        new = dict(old)
        pure = True
        for fx in lst:
            field = fx['field']
            sents = L.split_sentences(new[field])
            idx = [i for i, s in enumerate(sents) if fx['find'] in s]
            if len(idx) == 0:
                out['not_found'] += 1
                out['details'].append(f'{key}/{field}: not found: {fx["find"][:50]}')
                continue
            if len(idx) > 1:
                out['ambiguous'] += 1
                out['details'].append(f'{key}/{field}: {len(idx)} sentences hold: {fx["find"][:50]}')
                continue
            i = idx[0]
            if fx.get('drop'):
                del sents[i]
            elif fx.get('new'):      # a whole new sentence in its place (adds words: full vetting, tool handfix)
                sents[i] = fx['new']
                pure = False
            else:
                o, n = fx['sub']
                if o not in sents[i]:
                    out['not_found'] += 1
                    out['details'].append(f'{key}/{field}: substitution text not in the sentence: {o[:50]}')
                    continue
                edited = sents[i].replace(o, n, 1)
                if not set(_words(edited)) <= set(_words(sents[i])):
                    pure = False
                sents[i] = re.sub(r'\s+([.,;])', r'\1', re.sub(r' {2,}', ' ', edited))
            new[field] = ' '.join(sents)
        changed = {f: t for f, t in new.items() if t != old[f]}
        if not changed:
            continue
        tool = 'auditfix' if pure else 'handfix'
        problems = vet.admit(key, changed, tool, sdb)
        if problems:
            out['rejected'] += 1
            out['details'].append(f'{key}: REJECTED ({tool}): ' + '; '.join(str(p)[:160] for p in problems[:3]))
            continue
        for f, t in changed.items():
            SR._write(sdb, d, key, f, t)
        out['written'] += len(changed)
        out['details'].append(f'{key}: written ({tool}): ' + ', '.join(f'{f} {len(old[f])}->{len(t)} chars' for f, t in changed.items()))
    print(json.dumps(out, indent=1))


if __name__ == '__main__':
    if len(sys.argv) >= 3 and sys.argv[1] == 'apply':
        apply(sys.argv[2])
    else:
        print(__doc__)
