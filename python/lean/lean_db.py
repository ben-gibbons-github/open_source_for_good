"""The lean employer pipeline (the owner, 2026-11-05: "scale the number of employers scored to every employer in the database ... use the
supervisor method using fast Haiku models ... keep the per employer search costs down, we're not filling out a large complex matrix of medals
anymore ... give each employer: summaries, rubric grades, and categories").

One haiku worker takes a sheet of employers. For each, THIS script has already searched (the workers never call a search API: spend is
counted here): two Parallel requests of two queries each, about $0.002 an employer, cached and kept in the search database like every search
(search_first.search). The worker writes the three summaries (what it does, how it is run, how staff rate it), the rubric grade
(rubricGrading.md) and the three category types (rubricCategories.md) in one line. `publish` (a separate step, run by a person or by an approved process) then writes the summaries into the employer
cache and the grade and categories into the rubric store (rubric_db.py), the same tables the existing employers use.

    python3 python/lean/lean_db.py build-queue [--limit N]     every employer with jobs and no usable answer, best first (vibe+size priority)
    python3 python/lean/lean_db.py claim WORKER [--n 8]        a sheet: employers + their search results (searches them, within the budget)
    python3 python/lean/lean_db.py file SHEET OUT              store the worker's lines (checked); safe ones are published at once
    python3 python/lean/lean_db.py release SHEET
    python3 python/lean/lean_db.py review                      the held answers (grave or negative findings; large employers are never queued)
    python3 python/lean/lean_db.py status                      queue, answers, held, spend

Rules kept from CLAUDE.md: a large employer (500+ open roles) is never queued here (it has its own reviewed path); an answer that says
something against the employer is HELD, never published, until a person reads it (`review`, `release KEY` / `discard KEY`); summaries are
the model's own words, no quotes, no people named (PeopleRedaction also runs at read time). Spend is capped: AGENT_SPEND_CAP_USD (default
30 here) for the run LEAN_RUN_ID, counted in agent/spend.jsonl by search_first.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'python'))
sys.path.insert(0, str(ROOT / 'python' / 'rubric'))
os.environ.setdefault('AGENT_SPEND_CAP_USD', '500')   # the owner approved publishing and the scale-up (2026-11-05: "go for it"): about 250,000 employers
os.environ.setdefault('AGENT_RUN_ID', os.environ.get('LEAN_RUN_ID', 'lean-2026-11-05'))
import rubric_db as R  # noqa: E402
import rubric_categories as RC  # noqa: E402

DB = Path(os.environ.get('LEAN_DB') or HERE / 'lean.sqlite')
WORK = HERE / 'work'
SERVER_DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
INDEX_DB = ROOT / 'server' / 'cache' / 'search_index.sqlite'
RANKS_DB = ROOT / 'python' / 'vibe' / 'ranks.sqlite'
SHEET = 8
STOP_FILE = Path(os.environ.get('LEAN_STOP_FILE') or HERE / 'SEARCH_STOPPED')      # written when the search budget or the search API's credit runs out (the owner, 2026-11-05)
BUDGET_ERROR = re.compile(r'budget|\b402\b|payment|billing|credit|quota|insufficient|exhaust|out of funds|over the cap|usage limit|rate limit exceeded for plan', re.I)
TTL = 40 * 60
LARGE_JOBS = 500
PROMPT_VERSION = '9.130.0'    # what the site's gate reads (COMPANY_AI_MIN_PROMPT_VERSION 8.0): the summaries are current
PROVIDER = 'parallel-fast'

SCHEMA = """
CREATE TABLE IF NOT EXISTS queue (pos INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, jobs INTEGER NOT NULL, priority REAL NOT NULL);
CREATE TABLE IF NOT EXISTS claims (key TEXT PRIMARY KEY, worker TEXT NOT NULL, sheet TEXT NOT NULL, at REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'open');
CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, name TEXT NOT NULL, status TEXT NOT NULL, impact_summary TEXT NOT NULL, org_summary TEXT NOT NULL,
  qol_summary TEXT NOT NULL, impact INTEGER, qol INTEGER, org INTEGER, overall INTEGER, hide INTEGER, why TEXT, categories TEXT, flags TEXT, sources TEXT,
  worker TEXT, at REAL NOT NULL, published_at REAL);
"""


_VG = {}


def visible_grades():
    """The rubric export's grades without the HIDDEN employers (hide flag 1): the owner, 2026-11-09, "the go green checks shouldn't count hidden employers ...
    we aren't wasting resources on employers that are already hidden". Every review, rewrite and fact-check pool works on these only."""
    # Speed only (optimize go green, 2026-12-03): the 45 MB export was parsed afresh by every call of every audit (66 call sites, about 0.25 s each). The parsed result is kept per process under the file's exact stamp
    # (inode, size, mtime in ns): any rewrite of the export changes the stamp and it is read again; the fork server warms it before it forks an audit (dbd.zygote_main), so the children share it. Callers get a copy of the dict.
    p = ROOT / 'server' / 'cache' / 'rubric_grades.json'
    st = os.stat(p)
    stamp = (st.st_ino, st.st_size, st.st_mtime_ns)
    if _VG.get('stamp') != stamp:
        G = json.loads(p.read_text())['grades']
        _VG['val'] = {k: v for k, v in G.items() if not v.get('hide')}
        _VG['stamp'] = stamp
    return dict(_VG['val'])


_ENSURED = set()


def ensure(db, ddl):
    """Runs a CREATE ... IF NOT EXISTS script only when something in it is missing, and once per process. optimize go green (2026-11-19): executescript of such a script takes the WRITE lock on every call even when every table exists, and every tool call and vet helper connected (hundreds a minute): the pools queued behind each other for the write lock and nothing was filed in an hour."""
    import re as _re
    h = hash(ddl)
    if h in _ENSURED:
        return
    want = _re.findall(r'CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX|VIEW)\s+IF\s+NOT\s+EXISTS\s+([A-Za-z0-9_]+)', ddl, _re.I)
    have = {n for (n,) in db.execute('SELECT name FROM sqlite_master')}
    if any(w not in have for w in want):
        db.executescript(ddl)
    _ENSURED.add(h)


# Speed only (optimize go green, 2026-12-03): a claim's BEGIN IMMEDIATE waited up to 120 s on lean.sqlite's write lock while the daemon's tool lock was held (every call of that tool queued behind it).
# Inside the daemon CLAIM_BUSY_MS is set: the wait is a few seconds, then sqlite3.OperationalError ('locked') goes up and dbd.lock_retry releases the tool lock, sleeps and tries again (same 120 s total).
try:
    CLAIM_BUSY_MS      # kept across a hot reload (dbd sets it)
except NameError:
    CLAIM_BUSY_MS = None


_STUCK = {}


def _stuck_note():
    """Diagnostic only (optimize go green round 25): a claim whose BEGIN IMMEDIATE has failed for over 8 s (a lean.sqlite write lock held that long: the step 1 claim probes timed out at 30 s after a restart) records, ONCE per
    stuck claim thread, who has lean.sqlite open (lsof with the lock column and the owners' command lines) in work/claim_wait.log, so the holder is named the next time. It runs only on that failure path (never a loop, never a timer)."""
    import threading
    me = threading.get_ident()
    now = time.time()
    first = _STUCK.setdefault(me, [now, False])
    if now - first[0] > 200:      # a thread id reused by a later request
        first = _STUCK[me] = [now, False]
    if first[1] or now - first[0] < 8:
        return
    first[1] = True
    try:
        import subprocess
        out = subprocess.run(['lsof', '-nP', str(DB), str(DB) + '-shm', str(DB) + '-wal'], capture_output=True, text=True, timeout=15).stdout
        pids = sorted({ln.split()[1] for ln in out.splitlines()[1:] if len(ln.split()) > 1})
        ps = subprocess.run(['ps', '-o', 'pid=,ppid=,etime=,pcpu=,command=', '-p', ','.join(pids)], capture_output=True, text=True, timeout=15).stdout if pids else ''
        import traceback
        stacks = []
        for tid, fr in sys._current_frames().items():      # the holder is a thread of this process (lsof shows only the daemon): every thread's last frames, the ones inside lean.sqlite work first
            st = traceback.format_stack(fr)[-7:]
            if tid != me and any(('lean_db' in x or 'sqlite' in x or 'lean/' in x) for x in st[-4:]):
                stacks.append(f'thread {tid}:\n' + ''.join(st))
        log = HERE / 'work' / 'claim_wait.log'
        with open(log, 'a') as f:
            f.write(f'--- {time.strftime("%Y-%m-%d %H:%M:%S")} a claim waited {now - first[0]:.0f}s for the write lock\nprocesses holding it: {sorted(set(pids))}\n{ps}\n' + '\n'.join(stacks[:14])[:9000] + '\n')
    except Exception:
        pass


