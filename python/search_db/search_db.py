"""Every web search the pipeline and the hand scorers have paid for, kept per employer (the owner, 2026-10-24: "let's build a
per employer search database. We'll save all the parallel searches in there so we make sure we don't lose them. Make a new
database that won't be deployed to the production server").

    python/search_db/searches.sqlite    one row a search (results zlib-compressed) and one row an employer used it; not in git

The JSON-lines caches under server/cache/ai_batch/research/search_cache/ stay the working cache (search_first.SearchCache):
every new search is also written here as it is asked (search_first.search), and `sync` copies any line the database
doesn't have yet, so a write that failed (a locked database, a crash) is never lost. Like python/vibe/, nothing here is
read by a server, copied under server/ or client/, or deployed: the Docker image copies only server/ and client/, and
`guard` checks that.

    python3 python/search_db/search_db.py sync            # copy every cache line not yet stored (safe to repeat)
    python3 python/search_db/search_db.py link            # tie the hand scorers' own searches to their employers (work files)
    python3 python/search_db/search_db.py link-names      # tie the older evidence-pack searches to employers by query name
    python3 python/search_db/search_db.py versions        # every pipeline version: notes, medals, searches, files, spec
    python3 python/search_db/search_db.py version 9.117.0 [--file PATH]   # one version's spec, or a file as it was
    python3 python/search_db/search_db.py status          # counts, money, size
    python3 python/search_db/search_db.py employer KEY    # the searches stored for one employer: queries, when, results
    python3 python/search_db/search_db.py guard           # not under server/ or client/, not in the image, not in git

Blocked sites' text is removed here too when research_sites.py purges the caches (`purge`), so the database never keeps
what a site's terms don't let us use.
"""
from __future__ import annotations

import datetime
import json
import sqlite3
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DB_PATH = HERE / 'searches.sqlite'
CACHE_DIR = REPO / 'server' / 'cache' / 'ai_batch' / 'research' / 'search_cache'

SCHEMA = """
CREATE TABLE IF NOT EXISTS searches (
    cache_key TEXT PRIMARY KEY,     -- search_first's key: provider, queries, objective and length hashed
    provider TEXT NOT NULL,
    queries TEXT NOT NULL,          -- JSON list
    objective TEXT,
    results BLOB NOT NULL,          -- zlib of the JSON results list
    result_count INTEGER NOT NULL,
    cost REAL,
    asked_at TEXT,
    source TEXT NOT NULL,           -- the cache file it came from, or 'live'
    purged INTEGER NOT NULL DEFAULT 0,
    pipeline_version TEXT           -- the version it ran under (versions.py)
);
CREATE TABLE IF NOT EXISTS employer_searches (
    employer TEXT NOT NULL,         -- the employer's key (hand_score's key: lower-case name)
    cache_key TEXT NOT NULL,
    used_at TEXT,
    how TEXT NOT NULL,              -- 'own' (a hand scorer's own search), 'prepare' (the evidence pack), 'name' (matched later)
    PRIMARY KEY (employer, cache_key)
);
CREATE INDEX IF NOT EXISTS employer_searches_key ON employer_searches (cache_key);
"""


def connect(path=DB_PATH):
    db = sqlite3.connect(path, timeout=60)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA busy_timeout=60000')
    db.executescript(SCHEMA)
    if 'pipeline_version' not in {r[1] for r in db.execute('PRAGMA table_info(searches)')}:
        db.execute('ALTER TABLE searches ADD COLUMN pipeline_version TEXT')
    return db


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def _version():
    try:
        sys.path.insert(0, str(REPO / 'python'))
        import pipeline_version
        return pipeline_version.FULL
    except Exception:  # noqa: BLE001
        return None


def _store(db, row, source, objective=None):
    results = row.get('results') or []
    db.execute('INSERT OR IGNORE INTO searches (cache_key, provider, queries, objective, results, result_count, cost, asked_at, '
               'source, purged, pipeline_version) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
               (row['key'], row.get('provider') or '', json.dumps(row.get('queries') or [], ensure_ascii=False), objective,
                zlib.compress(json.dumps(results, ensure_ascii=False).encode(), 6), len(results), row.get('cost'),
                row.get('at'), source, row.get('purged') or 0, _version() if source == 'live' else None))


