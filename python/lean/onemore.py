"""Brings named employers to the search cap (the owner, 2026-11-14 popup: "you can search more, and if you still don't find anything, it auto exempts").

    bash python/lean/dbc.sh py lean/onemore.py run KEYS_FILE.json     # a JSON list of employer keys

An employer whose topics are all searched but whose lean searches stand under the cap (40) runs extra generic queries, one at a time, until it reaches the cap (the same Parallel requests every
lean search is, through morefacts.one_query), and the new results are appended as new sources (morefacts.merge). Then go green's floor check exempts it automatically if its summary is still short.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

EXTRA_QUERIES = [('overview', 'a general overview of the organization')]      # only topics listed in search_topics.json (go green: every lean search follows the common query format)


def run(keys_file):
    import sqlite3
    import lean_db as L
    import morefacts as M
    import search_first as sf
    keys = json.loads(Path(keys_file).read_text())
    cap = L.MAX_SEARCHES
    for key in keys:
        facts = L.employer_facts([key])
        name = facts[key][0] if key in facts else key
        have = {ck for ck, _ in L.saved_searches(key, 100)}
        added, rows_all = 0, []
        for q, what in EXTRA_QUERIES:
            if len(have) + added >= cap:
                break
            ck = sf.cache_key(L.PROVIDER, [f'{name} {q}'], f'Find facts about {name}: {what}.', 500)
            if ck in have:
                continue
            rows_all.append(M.one_query(key, name, q, what))
            added += 1
        sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
        sdb.execute('PRAGMA busy_timeout=120000')
        merged = M.merge(key, sdb, rows_all, set())
        sdb.commit()
        print(f'{key}: {len(have)} searches before, {added} run, {merged} sources added', flush=True)


def topics(keys_file):
    """Runs EVERY common topic as a lean search for each employer (a cached query costs nothing and is recorded as a lean search): for employers whose searches were made by an older pipeline and count as few lean searches."""
    import sqlite3
    import lean_db as L
    import morefacts as M
    keys = json.loads(Path(keys_file).read_text())
    for key in keys:
        facts = L.employer_facts([key])
        name = facts[key][0] if key in facts else key
        rows_all, n = [], 0
        for q, what in L.TOPICS:
            rows_all.append(M.one_query(key, name, q, what))
            n += 1
        sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
        sdb.execute('PRAGMA busy_timeout=120000')
        merged = M.merge(key, sdb, rows_all, set())
        sdb.commit()
        print(f'{key}: {n} topics searched, {merged} sources added', flush=True)


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['run']:
        run(a[1])
    elif a[:1] == ['topics']:
        topics(a[1])
    else:
        print(__doc__)
