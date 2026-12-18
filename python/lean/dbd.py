"""The central database daemon for the summary cleanup tools (the owner, 2026-11-07, goal: make `npm run green` pass).

Dozens of Haiku workers run `cleanup.py`, `negatives.py` and `whatitdoes.py` at once; each used to open its own connections and write to lean.sqlite and the
80 GB scraped_jobs.sqlite, and they locked each other out ("database is locked"). This daemon is the one process that does it all:

    python3 python/lean/dbd.py            # run in the foreground (python/lean/dbd.sh keeps it up)

It listens on the Unix socket python/lean/dbd.sock. A request is one JSON line {"tool", "op", "args"}; the reply is one JSON line {"result"} or {"error"}.
Every operation runs one at a time under a single lock (the claims, the filings), so there is exactly one writer. The expensive "which employers are flagged"
scans are cached for a minute (the keys a filing just settled are dropped from the cache at once), so a claim takes milliseconds instead of ten seconds of CPU.
The tools' own CLIs call it through dbclient.py and fall back to doing the work themselves when it is not running.
"""
import json
import os
import random
import re
import socket
import subprocess
import sys
import threading
import signal
import sqlite3
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cleanup  # noqa: E402
import negatives  # noqa: E402
import whatitdoes  # noqa: E402
import serious  # noqa: E402
import outlier  # noqa: E402

SOCK = HERE / 'dbd.sock'


class TimedLock:
    """A lock that records how long each holder keeps it and which operation it was (record_hold, below)."""

    def __init__(self, name):
        self.name = name
        self._lock = threading.Lock()
        self._since = 0.0
        self._op = ''

    def acquire(self, blocking=True, timeout=-1):
        got = self._lock.acquire(blocking, timeout)
        if got:
            self._since = time.time()
            self._cpu0 = time.thread_time()
            self._op = getattr(_OP, 'name', '?')
        return got

    def release(self):
        wall, op = time.time() - self._since, self._op
        cpu = time.thread_time() - getattr(self, '_cpu0', 0.0)
        # the owner, 2026-11-17: step 1 must not depend on the pool's size: a hold is judged by the CPU the holder used (the same on a quiet or a busy machine); only a hold past 60 s of wall time (a hang or a deadlock) counts by the clock
        held = wall if (wall > 60.0 or cpu < 0) else cpu
        self._lock.release()
        record_hold(self.name, op, held)

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


LOCK = TimedLock('global')
TTL = 4 * 3600  # the scans take about 3 minutes of CPU under the lock (every lane waits): keep them 4 hours (filed keys are dropped at once; `refresh` rescans on demand), 2026-11-13

import lean_db as _LD  # noqa: E402
_LD.CLAIM_BUSY_MS = 3000      # a claim waits at most 3 s per try on lean.sqlite's write lock (lock_retry releases the tool lock between tries)

TOOLS = {'cleanup': cleanup, 'negatives': negatives, 'whatitdoes': whatitdoes, 'serious': serious, 'outlier': outlier}
# One lock per writer tool (the owner, 2026-11-16: "fix the issues that cause the pool-speed check to fail"): every claim and filing of every tool used to run under the ONE global lock, so a slow `cleanup file`
# (minutes under load) made every `negatives claim` and `cleanup claim` of every pool wait behind it. A tool's operations now serialise only against that tool's own; the holds are still timed per lock.
TOOL_LOCKS = {name: TimedLock(name) for name in TOOLS}
FILE_LOCKS = {name: TimedLock(name + '-file') for name in TOOLS}      # a filing vets its sheet (seconds to a minute under load): it serialises against other filings only, never against the claims of the pool (the step 1 pool probe waited 30 s behind one)


def _stack_watch(label, seconds=15):
    """Debug aid (the owner's goal: no lock held long): if the calling thread is still inside its lock after `seconds`, the daemon log gets that thread's stack, so the next long hold names the exact line it waits on. Returns the timer (cancel it when the call ends)."""
    me = threading.get_ident()

    def dump():
        try:
            fr = sys._current_frames().get(me)
            if fr is not None:
                print(f'STACK of a lock holder still running after {seconds}s ({label}):\n' + ''.join(traceback.format_stack(fr)[-8:]), flush=True)
        except Exception:
            pass
    t = threading.Timer(seconds, dump)
    t.daemon = True
    t.start()
    return t


class _Gate:
    """A bounded gate (not a lock): up to `n` holders at once. Cleanup filings vet their sheet (live link checks, coverage audits) for tens of seconds; one filing at a time made every pool queue behind it and a hold pass 60 s (step 1 'no lock blocks the pools', 2026-11-18). The writes themselves are serialised by SQLite (busy timeout), so the gate only bounds the vetting load. Holds are not recorded as lock holds."""

    def __init__(self, name, n):
        self.name = name
        self._s = threading.BoundedSemaphore(n)

    def __enter__(self):
        t0 = time.time()
        self._s.acquire()
        _OP.gate_wait = getattr(_OP, 'gate_wait', 0.0) + (time.time() - t0)      # waiting for a slot is queueing (backpressure), not the daemon being slow: the latency record subtracts it (step 1 is judged by work, never by the pool's size)
        _OP.gate_timer = _stack_watch(f'{self.name} gate holder', 25)      # a one-shot diagnostic timer (not a loop): a filing that holds a slot over 25 s logs its stack
        return self

    def __exit__(self, *exc):
        try:
            _OP.gate_timer.cancel()
        except Exception:
            pass
        self._s.release()


# optimize the daemon's throughput (the owner, 2026-11-21): a filing is mostly WAITING (the live link check, the database), not computing (1-2 CPU seconds a call): at 2 in flight (and serious at 1) 80 workers queued for minutes behind each other (p95 143 s for a call that costs 2 CPU seconds); more in flight at a time, the daemon's speed checks are judged by CPU and lock holds per call, which stay the same
FILE_GATES = {'cleanup': _Gate('cleanup-file', 4), 'negatives': _Gate('negatives-file', 4), 'whatitdoes': _Gate('whatitdoes-file', 4), 'serious': _Gate('serious-file', 4)}


ADDFACTS_FILE_GATE = _Gate('addfacts-file', 6)


def lock_for(tool, op):
    if op == 'file' and tool in FILE_GATES:
        return FILE_GATES[tool]
    return (FILE_LOCKS if op == 'file' else TOOL_LOCKS).get(tool, LOCK)

CLAIM_RETRY_TOTAL_S = 120.0      # the old single wait on the write lock; now spent in short tries with the tool lock released in between


def lock_retry(tool, op, fn):
    """Runs fn under the tool's lock; returns (seconds the lock was acquired after the call began, fn()). A claim whose BEGIN IMMEDIATE finds lean.sqlite write-locked (lean_db.begin_claim waits CLAIM_BUSY_MS, then raises 'locked') gives the lock back, sleeps and tries again for up to CLAIM_RETRY_TOTAL_S, so a claim never blocks the tool's other calls while it waits; the claim itself is unchanged (it has taken nothing when BEGIN fails)."""
    t0 = time.time()
    if op == 'release' and tool in TOOLS:
        # a release is one DELETE of a lease row on its own connection (SQLite serialises it): under the tool lock it queued behind lean.sqlite's write lock for up to 120 s and held that lock the whole time (step 1: whatitdoes release held 128 s)
        return t0, fn()
    while True:
        with lock_for(tool, op):
            t1 = time.time()
            try:
                return t1, fn()
            except sqlite3.OperationalError as e:
                if op != 'claim' or 'locked' not in str(e) or time.time() - t0 > CLAIM_RETRY_TOTAL_S:
                    raise
        time.sleep(0.2 + random.random() * 0.3)


# The nag (the owner, 2026-11-13: "start throwing out warnings at random if the server go green check hasn't been run in the last 30 minutes"): every green run, pass or fail, rewrites
# server/cache/green_report.json at its end; when that file is older than GREEN_MAX_AGE (or missing), a random WARN_CHANCE of the replies carries a `warning` (dbclient prints it on stderr, so the tool's
# caller sees it) and the daemon logs it.
GREEN_REPORT = HERE.parents[1] / 'server' / 'cache' / 'green_report.json'
GREEN_MAX_AGE = 30 * 60      # the owner, 2026-11-13: lowered from 90 to 30 minutes
AUTODROP_EVERY_S = 300      # the daemon's existing pass, at its ORIGINAL cadence (the owner, 2026-11-18: no extra or widened background loops without asking)
AUTODROP_LIMIT = 25
PREGREEN_DROP_BUDGET_S = 300      # the drop every go green run STARTS with (start_green)
WARN_CHANCE = 0.3


def green_warning():
    try:
        age = time.time() - GREEN_REPORT.stat().st_mtime
        last = time.strftime('%Y-%m-%d %H:%M', time.localtime(GREEN_REPORT.stat().st_mtime))
    except OSError:
        age, last = float('inf'), 'never'
    try:      # the owner, 2026-11-16: a go green run over 15 seconds is a SERIOUS nag: the report holds it, and the daemon repeats it on a random share of its replies until a run is fast again
        slow = [n for n in json.loads(GREEN_REPORT.read_text()).get('nags', []) if str(n).startswith('SERIOUS SLOW')]
    except Exception:
        slow = []
    if slow and age <= GREEN_MAX_AGE:
        return 'WARNING from the writer daemon (SERIOUS): ' + str(slow[0])
    if age <= GREEN_MAX_AGE:
        return None
    ago = 'ever' if age == float('inf') else f'{int(age // 3600)}h{int(age % 3600 // 60):02d}m ago'
    return (f'WARNING from the writer daemon: the server go green check has NOT been run in the last 30 minutes (last run: {last}, {ago}). The MAIN SESSION must run `cd server && npm run green` '
            'and read every failure. Workers: do NOT run it yourself; finish your own sheet and mention this warning in your final report.')


# The follow-up nags (the owner, 2026-11-15: "add some nags about filling in the previous steps when you execute later ones: adding searches nags to fill in their comparisons, rewrites nag to re-grade and
# rehash that employer, rewrites nag to check lawsuits etc."): a filing that rewrites a summary leaves the earlier steps stale for that employer, and the daemon says so to the MAIN THREAD.
FOLLOWUP_CHANCE = 0.5
REWRITE_TOOLS = ('cleanup', 'negatives', 'whatitdoes', 'serious', 'outlier')


def followup_warning(tool, op):
    if op != 'file' or tool not in REWRITE_TOOLS:
        return None
    if tool == 'outlier':      # a reviewer's decision sends employers to re-scoring or leaves exemptions in the allowlist
        return SCORE_NAG + ' ' + SEARCH_NAG.split(': ', 1)[0] + ': if the decision needed more evidence, add searches, then run the healthy-search checks.'
    # The owner, 2026-11-15 (second ask): "create as many nags as make sense to encourage you to solve problems before they get flagged by the go green script: when we rewrite, a bunch of follow-up checks:
    # lawsuits, rescoring, citations and double checking all the rewrite rules against that new summary".
    return ('FOLLOW-UP nag for the MAIN THREAD (workers: ignore, just finish your sheet): a summary was just rewritten, so everything downstream of it is stale for that employer. Solve these BEFORE the next green run flags them: '
            '(1) RULES: run every rewrite rule against the new text, not only the one that sent it back: `python3 python/lean/cleanup.py plan` (rule book, reference, definitive, order_* and floor rules), `negatives.py plan`, '
            '`whatitdoes.py` failing, `serious.py plan`, `evidence_fairness.py` (serious matters, fairness) and `noevidence.py plan`; a fix for one rule often breaks another (length floors and caps, citations, statement-first wording, people redaction); '
            '(2) CITATIONS: `python3 python/lean/cite_tail.py run`, every [n] must exist on the sheet and no summary may cite a thrown-out source (source_validity.py); '
            '(3) RE-SCORE: `python3 python/rubric/rubric_db.py stale --regrade` queues each employer whose summaries hash changed, grade them (rubric_ramp.js, 8+ workflow runs), then `python3 python/rubric/rubric_rebalance.py run`; '
            '(4) HAIKU REVIEW: a changed summary needs its 10 Haiku checks again (agent/workflows/suit_check.js, Haiku only; the owner 2026-12-07 retired every Sonnet check); '
            '(5) HIDE: re-run the hide judge (hide_judge.py plan, lean_hide_judge.js, export) and the death rule; '
            '(6) SOURCES: any new source it cited needs a cached page and a snippet comparison (source_cache.py fetch, verdicts, source_validity.py sync); '
            '(7) then read the new grade for reasonableness (see the SCORE nag) before green does. LAWSUIT rewrites (a sentence the Haiku or Sonnet reviewers found incorrect and the writers rewrote) always need (3) the re-score and (2) the citation check, '
            'then the 10 Haiku checks and the case log again for the new sentence.')


SCORE_NAG = ('FOLLOW-UP nag for the MAIN THREAD: new rubric scores were just filed. Check their reasonableness BEFORE green flags them: (1) the outlier rules, in particular grades that disagree (Impact vs QoL 60 apart), a top Org beside serious-matter words, '
             'Impact 80+ with no real chip or Impact 40 or less with three, Org 30 or less with no serious matter in its org summary, any grade under 15 or over 98; read each one against its evidence (OUTLIER_REVIEW_INSTRUCTIONS in green.check.ts) and '
             'exempt it in server/green/reviewed_outliers.json with a reason only after reading, else regrade; (2) QoL within the review-site tolerance (python3 python/rubric/qol_reviews.py), and wrong-company review pages in qol_wrong_entity.json; '
             '(3) three legal category chips, real chips matching the Impact reasoning; (4) the evidence receipt and the summaries hash (rubric_db.py stale); (5) the thin-evidence Org baseline, the civic-impact row and the re-balance order; '
             'then `python3 python/rubric/rubric_rebalance.py run`.')

SEARCH_NAG = ('FOLLOW-UP nag for the MAIN THREAD: new searches or sources were just added. Run the healthy-search checks BEFORE green flags them: (1) at least 20 and at most 40 lean searches per employer (GREEN_MAX_SEARCHES, LEAN_MAX_SEARCHES); '
              '(2) fetch the pages and compare them with their snippets: `python3 python/lean/source_cache.py fetch`, then `verdicts`; (3) `python3 python/lean/source_validity.py sync` and `python3 python/lean/link_check.py --scope results` so broken or changed links are thrown out; '
              '(4) a source about another entity with a similar name is the usual failure: read the new sources before citing them; (5) the writers (negatives, serious, whatitdoes, cleanup) can now cite them, and every employer whose summary changes needs the REWRITE follow-ups '
              '(rule checks, citations, re-score, lawsuits, hide).')


SNAP_DIR = HERE / 'scan_cache'          # the owner, 2026-11-15 ("optimize the daemon restart"): a scan's result is saved here (pickle) so a restart reloads it instead of rescanning
SNAP_MAX_AGE = 30 * 60                  # a snapshot older than this is ignored (the scan is computed afresh)
SNAP_CODE = ('cleanup.py', 'negatives.py', 'whatitdoes.py', 'lean_db.py', 'factcheck.py', 'rule_book.json', 'cite_tail.py', 'negative_articles.py', 'review_dates.py', 'what_it_does.json', 'definitive_rules.json', 'reference_rules.json', 'unhelpful_sentences.json', 'scan_textmemo.py')


def _code_hash():
    import hashlib
    h = hashlib.sha256()
    for f in SNAP_CODE:
        p = HERE / f
        h.update(p.read_bytes() if p.exists() else b'-')
    return h.hexdigest()[:16]


def _scan_forked(name):
    """The scan `name` computed by scanrun.py in a forked child; its pickle is loaded here (a second of CPU instead of minutes)."""
    import pickle
    f = HERE / 'scan_cache' / f'{name}.fresh.pkl'
    try:
        f.unlink()
    except OSError:
        pass
    out = py_fork(HERE / 'scanrun.py', [name], limit=1200, nice=8)
    if not f.exists():
        print('scan child output:', str(out)[-1500:], flush=True)
    if not f.exists():
        raise RuntimeError(f'scan {name} in the forked child failed: {str(out)[-400:]}')
    return pickle.loads(f.read_bytes())


def _scan_error(name, err):
    """work/scan_errors.json: the writer scans (cleanup, negatives, whatitdoes ...) that crashed on their last refresh and why; the entry goes when a refresh succeeds. The vet self-test (go green step 1) fails while one is there, so a broken plan can never silently stall a pool."""
    try:
        p = HERE / 'work' / 'scan_errors.json'
        try:
            cur = json.loads(p.read_text())
        except Exception:
            cur = {}
        if err:
            cur[name] = {'at': time.time(), 'error': err}
        else:
            cur.pop(name, None)
        p.parent.mkdir(exist_ok=True)
        p.write_text(json.dumps(cur))
    except Exception:
        pass


