"""Employee quality of life findings in the QoL summary (the owner, 2026-11-15, popups: "staff-experience topics", valid source = "not thrown out, page read"):
"every employee quality of life related finding in the search history that comes from a valid source is included in the summary as long as it doesn't exceed the length cap".

    python3 python/lean/qol_findings.py audit [--json]

A finding is a stored evidence item (valid: evidence.items() already throws out broken, changed and error-page sources) about staff experience: pay and benefits, paid or parental leave, remote or hybrid
work, hours and flexibility, turnover or retention, layoffs, training and promotion, workplace culture or management as employees describe it, staff safety, unions and labour disputes. Review-site ratings
(Indeed, Glassdoor ...) are not findings here (qol_ratings.py checks them) and nothing about customers, clients or the mission counts. A finding is IN the summary when the QoL summary cites its source number
[n]. An employer whose QoL summary has no room for another sentence (3,500 characters, lean_db.MAX_CHARS_BY_FIELD) is excused.
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))

QOL_CAP = 3500
SENTENCE_ROOM = 480      # the owner, 2026-11-18: "employers near their length cap should be exempted from needing to add more items (except serious matters, which extend the cap). Near should mean roughly 3 sentences": an employer with less than 3 x 160 characters of room under its cap is excused (was one sentence, 160)
STAFF = r'(?:employees?|staff|workers?|team members?|colleagues|associates|nurses|teachers|caregivers)'
TOPICS = re.compile(
    r'\b(?:'
    r'(?:paid|parental|maternity|paternity|sick|vacation|holiday|bereavement) (?:leave|time off|days?)|(?:401\(?k\)?|pension|retirement plan|health insurance|dental|vision|stock options?|bonus|profit sharing|tuition|student loan)|'
    r'(?:remote|hybrid|work from home|flexible (?:hours|schedule|working)|four[- ]day|4[- ]day|overtime|hours of work|work[- ]life balance)|'
    r'(?:turnover|retention|attrition|layoffs?|laid off|redundanc\w+|furlough\w*|hiring freeze|job cuts)|'
    r'(?:training|mentor\w*|promotion\w*|career (?:path|development|growth)|upskill\w*|apprentice\w*)|'
    r'(?:union\w*|collective bargaining|strike|labou?r dispute|walkout|picket\w*)|'
    r'(?:wage|salary|salaries|pay (?:rate|scale|range|equity|gap)|minimum wage|living wage)|'
    r'(?:workplace (?:safety|injur\w+|culture)|company culture|management style|toxic|burnout|morale|employee satisfaction)'
    r')\b', re.I)
_STAFFISH_RX = re.compile(STAFF, re.I)
_STAFF_NEEDLES = ('employee', 'staff', 'worker', 'team member', 'colleague', 'associate', 'nurse', 'teacher', 'caregiver')


class _Staffish:
    """STAFFISH.search with an exact literal prefilter (speed only, optimize go green round 22): every alternative of STAFF contains one of the needles, so an ASCII text without them cannot match; any other text is decided by the regex itself."""
    pattern = _STAFFISH_RX.pattern

    def search(self, text, *a):
        if not a and text.isascii():
            low = text.lower()
            for n in _STAFF_NEEDLES:
                if n in low:
                    break
            else:
                return None
        return _STAFFISH_RX.search(text, *a)


STAFFISH = _Staffish()
REVIEW_SITE = re.compile(r'glassdoor|indeed\.|trustpilot|comparably|kununu|ambitionbox|jobstreet|seek\.|careerbliss|jobplanet|ratemyemployer', re.I)
PROFILE_SITE = re.compile(r'crunchbase|pitchbook|zoominfo|rocketreach|dnb\.com|opencorporates|tracxn|craft\.co|owler|datanyze|apollo\.io|leadiq|cbinsights|growjo|linkedin\.com|theofficialboard|signalhire', re.I)
MAX_PER_EMPLOYER = 3      # 2026-11-16: the sample showed one event cited three times for one employer
CITE = re.compile(r'\[(\d+)\]')


def qualifying(items, name='', key='', no=None, pool=False):
    """The evidence items that carry a staff-experience finding (the owner's popup: staff-experience topics, valid source): ONE SENTENCE of the item holds both a topic word and a word about staff (the page merely mentioning both was not enough: company profiles were listed), the source is not a review-site page or a company-profile directory, and at most MAX_PER_EMPLOYER items are returned."""
    out = []
    seen = set()
    for x in items:
        hay = ' '.join(str(x.get(f) or '') for f in ('domain', 'url'))
        if REVIEW_SITE.search(hay) or PROFILE_SITE.search(hay):
            continue
        text = ' '.join(str(x.get(f) or '') for f in ('title', 'excerpt', 'passage'))
        if len(text) < 60 or not STAFFISH.search(text) or not TOPICS.search(text) or not any(STAFFISH.search(s) and TOPICS.search(s) for s in re.split(r'(?<=[.!?])\s+', text)):      # speed only (optimize go green round 22): a sentence is a substring of the text cut at whitespace, so a word the whole text lacks no sentence has; the cheap staff word first
            continue
        import negative_articles as NA      # the findings must be ones the writers can file under the owner's rules: the source names the employer, and a negative finding has a dated source (negative_articles.py)
        nm = NA.tokens(name)
        if nm and not any(t in (text + ' ' + hay).lower() for t in nm):
            continue
        if NA.NEG_ANY.search(text) and NA.source_year(x) is None:
            continue
        dedupe = (x.get('domain') or '', (x.get('title') or '')[:40])
        if dedupe in seen:
            continue
        seen.add(dedupe)
        out.append(x)
        if no and (key, int(x.get('n') or 0)) in no:
            out.pop()      # a judge read it and said it is not a staff-experience finding (item_judge.py)
            continue
        if len(out) >= (10 ** 6 if (pool or hasattr(no, "required")) else MAX_PER_EMPLOYER):      # every search result is judged now (the owner, 2026-11-18): no pool of 12
            break
    if hasattr(no, "required") and not pool:      # the judge's ranking (item_judge.Selector)
        want = set(no.required(key, [int(x.get("n") or 0) for x in out]))
        out = [x for x in out if int(x.get("n") or 0) in want]
    return out


def cited(text):
    return {int(n) for n in CITE.findall(text or '')}


def missing_findings(qol, items, name='', key='', no=None):
    c = cited(qol)
    return [x for x in qualifying(items, name, key, no) if int(x.get('n') or 0) not in c]


_NO = {}


def _qf_one(row):
    """One employer's contribution to the audit: (has findings, missing count, capped, flagged dict). Runs in a worker process."""
    import evidence as EV
    key, qol, name = row
    from listing_pages import listing_page
    items = [x for x in EV.items(key) if not listing_page(x.get('url'))]      # a finding on a page listing many stories is unverified (2026-12-02)
    q = qualifying(items, name, key, _NO['sel'])
    if not q:
        return (0, 0, 0, None)
    miss = missing_findings(qol, items, name, key, _NO['sel'])
    if not miss:
        return (1, 0, 0, None)
    if len(qol or '') + SENTENCE_ROOM > QOL_CAP:
        return (1, 0, 1, None)
    return (1, len(miss), 0, {'key': key, 'missing': len(miss), 'of': len(q), 'qolChars': len(qol or ''), 'sample': [{'n': int(x.get('n') or 0), 'domain': x.get('domain') or '', 'title': str(x.get('title') or '')[:70]} for x in miss[:2]]})


def audit():
    """Chunks of 100 employers, in worker processes, with a 15-minute memory of the clean chunks (chunkmemo.py); the totals are the single-pass ones."""
    import lean_db as L
    import item_judge as IJ
    import chunkmemo as CM
    import os
    _NO['sel'] = IJ.selector('staff')
    vd = IJ.verdict_digests('staff')
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows = [(key, qol, name) for key, qol, name in s.execute('SELECT employer_key, employee_qol_summary, name FROM scraped_employer_cache') if key in G]
    s.close()
    res, st = CM.run('qol_findings', rows, _qf_one, lambda r: f'{r[0]}|{r[1]}|{r[2]}|{vd.get(r[0], "")}', lambda x: x[3] is None, max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], per_key=True, reach=(__file__, ['_qf_one'], 'qol_findings'))
    with_f = 0
    flagged = []
    capped = 0
    findings_missing = 0
    for has, nmiss, cap, fl in res:
        with_f += has
        capped += cap
        if fl:
            findings_missing += nmiss
            flagged.append(fl)
    import flagged_out; flagged_out.write('qolfinding', [f_['key'] for f_ in flagged])
    return {'employersWithFindings': with_f, 'employersMissing': len(flagged), 'findingsMissing': findings_missing, 'excusedByCap': capped, 'notFileableExempt': IJ.not_fileable_counts()['staff'], 'examples': flagged[:40], 'flaggedKeys': [f_['key'] for f_ in flagged], 'chunks': st}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        r = audit()
        print(json.dumps(r) if '--json' in a else json.dumps({k: v for k, v in r.items() if k != 'examples'}, indent=1))
    else:
        print(__doc__)
