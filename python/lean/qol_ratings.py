"""Review-site ratings must be in the quality of life summary (the owner, 2026-11-15: "all quality of life related ratings: indeed, glassdoor etc. must be listed in the quality of life summary", Thorn as the example):

    python3 python/lean/qol_ratings.py audit [--json]

For every visible employer, python/rubric/qol_reviews.py reads the review-site ratings in its stored evidence (Indeed, Glassdoor, Trustpilot, Comparably, Kununu, AmbitionBox ... with their number of reviews).
Each such site must be named in the QoL summary together with its rating (a number within 0.05 of it, e.g. "Glassdoor shows 4.6 out of 5 from 12 reviews [101]"). `audit` lists the employers that do not.
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))

NUM = re.compile(r'\b(\d(?:\.\d{1,2})?)\b')
LABELS = ['glassdoor', 'indeed', 'trustpilot', 'comparably', 'kununu', 'ambitionbox', 'jobstreet', 'seek', 'careerbliss', 'jobplanet', 'blind', 'ratemyemployer', 'workplace', 'reviews']


def label_of(host):
    h = str(host).lower()
    for l in LABELS[:-2]:
        if l in h:
            return l
    return re.sub(r'^(?:www\.)?([^.]+)\..*$', r'\1', h)


SITE_WORDS = re.compile(r'\b(glassdoor|indeed|trustpilot|comparably|kununu|ambitionbox|jobstreet|seek|careerbliss|jobplanet|blind|ratemyemployer|great place to work|employee reviews?|staff reviews?)\b', re.I)


def is_review_sentence(sentence):
    """A QoL sentence that reports a review site's rating or reviews (it names a review site or says employee reviews)."""
    return bool(SITE_WORDS.search(sentence or ''))


def order_violation(summary):
    """True when a review-related sentence comes AFTER a sentence that is not review-related (the owner, 2026-11-15: \"the review related sentences (glassdoor, indeed etc) are the first sentences of the QoL summary\")."""
    import lean_db as L
    seen_other = False
    for sent in L.split_sentences(summary or ''):
        if is_review_sentence(sent):
            if seen_other:
                return True
        else:
            seen_other = True
    return False


def reordered(summary):
    """The summary with its review-related sentences moved to the front, each group keeping its own order (a move, not a rewrite; citations stay at the sentence ends)."""
    import lean_db as L
    sents = L.split_sentences(summary or '')
    first = [x for x in sents if is_review_sentence(x)]
    rest = [x for x in sents if not is_review_sentence(x)]
    return ' '.join(first + rest)


MIN_REVIEWS = 50      # the owner, 2026-11-16 ("do all of these"): raised from 20 to 50 reviews


SMALL_MIN = 3      # the owner, 2026-11-17: a rating from fewer than 20 reviews is optional while the QoL summary is at its length cap, REQUIRED while the summary has room (reviewers: 3 or more)


def required_readings(key, no=None, qol=None):
    """[(host, rating, reviews)] the QoL summary must carry: readings with MIN_REVIEWS or more reviews whose source a Haiku judge did not say is unusable (item_judge kind rating; `no` = item_judge.no_set('rating'))."""
    import qol_reviews as Q
    room = False
    if qol is not None:
        import qol_findings as QF
        room = len(qol or '') + QF.SENTENCE_ROOM <= QF.QOL_CAP
    lo = SMALL_MIN if room else MIN_REVIEWS
    return [(h, r, n) for h, r, n, s in Q.readings_src(key) if n is not None and int(n) >= lo and not (no and (key, s) in no)]


def missing_for(summary, readings, floor=MIN_REVIEWS):
    """The (site label, rating, reviews) of the readings that the QoL summary does not state (the site's name and its rating)."""
    text = (summary or '').lower()
    nums = [float(x) for x in NUM.findall(text)]
    miss = []
    seen = set()
    for host, rating, n in readings:
        if n is None or int(n) < floor:      # the owner, popup 2026-11-16: only ratings with 20+ reviews must be listed (the QoL anchor's own minimum); smaller pools are exempt
            continue
        lab = label_of(host)
        if lab in seen:
            continue
        seen.add(lab)
        if lab not in text or not any(abs(x - rating) <= 0.051 for x in nums):
            miss.append((lab, rating, n))
    return miss


def stated_but_judged_no(key, summary, no):
    """[(site label, rating)] a QoL summary states although the rating judge said its source is unusable (about another organisation, a scale the page does not show ...): the owner, 2026-11-16, "add a check for those reviews"."""
    if not no or not summary:
        return []
    import qol_reviews as Q
    text = summary.lower()
    nums = [float(x) for x in NUM.findall(text)]
    out = []
    # 2026-11-30 (a false positive of this audit, found while clearing 108 flags that the cleanup scan, which asks whether the CITED page is judged unusable, saw only 20 of): a sibling page of the same site with the same number
    # (glassdoor.ie vs glassdoor.com mirrors of one rating) judged unusable flagged a summary that cites a usable page. A reading counts only when its own source number is cited in the summary.
    cited = {int(x) for g in re.findall(r'\[([\d\]\[, ]+)\]', summary) for x in re.findall(r'\d+', g)}
    for host, rating, n, sn in Q.readings_src(key):
        if (key, sn) in no and int(sn) in cited and label_of(host) in text and any(abs(x - rating) <= 0.051 for x in nums):
            out.append((label_of(host), rating))
    return out


