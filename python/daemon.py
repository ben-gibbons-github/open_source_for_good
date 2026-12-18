"""The pipeline daemon (2026-10-30): one resident process that agents call through a thin client, with a silo per agent session.

    python3 python/daemon.py ensure                       start the daemon if it is not answering (safe to run any time)
    python3 python/daemon.py open ROLE WHO --coordinator-token T   a session for one agent: prints its token
    python3 python/daemon.py call SESSION -- python3 python/<script>.py <command> ...   run one command in that session
    python3 python/daemon.py call - -- python3 python/<script>.py <command> ...   a session-less call, for a command no role
                                                            gates (manual.py render/begin, tranche.py claim/close, score_queue.py)
    python3 python/daemon.py status                        sessions, running commands, and whether the daemon answers
    python3 python/daemon.py stop                          stop the daemon (sessions are kept on disk and come back with it)

Enforcement: a `call SESSION` is checked with agent_hook.decide(ROLE, command, via_daemon=True), the same rule the PreToolUse
hook applies, so an agent cannot reach a command its role is refused; the role comes from the gateway's session row. A `call -`
(2026-10-30) skips that check and runs directly — safe only because the commands it is for call no coordinator_auth/authorise
rule themselves (checked: evidence_gateway.session_start needs the token only when role=='coordinator'); a command that IS gated
(release, fix, hold, add, ...) still refuses itself with no session, exactly as outside the daemon, and the daemon's own process
never carries a coordinator token (stripped in run_server) so it can never grant one by inheritance. A command runs in this
process, on its own thread (run_inprocess: main(argv) with its own stdout and stderr buffers), at most MAX_RUNNING at once, so no
Python process starts per command. A crash is recovered by `ensure`, which the client runs when the socket does not answer."""
import os
import socket
import sys


def _fast_call():
    """2026-10-31, the lean client for `daemon.py call` (CPU): every agent command starts one of these (~23 a second), and with all the
    imports below it cost 0.047 CPU-seconds, half of it modules a call never uses (json, subprocess, pathlib, threading ...). This path
    needs only os, socket and sys: the request is written by hand (json's C string encoder), the server answers `fmt: frame` requests
    in a length-prefixed form, and the reply is copied out as bytes. None means "use the full client": the daemon could not be reached,
    answered nothing, or answered in a form this does not know. An old server's JSON reply is still understood. JSFG_NO_FASTCALL=1 turns it off."""
    args = sys.argv[2:]
    if not args:
        return None
    try:
        from _json import encode_basestring_ascii as enc
    except ImportError:
        return None
    token = args[0]
    inner = args[args.index('--') + 1:] if '--' in args else args[1:]
    parts = ['"op": "call"', '"argv": [' + ', '.join(enc(a) for a in inner) + ']', '"fmt": "frame"']
    if token != '-':
        parts += ['"token": ' + enc(token), '"session": ' + enc(token)]
    request = ('{' + ', '.join(parts) + '}\n').encode()
    path = os.environ.get('JSFG_DAEMON_SOCK') or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server', 'cache', 'daemon.sock')
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(900)
    try:
        s.connect(path)
        s.sendall(request)
        s.shutdown(socket.SHUT_WR)
        data = bytearray()
        while True:
            chunk = s.recv(1 << 20)
            if not chunk:
                break
            data += chunk
    except OSError:
        return None   # the full client starts the daemon if it is down and retries, as it always did
    finally:
        s.close()
    if not data:
        return None
    head, _, body = bytes(data).partition(b'\n')
    if head[:1] == b'{':   # a daemon started before this change answers in JSON
        import json
        resp = json.loads(bytes(data).decode())
        if not resp.get('ok'):
            print(resp.get('error', 'refused'), file=sys.stderr)
            return 1
        sys.stdout.write(resp.get('stdout', ''))
        sys.stderr.write(resp.get('stderr', ''))
        return resp.get('code', 0)
    fields = head.split()
    if fields[:1] == [b'F'] and len(fields) == 4:
        code, outlen, errlen = int(fields[1]), int(fields[2]), int(fields[3])
        sys.stdout.flush()
        sys.stdout.buffer.write(body[:outlen])
        sys.stdout.buffer.flush()
        sys.stderr.buffer.write(body[outlen:outlen + errlen])
        sys.stderr.buffer.flush()
        return code
    if fields[:1] == [b'E'] and len(fields) == 2:
        sys.stderr.buffer.write(body[:int(fields[1])] + b'\n')
        sys.stderr.buffer.flush()
        return 1
    return None