def begin_claim(db):
    if CLAIM_BUSY_MS:
        db.execute(f'PRAGMA busy_timeout={int(CLAIM_BUSY_MS)}')
    try:
        db.execute('BEGIN IMMEDIATE')
    except sqlite3.OperationalError:
        _stuck_note()
        raise
    import threading as _th
    _STUCK.pop(_th.get_ident(), None)
    if CLAIM_BUSY_MS:
        db.execute('PRAGMA busy_timeout=120000')


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(DB), timeout=120)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA temp_store=MEMORY')      # optimize go green (2026-11-19, idea 5): sorts and temp tables in memory,
    db.execute('PRAGMA cache_size=-32768')      # a 32 MB page cache (the audits walk the same pages over and over),
    db.execute('PRAGMA mmap_size=1073741824')   # and memory-mapped reads of the 1.6 GB database (most scans were page reads)
    ensure(db, SCHEMA)
    return db


def ro(path):
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=120)


# -- the queue ---------------------------------------------------------------------------------------------------------------

def build_queue(limit=None):
    """Employers with jobs, best priority first, that have no rubric grade at this version, no usable three-summary answer, no lean answer yet,
    and fewer than LARGE_JOBS open roles."""
    rk = ro(RANKS_DB)
    pri = rk.execute('SELECT key, priority, jobs FROM priority WHERE jobs >= 1 AND jobs < ? ORDER BY priority DESC, jobs DESC', (LARGE_JOBS,)).fetchall()
    rk.close()
    s = ro(SERVER_DB)
    have = {k for (k, pv) in s.execute("SELECT employer_key, prompt_version FROM scraped_employer_cache WHERE ai_summary != '' AND ai_impact_summary != '' AND employee_qol_summary != ''") if R.meets_min_prompt(pv)}
    s.close()
    rdb = R.connect()
    graded = {k for (k,) in rdb.execute('SELECT key FROM grades WHERE version = ?', (R.RUBRIC_VERSION,))}
    db = connect()
    done = {k for (k,) in db.execute('SELECT key FROM answers')}
    rows = [(k, j, p) for k, p, j in pri if k and k not in have and k not in graded and k not in done]
    if limit:
        rows = rows[:limit]
    with db:
        db.execute('DELETE FROM queue')
        db.executemany('INSERT INTO queue (pos, key, jobs, priority) VALUES (?,?,?,?)', [(i, k, j, p) for i, (k, j, p) in enumerate(rows)])
    return len(rows), len(have)


# -- a sheet ----------------------------------------------------------------------------------------------------------------

def employer_facts(keys):
    """{key: (name, jobs, [titles], [locations])} from the search index (indexed by employer_key) and the cache's name when it has one."""
    idx = ro(INDEX_DB)
    s = ro(SERVER_DB)
    out = {}
    for key in keys:
        rows = idx.execute('SELECT company, title, location FROM jobs WHERE employer_key = ? AND dup = 0 LIMIT 40', (key,)).fetchall()
        if not rows:
            continue
        name = rows[0][0]
        r = s.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if r and r[0]:
            name = r[0]
        titles = list(dict.fromkeys(t for _, t, _ in rows))[:6]
        places = list(dict.fromkeys(l for _, _, l in rows if l))[:3]
        out[key] = (name, len(rows), titles, places)
    idx.close()
    # a medal-era employer being rewritten needs no open job in the index: its saved searches and its cached name are enough
    try:
        rewriting = {k for (k,) in connect().execute('SELECT key FROM rewrite')}
    except Exception:
        rewriting = set()
    for key in keys:
        if key not in out and key in rewriting:
            r = s.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            out[key] = ((r[0] if r and r[0] else key), 0, [], [])
    s.close()
    return out


MIN_SEARCHES = 20      # the owner, 2026-11-06: every scored employer has at least 20 cached searches (npm run green asserts it)
SHOWN = 16             # results a worker reads per employer (the rest of the searches stay cached, tied to the employer in the search database)
TOPICS = [(t['q'], t['what']) for t in json.loads((HERE / 'search_topics.json').read_text())['topics']]   # the one query format every employer's searches follow (npm run green checks it)
assert len(TOPICS) >= MIN_SEARCHES


def queries_for(name):
    """One request per topic: [[query], ...] (a request is what the search is billed by and what the search database counts)."""
    return [[f'{name} {q}'] for q, _ in TOPICS]


_LOCAL = __import__('threading').local()


def _cache():
    """The search cache, one object per thread (its index is a SQLite connection, which cannot cross threads)."""
    import search_first as sf
    if getattr(_LOCAL, 'cache', None) is None:
        _LOCAL.cache = sf.SearchCache(ROOT / 'server' / 'cache' / 'ai_batch' / 'research' / 'search_cache' / f'lean-{PROVIDER}.jsonl')
    return sf, _LOCAL.cache


class RateLimited(Exception):
    """The search API's per-minute rate limit (429): a throttle, not the money running out. Never stops the run; the employer is retried later."""


PACE_FILE = HERE / 'pace.json'
PACE_FLOOR, PACE_CEIL = 0.03, 1.5


def _pace(hit=False):
    """One shared request spacing for every worker process (a file lock): the gap between two search requests, doubled on a 429 and eased on each success."""
    import fcntl
    PACE_FILE.touch(exist_ok=True)
    with open(PACE_FILE, 'r+') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            st = json.loads(f.read() or '{}')
        except Exception:
            st = {}
        gap = min(PACE_CEIL, max(PACE_FLOOR, float(st.get('gap', 0.1))))
        now = time.time()
        wait = min(15.0, max(0.0, float(st.get('next', 0)) - now))   # never wait more than 15 s for a slot
        gap = min(PACE_CEIL, gap * 1.4) if hit else max(PACE_FLOOR, gap * 0.97)
        st = {'gap': gap, 'next': min(now + 15.0, max(now, float(st.get('next', 0)))) + gap}
        f.seek(0); f.truncate(); f.write(json.dumps(st))
    if wait:
        time.sleep(wait)


def _one_topic(key, name, i):
    sf, cache = _cache()
    q, what = TOPICS[i]
    objective = f'Find facts about {name}: {what}.'
    cached = cache.get(sf.cache_key(PROVIDER, [f'{name} {q}'], objective, 500)) is not None
    for attempt in range(8):
        if not cached:
            _pace()      # only a search that goes to the API takes a slot
        try:
            rows = []
            for _q, got, cost, cached in sf.search(PROVIDER, [f'{name} {q}'], objective, cache, one_request=True, employer=key, how='lean'):
                rows.extend(got)
            return rows
        except Exception as error:
            msg = str(error)
            if '429' in msg or 'rate limit' in msg.lower():
                _pace(hit=True)
                time.sleep(min(12, 2 * (attempt + 1)) + (hash((key, i, attempt)) % 3))
                continue
            raise
    raise RateLimited('search rate limited (429): retry later')


MAX_SEARCHES = int(os.environ.get('LEAN_MAX_SEARCHES') or 40)      # the owner, 2026-11-06: at least 20, no more than 40 searches per employer; the owner raised it for the 34 employers whose sources are about other organisations (2026-11-14, popup): LEAN_MAX_SEARCHES=60 with morefacts.py run --keys FILE


def saved_searches(key, limit=MAX_SEARCHES):
    """[(cache_key, results)] for the searches the search database already ties to this employer (the medal era's, the first lean round's, earlier
    topics): reused instead of paid for again."""
    import zlib
    db = sqlite3.connect(f'file:{ROOT / "python" / "search_db" / "searches.sqlite"}?mode=ro', uri=True)
    try:
        out = []
        for ck, blob in db.execute('SELECT DISTINCT s.cache_key, s.results FROM employer_searches e JOIN searches s USING (cache_key) WHERE e.employer = ? LIMIT ?', (key, limit)):
            try:
                out.append((ck, json.loads(zlib.decompress(blob))))
            except Exception:
                continue
        return out
    finally:
        db.close()