_NO = {}


class _LazyNo:
    """item_judge.no_set(kind), read on first use (speed only, 2026-12-03): when every chunk of the audit is reused nothing asks the set, so the 0.4 million judgement rows are not loaded in the parent; it is only ever used as `(key, n) in no` and as a truth value, and loads the same set."""

    def __init__(self, kind):
        self.kind = kind
        self.v = None

    def _s(self):
        if self.v is None:
            import item_judge as IJ
            self.v = IJ.no_set(self.kind)
        return self.v

    def __contains__(self, kn):
        return kn in self._s()

    def __bool__(self):
        return bool(self._s())


def _qr_one(row):
    """One employer's contribution (a worker process): (summary order violation words or None, rated, missing readings, words)."""
    import qol_reviews as Q
    key, qol = row
    Q._ROWMEMO.key, Q._ROWMEMO.v = key, None      # the two readings_src calls of this row share one computation (speed only, optimize go green round 22)
    try:
        ov = len((qol or '').split()) if order_violation(qol) else None
        wrong = stated_but_judged_no(key, qol, _NO.get('no'))
        r = required_readings(key, _NO.get('no'), qol)
        if not r:
            return (ov, 0, [], 0, wrong)
        miss = missing_for(qol, r, SMALL_MIN)
        return (ov, 1, [(a, b, c) for a, b, c in miss], len((qol or '').split()), wrong)
    finally:
        Q._ROWMEMO.key = Q._ROWMEMO.v = None


def audit():
    """Chunks of 100 employers in worker processes with a 30-minute memory of the clean chunks (chunkmemo.py, the owner 2026-11-16); the totals are the single-pass ones."""
    import lean_db as L
    import chunkmemo as CM
    import os
    import item_judge as IJ
    _NO["no"] = _LazyNo("rating")
    vd = IJ.verdict_digests('rating')
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows = [(key, qol) for key, qol in s.execute('SELECT employer_key, employee_qol_summary FROM scraped_employer_cache') if key in G]
    s.close()
    res, st = CM.run('qol_ratings', rows, _qr_one, lambda r: f'{r[0]}|{r[1]}|{vd.get(r[0], "")}', lambda x: x[0] is None and not x[2] and not x[4], max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], per_key=True, reach=(__file__, ['_qr_one'], 'qol_ratings'))
    rated, sites, flagged, order = 0, 0, [], []
    wrong_stated = []
    for (key, _q), (ov, rt, miss, words, wrong) in zip(rows, res):
        if wrong:
            wrong_stated.append({'key': key, 'ratings': [{'site': a, 'rating': b} for a, b in wrong]})
        if ov is not None:
            order.append({'key': key, 'words': ov})
        rated += rt
        if miss:
            sites += len(miss)
            flagged.append({'key': key, 'missing': [{'site': a, 'rating': b, 'reviews': c} for a, b, c in miss], 'words': words})
    import flagged_out; flagged_out.write('qolrating', [f_['key'] for f_ in flagged])
    return {'employersWithRatings': rated, 'employersMissing': len(flagged), 'sitesMissing': sites, 'examples': flagged[:40], 'flaggedKeys': [f_['key'] for f_ in flagged], 'orderViolations': len(order), 'orderExamples': order[:40], 'notFileableExempt': IJ.not_fileable_counts()['rating'], 'wrongStated': len(wrong_stated), 'wrongExamples': wrong_stated[:40], 'chunks': st}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        r = audit()
        print(json.dumps(r) if '--json' in a else json.dumps({k: v for k, v in r.items() if k != 'examples'}, indent=1))
    elif a[:1] == ['reorder']:      # moves review-related sentences to the front of every QoL summary that has them later (server database and the lean answers); prints how many were moved
        import lean_db as L
        s = sqlite3.connect(str(L.SERVER_DB), timeout=120)
        s.execute('PRAGMA busy_timeout=120000')
        d = sqlite3.connect(str(L.DB), timeout=120)
        n = 0
        for key, qol in list(s.execute('SELECT employer_key, employee_qol_summary FROM scraped_employer_cache')):
            if qol and order_violation(qol):
                new = reordered(qol)
                if sorted(new.split()) == sorted(qol.split()):      # only a move: the same words
                    import vet as _VET
                    if _VET.handled(key, {'qol': new}, 'qol_reorder', s):      # staged for a rescore (the owner, 2026-11-16)
                        continue
                    s.execute('UPDATE scraped_employer_cache SET employee_qol_summary = ? WHERE employer_key = ?', (new, key))
                    d.execute('UPDATE answers SET qol_summary = ? WHERE key = ?', (new, key))
                    s.commit()      # commit per employer (2026-11-19): the next employer's vet.handled writes on its own connections; uncommitted updates here made the process wait on itself
                    d.commit()
                    n += 1
        s.commit(); d.commit()
        print(f'moved review sentences to the front in {n} QoL summaries')
    else:
        print(__doc__)
