"""Search findings carry the date their own text states (the owner, 2026-11-15: "add citation dates to the hoverable source popups" and, on seeing that stored dates change every grade's evidence digest,
"I want you to add a check that invalidates all of those grades. That's what we want, we want the dates in the summaries").

A finding with an empty `date` whose title or excerpt states a full date (YYYY-MM-DD, M/D/YYYY, "March 3, 2024", "3 March 2024", Chinese year-month-day) gets that date (the latest the text states, none in
the future: server/src/searching/scorecard/EvidenceMeta.ts textDate, the same rules) and `datedFromText: true`. The date is written into the lean evidence (answers.sources and sources.results, which the
graders read) and into the site's employer_citations, so the popups show it and every grader sheet prints it. Because the evidence digest includes the date, a fill invalidates the grades of the employers
it touches (their receipts no longer match: go green "graders saw all the search evidence" fails until `rubric_db.py stale --regrade` and the regrade).

    bash python/lean/dbc.sh py lean/source_dates.py audit [--json]     # counts the findings that lack a date their text states (visible employers)
    bash python/lean/dbc.sh py lean/source_dates.py fill               # writes them (chunks of 200 employers, a short transaction each)
"""
import datetime
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))

MONTHS = {'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6, 'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12}
MONTH = r'(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?'
PATTERNS = [
    (re.compile(r'\b((?:19|20)\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b'), 'ymd'),
    (re.compile(r'\b(\d{1,2})/(\d{1,2})/((?:19|20)\d{2})\b'), 'mdy'),
    (re.compile(MONTH + r'\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+((?:19|20)\d{2})\b', re.I), 'Mdy'),
    (re.compile(r'\b(\d{1,2})(?:st|nd|rd|th)?\s+' + MONTH + r',?\s+((?:19|20)\d{2})\b', re.I), 'dMy'),
    (re.compile(r'((?:19|20)\d{2})年(\d{1,2})月(\d{1,2})日'), 'ymd'),
]


def _dates_of(text):
    """Every full date a text states (YYYY-MM-DD, valid calendar dates only), with no limit on the day."""
    out = []
    for pattern, order in PATTERNS:
        for m in pattern.finditer(str(text or '')):
            a, b, c = m.group(1), m.group(2), m.group(3)
            try:
                if order == 'ymd':
                    y, mo, d = int(a), int(b), int(c)
                elif order == 'mdy':
                    y, mo, d = (int(c), int(a), int(b)) if int(a) <= 12 else (int(c), int(b), int(a))
                elif order == 'Mdy':
                    y, mo, d = int(c), MONTHS[a[:3].lower()], int(b)
                else:
                    y, mo, d = int(c), MONTHS[b[:3].lower()], int(a)
                out.append(datetime.date(y, mo, d).isoformat())
            except (ValueError, KeyError):
                continue
    return out


def text_date(text, today=None):
    """The latest full date a text states (YYYY-MM-DD), none after today; '' when it states none (EvidenceMeta.textDate)."""
    limit = (today or datetime.date.today()).isoformat()
    latest = ''
    for iso in _dates_of(text):
        if iso <= limit and iso > latest:
            latest = iso
    return latest


def _scan(item, today):
    """(the latest date the finding's text states up to `today`, the earliest date it states AFTER `today`); ('', '') for a finding that already has a well-formed date.
    One pass over the text gives both, so the fill can remember a "no date yet" employer until a date it states comes due (see fill)."""
    if re.match(r'^\d{4}(?:-\d{2})?', str(item.get('date') or '').strip()):      # a well-formed date stays; a malformed one counts as missing
        return '', ''
    excerpt = str(item.get('excerpt') or item.get('passage') or item.get('text') or '')
    if len(excerpt) >= 399 and not excerpt.rstrip().endswith(('.', '!', '?')):      # a stored excerpt is cut at 400 characters: its last word may be a fragment that only looks like a date ("2019-10-09T15:49" cut after the 9)
        excerpt = excerpt.rsplit(None, 1)[0] if len(excerpt.split()) > 1 else ''
    ds = _dates_of(f"{item.get('title') or ''} {excerpt}")
    return max((d for d in ds if d <= today), default=''), min((d for d in ds if d > today), default='')


def inferred(item):
    """The date to give a finding without one, or ''."""
    return _scan(item, datetime.date.today().isoformat())[0]


def _sd_one(key):
    """(items, findings that state a date but carry none, up to 2 examples) for one employer. Runs in a worker process."""
    import evidence as EV
    items = EV.items(key)
    inf = [inferred(x) if isinstance(x, dict) else '' for x in items]      # speed only (optimize go green, 2026-12-03): the date of each finding is read once (it was read twice, each time by all the date patterns over the excerpt)
    n = sum(1 for d in inf if d)
    ex = [{'key': key, 'n': x.get('n'), 'date': d, 'url': str(x.get('url'))[:80]} for x, d in zip(items, inf) if d][:2] if n else []
    return len(items), n, ex


