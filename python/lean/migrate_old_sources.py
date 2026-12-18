"""Moves the older pipelines' search results into the lean database (the owner, 2026-11-19: "move the older search results into the new lean database, so they are immediately flagged by the go green script"; popup answer: everything, with the full page fetch).

An employer with a summary but no lean results (no row in lean `sources`, no lean `answers` row) keeps its sources in the server database (employer_citations.sources_json, else scorecard_json.sources). They are copied as they are, keeping their numbers n (the summaries cite those numbers), into lean `sources` (key, results JSON), so that every go green check and every pool that reads the lean results (item judge, page cache, link check, source validity, coverage) sees them from now on.

    bash python/lean/dbc.sh py lean/migrate_old_sources.py run [--limit N]     # migrate up to N employers (default 400); prints how many are left
    bash python/lean/dbc.sh py lean/migrate_old_sources.py status
    bash python/lean/dbc.sh py lean/migrate_old_sources.py audit                  # go green step 3: the migration is complete (read-only)
    bash python/lean/dbc.sh py lean/migrate_old_sources.py merge [--apply]        # adds the older results a lean row lacks (the owner, 2026-11-19: close the gap, everything in the lean database)
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L

KEEP = ('n', 'url', 'title', 'domain', 'date', 'excerpt', 'passage')
EXCERPT = 1500      # a source's excerpt is kept up to this many characters (the older reader trimmed to 400)


def _targets(c, s, limit=None):
    have = {k for (k,) in c.execute('SELECT key FROM sources')} | {k for (k,) in c.execute('SELECT key FROM answers')}
    out = []
    for (k,) in s.execute("SELECT employer_key FROM scraped_employer_cache WHERE (length(ai_summary) > 0 OR length(employee_qol_summary) > 0 OR length(ai_impact_summary) > 0) AND scorecard_json IS NOT NULL AND length(scorecard_json) > 2 ORDER BY employer_key"):
        if k not in have:
            out.append(k)
            if limit and len(out) >= limit:
                break
    return out


def _old_sources(s, key):
    r = s.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone()
    out = json.loads(r[0]) if r and r[0] else []
    if not out:
        j = s.execute('SELECT scorecard_json FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        out = (json.loads(j[0]).get('sources', []) if j and j[0] else [])
    res = []
    for x in out:
        if not isinstance(x, dict) or not x.get('url') or not int(x.get('n') or 0):
            continue
        y = {k: x.get(k) for k in KEEP if x.get(k) is not None}
        for f in ('excerpt', 'passage'):
            if isinstance(y.get(f), str) and len(y[f]) > EXCERPT:
                y[f] = y[f][:EXCERPT]
        res.append(y)
    return res


def _old_nourl_numbers(s, key):
    """Numbers of the older sources that have no url (a blanked link): the first migration left them out on purpose, so a summary may still cite one."""
    r = s.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone()
    out = json.loads(r[0]) if r and r[0] else []
    if not out:
        j = s.execute('SELECT scorecard_json FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        out = (json.loads(j[0]).get('sources', []) if j and j[0] else [])
    return {int(x.get('n') or 0) for x in out if isinstance(x, dict) and not x.get('url')}


def run(limit=400):
    c = L.connect()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    todo = _targets(c, s)
    moved = items = 0
    t0 = time.time()
    batch = []
    for key in todo[:limit]:
        res = _old_sources(s, key)
        if not res:
            continue
        batch.append((key, json.dumps(res)))
        items += len(res)
        moved += 1
        if len(batch) >= 50:
            _flush(c, batch)
            batch = []
        if time.time() - t0 > 240:
            break
    _flush(c, batch)
    s.close()
    left = len(todo) - moved
    print(json.dumps({'employersMoved': moved, 'resultsMoved': items, 'employersLeft': max(0, left), 'seconds': round(time.time() - t0, 1)}))


def _flush(c, batch):
    if not batch:
        return
    for attempt in range(8):
        try:
            c.executemany('INSERT OR IGNORE INTO sources (key, results) VALUES (?, ?)', batch)
            c.commit()
            return
        except sqlite3.OperationalError:
            c.rollback()
            time.sleep(2 + attempt)
    raise SystemExit('the lean database stayed locked: nothing moved for this batch')


def ensure_cited(key, numbers, sdb=None):
    """2026-12-05 (pipeline flaw): a summary could be stored citing an older result that has no lean source row yet, and go green step 2 failed on it afterwards. At admission every cited number the lean row
    lacks gets its older result copied in (what `merge --apply` does, for one employer). Returns how many were added."""
    c = L.connect()
    row = c.execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
    if not row:
        return 0
    cur = json.loads(row[0])
    have = {int(x.get('n') or 0) for x in cur if isinstance(x, dict)}
    missing = {int(n) for n in numbers} - have
    if not missing:
        return 0
    own = sdb is None
    s = sdb or sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
    extra = [x for x in _old_sources(s, key) if int(x['n']) in missing]
    if own:
        s.close()
    if extra:
        c.execute('UPDATE sources SET results = ? WHERE key = ?', (json.dumps(cur + extra), key))
        c.commit()
    return len(extra)


def merge(apply=False):
    """For every employer with a lean sources row, adds each older result whose number n the row lacks and whose url it does not already hold (the first migration only copied employers with no lean row). Numbers are kept, so no citation changes."""
    c = L.connect()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    lean = {}
    for k, r in c.execute('SELECT key, results FROM sources'):
        try:
            lean[k] = json.loads(r)
        except ValueError:
            lean[k] = []
    changed = added = 0
    batch = []
    import re
    cited = {}
    for k_, a_, i_, q_ in s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        cited[k_] = {int(x) for t in (a_, i_, q_) for g in L.CITATION.findall(t or '') for x in re.findall(r'\d+', g)}
    for key, cur in lean.items():
        old = _old_sources(s, key)
        have_n = {int(x.get('n') or 0) for x in cur if isinstance(x, dict)}
        have_u = {str(x.get('url') or '') for x in cur if isinstance(x, dict)}
        extra = []
        top = max(have_n | {int(x['n']) for x in old} | {0})
        for x in old:
            if str(x.get('url') or '') in have_u:
                continue
            if int(x['n']) in have_n:      # the number holds another url (the employer was searched again): the older result keeps no citation, so it gets a fresh number
                top += 1
                x = dict(x, n=top)
            extra.append(x)
        have_now = have_n | {int(x['n']) for x in extra}
        for x in old:      # a number the summaries cite that the row lacks gets its older source back under that number (the row was rebuilt by a later search that numbered its results again, so the sentence's citation pointed nowhere)
            if int(x['n']) in cited.get(key, ()) and int(x['n']) not in have_now:
                extra.append(x)
                have_now.add(int(x['n']))
        if extra:
            changed += 1
            added += len(extra)
            batch.append((json.dumps(cur + extra), key))
    s.close()
    if apply:
        for i in range(0, len(batch), 100):
            for attempt in range(8):
                try:
                    c.executemany('UPDATE sources SET results = ? WHERE key = ?', batch[i:i + 100])
                    c.commit()
                    break
                except sqlite3.OperationalError:
                    c.rollback()
                    time.sleep(2 + attempt)
            else:
                raise SystemExit('the lean database stayed locked: nothing more merged')
    print(json.dumps({'employersChanged': changed, 'resultsAdded': added, 'applied': apply}))


_DB = {}


def _mig_one(row):
    """One employer's part of the audit (runs in a worker process): (rows seen, no lean row, empty lean row, [older results missing], [cited numbers absent], [cited older sources without a url], older results)."""
    import re
    if 'lean' not in _DB:
        _DB['lean'] = L.connect()
        _DB['srv'] = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    key, a, i, q = row[:4]
    old = _old_sources(_DB['srv'], key)
    cites = {int(x) for t in (a, i, q) for g in L.CITATION.findall(t or '') for x in re.findall(r'\d+', g)}
    if not old and not cites:
        return (0, 0, 0, [], [], [], 0)
    r = _DB['lean'].execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
    if r is None:
        return (1, 1, 0, [], [], [], len(old))
    try:
        cur = json.loads(r[0])
    except ValueError:
        cur = []
    urls = {str(x.get('url') or '') for x in cur if isinstance(x, dict)}
    have = {int(x.get('n') or 0) for x in cur if isinstance(x, dict)}
    missing = [f'{key} [{int(x["n"])}]' for x in old if str(x.get('url') or '') not in urls]
    absent = [n for n in cites if n not in have]
    nourl, uncited = [], []
    if absent:
        nu = _old_nourl_numbers(_DB['srv'], key)
        for n in absent:
            (nourl if n in nu else uncited).append(f'{key} [{n}]')
    return (1, 0, 0 if cur else 1, missing, uncited, nourl, len(old))


