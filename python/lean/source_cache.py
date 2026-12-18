"""sourceDatabase.db: one cached, validated copy of every page a search result points to (the owner, 2026-11-12: "we just need to visit each page once & cache the result to make sure the
page is valid ... a 'server go green' check that validates that we have a cached page for each source search result ... that the cached page contains the sentences in our search result,
and that the page doesn't throw a meaningful error like a 404"). Never deployed, never shown; it exists so the checks can run (git-ignored and .dockerignore'd).

    python3 python/lean/source_cache.py fetch [--limit N] [--workers 6] [--stale-days 45]   # visit each uncached/stale result page once with OUR crawler and cache it
    python3 python/lean/source_cache.py verdicts      # compare each cached page with the snippets we received; write invalid_items / invalid_sources into lean.sqlite
    python3 python/lean/source_cache.py audit [--json]    # what the three green checks read
    python3 python/lean/source_cache.py status

Honest crawler only (the owner chose "respect refusals", 2026-11-12): JobSearchForGoodBot, robots.txt per host, one request at a time per host. A page that refuses us (robots.txt disallow,
401/403/429) is recorded as `refused` with the reason and is NEVER fetched another way; a robots.txt `Content-Signal: search=no` / `ai-input=no` or a noindex page is recorded as `signal_no`
and no text is kept. Only the page's visible text is stored (zlib, first 80,000 characters), never its HTML. Outcomes: cached | non_text (PDF, image) | refused | signal_no | broken (404/410, a
front-page redirect) | error (unreachable, 5xx) | unreachable (the host timed out on every try over several fleet rounds: a valid site like a refusal, tried again after 45 days). `error_kind` names a meaningful error a cached page shows (soft 404 wording, access denied, expired posting).

A refusal is a valid site (the owner, 2026-11-12: "treat refusals as valid sites, cache the refusal, and mark it as passing the text matching test"): its cached row is the record,
its verdict is `refused` / `signal_no` / `non_text` with share 1.0, and it is never thrown out of the evidence. A snippet matches when at least MATCH_SHARE (0.15) of its 4-word runs (URLs and markdown links stripped) appear on the cached page; a result with no usable snippet is compared by title. Right pages
hold 30-90% of a snippet (captions and menus are lost in extraction) and wrong pages under 5%; 0.15 sits in the gap and keeps doubtful sources (the owner can raise it). My choice, flagged.
"""
import hashlib
import html
import json
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L  # noqa: E402
import source_validity as V  # noqa: E402

PATH = HERE / 'sourceDatabase.db'
UA = 'JobSearchForGoodBot/1.0 (+https://jobsearchforgood.com/sources)'
DAY_MS = 86_400_000
TEXT_CAP = 80_000
BODY_CAP = 1_500_000
MATCH_SHARE = 0.15
FULL_PAGE_CHARS = 1_500
SHINGLE = 4
FRAGMENT_MIN_WORDS = 6
SHINGLE_SHARE = 0.8
DDL = """
CREATE TABLE IF NOT EXISTS pages (url TEXT PRIMARY KEY, fetched_at_ms INTEGER NOT NULL, outcome TEXT NOT NULL, detail TEXT, status INTEGER, final_url TEXT, title TEXT, text BLOB, text_len INTEGER,
  error_kind TEXT NOT NULL DEFAULT '', noindex INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS verdicts (key TEXT NOT NULL, n INTEGER NOT NULL, url TEXT NOT NULL, share REAL, verdict TEXT NOT NULL, at_ms INTEGER NOT NULL, PRIMARY KEY (key, n));
-- optimize go green (2026-12-02): the audit and the judgements read these columns of every page; they sit AFTER the page text in the row, so without a covering index each read walked past 4.6 GB of text (30 s).
CREATE INDEX IF NOT EXISTS pages_meta ON pages (url, outcome, detail, error_kind, fetched_at_ms, final_url);
"""
_glock = threading.Lock()
_robots, _host_lock, _host_last = {}, {}, {}
NOT_FOUND = re.compile(r"\b(page|article|job|content|file|listing|posting|position|vacancy|opportunity)\b[^.]{0,30}\b(not found|no longer (available|exists|open|accepting)|could not be found|couldn.?t be found|doesn.?t exist|does not exist|has (expired|been removed|been closed|been filled))|\berror 404\b|\b404\b[^.]{0,20}(not found|error)|access denied|forbidden|the requested (url|page)", re.I)
WENT_WRONG = re.compile(r'something went wrong', re.I)      # the owner, 2026-11-27: only a SHORT page is an error page for it (Yahoo Finance carries the words in a hidden template banner: 2,524 live articles were thrown out as soft 404s)


def connect():
    db = sqlite3.connect(PATH, timeout=120)
    db.execute('PRAGMA busy_timeout=120000')
    db.execute('PRAGMA journal_mode=WAL')
    db.executescript(DDL)
    return db


_RATE = [0.0, 0.0]      # [new connections a second this process may open (0 = no limit), next free slot]; set by the crawler (measured 2026-11-19: this network refuses connections opened faster than about 60 a second)
_rlock = threading.Lock()


def _throttle():
    """Waits for the next free connection slot (a token bucket of one: slots 1/rate seconds apart)."""
    if _RATE[0] <= 0:
        return
    with _rlock:
        now = time.time()
        slot = max(now, _RATE[1])
        _RATE[1] = slot + 1.0 / _RATE[0]
    if slot > now:
        time.sleep(slot - now)


def robots_for(url):
    p = urllib.parse.urlsplit(url)
    host = p.scheme + '://' + p.netloc
    with _glock:
        got = _robots.get(host)
    if got is None:
        rp = urllib.robotparser.RobotFileParser()
        signal = ''
        try:
            req = urllib.request.Request(host + '/robots.txt', headers={'User-Agent': UA})
            _throttle()
            with urllib.request.urlopen(req, timeout=10) as r:
                raw = r.read(300_000).decode('utf-8', 'replace')
            rp.parse(raw.splitlines())
            for line in raw.splitlines():
                if line.lower().startswith('content-signal:'):
                    signal += ' ' + line.split(':', 1)[1].lower()
        except urllib.error.HTTPError as e:
            rp.parse(['User-agent: *', 'Disallow: /'] if e.code not in (404, 410) else [])
        except Exception:
            rp.parse([])
        got = (rp, signal)
        with _glock:
            _robots[host] = got
    return got


def words(s):
    return re.findall(r"[a-z0-9]+", s.lower())


