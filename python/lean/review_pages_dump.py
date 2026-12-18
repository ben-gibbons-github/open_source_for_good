"""Read-only: prints the review-page text around the rating words for employers whose matching Glassdoor/Indeed page yields no reading (to teach qol_reviews.py more phrasings). review_pages_dump.py [N]"""
import re
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L, evidence as E, qol_reviews as Q  # noqa: E401
N = int(sys.argv[1]) if len(sys.argv) > 1 else 25
SITE = re.compile(r'(glassdoor|indeed)\.', re.I)
KW = re.compile(r'(Sterne|étoiles|estrellas|stelle|sterren|estrelas|von 5|sur 5|de 5|su 5|van 5|out of 5|/5|Bewertung|avis|reseñas|recensioni|beoordelingen|reviews)', re.I)
shown = 0
for k in sorted(L.visible_grades()):
    ys = [x for x in E.relevant_items(k) if SITE.search(str(x.get('url') or ''))]
    if not ys or Q.readings(k):
        continue
    for x in ys[:1]:
        t = ' '.join(str(x.get(f) or '') for f in ('title', 'excerpt', 'passage'))
        m = KW.search(t)
        if m:
            print(f"{x.get('url')[:90]} | {t[max(0, m.start() - 80):m.start() + 200]!r}")
            shown += 1
    if shown >= N:
        break