def search_employer(key, name, only=None):
    """The employer's evidence: the searches already saved for it count toward MIN_SEARCHES (and are read, not bought again); only the topic searches needed
    to reach 20 are run (cached ones are free), never more than MAX_SEARCHES in all. Up to SHOWN results are spread across the searches, best first."""
    have = saved_searches(key)
    need = max(0, MIN_SEARCHES - len(have))
    new = []
    if need:
        # topics this employer does not have yet (a retried claim already holds some of them: asking for those again adds nothing to the count)
        import search_first as sf
        held = {ck for ck, _ in have}
        todo = [i for i in range(len(TOPICS)) if sf.cache_key(PROVIDER, [f'{name} {TOPICS[i][0]}'], f'Find facts about {name}: {TOPICS[i][1]}.', 500) not in held][:need]
        with ThreadPoolExecutor(max_workers=3) as pool:
            new = list(pool.map(lambda i: _one_topic(key, name, i), todo))
    per_search = [rows for _, rows in have] + new
    seen, out = set(), []
    depth = 0
    while len(out) < SHOWN and depth < 6:
        for rows in per_search:
            if depth < len(rows):
                r = rows[depth]
                if r.get('url') and r['url'] not in seen:
                    seen.add(r['url'])
                    out.append(r)
                    if len(out) >= SHOWN:
                        break
        depth += 1
    return out


def searches_of(keys):
    """{key: how many distinct cached searches the search database ties to the employer}."""
    db = sqlite3.connect(f'file:{ROOT / "python" / "search_db" / "searches.sqlite"}?mode=ro', uri=True)
    out = {}
    for i in range(0, len(keys), 500):
        chunk = keys[i:i + 500]
        for k, n in db.execute('SELECT e.employer, count(DISTINCT e.cache_key) FROM employer_searches e JOIN searches s USING (cache_key) WHERE e.employer IN (%s) GROUP BY e.employer' % ','.join('?' * len(chunk)), chunk):
            out[k] = n
    db.close()
    return out


def topup(limit=None):
    """Top up every rubric-graded employer that has fewer than MIN_SEARCHES cached searches (the medal-era answers were written from 10-24 for some): the
    same topic searches, cached and tied to the employer; nothing else about the employer changes."""
    G = visible_grades()
    have = searches_of(list(G))
    short = [k for k in G if have.get(k, 0) < MIN_SEARCHES]
    short = short[:limit] if limit else short
    print(f'{len(short)} graded employers have fewer than {MIN_SEARCHES} cached searches')
    facts = employer_facts(short)
    done = 0

    def one(key):
        name = facts[key][0] if key in facts else key
        n = have.get(key, 0)
        for i in range(len(TOPICS)):
            if n >= MIN_SEARCHES:
                break
            try:
                _one_topic(key, name, i)
            except RateLimited:
                return key, None      # left for the next top-up pass
            except Exception as error:
                return key, str(error)[:120]
            n = searches_of([key]).get(key, 0)
        return key, None
    with ThreadPoolExecutor(max_workers=6) as pool:
        for key, err in pool.map(one, short):
            done += 1
            if err:
                print(f'  stopped at {key}: {err}')
                break
            if done % 200 == 0:
                print(f'  {done} topped up')
    print('topped up', done)


def block(key, facts, results):
    name, jobs, titles, places = facts
    lines = [f'## {key}', f'NAME: {name}', f'OPEN ROLES: {jobs}{"+" if jobs >= 40 else ""}; for example: {"; ".join(titles)}; places: {"; ".join(places) or "not stated"}', 'SEARCH RESULTS:']
    if not results:
        lines.append('  (none found)')
    for n, r in enumerate(results, 1):
        text = re.sub(r'\s+', ' ', r.get('text') or '')[:600]
        lines.append(f'  [{n}] {r["url"]} ({r.get("date") or "undated"}) {r.get("title") or ""}: {text}')
    return '\n'.join(lines) + '\n'


def ensure_ready_keys(db):
    """With the search credit gone, the employers that can still be scored: those with at least MIN_SEARCHES saved searches (refreshed every 10 minutes)."""
    db.execute('CREATE TABLE IF NOT EXISTS ready_keys (key TEXT PRIMARY KEY)')
    db.execute('CREATE TABLE IF NOT EXISTS ready_meta (k TEXT PRIMARY KEY, v REAL)')
    at = db.execute("SELECT v FROM ready_meta WHERE k = 'at'").fetchone()
    if at and time.time() - at[0] < 600:
        return
    sdb = sqlite3.connect(f'file:{ROOT / "python" / "search_db" / "searches.sqlite"}?mode=ro', uri=True)
    ok = [e for (e,) in sdb.execute('SELECT e.employer FROM employer_searches e JOIN searches s USING (cache_key) GROUP BY e.employer HAVING COUNT(DISTINCT e.cache_key) >= ?', (MIN_SEARCHES,))]
    sdb.close()
    db.execute('DELETE FROM ready_keys')
    db.executemany('INSERT OR IGNORE INTO ready_keys VALUES (?)', [(k,) for k in ok])
    db.execute("INSERT OR REPLACE INTO ready_meta VALUES ('at', ?)", (time.time(),))


