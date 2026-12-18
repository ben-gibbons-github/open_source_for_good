"""How a review-site score is written in a summary (the owner, 2026-11-16: Indeed and Glassdoor results can be a year or more out of date with no date attached; "an Indeed score of 3.7" must say which score; add the
'updated' date):

 1. KIND   a sentence that gives a review-site score or percentage (a rating out of 5, stars, or an approval percentage) says WHAT KIND of score it is: overall, culture and values, work-life balance, pay and benefits,
           management, career opportunities, diversity, job security, recommend to a friend, approval of the CEO ... ("an Indeed culture score of 3.7", never "an Indeed score of 3.7").
 2. UPDATED  when a cited finding's own text states that the page was updated ("Updated June 17, 2026"), the sentence states that month and year.
 3. UNDATED  when no cited finding states an updated date, the sentence says it is undated (the stored search date is the crawler's, not the review's, so it proves nothing).
The audit covers the sentences of the three summaries that cite a review-site page (Indeed, Glassdoor, Trustpilot, ...).

    bash python/lean/dbc.sh py lean/review_format.py audit [--json]
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))

CITE = re.compile(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]')
REVIEW_HOST = re.compile(r'glassdoor|indeed\.|trustpilot|comparably|kununu|ambitionbox|jobstreet|seek\.|careerbliss|jobplanet|ratemyemployer|teamblind|blind\.com|payscale|builtin\.com', re.I)
KIND = re.compile(r'\b(overall|culture|values|work[- ]?life|balance|compensation|pay|salary|salaries|benefits|management|leadership|career|diversity|inclusion|job security|advancement|recommend\w*|approv\w*|business outlook|satisfaction|interview|workplace|ceo)\b', re.I)
UPDATED = re.compile(r'\bupdated(?:\s+on)?:?\s+(?:(\d{4})-(\d{2})-(\d{2})|([A-Za-z]{3,9})\.?\s+(?:\d{1,2},?\s+)?(\d{4})|(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\d{4}))', re.I)
MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december']
UNDATED = re.compile(r'\bundated\b|\bno (?:stated |known )?date\b|\bdate (?:is )?unknown\b|\bnot dated\b', re.I)


def updated_of(item):
    """(year, month) of an 'Updated <date>' the finding's own text states, else None."""
    text = ' '.join(str(item.get(f) or '') for f in ('title', 'excerpt', 'passage'))
    m = UPDATED.search(text)
    if not m:
        return None
    try:
        if m.group(1):
            return int(m.group(1)), int(m.group(2))
        mon, yr = (m.group(4), m.group(5)) if m.group(4) else (m.group(7), m.group(8))
        idx = [x[:3] for x in MONTHS].index(mon.lower()[:3]) + 1
        return int(yr), idx
    except (ValueError, TypeError):
        return None


def review_sentence(sentence, items):
    """A sentence with a score figure that cites a review-site page."""
    import review_dates as RD
    if not CITE.search(sentence) or not (RD.RATING.search(sentence) or RD.APPROVAL.search(sentence)):
        return False
    cited = [int(x) for g in CITE.findall(sentence) for x in re.findall(r'\d+', g)]
    return any(n in items and REVIEW_HOST.search(' '.join(str(items[n].get(f) or '') for f in ('domain', 'url'))) for n in cited)


def flags(sentence, items):
    """['noKind', 'noUpdated', 'notMarkedUndated'] a score sentence breaks."""
    out = []
    if not KIND.search(sentence):
        out.append('noKind')
    cited = [int(x) for g in CITE.findall(sentence) for x in re.findall(r'\d+', g)]
    ups = [u for u in (updated_of(items[n]) for n in cited if n in items) if u]
    low = sentence.lower()
    try:      # the owner, 2026-11-16: "make it ok if the date is mangled or cut off": the finding's stored date counts as a stated date too
        import review_dates as _RD
        stored = [d for d in (_RD.source_date(items[n]) for n in cited if n in items) if d]
    except Exception:
        stored = []
    named = lambda ym: str(ym[0]) in sentence and (not ym[1] or MONTHS[ym[1] - 1] in low or MONTHS[ym[1] - 1][:3] in re.findall(r'\b[a-z]{3}\b', low))
    if ups:
        if not any(named(u) for u in ups) and not any(named(d) for d in stored):
            out.append('noUpdated')
    elif not UNDATED.search(sentence) and not any(named(d) for d in stored):      # no parseable update date (cut off, mangled, another language): a stated finding date is enough; "undated" is needed only when the finding has no date at all
        out.append('notMarkedUndated')
    return out


def _may_rate(t):
    if not t:
        return False
    if not t.isascii():
        return True
    if '%' in t or '/' in t or 'out of' in t:
        return True
    low = t.lower()
    return 'star' in low or 'rating' in low or 'out of' in low


def _rf_one(row):
    """One employer's review-site score sentences: (sentences, [(flags, text)] of the ones that break a rule)."""
    import lean_db as L
    import evidence as EV
    import review_dates as RD
    key, org, qol, imp = row
    if not any(_may_rate(t) for t in (org, qol, imp)):      # speed only (optimize go green round 22): no sentence can be a rating or approval sentence (RATING and APPROVAL need a "%", a "/", "out of", "star" or "rating"), so the three texts are not even split
        return (0, [])
    sents = [x for t in (org, qol, imp) for x in L.split_sentences(t or '') if CITE.search(x)]
    cands = [x for x in sents if RD.RATING.search(x) or RD.APPROVAL.search(x)]
    if not cands:
        return (0, [])
    items = {int(x.get('n') or 0): x for x in EV.items(key)}
    n, bad = 0, []
    for sent in cands:
        if not review_sentence(sent, items):
            continue
        n += 1
        fl = flags(sent, items)
        if fl:
            bad.append((fl, sent[:230]))
    return (n, bad)


def audit():
    """Chunks of 100 employers in worker processes with a 30-minute memory of the clean chunks (chunkmemo.py, the owner 2026-11-16); the totals are the single-pass ones."""
    import lean_db as L
    import chunkmemo as CM
    import os
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows = [(k, o, q, i) for k, o, q, i in s.execute('SELECT employer_key, ai_summary, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache') if k in G]
    s.close()
    res, st = CM.run('review_format', rows, _rf_one, lambda r: f'{r[0]}|{r[1]}|{r[2]}|{r[3]}', lambda x: not x[1], max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], per_key=True, reach=(__file__, ['_rf_one'], 'review_format'))
    total, bad, emp, examples = 0, {'noKind': 0, 'noUpdated': 0, 'notMarkedUndated': 0}, set(), []
    for row, (n, bl) in zip(rows, res):
        total += n
        for fl, text in bl:
            emp.add(row[0])
            for f in fl:
                bad[f] += 1
            if len(examples) < 40:
                examples.append({'key': row[0], 'flags': fl, 'sentence': text})
    return {'reviewSentences': total, 'employers': len(emp), **bad, 'examples': examples, 'chunks': st}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        r = audit()
        print(json.dumps(r) if '--json' in a else json.dumps({k: v for k, v in r.items() if k != 'examples'}, indent=1))
    else:
        print(__doc__)
