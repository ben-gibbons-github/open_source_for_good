"""Chunked audits with a memory of the clean chunks (the owner, 2026-11-16: "break the audits and other large jobs into sub parts, each covering 100 employers; a passing group of 100 doesn't need to be checked
again for 15 minutes", then changed to 30: "only require re-checks every 30 minutes, but those timers reset if the test they are housed by goes from green to red").

The point is to save work on checks that go red and STAY red while writers clean them up: their clean chunks keep their 30-minute timers from run to run. When a check goes from green to red (the memory says its last
result was green, and a chunk now has a finding) something regressed anywhere: every remembered chunk is re-checked at once and the timers start again.

run(name, rows, one, inputs_of, clean_of, workers, code_files): `rows` are split into chunks of 100 in order; each chunk gets a hash of everything that feeds its result (inputs_of(row) for every row, plus the code of
the audit and of this module). A chunk whose result was CLEAN (clean_of true for every row: nothing to report) within the last 15 minutes under the same hash is not computed again; the other chunks are computed
in a pool of forked workers. Returns the per-row results in order and how many chunks were reused. A chunk with a finding is never remembered, so what the writers are fixing is always re-checked.
The memory (python/lean/scan_cache/chunk_<name>.json, one file per audit, git-ignored with the rest of scan_cache) holds the per-row results of clean chunks only, so the audit's totals stay exact.
CONTENT-ADDRESSED (the owner, 2026-11-19: optimize go green): the memory now holds EVERY chunk (clean or flagged), keyed by a hash of the shared inputs (epoch(): the judge ratings, the invalid sources and items, not-fileable marks, the stored result tables and the citations table) plus the audit code and the shared evidence code, plus each row's inputs; a chunk is reused until something it reads changes (6 hours at most), so a clean-or-flagged chunk the writers did not touch is never recomputed, and a change to the evidence code or data invalidates it. The green-to-red re-check is no longer needed.
Staleness: the hash covers the summaries, names and judge verdicts the audit reads; the evidence itself (sources added or invalidated since) can change a result inside the 15 minutes, the owner's accepted trade."""
import hashlib
import json
import multiprocessing as mp
import os
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIR = HERE / 'scan_cache'
CHUNK = 25      # speed only (optimize go green, 2026-12-03): was 100; the row functions are independent per employer, so the decisions do not depend on the chunk size, but while writers change a few hundred summaries an hour a chunk of 100 was almost always dirty (one changed employer recomputed 99 others); a chunk of 25 recomputes a quarter of that
TTL = 6 * 3600      # content-addressed (2026-11-19): a chunk is valid while its hash (shared inputs + code + rows) is unchanged; 6 hours is only a safety bound (was 30 minutes for clean chunks only)
SHARED_CODE = [HERE.parent / 'rubric' / 'evidence.py', HERE / 'item_judge.py', HERE.parent / 'rubric' / 'qol_reviews.py', HERE / 'judge_rubric.py', HERE / 'listing_pages.py', HERE / 'source_rules.py', HERE / 'detail_rules2.py', HERE / 'matter_rules.py', HERE / 'rules_dropped_detail.py', HERE / 'rules_dropped_entity.py', HERE / 'rules_dropped_src.py', HERE / 'rules_dropped_fact.py', HERE / 'rules_dropped_style.py', HERE / 'negsweep.py']


def epoch(skip=()):
    """A digest of the shared inputs no row carries: what the audits read from the lean database (judge ratings, invalid sources and items, tried-not-fileable marks, stored results and answers) and the site's citations."""
    import sqlite3
    parts = []
    try:
        db = sqlite3.connect(f'file:{HERE / "lean.sqlite"}?mode=ro', uri=True, timeout=60)
        for q in [q_ for q_ in ('SELECT count(*), max(at) FROM item_ratings', 'SELECT count(*), max(synced_at) FROM invalid_sources', 'SELECT count(*) FROM invalid_items', 'SELECT count(*), max(at) FROM not_fileable', 'SELECT count(*), max(rowid) FROM sources', 'SELECT count(*), max(rowid) FROM answers') if not any(t_ in q_ for t_ in skip)]:      # skip: shared inputs an audit does NOT read (optimize go green, 2026-11-25: the judge ratings and the tried-not-fileable marks change all day while pools run, and an audit that reads neither was recomputed on every run)
            try:
                parts.append(db.execute(q).fetchone())
            except Exception:
                parts.append(None)
        try:      # rule status rows (2026-12-13): an audit that reads a rule's status (cov_court_filing in evidence_fairness.serious_items) must not reuse a chunk from before the rule was accepted
            parts.append(db.execute('SELECT count(*), max(updated_at) FROM rule_status').fetchone())
        except Exception:
            parts.append(None)
        db.close()
    except Exception:
        parts.append('lean-unreadable')
    try:
        if 'employer_citations' in skip:
            raise LookupError      # per employer (fingerprints)
        sdb = sqlite3.connect(f'file:{HERE.parents[1] / "server" / "cache" / "scraped_jobs.sqlite"}?mode=ro', uri=True, timeout=60)
        parts.append(sdb.execute('SELECT count(*), max(updated_at_ms) FROM employer_citations').fetchone())
        sdb.close()
    except LookupError:
        pass
    except Exception:
        parts.append('server-unreadable')
    return hashlib.sha1(repr(parts).encode()).hexdigest()[:12]