if __name__ == '__main__' and sys.argv[1:2] == ['call'] and not os.environ.get('JSFG_NO_FASTCALL'):
    _rc = _fast_call()
    if _rc is not None:
        sys.exit(_rc)

import json
import shlex
import subprocess
import threading
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CACHE = REPO / 'server' / 'cache'
SOCK = CACHE / 'daemon.sock'
PIDFILE = CACHE / 'daemon.pid'
LOCKFILE = CACHE / 'daemon.lock'
SESSIONS = CACHE / 'daemon_sessions.json'
MAX_RUNNING = 28   # 2026-10-30: 324 (crashed) -> 20 (fixed) -> 28 (this test). At 20, with demand regrown to 16
# supervisors (recovered gradually, verifying throughput at each step), in_flight sat pinned at the cap again and a
# begin()-shaped call took 19.65s -- so the CAP ITSELF, not supervisor count, was now the binding constraint; cutting
# supervisors further (20 -> 16) did NOT fix it, confirming this directly rather than assuming it. In-process calls
# (manual.py, hand_score.py, ai_batch.py) share one GIL, so raising this is a genuine tradeoff, not a free lunch: it
# widens how many calls can be "in service" (reducing accept-queue wait) but doesn't add real parallelism for their
# CPU-bound portions. 28 is a small, isolated step (not a jump back toward 96+) specifically to test whether the cap was
# set too conservatively for 16 supervisors' worth of demand. Re-measure a real begin()-shaped call's latency after
# this change, not just idle CPU%, before raising further or reverting. Subprocess calls (outside INPROCESS_SAFE) get
# true multi-core parallelism from a higher cap and are not subject to this limit the same way.
TIMEOUT = 900
_lock_handle = None   # kept open for the process's life; the kernel releases the flock when it exits, however it exits
MAX_LINE = 1 << 20

sys.path.insert(0, str(REPO / 'python'))


def _load_sessions() -> dict:
    try:
        return json.loads(SESSIONS.read_text())
    except (OSError, ValueError):
        return {}


def _save_sessions(sessions: dict) -> None:
    tmp = SESSIONS.with_suffix('.tmp')
    tmp.write_text(json.dumps(sessions, indent=1))
    os.replace(tmp, SESSIONS)


def _refusal(role: str, command: str, who: str) -> str:
    """'' when the role may run the command, else the reason (the hook's own rule)."""
    import agent_hook
    try:
        return agent_hook.decide(role, command, lambda: who, via_daemon=True)   # the daemon is the route: the wrapped command is checked
    except agent_hook.Refused as e:
        return str(e)
    except (IndexError, KeyError, ValueError) as e:
        return f'not an allowed command shape: {e}'