def record(row, objective=None, employer=None, how='prepare'):
    """Called by search_first.search for every new search, and for cached ones an employer used. Never raises: the JSON-lines
    cache already holds the search, and `sync` copies anything this misses. Tests never write it (their searches are fakes)."""
    if 'pytest' in sys.modules:
        return
    try:
        db = connect()
        with db:
            _store(db, row, 'live', objective)
            if employer:
                db.execute('INSERT OR IGNORE INTO employer_searches VALUES (?,?,?,?)', (str(employer).lower(), row['key'], _now(), how))
        db.close()
    except Exception as error:  # noqa: BLE001
        print(f'(search database not written: {error}; `search_db.py sync` will copy it)', file=sys.stderr)


def link(employer, cache_keys, how='own', db=None):
    own = db is None
    db = db or connect()
    with db:
        db.executemany('INSERT OR IGNORE INTO employer_searches VALUES (?,?,?,?)',
                       [(str(employer).lower(), k, _now(), how) for k in cache_keys])
    if own:
        db.close()


def sync(log=print):
    """Copies every cache line the database doesn't have. Reads the files a line at a time (they are several GB)."""
    db = connect()
    have = {k for (k,) in db.execute('SELECT cache_key FROM searches')}
    for path in sorted(CACHE_DIR.glob('*.jsonl')):
        added = 0
        with path.open('rb') as lines:
            batch = []
            for line in lines:
                if not line.strip():
                    continue
                head = line[:60].decode('utf-8', 'ignore')
                key = head.split('"key": "', 1)[1].split('"', 1)[0] if '"key": "' in head else None
                if key and key in have:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if row.get('key') in have:
                    continue
                batch.append(row)
                have.add(row['key'])
                if len(batch) >= 2000:
                    with db:
                        for r in batch:
                            _store(db, r, path.name)
                    added += len(batch)
                    batch = []
            with db:
                for r in batch:
                    _store(db, r, path.name)
            added += len(batch)
        log(f'{path.name}: {added} new search(es) stored')
    import versions
    versions.store_versions(db, REPO, log)   # any new pipeline version, and the new searches' versions
    db.close()


def link_work_files(log=print):
    """Ties each hand scorer's own searches to its employer from the work files' `own_searches` list (queries, provider):
    the cache key is rebuilt the way search_first.search builds it."""
    sys.path.insert(0, str(REPO / 'python'))
    import search_first as sf
    import hand_score as hs
    db = connect()
    known = {k for (k,) in db.execute('SELECT cache_key FROM searches')}
    linked = files = 0
    for folder in (hs.PROMPTS, hs.DROPPED):
        for path in folder.glob('*.json') if folder.exists() else []:
            try:
                work = json.loads(path.read_text())
            except ValueError:
                continue
            key = (work.get('key') or work.get('name') or path.stem).lower()
            name = work.get('name') or key
            keys = []
            for entry in work.get('own_searches') or []:
                provider = entry.get('provider') or 'parallel-fast'
                objective = hs.own_search_objective(name)
                for query in entry.get('queries') or []:
                    k = sf.cache_key(provider, [query], objective, 500)
                    if k in known:
                        keys.append(k)
            if keys:
                link(key, keys, 'own', db)
                linked += len(keys)
                files += 1
    log(f'{linked} own search(es) tied to {files} employer(s)')
    db.close()


def link_names(log=print):
    """Ties the evidence packs' searches (cache lines from before this database, which don't say whose they were) to employers by
    the name each query starts with: the pipeline's queries begin with the employer's search name (search_first.build_queries).
    The longest known name wins; a search no known name starts is left untied."""
    sys.path.insert(0, str(REPO / 'python'))
    sys.path.insert(0, str(REPO / 'python' / 'vibe'))
    import search_first as sf
    import rank_db
    names = {}
    for (key,) in rank_db.connect().execute('SELECT key FROM ranks'):
        clean = sf.clean_name(key).lower().strip()
        if len(clean) >= 3:
            names.setdefault(clean, key)
    db = connect()
    tied = set(k for (k,) in db.execute('SELECT DISTINCT cache_key FROM employer_searches'))
    rows, matched = [], 0
    for key, queries in db.execute("SELECT cache_key, queries FROM searches WHERE source IN ('parallel-fast.jsonl', 'parallel-basic.jsonl')"):
        if key in tied:
            continue
        query = (json.loads(queries) or [''])[0].lower()
        words = query.replace(',', ' ,').split()
        for n in range(min(len(words), 10), 0, -1):
            employer_key = names.get(' '.join(words[:n]).replace(' ,', ',').rstrip(','))
            if employer_key:
                rows.append((employer_key, key, _now(), 'name'))
                matched += 1
                break
    with db:
        db.executemany('INSERT OR IGNORE INTO employer_searches VALUES (?,?,?,?)', rows)
    log(f'{matched} evidence-pack search(es) tied to employers by name')
    db.close()


