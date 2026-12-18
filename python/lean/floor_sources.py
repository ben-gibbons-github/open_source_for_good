"""Go green step 5 (the owner, 2026-11-19: "no employers under their length floor have outstanding sources (sources in good standing) they haven't cited, but could cite under legal citation rules").

An employer whose summary is under its word floor (impact 100, org 50, staff 25) is short because its evidence could not say more. This audit checks that claim, for EVERY employer under a floor (the ones that
are exempt included: an exemption is only honest when nothing is left to cite): the employer must have no OUTSTANDING source, that is a stored search result that
  * is valid (not thrown out as dead / changed / an error page: evidence.items()),
  * the judge rated match YES under the latest rubric (about this employer: evidence.relevant_items()),
  * has an excerpt long enough to state a fact from (at least 80 characters),
  * was rated by the judge at importance 5 or more (of 10),
  * is cited by none of the employer's three summaries, and
  * was not recorded by a writer as tried and not fileable (addfacts.py notfileable).
Such a source could be cited in a sentence that passes the citation rules (a stored live source of this employer, [n] at the end, a matching employer), so the writers must add it.

    bash python/lean/dbc.sh py lean/floor_sources.py audit
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L

MIN_EXCERPT = 80
MIN_IMPORTANCE = 5      # the judge's importance (1-10): a source rated under 5 is not worth a sentence of its own
FIELDS = (('impact', 'impact_summary'), ('org', 'org_summary'), ('qol', 'qol_summary'))


_CTX = {'rate': None, 'nf': None, 'at': 0.0}


def _rates_of(key):
    """{(key, n): (match, importance, critical)} for ONE employer under the latest rubric (what item_judge._ratings holds for it)."""
    import item_judge as IJ
    import judge_rubric as JR
    if 'c' not in _CTX:
        import sqlite3
        import lean_db as _L
        _CTX['c'] = sqlite3.connect(str(_L.DB), timeout=120, check_same_thread=False)
    return {(key, int(n)): (bool(m), imp, None if cr is None else bool(cr)) for n, m, imp, cr, rh in _CTX['c'].execute('SELECT n, match, importance, critical, rhash FROM item_ratings WHERE key = ?', (key,)) if rh == JR.hash12()}


def _ctx():
    import item_judge as IJ
    import time
    if _CTX['rate'] is None or time.time() - _CTX['at'] > 120:
        _CTX['rate'] = {}      # the ratings are read per employer (_rates_of); only the not-fileable set is shared
        nf = set()      # every recorded "tried, not fileable" fact of any kind (the table is read directly: the writers record this audit's own kind, floor)
        try:
            c = IJ._db()
            nf = {(k, int(n)) for k, n in c.execute('SELECT key, n FROM not_fileable')}
        except Exception:
            nf = set()
        _CTX['nf'] = nf
        _CTX['at'] = time.time()
    return _CTX['rate'], _CTX['nf']


def _unciteable(x):
    try:
        import lawsuit_rules as LR
        import evidence_fairness as EF
        return bool(LR.weak_host(x) or EF.LOOKALIKE.search(str(x.get('title') or '')))
    except Exception:
        return False


def one(key, org, imp, qol):
    """(the fields under their floor, [outstanding source numbers], {n: item}) for one employer (the audit's own per-employer function; the writers' claim uses it)."""
    import evidence as EV
    import vet
    under = []
    for field, floor_key, text in (('impact', 'impact_summary', imp), ('org', 'org_summary', org), ('qol', 'qol_summary', qol)):
        if vet.NO_EVIDENCE_RX.match((text or '').strip()):
            continue
        if L.words(text or '') < L.FLOORS[floor_key]:
            under.append(field)
    if not under:
        return [], [], {}
    # optimize go green (2026-11-21): the 1.7 million ratings were loaded into every fresh process (3 CPU seconds) even for an employer under no floor; now only this employer's rows are read, and only when it is under a floor
    _, nf = _ctx()
    rate = _rates_of(key)
    cited = {int(x) for t in (org, imp, qol) for g in L.CITATION.findall(t or '') for x in re.findall(r'\d+', g)}
    left, items = [], {}
    for x in EV.relevant_items(key):
        n = int(x.get('n') or 0)
        body = re.sub(r'\s+', ' ', str(x.get('excerpt') or x.get('passage') or '')).strip()
        r = rate.get((key, n))
        if n in cited or (key, n) in nf or len(body) < MIN_EXCERPT or not r or r[1] is None or int(r[1]) < MIN_IMPORTANCE:
            continue
        if _unciteable(x):      # the owner, 2026-11-25 (weak evidence is never required): a weak host (review site, social page, class-action lead site) or a 'compare X vs Y' page is refused by every writer's filer, so the audit must not count it as outstanding either
            continue
        left.append(n)
        items[n] = x
    left.sort(key=lambda n: -int(rate[(key, n)][1]))      # the most important first
    return under, left, items


def fields_for(x):
    """Fields (qol / org / impact, best first) whose summary can take this source by its TYPE (2026-12-04), reusing the existing classifiers: review-site hosts and staff-experience topics -> qol; serious-matter families, awards / growth news, accreditation marks -> org; what-it-does / programme text -> impact. An empty list means no field can take it."""
    import evidence_fairness as EF
    import qol_findings as QF
    import impact_coverage as IC
    hay = ' '.join(str(x.get(f) or '') for f in ('domain', 'url'))
    text = ' '.join(str(x.get(f) or '') for f in ('title', 'excerpt', 'passage'))
    out = []
    if QF.REVIEW_SITE.search(hay) or (QF.TOPICS.search(text) and QF.STAFFISH.search(text)):
        out.append('qol')
    if any(rx.search(text) for rx in EF.SERIOUS.values()) or EF.POSITIVE.search(text) or IC.MARK.search(text):
        out.append('org')
    if IC.GOOD.search(text) and not IC.REVIEW_SITE.search(hay):
        out.append('impact')
    return out


def field_for(x, under):
    """The under-floor field that takes source x: the first by its TYPE (fields_for), else (2026-12-04, parity with the audit, which flags every outstanding source whatever its type; the English-only classifiers see nothing in non-English text) the first field under its floor. None only when no field is under its floor."""
    return next((f for f in fields_for(x) if f in under), under[0] if under else None)


def _BLOCKED():
    """Employers with a blocked (exempted) sentence slot, from blocked_exempt.json (blocked.py)."""
    try:
        return set(json.loads((HERE / 'blocked_exempt.json').read_text()).get('keys', []))
    except Exception:
        return set()


def audit(examples=8):
    _BK = _BLOCKED()
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    short = employers = sources = 0
    out = []
    fkeys = []
    for key, org, imp, qol in s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if key not in G or key in _BK:
            continue      # the owner, 2026-12-09 (popup): an employer with an exempted (blocked) sentence is not flagged for being under its length limit
        under, left, _items = one(key, org, imp, qol)
        if not under:
            continue
        short += 1
        if left:
            employers += 1
            sources += len(left)
            fkeys.append(key)
            if len(out) < examples:
                out.append(f'{key}: {"/".join(under)} under its floor, {len(left)} judged-relevant sources uncited (for example [{left[0]}])')
    s.close()
    import flagged_out; flagged_out.write('floor', fkeys)
    return {'underFloor': short, 'employers': employers, 'sources': sources, 'examples': out, 'flaggedKeys': fkeys}


if __name__ == '__main__' and sys.argv[1:2] == ['list']:      # list KEY (tildes for spaces): the outstanding source numbers of one employer, with domain and rating (a debugging aid, 2026-11-27)
    import json as _json
    _k = sys.argv[2].replace('~', ' ')
    _s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
    _r = _s.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (_k,)).fetchone()
    _u, _l, _i = one(_k, _r[0] or '', _r[1] or '', _r[2] or '')
    _rt = _rates_of(_k)
    print(_json.dumps({'under': _u, 'left': [{'n': n, 'domain': str(_i[n].get('domain') or '')[:40], 'importance': _rt[(_k, n)][1], 'excerpt': str(_i[n].get('excerpt') or '')[:100]} for n in _l]}))


if __name__ == '__main__' and sys.argv[1:2] != ['list']:
    if sys.argv[1:2] == ['nf']:
        r_, nf_ = _ctx()
        print(json.dumps({'nf': len(nf_), 'healthq63': ['healthq', 63] in [list(x) for x in nf_], 'has': (('healthq', 63) in nf_), 'fk': __import__('item_judge').FACT_KIND, 'file': __import__('item_judge').__file__}))
    elif sys.argv[1:2] == ['audit']:
        print(json.dumps(audit(500 if '--all' in sys.argv else 8)))
    else:
        print(__doc__)