# the size of a big column for a chunk hash: octet_length reads only the size from the row header; length() decodes the whole text (33 s against 1.3 s over scorecard_json, measured 2026-12-02)
SIZE = 'octet_length' if sqlite3.sqlite_version_info >= (3, 43) else 'length'


def audit(examples=8):
    """Go green step 3 (the owner, 2026-11-19: tests that verify the completeness of the migration). For every visible employer with a summary: (1) it has a lean sources row with results; (2) every older result that has a url is in that row (its url held under any number); (3) every number its summaries cite exists in the row, unless the older source had no url (a blanked link the first migration left out on purpose; counted apart). Read-only; chunks of 100 employers in worker processes with the chunk memory (chunkmemo.py)."""
    import os
    import chunkmemo as CM
    vis = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    lens = {r[0]: (r[1], r[2]) for r in s.execute(f'SELECT employer_key, {SIZE}(sources_json), 0 FROM employer_citations')}
    rows = []
    for key, a, i, q, sl in s.execute(f'SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary, {SIZE}(scorecard_json) FROM scraped_employer_cache WHERE length(ai_summary) > 0 OR length(ai_impact_summary) > 0 OR length(employee_qol_summary) > 0').fetchall():
        if key in vis:
            rows.append((key, a, i, q, sl, lens.get(key, (0, 0))[0]))
    s.close()
    c = L.connect()
    ll = dict(c.execute(f'SELECT key, {SIZE}(results) FROM sources').fetchall())
    rows = [r + (ll.get(r[0], -1),) for r in rows]
    res, st = CM.run('migration_complete', rows, _mig_one, lambda r: '|'.join(str(x) for x in r), lambda x: not x[2] and not x[1] and not x[3] and not x[4], max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], use_epoch=False, reach=(__file__, ['_mig_one'], 'migration_complete'))
    no_row = empty = olds = employers = 0
    missing, uncited, nourl = [], [], []
    for e, nr, em, mi, un, nu, o in res:
        employers += e
        no_row += nr
        empty += em
        missing += mi
        uncited += un
        nourl += nu
        olds += o
    ex = [f'older result missing: {x}' for x in missing[:examples]] + [f'cited number absent: {x}' for x in uncited[:examples]] + ([f'{no_row} employers have no lean row'] if no_row else []) + ([f'{empty} lean rows are empty'] if empty else [])
    print(json.dumps({'employers': employers, 'olderResults': olds, 'noLeanRow': no_row, 'emptyRow': empty, 'missingResults': len(missing), 'citedNumbersAbsent': len(uncited), 'citedOlderSourcesWithoutUrl': len(nourl), 'examples': ex[:16], 'chunks': st}))


def status():
    c = L.connect()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    print(json.dumps({'employersWithoutLeanResults': len(_targets(c, s)), 'leanSourcesRows': c.execute('SELECT COUNT(*) FROM sources').fetchone()[0]}))


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['run']:
        run(int(a[a.index('--limit') + 1]) if '--limit' in a else 400)
    elif a[:1] == ['audit']:
        audit()
    elif a[:1] == ['merge']:
        merge('--apply' in a)
    elif a[:1] == ['status']:
        status()
    else:
        print(__doc__)
