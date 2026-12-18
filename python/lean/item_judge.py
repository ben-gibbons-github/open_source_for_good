"""The judge of every search result about an employer (the owner, 2026-11-18, popup: "judge every fact as matching the employer or not ... three required ratings for each search result:
does this match, yes or no; if no, nothing else; if yes, score it 1-10 on importance and say yes or no if it is critical ... a judge rubric shared between all judges").

Every stored LEAN search result (evidence.lean_items: the lean answer's sources, else the lean stored results; the owner's popup choice, 2026-11-18) of a visible employer is judged under ONE shared rubric (judgeRubric.md, python/lean/judge_rubric.py: version and hash): match yes/no; for a match,
importance 1 to 10 and critical yes/no. Each judgement is stored in lean.sqlite item_ratings with the rubric version and hash it was made under; one under an older text is stale and is judged
again, and go green step 4 asserts that no stored judgement is stale. The coverage checks (impact_coverage.py, qol_findings.py, qol_ratings.py) read the judgements through Selector / no_set:

    - an item judged NOT a match is not about the employer: it never counts (no_set); a rating reading whose page is not a match is "unusable";
    - the REQUIRED items of an employer's summary are its critical matching items (an item not judged yet is required until it is: step 4 flags it); importance orders what writers offer first;
    - items writers tried and could not file stay exempt (not_fileable), and addfacts flips such an item to not critical (not a match when its source was not the employer).
The old per-kind yes/no judgements (item_judgements) are legacy and no longer read.

    bash python/lean/dbc.sh py lean/item_judge.py plan                       # search results not judged under the latest rubric
    bash python/lean/dbc.sh py lean/item_judge.py claim WORKER [--n 40]      # a sheet of results to read (the rubric is printed at its top)
    bash python/lean/dbc.sh py lean/item_judge.py file SHEET OUT_FILE        # lines {"key","n","match","importance","critical","rubric","rhash"}
    bash python/lean/dbc.sh py lean/item_judge.py release SHEET
    bash python/lean/dbc.sh py lean/item_judge.py release-stale [MINUTES]   # one-shot: free every lease older than MINUTES (default 5; 0 = all) so a stuck lease never blocks the last items (the owner, 2026-11-21)
    bash python/lean/dbc.sh py lean/item_judge.py status
"""
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import judge_rubric as JR

TTL = 30 * 60
KIND = 'all'      # the one claim / plan kind: every search result is judged the same way, whatever it is about
KINDS = ('impact', 'staff')
AUDIT_KINDS = KINDS + ('rating',)      # the coverage categories that read the judgements
TODO = HERE / 'item_judge_todo_all.json'
FACT_KIND = {'qolrating': 'rating', 'qolfinding': 'staff', 'impactverified': 'impact', 'impactdoeswell': 'impact', 'floor': 'impact'}      # addfacts fact kinds -> coverage categories


DB_OVERRIDE = None      # the self-test points the judge tables (item_ratings, item_judge_claims) at a scratch file while it writes a FAKE employer's rows, so it never waits on the pools' write lock in lean.sqlite (2026-12-03); None = lean.sqlite


def _path():
    import lean_db as L
    return DB_OVERRIDE or L.DB


