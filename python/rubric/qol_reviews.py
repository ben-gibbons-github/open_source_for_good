"""Review-site ratings read from an employer's stored search evidence (the owner, 2026-11-12: "the rubric should favor reflecting scores that it finds from review sites. So if the
employer gets a 4.0/5 with 50 reviewers on indeed, then the QoL should be close to 80% on our site").

    python3 python/rubric/qol_reviews.py KEY        # the ratings found and the QoL anchor
    python3 python/rubric/qol_reviews.py audit      # every visible employer's final QoL against its anchor (what the green check reads)

A rating counts when a review site's snippet gives the overall rating out of 5 AND a review count (MIN_REVIEWS 5 since rubric 1.6.0, as rubricGrading.md section 2). One reading per site (the one with the
most reviews); the sites are combined by an average weighted by review counts. The anchor is round(20 x rating), capped at ANCHOR_CAP; rubricGrading.md 1.5.0 section 4 grades QoL within
TOLERANCE of it unless a pattern anchor (a documented pattern of harassment, abuse, wage theft or unsafe conditions) replaces it from below. Only the overall rating counts, never a sub-rating.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import evidence as E  # noqa: E402

MIN_REVIEWS = 5      # rubric 1.6.0 (owner 2026-11-23: "we penalize low review count too heavily ... change the threshold from 20 to 5"); was 20
ANCHOR_CAP = 95
TOLERANCE = 8        # 200+ reviews; 12 for 50-199, 16 for 20-49 (a small pool, rubric 1.5.0 section 4)
PULL = re.compile(r'lawsuit|\bcase\b|settle|wage|harass|abus|assault|safety|citation|fatal|death|complain|toxic|turnover|burnout|layoff|horrible|negative reviews|poor reviews|reviewers (?:report|say|describe)|award|recogni[sz]|certif|great place|best place|top workplace|best employer|forbes|fortune|other rating|another rating|small pool|few reviews|pattern|regulator|scorecard|bbb|cited', re.I)
SITES = re.compile(r'(indeed|glassdoor|trustpilot|comparably|kununu|ambitionbox|jobstreet|seek\.|careerbliss|workplace|reviews?\.|jobplanet|blind\.com|ratemyemployer|fairygodboss)', re.I)
NUM = r'(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?\s?[KkMm]?|\d+)'
OUT5 = r'(\d(?:\.\d{1,2})?)\s*(?:/\s*5|out of 5)'
PATTERNS = [
    (re.compile(r'Overall rating\s+(\d(?:\.\d{1,2})?)\s+Based on\s+' + NUM + r'\s+reviews', re.I), 'rc'),
    (re.compile(OUT5 + r'[^\n]{0,200}?\*?\s*' + NUM + r'\s+(?:Reviews|ratings)\b', re.I), 'rc'),
    (re.compile(r'(?:rated|rating|score|stars?)\D{0,15}(\d(?:\.\d{1,2})?)\D{0,40}?(?:from|based on|across|of|\()\s*' + NUM + r'\s+(?:employee\s+|verified\s+)?(?:reviews|ratings)', re.I), 'rc'),
    (re.compile(NUM + r'\s+(?:employee\s+)?(?:reviews|ratings)\D{0,60}?' + OUT5, re.I), 'cr'),
    # Localised and comma-decimal pages (the owner, 2026-11-22: "why do some employers still not show their glassdoor or indeed pages"; 3,857 employers had a matching page and no reading): "3,2 von 5 Sternen ... 123 Bewertungen",
    # "2,5/5 étoiles ... 81 Avis", "3,0 out of 5 stars ... 76 Reviews". A reading fix only: the anchor rule and its tolerances are unchanged.
    (re.compile(NUM + r'\s+(?:Bewertungen|Arbeitnehmerbewertungen|Avis|reseñas|recensioni|beoordelingen|opiniones|avaliações|Reviews|Rezensionen)\b[^\n]{0,500}?(?<![\d.,])(\d[.,]\d{1,2})\s*(?:von 5|/\s*5|out of 5|de 5|su 5|van 5)', re.I), 'cr'),      # the count first, then the rating ("76 Reviews | Indeed.com ... 3,0 out of 5 stars")
    (re.compile(r'(\d[.,]\d{1,2}|\d)\s*(?:von 5 Sternen|/\s*5\s*(?:étoiles|stelle|estrellas|sterren|estrelas)|de 5 estrellas|su 5 stelle|van 5 sterren|out of 5 stars)[^\n]{0,400}?(?<![\d.,])' + NUM + r'\s+(?:Bewertungen|Arbeitnehmerbewertungen|Avis|reseñas|recensioni|beoordelingen|opiniones|avaliações|Reviews|Rezensionen)\b', re.I), 'rc'),
    # Glassdoor's own page format (the owner, 2026-11-20 popup, after the grading workers flagged "no rating" for employers whose pages show one; 1,532 employers): "X reviews 4.7 98% would recommend to a friend (16 total reviews)"
    # and "X Reviews (31): Pros & Cons ... X reviews 4.7 98% would recommend". A reading fix only: the anchor rule and its tolerances are unchanged.
    (re.compile(r'reviews?\s+(\d(?:\.\d{1,2})?)\s+\d{1,3}%\s+would recommend[^()]{0,80}\(\s*' + NUM + r'\s+(?:total\s+)?reviews\)', re.I), 'rc'),
    (re.compile(r'Reviews\s*\(\s*' + NUM + r'\s*\)[^\n]{0,400}?reviews\s+(\d(?:\.\d{1,2})?)\s+\d{1,3}%\s+would', re.I), 'cr'),
]


def count_of(s):
    s = s.replace(',', '').strip().lower()
    mult = 1
    if s.endswith('k'):
        mult, s = 1000, s[:-1]
    elif s.endswith('m'):
        mult, s = 1_000_000, s[:-1]
    try:
        return int(float(s.strip()) * mult)
    except ValueError:
        return 0


_STOP = {'inc', 'llc', 'ltd', 'the', 'and', 'for', 'corp', 'corporation', 'company', 'co', 'gmbh', 'ag', 'sa', 'bv', 'nv', 'srl', 'plc', 'group', 'services', 'service', 'of', 'de', 'la', 'le'}


def _tokens(text):
    return {t for t in re.split(r'[^a-z0-9]+', re.sub(r'%20|%2[0-9a-f]', ' ', str(text).lower())) if len(t) >= 3 and t not in _STOP}


_WRONG = {}


def _wrong_entity():
    """{employer key: [URL fragments]} of review pages that belong to a DIFFERENT company with a similar name (2026-11-15: graders found six, e.g. Texas RioGrande Legal Aid read as the rating of
    'texas rio grande public defender'). A tightened name match was tried and rejected: it dropped hundreds of true matches (Plan International, Presbyterian Children's Homes)."""
    if not _WRONG:
        try:
            _WRONG.update({k: [f.lower() for f in v] for k, v in json.loads((HERE / 'qol_wrong_entity.json').read_text()).items()})
        except Exception:
            _WRONG['_'] = []
    return _WRONG


def about_employer(url, key):
    """A review-site page counts for an employer only when the company named in its URL (indeed.com/cmp/<Company>/..., glassdoor.com/Reviews/<Company>-Reviews...) shares a distinctive word
    with the employer's name. The search for one employer returns other companies' pages (Indeed's own page at /cmp/Indeed was read as 4.2/5 for four unrelated employers, 2026-11-14).
    A URL that names no company is accepted as before."""
    u = str(url or '')
    if any(frag in u.lower() for frag in _wrong_entity().get(key, ())):
        return False      # a page a grader found to belong to a different company (qol_wrong_entity.json)
    m = re.search(r'indeed\.[a-z.]+/cmp/([^/?#]+)', u, re.I) or re.search(r'glassdoor\.[a-z.]+/(?:Reviews|Overview|Salary|Interview|Benefits)/(?:Working-at-)?([^/?#]+?)(?:-Reviews|-EI_|-Overview|-Salaries|-Interview|\.htm|$)', u, re.I)
    if not m:
        return True
    slug = _tokens(m.group(1))
    if not slug:
        return True
    return bool(slug & _tokens(key))


def readings(key):
    """[(host, rating, reviews)] one per site, from the VALID stored sources."""
    return [(h, r, n) for h, r, n, _s in readings_src(key)]


import threading as _threading
_ROWMEMO = _threading.local()      # (per thread: addfacts.live_kinds calls the audit row function from daemon threads) # speed only (optimize go green round 22): qol_ratings._qr_one asks for one employer's readings twice within one row (microseconds apart); while it holds the key here the second call is answered from the first. Never set outside a row's computation.


def readings_src(key):
    """[(host, rating, reviews, source n)] one per site (the source the reading came from: the rating judge, python/lean/item_judge.py kind rating, judges it)."""
    m = _ROWMEMO
    if key is not None and getattr(m, 'key', None) == key:
        v = getattr(m, 'v', None)
        if v is None:
            v = m.v = _readings_src(key)
        return list(v)
    return _readings_src(key)


def _readings_src(key):
    best = {}
    for x in E.relevant_items(key):      # never a rating of another employer (the owner, 2026-11-18)
        url = str(x.get('url') or '')
        host = re.sub(r'^https?://(www\.)?([^/]+).*$', r'\2', url)
        if not SITES.search(host):
            continue
        if not about_employer(url, key):
            continue
        text = ' '.join(str(x.get(f) or '') for f in ('title', 'excerpt', 'passage'))
        text = re.sub(r'\\([.\-_*()\[\]#])', r'\1', text)      # a page's markdown escapes ("3\\.1 out of 5") are read as the plain text, not as "1 out of 5" (2026-11-14: Indeed ratings were read as 1.0 and anchored QoL at 20)
        for rx, order in PATTERNS:
            for m in rx.finditer(text):
                a, b = m.group(1), m.group(2)
                rating, n = (float(a.replace(',', '.')), count_of(b)) if order == 'rc' else (float(b.replace(',', '.')), count_of(a))
                if 1.0 <= rating <= 5.0 and n >= 1:
                    site = re.sub(r'^(?:[a-z]{2}\.)?(.*?)\.(?:com|co\.[a-z]{2}|[a-z]{2,3})$', r'\1', host)
                    if site not in best or n > best[site][2]:
                        best[site] = (host, rating, n, int(x.get('n') or 0))
    return list(best.values())


def anchor(key):
    """(anchor, weighted rating, total reviews, readings) or None when no rating counts."""
    r = [x for x in readings(key) if x[2] >= MIN_REVIEWS]
    if not r:
        return None
    total = sum(x[2] for x in r)
    rating = sum(x[1] for x in r) / len(r)      # rubric 1.6.0 (owner 2026-11-23): the simple average of the sites' ratings, each site once: a few high Glassdoor/Indeed ratings are not drowned by a huge batch of middling ones
    return min(ANCHOR_CAP, round(20 * rating)), round(rating, 2), total, r


def tolerance(total):
    return 6 if total >= 200 else 8 if total >= 50 else 10      # rubric 1.6.0: tighter, QoL tracks the sites' average


def qol_reason(why):
    m = re.search(r'qol:(.*?)(?:\borg:|\boverall:|$)', why or '', re.I | re.S)
    return (m.group(1) if m else '').strip()


def _qr_row(row):
    """One graded employer's part of the audit (a worker process): (kind, deviation, message) with kind within | pulled | off | unratedHigh | unrated."""
    k, q, why = row
    a = anchor(k)
    reason = qol_reason(why)
    if a is None:
        if q is not None and q > 75 and not PULL.search(reason):
            return ('unratedHigh', None, f'QoL {q} with no review-site rating of {MIN_REVIEWS}+ reviews and no stated reason (an unrated employer is not graded above 75 without a named award, rating or finding)')
        if q is not None and q < 75 and not re.search(r'[+\-\u2212]\s?\d', reason):
            return ('unratedLow', None, f'QoL {q} with no review-site rating and no stated QoL fact or pull in the reason line: an unrated employer with very little data starts at 75 (rubric 1.6.0)')
        return ('unrated', None, '')
    d = q - a[0]
    tol = tolerance(a[2])
    if abs(d) <= tol:
        return ('within', d, '')
    if PULL.search(reason):
        return ('pulled', d, '')      # off the anchor for a stated pull (lawsuit, horrible reviews, another rating or award, a small pool)
    return ('off', d, f'QoL {q} but its review-site rating {a[1]}/5 from {a[2]} reviews anchors {a[0]} (off by {d:+d}; tolerance {tol}) and the reason line names no pull')


def audit():
    """Chunks of 100 graded employers in worker processes with the chunk memory (chunkmemo.py; optimize go green 2026-11-20: one serial loop of 56 s reading every employer's evidence); the totals are the single-pass ones."""
    import os
    sys.path.insert(0, str(HERE.parents[0] / 'lean'))
    import lean_db as L  # noqa: E402
    import chunkmemo as CM  # noqa: E402
    G = L.visible_grades()
    out = {'employers': len(G), 'rated': 0, 'within': 0, 'pulled': 0, 'off': {}, 'unratedHigh': {}, 'unratedLow': {}, 'deviations': []}
    rows = [(k, g.get('qol'), g.get('why')) for k, g in G.items()]
    res, _st = CM.run('qol_reviews', rows, _qr_row, lambda r: f'{r[0]}|{r[1]}|{r[2]}', lambda x: x[0] not in ('off', 'unratedHigh', 'unratedLow'), max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], per_key=True, reach=(__file__, ['_qr_row'], 'qol_reviews'))
    for (k, _q, _w), (kind, d, msg) in zip(rows, res):
        if kind == 'unratedHigh':
            out['unratedHigh'][k] = msg
        elif kind == 'unratedLow':
            out['unratedLow'][k] = msg
        elif kind == 'unrated':
            continue
        else:
            out['rated'] += 1
            out['deviations'].append(d)
            if kind == 'within':
                out['within'] += 1
            elif kind == 'pulled':
                out['pulled'] = out.get('pulled', 0) + 1
            else:
                out['off'][k] = msg
    return out


def main():
    a = sys.argv[1:]
    if a and a[0] == 'audit':
        r = audit()
        dev = sorted(r.pop('deviations'))
        if '--json' in a:
            print(json.dumps(r))
        else:
            print(json.dumps({k: (len(v) if isinstance(v, dict) else v) for k, v in r.items()}), 'median deviation', dev[len(dev) // 2] if dev else None, 'mean abs', round(sum(abs(x) for x in dev) / max(1, len(dev)), 1))
            for k, why in list(r['off'].items())[:6]:
                print('  ', k, why)
    elif a:
        print(readings(a[0]), anchor(a[0]))


if __name__ == '__main__':
    main()