def audit():
    """Chunks of 100 employers, in worker processes, with a 15-minute memory of the clean chunks (chunkmemo.py); the totals are the single-pass ones."""
    import lean_db as L
    import chunkmemo as CM
    import os
    G = L.visible_grades()
    res, st = CM.run('source_dates', sorted(G), _sd_one, lambda r: r, lambda x: x[1] == 0, max(1, min(8, (os.cpu_count() or 4) - 2)), [__file__], epoch_skip=('item_ratings', 'not_fileable'), per_key=True, key_of=lambda r: r, reach=(__file__, ['_sd_one'], 'source_dates'))
    employers, findings, total, examples = 0, 0, 0, []
    for count, n, ex in res:
        total += count
        if n:
            employers += 1
            findings += n
            if len(examples) < 10:
                examples += ex
    return {'visibleEmployers': len(G), 'findings': total, 'findingsMissingDate': findings, 'employersAffected': employers, 'examples': examples, 'chunks': st}


def _fill_list(raw):
    """(new JSON text, number of findings dated) for a JSON list of findings; unchanged text when none."""
    text, n, _ = _fill_list3(raw)
    return text, n


def _fill_list3(raw, today=None):
    """_fill_list plus the earliest date a finding's text states AFTER today ('' when none): an employer with no date to fill keeps its memo entry until that date comes due (optimize go green, 2026-12-08: the memo was keyed by today's date, so every day's first fill re-read and re-parsed all ~1.5 GB of stored results)."""
    try:
        items = json.loads(raw or '[]')
    except ValueError:
        return raw, 0, ''
    t = today or datetime.date.today().isoformat()
    n = 0
    later = ''
    for x in items if isinstance(items, list) else []:
        if isinstance(x, dict):
            d, f = _scan(x, t)
            if d:
                x['date'] = d
                x['datedFromText'] = True
                n += 1
            elif f and (not later or f < later):
                later = f
    return (json.dumps(items, ensure_ascii=False) if n else raw), n, later


def _fill_code_hash():
    """Hash of everything that decides a finding's date: the date patterns, the month table and the code of the date reader, inferred and the fill itself. Today's date is NOT part of it: a memo entry carries the day it is valid until (the first later date its text states)."""
    import hashlib
    import inspect
    h = hashlib.sha256()
    for part in (repr([(p.pattern, p.flags, o) for p, o in PATTERNS]), repr(sorted(MONTHS.items())), MONTH, inspect.getsource(_dates_of), inspect.getsource(text_date), inspect.getsource(_scan), inspect.getsource(inferred), inspect.getsource(_fill_list3), inspect.getsource(_fill_list)):
        h.update(part.encode())
    return h.hexdigest()[:16]


FILL_MEMO = HERE / 'scan_cache' / 'source_dates_fill_memo.json'


def fill():
    import hashlib
    import lean_db as L
    db = L.connect()
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    keys = [k for (k,) in db.execute('SELECT key FROM sources UNION SELECT key FROM answers')]
    # speed only (optimize go green, 2026-12-04): an employer whose three blobs and the date code are unchanged since it produced NO update is skipped (only the no-update result is remembered; an employer that produced an update is always recomputed)
    code = _fill_code_hash()
    try:
        memo = json.loads(FILL_MEMO.read_text())
        memo = memo['h'] if memo.get('code') == code else {}
    except (OSError, ValueError, AttributeError, KeyError):
        memo = {}
    newmemo = {}
    skipped = 0
    touched, dated = 0, 0
    today = datetime.date.today().isoformat()      # memo entries are [blob hash, first later date their text states ('' for none)]: valid while that date has not come due
    for start in range(0, len(keys), 200):
        chunk = keys[start:start + 200]
        updates = []      # computed first (no lock held), written below in a short transaction
        for key in chunk:
            row = db.execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
            ans = db.execute('SELECT sources FROM answers WHERE key = ?', (key,)).fetchone()
            cit = sdb.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone()
            hh = hashlib.sha256('\x00'.join(str((b[0] if b else None)) for b in (row, ans, cit)).encode('utf-8', 'replace')).hexdigest()[:16]
            m = memo.get(key)
            if isinstance(m, list) and len(m) == 2 and m[0] == hh and (not m[1] or today < m[1]):
                newmemo[key] = m
                skipped += 1
                continue
            r2, n1, f1 = _fill_list3(row[0] if row else None, today)
            a2, n2, f2 = _fill_list3(ans[0] if ans else None, today)
            c2, n3, f3 = _fill_list3(cit[0] if cit else None, today)
            if not (n1 or n2 or n3):
                newmemo[key] = [hh, min((f for f in (f1, f2, f3) if f), default='')]
            if n1 or n2 or n3:
                updates.append((key, r2 if n1 else None, a2 if n2 else None, c2 if n3 else None, max(n1, n2, n3)))
        for key, r2, a2, c2, n in updates:      # the two databases are written one AFTER the other, each in a short transaction (never holding one write lock while waiting for the other: that made filings wait out the 120 s busy timeout, the step 1 lock-hold failure)
            if r2 is not None:
                db.execute('UPDATE sources SET results = ? WHERE key = ?', (r2, key))
            if a2 is not None:
                db.execute('UPDATE answers SET sources = ? WHERE key = ?', (a2, key))
        db.commit()
        for key, r2, a2, c2, n in updates:
            if c2 is not None:
                sdb.execute('UPDATE employer_citations SET sources_json = ?, updated_at_ms = ? WHERE employer_key = ?', (c2, int(time.time() * 1000), key))
            touched += 1
            dated += n
        sdb.commit()
        print(f'{min(start + 200, len(keys))}/{len(keys)} employers read, {touched} changed, {dated} findings dated', flush=True)
    try:
        FILL_MEMO.write_text(json.dumps({'code': code, 'h': newmemo}))
    except OSError:
        pass
    print(f'({skipped} unchanged employers skipped by the memo)')
    print(f'done: {touched} employers changed, {dated} findings dated. Their evidence digests changed, so their grades are stale: run rubric/rubric_db.py stale --regrade (after the cite_tail pass).')


