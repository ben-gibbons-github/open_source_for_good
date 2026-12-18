"""Financial statements in the org health summary (the owner, 2026-11-15: "all financial statements: earnings, debt etc, must be listed in the org health summary except where this would cause the org health summary
to hit its length cap"):

    python3 python/lean/financials.py audit [--json]

A financial source in an employer's stored evidence (an annual report, a filing, a Form 990 or charity register, a company register, a financial statement) states figures for some of five kinds of statement item:
revenue, earnings (net income, profit, loss, surplus), debt (liabilities, borrowings, loans), assets (total assets, equity, cash) and expenses. The org health summary must state each kind that its financial
sources give, with a figure, unless adding a sentence would push the summary over the org health length cap (15,000 characters; lean_db.MAX_CHARS_BY_FIELD).
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))

ORG_CAP = 15000
SENTENCE_ROOM = 160     # a sentence added to the summary is at least this long (characters)
FIN_SOURCE = re.compile(r'sec\.gov|propublica|charitynavigator|candid|guidestar|opencorporates|companieshouse|bundesanzeiger|pappers|northdata|annual report|\b10-k\b|form 990|financial statements?|accounts filed|proff\.|allabolag|ratsit|creditsafe|dnb\.com|zoominfo|macrotrends|stockanalysis|finance\.yahoo', re.I)
KINDS = {
    'revenue': re.compile(r'\b(revenues?|turnover|net sales|total sales|annual sales|income from)\b', re.I),
    'earnings': re.compile(r'\b(net income|net loss|earnings|profits?|surplus|deficit|ebitda|operating income|net result)\b', re.I),
    'debt': re.compile(r'\b(debts?|liabilit\w+|borrowings?|loans?|indebtedness|notes payable)\b', re.I),
    'assets': re.compile(r'\b(total assets|assets|equity|net assets|cash)\b', re.I),
    'expenses': re.compile(r'\b(expenses?|expenditures?|operating costs?|total costs?)\b', re.I),
}
MONEY = re.compile(r'(?:[$€£¥]\s?\d|\b\d[\d,.]*\s?(?:million|billion|thousand|m|bn|k)\b|\b(?:usd|eur|gbp|sek|nok|chf)\s?\d)', re.I)


def kinds_in(text, need_figure=True):
    """The statement kinds a text states: a kind's word within 120 characters of a money figure."""
    out = set()
    for k, rx in KINDS.items():
        for m in rx.finditer(text or ''):
            win = (text or '')[max(0, m.start() - 120): m.end() + 120]
            if not need_figure or MONEY.search(win):
                out.add(k)
                break
    return out


# speed only (optimize go green round 22): FIN_SOURCE (24 alternatives, case-folded) was 80% of an employer's cost (54 microseconds a call). Every alternative contains one of these literals, so an ASCII text holding none of them cannot match; the regex still decides every other text (non-ASCII text is never prefiltered: re.I folds some non-ASCII letters onto ASCII ones).
_FIN_NEEDLES = ('gov', 'propublica', 'charitynavigator', 'candid', 'guidestar', 'opencorporates', 'companieshouse', 'bundesanzeiger', 'pappers', 'northdata', 'annual report', '10-k', 'form 990', 'financial statement', 'accounts filed', 'proff', 'allabolag', 'ratsit', 'creditsafe', 'dnb', 'zoominfo', 'macrotrends', 'stockanalysis', 'finance')


def _fin_hit(text):
    if text.isascii():
        low = text.lower()
        if not any(n in low for n in _FIN_NEEDLES):
            return False
    return FIN_SOURCE.search(text)


def source_kinds(items):
    """{kind: [(n, domain)]} over the financial sources of an employer's evidence."""
    out = {}
    for x in items:
        hay = ' '.join(str(x.get(f) or '') for f in ('domain', 'url', 'title'))
        text = ' '.join(str(x.get(f) or '') for f in ('title', 'excerpt', 'passage'))
        if not _fin_hit(hay + ' ' + text[:200]):
            continue
        for k in kinds_in(text):
            out.setdefault(k, []).append((int(x.get('n') or 0), x.get('domain') or ''))
    return out


