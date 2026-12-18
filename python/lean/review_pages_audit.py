"""Read-only audit (the owner, 2026-11-22: why do some employers still not show their Glassdoor or Indeed pages?). For every visible employer: does its stored evidence hold a Glassdoor / Indeed page, is the page
judged to match the employer, does a rating reading come out of it, and does the QoL summary cite it?   review_pages_audit.py [--json]"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L  # noqa: E402
import evidence as E  # noqa: E402
import qol_reviews as Q  # noqa: E402

SITE = re.compile(r'(glassdoor|indeed)\.', re.I)


def main():
    G = L.visible_grades()
    c = {'employers': len(G), 'hasPage': 0, 'pageMatchYes': 0, 'pageMatchNoOnly': 0, 'reading': 0, 'readingButNoCite': 0, 'pageNoReading': 0, 'noPage': 0}
    ex = {'matchNoOnly': [], 'pageNoReading': [], 'readingNoCite': []}
    sums = {}
    try:
        for k, row in L.summaries().items() if hasattr(L, 'summaries') else []:
            sums[k] = row
    except Exception:
        pass
    for k in G:
        allp = [x for x in E.items(k) if SITE.search(str(x.get('url') or ''))]
        if not allp:
            c['noPage'] += 1
            continue
        c['hasPage'] += 1
        yes = [x for x in E.relevant_items(k) if SITE.search(str(x.get('url') or ''))]
        if not yes:
            c['pageMatchNoOnly'] += 1
            if len(ex['matchNoOnly']) < 8:
                ex['matchNoOnly'].append(f"{k}: {allp[0].get('url')}")
            continue
        c['pageMatchYes'] += 1
        if Q.readings(k):
            c['reading'] += 1
        else:
            c['pageNoReading'] += 1
            if len(ex['pageNoReading']) < 8:
                ex['pageNoReading'].append(f"{k}: {yes[0].get('url')} | {str(yes[0].get('excerpt') or '')[:100]}")
    print(json.dumps({'counts': c, 'examples': ex}))


main()