_ST = {}


def _nice_worker():
    """Pool initializer: audit workers run at a lower priority so the daemon's claims stay responsive (2026-12-08)."""
    try:
        os.nice(10)
    except OSError:
        pass


def _job(i):
    return [_ST['one'](r) for r in _ST['chunks'][i]]


SNAP_TTL = 180      # seconds a go green step's snapshot (fp_snapshot.py) may be used


def fingerprints():
    """The per-employer fingerprints: the snapshot the go green step took once for all its audits while it is fresh (fp_snapshot.py), else computed here."""
    try:
        snap = json.loads((DIR / 'fp_step.json').read_text())
        if 0 <= time.time() - snap['at'] < SNAP_TTL and isinstance(snap['fp'], dict):
            return snap['fp']
    except Exception:
        pass
    return _fingerprints_live()


def _fingerprints_live():
    """{employer key: digest} of the PER-EMPLOYER shared inputs: that employer's judge ratings, tried-not-fileable marks and invalid items (optimize go green, 2026-11-25: these change all day while pools run, and as part of
    the one global epoch() they invalidated every chunk of every audit; as a per-employer fingerprint in the row's hash they invalidate only the chunks that hold an employer whose own ratings or marks changed)."""
    import sqlite3
    out = {}
    try:
        db = sqlite3.connect(f'file:{HERE / "lean.sqlite"}?mode=ro', uri=True, timeout=60)
        for tag, q in (('r', 'SELECT key, count(*), max(at) FROM item_ratings GROUP BY key'), ('f', 'SELECT key, count(*), max(at) FROM not_fileable GROUP BY key'), ('i', 'SELECT key, count(*), 0 FROM invalid_items GROUP BY key')):
            try:
                for k, c, m in db.execute(q):
                    out[k] = out.get(k, '') + f'{tag}{c}.{m}|'
            except Exception:
                out['\x00' + tag] = 'unreadable'
        # 2026-12-02 (optimize go green): the stored results and answers per employer too: one employer's new search or published answer used to recompute every chunk of every audit. Their SIZE (and the answer row's
        # stamps) also catches an in-place UPDATE, which the shared count / max(rowid) never saw.
        for tag, q in (('s', 'SELECT key, octet_length(results), rowid FROM sources'), ('a', "SELECT key, rowid, coalesce(at, '') || coalesce(published_at, '') || '.' || octet_length(coalesce(sources, '')) FROM answers")):
            try:
                for k, c, m in db.execute(q):
                    out[k] = out.get(k, '') + f'{tag}{c}.{m}|'
            except Exception:
                out['\x00' + tag] = 'unreadable'
        db.close()
    except Exception:
        out['\x00'] = 'lean-unreadable'
    try:
        sdb = sqlite3.connect(f'file:{HERE.parents[1] / "server" / "cache" / "scraped_jobs.sqlite"}?mode=ro', uri=True, timeout=60)
        for k, m in sdb.execute('SELECT employer_key, updated_at_ms FROM employer_citations'):
            out[k] = out.get(k, '') + f'c{m}|'
        sdb.close()
    except Exception:
        out['\x00c'] = 'server-unreadable'
    return out


