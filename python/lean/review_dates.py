"""Review figures in the org health summary carry their date (the owner, 2026-11-15: "any cited review in org health, either a number like 3.7 / 5 or 80% approval of the CEO, also has to cite the
year and month if present in the search findings").

A sentence of an org health summary that gives a review figure (a rating out of 5, stars, or a percentage that approves or recommends) and cites a source must also state that source's year, and its
month when the source's date has one. The date is the one the search finding carries (the stored date, else the date its own text states, EvidenceMeta.textDate's rule); a source with no date in the
findings needs none.

    bash python/lean/dbc.sh py lean/review_dates.py audit [--json]
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))

RATING = re.compile(r'\b[0-5](?:\.\d)?\s*(?:/|out of)\s*5\b|\b[0-5]\.\d\s*(?:stars?|rating)\b', re.I)
APPROVAL = re.compile(r'\b\d{1,3}(?:\.\d)?\s?%\s*(?:of\s+\w+\s+)?(?:approv|recommend|positive|favou?rab|satisf)|(?:approv\w*|recommend\w*|favou?rab\w*)\b[^.]{0,50}\b\d{1,3}(?:\.\d)?\s?%', re.I)
CITE = re.compile(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]')
MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december']
YEAR = re.compile(r'\b(?:19|20)\d\d\b')
DATE = re.compile(r'^(\d{4})(?:-(\d{2}))?')
TEXT_MONTH_YEAR = re.compile(r'\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(?:\d{1,2},?\s+)?((?:19|20)\d\d)\b', re.I)


REVIEW_SITE = re.compile(r'glassdoor|indeed\.|trustpilot|comparably|kununu|ambitionbox|jobstreet|seek\.|careerbliss|jobplanet|ratemyemployer|teamblind|blind\.com|payscale|builtin\.com|ziprecruiter|niche\.com|jobstore|simplyhired', re.I)


def source_date(item):
    """(year, month or None) of a finding: its stored date, else a 'Month YYYY' its own text states. A review site's stored date is the search index's date, never the review's (the owner, 2026-11-20, D6: 4,154 of 5,726 stated review dates differed from it by over a year), so it is ignored there: only a date the page's own text states counts."""
    d = str(item.get('date') or '')
    if REVIEW_SITE.search(f"{item.get('domain') or ''} {item.get('url') or ''}"):
        d = ''
    m = DATE.match(d)
    if m:
        return int(m.group(1)), int(m.group(2)) if m.group(2) and 1 <= int(m.group(2)) <= 12 else None
    t = TEXT_MONTH_YEAR.search(f"{item.get('title') or ''} {item.get('excerpt') or ''}")
    if t:
        return int(t.group(2)), [x[:3] for x in MONTHS].index(t.group(1).lower()[:3]) + 1
    return None


def review_sentence(sentence):
    return bool(CITE.search(sentence) and (RATING.search(sentence) or APPROVAL.search(sentence)))


def flag_sentence(sentence, items):
    """The ways a review sentence lacks its finding's date: 'noYear', 'noMonth' (empty when it is fine or no cited finding has a date)."""
    cited = [int(x) for grp in CITE.findall(sentence) for x in re.findall(r'\d+', grp)]
    dates = [source_date(items[n]) for n in cited if n in items]
    dates = [d for d in dates if d]
    try:      # the owner, 2026-11-16: "make it ok if the date is mangled or cut off": the page's own stated update date (any parseable "Updated <month> <year>") is an accepted date too, so a stored date that disagrees with it (a mangled one) never fails a sentence that states either
        import review_format as _RF
        dates += [u for u in (_RF.updated_of(items[n]) for n in cited if n in items) if u]
    except Exception:
        pass
    if not dates:
        return []
    out = []
    low = sentence.lower()
    if not any(str(y) in sentence for y, _ in dates):
        out.append('noYear')
    elif any(m for _, m in dates) and not any(MONTHS[m - 1] in low or MONTHS[m - 1][:3] in re.findall(r'\b[a-z]{3}\b', low) for _, m in dates if m):
        out.append('noMonth')
    return out


def _rd_one(row):
    """One employer's review-figure sentences: (sentences, [flag kinds per flagged sentence with its text])."""
    import evidence as EV
    import lean_db as L
    key, org = row
    cands = [x for x in L.split_sentences(org) if review_sentence(x)] if org else []
    if not cands:
        return (0, [])
    items = {int(x.get('n') or 0): x for x in EV.items(key)}
    bad = []
    for sent in cands:
        kinds = flag_sentence(sent, items)
        if kinds:
            bad.append((kinds, sent[:240]))
    return (len(cands), bad)


def audit():
    """Chunks of 100 employers in worker processes with a 30-minute memory of the clean chunks (chunkmemo.py, the owner 2026-11-16); the totals are the single-pass ones."""
    import lean_db as L
    import chunkmemo as CM
    import os
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows = [(key, org) for key, org in s.execute('SELECT employer_key, ai_summary FROM scraped_employer_cache') if key in G and org]
    s.close()
    res, st = CM.run('review_dates', rows, _rd_one, lambda r: f'{r[0]}|{r[1]}', lambda x: not x[1], max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], per_key=True, reach=(__file__, ['_rd_one'], 'review_dates'))
    total, flagged, employers, examples = 0, {'noYear': 0, 'noMonth': 0}, set(), []
    for (key, _o), (n, bad) in zip(rows, res):
        total += n
        for kinds, text in bad:
            employers.add(key)
            for k in kinds:
                flagged[k] = flagged.get(k, 0) + 1
            if len(examples) < 40:
                examples.append({'key': key, 'kinds': kinds, 'sentence': text})
    return {'reviewSentences': total, 'flaggedSentences': sum(flagged.values()), 'employers': len(employers), 'byKind': flagged, 'examples': examples, 'chunks': st}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        r = audit()
        print(json.dumps(r) if '--json' in a else json.dumps({k: v for k, v in r.items() if k != 'examples'}, indent=1))
    else:
        print(__doc__)