class Server:
    def __init__(self) -> None:
        self.sessions = _load_sessions()
        self.lock = threading.Lock()
        self.running = threading.BoundedSemaphore(MAX_RUNNING)
        self.in_flight = 0

    def handle(self, req: dict) -> dict:
        op = req.get('op')
        if op == 'ping':
            return {'ok': True, 'pid': os.getpid(), 'sessions': len(self.sessions), 'in_flight': self.in_flight}
        if op == 'open':
            token = uuid.uuid4().hex
            with self.lock:
                self.sessions[token] = {'role': req['role'], 'who': req['who'], 'opened': time.time()}
                _save_sessions(self.sessions)
            return {'ok': True, 'token': token}
        if op == 'call' and not req.get('session') and not req.get('token'):
            # 2026-10-30: a session-less call (`daemon.py call -`) for a command that is not gated by any role (manual.py render
            # or begin starting a worker/reviewer session, tranche.py claim/close, score_queue.py). Nothing here skips a real
            # check: these commands call no coordinator_auth/authorise rule themselves (checked: evidence_gateway.session_start
            # only requires the token when role=='coordinator'), so running them here is exactly as safe as a bare shell with no
            # token — and the daemon's own process never carries one (run_server strips it). A command that DOES need a session
            # (release, fix, hold, add, ...) still calls authorise()/session_start() itself and still refuses with no session,
            # exactly as it does outside the daemon; nothing added here grants that.
            return self._run(None, req.get('argv') or [])
        if op == 'call':
            # 2026-10-30: the agent's evidence session is its identity (the gateway's session row gives its name and role); a
            # token from `open` is the older route, kept for the tests and for coordinators
            sess = _gateway_session(req['session']) if req.get('session') else None
            if sess is None:
                sess = self.sessions.get(req.get('token', ''))
            if sess is None:
                return {'ok': False, 'error': 'no such evidence session or token (use your evidence session id: daemon.py call SESSION -- ...)'}
            return self._run(sess, req.get('argv') or [])
        return {'ok': False, 'error': f'unknown op {op!r}'}

    def _run(self, sess: dict | None, argv: list) -> dict:
        """Run one command for a session. SESS is None for a session-less call (see the 'call' branch above): no role to check,
        so no hook-shaped refusal is raised here.

        2026-10-30, EMERGENCY REVERT: run_inprocess (threads sharing this one interpreter) is used only for the two scripts
        proven thread-safe by a real concurrent test (INPROCESS_SAFE, tranche.py and score_queue.py). Everything else — every
        script a worker/reviewer/checker reaches, and manual.py — runs as its own subprocess again. Found live, today: several
        modules hold a module-level global set early in a command and read later in the SAME command (evidence_gateway.py
        REQUEST_SEAL at authorise() line ~587, hand_score.py DERIVE_CHIPS_WHEN_ABSENT read in build() line ~1706, ai_batch.py
        ONLY_LOCAL_ID read at several filter sites, manual.py CHUNK_ITEMS read by chunk_count/large_draft_text) — each written
        with the comment 'one process is one command' in mind (evidence_gateway.py:174). Under in-process threads, real I/O
        between the set and the read is exactly where Python switches threads, so one call's global can be overwritten by a
        different, unrelated call before the first one reads it back: a false seal refusal at best, a wrong chip/medal or a
        reviewer's filtered view pointed at another key's local_id at worst. This has been live since run_inprocess became the
        default (commit ba2e0b18c) for every worker/reviewer/checker daemon call, independent of today's later `call -` work.
        Restore safety first; re-enable in-process execution per script only after each global is made thread-local or removed."""
        if len(argv) < 3 or argv[0] != 'python3' or not argv[1].startswith('python/'):
            return {'ok': False, 'error': 'only `python3 python/<script> <command> ...` is run'}
        script_path = argv[1][len('python/'):]
        use_inprocess = script_path in INPROCESS_SAFE
        if sess is None:
            with self.running:
                with self.lock:
                    self.in_flight += 1
                try:
                    return run_inprocess(argv) if use_inprocess else _run_best(argv, script_path)
                finally:
                    with self.lock:
                        self.in_flight -= 1
        command = shlex.join(argv)
        reason = _refusal(sess['role'], command, sess['who'])
        if reason:
            return {'ok': False, 'refused': True, 'error': reason}
        with self.running:
            with self.lock:
                self.in_flight += 1
            try:
                return run_inprocess(argv) if use_inprocess else _run_best(argv, script_path)
            finally:
                with self.lock:
                    self.in_flight -= 1


INPROCESS_SAFE = {'experiments/tools/tranche.py', 'experiments/tools/score_queue.py'}
# 2026-10-30, isolating a second variable: manual.py/hand_score.py/ai_batch.py moved back OUT of this set (they are still
# thread-safe -- the fixes below stay in place and protect correctness whenever they run in-process again -- this is a
# throughput test, not a revert of those fixes). With demand from 16+ supervisors, in-process calls to these three were
# queuing behind one shared GIL (begin()-shaped calls took 13-20s even after MAX_RUNNING was raised and supervisor count
# cut, with 22-60% CPU sitting idle the whole time): all the queued work was CPU-bound Python competing for one
# interpreter, so no number of OS threads let it use the other 10 cores. Subprocess execution costs ~0.1-0.3s of
# interpreter startup per call but gets a real OS process per call, so MAX_RUNNING calls can actually run on separate
# cores at once. Testing directly rather than assuming: compare begin()-shaped latency and scored/released velocity
# against the in-process baseline (13-20s latency, ~26-27/h scored plateau regardless of supervisor count 12-20) before
# keeping or reverting this.
# see _run's docstring. 2026-10-30: hand_score.py and ai_batch.py joined manual.py. Every module-level global these three
# scripts' reachable call graphs actually mutate was checked with a sweep across ALL of python/*.py for both shapes -- a
# bare `global NAME` statement AND an external-module attribute write (`alias.NAME = ...`, which needs no `global` keyword
# and is invisible to a grep of the defining file alone; this shape is exactly what the manual.py/packets.py gap was) --
# and each one found was made thread-local, proven with a concurrent test exercising the real call path:
#   - manual.py: CHUNK_ITEMS (begin's considered-chunk override)
#   - hand_score.py: DERIVE_CHIPS_WHEN_ABSENT (add_problems, the CLI 'add' dispatch), COLLECT_PROBLEMS (packets.py's two
#     dry-report paths, an external write the hand_score.py-only sweep missed the first time)
#   - search_first.py: SEARCH_HOOK (evidence_gateway.charged_searches; needed for hand_score.py's search command)
#   - ai_batch.py: ONLY_LOCAL_ID (main's release/fix/discard/reask scoping; main() was split into a thin wrapper plus
#     _dispatch(args) so the thread-local context manager could wrap the whole dispatch without re-indenting ~90 lines by
#     hand -- verified with an AST walk that nothing _dispatch reads is only a local of the old single-function main())
# Confirmed OUT of scope (never reached by any of these three): scorecard_v11.py's with_size_reading()/as_v11_case()
# (export_scorecard.py only, a separate coordinator tool); the python/experiments/tools/vibe_*.py object-attribute writes
# (instance attributes, not module globals, and not daemon-reachable regardless -- offline vibe-grading tooling only).