def page_text(raw, charset):
    s = raw.decode(charset or 'utf-8', 'replace')
    m = re.search(r'<title[^>]*>(.*?)</title>', s, re.I | re.S)
    title = html.unescape(re.sub(r'\s+', ' ', m.group(1))).strip() if m else ''
    noindex = bool(re.search(r'<meta[^>]+name=["\']robots["\'][^>]*content=["\'][^"\']*noindex', s, re.I))
    s = re.sub(r'(?is)<(script|style|noscript|svg|template)\b.*?</\1>', ' ', s)
    s = re.sub(r'(?s)<!--.*?-->', ' ', s)
    s = re.sub(r'(?s)<[^>]+>', ' ', s)
    return title, re.sub(r'\s+', ' ', html.unescape(s)).strip(), noindex


def error_kind(title, text, url, final):
    head = (title + ' ' + text[:400])
    if NOT_FOUND.search(head) or (WENT_WRONG.search(head) and len(text) < 1500):
        return 'soft_404'
    a, b = urllib.parse.urlsplit(url), urllib.parse.urlsplit(final)
    if b.path in ('', '/') and a.path not in ('', '/'):
        return 'front_page_redirect'
    return ''


CHALLENGE_HOSTS = ('perfdrive', 'captcha', 'challenge', 'datadome', 'cloudflare', 'akamai', 'incapsula', 'imperva', 'distil', 'perimeterx', 'px-cdn')


def induced_front_page(url, final):
    """True when a "front page redirect" is not a dead page (the owner's 2026-11-28 audit of incorrectly induced errors): the redirect target is a record of the same site's app (a #fragment route, as gleif.org/lei/X -> search.gleif.org/#/record/X), or it is a bot-protection challenge (validate.perfdrive.com, a ?__redirected= bounce) that shows our crawler is being screened, not that the page is gone."""
    try:
        b = urllib.parse.urlsplit(final or '')
        if b.fragment and len(b.fragment) > 2:
            return True
        if any(h in b.netloc.lower() for h in CHALLENGE_HOSTS) or '__redirected' in (b.query or ''):
            return True
    except Exception:
        pass
    return False


def effective_kind(url, ek, final):
    return '' if ek == 'front_page_redirect' and induced_front_page(url, final) else ek


RETRIES = 3      # tries for a request that fails on the connection itself
RETRY_PAUSE = (2.0, 6.0)      # seconds before the second and the third try


def _connection_specific(e):
    """True for a failure of the connection, not of the host or the page: a timeout, a reset, a connection closed without an answer, a DNS lookup that failed (a resolver blip), a network that was briefly unreachable, and (the owner, 2026-11-20) a refused connection, tried twice more and then given up. NOT: an HTTP status, a certificate that does not verify."""
    m = str(e)
    if 'CERTIFICATE' in m:
        return False
    return any(x in m for x in ('Errno 61', 'timed out', 'Errno 54', 'Errno 8]', 'Errno 50', 'Errno 51', 'Errno 60', 'Errno 65', 'Remote end closed', 'Connection reset', 'IncompleteRead', 'Temporary failure in name resolution')) or isinstance(e, (TimeoutError, ConnectionResetError, ConnectionAbortedError))


def fetch_one(url):
    """-> dict for the pages table."""
    row = {'url': url, 'outcome': 'error', 'detail': '', 'status': None, 'final_url': url, 'title': '', 'text': None, 'text_len': 0, 'error_kind': '', 'noindex': 0}
    rp, signal = robots_for(url)
    if not rp.can_fetch(UA, url):
        row.update(outcome='refused', detail='robots.txt does not allow our crawler')
        return row
    if 'search=no' in signal.replace(' ', '') or 'ai-input=no' in signal.replace(' ', ''):
        row.update(outcome='signal_no', detail='robots.txt Content-Signal:' + signal.strip())
        return row
    host = urllib.parse.urlsplit(url).netloc
    with _glock:
        lock = _host_lock.setdefault(host, threading.Lock())
    with lock:
        try:
            _cd = float(rp.crawl_delay(UA) or 0)      # a robots.txt Crawl-delay is honoured (never under our 1 s per host)
        except Exception:
            _cd = 0.0
        wait = _host_last.get(host, 0) + max(1.15, min(_cd, 30.0)) - time.time()      # 1.15 s: a margin over the 1 s minimum so a slow connect on a busy machine never puts two arrivals under 1 s apart (go green step 1, 2026-11-23: 0.89 s measured)
        if wait > 0:
            time.sleep(wait)
        _throttle()      # the connection-rate slot first, then the start of this request is stamped (so the 1 s spacing between two requests to a host is real)
        _host_last[host] = time.time()      # the pacing counts from the START of a request (a slow answer is not extra politeness)
        row0 = dict(row)
        for _try in range(RETRIES):
            row = dict(row0)
            try:
                req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'text/html,text/plain;q=0.9,*/*;q=0.5'})
                with urllib.request.urlopen(req, timeout=8) as r:      # 8 s (was 15): a dead or slow host must not hold one of the ~20 connections this machine can keep open
                    row['status'] = r.status
                    row['final_url'] = r.geturl()
                    ctype = (r.headers.get('Content-Type') or '').lower()
                    xrobots = (r.headers.get('X-Robots-Tag') or '').lower()
                    raw = r.read(BODY_CAP)
                    charset = r.headers.get_content_charset()
                if 'noindex' in xrobots:
                    row.update(outcome='signal_no', detail='X-Robots-Tag noindex', noindex=1)
                elif 'html' not in ctype and 'text/plain' not in ctype and 'xml' not in ctype:
                    row.update(outcome='non_text', detail=ctype[:80])
                else:
                    title, text, noindex = page_text(raw, charset)
                    if noindex:
                        row.update(outcome='signal_no', detail='meta robots noindex', noindex=1)
                    else:
                        text = text[:TEXT_CAP]
                        row.update(outcome='cached', title=title[:300], text=zlib.compress(text.encode('utf-8'), 6), text_len=len(text), error_kind=error_kind(title, text, url, row['final_url']))
            except urllib.error.HTTPError as e:
                row['status'] = e.code
                if e.code in (404, 410):
                    row.update(outcome='broken', detail=f'HTTP {e.code}', error_kind='http_gone')
                elif e.code in (401, 403, 429):
                    row.update(outcome='refused', detail=f'HTTP {e.code}: the site refuses our crawler')
                else:
                    row.update(outcome='error', detail=f'HTTP {e.code}', error_kind='server_error' if e.code >= 500 else '')
            except Exception as e:
                row.update(outcome='error', detail=str(e)[:150])
                if _connection_specific(e) and _try < RETRIES - 1:      # the owner, 2026-11-20: a failure of the connection itself (a timeout, a reset, a closed connection, a DNS blip) says nothing about the page: try again after a pause, still inside this host's lock (one request at a time, 1 s apart)
                    time.sleep(RETRY_PAUSE[_try])
                    continue
                if _connection_specific(e):
                    row['detail'] = (row['detail'] + f' (after {RETRIES} tries)')[:170]
            break
        # The start stamp above says when WE began a request, not when the host SAW it: on a busy machine a slow connect puts the arrival well after the stamp,
        # and the next request (stamped 1.15 s later, connecting fast) then arrived under 1 s after it (go green step 1, 2026-12-11: 0.88 s measured, twice).
        # A request's arrival is never later than the moment its answer is complete, so the next one starts at least 1.0 s after that moment: the gap between
        # two ARRIVALS at one host can no longer fall under 1 s. (The 1.15 s above counts from the start; this only ever lengthens a wait.)
        _host_last[host] = max(_host_last.get(host, 0), time.time() - 0.15)
    return row