def _nf_for(key):
    """Source numbers of this employer recorded as tried and not fileable for a financial statement (addfacts.py notfileable KEY financial N REASON): the owner's yes, 2026-11-25 (popup), extending the 2026-11-16 rule."""
    try:
        import lean_db as _L
        c = _L.connect()
        try:
            return {int(n) for (n,) in c.execute("SELECT n FROM not_fileable WHERE key = ? AND kind = 'financial'", (key,))}
        finally:
            c.close()
    except Exception:
        return set()


def _fin_one(row):
    """One employer's contribution to the audit: (has financial sources, capped, flagged dict). Runs in a worker process."""
    import evidence as EV
    key, org = row[0], row[1]
    nfs = {int(x) for x in str(row[2]).split(',') if x} if len(row) > 2 else _nf_for(key)
    sk = source_kinds(EV.relevant_items(key))      # never a statement of another employer (the owner, 2026-11-18)
    if not sk:
        return (0, 0, None)
    sk = {k: v for k, v in ((k, [x for x in v if x[0] not in nfs]) for k, v in sk.items()) if v} if nfs else sk      # a statement kind whose every source was tried and could not be stated honestly is excused
    if not sk:
        return (1, 0, None)
    have = kinds_in(org)
    miss = sorted(k for k in sk if k not in have)
    if not miss:
        return (1, 0, None)
    if len(org or '') + SENTENCE_ROOM > ORG_CAP:
        return (1, 1, None)
    return (1, 0, {'key': key, 'missing': miss, 'sources': {k: sk[k][:2] for k in miss}, 'orgChars': len(org or '')})


def audit():
    """Chunks of 100 employers, in worker processes, with a 15-minute memory of the clean chunks (chunkmemo.py); the totals are the single-pass ones."""
    import lean_db as L
    import chunkmemo as CM
    import os
    import time as _t
    _t0 = _t.time()
    G = L.visible_grades()
    _t1 = _t.time()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    nf = {}
    try:
        lc = L.connect()
        for k_, n_ in lc.execute("SELECT key, n FROM not_fileable WHERE kind = 'financial'"):
            nf.setdefault(k_, []).append(int(n_))
        lc.close()
    except Exception:
        nf = {}
    rows = [(key, org, ','.join(str(x) for x in sorted(nf.get(key, [])))) for key, org in s.execute('SELECT employer_key, ai_summary FROM scraped_employer_cache') if key in G]
    s.close()
    _t2 = _t.time()
    res, st = CM.run('financials', rows, _fin_one, lambda r: f'{r[0]}|{r[1]}|{r[2]}', lambda x: x[2] is None, max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], per_key=True, reach=(__file__, ['_fin_one'], 'financials'))
    if os.environ.get('AUDIT_TIMING') or '--timing' in sys.argv:
        print(f'timing: visible_grades {_t1 - _t0:.1f}s, rows+not_fileable {_t2 - _t1:.1f}s, chunk run {_t.time() - _t2:.1f}s, chunks {st}', file=sys.stderr)
    with_fin = 0
    flagged = []
    capped = 0
    for has, cap, fl in res:
        with_fin += has
        capped += cap
        if fl:
            flagged.append(fl)
    import flagged_out; flagged_out.write('financial', [f['key'] for f in flagged])
    return {'employersWithFinancialSources': with_fin, 'employersMissing': len(flagged), 'excusedByCap': capped, 'examples': flagged[:40], 'flaggedKeys': [f['key'] for f in flagged], 'chunks': st}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        r = audit()
        print(json.dumps(r) if '--json' in a else json.dumps({k: v for k, v in r.items() if k != 'examples'}, indent=1))
    else:
        print(__doc__)