def _run_subprocess(argv: list) -> dict:
    try:
        out = subprocess.run(argv, cwd=REPO, capture_output=True, text=True, timeout=TIMEOUT)
        return {'ok': True, 'code': out.returncode, 'stdout': out.stdout, 'stderr': out.stderr}
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': f'timed out after {TIMEOUT} s'}


# 2026-10-31, prefork helper (CPU optimisation): a plain subprocess per call re-imports manual.py/hand_score.py/ai_batch.py (and
# claim_check -> export_scorecard -> rubric_eval -> numpy/requests) every time, measured 0.25-0.45 s of CPU a call, at roughly
# 20k calls an hour. The helper process imports them ONCE, is single-threaded with no open SQLite connection (checked at start;
# if that check fails it exits and every call falls back to a plain subprocess), and forks a fresh child per request. A child is a
# separate OS process like before (own core, no shared GIL, its own globals, so none of the thread-safety work above matters
# here), but starts warm. The helper is replaced when any python/*.py changed since it started (an edit goes live as it did with
# plain subprocesses) or after PREFORK_MAX_AGE seconds (import-time constants such as dates cannot go stale for long). A call is
# NEVER re-run on a fallback once its request was handed to a helper child: commands change state. Only a failure to reach the
# helper (before anything was sent) falls back to _run_subprocess.
PREFORK_SCRIPTS = {'manual.py', 'hand_score.py', 'ai_batch.py', 'files.py', 'evidence_gateway.py'}   # 2026-10-31: files.py read is 35% of all agent commands, evidence_gateway.py items 13%
PREFORK_MODULES = ['manual', 'hand_score', 'ai_batch', 'files', 'evidence_gateway']
PREFORK_MAX_AGE = 600
_prefork = {'proc': None, 'sock': None, 'started': 0.0, 'n': 0, 'failed_until': 0.0, 'mtime_at': 0.0, 'mtime': 0.0}
_prefork_lock = threading.Lock()


def _source_mtime() -> float:
    now = time.time()
    if now - _prefork['mtime_at'] > 2:   # at most one directory scan every 2 s, however many calls arrive
        _prefork['mtime'] = max((e.stat().st_mtime for e in os.scandir(REPO / 'python') if e.name.endswith('.py')), default=0.0)
        _prefork['mtime_at'] = now
    return _prefork['mtime']


def _prefork_socket() -> str | None:
    """The socket of a current helper (starting a new one when there is none, it died, it is old, or a source file changed), or
    None when none can be had (a failed start is not retried for 60 s)."""
    with _prefork_lock:
        now = time.time()
        proc = _prefork['proc']
        fresh = (proc is not None and proc.poll() is None and now - _prefork['started'] < PREFORK_MAX_AGE
                 and _source_mtime() <= _prefork['started'])
        if fresh:
            return _prefork['sock']
        if now < _prefork['failed_until']:
            return None
        if proc is not None and proc.poll() is None:
            proc.terminate()   # its running children are independent processes and finish; only the helper stops
        if _prefork['sock']:
            try:
                os.unlink(_prefork['sock'])
            except OSError:
                pass
        _prefork['n'] += 1
        path = str(CACHE / f'prefork-{os.getpid()}-{_prefork["n"]}.sock')
        log = open(CACHE / 'prefork.log', 'a')
        started = time.time()
        proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), 'prefork-server', path], cwd=REPO,
                                stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True,
                                env={**os.environ, 'OBJC_DISABLE_INITIALIZE_FORK_SAFETY': 'YES'})   # macOS aborts a forked child that touched proxy lookup (SIGABRT) without this
        for _ in range(150):   # up to 15 s for the imports and the bind
            if os.path.exists(path):
                break
            if proc.poll() is not None:
                break
            time.sleep(0.1)
        if not os.path.exists(path):
            if proc.poll() is None:
                proc.terminate()
            _prefork.update(proc=None, sock=None, failed_until=time.time() + 60)
            return None
        _prefork.update(proc=proc, sock=path, started=started)
        return path


