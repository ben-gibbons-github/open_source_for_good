"""Extra searches for Glassdoor and Indeed pages (the owner, 2026-11-22: "see if you can add some extra searches for glassdoor + indeed pages for each employer that has none (expand the search cap, but just for this)").

For each visible employer whose stored evidence holds no Glassdoor / Indeed page judged to match it, run two searches ("<name> Glassdoor reviews rating", "<name> Indeed company reviews") tagged how = 'reviewsites'
(NOT 'lean': go green's 40-search cap and query-format checks count lean searches only, so this one-purpose widening leaves them untouched). Only the results that are Glassdoor / Indeed pages are appended
as new numbered sources (morefacts.merge with a url filter, admission vetting included). Each employer is searched once (reviewsites_log).

    reviewsites.py plan [--json]        # who qualifies
    reviewsites.py run [--limit N] [--workers 6] [--keys FILE.json]
    reviewsites.py status
After it: the daemon's new-source maintenance (page fetch, verdicts, sync, item judging) as for any new source.
"""
import json
import re
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
import os
os.environ['AGENT_SPEND_CAP_USD'] = '1000'      # the owner, 2026-11-22 (popup): the $500 default cap was spent; this tool may spend up to $1,000 in all (lean_db.py sets the default only when the variable is absent)
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L  # noqa: E402
import morefacts as M  # noqa: E402
import cleanup as C  # noqa: E402
import evidence as E  # noqa: E402

SITE = re.compile(r'https?://[^/]*\b(glassdoor|indeed)\.', re.I)
QUERIES = [('Glassdoor', '{name} Glassdoor reviews rating'), ('Indeed', '{name} Indeed company reviews'), ('Glassdoor', '{name} Glassdoor working at overview employee rating'),
           ('Indeed', '{name} Indeed cmp employee reviews ratings'), ('Glassdoor and Indeed', '{name} employee reviews glassdoor.com indeed.com ratings')]      # the owner, 2026-11-22: five extra searches beyond the cap (REQUIRED = 5)
REQUIRED = 5
DDL = 'CREATE TABLE IF NOT EXISTS reviewsites_log (key TEXT PRIMARY KEY, at REAL, searched INTEGER, added INTEGER)'


def log_db():
    db = L.connect()
    db.execute(DDL)
    return db


def _qols():
    s = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    try:
        return {k: (q or '') for k, q in s.execute('SELECT employer_key, employee_qol_summary FROM scraped_employer_cache')}
    finally:
        s.close()


RATED = re.compile(r'glassdoor|indeed', re.I)


def needing():
    """Visible employers whose QoL summary states no Glassdoor or Indeed rating (the owner, 2026-11-22: they must have done five extra searches for citable Glassdoor / Indeed sources)."""
    q = _qols()
    return [k for k in sorted(L.visible_grades()) if not RATED.search(q.get(k, ''))]


def plan():
    done = {k for (k, n) in log_db().execute('SELECT key, searched FROM reviewsites_log') if n >= REQUIRED}
    extra = [k for k in audit_review_or_searches(keys=True) if k not in done]      # the step 4 rule: no matching review page and fewer than five searches
    return list(dict.fromkeys([k for k in needing() if k not in done] + extra))


def _has_review_page(k):
    return any(SITE.search(str(x.get('url') or '')) for x in E.relevant_items(k))