def purge(blocked, log=print):
    """Removes blocked sites' results, as research_sites.purge_search_cache does for the cache files."""
    if not DB_PATH.exists():
        return
    db = connect()
    removed = 0
    for key, blob, purged in db.execute('SELECT cache_key, results, purged FROM searches').fetchall():
        results = json.loads(zlib.decompress(blob))
        keep = [r for r in results if not blocked(r.get('url', ''))]
        if len(keep) != len(results):
            removed += len(results) - len(keep)
            with db:
                db.execute('UPDATE searches SET results=?, result_count=?, purged=? WHERE cache_key=?',
                           (zlib.compress(json.dumps(keep, ensure_ascii=False).encode(), 6), len(keep),
                            purged + len(results) - len(keep), key))
    log(f'search database: {removed} results from blocked sites removed')
    db.close()


def status():
    db = connect()
    n, cost, results = db.execute('SELECT count(*), coalesce(sum(cost),0), coalesce(sum(result_count),0) FROM searches').fetchone()
    print(f'{n:,} searches stored ({results:,} results, ${cost:,.2f} paid)')
    for source, count in db.execute('SELECT source, count(*) FROM searches GROUP BY source ORDER BY 2 DESC'):
        print(f'  from {source}: {count:,}')
    e, links = db.execute('SELECT count(DISTINCT employer), count(*) FROM employer_searches').fetchone()
    print(f'{e:,} employers with {links:,} linked searches')
    for how, count in db.execute('SELECT how, count(*) FROM employer_searches GROUP BY how'):
        print(f'  {how}: {count:,}')
    print(f'{DB_PATH.stat().st_size / 1e9:.2f} GB at {DB_PATH.relative_to(REPO)}')


def employer(key):
    db = connect()
    rows = db.execute("""SELECT s.queries, s.provider, s.asked_at, s.result_count, e.how, s.results FROM employer_searches e
                         JOIN searches s USING (cache_key) WHERE e.employer = ? ORDER BY s.asked_at""", (key.lower(),)).fetchall()
    print(f'{key}: {len(rows)} search(es)')
    for queries, provider, at, count, how, blob in rows:
        print(f'- {at} {provider} ({how}, {count} results): {" | ".join(json.loads(queries))}')
        for r in json.loads(zlib.decompress(blob))[:3]:
            print(f'    {r.get("url", "")[:120]}')


def guard():
    problems = []
    if REPO / 'server' in DB_PATH.parents or REPO / 'client' in DB_PATH.parents:
        problems.append('the database is under server/ or client/')
    docker = (REPO / 'Dockerfile').read_text()
    if any(line.strip().startswith(('COPY', 'ADD')) and ('python' in line or ' . ' in line or line.strip().endswith(' .'))
           for line in docker.splitlines() if 'package' not in line):
        problems.append('the Dockerfile copies python/ or the whole repo')
    tracked = REPO / '.git'
    if tracked.exists():
        import subprocess
        out = subprocess.run(['git', 'ls-files', str(HERE.relative_to(REPO))], cwd=REPO, capture_output=True, text=True).stdout
        if any(p.endswith(('.sqlite', '.sqlite-wal', '.sqlite-shm')) for p in out.split()):
            problems.append('the database file is in git')
    print('guard: ok' if not problems else 'guard: ' + '; '.join(problems))
    return not problems


if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else ''
    if command == 'sync':
        sync()
    elif command == 'link':
        link_work_files()
    elif command == 'versions':
        import versions
        versions.store_versions(connect(), REPO)
    elif command == 'version' and len(sys.argv) > 2:
        import versions
        versions.show(connect(), sys.argv[2], sys.argv[sys.argv.index('--file') + 1] if '--file' in sys.argv else None)
    elif command == 'link-names':
        link_names()
    elif command == 'status':
        status()
    elif command == 'employer' and len(sys.argv) > 2:
        employer(' '.join(sys.argv[2:]))
    elif command == 'guard':
        sys.exit(0 if guard() else 1)
    else:
        raise SystemExit(__doc__)