def claim(worker, n=SHEET, _depth=0):
    WORK.mkdir(parents=True, exist_ok=True)
    db = connect()
    db.isolation_level = None
    db.execute('BEGIN IMMEDIATE')
    now = time.time()
    held = db.execute("SELECT sheet FROM claims WHERE worker = ? AND state = 'open' AND at > ? LIMIT 1", (worker, now - TTL)).fetchone()
    if held:
        sid = held[0]
        keys = [k for (k,) in db.execute("SELECT key FROM claims WHERE sheet = ?", (sid,))]
        db.execute('COMMIT')
    else:
        db.execute('CREATE TABLE IF NOT EXISTS rewrite (key TEXT PRIMARY KEY, why TEXT)')
        stopped = STOP_FILE.exists()
        if stopped:
            ensure_ready_keys(db)
        only = 'AND {k} IN (SELECT key FROM ready_keys)' if stopped else ''
        rows = db.execute("""SELECT w.key FROM rewrite w LEFT JOIN claims c ON c.key = w.key LEFT JOIN answers a ON a.key = w.key
                             WHERE a.key IS NULL AND (c.key IS NULL OR (c.state = 'open' AND c.at < ?) OR c.state = 'retry') AND COALESCE(c.attempts, 0) < 3 AND COALESCE(c.state, '') NOT IN ('nosearch', 'nojobs')
                             """ + only.format(k='w.key') + """ ORDER BY w.key LIMIT ?""", (now - TTL, n)).fetchall()
        keys = [r[0] for r in rows]
        if len(keys) < n:    # the employers whose medal-era summaries are being rewritten go first, then the queue in vibe + size order
            rows = db.execute("""SELECT q.key FROM queue q LEFT JOIN claims c ON c.key = q.key LEFT JOIN answers a ON a.key = q.key
                                 WHERE a.key IS NULL AND (c.key IS NULL OR (c.state = 'open' AND c.at < ?) OR c.state = 'retry') AND COALESCE(c.attempts, 0) < 3 AND COALESCE(c.state, '') NOT IN ('nosearch', 'nojobs')
                                 AND q.key NOT IN (SELECT key FROM rewrite) """ + only.format(k='q.key') + """ ORDER BY q.pos LIMIT ?""", (now - TTL, n - len(keys))).fetchall()
            keys += [r[0] for r in rows]
        if not keys:
            db.execute('COMMIT')
            return None
        sid = 'lean-' + time.strftime('%Y%m%d-%H%M%S') + '-' + R.sha(worker, str(now))[:6]
        for k in keys:
            prev = db.execute('SELECT attempts FROM claims WHERE key = ?', (k,)).fetchone()
            db.execute('INSERT OR REPLACE INTO claims (key, worker, sheet, at, attempts, state) VALUES (?,?,?,?,?,?)', (k, worker, sid, now, (prev[0] if prev else 0) + 1, 'open'))
        db.execute('COMMIT')
    facts = employer_facts(keys)
    if STOP_FILE.exists():
        os.environ['AGENT_SPEND_CAP_USD'] = '0'    # cache-only: a search already saved is read for free, a new one is refused (OverBudget)

    def one(key):
        if key not in facts:
            return key, None, 'no jobs in the index'
        try:
            return key, search_employer(key, facts[key][0]), None
        except RateLimited as error:
            return key, None, 'rate limited, retry later'
        except Exception as error:   # over budget, API credit gone, no key, network: nothing is guessed
            msg = str(error)[:200]
            if BUDGET_ERROR.search(msg) and not STOP_FILE.exists() and 'budget' not in msg.lower():
                STOP_FILE.write_text(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {msg}\n')   # the API itself says the money is gone: stop searching
            return key, None, msg
    with ThreadPoolExecutor(max_workers=2) as pool:
        got = list(pool.map(one, keys))
    text, kept = [], []
    only_nojobs = True
    for key, results, error in got:
        if results is None:
            if error != 'no jobs in the index':
                only_nojobs = False
            with db:
                if error == 'no jobs in the index':
                    db.execute("UPDATE claims SET state = 'nojobs' WHERE key = ?", (key,))   # the queue's key matches no job in the index: never claimed again
                elif error and BUDGET_ERROR.search(error):
                    if not STOP_FILE.exists():
                        STOP_FILE.write_text(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {error}\n')   # our own cap or the API's credit: stop searching
                    # no saved search for this employer and no money for a new one: it is left unscored (state nosearch), the rest go on
                    db.execute("UPDATE claims SET state = 'nosearch' WHERE key = ?", (key,))
                else:
                    db.execute("UPDATE claims SET state = 'retry' WHERE key = ?", (key,))
            continue
        text.append(block(key, facts[key], results))
        kept.append(key)
        _save_sources(key, results)
    if not kept:
        if only_nojobs and _depth < 400:     # a whole sheet of keys with no jobs: take the next keys instead of telling the worker there is no work
            return claim(worker, n, _depth + 1)
        return None
    path = WORK / f'{sid}.md'
    path.write_text('\n'.join(text))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(WORK / f'{sid}.jsonl'), 'count': len(kept)}


def _save_sources(key, results):
    db = connect()
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS sources (key TEXT PRIMARY KEY, results TEXT NOT NULL)')
        db.execute('INSERT OR REPLACE INTO sources (key, results) VALUES (?, ?)',
                   (key, json.dumps([{'n': i + 1, 'url': r['url'], 'title': r.get('title') or '', 'date': r.get('date') or '', 'excerpt': re.sub(r'\s+', ' ', r.get('text') or '')[:400]} for i, r in enumerate(results)])))


# -- filing and publishing ----------------------------------------------------------------------------------------------------

NEGATIVE = re.compile(r'\b(?:convicted|pleaded guilty|fraud|abuse[ds]?|harass\w*|died|deaths?|killed|scandal|wage theft|class action|human trafficking|sexual assault|misconduct)\b', re.I)
PEOPLE = re.compile(r'\b(?:CEO|founder|chief executive|president|director|owner)\b[^.]{0,40}\b[A-Z][a-z]+ [A-Z][a-z]+')


CITATION = re.compile(r'\[(\d+(?:\s*[,;\u2013-]\s*\d+)*)\]')
ABBREV = re.compile(r'(?:\b(?:St|Inc|Co|Cos|Ltd|Corp|Bros|Mfg|Intl|Assn|Assoc|Natl|Hldgs|Pty|Pte|Bhd|Sdn|Mr|Mrs|Ms|Dr|Jr|Sr|No|vs|v|Calif|Mass|Penn|Ft|Mt|Ave|Blvd|Dept|Gov|Univ|approx|LLC|Constr|Mgmt|Bldg|Svcs|Hosp|Med|Ctr|Hldg|Dev|Mktg|Tech|Sys|Cty|Bancorp|Fin|Ind|Mfrs|Prods|Elec|Eng|Ent|Grp|Prop|Pkwy|Hwy|Rd|Blvd)|\b[A-Z](?:\.[A-Z])*|e\.g|i\.e)\.$|\w!$')   # the medal rule's own list (hand_score.ABBREV): case names (Bingham v. Co) and initials end no sentence
# The fewest words each summary needs: the lowest floors the medal pipeline ever enforced (python/hand_score.py summary_floor: impact 100, org 50 when
# its legal answer is none_found or minor, qol 25 without a review page); the workers are asked for the longer medal length (leanWorker.md).
FLOORS = {'impact_summary': 100, 'org_summary': 50, 'qol_summary': 25}
MAX_CHARS = 3500      # the owner raised it from 2000 (2026-11-14, popup), with the go green check
MAX_CHARS_BY_FIELD = {'impact_summary': 3500, 'org_summary': 15000, 'qol_summary': 3500}   # the owner, 2026-11-14 (popup): org summaries hold the serious matters, so they may reach 15,000 characters


def words(text):
    return len(CITATION.sub('', text or '').split())


def split_sentences(text):
    parts, sentences = re.split(r'(?<=[.!?])\s+(?=[A-Z"\u201c(])', text.strip()), []
    for part in parts:
        if sentences and ABBREV.search(sentences[-1]):
            sentences[-1] += ' ' + part
        else:
            sentences.append(part)
    return [x for x in sentences if x]


def is_uncited(sentence):
    return not CITATION.search(sentence)      # no exemption for "found no ..." lines (the owner, 2026-11-07): an uncited sentence fails even when it asserts an absence


def drop_uncited(text):
    """The summary without its uncited sentences (the owner, 2026-11-06: drop the medal-era sentences that cite nothing)."""
    return ' '.join(x for x in split_sentences(text) if not is_uncited(x))


def uncited_sentences(text):
    """The sentences of a summary that cite no search result (the owner, 2026-11-07: a "found no ..." line is no longer exempt)."""
    parts, sentences = re.split(r'(?<=[.!?])\s+(?=[A-Z"\u201c(])', text.strip()), []
    for part in parts:
        if sentences and ABBREV.search(sentences[-1]):
            sentences[-1] += ' ' + part
        else:
            sentences.append(part)
    return [x for x in sentences if x and not CITATION.search(x)]


# The owner, 2026-11-06: a summary says where a finding comes from ("an article from X says ...", never "the company did something illegal").
SOURCE_NOUN = re.compile(r"\b(?:article|articles|page|pages|website|web site|site|report|reports|filing|filings|register|registry|directory|listing|listings|reviews?|profile|press release|release|statement|database|record|records|ruling|document|post|study|survey|news|newspaper|magazine|blog|announcement|account|accounts|website)\b", re.I)


def site_label(url):
    host = re.sub(r'^https?://(?:www\d*\.)?', '', url or '').split('/')[0].lower()
    parts = host.split('.')
    return parts[-2] if len(parts) >= 2 and len(parts[-2]) > 2 else parts[0]


def unattributed_sentences(text, urls=None, name=''):
    """Cited sentences that do not say what kind of source they come from (a source noun) or name its site; \"found no\" lines are exempt."""
    out = []
    for x in split_sentences(text):
        found = CITATION.search(x)
        if not found or not is_uncited_exempt_free(x):
            continue
        low = x.lower()
        cited = [int(n) for grp in CITATION.findall(x) for n in re.findall(r'\d+', grp)]
        own = re.sub(r'[^a-z0-9]', '', (name or '').lower())
        labels = {site_label(urls[n - 1]) for n in cited if urls and 1 <= n <= len(urls)} - {l for l in [own] if l} - {l for l in {site_label(u) for u in (urls or [])} if l and l in own}
        if SOURCE_NOUN.search(x) or any(l and l in low.replace(' ', '').replace('-', '') for l in labels):
            continue
        out.append(x)
    return out


def is_uncited_exempt_free(sentence):
    return not re.match(r'(?:Web search|It also|Nor did web search) found no', sentence) and 'found no ' not in sentence[:60]


def hold_reason(fl, hide, summaries):
    """Why an answer waits for a person, or '' (the worker's own flags, a hide, a serious term or a named leader in what the answer *states*;
    a "found no ..." line that merely mentions the term is not a finding)."""
    if fl.get('grave'):
        return 'grave finding'
    if fl.get('negative'):
        return 'the worker flagged a matter against the employer'
    if fl.get('large'):
        return 'large employer'
    if hide:
        return 'it would hide the employer'
    stated = ' '.join(x for t in summaries for x in split_sentences(t) if is_uncited_exempt_free(x))
    if NEGATIVE.search(stated):
        return 'a serious term in a stated finding'
    if PEOPLE.search(stated):
        return 'a named leader'
    return ''


def line_problems(g, nsources=None, urls=None, name=''):
    out = []
    for f in ('impact_summary', 'org_summary', 'qol_summary'):
        v = str(g.get(f) or '').strip()
        if words(v) < FLOORS[f]:
            out.append(f'{f}: {words(v)} words, at least {FLOORS[f]} (say what was and was not found; do not pad)')
        if len(v) > MAX_CHARS_BY_FIELD.get(f, MAX_CHARS):
            out.append(f'{f}: too long ({MAX_CHARS_BY_FIELD.get(f, MAX_CHARS)} characters at most)')
        for sentence in uncited_sentences(v)[:2]:
            out.append(f'{f}: a sentence cites no search result [n]: "{sentence[:80]}"')
        for sentence in unattributed_sentences(v, urls, name)[:2]:
            out.append(f'{f}: a sentence does not say which source it comes from ("an article from X says", "a Glassdoor review says", "the employer\'s own website says"): "{sentence[:80]}"')
        if nsources is not None:
            bad = sorted({int(x) for grp in CITATION.findall(v) for x in re.findall(r'\d+', grp) if not 1 <= int(x) <= nsources})
            if bad:
                out.append(f'{f}: cites {bad}, but this employer has results 1 to {nsources}')
        if '"' in v or '\u201c' in v:
            out.append(f'{f}: no quotation marks (the model\'s own words, never a quote)')
    out += R.line_problems(g)
    out += RC.problems(g.get('categories'))
    if isinstance(g.get('impact'), int) and g['impact'] >= 45:
        out += RC.second_chip_problem(g.get('categories'), 100)    # impact above 50 once balanced: a second real category (rubricCategories.md)
    fl = g.get('flags')
    if not isinstance(fl, dict) or not all(k in fl for k in ('negative', 'grave')):
        out.append('flags: {"negative": true/false, "grave": true/false} is required')
    return out


def file_sheet(sheet, path):
    db = connect()
    keys = [k for (k,) in db.execute('SELECT key FROM claims WHERE sheet = ?', (sheet,))]
    if not keys:
        raise SystemExit(f'no such sheet {sheet}')
    facts = employer_facts(keys)
    srcjson = dict(db.execute('SELECT key, results FROM sources WHERE key IN (%s)' % ','.join('?' * len(keys)), keys).fetchall())
    srcs = {k: [x['url'] for x in json.loads(r)] for k, r in srcjson.items()}
    nsrc = {k: len(v) for k, v in srcs.items()}
    urls = srcs
    stored, bad = 0, []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            g = json.loads(line)
        except Exception:
            bad.append(('(unparsable line)', ['not valid JSON']))
            continue
        key = str(g.get('key', '')).replace('## ', '', 1).strip()
        if key not in keys:
            bad.append((key or '(no key)', ['key is not on this sheet']))
            continue
        p = line_problems(g, nsrc.get(key), urls.get(key), facts[key][0] if key in facts else key)
        if p:
            bad.append((key, p))
            continue
        fl = g['flags']
        text = ' '.join(str(g[f]) for f in ('impact_summary', 'org_summary', 'qol_summary'))
        held = bool(hold_reason(fl, g['hide'], (g['impact_summary'], g['org_summary'], g['qol_summary'])))
        name = facts[key][0] if key in facts else key
        with db:
            cur = db.execute('INSERT OR IGNORE INTO answers (key, name, status, impact_summary, org_summary, qol_summary, impact, qol, org, overall, hide, why, categories, flags, worker, at, sources) '
                             'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                             (key, name, 'held' if held else 'ready', g['impact_summary'].strip(), g['org_summary'].strip(), g['qol_summary'].strip(), g['impact'], g['qol'], g['org'],
                              g['overall'], g['hide'], str(g['why']).strip()[:1200], json.dumps(g['categories']), json.dumps(fl), sheet, time.time(), srcjson.get(key)))
            db.execute("UPDATE claims SET state = 'done' WHERE key = ?", (key,))
            if cur.rowcount:
                try:
                    db.execute('DELETE FROM reviews WHERE key = ?', (key,))      # a rewritten answer is reviewed afresh
                except Exception:
                    pass
        stored += cur.rowcount
    done = {k for (k,) in db.execute('SELECT key FROM answers')}   # publishing is its own step (`publish`): it writes the shared employer cache
    return {'stored': stored, 'bad': bad, 'missing': [k for k in keys if k not in done]}