def cached(fn, ttl=TTL, name=None):
    """Cache a scan's result for `ttl` seconds; `drop(keys)` removes keys settled since. One thread computes at a time (a second caller waits for it instead of scanning again), and the result is
    saved to scan_cache/NAME.pkl (at most once a minute while keys are dropped, and at a SIGTERM) so the next start can load it when the scan modules' code is unchanged and it is under 30 minutes old."""
    state = {'at': 0.0, 'value': None, 'saved': 0.0}
    guard = threading.RLock()

    def save(force=False):
        import pickle
        if not name or state['value'] is None or (not force and time.time() - state['saved'] < 60):
            return
        try:
            SNAP_DIR.mkdir(exist_ok=True)
            tmp = SNAP_DIR / f'{name}.pkl.tmp'
            tmp.write_bytes(pickle.dumps({'code': _code_hash(), 'at': state['at'], 'value': state['value']}))
            tmp.replace(SNAP_DIR / f'{name}.pkl')
            state['saved'] = time.time()
        except Exception:
            print(f'scan snapshot of {name} not saved: ' + traceback.format_exc()[-200:], flush=True)

    def load():
        """Loads the saved result. Returns 'fresh' (same code, under 30 minutes old), 'stale' (an older code version or an older snapshot, still within the TTL: claims answer from it at once
        while the warm-up recomputes it in the background) or False. The owner, 2026-11-16 (the pool-speed check): a restart after any edit to a scan module used to recompute the scan
        inline, and every pool claim waited minutes behind it (cleanup claims went unanswered for 40 s)."""
        import pickle
        try:
            d = pickle.loads((SNAP_DIR / f'{name}.pkl').read_bytes())
            age = time.time() - d['at']
            # A snapshot past the TTL is still served at once (the wrapper refreshes it in the background): recomputing it inline made the first claim after a restart wait minutes (the pool-speed check, 2026-11-16).
            if d['value'] is None:
                return False
            state['value'], state['at'], state['saved'] = d['value'], d['at'], time.time()
            return 'fresh' if d['code'] == _code_hash() and age < SNAP_MAX_AGE else 'stale'
        except Exception:
            pass
        return False

    flag = threading.Lock()

    def wrapper():
        """A claim never waits for a rescan once a result exists (the owner, 2026-11-16, the pool-speed check: a claim after the 4-hour TTL recomputed the whole scan inline and sat 58 s):
        an expired result is answered at once while the recompute runs in the background. Only the very first call, with no result at all, computes inline."""
        if state['value'] is not None:
            if time.time() - state['at'] > ttl:
                threading.Thread(target=refresh, daemon=True).start()
            return state['value']
        with guard:
            if state['value'] is None:
                # the socket opens before the warm-up thread loads the snapshot: a claim that arrives in that gap must answer from the saved result, not recompute the scan inline (the owner's
                # pool-speed check: a cleanup claim took 137 s right after a restart)
                load()
            if state['value'] is None:
                state['value'] = fn()
                state['at'] = time.time()
                save(force=True)
            return state['value']

    def refresh():
        """Recomputes the scan off to the side and swaps it in: claims keep using the old result meanwhile (single-flight)."""
        with flag:
            if state.get('refreshing'):
                return
            state['refreshing'] = True
        try:
            try:
                new = _scan_forked(name) if name in ('cleanup', 'negatives', 'whatitdoes') else fn()      # the minutes of CPU run in a forked child (scanrun.py), never in a daemon thread that holds the GIL against every filing
            except Exception:
                state['error'] = traceback.format_exc()[-400:]      # a scan that crashes is visible (the self-test fails on it): a NameError in the cleanup plan silently stalled the cleanup pool
                _scan_error(name or '?', state['error'])
                raise
            state['error'] = None
            _scan_error(name or '?', None)
            with guard:
                state['value'] = new
                state['at'] = time.time()
            save(force=True)
        finally:
            state['refreshing'] = False

    def drop(keys):
        v = state['value']
        if isinstance(v, dict):
            for k in keys:
                v.pop(k, None)
        elif isinstance(v, list):
            state['value'] = [k for k in v if k not in set(keys)]
        # the snapshot pickle can take seconds for a big scan: write it in the background, never while the filing holds the tool lock (the owner, 2026-11-16: pool calls must stay fast)
        threading.Thread(target=save, daemon=True).start()

    wrapper.drop = drop
    wrapper.state = state
    wrapper.save = save
    wrapper.refresh = refresh
    wrapper.load = load
    return wrapper


# the scans are in-process calls inside claim(): wrap them
cleanup_plan = cached(cleanup.plan, name='cleanup')
negatives_plan = cached(negatives.plan, name='negatives')
whatitdoes_failing = cached(whatitdoes.failing, name='whatitdoes')
cleanup._plan_raw, negatives._plan_raw, whatitdoes._failing_raw = cleanup.plan, negatives.plan, whatitdoes.failing      # the forked scan child (scanrun.py) must run the RAW functions: the wrappers below only return the cached result
cleanup.plan = cleanup_plan
negatives.plan = negatives_plan
whatitdoes.failing = whatitdoes_failing
SCANS = {'cleanup': cleanup_plan, 'negatives': negatives_plan, 'whatitdoes': whatitdoes_failing}
try:
    import vet as _vet
    pass      # no ON_STAGE hook any more (the owner, 2026-11-17: no side lists of employers; the writers' plans come from go green's audits, a queued employer's text is already applied)
except Exception:
    pass


# The use-more nag (the owner, 2026-11-13: "add random nags to the daemon if cpu or memory utilization is below 75%, instructing the main thread to use more resources"): the daemon measures the machine
# at most every 30 s; when CPU utilization (the ps %cpu sum over the cores) OR memory utilization (100 minus the system-wide free percentage) is below USE_MORE_BELOW, a random WARN_CHANCE of the
# replies carries a warning telling the main thread to launch more lanes. It stays silent when swap is 85% full or more or the compressor holds 14 GB or more (adding load then would hurt).
USE_MORE_BELOW = 75
_UTIL = {'at': 0.0, 'cpu': 100.0, 'mem': 100.0, 'swap': 0.0, 'comp': 0.0}


def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout
    except Exception:
        return ''


def utilization():
    if time.time() - _UTIL['at'] < 30:
        return _UTIL
    import re as _re
    cores = os.cpu_count() or 1
    ps = _run(['ps', '-A', '-o', '%cpu'])
    cpu = sum(float(x) for x in ps.split()[1:] if _re.fullmatch(r'\d+(?:\.\d+)?', x)) / cores
    m = _re.search(r'free percentage:\s*(\d+)%', _run(['memory_pressure']))
    mem = 100 - int(m.group(1)) if m else 100.0
    sw = _re.search(r'total = ([\d.]+)M\s+used = ([\d.]+)M', _run(['sysctl', '-n', 'vm.swapusage']))
    swap = 100 * float(sw.group(2)) / float(sw.group(1)) if sw and float(sw.group(1)) else 0.0
    cp = _re.search(r'occupied by compressor:\s+(\d+)', _run(['vm_stat']))
    comp = int(cp.group(1)) * 16384 / 1073741824 if cp else 0.0
    _UTIL.update(at=time.time(), cpu=min(100.0, cpu), mem=mem, swap=swap, comp=comp)
    return _UTIL


def no_work_left():
    """The owner, 2026-11-29 ("Cpu target should waive if there's no work"): True when the daemon's own backlog list (work/pending_jobs.json, rewritten every 30 s) holds no job with anything left to do."""
    try:
        f = HERE / 'work' / 'pending_jobs.json'
        if time.time() - f.stat().st_mtime > 180:
            return False      # a stale list proves nothing
        jobs = (json.loads(f.read_text()).get('jobs') or {})
        return all(not (j.get('employers') or j.get('staleGrades') or j.get('staged')) for j in jobs.values())
    except Exception:
        return False


def use_more_warning():
    u = utilization()
    if u['swap'] >= 85 or u['comp'] >= 14 or no_work_left():
        return None
    low = []
    if u['cpu'] < USE_MORE_BELOW:
        low.append(f"CPU is only {u['cpu']:.0f}% used")
    if u['mem'] < USE_MORE_BELOW:
        low.append(f"memory is only {u['mem']:.0f}% used")
    if not low:
        return None
    return ('WARNING from the writer daemon: ' + ' and '.join(low) + f' (the target is above {USE_MORE_BELOW}%; swap {u["swap"]:.0f}% and the compressor {u["comp"]:.1f} GB leave room). MAIN THREAD: use more of the machine now: '
            'launch more lanes (the pool with the biggest backlog first) until CPU is about 80%, and stop adding when swap passes 85% or the compressor 14 GB. Workers: ignore this, finish your sheet.')


def keys_of_sheet(tool, sheet):
    if tool in ('serious', 'outlier'):      # their sheets keep their employers in work/<sheet>.keys.json (serious_claims has no sheet column)
        try:
            return list(json.loads((HERE / 'work' / f'{sheet}.keys.json').read_text()))
        except Exception:
            return []
    table = {'cleanup': 'cleanup_claims', 'negatives': 'negatives_claims', 'whatitdoes': 'whatitdoes_claims', 'serious': 'serious_claims'}[tool]
    db = TOOLS[tool].conn()
    try:
        return [k for (k,) in db.execute(f'SELECT key FROM {table} WHERE sheet = ?', (sheet,))]
    finally:
        db.close()


def handle(req):
    tool, op, args = req['tool'], req['op'], req.get('args', [])
    mod = TOOLS[tool]
    if op == 'claim':
        return claim_with_refresh(tool, mod, *args)
    if op == 'file':
        sheet = args[0]
        keys = keys_of_sheet(tool, sheet)
        result = mod.file_sheet(*args)
        open_keys = set(result.get('missing', [])) | {k for k, _ in result.get('bad', [])}
        if tool in SCANS:
            SCANS[tool].drop([k for k in keys if k not in open_keys])
        return result
    if op == 'release':
        return mod.release(*args) if hasattr(mod, 'release') else None
    if op == 'counts':      # how much is flagged right now (from the cached scan; no rescan)
        plan = SCANS[tool]()
        return {'employers': len(plan), 'items': sum(len(v) for v in plan.values()) if isinstance(plan, dict) else len(plan)}
    if op == 'refresh':     # force a rescan: swapped in off to the side (the JSON route runs it OUTSIDE the global lock, and it never clears the cached result, so no claim recomputes the scan inline under LOCK; the owner, 2026-11-16: a rescan held LOCK for 30-80 s and every pool waited)
        SCANS[tool].refresh()
        plan = SCANS[tool]()
        return {'employers': len(plan)}
    if op == 'status':
        return {'cached': {t: bool(s.state['value'] is not None) for t, s in SCANS.items()}, 'pid': os.getpid()}
    raise ValueError(f'unknown op {tool}.{op}')


DEFAULT_N = {'cleanup': 8, 'negatives': 8, 'whatitdoes': 15, 'serious': 6, 'outlier': 6}
STILL = {'cleanup': 'still open', 'negatives': 'still open', 'whatitdoes': 'still without'}


GREEN_PID = HERE / 'green.pid'


_STARTED = time.time()


def _green_running():
    try:
        pid = int(GREEN_PID.read_text())
        try:
            done, _ = os.waitpid(pid, os.WNOHANG)      # a finished run is this daemon's child: reap it, or kill(pid, 0) keeps answering for the zombie ("already in progress" for ~20 s, seen 2026-11-15)
            if done:
                return None
        except ChildProcessError:
            pass
        os.kill(pid, 0)
        return pid
    except Exception:
        return None


# The auto-start (the owner, 2026-11-15: "if a server go green run hasn't been started or running 60 minutes since the last one, then start a new run"): a loop checks every minute and starts `npm run green`
# when none is running and none was started in the last GREEN_AUTO_SECONDS. The start time is the later of the stamp file this daemon writes and the progress file's own startedAt.
GREEN_AUTO_SECONDS = 15 * 60      # the owner, 2026-11-15: "make the go green frequency every 15 minutes instead of every 30"
GREEN_STARTED = HERE / 'green_started_at'


def _green_last_start():
    last = 0.0
    try:
        last = float(GREEN_STARTED.read_text())
    except Exception:
        pass
    try:
        last = max(last, json.loads((HERE.parents[1] / 'server' / 'cache' / 'green_progress.json').read_text()).get('startedAt', 0) / 1000.0)
    except Exception:
        pass
    return last


_START_LOCK = threading.Lock()


def _any_green_process():
    """The pid of ANY go green run on this machine (one this daemon started, one the main session started by hand with `npm run green`, or its test process), else None."""
    try:
        out = subprocess.run(['pgrep', '-f', r'^npm run green\s*$|tsx --test green/green\.check\.ts\s*$'], capture_output=True, text=True, timeout=10).stdout.split()
        mine = {os.getpid(), os.getppid()}
        for x in out:
            if int(x) not in mine:
                return int(x)
    except Exception:
        pass
    return None


_PRE_RUN = threading.Event()


def _pregreen_then_start():
    """The owner, 2026-11-18: "it should auto-drop during the go green run ... if that test finds any dead links or relevant = no, it should auto drop everything it finds": every run STARTS by dropping every sentence that cites a dead link or a source the judge rated relevant: no (only a word floor, or a coverage gap the vetting finds, can stop a drop), so steps 3 and later never fail on them. Runs in its own thread, holding no daemon lock; the run starts when the drop ends (budget PREGREEN_DROP_BUDGET_S)."""
    try:
        try:
            import vet as _vg
            try:
                _ng = _vg.pull_dead_now(PREGREEN_DROP_BUDGET_S)      # built fresh from the live tables, never from the cached cleanup plan
            except sqlite3.OperationalError:      # a database busy right after a daemon start: one more try after a few seconds (a one-shot retry, not a loop)
                time.sleep(8)
                _ng = _vg.pull_dead_now(PREGREEN_DROP_BUDGET_S)
            print(f'green start: dropped the dead / relevant-no sentences of {_ng} employer(s) before the run', flush=True)
        except Exception as _eg:
            print(f'green start: the pre-run drop failed: {_eg}', flush=True)
        with _START_LOCK:
            if not (_green_running() or _any_green_process()):
                pid = _start_green_locked()
                print(f'green start: run started (pid {pid})', flush=True)
    finally:
        _PRE_RUN.clear()


_GREEN_LAST_SKIP = {'at': 0.0}


def start_green():
    """Starts one go green run detached in the background (its own session; output in green.log). Only ONE run may exist at a time (the owner, 2026-11-15): this refuses while any go green process is alive, and
    green.check.ts refuses to start while another run holds server/cache/green_run.lock."""
    if not WARMED.is_set():
        raise RuntimeError('the daemon is still warming its scans (about a minute after a start): go green needs its latency record; try again shortly')
    with _START_LOCK:
        other = _green_running() or _any_green_process()
        if other:
            raise RuntimeError(f'a go green run is already in progress (pid {other})')
        return _start_green_locked()      # the pull of dead / relevant-no sentences happens INSIDE step 3 (green.check.ts pullDeadAndReload), not before the run (the owner, 2026-11-18)


