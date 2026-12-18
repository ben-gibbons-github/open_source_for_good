"""Removes the 'Not enough evidence was available during N searches.' placeholder from a summary that also holds real sentences (it stands ALONE for a summary that could not be written).

    bash python/lean/dbc.sh py lean/placeholders.py clean
"""
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
PH = re.compile(r'(?:(?<=\s)|^)Not enough evidence was available during \d+ searches\.\s*')
COLS = {'ai_summary': 'org_summary', 'employee_qol_summary': 'qol_summary', 'ai_impact_summary': 'impact_summary'}


def clean():
    import lean_db as L
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    db = L.connect()
    n = 0
    rows = list(sdb.execute('SELECT employer_key, ai_summary, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache'))
    for key, *vals in rows:
        for col, val in zip(COLS, vals):
            if val and PH.search(val) and PH.sub('', val).strip():      # only when real sentences remain
                new = PH.sub('', val).strip()
                import vet as _VET
                if _VET.handled(key, {col: new}, 'placeholders', sdb):      # staged for a rescore (the owner, 2026-11-16)
                    continue
                sdb.execute(f'UPDATE scraped_employer_cache SET {col} = ?, updated_at_ms = ? WHERE employer_key = ?', (new, int(time.time() * 1000), key))
                db.execute(f'UPDATE answers SET {COLS[col]} = ? WHERE key = ?', (new, key))
                sdb.commit()      # commit per employer (2026-11-19): vet.handled for the next employer writes on its own connections; uncommitted updates here made the process wait on itself
                db.commit()
                n += 1
    sdb.commit()
    db.commit()
    print(f'removed the placeholder from {n} summaries that hold real sentences')


if __name__ == '__main__':
    if sys.argv[1:2] == ['clean']:
        clean()
    else:
        print(__doc__)
