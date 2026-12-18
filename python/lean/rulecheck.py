"""Evaluate a candidate rule against the double Haiku sweep (the owner, 2026-11-26: "your goal is complete when you've written tests that catch every one of the issues you flagged for every flagged employer,
but don't catch non-relevant employers"). The sweep (errsweep_found) gives, per rule family, the employers a reader flagged (A) and the employers BOTH readers flagged (B). A rule is scored on the employers both
passes read: recall = share of B it catches; wide recall = share of A; extra = employers it catches that NO reader flagged (those would be the non-relevant ones).

    bash python/lean/dbc.sh py lean/rulecheck.py dup [--n 4000]
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L  # noqa: E402

FAMILY = {
    'dup': r'repeat|repetit|duplic|redundan|restat|overlap',
    'personal': r'personal|person_name|private|sensitive_personal',
    'entity': r'wrong_entity|entity|namesake|parent|subsidiar|misidentif',
    'stale': r'stale|outdated|obsolete',
    'implausible': r'implausible|suspicious|unrealistic',
    'contradiction': r'contradict|conflict|inconsisten',
}


def flagged(family, db):
    """({key: {field,...}} flagged by one reader at least, same for both readers)."""
    rx = re.compile(FAMILY[family])
    per = {}
    for key, p, kind, field in db.execute('SELECT key, pass, kind, field FROM errsweep_found'):
        if rx.search(kind):
            per.setdefault(key, {}).setdefault(p, set()).add(field)
    a = {k: set().union(*v.values()) for k, v in per.items()}
    b = {k: v[1] & v[2] for k, v in per.items() if 1 in v and 2 in v and (v[1] & v[2])}
    return a, b


def read_both(db):
    s = {}
    for k, p in db.execute('SELECT key, pass FROM errsweep_done'):
        s.setdefault(k, set()).add(p)
    return {k for k, v in s.items() if len(v) == 2}


def texts_of(keys):
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    out = {}
    for i in range(0, len(keys), 500):
        ch = keys[i:i + 500]
        for k, o, im, q in sdb.execute(f'SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key IN ({",".join("?" * len(ch))})', ch):
            out[k] = {'org': o or '', 'impact': im or '', 'qol': q or ''}
    sdb.close()
    return out


def score(name, hit, family, db, keys=None, show=0):
    """hit(key, texts) -> truthy when the rule catches the employer. Prints recall on B and A and the extra (unflagged) catches."""
    A, B = flagged(family, db)
    both = read_both(db)
    keys = sorted(both)
    T = texts_of(keys)
    caught, extra = set(), []
    for k in keys:
        if hit(k, T.get(k) or {}):
            caught.add(k)
            if k not in A:
                extra.append(k)
    Bk, Ak = {k for k in B if k in both}, {k for k in A if k in both}
    rec_b = len(caught & Bk) / max(1, len(Bk))
    rec_a = len(caught & Ak) / max(1, len(Ak))
    print(f'{name}: caught {len(caught)} of {len(keys)} employers | recall on both-reader flags {rec_b:.0%} ({len(caught & Bk)}/{len(Bk)}) | on any-reader flags {rec_a:.0%} ({len(caught & Ak)}/{len(Ak)}) | caught but flagged by NO reader {len(extra)} ({len(extra) / max(1, len(caught)):.0%} of catches)')
    return caught, extra, A, B, T


def dup_hit_factory(fn):
    def hit(key, t):
        for f in ('org', 'impact', 'qol'):
            parts = [x for x in L.split_sentences(t.get(f, ''))]
            for i, s in enumerate(parts):
                for o in parts[:i]:
                    if fn(s, o):
                        return True
        return False
    return hit


if __name__ == '__main__':
    a = sys.argv[1:]
    db = L.connect()
    if a[:1] == ['dup']:
        import vet
        score('dup: widened rule', dup_hit_factory(vet.near_duplicate), 'dup', db)
    elif a[:1] == ['personal']:
        import flagrules as FR
        def hit(key, t):
            return any(FR.personal_hits(x) for f in ('org', 'impact', 'qol') for x in L.split_sentences(t.get(f, '')))
        score('personal: regex', hit, 'personal', db)
    elif a[:1] == ['stale']:
        import flagrules as FR
        def hit(key, t):
            return any(FR.stale_present(x) for f in ('org', 'impact', 'qol') for x in L.split_sentences(t.get(f, '')))
        score('stale: year<=cutoff in present tense', hit, 'stale', db)
    elif a[:1] == ['implausible']:
        import flagrules as FR
        def hit(key, t):
            return bool(FR.implied_workforce_conflicts([x for f in ('org', 'impact', 'qol') for x in L.split_sentences(t.get(f, ''))]))
        score('implausible: implied workforce vs stated headcount', hit, 'implausible', db)
    elif a[:1] == ['conflict']:
        import flagrules as FR
        def hit(key, t):
            return any(FR.same_source_conflicts(L.split_sentences(t.get(f, ''))) for f in ('org', 'impact', 'qol'))
        score('conflict: same-source differing figures', hit, 'contradiction', db)
    elif a[:1] == ['stalecount']:
        import datetime
        import random
        import flagrules as FR
        T = texts_of(sorted(read_both(db)))
        A, B = flagged('stale', db)
        for cut_years in (1, 2, 3, 4):
            today = datetime.date(datetime.date.today().year - (cut_years - 2), 6, 1)      # shifts the cutoff: cut_years=2 is today's rule (years <= this year - 2)
            n_s = n_e = 0
            for k, t in T.items():
                c = sum(1 for f in ('org', 'impact', 'qol') for x in L.split_sentences(t.get(f, '')) if FR.stale_present(x, today))
                n_s += c
                n_e += 1 if c else 0
            print(f'cutoff years <= {FR.stale_cutoff(today)}: {n_s} sentences in {n_e} of {len(T)} employers')
        random.seed(3)
        ex = []
        for k, t in T.items():
            if k in A:
                continue
            for f in ('org', 'impact', 'qol'):
                for x in L.split_sentences(t.get(f, '')):
                    if FR.stale_present(x):
                        ex.append(x[:230])
        for x in random.sample(ex, min(14, len(ex))):
            print('  -', x)
    elif a[:1] == ['personalshow']:
        import random
        import flagrules as FR
        T = texts_of(sorted(read_both(db)))
        A, B = flagged('personal', db)
        ex = []
        for k, t in T.items():
            if k in A:
                continue
            for f in ('org', 'impact', 'qol'):
                for x in L.split_sentences(t.get(f, '')):
                    h = FR.personal_hits(x)
                    if h:
                        ex.append(f'{h} {x[:200]}')
        random.seed(5)
        for x in random.sample(ex, min(16, len(ex))):
            print('  -', x)
    else:
        print(__doc__)
