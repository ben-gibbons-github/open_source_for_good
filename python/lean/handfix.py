"""Appends cited sentences to named summaries by hand (a writer's job done by the main session for the few employers the pools cannot reach), through the writers' own validation.

    bash python/lean/dbc.sh py lean/handfix.py apply FILE.json
FILE.json: [{"key": "...", "field": "org|qol|impact", "sentence": "... [8].", "support": "20+ characters copied exactly from the cited source"}, ...]
A sentence is checked with cleanup.fix_problems (a stored, live source cited, no quotes, rule book, citation placement, ...) and review_dates; it is appended to the end of the field in the served cache and, when the
employer has a lean answer, there too. Nothing is written for an employer with a rejected sentence.
"""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
COLS = {'org': ('ai_summary', 'org_summary'), 'qol': ('employee_qol_summary', 'qol_summary'), 'impact': ('ai_impact_summary', 'impact_summary')}


def apply(path):
    import lean_db as L
    import cleanup as C
    import factcheck as F
    import evidence as EV
    import review_dates as RD
    fixes = json.loads(Path(path).read_text())
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    db = L.connect()
    by_key = {}
    for fx in fixes:
        by_key.setdefault(fx['key'], []).append(fx)
    dead = C.dead_urls(sdb)
    for key, lst in by_key.items():
        src, _ = F.live_sources_of(sdb, key)
        if not src:
            src = EV.items(key)
        byn = {int(a['n']): a for a in src}
        for _a in EV.items(key):      # 2026-12-01: valid evidence items the original answer did not hold (the extra review-site searches) can be cited too, as the add-facts writers do
            byn.setdefault(int(_a.get('n') or 0), _a)
        dead_nums = {n for n, a in byn.items() if a.get('url') in dead} | C.bad_item_nums(key)
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
        cur = {f: (sdb.execute(f'SELECT {COLS[f][0]} FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [''])[0] or '' for f in COLS}
        bad, new = [], dict(cur)
        for fx in lst:
            s = re.sub(r'\s+', ' ', fx['sentence']).strip()
            if fx.get('remove'):      # delete this exact sentence from the field (a placeholder beside real sentences)
                parts = L.split_sentences(new[fx['field']])
                if s in parts:
                    parts.remove(s)
                    new[fx['field']] = ' '.join(parts)
                else:
                    bad.append(f'{s[:60]}: not a sentence of the field')
                continue
            p = C.fix_problems(s, fx.get('support'), byn, dead_nums, name, lawsuit=fx.get('lawsuit'))
            if RD.review_sentence(s) and RD.flag_sentence(s, byn):
                p.append('a review figure must state the year and month of its finding: ' + ', '.join(RD.flag_sentence(s, byn)))
            if p:
                bad.append(f'{s[:60]}: ' + '; '.join(p))
            else:
                if fx.get('first'):      # 2026-11-30: "first": true puts the sentence at the START of the field (an impact opening: what the employer does)
                    new[fx['field']] = (s + ' ' + new[fx['field']]).strip()
                else:
                    new[fx['field']] = (new[fx['field']] + ' ' + s).strip()
        if bad:
            print(f'{key}: REJECTED ' + ' | '.join(bad))
            continue
        import vet as _VET      # admission vetting (the owner, 2026-11-16)
        _u = {f: new[f] for f in COLS if new[f] != cur[f]}
        _vp = _VET.admit(key, _u, 'handfix', sdb)
        if _vp:
            print(f'{key}: VETTED, rejected: ' + ' | '.join(_vp[:4]))
            continue
        new.update(_u)
        for f in COLS:
            if new[f] != cur[f]:
                sdb.execute(f'UPDATE scraped_employer_cache SET {COLS[f][0]} = ?, updated_at_ms = ? WHERE employer_key = ?', (new[f], int(time.time() * 1000), key))
                db.execute(f'UPDATE answers SET {COLS[f][1]} = ? WHERE key = ?', (new[f], key))
        sdb.commit()
        db.commit()
        print(f'{key}: appended {len(lst)} sentence(s)')


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['apply']:
        apply(a[1])
    else:
        print(__doc__)