def publish():
    """Ready answers -> the employer cache (summaries) and the rubric store (grade, categories). Held ones wait for review."""
    db = connect()
    rows = db.execute("SELECT key, name, impact_summary, org_summary, qol_summary, impact, qol, org, overall, hide, why, categories, worker FROM answers WHERE status = 'ready'").fetchall()
    keys_now = [r[0] for r in rows]
    q_ = ','.join('?' * len(keys_now))
    stored_sources = dict(db.execute(f'SELECT key, sources FROM answers WHERE key IN ({q_})', keys_now).fetchall())      # only the answers being published
    table_sources = dict(db.execute(f'SELECT key, results FROM sources WHERE key IN ({q_})', keys_now).fetchall())
    if not rows:
        return 0
    rdb = R.connect()
    rdb.executescript(RC.DDL)
    sdb = sqlite3.connect(str(SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    db.execute('CREATE TABLE IF NOT EXISTS rewrite (key TEXT PRIMARY KEY, why TEXT)')
    rewriting = {k for (k,) in db.execute('SELECT key FROM rewrite')}
    now = time.time()
    n = 0
    for key, name, imp, org_s, qol_s, i, q, o, ov, h, why, cats, worker in rows:
        try:
            import vet as _VET      # the owner, 2026-11-16: a published answer is vetted like any submission; for an employer that already has a rubric grade it is STAGED for a rescore (a rewrite is never stored unscored)
            _cur = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            if _cur and (_cur[0] or '', _cur[1] or '', _cur[2] or '') != (org_s, imp, qol_s):
                _graded = rdb.execute('SELECT 1 FROM grades WHERE key = ?', (key,)).fetchone()
                _upd = {'org': org_s, 'impact': imp, 'qol': qol_s}
                if _graded:
                    if _VET.handled(key, _upd, 'handfix', sdb):
                        continue
                else:
                    _bad = _VET.admit(key, dict(_upd), 'publish', sdb, commit=True)
                    if _bad:
                        print(f'publish {key} held back by the vetting: ' + ' | '.join(_bad)[:400], file=sys.stderr)
                        continue
            with sdb:
                cur = sdb.execute("SELECT 1 FROM scraped_employer_cache WHERE employer_key = ?", (key,)).fetchone()
                if cur:
                    sdb.execute("UPDATE scraped_employer_cache SET ai_summary = ?, ai_impact_summary = ?, employee_qol_summary = ?, prompt_version = ?, updated_at_ms = ? WHERE employer_key = ?",
                                (org_s, imp, qol_s, PROMPT_VERSION, int(now * 1000), key))
                else:
                    sdb.execute("INSERT INTO scraped_employer_cache (employer_key, name, ai_summary, ai_red_flag_summary, ai_score, ai_red_flag_score, ai_impact_summary, ai_impact_score, "
                                "employee_qol_score, employee_qol_summary, prompt_version, ai_prompt, updated_at_ms) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (key, name, org_s, '', 0, 0, imp, 0, 0, qol_s, PROMPT_VERSION, 'lean', int(now * 1000)))
            with sdb:
                if stored_sources.get(key) or table_sources.get(key):
                    write_citations(sdb, key, stored_sources.get(key) or table_sources.get(key))
            # The owner, 2026-11-11: a rubric grade may only be made by a grader that has seen ALL the search evidence (python/rubric/evidence.py). The summary writer's own grade
            # carries no evidence receipt, so publishing no longer stores it: the employer is graded from a sheet (rubric_db.py claim) like any other, with its evidence on the sheet.
            with rdb:
                c = json.loads(cats)
                rdb.execute(('INSERT OR REPLACE' if key in rewriting else 'INSERT OR IGNORE') + ' INTO categories (key, c1, c2, c3, worker, at) VALUES (?,?,?,?,?,?)', (key, c[0], c[1], c[2], worker, now))
            with db:
                db.execute("UPDATE answers SET status = 'published', published_at = ? WHERE key = ?", (now, key))
            n += 1
        except Exception as error:
            print(f'publish {key}: {error}', file=sys.stderr)
    sdb.close()
    return n


def review():
    db = connect()
    rows = db.execute("SELECT key, name, impact, qol, org, overall, hide, flags, impact_summary, org_summary, qol_summary FROM answers WHERE status = 'held' ORDER BY at LIMIT 30").fetchall()
    for r in rows:
        print(f'## {r[0]} ({r[1]}) {r[2]}/{r[3]}/{r[4]} overall {r[5]} hide {r[6]} flags {r[7]}\n  WHAT: {r[8]}\n  RUN: {r[9]}\n  STAFF: {r[10]}\n')
    print(f'{len(rows)} shown; python3 python/lean/lean_db.py release KEY --note "what I checked" | discard KEY')


def set_status(key, status):
    db = connect()
    with db:
        db.execute('UPDATE answers SET status = ? WHERE key = ? AND status = ?', (status, key, 'held' if status != 'held' else 'ready'))
    if status == 'ready':
        publish()


def status():
    db = connect()
    q = db.execute('''SELECT count(*) FROM queue q LEFT JOIN answers a ON a.key = q.key LEFT JOIN claims c ON c.key = q.key
                      WHERE a.key IS NULL AND COALESCE(c.state, '') NOT IN ('nosearch', 'nojobs') AND COALESCE(c.attempts, 0) < 3''').fetchone()[0]
    nosearch = db.execute("SELECT count(*) FROM claims WHERE state = 'nosearch'").fetchone()[0]
    ans = dict(db.execute('SELECT status, count(*) FROM answers GROUP BY status').fetchall())
    open_ = db.execute("SELECT count(*) FROM claims WHERE state = 'open' AND at > ?", (time.time() - TTL,)).fetchone()[0]
    import agent_budget
    return {'queue': q, 'noSearchLeft': nosearch, 'searchStopped': STOP_FILE.read_text().strip() if STOP_FILE.exists() else None, 'claimedOpen': open_, 'answers': ans, 'spentUsd': round(agent_budget.spent(), 3), 'capUsd': agent_budget.cap(), 'run': agent_budget.run_id()}


def fixmedal(apply=False):
    """Part 2 of the 2026-11-06 goal: in every rubric-graded employer's summaries drop the sentences that cite nothing, and queue for a cited rewrite
    (the lean pipeline, ahead of its queue) the employers whose summaries are still under their floors or empty."""
    G = json.loads((ROOT / 'server' / 'cache' / 'rubric_grades.json').read_text())['grades']
    sdb = sqlite3.connect(str(SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    db = connect()
    db.execute('CREATE TABLE IF NOT EXISTS rewrite (key TEXT PRIMARY KEY, why TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS dropped_sentences (key TEXT, field TEXT, sentence TEXT, at REAL)')
    cols = {'org': 'ai_summary', 'impact': 'ai_impact_summary', 'qol': 'employee_qol_summary'}
    floors = {'impact': 100, 'org': 50, 'qol': 25}
    changed = dropped = 0
    rewrite = {}
    for key in G:
        r = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not r:
            rewrite[key] = 'no summaries in the cache'
            continue
        new, why = {}, []
        for f, t in zip(('org', 'impact', 'qol'), r):
            t = t or ''
            left = drop_uncited(t) if t else ''
            if left != t:
                for x in split_sentences(t):
                    if is_uncited(x) and apply:
                        db.execute("INSERT INTO dropped_sentences (key, field, sentence, at, dropped_at, dropped_by, failure_kind, reviewed, rule, review_note, reviewed_at) VALUES (?,?,?,?,?,'lean_db.publish','uncited',1,'uncited','a sentence with no citation: vet.uncited_sentences refuses it at admission',?)", (key, f, x, time.time(), time.time(), time.time()))
                    dropped += is_uncited(x)
                new[f] = left
            if words(left) < floors[f]:
                why.append(f'{f} {words(left)} words')
        if new and apply:
            import vet as _VET
            if _VET.handled(key, dict(new), 'dropuncited', sdb):      # staged for a rescore (the owner, 2026-11-16)
                continue
            sets = ', '.join(f'{cols[f]} = ?' for f in new)
            with sdb:
                sdb.execute(f'UPDATE scraped_employer_cache SET {sets}, updated_at_ms = ? WHERE employer_key = ?', [*new.values(), int(time.time() * 1000), key])
        changed += bool(new)
        if why:
            rewrite[key] = '; '.join(why)
    if apply:
        with db:
            db.executemany('INSERT OR REPLACE INTO rewrite VALUES (?,?)', list(rewrite.items()))
    print(f"{'applied' if apply else 'dry run'}: {changed} employers lose {dropped} uncited sentences; {len(rewrite)} go to a cited rewrite")


def rehold():
    """Re-run the hold rule over the held answers (it was fixed on 2026-11-06 to ignore "found no ..." lines): those with no remaining reason become ready."""
    db = connect()
    freed = kept = 0
    reasons = {}
    for key, imp, org_s, qol_s, hide, flags in db.execute("SELECT key, impact_summary, org_summary, qol_summary, hide, flags FROM answers WHERE status = 'held'").fetchall():
        why = hold_reason(json.loads(flags or '{}'), hide, (imp, org_s, qol_s))
        if why:
            kept += 1
            reasons[why] = reasons.get(why, 0) + 1
        else:
            with db:
                db.execute("UPDATE answers SET status = 'ready' WHERE key = ?", (key,))
            freed += 1
    print(f'{freed} held answers had no real reason and are ready; {kept} stay held: {reasons}')


def evidence_sources(results_json):
    """The sources of an answer in the shape the server serves to the citations drawer (CompanyScorecard EvidenceSource)."""
    out = []
    for r in json.loads(results_json or '[]'):
        host = re.sub(r'^https?://(?:www\d*\.)?', '', r.get('url') or '').split('/')[0].lower()
        out.append({'n': r['n'], 'domain': host, 'date': (r.get('date') or '')[:10], 'title': r.get('title') or host, 'url': r.get('url') or '',
                    'excerpt': r.get('excerpt') or '', 'section': 'Web search'})
    return out


def write_citations(sdb, key, results_json):
    sdb.execute('CREATE TABLE IF NOT EXISTS employer_citations (employer_key TEXT PRIMARY KEY, sources_json TEXT NOT NULL, updated_at_ms INTEGER NOT NULL)')
    sdb.execute('CREATE INDEX IF NOT EXISTS employer_citations_at ON employer_citations (updated_at_ms, employer_key)')      # optimize go green (2026-12-02): the audits' epoch() reads max(updated_at_ms), which sits after the blob (2 s a call, 2 ms indexed)
    sdb.execute('INSERT OR REPLACE INTO employer_citations (employer_key, sources_json, updated_at_ms) VALUES (?,?,?)',
                (key, json.dumps(evidence_sources(results_json), ensure_ascii=False), int(time.time() * 1000)))


def backfill_citations():
    """Writes employer_citations for every published or ready lean answer (answers.sources when stored with the answer, else the sources table)."""
    db = connect()
    sdb = sqlite3.connect(str(SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    n = 0
    src = {k: r for k, r in db.execute('SELECT key, results FROM sources')}
    for key, stored in db.execute("SELECT key, sources FROM answers WHERE status IN ('published', 'ready')").fetchall():
        results = src.get(key) or stored      # the sources table is the live list (morefacts.merge and the review-site searches append to it); answers.sources is the snapshot from when the answer was written, and rebuilding from it dropped every later source (2026-11-23: 301 employers cited numbers with no source)
        if not results:
            continue
        # 2026-12-10: older sources with no url live only in the stored list; a rewrite from the lean results dropped 153 of them from 111 employers whose summaries still cite them.
        old = sdb.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone()
        text = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        with sdb:
            write_citations(sdb, key, results)
            if old and text:
                cited = {int(x) for t in text for g in re.findall(r'\[([\d, ]+)\]', t or '') for x in re.findall(r'\d+', g)}
                now = json.loads(sdb.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone()[0])
                have = {int(x.get('n') or 0) for x in now}
                keep = [x for x in json.loads(old[0]) if int(x.get('n') or 0) in cited - have]
                if keep:
                    sdb.execute('UPDATE employer_citations SET sources_json = ? WHERE employer_key = ?',
                                (json.dumps(sorted(now + keep, key=lambda x: int(x.get('n') or 0)), ensure_ascii=False), key))
        n += 1
    sdb.close()
    print(f'wrote the citations of {n} answers')


def fixcites(apply=False):
    """Citation numbers that open no source (the go-green "citations resolve" check) are taken out of the summary; a sentence left with no citation is dropped,
    and an employer whose summary then falls under its floor is queued for a cited rewrite."""
    G = json.loads((ROOT / 'server' / 'cache' / 'rubric_grades.json').read_text())['grades']
    sdb = sqlite3.connect(str(SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    db = connect()
    db.execute('CREATE TABLE IF NOT EXISTS rewrite (key TEXT PRIMARY KEY, why TEXT)')
    cols = {'org': 'ai_summary', 'impact': 'ai_impact_summary', 'qol': 'employee_qol_summary'}
    floors = {'impact': 100, 'org': 50, 'qol': 25}
    fixed = queued = 0
    for key in G:
        r = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary, scorecard_json FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not r:
            continue
        c = sdb.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone()
        try:
            src = json.loads(c[0]) if c and c[0] else (json.loads(r[3]).get('sources', []) if r[3] else [])
        except Exception:
            src = []
        ok = {int(a['n']) for a in src if re.match(r'https?://', a.get('url') or '') or (a.get('domain') and a.get('title'))}
        new, short = {}, []
        for f, t in zip(('org', 'impact', 'qol'), r[:3]):
            t = t or ''
            if not t:
                continue
            bad = {int(x) for g_ in CITATION.findall(t) for x in re.findall(r'\d+', g_)} - ok
            if not bad:
                continue
            def strip(m):
                keep = [x for x in re.findall(r'\d+', m.group(1)) if int(x) in ok]
                return '[' + ', '.join(keep) + ']' if keep else ''
            out = []
            for x in split_sentences(t):
                y = re.sub(r'\s+([.,;:!?])', r'\1', CITATION.sub(strip, x)).strip()
                if is_uncited_exempt_free(x) and not CITATION.search(y) and CITATION.search(x):
                    continue          # every number it cited opens nothing: nothing backs the sentence
                out.append(y)
            new[f] = ' '.join(out)
            if words(new[f]) < floors[f]:
                short.append(f)
        if not new:
            continue
        fixed += 1
        if apply:
            import vet as _VET
            if _VET.handled(key, dict(new), 'stripcitations', sdb):      # staged for a rescore (the owner, 2026-11-16)
                continue
            sets = ', '.join(f'{cols[f]} = ?' for f in new)
            with sdb:
                sdb.execute(f'UPDATE scraped_employer_cache SET {sets}, updated_at_ms = ? WHERE employer_key = ?', [*new.values(), int(time.time() * 1000), key])
            if short:
                with db:
                    db.execute('INSERT OR REPLACE INTO rewrite VALUES (?,?)', (key, 'citations stripped: ' + ', '.join(short)))
                queued += 1
    print(f"{'applied' if apply else 'dry run'}: {fixed} employers had citations that open nothing; {queued} fall under a floor and go to a rewrite")


def withdraw(only=None):
    """The owner, 2026-11-06: every answer needs [n] citations and the medal-era length, so the first lean round (no citations, short) is given up:
    archived in `answers_uncited`, taken off the site (cache rows it inserted deleted, rows it overwrote set back below the site's gate), its rubric grades
    and categories removed, and its employers go back into the queue (their searches are cached, so a rewrite costs no new search)."""
    db = connect()
    db.execute('CREATE TABLE IF NOT EXISTS answers_uncited AS SELECT * FROM answers WHERE 0')
    published = [k for (k,) in db.execute("SELECT key FROM answers WHERE status = 'published'") if only is None or k in only]
    sdb = sqlite3.connect(str(SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    deleted = reset = 0
    for i in range(0, len(published), 500):
        chunk = published[i:i + 500]
        q = ','.join('?' * len(chunk))
        with sdb:
            deleted += sdb.execute(f"DELETE FROM scraped_employer_cache WHERE ai_prompt = 'lean' AND employer_key IN ({q})", chunk).rowcount
            reset += sdb.execute(f"UPDATE scraped_employer_cache SET prompt_version = '1.0' WHERE prompt_version = ? AND employer_key IN ({q})", [PROMPT_VERSION] + chunk).rowcount
    sdb.close()
    rdb = R.connect()
    rdb.executescript(RC.DDL)
    gone = 0
    for i in range(0, len(published), 500):
        chunk = published[i:i + 500]
        q = ','.join('?' * len(chunk))
        with rdb:
            gone += rdb.execute(f"DELETE FROM grades WHERE source = 'lean_pipeline' AND key IN ({q})", chunk).rowcount
            rdb.execute(f"DELETE FROM categories WHERE key IN ({q})", chunk)
            rdb.execute(f"DELETE FROM balanced WHERE key IN ({q})", chunk)
    with db:
        scope = '' if only is None else ' WHERE key IN (%s)' % ','.join('?' * len(only))
        args = [] if only is None else list(only)
        db.execute('INSERT OR REPLACE INTO answers_uncited SELECT * FROM answers' + scope, args)
        db.execute('DELETE FROM claims WHERE key IN (SELECT key FROM answers' + scope + ')', args)
        n = db.execute('DELETE FROM answers' + scope, args).rowcount
    print(f'archived {n} answers; cache rows deleted {deleted}, set back {reset}; rubric grades removed {gone}')


def _evidence_block(sheet_id, key):
    path = WORK / f'{sheet_id}.md'
    if not path.exists():
        return None
    text = path.read_text()
    marker = f'## {key}\n'
    i = text.find(marker)
    if i < 0:
        return None
    j = text.find('\n## ', i + len(marker))
    return text[i:j if j > 0 else len(text)]


def review_claim(reviewer, scope='rewrite', n=6):
    """A sheet of held answers for a reviewer (haiku): each with the evidence it was written from. Grave findings stay for a person."""
    db = connect()
    db.execute('CREATE TABLE IF NOT EXISTS reviews (key TEXT PRIMARY KEY, reviewer TEXT, sheet TEXT, at REAL, verdict TEXT, note TEXT)')
    if 'pass' not in {r[1] for r in db.execute('PRAGMA table_info(reviews)')}:      # a column check, not a failing ALTER: no write lock on every claim (2026-11-16)
        db.execute('ALTER TABLE reviews ADD COLUMN pass INTEGER DEFAULT 1')
    db.execute('CREATE TABLE IF NOT EXISTS rewrite (key TEXT PRIMARY KEY, why TEXT)')
    db.isolation_level = None
    db.execute('BEGIN IMMEDIATE')
    now = time.time()
    where = "AND a.key IN (SELECT key FROM rewrite)" if scope in ('rewrite', 'rewrite2', 'rewrite3') else ''
    second = scope in ('rewrite2', 'rewrite3', 'keeps')
    third = scope == 'rewrite3'
    fourth = scope == 'keeps'        # the owner, 2026-11-06: Haiku reviewers may release findings against an employer (grave ones too) when every claim holds      # second opinion on the first reviewer's `keep` (a stated matter) for the medal-era employers whose summaries are blank until released
    cond, params = (("r.verdict = 'keep' AND COALESCE(r.pass, 1) < 4", ()) if fourth else ("r.verdict = 'keep' AND COALESCE(r.pass, 1) IN (1, 2)", ()) if third else ("r.verdict = 'keep' AND COALESCE(r.pass, 1) = 1", ()) if second else ('(r.key IS NULL OR (r.verdict IS NULL AND r.at < ?))', (now - TTL,)))
    rows = db.execute(f"""SELECT a.key, a.name, a.impact_summary, a.org_summary, a.qol_summary, a.impact, a.qol, a.org, a.overall, a.hide, a.why, a.categories, a.flags, c.sheet
                         FROM answers a LEFT JOIN claims c ON c.key = a.key LEFT JOIN reviews r ON r.key = a.key
                         WHERE a.status = 'held' {where} AND {cond}
                         ORDER BY a.at LIMIT 200""", params).fetchall()
    picked = []
    for row in rows:
        picked.append(row)
        if len(picked) >= n:
            break
    if not picked:
        db.execute('COMMIT')
        return None
    sid = 'review-' + time.strftime('%Y%m%d-%H%M%S') + '-' + R.sha(reviewer, str(now))[:6]
    out = []
    for r in picked:
        db.execute('INSERT OR REPLACE INTO reviews (key, reviewer, sheet, at, pass) VALUES (?,?,?,?,?)', (r[0], reviewer, sid, now, 4 if fourth else 3 if third else 2 if second else 1))
        ev = _evidence_block(r[13], r[0]) or '(evidence sheet not found: reject this answer)'
        out.append(f"## {r[0]}  ({r[1]})\nFLAGS: {r[12]}\nGRADE: impact {r[5]}, qol {r[6]}, org {r[7]}, overall {r[8]}, hide {r[9]}; WHY: {r[10]}\nCATEGORIES: {r[11]}\n"
                   f"ANSWER (impact_summary): {r[2]}\nANSWER (org_summary): {r[3]}\nANSWER (qol_summary): {r[4]}\nEVIDENCE (the search results the answer was written from; [n] is the result number):\n{ev}\n")
    db.execute('COMMIT')
    WORK.mkdir(parents=True, exist_ok=True)
    path = WORK / f'{sid}.md'
    path.write_text('\n'.join(out))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(WORK / f'{sid}.jsonl'), 'count': len(picked)}


def review_file(sheet, path):
    """Verdict lines {"key", "verdict": "release"|"reject", "note"}: release needs a note saying what was checked; reject sends the employer back to the queue."""
    db = connect()
    keys = {k for (k,) in db.execute('SELECT key FROM reviews WHERE sheet = ?', (sheet,))}
    done = rejected = released = 0
    bad = []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            v = json.loads(line)
        except Exception:
            bad.append('(unparsable line)')
            continue
        key = str(v.get('key', '')).replace('## ', '', 1).strip()
        verdict, note = v.get('verdict'), str(v.get('note') or '').strip()
        if key not in keys:
            bad.append(f'{key}: not on this review sheet')
            continue
        if verdict not in ('release', 'reject', 'keep') or len(note) < 40:
            bad.append(f'{key}: verdict must be release, reject or keep, with a note of at least 40 characters saying what you checked')
            continue
        drops = [str(x) for x in (v.get('drop') or []) if str(x).strip()]
        if verdict == 'release' and drops:       # remove the sentences that contain these phrases, then check the floors still hold
            row = db.execute('SELECT impact_summary, org_summary, qol_summary FROM answers WHERE key = ?', (key,)).fetchone()
            new = [' '.join(x for x in split_sentences(t) if not any(d in x for d in drops)) for t in row]
            if any(words(t) < FLOORS[f] for t, f in zip(new, ('impact_summary', 'org_summary', 'qol_summary'))):
                bad.append(f'{key}: dropping those sentences leaves a summary under its floor; reject it instead')
                continue
            with db:
                db.execute('UPDATE answers SET impact_summary = ?, org_summary = ?, qol_summary = ? WHERE key = ?', (*new, key))
        with db:
            db.execute('UPDATE reviews SET verdict = ?, note = ? WHERE key = ?', (verdict, note, key))
            if verdict == 'release':
                db.execute("UPDATE answers SET status = 'ready' WHERE key = ? AND status = 'held'", (key,))
                released += 1
            elif verdict == 'keep':
                pass          # stays held for a person: a stated matter against the employer
            else:
                db.execute('INSERT OR REPLACE INTO answers_uncited SELECT * FROM answers WHERE key = ?', (key,))
                db.execute('DELETE FROM answers WHERE key = ?', (key,))
                db.execute("UPDATE claims SET state = 'retry', attempts = 0 WHERE key = ?", (key,))
                rejected += 1
        done += 1
    return {'filed': done, 'released': released, 'rejected': rejected, 'bad': bad, 'missing': sorted(k for k in keys if not db.execute('SELECT verdict FROM reviews WHERE key = ?', (k,)).fetchone()[0])}


def release(sheet):
    db = connect()
    with db:
        db.execute("DELETE FROM claims WHERE sheet = ? AND key NOT IN (SELECT key FROM answers)", (sheet,))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('build-queue'); a.add_argument('--limit', type=int)
    a = sub.add_parser('claim'); a.add_argument('worker'); a.add_argument('--n', type=int, default=SHEET)
    a = sub.add_parser('file'); a.add_argument('sheet'); a.add_argument('path')
    a = sub.add_parser('release'); a.add_argument('sheet')
    sub.add_parser('review'); sub.add_parser('status'); sub.add_parser('publish'); sub.add_parser('withdraw'); a = sub.add_parser('fixcites'); a.add_argument('--apply', action='store_true'); sub.add_parser('citations'); sub.add_parser('rehold'); a = sub.add_parser('review-claim'); a.add_argument('reviewer'); a.add_argument('--scope', default='rewrite'); a.add_argument('--n', type=int, default=6); a = sub.add_parser('review-file'); a.add_argument('sheet'); a.add_argument('path'); sub.add_parser('withdraw-unattributed'); a = sub.add_parser('fixmedal'); a.add_argument('--apply', action='store_true'); a = sub.add_parser('topup'); a.add_argument('--limit', type=int)
    a = sub.add_parser('discard'); a.add_argument('key')
    a = sub.add_parser('hold-release'); a.add_argument('key'); a.add_argument('--note', required=True)
    x = p.parse_args()
    if x.cmd == 'build-queue':
        print('queued %d employers (%d already have usable summaries and go to the rubric queue)' % build_queue(x.limit))
    elif x.cmd == 'claim':
        r = claim(x.worker, x.n)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif x.cmd == 'file':
        r = file_sheet(x.sheet, x.path)
        print(f"stored {r['stored']}, rejected {len(r['bad'])}, still unanswered {len(r['missing'])}")
        for k, pr in r['bad']:
            print(f'  rejected {k}: {"; ".join(pr)}')
        for k in r['missing'][:20]:
            print(f'  missing {k}')
    elif x.cmd == 'release':
        release(x.sheet)
    elif x.cmd == 'review':
        review()
    elif x.cmd == 'publish':
        print(publish())
    elif x.cmd == 'topup':
        topup(x.limit)
    elif x.cmd == 'fixcites':
        fixcites(x.apply)
    elif x.cmd == 'fixmedal':
        fixmedal(x.apply)
    elif x.cmd == 'review-claim':
        r = review_claim(x.reviewer, x.scope, x.n)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif x.cmd == 'review-file':
        r = review_file(x.sheet, x.path)
        print(f"filed {r['filed']}: released {r['released']}, rejected {r['rejected']}, still unreviewed {len(r['missing'])}")
        for b in r['bad']:
            print('  rejected line:', b)
    elif x.cmd == 'citations':
        backfill_citations()
    elif x.cmd == 'rehold':
        rehold()
    elif x.cmd == 'withdraw-unattributed':
        db = connect()
        srcs = {k: [u['url'] for u in json.loads(r)] for k, r in db.execute('SELECT key, results FROM sources')}
        bad = {k for k, nm, a, b, c in db.execute('SELECT key, name, impact_summary, org_summary, qol_summary FROM answers')
               if any(unattributed_sentences(t, srcs.get(k), nm) for t in (a, b, c))}
        print(len(bad), 'answers do not name their sources; withdrawing them for a rewrite')
        if bad:
            withdraw(bad)
    elif x.cmd == 'withdraw':
        withdraw()
    elif x.cmd == 'discard':
        set_status(x.key, 'discarded')
    elif x.cmd == 'hold-release':
        print('read the answer first (review); noted:', x.note)
        set_status(x.key, 'ready')
    else:
        print(json.dumps(status()))


if __name__ == '__main__':
    main()