def run(name, rows, one, inputs_of, clean_of, workers, code_files=(), chunk=CHUNK, ttl=TTL, use_epoch=True, epoch_skip=(), per_key=False, key_of=None, reach=None, stable=False):
    now = time.time()
    _T = {'start': now}
    code = hashlib.sha1()
    files = list(code_files) + [__file__] + [str(p) for p in SHARED_CODE]
    if reach:      # speed only (optimize go green, 2026-12-03): the code key is the statements the row function reaches across modules (codesig.deep: the caller file, evidence.py, item_judge.py ... each cut to what is reached), not those whole files; any failure keeps the whole-file key
        import codesig as _CS
        _sig = _CS.deep(*reach)
        if _sig:
            files = [f for f in code_files if str(f) != str(reach[0])] + [__file__, _sig]
    for f in files:
        try:
            code.update(Path(f).read_bytes())
        except OSError:
            pass
    code = code.hexdigest()[:12]
    DIR.mkdir(exist_ok=True)
    path = DIR / f'chunk_{name}.json'
    try:
        memo = json.loads(path.read_text())
    except Exception:
        memo = {}
    if memo.get('code') != code:
        memo = {'code': code, 'chunks': {}}
    _T['loadmemo'] = time.time()
    store = memo['chunks']
    order = None      # stable=True (speed only, 2026-12-03): rows are bucketed by a hash of their employer key, not sliced by position, so a sentence added or dropped anywhere no longer shifts every later chunk (writers change rows all day; each row's result is independent, and the results are put back in the rows' own order)
    if stable and len(rows) > chunk:
        _kf = key_of or (lambda r: r[0])
        _nb = 1 << max(0, (-(-len(rows) // chunk) - 1).bit_length())
        _bk = [[] for _ in range(_nb)]
        for _i, _r in enumerate(rows):
            _bk[int(hashlib.sha1(str(_kf(_r)).encode()).hexdigest()[:8], 16) % _nb].append(_i)
        order = [b for b in _bk if b]
        chunks = [[rows[_i] for _i in b] for b in order]
    else:
        chunks = [rows[i:i + chunk] for i in range(0, len(rows), chunk)]
    hashes = []
    fp = fingerprints() if per_key else None
    if fp is not None and any(k.startswith('\x00') for k in fp):      # a part could not be read: nothing remembered is trusted
        memo['chunks'] = store = {}
    _T['fingerprints'] = time.time()
    kof = key_of or (lambda r: r[0])
    ep = epoch(tuple(epoch_skip) + (('item_ratings', 'not_fileable', 'invalid_items', 'FROM sources', 'FROM answers', 'employer_citations') if per_key else ())) if use_epoch else ''      # an audit whose rows carry all its inputs (the migration audit) is not invalidated by the shared inputs that change all day (judge ratings, invalid sources, results)
    for c in chunks:
        h = hashlib.sha1()
        h.update(ep.encode())
        for r in c:
            h.update(inputs_of(r).encode('utf-8', 'replace'))
            if fp is not None:
                h.update(str(fp.get(kof(r), '')).encode())
            h.update(b'\x00')
        hashes.append(h.hexdigest()[:20])
    _T['hashed'] = time.time()
    results = [None] * len(chunks)
    todo = []
    for i, h in enumerate(hashes):
        hit = store.get(h)
        if hit and now - hit['at'] < ttl:
            results[i] = hit['res']
        else:
            todo.append(i)
    def compute(idx):
        bad = 0
        _ST['one'] = one
        _ST['chunks'] = chunks
        _w = workers
        # (a load-adaptive worker count was tried 2026-12-03 and removed: the audits of a step start together, each saw a quiet machine and forked 9 workers: load average 165)
        _T['workers'] = min(_w, len(idx))
        # 2026-12-08: the audit workers run at a lower priority (nice 10) so the daemon's own claims stay fast while a go green run is auditing (step 1 "pools are never blocked" failed at 15-17 s claims with 16 pools running and the workers at full priority); the results are identical
        with mp.get_context('fork').Pool(max(1, min(_w, len(idx))), initializer=_nice_worker) as pool:
            for i, res in zip(idx, pool.imap(_job, idx)):
                results[i] = res
                store[hashes[i]] = {'at': now, 'res': res}      # clean or flagged: the key holds everything the result depends on
                if not all(clean_of(x) for x in res):
                    bad += 1
        return bad
    _T['precompute'] = time.time()
    red = compute(todo) > 0 if todo else False
    _T['computed'] = time.time()
    live = {h: v for h, v in store.items() if now - v['at'] < ttl}
    unchanged = (not todo and len(live) == len(store) and memo.get('red') == bool(red) and path.exists())      # speed only (2026-12-03): a warm run that recomputed and expired nothing no longer rewrites the identical memo file
    memo['red'] = bool(red)
    memo['chunks'] = live
    try:
        if unchanged:
            raise StopIteration
        tmp = path.with_suffix(f'.{os.getpid()}.tmp')
        tmp.write_text(json.dumps(memo))
        os.replace(tmp, path)
    except Exception:
        pass
    _T['written'] = time.time()
    try:      # where the fixed cost of a warm audit goes (optimize go green, 2026-12-03): seconds per phase, kept per audit in work/chunk_timing.json
        _tp = HERE / 'work' / 'chunk_timing.json'
        _all = json.loads(_tp.read_text()) if _tp.exists() else {}
        _k = [x for x in _T if x not in ('workers',)]; _all[name] = {_k[i]: round(_T[_k[i]] - _T[_k[i - 1]], 2) for i in range(1, len(_k))}; _all[name].update({'chunks': len(chunks), 'todo': len(todo), 'rows_todo': sum(len(chunks[i]) for i in todo), 'workers': int(_T.get('workers', 0))})      # per audit: seconds per phase plus how many chunks / rows were recomputed this run
        _tp.write_text(json.dumps(_all))
    except Exception:
        pass
    if order is not None:      # back to the rows' own order
        flat = [None] * len(rows)
        for _b, _res in zip(order, results):
            for _i, _x in zip(_b, _res):
                flat[_i] = _x
    else:
        flat = [x for res in results for x in res]
    return flat, {'chunks': len(chunks), 'reused': len(chunks) - len(todo)}