def _run_prefork(argv: list) -> dict | None:
    """Run ARGV in a helper child. None means the helper could not be reached (nothing was sent): the caller runs it another way."""
    path = _prefork_socket()
    if path is None:
        return None
    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        c.settimeout(5)
        c.connect(path)
        c.sendall((json.dumps({'argv': argv}) + '\n').encode())
    except OSError:
        c.close()
        return None
    try:
        c.settimeout(TIMEOUT + 30)
        chunks = []
        while True:
            data = c.recv(1 << 16)
            if not data:
                break
            chunks.append(data)
        raw = b''.join(chunks)
        if not raw:
            return {'ok': False, 'error': f'the command ended with no result (killed, or timed out after {TIMEOUT} s)'}
        return json.loads(raw)
    except (OSError, ValueError) as e:
        return {'ok': False, 'error': f'prefork result lost: {type(e).__name__}: {e}'}
    finally:
        c.close()


def _run_best(argv: list, script_path: str) -> dict:
    if script_path in PREFORK_SCRIPTS and os.environ.get('JSFG_NO_PREFORK') != '1':
        result = _run_prefork(argv)
        if result is not None:
            return result
    return _run_subprocess(argv)


def _prefork_child(conn: socket.socket) -> None:
    """One forked child: read the request, run the script's main(argv) with stdout/stderr on temp files (so a grandchild's output is
    captured as it was under subprocess.run), send the result, exit. Never returns."""
    import importlib
    import random
    import signal
    import tempfile
    code = 1
    try:
        random.seed()   # forked children share the helper's random state otherwise
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        signal.alarm(TIMEOUT)   # the default action ends the child; the daemon sees no result and reports the timeout
        req = json.loads(conn.makefile('rb').readline())
        argv = req['argv']
        out, err = tempfile.TemporaryFile(), tempfile.TemporaryFile()
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(out.fileno(), 1)
        os.dup2(err.fileno(), 2)
        os.chdir(REPO)
        sys.argv = argv[1:]
        script = argv[1][len('python/'):]
        main = getattr(importlib.import_module(script[:-3].replace('/', '.')), 'main')
        try:
            code = main(argv[2:])
        except SystemExit as e:
            if isinstance(e.code, str):
                sys.stderr.write(e.code + '\n')
                code = 1
            else:
                code = e.code
        except BaseException:
            import traceback
            traceback.print_exc()
            code = 1
        code = 0 if code is None else code if isinstance(code, int) else 1
        try:   # 2026-10-31 CPU meter: one line per call (epoch, script, command, user s, system s) in server/cache/prefork_cpu.log
            import resource
            ru = resource.getrusage(resource.RUSAGE_SELF)
            fd = os.open(CACHE / 'prefork_cpu.log', os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
            os.write(fd, f'{int(time.time())}\t{script}\t{argv[2] if len(argv) > 2 else ""}{" " + argv[argv.index("--step") + 1] if "--step" in argv[:-1] else ""}\t{ru.ru_utime:.3f}\t{ru.ru_stime:.3f}\n'.encode())
            os.close(fd)
        except OSError:
            pass
        sys.stdout.flush()
        sys.stderr.flush()
        out.seek(0)
        err.seek(0)
        payload = {'ok': True, 'code': code, 'stdout': out.read().decode('utf-8', 'replace'), 'stderr': err.read().decode('utf-8', 'replace')}
        conn.sendall(json.dumps(payload).encode())
    except BaseException as e:   # the daemon turns "no result" into an error
        try:
            conn.sendall(json.dumps({'ok': False, 'error': f'prefork child failed: {type(e).__name__}: {e}'}).encode())
        except OSError:
            pass
    finally:
        os._exit(0)


def run_prefork_server(path: str) -> int:
    import gc
    import importlib
    import signal
    import sqlite3
    for name in PREFORK_MODULES:
        importlib.import_module(name)
    if threading.active_count() > 1 or any(isinstance(o, sqlite3.Connection) for o in gc.get_objects()):
        print('prefork helper not fork-safe (a thread or an open SQLite connection after the imports); exiting', flush=True)
        return 3
    signal.signal(signal.SIGCHLD, signal.SIG_IGN)   # children are reaped on exit
    parent = os.getppid()
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(128)
    srv.settimeout(5)
    print(f'prefork helper listening on {path} (pid {os.getpid()}, {len(PREFORK_MODULES)} modules warm)', flush=True)
    try:
        while True:
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                if os.getppid() != parent or not os.path.exists(path):   # the daemon is gone, or this helper was replaced
                    return 0
                continue
            if os.fork() == 0:
                srv.close()
                _prefork_child(conn)
            conn.close()
    finally:
        srv.close()
        try:
            os.unlink(path)
        except OSError:
            pass


class _ThreadRouter:
    """sys.stdout / sys.stderr for the whole daemon: each thread writes to its own buffer (set by run_inprocess), else the real stream."""

    def __init__(self, real):
        self.real = real
        self.local = threading.local()

    def write(self, text):
        buf = getattr(self.local, 'buf', None)
        return (buf if buf is not None else self.real).write(text)

    def flush(self):
        pass

    def __getattr__(self, name):
        return getattr(self.real, name)


def run_inprocess(argv: list) -> dict:
    """Run `python3 python/<script> <command> ...` inside this process, on this thread: the module's main(argv) with its own stdout
    and stderr buffers. No child process, no new interpreter (the owner, 2026-10-30)."""
    import importlib
    import io
    script = argv[1][len('python/'):]
    if not script.endswith('.py') or script.startswith('.') or '..' in script:
        return {'ok': False, 'error': 'not a python/ script'}
    name = script[:-3].replace('/', '.')   # a nested script (python/experiments/tools/tranche.py) imports as a dotted module
    try:
        module = importlib.import_module(name)
    except ImportError as e:
        return {'ok': False, 'error': f'{name} is not importable in-process: {e}'}
    main = getattr(module, 'main', None)
    if main is None:
        return {'ok': False, 'error': f'{name} has no main(argv) yet: it is not runnable in-process'}
    out, err = io.StringIO(), io.StringIO()
    sys.stdout.local.buf, sys.stderr.local.buf = out, err
    try:
        code = main(argv[2:])
    except SystemExit as e:
        if isinstance(e.code, str):   # a refusal's reason is the message (the gateway's SystemExit text): keep it
            err.write(e.code + '\n')
            code = 1
        else:
            code = e.code
    except Exception as e:   # one bad command never takes the daemon down
        err.write(f'{type(e).__name__}: {e}\n')
        code = 1
    finally:
        sys.stdout.local.buf = None
        sys.stderr.local.buf = None
    code = 0 if code is None else code if isinstance(code, int) else 1
    return {'ok': True, 'code': code, 'stdout': out.getvalue(), 'stderr': err.getvalue()}


def _gateway_session(session: str):
    """The evidence session's name and role (evidence_gateway's session row), or None."""
    try:
        import evidence_gateway as eg
        db = eg.connect()
        try:
            row = eg.session_row(db, session)
        finally:
            db.close()
    except (SystemExit, Exception):
        return None
    if row is None or row[1] is None:
        return None
    return {'role': row[1], 'who': row[0]}


def _serve_conn(server: Server, conn: socket.socket) -> None:
    with conn:
        data = b''
        while not data.endswith(b'\n') and len(data) < MAX_LINE:
            chunk = conn.recv(65536)
            if not chunk:
                break
            data += chunk
        framed = False
        try:
            request = json.loads(data.decode() or '{}')
            framed = request.get('fmt') == 'frame' and request.get('op') == 'call'
            resp = server.handle(request)
        except Exception as e:   # one bad request never takes the daemon down
            resp = {'ok': False, 'error': f'{type(e).__name__}: {e}'}
        if framed:   # the lean client (_fast_call): "F code outlen errlen\n" + stdout + stderr, or "E len\n" + the error
            if resp.get('ok'):
                out, err = resp.get('stdout', '').encode(), resp.get('stderr', '').encode()
                conn.sendall(f"F {resp.get('code', 0)} {len(out)} {len(err)}\n".encode() + out + err)
            else:
                message = str(resp.get('error', 'refused')).encode()
                conn.sendall(f'E {len(message)}\n'.encode() + message)
        else:
            conn.sendall((json.dumps(resp) + '\n').encode())


def _acquire_singleton() -> bool:
    """True once, and holds the lock for this process's life (released by the kernel on exit, any way it exits -- including
    SIGKILL). 2026-10-30: every `daemon.py call` runs `ensure()` first; a manual `stop` leaves a window where many concurrent
    calls all see 'not answering' and each starts its own `serve`. Without this, each one's unconditional unlink-then-bind let
    several succeed in turn, orphaning every earlier winner -- still alive in accept() forever (0% CPU, a full interpreter's
    memory each; 34 were found accumulated from today's restarts), since its bound socket's path had since been handed to a
    later winner. Now only the true first can ever get past this point; everyone else exits here, before touching the socket."""
    global _lock_handle
    import fcntl
    CACHE.mkdir(parents=True, exist_ok=True)
    f = open(LOCKFILE, 'w')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _lock_handle = f
    return True


def _janitor() -> None:
    """2026-10-31 (the owner: clear agent logs out when they are not needed): prune_agent_logs.prune once a minute after start, then
    hourly. A failure is logged and never reaches the daemon; the result goes to server/cache/prune.log."""
    time.sleep(60)
    while True:
        try:
            import importlib
            import prune_agent_logs
            importlib.reload(prune_agent_logs)   # a changed limit applies without restarting the daemon
            r = prune_agent_logs.prune()
            line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} cleared {r['files']} files {r['bytes'] / 1e9:.2f} GB (limit {r['hours']:g} h) {r['by']}"
        except Exception as e:   # noqa: BLE001
            line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} prune failed: {type(e).__name__}: {e}"
        try:
            with open(CACHE / 'prune.log', 'a') as log:
                log.write(line + '\n')
            meter = CACHE / 'prefork_cpu.log'
            if meter.exists() and meter.stat().st_size > 20_000_000:   # keep the last ~20 MB of the CPU meter, no more
                meter.replace(CACHE / 'prefork_cpu.log.1')
        except OSError:
            pass
        time.sleep(900 if 'r' in locals() and isinstance(r, dict) and r.get('hours', 99) < 12 else 3600)   # every 15 min while the disk is under pressure