def _db():
    c = sqlite3.connect(str(_path()), timeout=120)
    have = {n for (n,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if 'item_ratings' not in have:
        c.execute('CREATE TABLE IF NOT EXISTS item_ratings (key TEXT, n INTEGER, match INTEGER, importance INTEGER, critical INTEGER, rubric TEXT, rhash TEXT, at REAL, sheet TEXT, PRIMARY KEY (key, n))')
        c.execute('CREATE INDEX IF NOT EXISTS item_ratings_rhash ON item_ratings (rhash)')
        c.execute('CREATE INDEX IF NOT EXISTS item_ratings_key_n_at ON item_ratings(key, n, at)')      # speed only: the audits' per-employer fingerprint reads the index alone
    if 'item_judge_claims' not in have:
        c.execute('CREATE TABLE IF NOT EXISTS item_judge_claims (key TEXT, n INTEGER, kind TEXT, sheet TEXT, at REAL, PRIMARY KEY (key, n, kind))')
    if 'item_judgements' not in have:
        c.execute('CREATE TABLE IF NOT EXISTS item_judgements (key TEXT, n INTEGER, kind TEXT, yes INTEGER, at REAL, sheet TEXT, rank INTEGER, theme TEXT, PRIMARY KEY (key, n, kind))')      # legacy, no longer read
    return c


def not_fileable_set(kind):
    """{(key, n)} writers TRIED and could not file (python/lean/addfacts.py notfileable; the owner, 2026-11-16: 'tried, not fileable' items are exempt from the coverage checks, with their reasons stored and reversible)."""
    try:
        c = _db()
        have = {n for (n,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if 'not_fileable' not in have:
            return set()
        kinds = [k for k, v in FACT_KIND.items() if v == kind]
        return {(k, int(n)) for k, n in c.execute('SELECT key, n FROM not_fileable WHERE kind IN (%s)' % ','.join('?' * len(kinds)), kinds)}
    except Exception:
        return set()


def not_fileable_counts():
    return {k: len(not_fileable_set(k)) for k in ('impact', 'staff', 'rating')}


_RC = {'at': 0.0, 'h': None, 'v': None}


_SIG = {}


def _sig():
    """A cheap signature of item_ratings (the newest rowid: every rating write is an INSERT OR REPLACE, which takes a new rowid). optimize go green (2026-11-21): the 60 s cache reloaded 1.7 million rows (3 to 6 CPU
    seconds, over the daemon's 5 s budget) every minute even when nobody had rated anything; a reload is now needed only when a rating was written, or after an hour."""
    try:
        if 'c' not in _SIG:
            _SIG['c'] = sqlite3.connect(str(_path()), timeout=120, check_same_thread=False)
        return _SIG['c'].execute('SELECT MAX(rowid) FROM item_ratings').fetchone()[0]
    except Exception:
        return None


def _fresh(slot, h):
    """True while a cache slot may be reused: same rubric, and (within 60 s) or (no rating written since, within an hour)."""
    if slot['v'] is None or slot['h'] != h:
        return False
    age = time.time() - slot['at']
    if age < 60:
        return True
    return age < 3600 and slot.get('sig') is not None and slot.get('sig') == _sig()


_GEN = [0]      # bumped by every write in this process: a _KeyRatings view drops its per-employer rows when it changes


def _drop_cache():
    _RC['v'] = None
    _NM['v'] = None
    _GEN[0] += 1


def _ratings():
    """{(key, n): (match, importance, critical)} the judgements made under the LATEST rubric (a stale one is as good as none)."""
    # cached for 60 s and dropped by every write in this process (rate, mark_dead): each coverage check builds a Selector, and loading 250,000 rows each time made every vetting and filing take seconds of CPU (the daemon-speed check, 2026-11-18)
    h = JR.hash12()
    if _fresh(_RC, h):
        return _RC['v']
    try:
        v = {(k, int(n)): (bool(m), imp, None if cr is None else bool(cr)) for k, n, m, imp, cr in _db().execute('SELECT key, n, match, importance, critical FROM item_ratings WHERE rhash = ?', (JR.hash12(),))}
        _RC.update({'at': time.time(), 'h': h, 'v': v, 'sig': _sig()})
        return v
    except Exception:
        return {}


def rate(key, n, match, importance=None, critical=None, sheet=''):
    """Stores one judgement under the latest rubric (the judge's filing and addfacts' flip of an item a writer could not file)."""
    ver, h = JR.current()
    c = _db()
    c.execute('INSERT OR REPLACE INTO item_ratings (key, n, match, importance, critical, rubric, rhash, at, sheet) VALUES (?,?,?,?,?,?,?,?,?)',
              (key, int(n), 1 if match else 0, importance if match else None, (1 if critical else 0) if match else None, ver, h, time.time(), sheet))
    c.commit()
    _drop_cache()


def flip(key, n, not_a_match=False, sheet='rewrite-reject'):
    """A writer could not file this result (the owner, 2026-11-18: "flip any item that gets rejected during rewrite from judged yes to judged no"): it becomes NOT critical, and NOT a match when its source was not
    the employer. Keeps the importance it had; stored under the latest rubric so go green step 4 counts it as judged."""
    ver, h = JR.current()
    c = _db()
    row = c.execute('SELECT match, importance FROM item_ratings WHERE key = ? AND n = ? AND rhash = ?', (key, int(n), h)).fetchone()
    if not_a_match:
        c.execute('INSERT OR REPLACE INTO item_ratings (key, n, match, importance, critical, rubric, rhash, at, sheet) VALUES (?,?,0,NULL,NULL,?,?,?,?)', (key, int(n), ver, h, time.time(), sheet))
    else:
        imp = int(row[1]) if row and row[0] and row[1] else 1
        c.execute('INSERT OR REPLACE INTO item_ratings (key, n, match, importance, critical, rubric, rhash, at, sheet) VALUES (?,?,1,?,0,?,?,?,?)', (key, int(n), imp, ver, h, time.time(), sheet))
    c.commit()
    _drop_cache()


def mark_dead(pairs, sheet='dead-link'):
    """The owner, 2026-11-18: "if a link goes dead, it should be marked as the lowest rating and a NO for not relevant as soon as we detect that it is dead": each (key, n) of a dead source becomes NOT a match (the NO), importance 1 (the lowest), not critical, under the latest rubric (so step 4 counts it as judged). Returns how many."""
    ver, h = JR.current()
    c = _db()
    n = 0
    wrote = False
    for key, i in pairs:
        n += 1
        # optimize go green (2026-12-02): a row that already says exactly this under the latest rubric is LEFT ALONE. Re-stamping its time on every sync made 600+ employers look changed on every go green run,
        # so their audit chunks were recomputed each time.
        row = c.execute('SELECT match, importance, critical, rubric, rhash FROM item_ratings WHERE key = ? AND n = ?', (key, int(i))).fetchone()
        if row is not None and tuple(row) == (0, 1, 0, ver, h):
            continue
        c.execute('INSERT OR REPLACE INTO item_ratings (key, n, match, importance, critical, rubric, rhash, at, sheet) VALUES (?,?,0,1,0,?,?,?,?)', (key, int(i), ver, h, time.time(), sheet))
        wrote = True
    if wrote:
        c.commit()
        _drop_cache()
    return n


def no_set(kind):
    """{(key, n)} judged NOT a match for the employer, plus the items writers tried and could not file: the coverage checks never ask for them."""
    return _not_match() | not_fileable_set(kind)


_NM = {'at': 0.0, 'h': None, 'v': None}


def _not_match():
    """{(key, n)} judged NOT a match under the latest rubric. optimize go green (2026-11-21): once all 1.7 million results are judged, no_set() went through _ratings() (every row, with its importance and
    critical flag) and held the daemon's lock for 15 s+ on each reload (a negatives filing took 206 s under load). The NOT-match rows alone are about a fifth of them and need no other column; same 60 s cache,
    dropped by every write in this process; the decision is exactly the one it was."""
    h = JR.hash12()
    if _fresh(_NM, h):
        return _NM['v']
    try:
        v = {(k, int(n)) for k, n in _db().execute('SELECT key, n FROM item_ratings WHERE rhash = ? AND match = 0', (h,))}
        _NM.update({'at': time.time(), 'h': h, 'v': v, 'sig': _sig()})
        return v
    except Exception:
        return set()


class _KeyRatings:
    """A dict-like view of the ratings that reads ONE employer's rows when it is first asked about it (optimize go green, 2026-11-21: Selector() loaded all 1.7 million ratings, 1.6 CPU seconds in every fresh process,
    so the live_kinds parity check and every filing sat at their CPU limits). get((key, n)) answers exactly what item_judge._ratings() would: (match, importance, critical) under the latest rubric, else None."""

    def __init__(self):
        self.c = sqlite3.connect(str(_path()), timeout=120, check_same_thread=False)
        self.pid = os.getpid()
        self.h = JR.hash12()
        self.rows = {}
        self.gen = _GEN[0]

    def get(self, kn, default=None):
        key = kn[0]
        if self.gen != _GEN[0]:      # a rating was written in this process since: read again (what _ratings() gives after _drop_cache)
            self.rows.clear()
            self.gen = _GEN[0]
            self.h = JR.hash12()
        d = self.rows.get(key)
        if d is None:
            if len(self.rows) > 4000:
                self.rows.clear()
            d = {(key, int(n)): (bool(m), imp, None if cr is None else bool(cr)) for n, m, imp, cr, rh in self.c.execute('SELECT n, match, importance, critical, rhash FROM item_ratings WHERE key = ?', (key,)) if rh == self.h}
            self.rows[key] = d
        return d.get(kn, default)


class Selector:
    """The judge's ratings as the coverage checks use them: `(key, n) in sel` = not about the employer (or tried and not fileable); `required(key, nums)` = the items the summary must carry:
    the critical matching items (an item not judged yet is neutral: step 4 demands every result is judged before step 6 is read). Importance orders what writers offer first, it does not cap the set."""

    def __init__(self, kind):
        self.kind = kind
        self.v = _KeyRatings()      # per-employer reads, not the whole table
        self.nf = not_fileable_set(kind)      # tried, not fileable: exempt from the coverage checks

    def __contains__(self, kn):
        r = self.v.get(kn)
        return (r is not None and not r[0]) or kn in self.nf

    def __bool__(self):
        return True

    def required(self, key, nums):
        out = []
        for n in nums:
            if (key, n) in self.nf:
                continue
            r = self.v.get((key, n))
            if r is not None and r[0] and r[2]:      # critical and a match; an item not judged yet is NOT required (neutral during a re-judge: step 4 demands every result judged before step 6 is read)
                out.append(n)
        return sorted(out)

    def importance(self, key, n):
        r = self.v.get((key, n))
        return int(r[1]) if r and r[1] is not None else 0


def selector(kind):
    return Selector(kind)


def _digest_of(rows):
    return hashlib.sha1(json.dumps(sorted(rows), default=str).encode()).hexdigest()[:10]


def verdict_digests(kind, _full=False):
    """{employer key: digest of its stored judgements}: part of what a chunk of an audit depends on (chunkmemo.py)."""
    # Speed only (optimize go green, 2026-12-03): building the digests loads all ~1.7 million ratings (3 to 6 CPU s) in every audit process; the finished digests are kept in work/verdict_digests.json under an exact
    # write signature (every item_ratings write, a REPLACE included, takes a new rowid, a delete changes the count; same for not_fileable) plus the rubric hash and this file's own text, so they are the same values.
    # Second step (same day): while pools write judgements all day the whole signature changes every minute; when only the item_ratings part of it changed, the digests of the employers whose (row count, highest rowid)
    # differ from the stored ones are recomputed from their own rows and every other digest is kept (the same writes the signature already relies on: INSERT OR REPLACE and DELETE); `_full` forces the old whole rebuild.
    sig = None
    parts = None
    try:
        c = _db()
        t_sig = time.time()
        fh = hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:10]
        ir, nf = c.execute('SELECT count(*), max(rowid) FROM item_ratings').fetchone(), c.execute('SELECT count(*), max(rowid), max(at) FROM not_fileable').fetchone()
        sig = repr((kind, JR.hash12(), ir, nf, fh))
        parts = repr((kind, JR.hash12(), nf, fh))
        _vp = Path(__file__).resolve().parent / 'work' / 'verdict_digests.json'
        _all = json.loads(_vp.read_text()) if _vp.exists() else {}
        ent = _all.get(kind, {})
        if ent.get('sig') == sig and not _full:
            return ent['d']
        if not _full and ent.get('parts') == parts and isinstance(ent.get('per'), dict):
            cur = {k: [n, r] for k, n, r in c.execute('SELECT key, count(*), max(rowid) FROM item_ratings GROUP BY key')}
            old = ent['per']
            changed = [k for k in set(cur) | set(old) if cur.get(k) != old.get(k)]
            out = dict(ent['d'])
            nfk = {}
            for k, n in not_fileable_set(kind):
                nfk.setdefault(k, []).append(n)
            h = JR.hash12()
            for k in changed:
                v = [(int(n), int(bool(m)), imp, None if cr is None else int(bool(cr))) for n, m, imp, cr in c.execute('SELECT n, match, importance, critical FROM item_ratings WHERE key = ? AND rhash = ?', (k, h))]
                v += [(n, 2, 0, None) for n in nfk.get(k, [])]
                if v:
                    out[k] = _digest_of(v)
                else:
                    out.pop(k, None)

            _all = json.loads(_vp.read_text()) if _vp.exists() else {}
            _all[kind] = {'sig': sig, 'parts': parts, 'per': cur, 'd': out}
            _tmp = _vp.with_suffix(f'.{__import__("os").getpid()}.tmp')
            _tmp.write_text(json.dumps(_all))
            __import__('os').replace(_tmp, _vp)
            return out
    except Exception:
        sig = None
    per = None
    _RC['v'] = None      # the ratings are read AFTER the per-employer counts below, so a digest is never older than the counts stored beside it
    t_per = time.time()
    try:
        per = {k: [n, r] for k, n, r in _db().execute('SELECT key, count(*), max(rowid) FROM item_ratings GROUP BY key')}      # taken BEFORE the ratings are read: a write in between shows up as a change next time
    except Exception:
        per = None
    g = {}
    for (k, n), (m, imp, cr) in _ratings().items():
        g.setdefault(k, []).append((n, int(m), imp, None if cr is None else int(cr)))
    for k, n in not_fileable_set(kind):
        g.setdefault(k, []).append((n, 2, 0, None))
    out = {k: _digest_of(v) for k, v in g.items()}
    try:
        if sig is not None and _RC['at'] >= t_sig and _RC['at'] >= t_per and not _full:      # only digests built from ratings read after the signature was taken
            _vp = Path(__file__).resolve().parent / 'work' / 'verdict_digests.json'
            _all = json.loads(_vp.read_text()) if _vp.exists() else {}
            _all[kind] = {'sig': sig, 'parts': parts, 'per': per, 'd': out}
            _tmp = _vp.with_suffix(f'.{__import__("os").getpid()}.tmp')
            _tmp.write_text(json.dumps(_all))
            __import__('os').replace(_tmp, _vp)
    except Exception:
        pass
    return out


_CTX = {}


def _audit_one(key):
    """One employer's contribution to the audit: (search results, not judged under the latest rubric, matching results without a valid importance and critical, stale judgements, example). Runs in a worker process."""
    import evidence as EV
    items = EV.lean_items(key)
    if not items:
        return None
    r = _CTX["R"]
    if r is None:      # speed only: read this employer's ratings (exactly what _ratings() holds for it) in the worker, per process, instead of loading all 1.7 million in the parent when every chunk is reused
        r = _CTX["R"] = _KeyRatings()
    elif isinstance(r, _KeyRatings) and r.pid != os.getpid():
        r = _CTX["R"] = _KeyRatings()
    unjudged = bad = 0
    for x in items:
        v = r.get((key, int(x.get('n') or 0)))
        if v is None:
            unjudged += 1
        elif v[0] and (v[1] is None or not 1 <= int(v[1]) <= 10 or v[2] is None):
            bad += 1
    stale = _CTX['stale'].get(key, 0)
    return (len(items), unjudged, bad, stale, f'{key}: {unjudged} of {len(items)} search results not judged under the latest rubric, {bad} badly rated, {stale} stale' if (unjudged or bad or stale) else '')


def audit():
    """Step 4 of go green: every search result of every visible employer has its three ratings under the LATEST shared rubric (match; for a match importance 1-10 and critical), no stored judgement
    carries an older rubric, and the rubric file is the locked text. Chunks of 100 employers in worker processes with a memory of the clean chunks (chunkmemo.py)."""
    import lean_db as L
    import chunkmemo as CM
    import os
    G = L.visible_grades()
    ver, h = JR.current()
    _CTX["R"] = None
    stale = {}
    try:
        for k, n in _db().execute('SELECT key, COUNT(*) FROM item_ratings WHERE rhash != ? GROUP BY key', (h,)):
            stale[k] = n
    except Exception:
        pass
    _CTX['stale'] = stale
    vd = verdict_digests('impact')
    dg = {k: hashlib.sha1(json.dumps([vd.get(k, ''), stale.get(k, 0)]).encode()).hexdigest()[:10] for k in G}

    def clean(res):
        return not res or (res[1] == 0 and res[2] == 0 and res[3] == 0)
    res, stc = CM.run('item_judge', sorted(G), _audit_one, lambda k: f'{k}|{dg.get(k, "")}|{h}', clean, max(1, min(8, (os.cpu_count() or 4) - 2)), [__file__], per_key=True, key_of=lambda k: k, reach=(__file__, ['_audit_one'], 'item_judge'))
    S = dict(employers=0, items=0, unjudged=0, badShape=0, staleRubric=0, employersIncomplete=0, examples=[])
    for r in res:
        if not r:
            continue
        n, unj, bad, st, ex = r
        S['employers'] += 1
        S['items'] += n
        S['unjudged'] += unj
        S['badShape'] += bad
        S['staleRubric'] += st
        if unj or bad or st:
            S['employersIncomplete'] += 1
            if len(S['examples']) < 6:
                S['examples'].append(ex)
    return {'all': S, 'rubric': {'version': ver, 'hash': h, 'locked': JR.locked_ok()}, 'chunks': stc}


def plan(kind=KIND):
    """The todo: (key, n) of every search result of a visible employer with no judgement under the latest rubric (the text is read at claim time)."""
    import lean_db as L
    import evidence as EV
    c = _db()
    done = {(k, int(n)) for k, n in c.execute('SELECT key, n FROM item_ratings WHERE rhash = ?', (JR.hash12(),))}
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    todo = []
    for (key,) in s.execute('SELECT employer_key FROM scraped_employer_cache ORDER BY employer_key'):
        if key not in G:
            continue
        for x in EV.lean_items(key):
            n = int(x.get('n') or 0)
            if (key, n) not in done:
                todo.append([key, n])
    s.close()
    TODO.write_text(json.dumps(todo))
    print(f'{len(todo)} all items to judge ({len(done)} judged)')


def open_count():
    """Items `claim` can still serve out of the plan snapshot: not judged under the latest rubric since the plan was made, not leased, and still in the employer's evidence. The daemon's pending_jobs / nag use this, so the counter drops as pools judge instead of staying at the plan's number until the next re-plan."""
    import lean_db as L
    import evidence as EV
    todo = json.loads(TODO.read_text()) if TODO.exists() else []
    if not todo:
        return 0
    c = _db()
    h = JR.hash12()
    now = time.time()
    busy = {(k, int(i)) for k, i in c.execute('SELECT key, n FROM item_judge_claims WHERE at > ?', (now - TTL,))}
    left, bykey = [], {}
    for k, i in todo:
        if (k, int(i)) in busy:
            continue
        if c.execute('SELECT 1 FROM item_ratings WHERE key = ? AND n = ? AND rhash = ?', (k, i, h)).fetchone():
            continue
        left.append((k, int(i)))
        bykey.setdefault(k, set())
    for k in bykey:
        bykey[k] = {int(x.get('n') or 0) for x in EV.lean_items(k)}
    return sum(1 for k, i in left if i in bykey[k])


def claim(worker, kind=KIND, n=40):
    import lean_db as L
    import evidence as EV
    c = _db()
    todo = json.loads(TODO.read_text()) if TODO.exists() else []
    if len(todo) > 1:      # 2026-11-21: every worker scanned the list from its front, so concurrent workers all picked the same first items; with the claims now checked under a lock only the first kept them and the rest got "NO MORE WORK" with a million items left. Each claim starts at a random place in the list (wrapping round), so concurrent workers take different items.
        import random
        _off = random.randrange(len(todo))
        todo = todo[_off:] + todo[:_off]
    now = time.time()
    ver, h = JR.current()
    busy = {(k, int(i)) for k, i in c.execute('SELECT key, n FROM item_judge_claims WHERE at > ?', (now - TTL,))}
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    cache, picks = {}, []
    for k, i in todo:
        if (k, i) in busy:
            continue
        if c.execute('SELECT 1 FROM item_ratings WHERE key = ? AND n = ? AND rhash = ?', (k, i, h)).fetchone():
            continue
        if k not in cache:
            row = s.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone()
            cache[k] = ((row[0] if row else '') or k, {int(x.get('n') or 0): x for x in EV.lean_items(k)})
        if i not in cache[k][1]:
            continue      # the result is gone (thrown out as an invalid source): the next plan drops it
        picks.append((k, i))
        if len(picks) >= n:
            break
    s.close()
    picks = picks[:max(0, n)]      # 2026-12-01: the loop checks the count after appending, so `claim --n 0` (go green's speed probe) leased one item and held the last unjudged result from every worker
    if not picks:
        return None
    # 2026-11-20: two workers claiming at the same moment both saw the same items free (busy is read before the evidence loads, which takes seconds) and the second INSERT OR REPLACE overwrote the first
    # worker's claim rows, so the first worker's filing was refused ("not on this sheet": 32 concurrent lanes lost whole sheets). The picks are re-checked under one short write lock before they are claimed.
    c.execute('BEGIN IMMEDIATE')
    _t = time.time() - TTL
    picks = [(k, i) for k, i in picks if not c.execute('SELECT 1 FROM item_judge_claims WHERE key = ? AND n = ? AND at > ?', (k, i, _t)).fetchone()]
    if not picks:
        c.rollback()
        return None
    sid = f'ij{int(now)}-{worker}'
    lines = [f'JUDGE RUBRIC (version {ver}, hash {h}). Read it, then judge every result below. Copy "rubric": "{ver}" and "rhash": "{h}" into EVERY output line.', '', JR.text(), '',
             'OUTPUT: one JSON line per result below: {"key": "<key as in the heading>", "n": <number in the heading>, "match": true|false, "importance": 1-10, "critical": true|false, "rubric": "' + ver + '", "rhash": "' + h + '"} (importance and critical ONLY when match is true).', '']
    # 2026-12-16 (the owner: "make the judge see the whole citation, not just an excerpt"): each result is shown with the employer's identity facts (job locations, own website, known EIN: identity.py) and the cached PAGE
    # itself (a share of PAGE_BUDGET characters per sheet, at least 500 each), not the 500-character excerpt alone: a namesake page shows its address or registry number outside a snippet. The rubric text and hash are unchanged.
    try:
        import identity as ID
    except Exception:
        ID = None
    PAGE_BUDGET = 100000
    per = max(500, PAGE_BUDGET // max(1, len(picks)))
    lines.insert(2, "NOTE: each result shows EMPLOYER FACTS (where the employer is, its own website, its known EIN) and the PAGE text of the cited source, up to a few thousand characters. A page is NOT a match when it is about another organisation: a namesake in another place (another city or state), a different registered number, a parent, a supplier or a partner. Check the page's address, name and numbers against the employer facts before you say yes.")
    for k, i in picks:
        c.execute('INSERT OR REPLACE INTO item_judge_claims (key, n, kind, sheet, at) VALUES (?,?,?,?,?)', (k, i, KIND, sid, now))
        name, byn = cache[k]
        x = byn[i]
        snippet = re.sub(r'\s+', ' ', str(x.get('excerpt') or x.get('passage') or '')).strip()
        page = ''
        facts = ''
        if ID is not None:
            try:
                page = re.sub(r'\s+', ' ', ID.page_text(str(x.get('url') or ''))).strip()
                emp = ID.employer(k)
                facts = f"EMPLOYER FACTS: job locations {', '.join(emp['cities']) or 'unknown'} ({', '.join(emp['regions']) or 'no US state'}); own website {', '.join(emp['domains']) or 'unknown'}; known EIN {', '.join(emp['eins']) or 'unknown'}\n"
            except Exception:
                page, facts = '', ''
        body = (page[:per] if len(page) > len(snippet) else snippet[:max(500, per)]) or snippet[:500]
        dom = str(x.get('domain') or '') or re.sub(r'^https?://([^/]+).*$', r'\1', str(x.get('url') or ''))
        title = str(x.get('title') or '')[:140]
        lines.append(f'## {k} | {i}\nEMPLOYER: {name}\n{facts}SOURCE: {dom} | {title}\nTEXT: {body}\n')
    c.commit()
    path = HERE / 'work' / f'{sid}.md'
    path.parent.mkdir(exist_ok=True)
    path.write_text('\n'.join(lines))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(HERE / 'work' / f'{sid}.jsonl'), 'count': len(picks)}


def file_sheet(sheet, path):
    ver, h = JR.current()
    c = _db()
    mine = {(k, int(i)) for k, i in c.execute('SELECT key, n FROM item_judge_claims WHERE sheet = ?', (sheet,))}
    stored, bad = 0, []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        try:
            v = json.loads(line)
            k, i = str(v['key']), int(v['n'])
            assert (k, i) in mine, 'not on this sheet'
            assert isinstance(v['match'], bool), '"match" must be true or false'
            assert v.get('rubric') == ver and v.get('rhash') == h, f'echo the rubric printed on the sheet: "rubric": "{ver}", "rhash": "{h}"'
            imp, cr = v.get('importance'), v.get('critical')
            if v['match']:
                assert isinstance(imp, int) and not isinstance(imp, bool) and 1 <= imp <= 10, 'a match needs "importance": 1 to 10'
                assert isinstance(cr, bool), 'a match needs "critical": true or false'
            else:
                imp = cr = None
        except Exception as e:
            bad.append(f'{line[:60]}: {e}')
            continue
        c.execute('INSERT OR REPLACE INTO item_ratings (key, n, match, importance, critical, rubric, rhash, at, sheet) VALUES (?,?,?,?,?,?,?,?,?)',
                  (k, i, 1 if v['match'] else 0, imp, None if cr is None else (1 if cr else 0), ver, h, time.time(), sheet))
        c.execute('DELETE FROM item_judge_claims WHERE key = ? AND n = ?', (k, i))
        stored += 1
    c.commit()
    _drop_cache()
    left = c.execute('SELECT COUNT(*) FROM item_judge_claims WHERE sheet = ?', (sheet,)).fetchone()[0]
    print(f'stored {stored} judgements; {left} results of the sheet still unanswered' + (f'; REJECTED: ' + ' | '.join(bad[:6]) if bad else ''))


def release(sheet):
    c = _db()
    c.execute('DELETE FROM item_judge_claims WHERE sheet = ?', (sheet,))
    c.commit()
    print('released')


def release_stale(minutes=5.0):
    """Frees leases (claims) that workers took and never filed. A normal sheet is filed within a few minutes, so a lease older than `minutes` is stuck (a worker died, hit a limit or returned without filing). One-shot and
    run by hand: it is not a loop and nothing calls it on a timer. A sheet filed late for a freed lease is still checked by file_sheet against what it holds."""
    c = _db()
    cutoff = time.time() - minutes * 60
    n = c.execute('SELECT COUNT(*) FROM item_judge_claims WHERE at <= ?', (cutoff,)).fetchone()[0]
    c.execute('DELETE FROM item_judge_claims WHERE at <= ?', (cutoff,))
    c.commit()
    left = c.execute('SELECT COUNT(*) FROM item_judge_claims').fetchone()[0]
    print(json.dumps({'released': n, 'olderThanMinutes': minutes, 'leasesLeft': left}))


def status():
    c = _db()
    ver, h = JR.current()
    rows = c.execute('SELECT rhash = ?, match, critical, COUNT(*) FROM item_ratings GROUP BY 1, 2, 3', (h,)).fetchall()
    print(json.dumps({'rubric': {'version': ver, 'hash': h, 'locked': JR.locked_ok()}, 'judged': [{'latest': bool(l), 'match': bool(m), 'critical': None if cr is None else bool(cr), 'items': n} for l, m, cr, n in rows]}))


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['plan']:
        plan()
    elif a[:1] == ['claim']:
        r = claim(a[1], KIND, int(a[a.index('--n') + 1]) if '--n' in a else 40)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['file']:
        file_sheet(a[1], a[2])
    elif a[:1] == ['release']:
        release(a[1])
    elif a[:1] == ['release-stale']:
        release_stale(float(a[1]) if len(a) > 1 else 5.0)
    elif a[:1] == ['audit']:
        print(json.dumps(audit()))
    elif a[:1] == ['digest-check']:      # digest-check KIND: the digests from the signature / incremental path equal a whole rebuild (a read-only self-test; a write between the two calls may show a real difference: run it twice)
        _a = verdict_digests(a[1])
        _b = verdict_digests(a[1], _full=True)
        print(json.dumps({'kind': a[1], 'employers': len(_a), 'equal': _a == _b, 'diff': len({k for k in set(_a) | set(_b) if _a.get(k) != _b.get(k)})}))
    elif a[:1] == ['status']:
        status()
    else:
        print(__doc__)