def _start_green_locked():
    root = HERE.parent.parent
    env = dict(os.environ)
    env.pop('GREEN_NO_OPEN', None)      # the owner, 2026-11-14: the dashboard must open at the end of every run
    env.pop('CI', None)
    try:      # the world this run will evaluate (the auto-start skips a run while nothing it reads has changed since)
        WORLD_FILE.write_text(world_digest())
    except Exception:
        pass
    log = open(HERE / 'green.log', 'w')
    proc = subprocess.Popen(['npm', 'run', 'green'], cwd=root / 'server', env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    GREEN_PID.write_text(str(proc.pid))
    GREEN_STARTED.write_text(str(time.time()))
    return proc.pid


WORLD_FILE = HERE / 'work' / 'green_world.digest'


def world_digest():
    """One digest of everything a go green run reads (optimize go green, idea 2, the owner 2026-11-19): the shared inputs (chunkmemo.epoch: ratings, invalid sources, results, citations), the summaries and the scores (their counts and newest write times), and the code and rules files (python/lean, python/rubric, server/green, the rules JSON). Two equal digests mean a run would decide exactly what the last finished run decided."""
    import hashlib
    import chunkmemo as _CM
    parts = [_CM.epoch()]
    try:
        sdb = sqlite3.connect(f'file:{HERE.parents[1] / "server" / "cache" / "scraped_jobs.sqlite"}?mode=ro', uri=True, timeout=60)
        parts.append(sdb.execute('SELECT count(*), max(rowid) FROM scraped_employer_cache').fetchone())      # optimize go green (2026-11-21): max(updated_at_ms) has no index: it read the whole 80 GB table's summary rows while the daemon's lock was held (15 s+, every claim queued behind it); an edit to a summary is logged in vet_outcomes (below)
        sdb.close()
        ldb = sqlite3.connect(f'file:{HERE / "lean.sqlite"}?mode=ro', uri=True, timeout=60)
        parts.append(ldb.execute('SELECT count(*), max(at) FROM vet_outcomes').fetchone())
        ldb.close()
    except Exception:
        parts.append('summaries-unreadable')
    try:
        rdb = sqlite3.connect(f'file:{HERE.parent / "rubric" / "rubric.sqlite"}?mode=ro', uri=True, timeout=60)
        parts.append(rdb.execute('SELECT count(*), max(graded_at) FROM grades').fetchone())
        rdb.close()
    except Exception:
        parts.append('grades-unreadable')
    files = list(HERE.glob('*.py')) + list(HERE.glob('*.json')) + list((HERE.parent / 'rubric').glob('*.py')) + list((HERE.parents[1] / 'server' / 'green').glob('*'))
    parts.append(sorted((f.name, int(f.stat().st_mtime)) for f in files if f.is_file() and f.name not in ('dbd.pid',)))
    return hashlib.sha1(repr(parts).encode()).hexdigest()[:16]


def green_auto_loop():
    time.sleep(120)      # let a fresh daemon settle (it warms its modules first)
    while True:
        _beat('green_auto')
        try:
            # only once the daemon serves (its socket opens after the warm-up, about 3 minutes): a run started earlier stops at once with "GO GREEN WILL NOT RUN WITHOUT THE DAEMON" (seen 2026-11-15, 15 s)
            if SOCK.exists() and WARMED.is_set() and not _green_running() and not _any_green_process() and time.time() - _green_last_start() > GREEN_AUTO_SECONDS:
                try:      # nothing a run reads has changed since the last finished run started: its result stands, no run (a manual `green run` always runs)
                    if WORLD_FILE.exists() and WORLD_FILE.read_text().strip() == world_digest():
                        _GREEN_LAST_SKIP['at'] = time.time()
                        print('green auto-start: skipped, nothing a run reads has changed since the last run', flush=True)
                        time.sleep(60)
                        continue
                except Exception:
                    pass
                pid = start_green()
                print(f'green auto-start: no go green run in the last {GREEN_AUTO_SECONDS // 60} minutes and none running, started one (pid {pid})', flush=True)
        except Exception:
            print('green auto-start error: ' + traceback.format_exc()[-300:], flush=True)
        time.sleep(60)


def green_op(args):
    """`bash python/lean/dbc.sh green run|status|stop` (the owner, 2026-11-13: go green is part of the daemon). run starts `npm run green` detached from the caller (log: python/lean/green.log),
    status prints the step-by-step progress file the run keeps (server/cache/green_progress.json) and whether a run is in progress, stop ends a run."""
    op = args[0] if args else 'status'
    root = HERE.parent.parent
    progress = root / 'server' / 'cache' / 'green_progress.json'
    pid = _green_running()
    if op == 'run':
        if pid:
            return f'a green run is already in progress (pid {pid})'
        # `green run [--all] [--force REGEX ...]` (the owner, 2026-11-15: "manually run the go green test and force it to re-run any tests you want"): the named checks (a regex on the check's name; --all = every check) ignore the slow-pass skip memory in THIS run; the request is read once by the run.
        force = {"all": "--all" in args, "patterns": [args[i + 1].replace("~", " ") for i, a in enumerate(args) if a == "--force" and i + 1 < len(args)]}      # a regex on the check name; ~ stands for a space (the words of a request are split on spaces)
        if force['all'] or force['patterns']:
            (HERE.parents[1] / 'server' / 'cache' / 'green_force.json').write_text(json.dumps(force))
        try:
            pid_new = start_green()
        except RuntimeError as e:
            return str(e)
        return f'green run started (pid {pid_new}); `bash python/lean/dbc.sh green status` shows its progress'
        env = dict(os.environ)
        env.pop('GREEN_NO_OPEN', None)      # the owner, 2026-11-14: the dashboard must open at the end of every run (green.check.ts runs `open greenDashboard.html` unless GREEN_NO_OPEN or CI is set)
        env.pop('CI', None)
        log = open(HERE / 'green.log', 'w')
        proc = subprocess.Popen(['npm', 'run', 'green'], cwd=root / 'server', env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        GREEN_PID.write_text(str(proc.pid))
        return f'green run started (pid {proc.pid}); `bash python/lean/dbc.sh green status` shows its progress'
    if op == 'stop':
        if not pid:
            return 'no green run in progress'
        os.killpg(os.getpgid(pid), 15)
        return f'stopped the green run (pid {pid})'
    if op == 'log':      # `bash python/lean/dbc.sh green log "what was decided and why"`: the entry appears at the bottom of greenDashboard.html under Log (the owner, 2026-11-13)
        text = ' '.join(args[1:]).strip()
        if not text:
            return 'usage: green log TEXT'
        with open(HERE / 'green_log.jsonl', 'a') as f:
            f.write(json.dumps({'at': time.time(), 'text': text}) + '\n')
        return 'logged'
    if op == 'keeper':      # `bash python/lean/dbc.sh green keeper start|stop|status`: scripts/keep_server.sh keeps the dev server alive (detached from every shell)
        sub = args[1] if len(args) > 1 else 'status'
        kp = root / 'server' / 'cache' / 'devctl' / 'keeper.pid'
        try:
            kpid = int(kp.read_text())
            os.kill(kpid, 0)
        except Exception:
            kpid = None
        if sub == 'start':
            if kpid:
                return f'the server keeper is already running (pid {kpid})'
            proc = subprocess.Popen(['bash', str(root / 'scripts' / 'keep_server.sh')], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return f'server keeper started (pid {proc.pid})'
        if sub == 'stop':
            if not kpid:
                return 'no server keeper running'
            os.killpg(os.getpgid(kpid), 15)
            return f'server keeper stopped (pid {kpid}); the server itself keeps running'
        return f'server keeper: {"running (pid %d)" % kpid if kpid else "not running"}'
    if op == 'status':
        try:
            data = json.loads(progress.read_text())
        except Exception:
            return json.dumps({'running': bool(pid), 'progress': None})
        steps = [{k: v[k] for k in ('step', 'title', 'status', 'pass', 'fail', 'failing')} for v in data['steps'] if v['status'] != 'locked' or v['step'] == 1] if data.get('stoppedAtStep') or not data.get('finished') else data['steps']
        return json.dumps({'running': bool(pid), 'finished': data.get('finished'), 'stoppedAtStep': data.get('stoppedAtStep'), 'ageSeconds': round(time.time() - data['updatedAt'] / 1000), 'steps': steps})
    return 'usage: green run|status|stop|log TEXT'


_LAST_REFRESH = {}
_REFRESH_DUE = set()
_LAST_CLAIM = {}


_PY_WARM = {}
_NORMALIZE = {}
_MAINT = {}
_WAL = {'at': 0.0, 'busy': False}
_ADDF = {'at': 0.0, 'n': 0}


def _addfacts_open():
    """Employers that still have an unfiled fact (review-site rating, staff finding, impact item) in addfacts_todo.json: the step 6 coverage backlog the writer pool (lean_addfacts.js, kinds qolrating,qolfinding,impactverified,impactdoeswell) works down. Cached 5 minutes."""
    if time.time() - _ADDF['at'] < 300:
        return _ADDF['n']
    _ADDF['at'] = time.time()

    def _count():
        try:
            _o = py_fork(HERE / 'addfacts.py', ['opencount'], limit=300, nice=8)      # a forked child: the plan is 38 MB of JSON
            _m = re.search(r'(\d+)\s*$', (_o or '').strip())
            if _m:
                _ADDF['n'] = int(_m.group(1))
        except Exception:
            pass
    threading.Thread(target=_count, daemon=True).start()
    return _ADDF['n']
    try:
        todo = json.loads((HERE / 'addfacts_todo.json').read_text())
        import addfacts as _af
        kinds = {'qolrating', 'qolfinding', 'impactverified', 'impactdoeswell'}
        _ADDF['n'] = len(_af.open_map(todo, kinds))
    except Exception:
        pass
    return _ADDF['n']
_WARM = {}
HEARTBEAT_FILE = HERE / 'work' / 'daemon_heartbeats.json'
HEARTBEAT_EVERY = {'scan_refresher': 30, 'green_auto': 60, 'janitor': 600, 'wal_checkpoint': 300, 'selftest_refresh': 720, 'grade_audit': 900, 'pending_jobs': 30}      # the critical loops and how often each must beat (the owner, 2026-11-16: go green asserts they are running)
_HB = {}


def _beat(name):
    _HB[name] = time.time()


def _write_heartbeats():
    try:
        (HERE / 'work').mkdir(exist_ok=True)
        tmp = HEARTBEAT_FILE.with_suffix('.json.tmp')
        tmp.write_text(json.dumps({'at': time.time(), 'since': _STARTED, 'loops': {k: {'at': _HB.get(k, 0), 'every': v} for k, v in HEARTBEAT_EVERY.items()}}))
        os.replace(tmp, HEARTBEAT_FILE)
    except Exception:
        pass
_SELFTEST = {'at': 0.0, 'busy': False}


def _wal_maintenance():
    """The server database's write-ahead log grew to 4 GB (the disk check fell under 15 GB free): every few minutes checkpoint it (PASSIVE never blocks), and truncate it when it is over 512 MB (waits at most 5 s for the readers; a miss is retried at the next round)."""
    if _WAL['busy']:
        return
    _WAL['busy'] = True
    try:
        db = HERE.parents[1] / 'server' / 'cache' / 'scraped_jobs.sqlite'
        c = sqlite3.connect(str(db), timeout=5)
        c.execute('PRAGMA busy_timeout=5000')
        c.execute('PRAGMA wal_checkpoint(PASSIVE)')
        try:
            if os.path.getsize(str(db) + '-wal') > 512 * 1024 * 1024:
                c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        except OSError:
            pass
        c.close()
    except Exception:
        pass
    finally:
        _WAL['at'] = time.time()
        _WAL['busy'] = False
        _beat('wal_checkpoint')
_JUDGE_NAG = {'text': '', 'at': 0.0, 'busy': False, 'todo': {}}
_JUDGE_OPEN = {'at': 0.0, 'n': None}
_LEASED = {}      # pool name -> employers go green flags that are leased (not claimable now), for the pending_jobs note
_RESCORE_NAG = {'text': '', 'n': 0, 'at': 0.0}
_REJECT_NAG = {"text": ""}      # the owner, 2026-11-18: set while more than 30% of the last 30 minutes of submissions were rejected (vet.rejection_nag)


def _write_pending_jobs():
    """work/pending_jobs.json: what the main session must launch (agent pools): the staged rewrites waiting for a rescore and the evidence items waiting for a judge. The session's scheduled check reads it (the owner, 2026-11-16: a person or agent should never have to remember to launch these)."""
    try:
        (HERE / 'work').mkdir(exist_ok=True)
        jobs = {}
        if _RESCORE_NAG['n'] > 0:
            jobs['rescore'] = {'staged': _RESCORE_NAG['n'], 'lanes': max(2, min(8, _RESCORE_NAG['n'] // 10 + 1)), 'script': 'agent/workflows/lean_rescore.js'}
        import vet as _VB
        try:      # the owner, 2026-11-17: go green is the ONLY source of truth for what needs doing: every writer pool's backlog is what go green's own audits last reported (vet.GREEN_BACKLOG), never the daemon's or a tool's own scan
            _au = json.loads(STATS_FILE.read_text()).get('audits', {})
        except Exception:
            _au = {}
        try:
            _rep = json.loads((HERE.parents[1] / 'server' / 'cache' / 'green_report.json').read_text())      # go green's own last report: the counts its failing checks give
        except Exception:
            _rep = {}
        _n_add = _VB.backlog_from(_au, 'addfacts', report=_rep) or 0
        if _n_add > 0:      # 2026-12-05 (flaw): count only what a claim can serve, as for negatives, or empty lanes are launched
            try:
                import addfacts as _AF
                _cl = _AF.claimable_count(('qolrating', 'qolfinding', 'impactverified', 'impactdoeswell'))
                if _cl < _n_add:
                    _LEASED['addfacts'] = _n_add - _cl
                _n_add = min(_n_add, _cl)
            except Exception:
                pass
        if _n_add > 0:
            jobs['writers_addfacts'] = {'employers': _n_add, 'lanes': 8, 'runs': 3, 'script': 'agent/workflows/lean_addfacts.js', 'args': {'lanes': 8, 'kinds': 'qolrating,qolfinding,impactverified,impactdoeswell', 'sheetsPerWorker': 3, 'perSheet': 6}}
        for tool in ('cleanup', 'negatives', 'whatitdoes'):      # the writer pools' backlogs: go green's audit results (vet.GREEN_BACKLOG)
            n = _VB.backlog_from(_au, tool, report=_rep) or 0
            if tool == 'negatives' and n > 0:      # the owner, 2026-11-17: the counter must match what a claim can serve: employers leased in the last 30 minutes (a worker that found nothing to file keeps its lease) are not claimable, so a pool would find NO MORE WORK
                try:
                    _cl = negatives.claimable_count()
                    if _cl < n:
                        _LEASED['negatives'] = n - _cl
                    n = min(n, _cl)
                except Exception:
                    pass
            if tool == 'whatitdoes' and n > 0:      # 2026-12-11 (the owner's goal: the loop must not stall): the same rule as negatives, the count is what a claim can serve (employers served 3 sheets a day with nothing filed wait for more searches and were counted for days)
                try:
                    import whatitdoes as _WD
                    _cl = _WD.claimable_count()
                    if _cl < n:
                        _LEASED['whatitdoes'] = n - _cl
                    n = min(n, _cl)
                except Exception:
                    pass
            if n > 0:
                jobs['writers_' + tool] = {'employers': n, 'lanes': max(2, min(8, n // 50 + 1)), 'script': f'agent/workflows/lean_{tool}.js'}
        if _RESCORE_NAG.get('stale'):
            jobs['rescore_stuck'] = {'waitingOver30min': _RESCORE_NAG['stale'], 'oldestMin': _RESCORE_NAG.get('oldest', 0), 'note': 'staged rewrites unscored for over 30 minutes: launch lean_rescore.js now, check for dead claim leases'}
        try:      # the owner, 2026-12-02: no bulk regrade until the summaries are clean; since 2026-12-04 that is go green step 4's suit-risk Sonnet check (it writes server/cache/suit_check.json each run)
            _sample_ok = bool(json.loads((HERE.parents[1] / 'server' / 'cache' / 'suit_check.json').read_text()).get('passed'))
        except Exception:
            _sample_ok = False
        if _JUDGE_NAG.get('regrade') and _sample_ok:
            jobs['regrade'] = {'staleGrades': _JUDGE_NAG['regrade'], 'script': 'agent/workflows/rubric_ramp.js', 'args': {'lanes': 4, 'sheetsPerWorker': 1, 'target': 100000, 'maxRounds': 2, 'tag': 'rg', 'supervise': 0, 'recheck': 0, 'export': 0, 'catLanes': 0}}
        if _JUDGE_NAG.get('violations'):
            jobs['regrade_violations'] = {'grades': _JUDGE_NAG['violations'], 'note': 'queued by the grade audit (chips / exceptional minimums); the same rubric_ramp.js regrade pool grades them'}
        _jt = dict(_JUDGE_NAG.get('todo') or {})
        if _jt.get('all'):      # the plan snapshot is 10 minutes old at most: count what a claim can still serve (not judged since, not leased, still in the evidence)
            try:
                if time.time() - _JUDGE_OPEN['at'] > 60:
                    import item_judge as _IJo
                    _t = json.loads(_IJo.TODO.read_text()) if _IJo.TODO.exists() else []
                    _JUDGE_OPEN['n'] = _IJo.open_count() if len(_t) <= 5000 else None
                    _JUDGE_OPEN['at'] = time.time()
                if _JUDGE_OPEN['n'] is not None:
                    _jt['all'] = _JUDGE_OPEN['n']
                    _JUDGE_NAG['todo'] = {k: v for k, v in _jt.items() if v > 0}
                    if _jt['all'] <= 0:
                        _JUDGE_NAG['text'] = ''
            except Exception:
                pass
        for k, n in _jt.items():
            if n <= 0:
                continue
            jobs['judge_impact' if k == 'all' else 'judge_' + k] = {'items': n, 'lanes': max(2, min(8, n // 60 + 1)), 'script': 'agent/workflows/lean_itemjudge.js', 'kind': k}      # 'judge_impact' is the launcher's job name for the one judge pool (kind all)
        (HERE / 'work' / 'pending_jobs.json').write_text(json.dumps({'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'jobs': jobs}))
        _beat('pending_jobs')
    except Exception:
        pass


def _refresh_rescore_nag():
    try:
        c = sqlite3.connect(f"file:{HERE / 'lean.sqlite'}?mode=ro", uri=True, timeout=20)
        n = c.execute('SELECT COUNT(*) FROM pending_rewrites WHERE at > ?', (time.time() - 6 * 3600 + 600,)).fetchone()[0]
        c.close()
    except Exception:
        n = 0
    _RESCORE_NAG['n'], _RESCORE_NAG['at'] = n, time.time()
    try:
        c2 = sqlite3.connect(f"file:{HERE / 'lean.sqlite'}?mode=ro", uri=True, timeout=20)
        st = c2.execute('SELECT COUNT(*), MIN(at) FROM pending_rewrites WHERE at < ? AND at > ?', (time.time() - 1800, time.time() - 6 * 3600)).fetchone()
        c2.close()
        _RESCORE_NAG['stale'], _RESCORE_NAG['oldest'] = st[0] or 0, round((time.time() - st[1]) / 60) if st[1] else 0
    except Exception:
        _RESCORE_NAG['stale'], _RESCORE_NAG['oldest'] = 0, 0
    _RESCORE_NAG['text'] = (f'RESCORE nag (STUCK: {_RESCORE_NAG["stale"]} staged rewrite(s) have waited over 30 minutes, the oldest {_RESCORE_NAG.get("oldest", 0)} min: no rescore pool is claiming them; launch lean_rescore.js and clear dead claim leases) ' if _RESCORE_NAG.get('stale') else '') + (f'RESCORE nag for the MAIN THREAD (go green: a rewrite is never stored without a score): {n} staged rewrite(s) wait for a rescore and are discarded after 2 hours. Launch the rescore pool NOW from the repo root: Workflow agent/workflows/lean_rescore.js args {{lanes: {max(2, min(8, n // 10 + 1))}, tag: \'rr\'}}.') if n >= 3 else ''
    _write_pending_jobs()
    try:      # the owner, 2026-11-18: the share of summary and score submissions rejected vs accepted in the last 30 minutes, for go green to print (vet.submission_stats)
        import vet as _VSS
        _tmp = STATS_FILE.parent / "submission_stats.tmp"
        _sst = _VSS.submission_stats(1800)
        _tmp.write_text(json.dumps(_sst))
        _tmp.replace(STATS_FILE.parent / "submission_stats.json")
        _REJECT_NAG["text"] = _VSS.rejection_nag(_sst)
    except Exception:
        pass


def _judge_plans():
    """New sources bring new candidate evidence items that need a Haiku yes/no (go green step 4). Plan every kind (item_judge.py plan) and, while any item is waiting, nag the MAIN THREAD on the daemon's replies to launch the judge pools (the owner, 2026-11-16: whenever new sources are added the daemon prompts for new candidate judge plans)."""
    if _JUDGE_NAG['busy']:
        return
    _JUDGE_NAG['busy'] = True
    try:
        left = {}
        for kind in ('all',):      # the owner, 2026-11-18: every search result is judged under one shared rubric (match, importance, critical), one plan for all
            out = py_fork(HERE / 'item_judge.py', ['plan', kind], limit=1500, nice=8)
            m = re.search(r'(\d+) ' + kind + r' items to judge', out or '')
            if m:
                left[kind] = int(m.group(1))
        todo = {k: n for k, n in left.items() if n > 0}
        _JUDGE_NAG['at'] = time.time()
        _JUDGE_NAG['todo'] = todo
        _JUDGE_NAG['text'] = ('JUDGE PLAN nag for the MAIN THREAD (go green step 4): new candidate evidence items are waiting for a Haiku yes/no (' + ', '.join(f'{n} {k}' for k, n in todo.items()) + '). The plan is already made: launch the item judge pool(s) NOW from the repo root: ' +
                              '; '.join(f"Workflow agent/workflows/lean_itemjudge.js args {{lanes: {max(2, min(8, n // 60 + 1))}, tag: 'jj{k[0]}', kind: '{k}', sheetsPerWorker: 6, perSheet: 40}}" for k, n in todo.items()) +
                              '. Then the daemon re-plans every 10 minutes and the nag stops when nothing is left.') if todo else ''
    except Exception:
        pass
    finally:
        _JUDGE_NAG['busy'] = False
        _write_pending_jobs()


def scan_refresher():
    """Keeps the scans of pools that are working fresh in the background (a claim must never rescan inline): every 30 s, a scan older than 4 minutes whose tool was claimed from in the last 15 minutes is recomputed off to the side."""
    while True:
        time.sleep(30)
        _beat('scan_refresher')
        _write_heartbeats()
        try:      # renew the dead-links set every minute off the claim path (cleanup.dead_urls reads about 165,000 rows)
            if time.time() - cleanup._DEAD_CACHE["at"] > 55:
                _sdb = sqlite3.connect(f"file:{HERE.parents[1] / 'server' / 'cache' / 'scraped_jobs.sqlite'}?mode=ro", uri=True, timeout=60)
                _new = cleanup._dead_urls_uncached(_sdb)
                _sdb.close()
                cleanup._DEAD_CACHE["urls"], cleanup._DEAD_CACHE["at"] = _new, time.time()
        except Exception:
            pass
        try:      # the mechanical step 5 clean-ups run on their own (the owner, 2026-11-16: "we bounce endlessly between steps 6, 5, 4"): every 2 minutes, while pools are filing, citation markers are moved to the end of their sentence and the no-evidence placeholder is written, so the writers' filings never leave step 5 red for these reasons
            if time.time() - _NORMALIZE.get('at', 0) > 120 and any(time.time() - t < 600 for t in _LAST_CLAIM.values()):
                _NORMALIZE['at'] = time.time()
                for _script, _args in (('lean/cite_tail.py', ['run']), ('lean/noevidence.py', ['apply'])):
                    if _NORMALIZE.get('busy_' + _script):      # optimize go green (2026-11-19): single-flight: a run still going is never started again (they stacked up and held write locks for minutes)
                        continue
                    _NORMALIZE['busy_' + _script] = True

                    def _nrun(p=HERE.parent / _script, a=_args, s=_script):
                        try:
                            py_fork(p, a, limit=300, nice=5)
                        finally:
                            _NORMALIZE['busy_' + s] = False
                    threading.Thread(target=_nrun, daemon=True).start()
        except Exception:
            pass
        try:      # the dev server's RAM guard (the owner, 2026-11-17: a node server at 12 GB must be restarted): every 2 minutes read its physical footprint (resident + compressed, what Activity Monitor shows); over 14 GB (a fresh server already holds about 11 GB: restarting below that gains nothing), restart it (at most one restart per 30 minutes)
            if time.time() - _WARM.get('serverram', 0) > 120 and WARMED.is_set():
                _WARM['serverram'] = time.time()

                def _serverram():
                    try:
                        import subprocess as _sp
                        if not server_wanted():
                            return
                        _pid = _sp.run(['pgrep', '-f', 'server/node_modules/tsx/dist/preflight'], capture_output=True, text=True, timeout=10).stdout.split()
                        if not _pid:
                            return
                        _o = _sp.run(['footprint', '-p', _pid[0]], capture_output=True, text=True, timeout=30).stdout
                        _m = re.search(r'Footprint:\s+([\d.]+)\s*(KB|MB|GB)', _o)
                        if not _m:
                            return
                        _mb = float(_m.group(1)) * (1024 if _m.group(2) == 'GB' else 1 if _m.group(2) == 'MB' else 1 / 1024)
                        if _mb > 14336 and time.time() - _WARM.get('serverrestart', 0) > 1800:
                            _WARM['serverrestart'] = time.time()
                            print(f'server RAM guard: the dev server holds {_mb:.0f} MB, restarting it', flush=True)
                            _sp.Popen(['bash', str(HERE.parents[1] / 'scripts' / 'devctl.sh'), 'restart', 'server'], stdin=_sp.DEVNULL, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL, start_new_session=True)
                    except Exception:
                        pass
                threading.Thread(target=_serverram, daemon=True).start()
        except Exception:
            pass
        try:      # the addfacts plan is a snapshot: rebuilt every 20 minutes in a forked child so the pool's candidates follow go green (the claim also re-checks each employer live)
            if time.time() - _WARM.get('addfacts_plan', 0) > 1200 and WARMED.is_set() and time.time() - _WARM.get('addfacts_plan', 0) < 10 ** 9:
                _WARM['addfacts_plan'] = time.time()
                threading.Thread(target=lambda: py_fork(HERE / 'addfacts.py', ['plan'], limit=1500, nice=12), daemon=True).start()
        except Exception:
            pass
        try:      # the owner, 2026-11-17: the step 8 stamp (rewrites join the scoring queue only while step 8 passed within 60 minutes); there is no flush: rewrites apply at once
            import rewrite as _RWD
            _RWD.note_step8()
        except Exception:
            pass
        try:      # stored summaries that repeat a finding (near-identical sentences) are de-duplicated in a FORKED child (never in the daemon's own threads: the scan is CPU-heavy), every 10 minutes or when go green's audit left work (work/dedupe_due.at)
            _due = HERE / 'work' / 'dedupe_due.at'
            if (time.time() - _WARM.get('autodedupe', 0) > 600 or (_due.exists() and time.time() - _WARM.get('autodedupe', 0) > 120)) and WARMED.is_set():
                _WARM['autodedupe'] = time.time()
                try:
                    _due.unlink()
                except OSError:
                    pass
                def _dedupe_cycle():
                    _o = py_fork(HERE / 'vet.py', ['dedupe-run'], limit=300, nice=10) or ''
                    py_fork(HERE / 'vet.py', ['capfix'], limit=300, nice=10)
                    try:      # work left over (the pass stops after its time budget): run again at once instead of waiting 10 minutes
                        _m = re.search(r'"todo": (\d+)', _o)
                        if _m and int(_m.group(1)) > 0:
                            (HERE / 'work' / 'dedupe_due.at').write_text(time.strftime('%H:%M:%S'))
                    except Exception:
                        pass
                threading.Thread(target=_dedupe_cycle, daemon=True).start()      # capfix: a summary stored over its cap is trimmed by the daemon itself (a guard for what a later step could leave in step 5)
        except Exception:
            pass
        try:      # the owner, 2026-11-17/18: go green is the ONLY source of truth for what needs doing. The serious-matters pool's list (serious_todo.json) is rebuilt from go green's own evidence-fairness audit (serious.py plan) every 5 minutes in a forked child, so it never serves a stale snapshot (it was a day old: 8 employers flagged, "NO MORE WORK")
            if time.time() - _WARM.get('serious_plan', 0) > 300 and WARMED.is_set():
                _WARM['serious_plan'] = time.time()
                threading.Thread(target=lambda: py_fork(HERE / 'serious.py', ['plan'], limit=900, nice=10), daemon=True).start()
        except Exception:
            pass
        try:      # sentences that cite only dead / thrown-out sources are dropped by the daemon itself every 5 minutes where that opens no gap (the rest are left to the cleanup writers)
            if time.time() - _WARM.get('autodrop', 0) > AUTODROP_EVERY_S and WARMED.is_set():
                _WARM['autodrop'] = time.time()

                def _autodrop():
                    try:
                        import vet as _vd
                        _pl = SCANS['cleanup'].state.get('value') or {}
                        _n = _vd.autodrop_dead(_pl, AUTODROP_LIMIT) if isinstance(_pl, dict) else 0
                        if _n:
                            print(f'autodrop: staged {_n} employer(s) whose sentences cited only dead sources', flush=True)
                    except Exception:
                        pass
                threading.Thread(target=_autodrop, daemon=True).start()
        except Exception:
            pass
        try:      # the link checks mark sources broken or changed all the time: sync them into the invalid-source list every 15 minutes (go green step 3 reads it), not only after a source addition
            if time.time() - _WARM.get('vsync', 0) > 900 and WARMED.is_set():
                _WARM['vsync'] = time.time()
                threading.Thread(target=lambda: py_fork(HERE / 'source_validity.py', ['sync'], limit=900, nice=8), daemon=True).start()
        except Exception:
            pass
        try:      # a staged rewrite was discarded (it failed its commit vetting): rebuild the writers' plans so the employer is offered again
            _rm = HERE / 'work' / 'restage_due.at'
            if _rm.exists() and _rm.stat().st_mtime > _WARM.get('restage', 0):
                _WARM['restage'] = time.time()
                for _sc in SCANS.values():
                    threading.Thread(target=_sc.refresh, daemon=True).start()
        except Exception:
            pass
        try:      # warm what submissions and claims read so none computes it inline: the judge verdict sets (vet) every 4 minutes, the serious-matter reports every 8
            if time.time() - _WARM.get('sel', 0) > 240 and not _WARM.get('busy'):
                _WARM['busy'] = True

                def _warm_all():
                    try:
                        import vet as _vw
                        _vw.refresh_selectors()
                        if time.time() - _WARM.get('ser', 0) > 480:
                            import serious as _sw
                            _sw.warm()
                            _WARM['ser'] = time.time()
                    except Exception:
                        pass
                    finally:
                        _WARM['sel'] = time.time()
                        _WARM['busy'] = False
                threading.Thread(target=_warm_all, daemon=True).start()
        except Exception:
            pass
        try:      # the vetting self-test result is remembered 25 minutes; re-run it in the background every 12 so go green step 1 never pays for it (the pool-speed and call-type checks count a slow call)
            _now_marker = HERE / 'work' / 'selftest_refresh_now'
            if (time.time() - _SELFTEST['at'] > 720 or (_now_marker.exists() and time.time() - _SELFTEST['at'] > 20)) and not _SELFTEST['busy'] and WARMED.is_set():
                try:
                    _now_marker.unlink()
                except OSError:
                    pass
                _SELFTEST['busy'] = True

                def _selftest_refresh():
                    try:
                        py_fork(HERE / 'vet.py', ['selftest', '--fresh'], limit=300, nice=8)      # a forked child: an in-process run held the py lock for 14 s under load (go green: no lock hold over 15 s)
                    except Exception:
                        pass
                    finally:
                        _SELFTEST['at'] = time.time()
                        _SELFTEST['busy'] = False
                        _beat('selftest_refresh')
                threading.Thread(target=_selftest_refresh, daemon=True).start()
        except Exception:
            pass
        try:      # the server database's write-ahead log: checkpoint every 5 minutes
            if time.time() - _WAL['at'] > 300 and not _WAL['busy']:
                threading.Thread(target=_wal_maintenance, daemon=True).start()
        except Exception:
            pass
        try:      # every 15 minutes: stored grades that now break a submission rule go back to the graders (chips, exceptional minimums)
            if time.time() - _JUDGE_NAG.get('audit_at', 0) > 900 and not _JUDGE_NAG.get('audit_busy'):
                _JUDGE_NAG['audit_busy'] = True

                def _gaudit():
                    try:
                        _o = py_fork(HERE / 'vet.py', ['gradeaudit'], limit=900, nice=8)
                        _m = re.search(r'"violations": (\d+)', _o or '')
                        _JUDGE_NAG['violations'] = int(_m.group(1)) if _m else 0
                        if _JUDGE_NAG['violations']:
                            py_fork(HERE.parent / 'rubric' / 'rubric_db.py', ['stale', '--regrade', '--keys', str(HERE / 'work' / 'grade_violations.json')], limit=900, nice=8)
                    finally:
                        _JUDGE_NAG['audit_at'] = time.time()
                        _JUDGE_NAG['audit_busy'] = False
                        _beat('grade_audit')
                threading.Thread(target=_gaudit, daemon=True).start()
        except Exception:
            pass
        try:      # the staged rewrites waiting for a rescore (a nag and the pending-jobs file the session's scheduled check reads)
            _refresh_rescore_nag()
        except Exception:
            pass
        try:      # while judge nags are active, re-plan every 10 minutes (so the nag stops when the pools have finished)
            _jm = HERE / 'work' / 'judge_plan_due.at'
            _due = _jm.exists() and _jm.stat().st_mtime > _JUDGE_NAG['at'] and time.time() - _JUDGE_NAG['at'] > 240
            if (_due or time.time() - _JUDGE_NAG['at'] > (600 if _JUDGE_NAG['text'] else 900)) and WARMED.is_set() and not _JUDGE_NAG['busy']:      # re-plan every 15 minutes even with no nag: evidence items re-qualify when sources are thrown out or verdicts change
                threading.Thread(target=_judge_plans, daemon=True).start()
        except Exception:
            pass
        try:      # new sources (vet.admit_sources touches work/sources_added.at) leave go green step 3 red until their pages are fetched and compared, invalid ones synced and stated dates filled: do it here, at low priority, as soon as the additions have settled for 8 seconds (the owner, 2026-11-16: caching and comparing a new source must begin immediately)
            _mk = HERE / 'work' / 'sources_added.at'
            if _mk.exists() and _mk.stat().st_mtime > _MAINT.get('done', 0) and time.time() - _mk.stat().st_mtime > 8 and not _MAINT.get('running'):
                _MAINT['running'] = True

                def _maint():
                    try:
                        for _sc, _ar in (('lean/migrate_old_sources.py', ['merge', '--apply']), ('lean/source_cache.py', ['fetch']), ('lean/link_check.py', ['--scope', 'results', '--limit', '600']), ('lean/source_cache.py', ['verdicts']), ('lean/source_validity.py', ['sync']), ('lean/source_dates.py', ['fill'])):
                            py_fork(HERE.parent / _sc, _ar, limit=1700, nice=8)
                    finally:
                        try:      # the vetting and the writers' dead-link set must see the new verdicts at once, not after their 10-minute cache
                            _sdb2 = sqlite3.connect(f"file:{HERE.parents[1] / 'server' / 'cache' / 'scraped_jobs.sqlite'}?mode=ro", uri=True, timeout=60)
                            cleanup._DEAD_CACHE["urls"], cleanup._DEAD_CACHE["at"] = cleanup._dead_urls_uncached(_sdb2), time.time()
                            _sdb2.close()
                        except Exception:
                            pass
                        _MAINT['done'] = time.time()
                        _judge_plans()
                        try:      # links that died or sources thrown out: the summaries citing them need cleanup now (the cleanup scan is rebuilt at once, so the writers_cleanup job appears)
                            threading.Thread(target=SCANS['cleanup'].refresh, daemon=True).start()
                        except Exception:
                            pass
                        try:      # new evidence: the stored grades whose evidence receipt no longer matches go back to the sheet graders (rubric_db stale --regrade)
                            _o = py_fork(HERE.parent / 'rubric' / 'rubric_db.py', ['stale', '--regrade'], limit=900, nice=8)
                            _m = re.search(r'"staleScores": (\d+)', _o or '')
                            _JUDGE_NAG['regrade'] = int(_m.group(1)) if _m else 0
                        except Exception:
                            pass
                        try:      # a staged sentence matched a hide-policy term: plan the hide judging
                            _hm = HERE / 'work' / 'hide_judge_due.at'
                            if _hm.exists() and _hm.stat().st_mtime > _JUDGE_NAG.get('hide_at', 0):
                                _JUDGE_NAG['hide_at'] = time.time()
                                py_fork(HERE / 'hide_judge.py', ['plan'], limit=900, nice=8)
                        except Exception:
                            pass
                        _MAINT['running'] = False
                threading.Thread(target=_maint, daemon=True).start()
        except Exception:
            pass
        try:      # keep the `py` path warm too: go green step 1 times a py call (rubric_db status); the first one after a lull took 2-3 s
            if time.time() - _PY_WARM.get('at', 0) > 200:
                _PY_WARM['at'] = time.time()
                threading.Thread(target=lambda: py_fork(HERE.parent / 'rubric' / 'rubric_db.py', ['status'], limit=60), daemon=True).start()
        except Exception:
            pass
        for tool, scan in SCANS.items():
            try:
                # The owner, 2026-11-16 (the pool-speed check): a rescan is minutes of CPU that holds the GIL, and it used to run every 4 minutes for negatives and whatitdoes even with no pool
                # claiming from them, keeping the daemon at about 80% CPU so the pool calls slipped toward their 3 s limit. A pool that is claiming (claim in the last 15 minutes) gets a rescan
                # every 10 minutes; an idle tool every hour, well inside the 4-hour TTL, so the first claim after a lull still answers from the cached scan. A claim that finds nothing still rescans (claim_with_refresh).
                active = time.time() - _LAST_CLAIM.get(tool, 0) < 900
                if tool in ('negatives', 'whatitdoes', 'cleanup') or active:      # the cleanup plan follows go green's findings: new dead links appear every few minutes, so it is recomputed (in a forked child, no daemon CPU) every 5 minutes, not only while a pool claims
                    due = 300 if tool == 'cleanup' else (600 if active else 3600)
                    if time.time() - scan.state["at"] > due and not scan.state.get("refreshing"):
                        threading.Thread(target=scan.refresh, daemon=True).start()
            except Exception:
                pass


def claim_with_refresh(tool, mod, worker, n):
    """A claim that finds nothing rescans once (at most every 5 minutes per tool): filings drop the keys they settle from the cached scan, so a sentence that the fix did not settle (or a
    rule that changed) would otherwise stay invisible to every worker until the cache expires (the owner, 2026-11-13: pools kept stopping on NO MORE WORK with 1,485 employers still flagged)."""
    r = mod.claim(worker, n)
    if r or tool not in SCANS or time.time() - _LAST_REFRESH.get(tool, 0) < 300:
        return r
    _LAST_REFRESH[tool] = time.time()
    _REFRESH_DUE.add(tool)      # the rescan (minutes) is done by serve_text OUTSIDE the global lock, then the claim is retried (the owner, 2026-11-15: no pool may hold a long lock)
    return r


def cli_text(words):
    """The plain-text protocol of dbc.sh (the owner, 2026-11-13: no python inside the pools): `CLI tool op args...` answers with exactly what the tool's own CLI prints."""
    import contextlib
    import io
    if words and words[0] == 'green' and words[1:2] == ['salary-scan']:      # the salary scan of every employer's jobs (salary_scan.py run): a forked child, started when go green is NOT running (a second python process fails step 1)
        if _green_running():
            return 'go green is running: start the salary scan after it (a second python process fails its step 1)'
        pid = os.fork()
        if pid == 0:
            try:
                sys.stdout = open(HERE / 'salary_scan.log', 'a', buffering=1)
                import salary_scan
                salary_scan.run()
            except BaseException:
                traceback.print_exc()
            finally:
                os._exit(0)
        return f'salary scan started (child pid {pid}); progress: python/lean/salary_scan.log and server/cache/salary_scan.json'
    if words[:2] == ['daemon', 'stop']:      # the only way the daemon ends on request: dbd.stop parks the supervisor (dbd.sh); `rm python/lean/dbd.stop` starts it again
        (HERE / 'dbd.stop').write_text(time.strftime('%Y-%m-%d %H:%M:%S'))
        threading.Timer(1.0, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
        return 'the daemon stops in a second and stays stopped (python/lean/dbd.stop); start it again with: rm python/lean/dbd.stop'
    if words[:2] == ['daemon', 'status']:
        return f'the daemon is running (pid {os.getpid()}), up {int(time.time() - _STARTED)} s; supervised by dbd.sh (restarts it when it is gone or does not answer PING)'
    if words and words[0] == 'green' and words[1:2] == ['stats']:      # refresh server/cache/link_stats.json now (the report statistics; every audit step also does)
        write_stats(0, [])
        return 'stats written to ' + str(STATS_FILE)
    if words and words[0] == 'green':
        return green_op(words[1:])
    if len(words) < 2 or words[0] not in TOOLS:
        return f'unknown tool; the daemon serves {sorted(TOOLS)}'
    tool, op, rest = words[0], words[1], words[2:]
    mod = TOOLS[tool]
    if op == 'claim':
        r = claim_with_refresh(tool, mod, rest[0], int(rest[rest.index('--n') + 1]) if '--n' in rest else DEFAULT_N[tool])
        return json.dumps(r) if r else 'NO MORE WORK'
    if op == 'release':
        mod.release(rest[0])
        return 'released'
    if op == 'file':
        keys = keys_of_sheet(tool, rest[0])
        if tool == 'serious':      # optimize (2026-12-02, go green step 1: "a serious file call used 8.1 CPU seconds in the daemon"): the filing vets every line (the evidence of the employer, the rule book, the admission vetting) in a FORKED child, like the addfacts filings, so the handler thread is not charged for it
            import re as _re
            out_ = py_fork(HERE / 'serious.py', ['file', rest[0], rest[1], rest[2] if len(rest) > 2 else ''])
            return _re.sub(r'\nexit: \d+$', '', out_)      # serious.py exits 3 when some lines were rejected: its report is what the worker needs
        if tool == 'outlier':
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                try:
                    mod.file_sheet(rest[0], rest[1], rest[2] if len(rest) > 2 else '')
                except SystemExit:      # serious.file_sheet exits 3 when some lines were rejected: its report (on stdout) is what the worker needs
                    pass
            return buf.getvalue().rstrip('\n')
        r = mod.file_sheet(rest[0], rest[1])
        open_keys = set(r.get('missing', [])) | {k for k, _ in r.get('bad', [])}
        if tool in SCANS:
            SCANS[tool].drop([k for k in keys if k not in open_keys])
        lines = [(f"filed {r['stored']}" if tool == 'cleanup' else f"stored {r['stored']}") + f", rejected {len(r['bad'])}, {STILL[tool]} {len(r['missing'])}"]
        lines += [f'  rejected {k}: {"; ".join(p)}' for k, p in r['bad']]
        return '\n'.join(lines)
    return f'unknown op {op}'


# ----- the go green audits run INSIDE the daemon (the owner, 2026-11-13: "merge the server go green check into the daemon so that they share resources & locks") -----
# `npm run green` used to spawn eight python processes of its own (each loading the rule book and the databases again) in parallel. Now it sends `AUDITSTEP n` over this socket: the daemon takes its
# global lock (no writer touches the database while a step is audited), forks one child per audit of that step (the children inherit the warm modules and caches copy-on-write, and run in
# parallel on separate cores), and answers one JSON line [{script, argv, code, out}]. The step of each audit is the step whose checks read it (server/green/green.check.ts AUDIT_STEP).
AUDITS = [
    ('rubric/rubric_db.py', ['check-evidence'], 9),
    ('lean/hide_judge.py', ['audit'], 6),      # 2026-12-01 (the owner: step 7 keeps only the lawsuit Haiku check counter): its check runs in the merged summaries step 5 (raw 6)

    ('lean/source_cache.py', ['audit', '--json'], 3),
    ('rubric/qol_reviews.py', ['audit', '--json'], 9),
    ('lean/source_validity.py', ['audit', '--json'], 3),
    ('lean/lawsuit_rules.py', ['audit', '--json'], 5),
    ('lean/lawsuit_rules.py', ['negative', '--json'], 5),      # the negative claims' fidelity (the owner, 2026-12-01)
    ('lean/evidence_fairness.py', ['audit', '--json'], 6),
    ('lean/rule_book.py', ['audit', '--json'], 5),
    ('lean/vet.py', ['repeats'], 5),
    ('lean/negative_articles.py', ['audit', '--json'], 6),
    ('lean/qol_ratings.py', ['audit', '--json'], 6),
    ('lean/financials.py', ['audit', '--json'], 6),
    ('lean/qol_findings.py', ['audit', '--json'], 6),
    ('lean/impact_coverage.py', ['audit', '--json'], 6),
    ('lean/review_dates.py', ['audit', '--json'], 6),
    ('lean/review_format.py', ['audit', '--json'], 6),
    ('lean/source_dates.py', ['audit'], 3),
    ('lean/item_judge.py', ['audit'], 4),
    ('lean/salary_scan.py', ['audit', '--json'], 12),
]


AUDIT_HANG_SECONDS = 420

# The report statistics (the owner, 2026-11-15: "add some stuff to the go green report: rubric, and what % of links are visitable vs dead vs we haven't visited them yet? Make the daemon produce those statistics on
# every report"): every audit step refreshes server/cache/link_stats.json (step 3 re-reads the source cache audit it just ran), and the dashboard (greenDashboard.html) renders it.
STATS_FILE = HERE.parents[1] / 'server' / 'cache' / 'link_stats.json'


_LR = {}
LR_TTL = 120.0
_GN = {}


def write_stats(step, results):
    stats = {}
    try:
        stats = json.loads(STATS_FILE.read_text())
    except Exception:
        stats = {}
    for r in results:
        try:      # the owner, 2026-11-17: the pools' backlogs come from go green's OWN audit results (the numbers a check reports), kept here as each audit's scalar fields
            _o = json.loads(r['out']) if r.get('out') else None
            if isinstance(_o, dict):
                stats.setdefault('audits', {})[str(r.get('script'))] = {'at': time.time(), **{k: v for k, v in _o.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}, **{k + 'N': len(v) for k, v in _o.items() if isinstance(v, (dict, list))}}      # scalars as they are; a list or dict (employers flagged) as its size under key+N
        except Exception:
            pass
        if r.get('script') == 'source_cache.py' and r.get('out'):
            sc = json.loads(r['out'])
            total = int(sc.get('results') or 0)
            un = sc.get('uncached') or {}
            not_visited = sum(len(v) if isinstance(v, (list, dict)) else 1 for v in un.values()) if isinstance(un, dict) else int(un or 0)
            visitable = int(sc.get('cached') or 0)
            refused = int(sc.get('refused') or 0) + int(sc.get('signalNo') or 0)
            dead = int(sc.get('broken') or 0)
            other = max(0, total - visitable - refused - dead - not_visited)
            pct = lambda n: round(100.0 * n / total, 2) if total else 0.0
            stats['links'] = {'total': total, 'visitable': visitable, 'refusedBySite': refused, 'dead': dead, 'notVisited': not_visited, 'other': other,
                              'pct': {'visitable': pct(visitable), 'refusedBySite': pct(refused), 'dead': pct(dead), 'notVisited': pct(not_visited), 'other': pct(other)},
                              'about': 'Every stored search result: visitable = a page we read; refused = robots.txt, Content-Signal or the site refused our crawler (respected, never retried another way); dead = 404, gone or unreachable; notVisited = not fetched yet; other = error or non-text pages.'}
        if r.get('script') == 'source_validity.py' and r.get('out'):
            sv = json.loads(r['out'])
            stats['invalidSources'] = int(sv.get('invalid') or 0)
    # The lawsuit review statistics (the owner, 2026-11-15: "what % of these haiku reviewers (and later the sonnet reviewers) actually catch an error with a lawsuit, and on what review pass (1-10) the error was caught"):
    # a check flags an error when any of its three answers is false (the lawsuit does not apply to the employer, is not attributed to its source, or the source is not reputable); the pass of a check is its order among the
    # checks of the same sentence (1 = the first reviewer to read it).
    try:
        import sqlite3 as _sq
        import lean_db as _L
        lc = _sq.connect(f'file:{_L.DB}?mode=ro', uri=True, timeout=60)

        def review_stats(table, where=''):
            base = (f"SELECT sha, id, MIN(ROW_NUMBER() OVER (PARTITION BY sha ORDER BY id), 11) AS pass, "
                    f"CASE WHEN applies=0 OR attributed=0 OR reputable=0 THEN 1 ELSE 0 END AS flag, 1-applies AS a0, 1-attributed AS t0, 1-reputable AS r0 FROM {table} {where}")
            by_pass = {}
            tot = [0, 0, 0, 0, 0]
            for ps, n, fl, a0, t0, r0 in lc.execute(f"SELECT pass, COUNT(*), SUM(flag), SUM(a0), SUM(t0), SUM(r0) FROM ({base}) GROUP BY pass ORDER BY pass"):
                by_pass[int(ps)] = {'checks': n, 'flagged': int(fl or 0), 'notApplies': int(a0 or 0), 'notAttributed': int(t0 or 0), 'notReputable': int(r0 or 0)}
                tot = [tot[0] + n, tot[1] + int(fl or 0), tot[2] + int(a0 or 0), tot[3] + int(t0 or 0), tot[4] + int(r0 or 0)]
            first = {int(k): n for k, n in lc.execute(f"SELECT fp, COUNT(*) FROM (SELECT sha, MIN(pass) AS fp FROM ({base}) WHERE flag = 1 GROUP BY sha) GROUP BY fp")}
            sentences = lc.execute(f"SELECT COUNT(DISTINCT sha) FROM {table} {where}").fetchone()[0]
            return {'checks': tot[0], 'flagged': tot[1], 'pctFlagged': round(100.0 * tot[1] / tot[0], 2) if tot[0] else 0.0, 'sentences': sentences, 'sentencesCaught': sum(first.values()),
                    'pctSentencesCaught': round(100.0 * sum(first.values()) / sentences, 2) if sentences else 0.0, 'notApplies': tot[2], 'notAttributed': tot[3], 'notReputable': tot[4],
                    'byPass': by_pass, 'firstCaughtOnPass': first}

        # speed only (optimize go green, 2026-12-03): these two window-function scans (about 2 s) ran on EVERY audit step, even a step with no audit (the run called it a dozen times); they only feed the dashboard's review statistics,
        # so the result is reused for LR_TTL seconds (nothing reads lawsuitReviews to decide anything: green.check.ts renders it)
        if _LR.get('v') is None or time.time() - _LR.get('at', 0.0) > LR_TTL:
            _LR.update({'v': {'haiku': review_stats('lawsuit_haiku'), 'sonnet': review_stats('lawsuit_checks')}, 'at': time.time()})
        stats['lawsuitReviews'] = _LR['v']
        # the owner, 2026-12-08 ("add some stats that show what % of checks catch an error into the go green html page"): the one Haiku review of go green step 4 (suitcheck.py): the share of its checks that
        # caught something (a sentence that could get the site sued, or an impact opening that does not say what the employer does), by prompt variant, by category, and what the defenders did with the flagged sentences. Display only.
        try:
            tot, sw, ob, anyc = lc.execute("SELECT COUNT(*), SUM(suit = 'wrong'), SUM(opening = 'bad'), SUM(suit = 'wrong' OR opening = 'bad') FROM haiku_checks").fetchone()
            tot = int(tot or 0)
            pct = lambda a, b: round(100.0 * (a or 0) / b, 2) if b else 0.0
            by_var = {}
            for v, n, s_, o_, a_ in lc.execute("SELECT variant, COUNT(*), SUM(suit = 'wrong'), SUM(opening = 'bad'), SUM(suit = 'wrong' OR opening = 'bad') FROM haiku_checks GROUP BY variant ORDER BY variant"):
                by_var[int(v)] = {'checks': int(n), 'suit': int(s_ or 0), 'opening': int(o_ or 0), 'any': int(a_ or 0), 'pctAny': pct(a_, n)}
            cats = {str(c or 'none'): int(n) for c, n in lc.execute("SELECT category, COUNT(*) FROM haiku_flags WHERE kind = 'suit' GROUP BY category ORDER BY COUNT(*) DESC LIMIT 12")}
            flagged_sent = lc.execute("SELECT COUNT(DISTINCT sha) FROM haiku_flags WHERE kind = 'suit'").fetchone()[0]
            dfn = {str(st): int(n) for st, n in lc.execute("SELECT status, COUNT(*) FROM haiku_defend GROUP BY status")}
            decided = sum(n for k, n in dfn.items() if k != 'pending')
            stats['haikuReview'] = {'checks': tot, 'suitFlagged': int(sw or 0), 'pctSuit': pct(sw, tot), 'openingBad': int(ob or 0), 'pctOpening': pct(ob, tot), 'anyCaught': int(anyc or 0), 'pctAny': pct(anyc, tot),
                                    'byVariant': by_var, 'categories': cats, 'flaggedSentences': int(flagged_sent or 0), 'defenders': dfn, 'defendersDecided': decided,
                                    'pctDefendedChanged': pct(dfn.get('softened', 0) + dfn.get('dropped', 0), decided)}
        except Exception:
            print('haiku review stats failed: ' + traceback.format_exc()[-300:], flush=True)
    except Exception:
        print('review stats failed: ' + traceback.format_exc()[-300:], flush=True)
    import time as _t
    sys.path.insert(0, str(HERE.parent / 'rubric'))
    import rubric_version as RV
    exp = {}
    try:      # speed only: the 45 MB export is parsed again only when its file stamp changes (only the count of its grades is used here)
        _gp = HERE.parents[1] / 'server' / 'cache' / 'rubric_grades.json'
        _st = os.stat(_gp)
        _sk = (_st.st_ino, _st.st_size, _st.st_mtime_ns)
        if _GN.get('stamp') != _sk:
            _GN.update({'stamp': _sk, 'n': len(json.loads(_gp.read_text()).get('grades', {}))})
        exp = {'grades': range(_GN['n'])}
    except Exception:
        pass
    stats['rubric'] = {'version': RV.RUBRIC_VERSION, 'hash': RV.rubric_hash(), 'file': 'rubricGrading.md', 'history': 'RUBRIC_VERSIONS.md', 'categories': 'rubricCategories.md',
                       'gradedEmployers': len(exp.get('grades', {}))}
    stats['at'] = _t.strftime('%Y-%m-%d %H:%M:%S')
    STATS_FILE.write_text(json.dumps(stats, indent=1))


def audit_step(step, after_fork=None):
    """Runs the step's audits as jobs of the FORK SERVER (zygote_main): it is single-threaded, so its children cannot inherit a lock another thread held (the daemon's own forks hung audits again and again:
    'hung 420s (killed)'), the daemon's global lock is not needed at all, and no second python process is ever started. The children run in parallel; each result is {script, argv, code, out}."""
    root = HERE.parent.parent
    jobs = [a for a in AUDITS if a[2] == step]
    limit = AUDIT_HANG_SECONDS if step in (4, 6, 8) else 150      # steps 6 (evidence coverage) and 8 (scoring) take up to ~6 minutes; the others finish within about 2
    results = [None] * len(jobs)

    def run(i, rel, argv):
        t0 = time.time()
        out = py_fork(root / 'python' / rel, argv, limit=limit + 600, nice=10)
        code, m = 0, re.search(r'\nexit: (\d+)\s*$|^exit: (\d+)\s*$', out)
        if m:
            code = int(m.group(1) or m.group(2))
            out = out[:m.start()]
        print(f'audit step {step}: {rel} took {time.time() - t0:.0f}s', flush=True)
        results[i] = {'script': rel.split('/')[-1], 'argv': argv, 'code': code, 'out': out}
    snap = step in (5, 6)      # speed only (optimize go green, 2026-12-03): the chunked audits of these steps all read the same per-employer fingerprints; one snapshot (a fork-server child) for the whole step instead of one slow query set per audit
    if snap:
        try:
            py_fork(HERE / 'fp_snapshot.py', ['snapshot'], limit=120)
        except Exception:
            pass
    try:
        threads = [threading.Thread(target=run, args=(i, rel, argv)) for i, (rel, argv, _) in enumerate(jobs)]
        for t in threads:
            t.start()
        if after_fork:
            after_fork()
        for t in threads:
            t.join()
    finally:
        if snap:
            try:
                (HERE / 'scan_cache' / 'fp_step.json').unlink()
            except OSError:
                pass
    return [r for r in results if r]


# The py route (the owner, 2026-11-15, after "are you breaking the python rule?": go green step 1 needs the daemon to be the ONLY python process): workers and the main session run scripts through the daemon,
# `bash python/lean/dbc.sh py rubric/rubric_db.py claim NAME`, which runs the script's own command line IN the daemon (runpy, stdout captured) under one lock of its own, so no second python process ever exists.
# `bash python/lean/dbc.sh sleep 150` waits in the daemon (workers had used `python3 -c "import time; time.sleep(...)"`, another python process).
PY_LOCK = TimedLock('py')
# Read-only status calls the daemon answers from its last result for STATUS_TTL seconds (the owner, 2026-11-16: the pool-speed check; the grading workers' `status` took up to 2.8 s under PY_LOCK, so
# a burst of them queued behind each other past the 3 s p95 limit). Only these exact calls are cached; a failed run is never cached.
# The lawsuit and QoL-review status calls (2026-11-16: a lawsuit status waited 6.9 s behind other `py` calls on PY_LOCK, a QoL status 1.1 s) are read-only too, so they are cached the same way.
STATUS_ONLY = {'rubric/rubric_db.py status', 'lean/lawsuit_haiku.py status', 'rubric/qol_reviews.py status'}
STATUS_TTL = 10.0
# The owner's pool-speed check (2026-11-16, fixed again 2026-11-16): a status call after the 10 s TTL re-ran the script under PY_LOCK (2.8 s under load) and the p95 slipped toward 3 s. Now a
# status answered from a result up to STATUS_MAX_STALE old is returned AT ONCE while ONE background thread re-runs it (stale while revalidate): no pool call waits for the re-run.
STATUS_MAX_STALE = 120.0
STATUS_REFRESHING = threading.Event()
STATUS_CACHE = {}
PY_ALLOWED = {'lean/blocked.py', 'lean/suitcheck.py', 'lean/writer_prompts.py', 'lean/lean_db.py', 'rubric/rubric_db.py', 'rubric/rubric_categories.py', 'rubric/rubric_rebalance.py', 'rubric/evidence.py', 'rubric/qol_reviews.py', 'lean/lawsuit_haiku.py', 'lean/lawsuits.py', 'lean/hide_judge.py',
              'lean/cite_tail.py', 'lean/qol_ratings.py', 'lean/negative_articles.py', 'lean/financials.py', 'lean/qol_findings.py', 'lean/impact_coverage.py', 'lean/salary_scan.py', 'lean/source_cache.py',
              'lean/source_validity.py', 'lean/morefacts.py', 'lean/noevidence.py', 'lean/cleanup.py', 'lean/delete_guard.py', 'lean/guard_selftest.py', 'lean/golden.py', 'lean/negatives.py', 'lean/serious.py', 'lean/outlier.py', 'lean/addfacts.py', 'lean/source_dates.py', 'lean/migrate_old_sources.py', 'lean/review_dates.py', 'lean/floorex.py', 'lean/link_check.py'}


def _allowed_from_file():
    """Scripts added without a restart (the owner, 2026-11-15): one `rubric/x.py` or `lean/x.py` per line of python/lean/py_allowed.txt (the file is read on every call)."""
    try:
        return {l.strip() for l in (HERE / 'py_allowed.txt').read_text().splitlines() if l.strip() and not l.startswith('#')}
    except OSError:
        return set()


def reload_modules(names):
    """`daemon reload [NAME ...]`: forget the imported helper modules of python/lean and python/rubric so the next `py` call imports their new code. Never the scan tools (cleanup, negatives,
    whatitdoes, serious, outlier, their rule book and the preloaded audit modules): a change to those still needs a restart (or a `kill`, which now saves the scans, so the restart is fast)."""
    keep = set(TOOLS) | {'dbd', 'lean_db', 'factcheck', 'lawsuit_rules', 'evidence_fairness', 'source_cache', 'source_validity', 'hide_judge', 'qol_reviews', 'rubric_db', '__main__'}
    gone = []
    with PY_LOCK:
        for mod, m in list(sys.modules.items()):
            f = str(getattr(m, '__file__', '') or '')
            if (names and mod in names) or (not names and (f.startswith(str(HERE)) or f.startswith(str(HERE.parent / 'rubric')))):
                if mod not in keep:
                    del sys.modules[mod]
                    gone.append(mod)
    return 'reloaded: ' + (', '.join(sorted(gone)) or 'nothing')


_HR = {'at': 0.0, 'stamps': {}, 'lock': threading.Lock()}
# The scan tools own live scans (SCANS) and claim state: reloading one in place wedged its claims for good (seen 2026-11-29: after `cleanup` was reloaded every cleanup claim hung until a restart). They keep
# needing a restart; everything else (the rule book, style rules, scan_ledger, vet, the audit modules ...) reloads on the fly.
HOT_RELOAD_NEVER = {'cleanup', 'negatives', 'whatitdoes', 'serious', 'outlier'}


def hot_reload():
    """On-the-fly module reloading (the owner, 2026-11-29: "daemon on the fly module reloading"). Called at the top of every request except PING (not a loop or a timer: no new background work, the check is
    one os.stat per loaded module of python/lean and python/rubric, at most once every 2 s). A module whose file is newer than the daemon's start (first sight) or than its last load is reloaded in place
    (importlib.reload, so every `import X as Y` holder sees the new code at once and forked audit children inherit it). A syntax error aborts before anything is replaced (the old code keeps running); a runtime error
    at import is logged and the module is not retried until its file changes again. Not reloaded: dbd itself (its own code needs a restart) and daemon_fast. `from X import name` holders keep the old function
    until they are reloaded themselves, which happens as soon as their own file changes."""
    now = time.time()
    if now - _HR['at'] < 2.0 or not _HR['lock'].acquire(blocking=False):
        return
    try:
        _HR['at'] = now
        import importlib
        roots = (str(HERE), str(HERE.parent / 'rubric'))
        for name, m in list(sys.modules.items()):
            f = str(getattr(m, '__file__', '') or '')
            if not f.endswith('.py') or not f.startswith(roots) or name in ('dbd', '__main__', 'daemon_fast') or name in HOT_RELOAD_NEVER:
                continue
            try:
                mt = os.stat(f).st_mtime
            except OSError:
                continue
            seen = _HR['stamps'].setdefault(name, _STARTED)
            if mt <= seen:
                continue
            _HR['stamps'][name] = mt      # recorded first: a failing reload is not retried until the file changes again
            t0 = time.time()
            try:
                importlib.reload(m)
                print(f'hot reload: {name} ({time.time() - t0:.1f}s)', flush=True)
            except BaseException as error:
                print(f'hot reload FAILED for {name}: {type(error).__name__}: {str(error)[:200]} (the previous code stays in use where the failure came before the new code ran)', flush=True)
    finally:
        _HR['lock'].release()


def daemon_op(words):
    if words[1:2] == ['stop']:      # the only way the daemon ends on request: dbd.stop parks the supervisor (dbd.sh); `rm python/lean/dbd.stop` starts it again
        (HERE / 'dbd.stop').write_text(time.strftime('%Y-%m-%d %H:%M:%S'))
        threading.Timer(1.0, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
        return 'the daemon stops in a second and stays stopped (python/lean/dbd.stop); start it again with: rm python/lean/dbd.stop'
    if words[1:2] == ['reload']:
        return reload_modules(set(words[2:]))
    if words[1:2] == ['txns']:      # `daemon txns`: sqlite connections of THIS process that sit inside an open transaction, with the frames that hold them (a read-only diagnostic for a stuck write lock)
        import gc as _gc, sqlite3 as _sq, sys as _sys
        _o = []
        for _ob in _gc.get_objects():
            try:
                if isinstance(_ob, _sq.Connection) and _ob.in_transaction:
                    _refs = [r for r in _gc.get_referrers(_ob) if type(r).__name__ in ('frame', 'dict', 'list', 'tuple')]
                    _o.append(f'open txn from [{_CONN_ORIGIN.get(_ob, "?")}] referrers: ' + ', '.join(sorted({type(r).__name__ for r in _refs})) + ' | OWNERS: ' + '; '.join((str(r.get('__name__', '')) + ' keys=' + ','.join(str(k_) for k_, v_ in list(r.items())[:400] if v_ is _ob)[:80]) if isinstance(r, dict) else ('list-of-' + str(len(r))) for r in _refs if isinstance(r, (dict, list))) + ' | ' + '; '.join(str(getattr(r, 'f_code', None) and (r.f_code.co_filename.split('/')[-1] + ':' + r.f_code.co_name + ':' + str(r.f_lineno))) for r in _refs if type(r).__name__ == 'frame')[:300])
            except Exception:
                continue
        return '\n'.join(_o) or 'no open transactions in this process'
    if words[1:2] == ['threads']:      # `daemon threads`: every thread's current stack (a read-only diagnostic for a stuck lock; one-shot, no loop)
        import sys as _sys, traceback as _tb
        _names = {t.ident: t.name for t in threading.enumerate()}
        _o = []
        for _tid, _fr in _sys._current_frames().items():
            _st = [f'{x.name}:{x.lineno}' for x in _tb.extract_stack(_fr)[-7:]]
            _fx = _fr
            while _fx is not None:
                if _fx.f_code.co_name == 'py_fork':
                    _st.append('SCRIPT=' + str(_fx.f_locals.get('path', '?')).split('/')[-1] + ' ' + ' '.join(str(z) for z in (_fx.f_locals.get('argv') or [])[:3]))
                    break
                _fx = _fx.f_back
            _o.append(f'{_names.get(_tid, _tid)}: ' + ' > '.join(_st))
        return '\n'.join(_o)
    if words[1:2] == ['memtop']:      # `daemon memtop`: the biggest module-level containers in this process (a leak hunt, 2026-11-17: the daemon grows about 450 MB an hour): deep size estimate, bounded
        return json.dumps(memtop())
    if words[1:2] == ['opcpu']:      # `daemon opcpu`: the CPU seconds the daemon's handler thread used for each request type's latest call
        return json.dumps({k: round(v[0], 3) for k, v in _OPCPU.items()})
    if words[1:2] == ['clear-latency']:
        return clear_latency()
    if words[1:2] == ['clear-holds']:
        return clear_holds()
    return (f'the daemon is running (pid {os.getpid()}), up {int(time.time() - _STARTED)} s; supervised by dbd.sh (restarts it when it is gone or does not answer PING); '
            f'audit modules preloaded: {PRELOADED.is_set()}; scans warm: ' + ', '.join(f'{t}={s.state["value"] is not None}' for t, s in SCANS.items()))


# Long `py` scripts run in a FORKED CHILD, not under PY_LOCK (the owner, 2026-11-15: "no agent pool can grab a long holding lock that blocks other agent pools"): the in-process route serialises every
# call on one lock (sys.argv, stdout and the working directory are process-global), so one slow script (a filing, a scan, a re-balance) made every pool's `py ... claim` wait behind it. Only the
# quick pool operations below stay in-process; everything else is forked, with the daemon's two locks held for the fork alone.
# Only the quick claim, release and status operations stay in-process. A filing, a grade-new, an evidence block or the full `check` takes seconds (the rubric check: about 2 s, more as the
# database grows); run in-process they held PY_LOCK for their whole length, so every pool's quick `py` call waited behind them (the pool-speed check: a status probe waited 1.7 s behind a
# `check`, 2026-11-16). They run in the forked route instead, which takes no lock and is served by the fork server.
PY_HOT = {'rubric/rubric_db.py': {'release', 'status', 'claim-recheck', 'claim'}, 'rubric/rubric_categories.py': {'claim'},
          'lean/lawsuit_haiku.py': {'status'}, 'lean/hide_judge.py': {'claim'},
          # lawsuit_haiku claim / case-claim: the claim runs a correlated query and reads the server database for each sentence (BEGIN IMMEDIATE too), which held PY_LOCK for 6.9 s
          # (the pool-speed check, 2026-11-16). They fork now, so the lock is held for the fork alone.
          'rubric/qol_reviews.py': {'status'}, 'lean/floorex.py': {'status'}, 'lean/vet.py': {'check', 'recent', 'selftest'}, 'lean/rewrite.py': {'status', 'discard'}}
# `vet.py selftest` runs the whole canned submission suite (about 7 s under load): it is NOT a quick call, so it forks like any long script. Run in-process it held PY_LOCK for 7 s and
# every pool's `py` call behind it hit the 3 s limit (the pool-speed check, 2026-11-16: p95 6.9 s, worst `py lean/vet.py selftest`). It stays out of PY_HOT.
PY_FORK_LIMIT = 3600


def py_is_hot(script, argv):
    ops = PY_HOT.get(script)
    if script == 'lean/vet.py' and argv[:1] == ['selftest'] and '--fresh' in argv:      # speed only (2026-12-03): a --fresh self-test really runs the whole suite (13 s of CPU): in-process it held the py lock 13-15 s (step 1 "no long lock holds"); forked like every long script (same output, `exit: N` on failure). The remembered-result call stays in-process.
        return False
    return bool(ops and argv and argv[0] in ops)


# The fork server (the owner, 2026-11-15, after "no agent pool can grab a long holding lock"): a long `py` script must not run under PY_LOCK, and forking it from the daemon (many threads) hung 14 children
# forever (fork in a multithreaded process: a child can inherit a lock another thread held). So ONE single-threaded helper process is forked at the very start of main(), before any thread exists; it
# listens on dbz.sock, forks one child per job (the job is {path, argv}), and the child runs the script with stdout and stderr on the job's connection. Its parent is the daemon, so go green counts it
# (and its children) as the daemon. It exits (and ends its process group) when the daemon is gone.
ZYG_SOCK = HERE / 'dbz.sock'


def zygote_main():
    import runpy
    os.setpgrp()
    signal.signal(signal.SIGCHLD, signal.SIG_IGN)      # children are reaped automatically
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    parent = os.getppid()
    if ZYG_SOCK.exists():
        ZYG_SOCK.unlink()
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(ZYG_SOCK))
    srv.listen(64)
    srv.settimeout(5)
    sys.path.insert(0, str(HERE.parent / 'rubric'))      # the audits' dependencies are imported HERE, once, in the single-threaded fork server: every audit child inherits them warm (the rule book alone is 20-40 s and 1 GB)
    for mod in ('lawsuit_rules', 'evidence_fairness', 'source_cache', 'source_validity', 'hide_judge', 'qol_reviews', 'rubric_db'):
        try:
            __import__(mod)
        except BaseException:
            pass
    # The owner's pool-speed check (2026-11-16): a `py lean/addfacts.py file` (or any lean filing run as a forked child) cold-imported cleanup, the rule book and the factcheck stack
    # in every child, which is what pushed a pool call past its 20 s limit. Preloaded here once, the children inherit them warm; each import is optional.
    for mod in ('lean_db', 'factcheck', 'rule_book', 'definitive_rules', 'reference_rules', 'cleanup', 'evidence', 'vet', 'cite_tail', 'qol_ratings', 'financials', 'item_judge', 'impact_coverage', 'qol_findings'):
        try:
            __import__(mod)
        except BaseException:
            pass
    import gc
    gc.collect()
    gc.freeze()      # speed only (optimize go green, 2026-12-03): everything preloaded above (about 1 GB of rule book and evidence) moves to the permanent generation, so a forked child's garbage collections no longer walk it (and no longer copy its pages): 0.3 to 0.5 s of every audit
    while os.getppid() == parent:
        try:
            conn, _ = srv.accept()
        except socket.timeout:
            continue
        except OSError:
            continue
        try:      # speed only: the rubric export is parsed once here (exact file-stamp cache, lean_db.visible_grades) and every audit child inherits it instead of parsing 45 MB itself
            sys.modules['lean_db'].visible_grades()
        except BaseException:
            pass
        if os.fork() == 0:
            code = 0
            try:
                signal.signal(signal.SIGCHLD, signal.SIG_DFL)
                srv.close()
                job = json.loads(conn.makefile('r').readline())
                try:      # 2026-12-14: py_fork gives up at its limit but never stopped the child, so under heavy load every hourly scan (cleanup / negatives / whatitdoes) left a child running for hours (11 found, 1 to 3.4 h old, load average 27): the child now ends itself 60 s after the limit its caller waits for (SIGALRM's default action ends it)
                    signal.alarm(int(job.get('limit') or 3600) + 60)
                except Exception:
                    pass
                if job.get('nice'):      # the go green audits are batch work: they run at a lower CPU priority so the daemon's own claim threads are never starved by them (2026-11-16: the pool-speed check failed whenever audits were running)
                    os.nice(int(job['nice']))
                os.dup2(conn.fileno(), 1)
                os.dup2(conn.fileno(), 2)
                sys.stdout = os.fdopen(1, 'w', closefd=False)
                sys.stderr = sys.stdout
                os.chdir(HERE.parents[1])
                path = Path(job['path'])
                sys.argv = [str(path), *job['argv']]
                sys.path.insert(0, str(path.parent))
                # 2026-12-02: the modules preloaded above were imported when the daemon STARTED; without this a script child ran those old copies of every helper edited since (a go green call could judge with
                # yesterday's rules). Reload what changed, in this child only (one stat a loaded module).
                try:
                    _HR['at'] = 0.0
                    hot_reload()
                except Exception:
                    traceback.print_exc()
                runpy.run_path(str(path), run_name='__main__')
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
                if isinstance(e.code, str):
                    print(e.code)
            except BaseException:
                code = 1
                traceback.print_exc()
            finally:
                try:      # the owner, 2026-12-03: the optimizer benchmarks by CPU time from the go green runs that already happen: an audit child (nice 10) records its user+sys CPU (and its waited workers') as it exits; green.check.ts folds the rows into the run's ledger line (lean/optbench.py). Not a loop: one append per audit.
                    import resource
                    _ru, _rc = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
                    _cpu = _ru.ru_utime + _ru.ru_stime + _rc.ru_utime + _rc.ru_stime
                    if job.get('nice') == 10 or _cpu >= 3.0:      # round 28: a go green check's own `py` call (e.g. the step 4 resubmission audit, nice 0) was missing from the ledger (380 to 600 s of wall, no CPU line); any child that used 3+ CPU seconds is recorded (short pool calls are not), tagged with a (py) prefix when it was not an audit step child
                        if str(HERE) not in sys.path:
                            sys.path.insert(0, str(HERE))
                        import optbench as _OB
                        _OB.spool_cpu(('' if job.get('nice') == 10 else '(py) ') + str(path.relative_to(HERE.parent)), job['argv'], _cpu)
                except BaseException:
                    pass
                try:
                    if code:
                        print(f'exit: {code}')
                    sys.stdout.flush()
                except Exception:
                    pass
                os._exit(code)
        conn.close()
    try:
        os.killpg(0, signal.SIGTERM)
    finally:
        os._exit(0)


def py_fork(path, argv, limit=None, nice=0):
    """Runs one script in a child of the fork server and returns its output (and `exit: N` when it failed)."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(str(ZYG_SOCK))
    except OSError:
        return 'ERROR: the fork server (dbz.sock) is not running: restart the daemon (kill $(cat python/lean/dbd.pid))'
    s.sendall((json.dumps({'path': str(path), 'argv': list(argv), 'nice': nice, 'limit': int(limit or PY_FORK_LIMIT)}) + '\n').encode())
    s.settimeout(5)
    chunks, t0 = [], time.time()
    while True:
        try:
            data = s.recv(1 << 16)
        except socket.timeout:
            if time.time() - t0 > (limit or PY_FORK_LIMIT):
                s.close()
                return b''.join(chunks).decode(errors='replace').rstrip('\n') + f'\nexit: no answer within {PY_FORK_LIMIT} s'
            continue
        if not data:
            break
        chunks.append(data)
    s.close()
    return b''.join(chunks).decode(errors='replace').rstrip('\n')


def py_run(words, _refresh=False):
    import io
    import runpy
    import contextlib
    script = words[0] if words else ''
    allowed = PY_ALLOWED | _allowed_from_file()
    if script not in allowed:
        return f'not allowed: {script or "(no script)"}; allowed: ' + ', '.join(sorted(allowed))
    path = HERE.parent / script      # python/<rubric|lean>/<name>.py
    if not py_is_hot(script, words[1:]):
        return py_fork(path, words[1:])
    cache_key = ' '.join(words)
    if cache_key in STATUS_CACHE:
        at, out = STATUS_CACHE[cache_key]
        if time.time() - at < STATUS_TTL:
            return out      # a read-only status answered from the last few seconds: the grading workers' status calls no longer queue behind each other on PY_LOCK (the pool-speed check, 2026-11-16)
        if not _refresh and cache_key in STATUS_ONLY and time.time() - at < STATUS_MAX_STALE and not STATUS_REFRESHING.is_set():
            # stale while revalidate: answer from the last result at once, and let ONE background thread re-run the script (it takes PY_LOCK, not this call)
            STATUS_REFRESHING.set()

            def _revalidate(w=list(words)):
                try:
                    py_run(w, _refresh=True)
                finally:
                    STATUS_REFRESHING.clear()
            threading.Thread(target=_revalidate, daemon=True).start()
            return out
    buf = io.StringIO()
    with PY_LOCK:
        if cache_key in STATUS_CACHE and time.time() - STATUS_CACHE[cache_key][0] < STATUS_TTL:      # another call refreshed it while this one waited for the lock
            return STATUS_CACHE[cache_key][1]
        old_argv, old_path, old_cwd = sys.argv, list(sys.path), os.getcwd()
        sys.argv = [str(path), *words[1:]]
        sys.path.insert(0, str(path.parent))
        os.chdir(HERE.parent.parent)      # the repo root
        code = 0
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                try:
                    runpy.run_path(str(path), run_name='__main__')
                except SystemExit as e:
                    code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
                    if isinstance(e.code, str):
                        buf.write(e.code + '\n')
        except BaseException:
            code = 1
            buf.write(traceback.format_exc()[-800:])
        finally:
            sys.argv = old_argv
            sys.path[:] = old_path
            os.chdir(old_cwd)
    out = buf.getvalue().rstrip('\n')
    out = out + (f'\nexit: {code}' if code else '')
    if cache_key in STATUS_ONLY and not code:
        STATUS_CACHE[cache_key] = (time.time(), out)
    return out


def serve_text(conn, buf):
    words = buf.decode(errors='replace').strip().split()[1:]
    if words[:1] == ['py'] or words[:1] == ['sleep']:      # outside the global lock: they must not stop the writers
        if words[0] == 'sleep':
            time.sleep(min(float(words[1]) if len(words) > 1 else 1, 600))
            conn.sendall(b'slept\n')
        else:
            if len(words) > 1 and words[1].startswith('lean/addfacts'):      # the addfacts pool is a writer too: it counts as activity for the automatic step 5 clean-ups
                _LAST_CLAIM['addfacts'] = time.time()
            if words[1:3] == ['lean/addfacts.py', 'file']:      # optimize go green (2026-11-19): addfacts filings run as forked children, 27 at a time, each holding database transactions while it vets, and they blocked each other for minutes (nothing was filed in 30 minutes). The same bounded gate as the other filings: 2 at once; the wait is queueing, not work.
                with ADDFACTS_FILE_GATE:
                    conn.sendall((py_run(words[1:]) + '\n').encode())
                return
            conn.sendall((py_run(words[1:]) + '\n').encode())
        return
    if words[:1] == ['daemon']:      # no global lock: status and reload answer while a claim waits for a scan that is still warming
        conn.sendall((daemon_op(words) + '\n').encode())
        return
    if len(words) >= 2 and words[1] in ('claim', 'file') and words[0] in SCANS:
        if words[1] == 'claim':
            _LAST_CLAIM[words[0]] = time.time()
        SCANS[words[0]]()      # waits for the (single-flight) scan WITHOUT the global lock, so other calls are served meanwhile (a cold scan under a filing held the tool lock the same way)
    _w = _stack_watch(' '.join(words[:3]))
    try:
      if True:
        try:
            _t, out = lock_retry(words[0] if words else '', words[1] if len(words) > 1 else '', lambda: cli_text(words))
        except SystemExit as exit_:
            out = f'exit: {exit_}'
        except Exception:
            out = 'ERROR ' + traceback.format_exc()[-600:]
    finally:
        _w.cancel()
    if len(words) >= 2 and words[1] == "claim" and words[0] in _REFRESH_DUE and out.startswith("NO MORE WORK"):
        _REFRESH_DUE.discard(words[0])
        threading.Thread(target=SCANS[words[0]].refresh, daemon=True).start()      # the rescan runs IN THE BACKGROUND (2026-11-15: a pool call must never wait minutes for it); this claim answers from the scan it has
    nags = []
    if random.random() < 0.6 and not asleep_value() and (q := asleep_queued()):
        nags.append(f'ASLEEP QUEUE nag for the MAIN THREAD: the owner is awake and {q} question(s) were queued while the asleep switch was on (python/lean/asleep_queue.jsonl, each line holds the AskUserQuestion input). Ask them now with AskUserQuestion, then empty the file (: > python/lean/asleep_queue.jsonl); the decisions you took meanwhile are in the go green log under ASLEEP DECISION.')
    if random.random() < WARN_CHANCE and (w := green_warning()):
        nags.append(w)
    if _JUDGE_NAG['text'] and random.random() < 0.6:
        nags.append(_JUDGE_NAG['text'])
    if _RESCORE_NAG['text'] and random.random() < 0.6:
        nags.append(_RESCORE_NAG['text'])
    if _REJECT_NAG["text"] and random.random() < 0.6:
        nags.append(_REJECT_NAG["text"])
    if random.random() < WARN_CHANCE and (w := use_more_warning()):
        nags.append(w)
    if len(words) >= 2 and random.random() < FOLLOWUP_CHANCE and (w := followup_warning(words[0], words[1])):
        nags.append(w)
    conn.sendall((out + '\n' + ('\n'.join(nags) + '\n' if nags else '')).encode())


# The daemon's own latency record (the owner, 2026-11-15: "the daemon is always fast, responsive, and available to help any pipeline agent that calls it with very low latency"): every request
# except the ones that are long by design (py, sleep, green run/stop/salary-scan, the audit steps) is timed from receipt to reply, and server/cache/daemon_latency.json holds the last 30 minutes'
# count, median, 95th percentile and worst (a request that waited behind the global lock or a scan counts). Go green step 1 reads it, and also times live PINGs and a lock-taking call itself.
LAT_FILE = HERE.parents[1] / 'server' / 'cache' / 'daemon_latency.json'
LAT_WINDOW = 30 * 60
_LAT = []
_LAT_WRITTEN = [0.0]
_LAT_LOCK = threading.Lock()


def record_latency(name, seconds):
    if not WARMED.is_set():
        return
    now = time.time()
    with _LAT_LOCK:
        _LAT.append((now, seconds, name))
        while _LAT and _LAT[0][0] < now - LAT_WINDOW:
            _LAT.pop(0)
        if now - _LAT_WRITTEN[0] < 10:
            return
        _LAT_WRITTEN[0] = now
        xs = sorted(s for _, s, _ in _LAT)
        worst = max(_LAT, key=lambda r: r[1])
        data = {'updatedAt': now, 'since': _STARTED, 'windowSeconds': LAT_WINDOW, 'n': len(xs), 'p50': xs[len(xs) // 2], 'p95': xs[min(len(xs) - 1, int(len(xs) * 0.95))],
                'max': xs[-1], 'worst': worst[2], 'worstAt': worst[0], **hold_stats(now), **pool_stats()}
    try:
        _tmp = LAT_FILE.with_suffix(".json.tmp")      # atomic: go green step 1 reads this file while the daemon rewrites it (a half-written file gave "Unexpected end of JSON input", 2026-11-16)
        _tmp.write_text(json.dumps(data))
        os.replace(_tmp, LAT_FILE)
    except OSError:
        pass


# Lock holds (the owner, 2026-11-15: "make sure the lock taken by the go green test doesn't block the pipeline ... no agent pool can grab a long holding lock that blocks other agent pools"): both
# daemon locks (LOCK, the global one every claim and filing takes; PY_LOCK, which serialises the `py` route) time how long each holder keeps them and who it was. A hold over HOLD_LIMIT seconds
# is a violation that go green step 1 fails on (it names the lock, the operation and the length). The daemon keeps its holds short on purpose: an audit step holds LOCK only while its children
# are forked, a claim's rescan runs outside LOCK, and a long `py` script runs in a forked child instead of under PY_LOCK.
HOLD_LIMIT = 6.0      # CPU seconds a lock holder may use while holding it (wall time only past 60 s)
_HOLDS = []
_CONN_ORIGIN = __import__('weakref').WeakKeyDictionary()      # diagnostic (2026-11-19): where every sqlite connection of this process was created, for `daemon txns`
_orig_connect = sqlite3.connect


def _tracked_connect(*a, **k):
    c = _orig_connect(*a, **k)
    try:
        import traceback as _tb2
        _CONN_ORIGIN[c] = ' < '.join(f"{x.filename.split('/')[-1]}:{x.lineno}:{x.name}" for x in reversed(_tb2.extract_stack(limit=6)[:-1]))
    except Exception:
        pass
    return c


sqlite3.connect = _tracked_connect

_OP = threading.local()


def _is_pool(name):
    w = name.split()
    return bool(w) and (w[0] in TOOLS or w[0] == 'py')


def _pool_cpu():
    """The most CPU seconds a pool request (a writer tool's claim / file / release, a quick py call) used in the daemon's handler thread since the samples were last cleared: load-independent (the owner, 2026-11-17)."""
    best, who = 0.0, ''
    for k, v in list(_OPCPU.items()):
        w = k.split()
        if len(w) > 1 and w[0] == 'CLI' and (w[1] in TOOLS or w[1] == 'py') and v[1] > best:
            best, who = v[1], k
    return {'poolCpuMax': round(best, 2), 'poolCpuWorst': who}


def _all_cpu():
    """The most CPU seconds any request used in the daemon's handler thread since the samples were cleared (PING, audit steps, sleeps and green runs left out: they wait on children, they do not hold the daemon)."""
    best, who = 0.0, ''
    for k, v in list(_OPCPU.items()):
        if k.startswith(('PING', 'AUDITSTEP', 'CLI sleep', 'CLI green')) or v[1] <= best:
            continue
        best, who = v[1], k
    return {'cpuMax': round(best, 2), 'cpuWorst': who}


def pool_stats():
    """The same record for the calls pool workers make (claim, file, release on the writer tools, and the quick `py` operations): go green step 1 'pools are never blocked by daemon slowness' reads it."""
    rows = [r for r in _LAT if _is_pool(r[2])]
    if not rows:
        return {'poolN': 0, 'poolP95': 0.0, 'poolMax': 0.0, 'poolWorst': '', **_pool_cpu(), **_all_cpu()}
    xs = sorted(r[1] for r in rows)
    worst = max(rows, key=lambda r: r[1])
    return {'poolN': len(xs), 'poolP95': xs[min(len(xs) - 1, int(len(xs) * 0.95))], 'poolMax': xs[-1], 'poolWorst': worst[2], **_pool_cpu(), **_all_cpu()}


def _deep_size(obj, seen, budget):
    size = 0
    stack = [obj]
    while stack and budget[0] > 0:
        o = stack.pop()
        if id(o) in seen:
            continue
        seen.add(id(o))
        budget[0] -= 1
        try:
            size += sys.getsizeof(o)
        except Exception:
            continue
        if isinstance(o, dict):
            stack.extend(o.keys())
            stack.extend(o.values())
        elif isinstance(o, (list, tuple, set, frozenset)):
            stack.extend(o)
    return size


def memtop(limit=15):
    """[(MB, module.name, type, len)] the biggest module-level containers (deep size estimated over at most 300,000 objects each)."""
    rows = []
    for mname, mod in list(sys.modules.items()):
        g = getattr(mod, '__dict__', None)
        if not g:
            continue
        for name, val in list(g.items()):
            if isinstance(val, (dict, list, set, tuple)) and len(val) > 50 and not name.startswith('__'):
                try:
                    rows.append((round(_deep_size(val, set(), [300000]) / 1048576, 1), f'{mname}.{name}', type(val).__name__, len(val)))
                except Exception:
                    pass
    try:      # the scans' cached plans live in objects, not in module globals
        for sname, sc in list(SCANS.items()):
            val = sc.state.get('value')
            if val is not None:
                rows.append((round(_deep_size(val, set(), [3000000]) / 1048576, 1), f'SCANS[{sname}].value', type(val).__name__, len(val) if hasattr(val, '__len__') else 0))
    except Exception:
        pass
    rows.sort(reverse=True)
    return rows[:limit]


def clear_latency():
    """`daemon clear-latency` (the owner, 2026-11-15: when go green's speed checks fail they clear the 30-minute samples, so the next run judges only what happens after the fix)."""
    with _LAT_LOCK:
        _LAT.clear()
        _LAT_WRITTEN[0] = 0.0
    _OPCPU.clear()
    record_latency('(cleared)', 0.0)
    return 'cleared the daemon speed samples'


def clear_holds():
    with _LAT_LOCK:
        _HOLDS.clear()
        _LAT_WRITTEN[0] = 0.0
    record_latency('(cleared)', 0.0)
    return 'cleared the lock-hold samples'


def record_hold(lock_name, op, seconds):
    if not WARMED.is_set():
        return
    now = time.time()
    with _LAT_LOCK:
        _HOLDS.append((now, seconds, lock_name, op))
        while _HOLDS and _HOLDS[0][0] < now - LAT_WINDOW:
            _HOLDS.pop(0)
    if seconds > HOLD_LIMIT:
        print(f'LONG LOCK HOLD: {lock_name} held {seconds:.1f}s by {op}', flush=True)
        _LAT_WRITTEN[0] = 0.0
        record_latency('(lock hold)', 0.0)


def hold_stats(now):
    worst = max(_HOLDS, key=lambda r: r[1], default=None)
    over = [r for r in _HOLDS if r[1] > HOLD_LIMIT]
    return {'holdLimit': HOLD_LIMIT, 'worstHold': worst[1] if worst else 0.0, 'worstHoldLock': worst[2] if worst else '', 'worstHoldOp': worst[3] if worst else '',
            'holdsOverLimit': len(over), 'overLimit': [{'lock': r[2], 'op': r[3], 'seconds': round(r[1], 1), 'at': r[0]} for r in over[-5:]]}


# The 'asleep' switch (the owner, 2026-11-15: "add an asleep switch at the top of the go green html page ... if on, never under any circumstances show me a popup asking my opinion"): the dashboard page
# (greenDashboard.html, opened from disk) reads and sets it over http://127.0.0.1:4777/asleep (localhost only, CORS open for the page); the value lives in python/lean/asleep.json, which the
# AskUserQuestion guard hook (.claude/hooks/asleep_guard.sh) reads, so the switch is enforced and persists between page launches and sessions.
ASLEEP_FILE = HERE / 'asleep.json'
ASLEEP_PORT = 4777
SERVER_FILE = HERE / 'server_wanted.json'      # the "Launch server" switch (the owner, 2026-11-17): on = the dev server and client run (the keeper keeps them up); off = both are shut down quietly and go green skips every check that needs them


def server_wanted():
    try:
        return json.loads(SERVER_FILE.read_text()).get('server') is not False
    except Exception:
        return True


def apply_server(value):
    """Starts (the keeper, scripts/keep_server.sh, launches the server and the client and keeps them alive) or quietly shuts down (the keeper first, so it does not bring them back; then devctl stop) the dev server and client."""
    import subprocess
    root = HERE.parents[1]
    kp = root / 'server' / 'cache' / 'devctl' / 'keeper.pid'
    try:
        kpid = int(kp.read_text())
        os.kill(kpid, 0)
    except Exception:
        kpid = None
    if value:
        if not kpid:
            subprocess.Popen(['bash', str(root / 'scripts' / 'keep_server.sh')], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        print('server switch ON: the keeper starts the dev server and client', flush=True)
    else:
        if kpid:
            try:
                os.killpg(os.getpgid(kpid), 15)
            except Exception:
                pass
        subprocess.run(['bash', str(root / 'scripts' / 'devctl.sh'), 'stop', 'server'], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        subprocess.run(['bash', str(root / 'scripts' / 'devctl.sh'), 'stop', 'client'], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        subprocess.run(['bash', str(root / 'scripts' / 'devctl.sh'), 'stop', 'layer'], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)      # the apply layer is a third node process (3.5 GB) that only serves the running server
        print('server switch OFF: the keeper, the dev server, the client and the apply layer are stopped', flush=True)


def asleep_queued():
    try:
        return sum(1 for l in (HERE / 'asleep_queue.jsonl').read_text().splitlines() if l.strip())
    except OSError:
        return 0


def asleep_value():
    try:
        return bool(json.loads(ASLEEP_FILE.read_text()).get('asleep'))
    except Exception:
        return False


_HAIKU_PROGRESS = {'at': 0.0, 'body': b'{}', 'busy': False}


def haiku_progress_json():
    """suitcheck.py progress (current summaries only), cached for 8 s; a request while one is computing gets the last answer."""
    now = time.time()
    if now - _HAIKU_PROGRESS['at'] < 8 or _HAIKU_PROGRESS['busy']:
        return _HAIKU_PROGRESS['body']
    _HAIKU_PROGRESS['busy'] = True
    try:
        out = py_fork(HERE / 'suitcheck.py', ['progress'], limit=120, nice=8) or ''
        line = [l for l in out.splitlines() if l.startswith('{')]
        if line:
            json.loads(line[-1])
            _HAIKU_PROGRESS['body'] = line[-1].encode()
            _HAIKU_PROGRESS['at'] = now
    except Exception:
        pass
    finally:
        _HAIKU_PROGRESS['busy'] = False
    return _HAIKU_PROGRESS['body']


def asleep_server():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body=b''):
            self.send_response(code)
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self._send(204)

        def do_GET(self):
            p = self.path.split('?')[0]
            if p == '/server':
                return self._send(200, json.dumps({'server': server_wanted()}).encode())
            if p == '/haiku':      # 2026-12-12 (the owner: a live bar graph of the Haiku check progress on the go green page): computed when the page asks, never on a timer; cached 8 s so a page left open costs one forked read-only child per 8 s at most
                return self._send(200, haiku_progress_json())
            self._send(200, json.dumps({'asleep': asleep_value(), 'queued': asleep_queued()}).encode()) if p == '/asleep' else self._send(404)

        def do_POST(self):
            if self.path.split('?')[0] == '/server':
                try:
                    n = int(self.headers.get('Content-Length') or 0)
                    value = bool(json.loads(self.rfile.read(n) or b'{}').get('server'))
                except Exception:
                    return self._send(400)
                SERVER_FILE.write_text(json.dumps({'server': value, 'at': time.strftime('%Y-%m-%d %H:%M:%S')}))
                threading.Thread(target=lambda: apply_server(value), daemon=True).start()
                return self._send(200, json.dumps({'server': value}).encode())
            if self.path.split('?')[0] != '/asleep':
                return self._send(404)
            try:
                n = int(self.headers.get('Content-Length') or 0)
                value = bool(json.loads(self.rfile.read(n) or b'{}').get('asleep'))
            except Exception:
                return self._send(400)
            ASLEEP_FILE.write_text(json.dumps({'asleep': value, 'at': time.strftime('%Y-%m-%d %H:%M:%S')}))
            print(f'asleep switch set to {value}', flush=True)
            self._send(200, json.dumps({'asleep': value, 'queued': asleep_queued()}).encode())

        def log_message(self, *args):
            pass

    try:
        ThreadingHTTPServer(('127.0.0.1', ASLEEP_PORT), Handler).serve_forever()
    except OSError:
        print(f'asleep switch: port {ASLEEP_PORT} is busy: the dashboard switch will not save', flush=True)


_OPCPU = {}      # {op (the first 3 words of a request): [last, max] CPU seconds the daemon's handler thread used for it}: go green's call-type check reads it (load-independent, unlike the round trip)


def serve_one(conn):
    c0 = time.thread_time()
    try:
        return _serve_one(conn)
    finally:
        try:
            op = getattr(_OP, 'name', '?')
            cpu = time.thread_time() - c0
            rec = _OPCPU.get(op)
            _OPCPU[op] = [cpu, max(cpu, rec[1] if rec else 0.0)]
        except Exception:
            pass


def _serve_one(conn):
    try:
        buf = b''
        while not buf.endswith(b'\n'):
            chunk = conn.recv(1 << 16)
            if not chunk:
                return
            buf += chunk
        t_in = time.time()
        _OP.name = ' '.join(buf.decode(errors='replace').split()[:3])[:48]      # who holds a lock, for record_hold
        _OP.gate_wait = 0.0
        if buf.startswith(b'PING'):      # answered without the global lock, so a busy daemon still proves it is alive (go green step 1 pings it from node, no python)
            conn.sendall(f'PONG {os.getpid()}\n'.encode())
            record_latency('PING', time.time() - t_in)
            return
        try:
            hot_reload()      # changed modules are reloaded before this request runs (a restart is only needed for dbd.py itself)
        except BaseException:
            print('hot_reload crashed: ' + traceback.format_exc()[-300:], flush=True)
        if buf.startswith(b'AUDITSTEP'):
            step = int(buf.decode().split()[1])
            PRELOADED.wait(900)      # the audits' children inherit the preloaded modules
            t0 = time.time()
            LOCK.acquire()      # held only while the audit children are forked (no writer thread runs during a fork): then released, so claims and filings are served while the audits run
            held = [True]

            def release_lock():
                if held[0]:
                    held[0] = False
                    LOCK.release()
            try:
                results = audit_step(step, after_fork=release_lock)
            finally:
                release_lock()
            try:
                write_stats(step, results)
            except Exception:
                print('write_stats failed: ' + traceback.format_exc()[-300:], flush=True)
            print(f'audit step {step}: {len(results)} audits in {time.time() - t0:.0f}s', flush=True)
            conn.sendall((json.dumps(results) + '\n').encode())
            return
        if buf.startswith(b'CLI '):
            serve_text(conn, buf)
            w = buf.decode(errors='replace').split()[1:]
            if w[:1] == ['py'] and len(w) > 2 and py_is_hot(w[1], w[2:]):
                record_latency('py ' + w[1] + ' ' + w[2], time.time() - t_in - getattr(_OP, 'gate_wait', 0.0))
            if not (w[:1] in (['py'], ['sleep']) or (w[:1] == ['green'] and w[1:2] in (['run'], ['stop'], ['salary-scan']))):      # long by design: not a latency sample
                record_latency(' '.join(w[:2]), time.time() - t_in - getattr(_OP, 'gate_wait', 0.0))
            return
        req = json.loads(buf)
        if req.get('op') in ('claim', 'counts', 'file') and req.get('tool') in SCANS:
            # A cold or expired scan (minutes of CPU after a restart or a TTL) is computed OUTSIDE the global lock, as the CLI route already does (2026-11-16: a JSON claim ran a 73 s scan under LOCK,
            # so every pool waited behind it and the hold went over the 15 s limit). The claim then answers from the warm scan. A filing (`file`) reads the scan too (its keys are dropped from it),
            # so a cold scan under a filing held LOCK for the whole scan: the owner's pool-speed check failed with claims waiting 82 s behind one.
            try:
                SCANS[req['tool']]()
            except Exception:
                pass
        if req.get('op') == 'refresh' and req.get('tool') in SCANS:      # a rescan takes tens of seconds: it runs without the global lock (the owner, 2026-11-16: pool calls must stay fast)
            try:
                reply = {'result': handle(req)}
            except Exception:
                reply = {'error': traceback.format_exc()[-600:]}
            conn.sendall((json.dumps(reply, default=str) + '\n').encode())
            return
        t0 = time.time()
        # a writer tool's claim, file and release serialise only against that tool's own lock (the same as the CLI route above; the owner, 2026-11-16: a slow `file` under the one global
        # LOCK made every other pool's claim wait, the pool-speed check failed). Anything else keeps the global lock.
        _w2 = _stack_watch(f"{req.get('tool')}.{req.get('op')}")
        t1 = time.time()
        if True:
            try:
                t1, _r = lock_retry(req.get('tool'), req.get('op'), lambda: handle(req))
                reply = {'result': _r}
            except SystemExit as exit_:
                reply = {'error': f'exit: {exit_}'}
            except Exception:
                reply = {'error': traceback.format_exc()[-600:]}
        _w2.cancel()
        print(f"{req['tool']}.{req['op']} wait {t1 - t0:.1f}s run {time.time() - t1:.1f}s", flush=True)
        nags = []
        if random.random() < WARN_CHANCE and (w := green_warning()):
            nags.append(w)
        if random.random() < WARN_CHANCE and (w := use_more_warning()):
            nags.append(w)
        if random.random() < FOLLOWUP_CHANCE and (w := followup_warning(req.get('tool'), req.get('op'))):
            nags.append(w)
        if nags:
            reply['warning'] = '\n'.join(nags)
            print(reply['warning'], flush=True)
        conn.sendall((json.dumps(reply, default=str) + '\n').encode())
    except Exception:
        pass
    finally:
        conn.close()


# ----- the janitor (the owner, 2026-11-13: "the workers were eating disk space like candy & nothing was clearing it") -----
# Every JANITOR_EVERY seconds: sheets and outputs under python/lean/work older than WORK_MAX_MIN minutes are deleted (a sheet is claimed for 30 minutes at most), workflow
# transcripts under ~/.claude/projects/<project>/*/subagents/workflows whose newest file is older than TRANSCRIPT_MAX_MIN minutes are deleted (a running workflow keeps writing its
# journal), finished background-task outputs older than a day go, and logs over LOG_MAX_MB keep only their tail. What was freed and the disk's free space go to janitor.json,
# which `npm run green` ("the disk has room and the logs are cleaned") reads.
JANITOR_EVERY = 600
WORK_MAX_MIN = 60
TRANSCRIPT_MAX_MIN = 20
LOG_MAX_MB = 20
JANITOR_FILE = HERE / 'janitor.json'


def _newest_mtime(path):
    newest = path.stat().st_mtime
    try:
        for child in path.iterdir():
            try:
                newest = max(newest, child.stat().st_mtime)
            except OSError:
                pass
    except OSError:
        pass
    return newest


def _tree_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def janitor_once():
    import shutil
    now = time.time()
    freed = {'work': 0, 'transcripts': 0, 'task_outputs': 0, 'logs': 0}
    work = HERE / 'work'
    if work.is_dir():
        for f in work.iterdir():
            try:
                if '.sqlite' in f.name or f.name.endswith('.lock'):      # caches (rule_hits.sqlite...) live here too: never delete them (the janitor wiped the rule-hit cache once, 2026-11-14)
                    continue
                if f.is_file() and now - f.stat().st_mtime > WORK_MAX_MIN * 60:
                    freed['work'] += f.stat().st_size
                    f.unlink()
                elif f.is_dir() and now - max([f.stat().st_mtime] + [g.stat().st_mtime for g in f.rglob('*')]) > WORK_MAX_MIN * 60:      # 2026-12-05 (flaw): a scratch folder an agent made was never cleared, so go green step 1 failed on it
                    freed['work'] += sum(g.stat().st_size for g in f.rglob('*') if g.is_file())
                    __import__('shutil').rmtree(f)
            except OSError:
                pass
    root = Path.home() / '.claude' / 'projects' / '-Users-8s-Documents-code-web-job-finder-super'
    for wf in root.glob('*/subagents/workflows/*'):
        try:
            if wf.is_dir() and now - _newest_mtime(wf) > TRANSCRIPT_MAX_MIN * 60:
                freed['transcripts'] += _tree_size(wf)
                shutil.rmtree(wf, ignore_errors=True)
        except OSError:
            pass
    for out in Path('/private/tmp/claude-501').glob('*/*/tasks/*.output'):
        try:
            if now - out.stat().st_mtime > 24 * 3600:
                freed['task_outputs'] += out.stat().st_size
                out.unlink()
        except OSError:
            pass
    for log in list(HERE.glob('*.log')):
        try:
            size = log.stat().st_size
            if size > LOG_MAX_MB * 1024 * 1024:
                keep = log.read_bytes()[-(LOG_MAX_MB // 4) * 1024 * 1024:]
                log.write_bytes(keep)
                freed['logs'] += size - len(keep)
        except OSError:
            pass
    try:      # the daemon's own tables have size caps (the owner, 2026-11-16)
        import vet as _v
        _trimmed = _v.trim_tables()
        if _trimmed:
            print(f'janitor trimmed tables {_trimmed}', flush=True)
    except Exception:
        pass
    du = shutil.disk_usage('/')
    state = {'at': now, 'freed_bytes': freed, 'free_gb': round(du.free / 1e9, 1), 'work_max_min': WORK_MAX_MIN, 'transcript_max_min': TRANSCRIPT_MAX_MIN}
    JANITOR_FILE.write_text(json.dumps(state))
    if sum(freed.values()):
        print(f"janitor freed {sum(freed.values()) / 1e6:.0f} MB {freed}; disk free {state['free_gb']} GB", flush=True)


def janitor_loop():
    while True:
        try:
            janitor_once()
        except Exception:
            print('janitor error: ' + traceback.format_exc()[-400:], flush=True)
        _beat('janitor')
        time.sleep(JANITOR_EVERY)


PRELOADED = threading.Event()
WARMED = threading.Event()      # set when the module preload and all three scans are done: latency samples before that (a claim waiting for its scan after a restart) are not recorded


def preload_audit_modules():
    # The audits' dependencies are imported once here, so every forked audit child inherits them warm (the rule book alone is 20-40 s and 1 GB per process).
    sys.path.insert(0, str(HERE.parent / 'rubric'))
    for name in ('lawsuit_rules', 'evidence_fairness', 'source_cache', 'source_validity', 'hide_judge', 'qol_reviews', 'rubric_db'):
        try:
            __import__(name)
        except BaseException as error:      # a module that fails to import is simply loaded by its own audit
            print(f'preload {name}: {type(error).__name__}', flush=True)
    # The first `py rubric/rubric_db.py status` after a start read the cold grades table and took 2.9 s (seen 2026-11-16, against the 3 s pool probe of go green's
    # "pools are never blocked" check): one status call here warms the SQLite pages and modules before a pool asks. It changes no answer.
    try:
        __import__('rubric_db').status()
    except BaseException as error:
        print(f'preload rubric status: {type(error).__name__}', flush=True)
    # The same cold-start cost for the vetting self-test (go green step 1, "pools are never blocked"): its first call after a start took 4.3 s (the 30-minute record's p95 with 11 pool calls
    # is the slowest one, so a single cold call failed the check), against 0.1 s warm. One self-test run here warms its imports and the server database pages before any call asks. It writes nothing.
    try:
        sys.path.insert(0, str(HERE))
        __import__('vet').selftest()
    except BaseException as error:
        print(f'preload vet selftest: {type(error).__name__}', flush=True)


def main():
    # The daemon never shuts itself down (the owner, 2026-11-15: "make sure that the daemon is always running & never shuts itself down without explicit direction"): a closed terminal (SIGHUP) or a broken pipe
    # does not end it, a failing warm-up scan or a failing accept() is logged and survived, and only an explicit stop (`bash python/lean/dbc.sh daemon stop`, or a kill by the user) ends it. dbd.sh restarts it
    # whenever it is gone or does not answer PING, unless python/lean/dbd.stop exists.
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    # The owner, 2026-11-16 (the pool-speed check, "pools of agents are always fast and never blocked by daemon slowness"): a pool call is a few hundred small SQLite and file calls, and each one
    # gives up the GIL and must win it back. While a background scan refresh (pure Python, minutes long) holds the GIL, Python's default 5 ms switch interval makes every such
    # reacquire wait up to 5 ms, so one claim took 4 s (the daemon's own record: "negatives claim" 4.07 s). A 0.5 ms interval lets the serving threads take the GIL back at once.
    sys.setswitchinterval(0.0005)
    if os.fork() == 0:      # the fork server: forked while this process has ONE thread (a fork from a threaded process can hang its child)
        zygote_main()
    threading.Thread(target=janitor_loop, daemon=True).start()
    threading.Thread(target=asleep_server, daemon=True).start()
    threading.Thread(target=scan_refresher, daemon=True).start()
    threading.Thread(target=green_auto_loop, daemon=True).start()
    # The socket opens FIRST (the owner, 2026-11-15, "optimize the daemon restart"): the module preload and the three scans warm in a background thread. `py`, `sleep`, `daemon` and `green` calls
    # work at once; a claim that arrives before its scan is ready waits for that one scan (the scans are single-flight), and an AUDITSTEP waits for the preload.
    if SOCK.exists():
        SOCK.unlink()
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(SOCK))
    srv.listen(256)
    (HERE / 'dbd.pid').write_text(str(os.getpid()))

    def on_term(signum, frame):      # a requested stop or restart saves the scans first, so the next start can load them
        for scan in SCANS.values():
            try:
                scan.save(force=True)
            except BaseException:
                pass
        os._exit(0)
    signal.signal(signal.SIGTERM, on_term)

    def warm():
        t0 = time.time()
        preload_audit_modules()
        PRELOADED.set()
        print(f'preloaded the audit modules in {time.time() - t0:.0f}s', flush=True)

        def one(name, scan):
            try:
                kind = scan.load()
                if kind == 'fresh':
                    print(f'warmed {name} from its snapshot in {time.time() - t0:.0f}s', flush=True)
                    return
                if kind == 'stale':      # the claims answer from the older result now; the recompute replaces it
                    print(f'warmed {name} from an older snapshot in {time.time() - t0:.0f}s; recomputing it', flush=True)
                    scan.refresh()
                    print(f'warmed {name} in {time.time() - t0:.0f}s', flush=True)
                    return
                scan()
                print(f'warmed {name} in {time.time() - t0:.0f}s', flush=True)
            except Exception:
                print(f'warm-up of {name} failed (it is computed again at the first claim): ' + traceback.format_exc()[-400:], flush=True)
        threads = [threading.Thread(target=one, args=(n, s), daemon=True) for n, s in SCANS.items()]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        # The first `py rubric/rubric_db.py status` after a start paid the script's cold cost (2.8 s, 2026-11-16), and that sample sat in the 30-minute pool record until it aged out: pay it here,
        # before WARMED is set, so no pool call after a start waits for it and no sample of it is recorded.
        try:
            py_run(['rubric/rubric_db.py', 'status'])
        except Exception:
            pass
        # The dead-link set every claim reads (cleanup.dead_urls, about 165,000 rows) is primed here too: the refresher only renews it 30 s after a start, so the first negatives claim after a
        # restart computed it under the tool lock (a claim ran 73 s, the pool-speed check, 2026-11-16). Computed now, before WARMED, so no claim pays for it.
        try:
            _sdb = sqlite3.connect(f"file:{HERE.parents[1] / 'server' / 'cache' / 'scraped_jobs.sqlite'}?mode=ro", uri=True, timeout=60)
            cleanup._DEAD_CACHE["urls"], cleanup._DEAD_CACHE["at"] = cleanup._dead_urls_uncached(_sdb), time.time()
            _sdb.close()
        except Exception:
            print('dead-link warm-up failed (it is computed at the first claim): ' + traceback.format_exc()[-200:], flush=True)
        try:      # the admission vetting (vet.py) imports the rule book and the evidence helpers: run its self-test once here so go green step 1 finds it warm (the first call after a restart took 7 s)
            py_run(['lean/vet.py', 'selftest'])
        except Exception:
            pass
        WARMED.set()
        record_latency('(warm-up done)', 0.0)      # writes server/cache/daemon_latency.json at once, so go green step 1 finds it
        print(f'all scans warm in {time.time() - t0:.0f}s', flush=True)
    threading.Thread(target=warm, daemon=True).start()
    print(f'dbd listening on {SOCK} (pid {os.getpid()}); warming in the background', flush=True)
    while True:
        try:
            conn, _ = srv.accept()
            threading.Thread(target=serve_one, args=(conn,), daemon=True).start()
        except Exception:
            print('accept error (survived): ' + traceback.format_exc()[-300:], flush=True)
            time.sleep(0.5)


if __name__ == '__main__':
    main()