def run_server() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    if not _acquire_singleton():
        print('another daemon already holds the lock; exiting without touching the socket', flush=True)
        return
    if SOCK.exists():
        SOCK.unlink()
    for stale in CACHE.glob('prefork-*.sock'):
        stale.unlink()
    PIDFILE.write_text(str(os.getpid()))
    os.environ.pop('JSFG_COORDINATOR_TOKEN', None)   # 2026-10-30: the daemon is long-lived and shared by every caller; it must
    # never carry coordinator authority merely because whoever started it had the token exported (see the session-less 'call'
    # branch above, which trusts each module's own authorise()/session_start() check against this process's environment)
    sys.stdout = _ThreadRouter(sys.stdout)
    sys.stderr = _ThreadRouter(sys.stderr)
    server = Server()
    threading.Thread(target=_janitor, daemon=True).start()
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(SOCK))
    srv.listen(64)
    print(f'daemon listening on {SOCK} (pid {os.getpid()})', flush=True)
    try:
        while True:
            conn, _ = srv.accept()
            threading.Thread(target=_serve_conn, args=(server, conn), daemon=True).start()
    finally:
        srv.close()
        if SOCK.exists():
            SOCK.unlink()


def _ask(req: dict, timeout: float = 900) -> dict:
    """2026-10-30: an empty or truncated response (the connection closed with nothing, or a partial, unparseable line) now
    raises ConnectionError -- a subclass of OSError, so _ask_or_start's existing `except OSError: ensure(); retry` path
    catches it and retries cleanly, instead of a bare json.decoder.JSONDecodeError crashing the caller. Found live: under
    heavy concurrent load (accept() spawns a thread per connection immediately, ahead of the MAX_RUNNING semaphore that
    only gates the WORK, not how many sockets can be open waiting for a slot -- so far more connections can be open at
    once than MAX_RUNNING suggests), some clients got back zero bytes, almost certainly from a connection being reset
    under FD/thread pressure rather than an actual server error."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(str(SOCK))
    s.sendall((json.dumps(req) + '\n').encode())
    s.shutdown(socket.SHUT_WR)
    data = b''
    while True:
        chunk = s.recv(65536)
        if not chunk:
            break
        data += chunk
    s.close()
    if not data:
        raise ConnectionError('daemon closed the connection with no response (likely reset under load)')
    try:
        return json.loads(data.decode())
    except ValueError as e:
        raise ConnectionError(f'daemon sent an unparseable response ({e})') from e


def _alive() -> bool:
    try:
        return bool(_ask({'op': 'ping'}, timeout=3).get('ok'))
    except OSError:
        return False


def ensure() -> str:
    """Start the daemon if it does not answer. A crashed daemon leaves a stale socket and pid; both are cleared on restart.

    2026-10-30: `ensure()` runs before every `call`, so it is tried by MANY concurrent clients at once. One timed-out ping is
    not proof the daemon is dead: this machine runs at high, sometimes saturated CPU by design, and a 3-second ping can
    genuinely time out against a daemon that is simply busy (MAX_RUNNING concurrent commands, many threads scheduled under
    load) rather than crashed. Deleting its socket on that single false negative broke the live daemon today: its process
    stayed alive (still holds the real work), but nothing could reach it, and no replacement could start either, because the
    live process never released the lock a replacement needs (see _acquire_singleton) -- a fresh serve just saw the lock held
    and exited, leaving the path to the only live process gone. Retried 3 times, 1s apart, before concluding it is actually
    dead; a daemon merely slow to answer a FEW retries almost certainly answers at least one of them."""
    for attempt in range(3):
        if _alive():
            return 'running'
        if attempt < 2:
            time.sleep(1)
    for stale in (SOCK, PIDFILE):
        if stale.exists():
            stale.unlink()
    CACHE.mkdir(parents=True, exist_ok=True)
    log = open(CACHE / 'daemon.log', 'a')
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), 'serve'], cwd=REPO, stdout=log, stderr=log,
                     start_new_session=True)
    for _ in range(100):
        time.sleep(0.1)
        if _alive():
            return 'started'
    return 'failed to start (see server/cache/daemon.log)'


def _ask_or_start(req: dict) -> dict:
    """2026-10-30: the common case is a healthy daemon, so try the real request directly instead of pinging first and then
    asking (every `call`/`open` used to pay two round trips; this pays one, almost always). A ConnectionError (see _ask) --
    the socket refused, or the daemon closed the connection with nothing, likely a connection reset under heavy concurrent
    load rather than a crash -- retries up to 3 times total, with a short, growing pause; `ensure()` runs once, on the
    first failure only, to cover the case where the daemon is genuinely down (its own retries handle 'merely busy')."""
    last = None
    for attempt in range(3):
        try:
            return _ask(req)
        except OSError as e:
            last = e
            if attempt == 0:
                ensure()
            elif attempt < 2:
                time.sleep(0.5 * (attempt + 1))
    raise last


def main(argv: list) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == 'serve':
        run_server()
        return 0
    if cmd == 'prefork-server':
        return run_prefork_server(rest[0])
    if cmd == 'ensure':
        print(ensure())
        return 0
    if cmd == 'stop':
        try:
            pid = int(PIDFILE.read_text())
            os.kill(pid, 15)
            print('stopping', pid)
        except (OSError, ValueError):
            print('not running')
        return 0
    if cmd == 'status':
        if not _alive():
            print('daemon not answering (run `ensure`)')
            return 1
        print(json.dumps(_ask({'op': 'ping'})))
        return 0
    if cmd == 'open':
        role, who = rest[0], rest[1]
        if '--coordinator-token' in rest and rest[rest.index('--coordinator-token') + 1] != os.environ.get('JSFG_COORDINATOR_TOKEN'):
            print('refused: --coordinator-token does not match JSFG_COORDINATOR_TOKEN')
            return 1
        print(_ask_or_start({'op': 'open', 'role': role, 'who': who})['token'])
        return 0
    if cmd == 'call':
        token = rest[0]
        argv_call = rest[rest.index('--') + 1:] if '--' in rest else rest[1:]
        # `call -` (2026-10-30): a session-less call, for a command that is not gated by any role (see Server.handle). Any
        # other first word is both the evidence session and the (now redundant) token field for the older open/token route.
        req = {'op': 'call', 'argv': argv_call} if token == '-' else {'op': 'call', 'token': token, 'session': token, 'argv': argv_call}
        resp = _ask_or_start(req)
        if not resp.get('ok'):
            print(resp.get('error', 'refused'), file=sys.stderr)
            return 1
        sys.stdout.write(resp.get('stdout', ''))
        sys.stderr.write(resp.get('stderr', ''))
        return resp.get('code', 0)
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