def results():
    """Every stored search result of the visible employers: (key, n, url, title, snippet)."""
    ldb = L.connect()
    out = []
    for key in sorted(L.visible_grades()):
        for x in V.raw_items(ldb, key):
            u = str(x.get('url') or '')
            if u.startswith('http'):
                out.append((key, int(x.get('n') or 0), u, str(x.get('title') or ''), str(x.get('excerpt') or x.get('passage') or '')))
    return out


def fetch(a):
    limit = int(a[a.index('--limit') + 1]) if '--limit' in a else 3000
    workers = int(a[a.index('--workers') + 1]) if '--workers' in a else 6
    stale = int(a[a.index('--stale-days') + 1]) if '--stale-days' in a else 45
    db = connect()
    now = int(time.time() * 1000)
    have = {u: t for u, t in db.execute('SELECT url, fetched_at_ms FROM pages')}
    todo = list({u: 1 for _, _, u, _, _ in results() if u not in have or have[u] < now - stale * DAY_MS})
    # A site family that has refused our crawler on (nearly) every earlier request (2026-11-13: indeed.com and glassdoor.com, 401/403 on over 3,200 each) is recorded as refusing, with its reason,
    # without another request: the refusal is the valid cached result (the owner's decision) and one more hour of requests would only be the same answer.
    fam = lambda h: '.'.join(h.lower().split('.')[-2:])
    seen = {}
    for u, o in db.execute('SELECT url, outcome FROM pages'):
        f = fam(urllib.parse.urlsplit(u).netloc)
        c = seen.setdefault(f, [0, 0])
        c[0] += 1
        c[1] += o == 'refused'
    refusing = {f for f, (n, r) in seen.items() if n >= 200 and r / n >= 0.98}
    inferred = [u for u in todo if fam(urllib.parse.urlsplit(u).netloc) in refusing]
    for u in inferred:
        f = fam(urllib.parse.urlsplit(u).netloc)
        db.execute('INSERT OR REPLACE INTO pages (url, fetched_at_ms, outcome, detail, status, final_url, title, text, text_len, error_kind, noindex) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                   (u, int(time.time() * 1000), 'refused', f'{f} refused our crawler on {seen[f][1]} of {seen[f][0]} earlier requests (HTTP 401/403): recorded as a refusal without another request', None, u, '', None, 0, '', 0))
    db.commit()
    if '--recheck-strikes' in a:
        # three-strikes rule (the owner, 2026-11-28): re-visit only the pages that carry a pending cache strike, so each gets its next independent check
        _pend = {u[len('cache:'):] for (u,) in L.connect().execute("SELECT url FROM source_strikes WHERE url LIKE 'cache:%' AND strikes < 3")}
        todo = [u for u in _pend if u in have and have[u] < now - 600000]
    _inf = set(inferred)      # a set built once (it was rebuilt for every url: quadratic, minutes of CPU with the migrated results)
    todo = [u for u in todo if u not in _inf]
    _rej = {}      # {host: (status, url)} of hosts that rejected our crawler in any earlier crawl (the owner, 2026-11-19: once rejected, never ask that host again)
    for _u, _st in db.execute("SELECT url, status FROM pages WHERE outcome = 'refused' AND status IN (401, 403, 429, 451)"):
        _rej.setdefault(urllib.parse.urlsplit(_u).netloc, (_st, _u))
    _skipped = [u for u in todo if urllib.parse.urlsplit(u).netloc in _rej]
    for u in _skipped:
        _st, _ru = _rej[urllib.parse.urlsplit(u).netloc]
        db.execute('INSERT OR REPLACE INTO pages (url, fetched_at_ms, outcome, detail, status, final_url, title, text, text_len, error_kind, noindex) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                   (u, int(time.time() * 1000), 'refused', f'host rejected our crawler earlier (HTTP {_st} on {_ru}): the page is valid (a refusal is a valid site)', _st, u, '', None, 0, '', 0))
    db.commit()
    _sk = set(_skipped)
    todo = [u for u in todo if u not in _sk]
    print(json.dumps({'hostsRejectedEarlier': len(_rej), 'pagesRecordedRefused': len(_skipped)}), flush=True)
    print(json.dumps({'refusalInferred': len(inferred), 'families': sorted(refusing)}), flush=True)
    byhost = {}
    for u in todo:
        byhost.setdefault(urllib.parse.urlsplit(u).netloc, []).append(u)
    # optimize the polite crawler (the owner, 2026-11-19: "optimize & multithread our polite crawler as much as possible ... as many parallel web requests as we possibly can"): the politeness rules stay (our
    # crawler's name, robots.txt, Content-Signal, noindex, one request at a time per host with at least one second between two requests to a host, a Crawl-delay honoured). The parallelism ACROSS hosts is
    # no longer 6-40 threads: the hosts are split over --procs processes (a host belongs to exactly one, so its pacing holds), each process runs --threads hosts at once (one task per host walks that host's
    # URLs in order, so no thread ever waits on another host's lock), writes its own rows in batches of 100, and stops at --minutes (default 20), leaving the rest for the next call.
    procs = int(a[a.index('--procs') + 1]) if '--procs' in a else 3
    global SHARD_RATE
    if '--rate' in a:
        SHARD_RATE = float(a[a.index('--rate') + 1])
    threads = int(a[a.index('--threads') + 1]) if '--threads' in a else 100      # measured 2026-11-19: this machine's network holds about 20 concurrent connections (20 threads: 1% errors, 25: 25%, 50: 74% 'connection refused'); procs x threads stays at 20
    minutes = float(a[a.index('--minutes') + 1]) if '--minutes' in a else 20.0
    deadline = time.time() + minutes * 60
    quota = {}      # the limit is spread over the hosts one URL per host per round (a limit must never be spent on one host: it can serve only one URL a second)
    taken = 0
    rounds = {h: list(reversed(u)) for h, u in byhost.items()}
    while taken < limit and rounds:
        for h in list(rounds):
            quota.setdefault(h, []).append(rounds[h].pop())
            taken += 1
            if not rounds[h]:
                del rounds[h]
            if taken >= limit:
                break
    # the hosts that share one server address are one group (a shared server is a single host as far as being polite goes: Connection refused came from many connections to one address): resolved here
    # in parallel, then all hosts of one address go to one process, which allows IP_MAX connections to it at a time
    import multiprocessing as _mp0
    _ctx = _mp0.get_context("fork")      # the lookups run in a forked helper: this process must stay free of threads when it forks the crawler (macOS aborts a fork made while another thread runs Objective-C code)
    _rq = _ctx.Queue()
    _hp = _ctx.Process(target=lambda hs, qq: qq.put(resolve_hosts(hs)), args=(list(quota), _rq))
    _hp.start()
    try:
        ips = _rq.get(timeout=600)
    except Exception:
        ips = {}
    _hp.join(timeout=5)
    deadline = time.time() + minutes * 60      # the clock starts after the address lookups
    groups = {}
    for h in quota:
        groups.setdefault(ips.get(h, h), []).append(h)
    shards = [dict() for _ in range(procs)]
    for i, g in enumerate(sorted(groups.values(), key=lambda g: -sum(len(quota[h]) for h in g))):
        for h in g:
            shards[i % procs][h] = quota[h]
    ips_of = ips
    db.close()
    import multiprocessing as _mp
    mp = _mp.get_context("fork")      # fork, never spawn: a spawned worker is a separate python program (the one-python-process rule); a fork keeps the daemon's own command line
    q = mp.Queue()
    ps = []
    SHARD_RATE = (float(a[a.index('--rate') + 1]) if '--rate' in a else 28.0) / max(1, len([s_ for s_ in shards if s_]))      # the connection rate is the machine's: it is split over the processes
    for sh in shards:
        if sh:
            p = mp.Process(target=_shard_worker, args=(sh, threads, deadline, q, ips_of))
            p.start()
            ps.append(p)
    counts, visited = {}, 0
    got = 0
    while got < len(ps):      # a shard that died (no thread, no file descriptor left) must not hang the parent
        try:
            c, v = q.get(timeout=5)
        except Exception:
            if not any(p.is_alive() for p in ps):
                break
            continue
        got += 1
        visited += v
        for k, n in c.items():
            counts[k] = counts.get(k, 0) + n
    for p in ps:
        p.join()
    print(json.dumps({'visited': visited, 'remainingUncached': max(0, len(todo) - visited), 'outcomes': counts, 'procs': len(ps), 'threads': threads}))


SHARD_RATE = 30.0      # new connections a second per crawler process
REJECT_CODES = (401, 403, 429, 451)      # an answer that means "go away, crawler": the host is not asked again
IP_MAX = 3      # connections to one server address at a time (every host still gets one request at a time, one second apart)


def resolve_hosts(hosts, workers=200):
    """{host: server address} for the hosts (the address of host:port's host name; a name that does not resolve maps to itself)."""
    import socket

    def one(h):
        try:
            return h, socket.gethostbyname(h.split(':')[0])
        except Exception:
            return h, h
    with ThreadPoolExecutor(workers) as pool:
        return dict(pool.map(one, hosts))


def _shard_worker(shard, threads, deadline, q, ips=None, rate=None):
    """One process of the crawler: `shard` {host: [urls]} (this process owns these hosts), `threads` hosts at a time; its rows go to the database in batches of 100."""
    _RATE[0] = float(SHARD_RATE if rate is None else rate)
    db = sqlite3.connect(PATH, timeout=120, check_same_thread=False)      # used by the host threads of this process only under wlock
    db.execute("PRAGMA busy_timeout=120000")
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(DDL)
    wlock = threading.Lock()
    counts = {}
    done = [0]
    pending = []

    def flush():
        if pending:
            for attempt in range(6):
                try:
                    db.executemany('INSERT OR REPLACE INTO pages (url, fetched_at_ms, outcome, detail, status, final_url, title, text, text_len, error_kind, noindex) VALUES (?,?,?,?,?,?,?,?,?,?,?)', pending)
                    db.commit()
                    break
                except sqlite3.OperationalError:
                    db.rollback()
                    time.sleep(1 + attempt)
            pending.clear()

    # The scheduler (2026-11-19): a host is out of the ready heap while one of its URLs is being fetched (never two requests in flight to one host), and is ready again one second after that request STARTED
    # (the Crawl-delay if its robots.txt asks for more). A worker thread always takes the host that has been ready the longest, and sleeps only when no host is ready, so the threads are never idle behind a
    # busy host: the whole crawl runs at (threads / request time) pages a second however the URLs are spread over the hosts.
    import heapq
    import collections
    heap = [(0.0, i, h) for i, h in enumerate(shard)]
    heapq.heapify(heap)
    queues = {h: collections.deque(u) for h, u in shard.items()}
    hlock = threading.Condition()
    busy = [0]
    ips = ips or {}
    ip_busy = {}

    def worker():
        while True:
            with hlock:
                while True:
                    if time.time() > deadline:
                        return
                    if heap:
                        ready, i, host = heap[0]
                        wait = ready - time.time()
                        if wait <= 0:
                            ipk = ips.get(host, host)
                            if ip_busy.get(ipk, 0) >= IP_MAX:      # that server already has IP_MAX connections from us: try the host after it
                                heapq.heappop(heap)
                                heapq.heappush(heap, (time.time() + 0.05, i, host))
                                hlock.wait(0.02)
                                continue
                            heapq.heappop(heap)
                            ip_busy[ipk] = ip_busy.get(ipk, 0) + 1
                            break
                        hlock.wait(min(wait, 1.0))
                    elif busy[0] > 0:
                        hlock.wait(1.0)
                    else:
                        return
                busy[0] += 1
            url = queues[host].popleft()
            started = time.time()
            try:
                row = fetch_one(url)
            except Exception as e:      # a failing fetch is one error row, never a dead thread
                row = {'url': url, 'outcome': 'error', 'detail': str(e)[:150], 'status': None, 'final_url': url, 'title': '', 'text': None, 'text_len': 0, 'error_kind': '', 'noindex': 0}
            with wlock:
                pending.append((row['url'], int(time.time() * 1000), row['outcome'], row['detail'], row['status'], row['final_url'], row['title'], row['text'], row['text_len'], row['error_kind'], row['noindex']))
                counts[row['outcome']] = counts.get(row['outcome'], 0) + 1
                done[0] += 1
                if len(pending) >= 100:
                    flush()
            if row['outcome'] == 'refused' and row.get('status') in REJECT_CODES:      # the owner, 2026-11-19: once a host rejects our crawler (it says go away) it is never asked again: all its other pages are recorded as refused (a valid site), at once
                with hlock:
                    rest = list(queues[host])
                    queues[host].clear()
                with wlock:
                    for u2 in rest:
                        pending.append((u2, int(time.time() * 1000), 'refused', f"host rejected our crawler (HTTP {row['status']} on {url}): the page is valid (a refusal is a valid site)", row['status'], u2, '', None, 0, '', 0))
                        counts['refused'] = counts.get('refused', 0) + 1
                        done[0] += 1
                    flush()
            with hlock:
                busy[0] -= 1
                ip_busy[ips.get(host, host)] = max(0, ip_busy.get(ips.get(host, host), 1) - 1)
                if queues[host]:
                    gap = 1.15
                    if row.get('status') is None and str(row.get('detail') or '').startswith('robots.txt'):      # refused by robots.txt: no request was made, so the host is not waited for
                        gap = 0.0
                    try:
                        gap = 0.0 if gap == 0.0 else max(1.15, min(float(_robots[urllib.parse.urlsplit(url).scheme + '://' + host][0].crawl_delay(UA) or 0), 30.0))
                    except Exception:
                        pass
                    heapq.heappush(heap, (started + gap, i, host))
                hlock.notify_all()

    try:
        ts = [threading.Thread(target=worker, daemon=True) for _ in range(threads)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
    except BaseException:      # a dying shard says why (and still reports what it did)
        import traceback
        (HERE / "work" / "crawler_error.log").open("a").write(time.strftime("%H:%M:%S") + " " + traceback.format_exc()[-1500:] + "\n")
    try:
        with wlock:
            flush()
        db.close()
    finally:
        q.put((counts, done[0]))


def fragments(snippet):
    out = []
    for f in re.split(r'[.!?…\n]+|\.\.\.|\s[|·•]\s', snippet):
        w = words(f)
        if len(w) >= FRAGMENT_MIN_WORDS:
            out.append(w)
    return out


def shingles(w):
    return {' '.join(w[i:i + SHINGLE]) for i in range(max(0, len(w) - SHINGLE + 1))}


def clean_snippet(snippet):
    s = re.sub(r'https?://\S+', ' ', snippet)
    s = re.sub(r'\]\([^)]*\)', ' ', s)
    return s


def match(title, snippet, page_title, text):
    """(share, verdict): match | mismatch | no_snippet. share = the part of the snippet's 4-word runs (URLs and markdown links stripped) that appear on the cached page: a snippet keeps
    image captions and menu text our text extraction drops, so a right page holds about 25-90% of it and a wrong page (a parked domain, a different organisation) under 5%."""
    page_sh = shingles(words(page_title + ' ' + text))
    sw = words(clean_snippet(snippet))
    sh = shingles(sw)
    if len(sw) >= FRAGMENT_MIN_WORDS and sh:
        share = len(sh & page_sh) / len(sh)
        return share, ('match' if share >= MATCH_SHARE else 'mismatch')
    tw = words(title)
    if len(tw) >= 3:
        pw = set(words(page_title + ' ' + text))
        share = sum(1 for x in tw if x in pw) / len(tw)
        return share, ('match' if share >= 0.6 else 'mismatch')
    return 1.0, 'no_snippet'


def verdicts():
    db = connect()
    ldb = L.connect()
    ldb.execute('CREATE TABLE IF NOT EXISTS invalid_items (key TEXT NOT NULL, n INTEGER NOT NULL, url TEXT NOT NULL, reason TEXT, synced_at REAL NOT NULL, PRIMARY KEY (key, n))')
    pages, passing = {}, {}
    fetched = {}
    for u, o, ek, pt, fms, _fin in db.execute("SELECT url, outcome, error_kind, title, fetched_at_ms, final_url FROM pages"):      # no page text here (2026-12-01, optimize CPU): it is read only for a result that has no remembered verdict
        ek = effective_kind(u, ek, _fin)
        fetched[u] = fms or 0
        if o == 'cached':
            pages[u] = (ek, pt, fms or 0)
        elif o in ('refused', 'signal_no', 'non_text'):
            passing[u] = o      # the owner, 2026-11-12: refusals are valid sites; the cached refusal passes the text-matching test
    now = int(time.time() * 1000)
    out, bad_items, bad_urls = [], {}, {}
    cache = {}
    # 2026-12-01 (the owner: optimize CPU usage): every run re-read and re-matched all 1.2 million cached pages (minutes of one core). A verdict depends only on this file's code, the result's title and snippet and the cached page (url + fetch time), so it is remembered under exactly those and recomputed when any of them changes.
    ver = hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:12]
    db.execute('CREATE TABLE IF NOT EXISTS match_memo (k BLOB PRIMARY KEY, ver TEXT NOT NULL, fms INTEGER NOT NULL, share REAL NOT NULL, verdict TEXT NOT NULL) WITHOUT ROWID')
    memo = {k: (f, sh, v) for k, f, sh, v in db.execute('SELECT k, fms, share, verdict FROM match_memo WHERE ver = ?', (ver,))}
    fresh = []
    for key, n, u, title, snippet in results():
        if u in passing:
            out.append((key, n, u, 1.0, passing[u], now))
            continue
        if u not in pages:
            continue
        ek, pt, fms = pages[u]
        if ek:
            bad_urls[u] = ek
        mk = hashlib.blake2b(f'{u}\x00{title}\x00{snippet}\x00{pt}'.encode('utf-8', 'replace'), digest_size=16).digest()
        hit = memo.get(mk)
        if hit and hit[0] == fms:
            share, verdict = hit[1], hit[2]
        else:
            if u not in cache:
                row = db.execute('SELECT text FROM pages WHERE url = ?', (u,)).fetchone()
                cache[u] = zlib.decompress(row[0]).decode('utf-8') if row and row[0] else ''
            share, verdict = (1.0, 'script_page') if len(cache[u]) < FULL_PAGE_CHARS else match(title, snippet, pt, cache[u])   # a short page may be built by scripts: not compared (as SummaryLinkCheck.ts)
            fresh.append((mk, ver, fms, share, verdict))
        out.append((key, n, u, share, verdict, now))
        if verdict == 'mismatch':
            bad_items[(key, n)] = (u, f'the cached page holds {share:.0%} of the snippet (needs {MATCH_SHARE:.0%})')
        if len(cache) > 2000:
            cache.clear()
    if fresh:
        db.execute('DELETE FROM match_memo WHERE ver != ?', (ver,))
        db.executemany('INSERT OR REPLACE INTO match_memo VALUES (?,?,?,?,?)', fresh)
    db.execute('DELETE FROM verdicts')
    db.executemany('INSERT OR REPLACE INTO verdicts VALUES (?,?,?,?,?,?)', out)
    db.commit()
    t = time.time()
    ldb.execute(V.DDL)
    gone_rows = [(u, d or 'HTTP 404/410') for u, d in db.execute("SELECT url, detail FROM pages WHERE outcome = 'broken'")]
    _cand = {u: (fetched.get(u, 0), ek) for u, ek in bad_urls.items()}
    _cand.update({u: (fetched.get(u, 0), d) for u, d in gone_rows})
    _ok = V.confirm(ldb, _cand, 'cache:')      # the owner, 2026-11-27: three strikes (three fetches of the page) before a page is invalid
    bad_urls = {u: ek for u, ek in bad_urls.items() if u in _ok}
    _old_t = dict(ldb.execute('SELECT url, synced_at FROM invalid_sources'))      # 2026-12-01 (optimize CPU): a row that stays invalid keeps its synced_at (every audit's cache key holds max(synced_at): see source_validity.sync)
    ldb.execute("DELETE FROM invalid_sources WHERE outcome IN ('error_page', 'page_gone')")
    ldb.executemany("INSERT OR REPLACE INTO invalid_sources (url, outcome, detail, checked_at_ms, synced_at) VALUES (?,?,?,?,?)", [(u, 'error_page', ek, now, _old_t.get(u, t)) for u, ek in bad_urls.items()])
    # a page our crawler found gone (404/410) is invalid too: thrown out of the evidence like a cached error page
    gone = [(u, 'page_gone', d, now, _old_t.get(u, t)) for u, d in gone_rows if u in _ok]
    ldb.executemany("INSERT OR REPLACE INTO invalid_sources (url, outcome, detail, checked_at_ms, synced_at) VALUES (?,?,?,?,?)", gone)
    ldb.execute('DELETE FROM invalid_items')
    ldb.executemany('INSERT OR REPLACE INTO invalid_items VALUES (?,?,?,?,?)', [(k, n, u, why, t) for (k, n), (u, why) in bad_items.items()])
    ldb.commit()
    print(json.dumps({'compared': len(out), 'mismatch': len(bad_items), 'errorPages': len(bad_urls)}))


_RMEMO = HERE / 'work' / 'audit_results_memo.bin'


def _results_keyurl(ldb, keys):
    """Speed only (optimize go green, 2026-12-03): the (n, url) of every stored search result of the given employers, key by key, exactly what results() yields for the audit (same order, same
    int(n or 0), only http urls). Parsing ~1.9M stored results took 4.4 s a run: each employer's list is kept in a marshal memo keyed by the blake2b digest of the stored blob(s) raw_items reads
    (answers.sources, and sources.results only when the answers blob held no list), so an employer whose blobs are byte-identical is not parsed again and one that changed is parsed by the same code."""
    import hashlib
    import marshal
    import os
    try:
        memo = marshal.loads(_RMEMO.read_bytes())
    except Exception:
        memo = {}
    fresh, dirty = {}, False

    def dg(b):
        return hashlib.blake2b(b, digest_size=16).digest() if b else b''

    for key in keys:
        a = ldb.execute('SELECT CAST(sources AS BLOB) FROM answers WHERE key = ?', (key,)).fetchone()
        da = dg(a[0] if a else None)
        m = memo.get(key)
        if m is not None and m[0] == da:
            if not m[1]:
                fresh[key] = m
                continue
            s = ldb.execute('SELECT CAST(results AS BLOB) FROM sources WHERE key = ?', (key,)).fetchone()
            if dg(s[0] if s else None) == m[2]:
                fresh[key] = m
                continue
        dirty = True
        row = ldb.execute('SELECT sources FROM answers WHERE key = ?', (key,)).fetchone()
        out = json.loads(row[0]) if row and row[0] else []
        fb, ds = False, b''
        if not out:
            fb = True
            row = ldb.execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
            out = json.loads(row[0]) if row and row[0] else []
            s = ldb.execute('SELECT CAST(results AS BLOB) FROM sources WHERE key = ?', (key,)).fetchone()
            ds = dg(s[0] if s else None)
        lst = []
        for x in out:
            if isinstance(x, dict):
                u = str(x.get('url') or '')
                if u.startswith('http'):
                    lst.append((int(x.get('n') or 0), u))
        fresh[key] = (da, fb, ds, lst)
    if dirty or len(fresh) != len(memo):
        tmp = _RMEMO.with_name(_RMEMO.name + f'.{os.getpid()}.tmp')
        try:
            tmp.write_bytes(marshal.dumps(fresh))
            os.replace(tmp, _RMEMO)
        except Exception:
            pass
    return fresh


def audit(as_json):
    db = connect()
    rows = {u: (o, d, (effective_kind(u, ek, fin) if ek == "front_page_redirect" else ek), t) for u, o, d, ek, t, fin in db.execute('SELECT url, outcome, detail, error_kind, fetched_at_ms, final_url FROM pages')}
    verd = {(k, n): (v, s) for k, n, v, s in db.execute('SELECT key, n, verdict, share FROM verdicts')}
    ldb = L.connect()
    inv_items = {(k, n) for k, n in ldb.execute('SELECT key, n FROM invalid_items')} if ldb.execute("SELECT 1 FROM sqlite_master WHERE name = 'invalid_items'").fetchone() else set()
    inv_urls = {u for (u,) in ldb.execute('SELECT url FROM invalid_sources')}
    _strike_ok, _strong = False, ()
    try:      # the three-strikes rule (the owner, 2026-11-27): a cached page that throws an error is an error page only once it has its strikes (or is already in invalid_sources); until then it is pending
        _strong = {u[len('cache:'):] for (u,) in ldb.execute("SELECT url FROM source_strikes WHERE url LIKE 'cache:%' AND strikes >= 3")}
        _strike_ok = True      # speed only (round 25): the error kind of a page without its strikes is blanked in the loop below (the same rule as the old rebuild of all ~1.5 million rows)
    except Exception:
        pass
    res = {'results': 0, 'cached': 0, 'refused': 0, 'signalNo': 0, 'broken': 0, 'uncached': {}, 'refusedNoReason': {}, 'unmatched': {}, 'mismatch': {}, 'errorPage': {}, 'mismatchLive': {}, 'errorLive': {}, 'cites': {}}
    stale_ms = int(time.time() * 1000) - 90 * DAY_MS
    res['stale'] = 0
    CITE = V.CITE
    vkeys = sorted(L.visible_grades())
    memo = _results_keyurl(ldb, vkeys)
    # speed only (round 25): the per-result loop of 1.9 million results no longer builds a dict literal per result, counts into locals, and reads the rows / verdicts through bound methods; every result goes through the same branches
    _kind = {'cached': 'cached', 'non_text': 'cached', 'refused': 'refused', 'signal_no': 'signalNo', 'broken': 'broken'}
    cnt = {'cached': 0, 'refused': 0, 'signalNo': 0, 'broken': 0}
    nres = nstale = 0
    rows_get, verd_get, kind_get = rows.get, verd.get, _kind.get
    for key in vkeys:
      items_ = memo[key][3]
      nres += len(items_)
      for n, u in items_:
        r = rows_get(u)
        if r is None:
            res['uncached'].setdefault(key, f'[{n}] {u} has no cached page')
            continue
        o, d, ek, t = r
        if _strike_ok and ek and u not in _strong and u not in inv_urls:
            ek = ''
        if t < stale_ms:
            nstale += 1
        cnt[kind_get(o, 'cached')] += 1
        if (o == 'refused' or o == 'signal_no') and not d:
            res['refusedNoReason'].setdefault(key, f'[{n}] {u}: {o} without a recorded reason')
        if o == 'cached':
            v = verd_get((key, n))
            if v is None:
                res['unmatched'].setdefault(key, f'[{n}] {u}: cached page not yet compared with its snippet (run verdicts)')
            elif v[0] == 'mismatch':
                res['mismatch'].setdefault(key, f'[{n}] {u}: page holds {v[1]:.0%} of the snippet')
                if (key, n) not in inv_items:
                    res['mismatchLive'].setdefault(key, f'[{n}] {u}: snippet not on the cached page and the source is still in the evidence')
            if ek:
                res['errorPage'].setdefault(key, f'[{n}] {u}: {ek}')
                if u not in inv_urls:
                    res['errorLive'].setdefault(key, f'[{n}] {u}: {ek} and the source is still in the evidence')
    res['results'] += nres
    res['stale'] += nstale
    for _k in cnt:
        res[_k] += cnt[_k]
    # summaries that still cite a thrown-out source
    for key in sorted(L.visible_grades()):
        row = ldb.execute('SELECT impact_summary, org_summary, qol_summary FROM answers WHERE key = ?', (key,)).fetchone()
        if not row:
            continue
        by_n = dict(memo[key][3]) if key in memo else {}
        nums = set()
        for t in row:
            for g in CITE.findall(t or ''):
                nums |= {int(x) for x in re.findall(r'\d+', g)}
        for n in sorted(nums):
            if (key, n) in inv_items or by_n.get(n) in inv_urls:
                res['cites'].setdefault(key, f'cites [{n}] {by_n.get(n)}, a source thrown out as invalid')
    print(json.dumps(res) if as_json else json.dumps({k: (len(v) if isinstance(v, dict) else v) for k, v in res.items()}))


def main():
    a = sys.argv[1:]
    cmd = a[0] if a else 'status'
    if cmd == 'selftest':      # the polite crawler's behaviour, tested against local test hosts (go green step 1); remembered for an hour while this file is unchanged (the crawl takes 5 s)
        memo = HERE / 'work' / 'crawler_selftest_memo.json'
        stamp = Path(__file__).stat().st_mtime_ns
        try:
            m = json.loads(memo.read_text())
            if m.get('stamp') == stamp and time.time() - m.get('at', 0) < 3600:
                print(json.dumps(dict(m['out'], memo=True)))
                return
        except Exception:
            pass
        out = crawler_selftest()
        try:
            memo.write_text(json.dumps({'stamp': stamp, 'at': time.time(), 'out': out}))
        except OSError:
            pass
        print(json.dumps(out))
        return
    if cmd == 'conc':      # conc THREADS: raw TCP connects to 120 distinct hosts from the cache, THREADS at a time: how many refuse (a machine limit shows up as refusals)
        import socket
        _db = connect()
        _hosts = [r[0] for r in _db.execute("SELECT DISTINCT substr(url, instr(url, '//') + 2, CASE WHEN instr(substr(url, instr(url, '//') + 2), '/') > 0 THEN instr(substr(url, instr(url, '//') + 2), '/') - 1 ELSE 200 END) FROM pages WHERE url LIKE 'https://%' ORDER BY random() LIMIT 120")]
        def _c(h):
            try:
                socket.create_connection((h.split(':')[0], 443), timeout=8).close()
                return 'ok'
            except Exception as e:
                return type(e).__name__ + ':' + str(getattr(e, 'errno', ''))
        with ThreadPoolExecutor(int(a[1])) as _p:
            _r = list(_p.map(_c, _hosts))
        print(json.dumps({'proxies': urllib.request.getproxies()}))
        print(json.dumps({x: _r.count(x) for x in set(_r)}))
        return
    if cmd == 'todocount':      # how many distinct result urls the crawler would still fetch (not cached, or stale)
        _db = connect()
        _have = {u: t for u, t in _db.execute('SELECT url, fetched_at_ms FROM pages')}
        _now = int(time.time() * 1000)
        _t = {u for _, _, u, _, _ in results() if u not in _have or _have[u] < _now - 45 * DAY_MS}
        print(json.dumps({'todo': len(_t), 'hosts': len({urllib.parse.urlsplit(u).netloc for u in _t})}))
        return
    if cmd == 'todotop':      # the hosts with the most uncached urls
        _db = connect()
        _have = {u for (u,) in _db.execute('SELECT url FROM pages')}
        _c = {}
        for _, _, u, _, _ in results():
            if u not in _have:
                h = urllib.parse.urlsplit(u).netloc
                _c[h] = _c.get(h, 0) + 1
        print(json.dumps(sorted(_c.items(), key=lambda x: -x[1])[:12]))
        print(json.dumps({'urls': sum(_c.values()), 'hosts': len(_c)}))
        return
    if cmd == 'unreachable':      # the owner, 2026-11-20 (popup: "record as unreachable after repeated timeouts"): a host whose pages time out on every try, while the fleet's rounds make no progress on it, is recorded as 'unreachable'
        # (a valid site, like a refusal: nothing to compare, nothing to drop). Two probes per host (RETRIES tries each, the polite way: one request at a time per host, robots first); only when every probe timed out are ALL the
        # host's uncached urls stored. A host that answers is left to the normal fetch. Pages are tried again after 45 days (the stale rule). Prints what it recorded.
        _db = connect()
        _have = {u: t for u, t in _db.execute('SELECT url, fetched_at_ms FROM pages')}
        _now = int(time.time() * 1000)
        _todo = {}
        for _, _, _u, _, _ in results():
            if _u not in _have or _have[_u] < _now - 45 * DAY_MS:
                _todo.setdefault(urllib.parse.urlsplit(_u).netloc, set()).add(_u)
        _rec = {}
        for _h, _us in sorted(_todo.items(), key=lambda kv: -len(kv[1])):
            _probes = sorted(_us)[:2]
            _rows = [fetch_one(_u) for _u in _probes]
            if all(_r['outcome'] == 'error' and 'timed out' in (_r['detail'] or '') and 'tries' in (_r['detail'] or '') for _r in _rows):
                _db.executemany('INSERT OR REPLACE INTO pages (url, fetched_at_ms, outcome, detail, status, final_url, title, text, text_len, error_kind, noindex) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                                [(_u, _now, 'unreachable', f'the host timed out on every try ({RETRIES} tries on each of {len(_probes)} probes, and in earlier fleet rounds); tried again after 45 days', None, _u, '', None, 0, '', 0) for _u in _us])
                _db.commit()
                _rec[_h] = len(_us)
        print(json.dumps({'unreachable': _rec, 'urls': sum(_rec.values()), 'hostsChecked': len(_todo)}))
        return
    if cmd == 'probe':      # probe URL ...: fetches each url with fetch_one and prints the outcome (writes nothing)
        for _u in a[1:]:
            _r = fetch_one(_u)
            print(_u, _r['outcome'], _r['status'], _r['detail'][:100])
        return
    if cmd == 'fetch':
        fetch(a)
    elif cmd == 'verdicts':
        verdicts()
    elif cmd in ('audit', 'status'):
        audit('--json' in a)
    elif cmd == 'audit-profile':      # debugging aid (round 25): where the audit spends its time (cProfile, top 22 by own time)
        import cProfile, pstats, io
        _pr = cProfile.Profile()
        _pr.enable()
        audit(False)
        _pr.disable()
        _o = io.StringIO()
        pstats.Stats(_pr, stream=_o).sort_stats('tottime').print_stats(22)
        print(_o.getvalue()[:4500])
    else:
        print(__doc__)



def crawler_selftest():
    """Go green step 1 (the owner, 2026-11-19: tests for the polite crawler: multithreaded, as many hosts at once as possible, respectful of individual hosts). The REAL shard worker (the code `fetch` runs)
    crawls 12 local test hosts (one port each, so one host each) of 4 pages each, one of them forbidding everything in its robots.txt; the test servers record every request. Verifies: (1) multithreaded:
    several hosts are in flight at the same moment (peak at least 10 of the 11 crawlable hosts); (2) as many hosts at once as possible: the crawl of 11 hosts x 4 pages takes about the time of ONE host's
    pages (4-5 s), not 11 times that; (3) respectful of each host: never two requests in flight to one host, at least 1.0 s between two requests to it, robots.txt read before any page, our crawler's name
    as the User-Agent, and no page request to the host whose robots.txt forbids it."""
    import http.server
    import queue
    import tempfile
    stats = {}
    lock = threading.Lock()
    inflight_all = [0, 0]      # now, peak (hosts with a request in flight at once)

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            port = self.server.server_address[1]
            st = stats.setdefault(port, {'starts': [], 'now': 0, 'peak': 0, 'paths': [], 'uas': set()})
            with lock:
                st['starts'].append(time.time())
                st['paths'].append(self.path)
                st['uas'].add(self.headers.get('User-Agent', ''))
                st['now'] += 1
                st['peak'] = max(st['peak'], st['now'])
                inflight_all[0] += 1
                inflight_all[1] = max(inflight_all[1], inflight_all[0])
            time.sleep(0.25 if self.path != '/robots.txt' else 0.05)
            if self.path != '/robots.txt' and port == self.server.reject:      # a host that says go away to every page request
                with lock:      # the request ends the moment its answer is SENT: counted before the send, so a fast client that fires its next request on receipt can never beat the counter on a loaded machine (a measuring race, 2026-11-25: peak 2 with one request at a time)
                    st['now'] -= 1
                    inflight_all[0] -= 1
                self.send_response(403)
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            body = b'User-agent: *\nDisallow: /\n' if (self.path == '/robots.txt' and port == self.server.forbid) else (b'' if self.path == '/robots.txt' else b'<html><title>t</title><body>' + b'word ' * 300 + b'</body></html>')
            code = 404 if (self.path == '/robots.txt' and port != self.server.forbid) else 200
            with lock:      # counted before the answer is sent (see above)
                st['now'] -= 1
                inflight_all[0] -= 1
            self.send_response(code)
            self.send_header('Content-Type', 'text/html' if self.path != '/robots.txt' else 'text/plain')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    servers = []
    for _ in range(13):
        s = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        servers.append(s)
    forbid = servers[0].server_address[1]
    reject = servers[12].server_address[1]
    for s in servers:
        s.forbid = forbid
        s.reject = reject
        threading.Thread(target=s.serve_forever, daemon=True).start()
    ports = [s.server_address[1] for s in servers]
    shard = {f'127.0.0.1:{p}': [f'http://127.0.0.1:{p}/page{i}' for i in range(4)] for p in ports}
    global PATH
    old = PATH
    PATH = Path(tempfile.mkdtemp()) / 'crawler_selftest.db'
    PATH_USED = PATH
    q = queue.Queue()
    t0 = time.time()
    took = 0.0
    try:
        _shard_worker(shard, 12, time.time() + 60, q, None, 0)      # rate 0: the test measures the scheduling (the connection-rate cap is tested by its own constant)
        took = time.time() - t0      # the crawl only (the servers are shut down after the clock stops)
    finally:
        PATH = old
        for s in servers:
            threading.Thread(target=s.shutdown, daemon=True).start()
    crawlable = [p for p in ports if p not in (forbid, reject)]
    rejected_requests = len([x for x in stats.get(reject, {'paths': []})['paths'] if x != '/robots.txt'])
    _c = sqlite3.connect(str(PATH_USED))
    rejected_rows = _c.execute("SELECT COUNT(*) FROM pages WHERE outcome = 'refused' AND detail LIKE 'host rejected our crawler%' AND url LIKE ?", (f'http://127.0.0.1:{reject}/%',)).fetchone()[0]
    _c.close()
    gaps = []
    max_now = 0
    robots_first = True
    for p in crawlable:
        st = stats.get(p, {'starts': [], 'now': 0, 'peak': 0, 'paths': []})
        page_starts = [t for t, path in zip(st['starts'], st['paths']) if path != '/robots.txt']
        gaps += [b - a for a, b in zip(page_starts, page_starts[1:])]
        max_now = max(max_now, st['peak'])
        robots_first &= bool(st['paths']) and st['paths'][0] == '/robots.txt'
    forbidden_pages = [x for x in stats.get(forbid, {'paths': []})['paths'] if x != '/robots.txt']
    uas = set().union(*[stats.get(p, {'uas': set()})['uas'] for p in ports])
    pages_done = sum(len([x for x in stats.get(p, {'paths': []})['paths'] if x != '/robots.txt']) for p in crawlable)
    spans = {p: [round(t - t0, 1) for t in stats.get(p, {'starts': []})['starts']] for p in crawlable[:2]}
    return {'hostsAtOnce': inflight_all[1], 'spans': spans, 'crawlableHosts': len(crawlable), 'seconds': round(took, 1), 'pagesFetched': pages_done, 'minGapSeconds': round(min(gaps), 2) if gaps else None,
            'maxInFlightOnOneHost': max_now, 'robotsFirst': robots_first, 'forbiddenHostPageRequests': len(forbidden_pages), 'rejectingHostRequests': rejected_requests, 'rejectingHostPagesRecorded': rejected_rows, 'userAgents': sorted(uas)}


if __name__ == '__main__':
    main()
