"""More facts for employers whose stored sources cannot support their summaries' length floors (the owner, 2026-11-08: "parallel added. Make some more
searches to fix those employers").

The rewrite pool (negatives.py) can only cite what the employer's stored sources hold, and a worker was shown just SHOWN (16) of the results of the
employer's 20 searches. For each employer still under a floor this tool

  1. reads ALL the results of its cached searches (free),
  2. runs the topics it has not been searched on yet (25 topics, search_topics.json) and a few extra queries (EXTRA), up to MAX_SEARCHES, the
     same Parallel requests every lean search is (search_first, counted in agent/spend.jsonl, tied to the employer in the search database),
  3. appends the results that are not stored yet as NEW numbered sources (n continues after the highest stored n; no citation is renumbered),
     writing employer_citations and the lean sources table. Dead links (summary_link_checks) are never added.

    python3 python/lean/morefacts.py status
    python3 python/lean/morefacts.py run [--limit N] [--workers 6] [--no-search]     # --no-search: only the free step 1
Afterwards the rewrite pool (lean_negatives.js) sees the new sources (its sheets list the not-yet-cited ones first).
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
os.environ['AGENT_SPEND_CAP_USD'] = '1000'      # the owner, 2026-11-22 (popup): the search spend cap is $1,000 (the $500 default was spent); set before lean_db is imported
sys.path.insert(0, str(HERE))
import lean_db as L  # noqa: E402
import negatives as N  # noqa: E402
import cleanup as C  # noqa: E402

EXTRA = [
    ('wikipedia encyclopedia', 'a general description of the organization'),
    ('crunchbase company profile funding', 'its funding, size and what it sells'),
    ('LinkedIn company page employees', 'its size and what it does'),
    ('careers jobs hiring about the team', 'what working there involves'),
    ('press release announces', 'recent announcements'),
    ('customers case study partners', 'who it serves and works with'),
    ('founder story history mission statement', 'its history and mission'),
    ('locations offices facilities', 'where it operates'),
    ('services programs offered', 'what it provides'),
    ('industry association member accredited licensed', 'its standing in its field'),
    ('news article interview', 'coverage of the organization'),
    ('review rating customers clients', 'how the people it serves rate it'),
]
PER_EMPLOYER_NEW = 24      # at most this many new sources are appended
DDL = 'CREATE TABLE IF NOT EXISTS morefacts_log (key TEXT PRIMARY KEY, at REAL, searched INTEGER, added INTEGER, total INTEGER)'


def log_db():
    db = L.connect()
    db.execute(DDL)
    return db


def stuck_keys():
    p = N.plan()
    return sorted(k for k, info in p.items() if any(w < N.floor_of(f) for f, (_k, _r, w) in info.items()))


SKIPPED = [0]


def _is_network_error(error):
    import requests
    return isinstance(error, (requests.ReadTimeout, requests.ConnectTimeout, requests.ConnectionError))


def one_query(key, name, q, what, how='lean', full=None):
    sf, cache = L._cache()
    objective = f'Find facts about {name}: {what}.'
    full = full or f'{name} {q}'
    cached = cache.get(sf.cache_key(L.PROVIDER, [full], objective, 500)) is not None
    net_tries = 0
    for attempt in range(8):
        if not cached:
            L._pace()
        try:
            rows = []
            for _q, got, cost, cached in sf.search(L.PROVIDER, [full], objective, cache, one_request=True, employer=key, how=how):
                rows.extend(got)
            return rows
        except Exception as error:
            msg = str(error)
            if _is_network_error(error):      # a read / connect timeout or a dropped connection: 3 tries (2 s, then 6 s), then the query is skipped and counted, never fatal
                net_tries += 1
                if net_tries >= 3:
                    SKIPPED[0] += 1
                    print(f'  query skipped after 3 network failures: {key}: {msg[:100]}', flush=True)
                    return []
                time.sleep(2 if net_tries == 1 else 6)
                continue
            if '429' in msg or 'rate limit' in msg.lower():
                L._pace(hit=True)
                time.sleep(min(12, 2 * (attempt + 1)))
                continue
            raise
    return []


def lean_search_keys(key):
    """The cache keys of the searches the search database ties to this employer with how = 'lean' (the count go green's floor rule and search cap use)."""
    db = sqlite3.connect(f'file:{HERE.parent / "search_db" / "searches.sqlite"}?mode=ro', uri=True, timeout=60)
    try:
        return {ck for (ck,) in db.execute("SELECT DISTINCT cache_key FROM employer_searches WHERE how = 'lean' AND employer = ?", (key,))}
    finally:
        db.close()


def new_searches(key, name):
    """Runs the topics and extra queries the employer does not have yet; returns (rows per search, number run)."""
    import search_first as sf
    have = lean_search_keys(key)      # only the employer's LEAN-tagged searches count as done (go green's floor rule counts lean searches only): a topic an older pipeline already searched under another tag runs again here, free from the cache, and is recorded as a lean search
    want = [(q, what) for q, what in L.TOPICS]      # the extra queries are common topics now (search_topics.json)
    todo = []
    for q, what in want:
        if sf.cache_key(L.PROVIDER, [f'{name} {q}'], f'Find facts about {name}: {what}.', 500) not in have:
            todo.append((q, what))
    room = max(0, L.MAX_SEARCHES - len(have))
    todo = todo[:room]
    out = []
    for q, what in todo:
        try:
            out.append(one_query(key, name, q, what))
        except Exception as error:
            msg = str(error)
            if L.BUDGET_ERROR.search(msg) and 'budget' not in msg.lower():
                L.STOP_FILE.write_text(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {msg[:200]}\n')
            raise
    return out, len(todo)


def merge(key, sdb, extra_rows, dead, only=None):
    """Appends the not-yet-stored results (all cached searches + the new ones) as new sources; returns how many were added."""
    stored, _ = N.F.live_sources_of(sdb, key)
    have_urls = {a.get('url') for a in stored}
    full, _kind = N.F.sources_of(sdb, key)      # 2026-12-04: the new numbers continue above EVERY number the employer has ever had (the whole stored list, the invalid ones the writers do not see, and the lean stored results), never above the live subset only: the live subset's top was lower, so new sources reused numbers (24 duplicates for 'life long healthcare clinic', 270 widened employers), which made a summary's [n] ambiguous
    _ldb = L.connect()
    try:
        _lrow = _ldb.execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
    finally:
        _ldb.close()
    _lean = json.loads(_lrow[0]) if _lrow and _lrow[0] else []
    top = max([int(a.get('n') or 0) for a in list(stored) + list(full) + list(_lean) if isinstance(a, dict)] or [0])
    per_search = ([rows for _, rows in L.saved_searches(key, 100)] + extra_rows) if only is None else [[r for r in rows if only.search(str(r.get('url') or ''))] for rows in extra_rows]      # only = a url filter: just those results of the extra searches (review-site pages)
    seen, fresh = set(have_urls), []
    depth = 0
    while len(fresh) < PER_EMPLOYER_NEW and depth < 12:
        for rows in per_search:
            if depth < len(rows):
                r = rows[depth]
                u = r.get('url')
                if u and u not in seen and u not in dead and (r.get('text') or r.get('title')):
                    seen.add(u)
                    fresh.append(r)
                    if len(fresh) >= PER_EMPLOYER_NEW:
                        break
        depth += 1
    import vet as _VS      # admission vetting of new sources (the owner, 2026-11-16): a valid url without tracking parameters, not already stored, readable; a date the text states is filled in
    fresh, _rej, _fx = _VS.admit_sources(key, [dict(r) for r in fresh], have_urls)
    if not fresh:
        return 0
    add = [{'n': top + i + 1, 'url': r['url'], 'title': r.get('title') or '', 'date': (r.get('date') or '')[:10],
            'excerpt': re.sub(r'\s+', ' ', r.get('text') or '')[:400]} for i, r in enumerate(fresh)]
    shaped = L.evidence_sources(json.dumps(add))
    _nums = [int(x.get('n') or 0) for x in shaped]      # only the NEW numbers are judged (an older list may hold duplicates already: reported, not blocked)
    _old = {int(x.get('n') or 0) for x in list(stored) + list(full) + list(_lean) if isinstance(x, dict)}
    if len(set(_nums)) != len(_nums) or any(n <= top for n in _nums) or set(_nums) & _old:      # safeguard: never write duplicate source numbers; abort this employer with a message
        raise RuntimeError(f'morefacts: duplicate source numbers for {key!r}; nothing written')
    with sdb:
        cur = sdb.execute('UPDATE employer_citations SET sources_json = ?, updated_at_ms = ? WHERE employer_key = ?',
                          (json.dumps(stored + shaped, ensure_ascii=False), int(time.time() * 1000), key))
        if cur.rowcount == 0:      # 2026-12-01: an employer with NO citation list (its sources lived in the scorecard JSON) kept none, so the new pages entered the evidence but no writer could cite them and the site could not show them (go green asked for their ratings): create the list from ALL its current sources plus the new ones
            all_, _k = N.F.sources_of(sdb, key)
            sdb.execute('INSERT OR REPLACE INTO employer_citations (employer_key, sources_json, updated_at_ms) VALUES (?,?,?)', (key, json.dumps(list(all_) + shaped, ensure_ascii=False), int(time.time() * 1000)))
    db = L.connect()
    with db:
        row = db.execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
        if row:
            _cur = json.loads(row[0])
            _urls = {x.get('url') for x in _cur if isinstance(x, dict)}
            _new = [x for x in add if x['url'] not in _urls]      # idempotent: a retried merge never appends the same results twice
            if _new:
                db.execute('UPDATE sources SET results = ? WHERE key = ?', (json.dumps(_cur + _new), key))
    return len(add)


def work(key, do_search):
    facts = L.employer_facts([key])
    name = facts[key][0] if key in facts else key
    searched, rows = 0, []
    if do_search:
        rows, searched = new_searches(key, name)
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    try:
        dead = set(C.dead_urls(sdb))
    except Exception:
        dead = set()
    added = 0
    for _try in range(4):      # the server database can be busy for a while under many writers: wait and try again, never lose the searches already paid for
        try:
            added = merge(key, sdb, rows, dead)
            break
        except sqlite3.OperationalError:
            time.sleep(20)
        except RuntimeError as _e:      # the duplicate-number safeguard: this employer is skipped (nothing written), the run goes on
            print(str(_e), flush=True)
            break
    total = len(N.F.live_sources_of(sdb, key)[0])
    sdb.close()
    db = log_db()
    with db:
        db.execute('INSERT OR REPLACE INTO morefacts_log (key, at, searched, added, total) VALUES (?,?,?,?,?)', (key, time.time(), searched, added, total))
    return key, searched, added


def run(limit=None, workers=6, do_search=True, keys_file=None):
    if keys_file:      # an explicit list (the owner's popup, 2026-11-14): searched whether or not it was widened before
        keys = json.loads(Path(keys_file).read_text())[:limit] if limit else json.loads(Path(keys_file).read_text())
    else:
        keys = stuck_keys()
        done = {k for (k,) in log_db().execute('SELECT key FROM morefacts_log')}
        keys = [k for k in keys if k not in done][:limit] if limit else [k for k in keys if k not in done]
    print(f'{len(keys)} employers to widen', flush=True)
    n, s, a = 0, 0, 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for key, searched, added in pool.map(lambda k: work(k, do_search), keys):
            n += 1; s += searched; a += added
            if n % 10 == 0:
                print(f'{n}/{len(keys)} employers, {s} searches, {a} sources added', flush=True)
    print(f'done: {n} employers, {s} new searches, {a} sources added, {SKIPPED[0]} queries skipped after network failures')
    if a:      # the owner, 2026-11-15: adding searches nags to fill in their comparisons
        print('FOLLOW-UP nag: new searches or sources were just added. Run the healthy-search checks BEFORE green flags them: (1) at least 20 and at most 40 lean searches per employer (GREEN_MAX_SEARCHES, LEAN_MAX_SEARCHES); '
              '(2) `python3 python/lean/source_cache.py fetch` (the page of every new result), then `source_cache.py verdicts` (compare each page with its snippet); (3) `python3 python/lean/source_validity.py sync` and '
              '`python3 python/lean/link_check.py --scope results` (throw out broken or changed links); (4) read the new sources: one about another entity with a similar name is the usual failure; (5) the writers (negatives, serious, '
              'whatitdoes, cleanup) can now cite them, and every employer whose summary changes needs the rewrite follow-ups: all rewrite rules against the new text, citations (cite_tail.py), a re-score (rubric_db.py stale --regrade, then the re-balance), '
              'a lawsuit re-check and the hide judge.')


def status():
    db = log_db()
    n, s, a = db.execute('SELECT count(*), coalesce(sum(searched),0), coalesce(sum(added),0) FROM morefacts_log').fetchone()
    print(json.dumps({'widened': n, 'newSearches': s, 'sourcesAdded': a, 'stillUnderAFloor': len(stuck_keys())}))


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['status']:
        status()
    elif a[:1] == ['backcite']:      # backcite KEY~WITH~TILDES ...: one-shot: creates the missing citation list of an employer from its current sources plus the stored search results it does not hold (only when it has NO list)
        _s = sqlite3.connect(str(L.SERVER_DB), timeout=120)
        _db = L.connect()
        for _k in [x.replace('~', ' ') for x in a[1:]]:
            if _s.execute('SELECT 1 FROM employer_citations WHERE employer_key = ?', (_k,)).fetchone():
                print(_k, 'already has a list')
                continue
            _all = list(N.F.sources_of(_s, _k)[0])
            _have = {int(x.get('n') or 0) for x in _all}
            _row = _db.execute('SELECT results FROM sources WHERE key = ?', (_k,)).fetchone()
            _add = [x for x in L.evidence_sources(_row[0] if _row else '[]') if int(x['n']) not in _have]
            with _s:
                _s.execute('INSERT INTO employer_citations (employer_key, sources_json, updated_at_ms) VALUES (?,?,?)', (_k, json.dumps(_all + _add, ensure_ascii=False), int(time.time() * 1000)))
            print(_k, 'list created:', len(_all), 'sources plus', len(_add), 'new')
    elif a[:1] == ['run']:
        run(int(a[a.index('--limit') + 1]) if '--limit' in a else None, int(a[a.index('--workers') + 1]) if '--workers' in a else 6, '--no-search' not in a, a[a.index('--keys') + 1] if '--keys' in a else None)
    else:
        print(__doc__)