def fill_scorecards():
    """Employers whose evidence is the older scorecard JSON in the server database (no lean rows, no employer_citations): the same fill on its `sources`."""
    import lean_db as L
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    have = {k for (k,) in sdb.execute('SELECT employer_key FROM employer_citations')}
    changed, dated, batch = 0, 0, []
    for key, js in list(sdb.execute('SELECT employer_key, sources_json FROM employer_citations')):      # citations of employers with no lean rows (older pipelines)
        new, n = _fill_list(js)
        if n:
            sdb.execute('UPDATE employer_citations SET sources_json = ?, updated_at_ms = ? WHERE employer_key = ?', (new, int(time.time() * 1000), key))
            changed += 1
            dated += n
            if changed % 100 == 0:      # a short transaction: the write lock is never held across the whole run (filings waited out the 120 s busy timeout)
                sdb.commit()
    for key, js in sdb.execute("SELECT employer_key, scorecard_json FROM scraped_employer_cache WHERE scorecard_json IS NOT NULL AND scorecard_json LIKE '%\"sources\"%'"):
        if key in have:
            continue
        try:
            card = json.loads(js)
        except ValueError:
            continue
        new, n = _fill_list(json.dumps(card.get('sources', [])))
        if n:
            card['sources'] = json.loads(new)
            batch.append((json.dumps(card, ensure_ascii=False), int(time.time() * 1000), key))
            changed += 1
            dated += n
    for i, (js, ms, key) in enumerate(batch, 1):
        sdb.execute('UPDATE scraped_employer_cache SET scorecard_json = ?, updated_at_ms = ? WHERE employer_key = ?', (js, ms, key))
        if i % 100 == 0:
            sdb.commit()
    sdb.commit()
    print(f'scorecard JSON: {changed} employers changed, {dated} findings dated')


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        r = audit()
        print(json.dumps(r))
    elif a[:1] == ['probe']:
        import evidence as EV
        for x in EV.items(a[1].replace('~', ' ')):
            if inferred(x):
                print(json.dumps({'n': x.get('n'), 'date': x.get('date'), 'inferred': inferred(x), 'keys': sorted(x), 'excerptLen': len(str(x.get('excerpt') or ''))}))
    elif a[:1] == ['probe2']:
        import lean_db as L
        sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
        k = a[1].replace('~', ' ')
        js = sdb.execute('SELECT scorecard_json FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone()[0]
        card = json.loads(js)
        new, n = _fill_list(json.dumps(card.get('sources', [])))
        x79 = next((x for x in card.get('sources', []) if x.get('n') == 79), {})
        print('item79', json.dumps({'date': x79.get('date'), 'inferred': inferred(x79), 'title': text_date(x79.get('title')), 'excerpt': text_date(x79.get('excerpt')), 'excerpt400': text_date(str(x79.get('excerpt'))[:400]), 'tail': str(x79.get('excerpt'))[380:500]}))
        print('scorecard sources', len(card.get('sources', [])), 'dated now', n, 'in have', bool(sdb.execute('SELECT 1 FROM employer_citations WHERE employer_key = ?', (k,)).fetchone()), 'like', bool(sdb.execute("SELECT 1 FROM scraped_employer_cache WHERE employer_key = ? AND scorecard_json LIKE '%\"sources\"%'", (k,)).fetchone()))
    elif a[:1] == ['fill']:
        fill()
        fill_scorecards()
    else:
        print(__doc__)