def audit_review_or_searches(keys=False):
    """The owner, 2026-11-22 (step 4 rule): an employer either has a Glassdoor or Indeed review page in its evidence (one the item judge rated as matching the employer) or has run REQUIRED review-site searches
    (how = reviewsites: they are not lean searches, so the 40-search cap never counts them)."""
    log = dict(log_db().execute('SELECT key, searched FROM reviewsites_log').fetchall())
    # optimize go green (2026-12-02): reading each employer's evidence took 10 s in one process; the same per-employer test now runs in forked workers and the results are merged in the same sorted order
    import multiprocessing as mp
    wanted = [k for k in sorted(L.visible_grades()) if log.get(k, 0) < REQUIRED]
    n = max(1, min(8, (os.cpu_count() or 4) - 2))
    with mp.get_context('fork').Pool(n) as pool:
        found = pool.map(_has_review_page, wanted, chunksize=max(1, len(wanted) // (n * 8)))
    short = [k for k, ok in zip(wanted, found) if not ok]
    has = sum(1 for ok in found if ok)
    if keys:
        return short
    return {'visible': len(L.visible_grades()), 'hasReview': has, 'short': len(short), 'required': REQUIRED, 'examples': [f'{k}: no matching Glassdoor / Indeed page and {log.get(k, 0)} of {REQUIRED} review-site searches' for k in short[:8]]}


def audit():
    """What go green step 6 reads: employers with no Glassdoor / Indeed rating in the QoL summary that have not yet run REQUIRED review-site searches."""
    need = needing()
    log = dict(log_db().execute('SELECT key, searched FROM reviewsites_log').fetchall())
    short = [k for k in need if log.get(k, 0) < REQUIRED]
    return {'visible': len(L.visible_grades()), 'unrated': len(need), 'short': len(short), 'required': REQUIRED, 'examples': [f"{k}: {log.get(k, 0)} of {REQUIRED} review-site searches" for k in short[:8]]}


DEADLINE = [0.0]      # a run stops taking new employers at this time (a daemon call ends after about 15 minutes; a child must end by itself, never outlive its call)


def work(key):
    if DEADLINE[0] and time.time() > DEADLINE[0]:
        return key, 0, 0
    _pre = log_db().execute('SELECT searched FROM reviewsites_log WHERE key = ?', (key,)).fetchone()
    if _pre and _pre[0] >= REQUIRED:
        return key, 0, 0      # the other run already finished this employer
    facts = L.employer_facts([key])
    name = facts[key][0] if key in facts else key
    rows = []
    n = 0
    prev = log_db().execute('SELECT searched FROM reviewsites_log WHERE key = ?', (key,)).fetchone()
    start = min(prev[0], REQUIRED) if prev else 0      # the queries already run for this employer are cached and tied to it: only the missing ones run
    n = start
    for site, q in QUERIES[start:]:
        try:
            rows.append(M.one_query(key, name, '', f'its {site} company reviews page', how='reviewsites', full=q.format(name=name)))
            n += 1
        except Exception as error:
            msg = str(error)
            if L.BUDGET_ERROR.search(msg) and 'budget' not in msg.lower():
                L.STOP_FILE.write_text(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {msg[:200]}\n')
            raise
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    try:
        dead = set(C.dead_urls(sdb))
    except Exception:
        dead = set()
    added = 0
    for _try in range(4):
        try:
            added = M.merge(key, sdb, rows, dead, only=SITE)
            break
        except sqlite3.OperationalError:
            time.sleep(20)
    sdb.close()
    db = log_db()
    with db:
        db.execute('INSERT OR REPLACE INTO reviewsites_log VALUES (?,?,?,?)', (key, time.time(), n, added))
    return key, n, added


def run(limit=None, workers=6, keys_file=None, reverse=False, offset=0):
    DEADLINE[0] = time.time() + 12 * 60
    keys = json.loads(Path(keys_file).read_text()) if keys_file else plan()
    if offset:      # a run that starts part-way down the list (several runs share the work; each re-checks the log before every employer)
        keys = keys[offset:] + keys[:offset]
    if reverse:      # a second run from the other end of the list (two runs meet in the middle; an employer finished by one is skipped by the other only at its next plan, so each run re-checks the log before every employer)
        keys = keys[::-1]
    keys = keys[:limit] if limit else keys
    print(f'{len(keys)} employers to search', flush=True)
    n = s = a = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for _k, searched, added in pool.map(work, keys):
            n += 1
            s += searched
            a += added
            if n % 20 == 0:
                print(f'{n}/{len(keys)} employers, {s} searches, {a} review pages added', flush=True)
    print(f'done: {n} employers, {s} searches, {a} review pages added')


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['plan']:
        p = plan()
        print(json.dumps({'employers': len(p), 'sample': p[:10]}))
    elif a[:1] == ['audit5']:
        print(json.dumps(audit_review_or_searches()))
    elif a[:1] == ['audit']:
        print(json.dumps(audit()))
    elif a[:1] == ['run']:
        run(int(a[a.index('--limit') + 1]) if '--limit' in a else None, int(a[a.index('--workers') + 1]) if '--workers' in a else 6, a[a.index('--keys') + 1] if '--keys' in a else None, '--reverse' in a, int(a[a.index('--offset') + 1]) if '--offset' in a else 0)
    elif a[:1] == ['status']:
        n, s, ad = log_db().execute('SELECT count(*), coalesce(sum(searched),0), coalesce(sum(added),0) FROM reviewsites_log').fetchone()
        print(json.dumps({'employers': n, 'searches': s, 'pagesAdded': ad}))
    else:
        print(__doc__)
