"""Why the QoL review-site ratings still missing from summaries are not written (owner popup 2026-11-16: "show me the types of evidence that are getting blocked"). Read-only breakdown.
    bash python/lean/dbc.sh py lean/rating_blockers.py"""
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L
import qol_ratings as QR
import qol_reviews as Q
import qol_findings as QF

G = L.visible_grades()
s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
why, site, ex = Counter(), Counter(), {}
for key, qol in s.execute('SELECT employer_key, employee_qol_summary FROM scraped_employer_cache'):
    if key not in G:
        continue
    r = Q.readings(key)
    if not r:
        continue
    for lab, rating, n in QR.missing_for(qol, r):
        low = (qol or '').lower()
        if len(qol or '') + 160 > QF.QOL_CAP:
            w = 'QoL summary already at its length cap'
        elif lab in low:
            w = 'the site is named but with a different number (older/other rating)'
        elif n is not None and int(n) < 5:
            w = 'fewer than 5 reviews behind the rating'
        elif rating <= 1.5 or rating >= 4.9:
            w = 'extreme rating (1.0-1.5 or 4.9-5.0), usually a tiny pool'
        else:
            w = 'ordinary rating the writers did not file (other reason)'
        why[w] += 1
        site[lab] += 1
        ex.setdefault(w, []).append(f'{key}: {lab} {rating}/5 from {n} reviews')
for w, c in why.most_common():
    print(c, w)
    for e in ex[w][:3]:
        print('    ', e)
print('by site', dict(site.most_common(8)))
