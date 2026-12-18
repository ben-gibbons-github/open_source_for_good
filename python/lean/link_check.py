"""Reads the links the published summaries cite (the owner, 2026-11-07: "no cited link is dead"), politely, and records the result in the same
table the server's link checker uses (summary_link_checks: url, checked_at_ms, outcome, failures, detail), so `npm run green` sees both.

    python3 python/lean/link_check.py [--limit N] [--workers 6] [--stale-days 45] [--scope results]   # unchecked or stale cited links of rubric-graded employers; `--scope results` reads EVERY stored search result of theirs, not just the cited ones (the owner, 2026-11-12); then `python3 python/lean/source_validity.py sync`

Polite: our crawler's name (JobSearchForGoodBot), robots.txt checked per host (a disallow or a 401/403/429 leaves the link `unverified`, never dead),
one request at a time per host with a pause between, a 15 s timeout, GET without keeping the body. Dead (`broken`) = 404 or 410, or unreachable
on three separate days (failures counts the days, as SummaryLinkCheck.ts does). Redirects are followed; a redirect to the site's front page
counts as gone.
"""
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
UA = 'JobSearchForGoodBot/1.0 (+https://jobsearchforgood.com/sources)'
DAY_MS = 86_400_000
_robots, _host_lock, _host_last = {}, {}, {}
_glock = threading.Lock()


def connect():
    db = sqlite3.connect(DB, timeout=120)
    db.execute('PRAGMA busy_timeout=120000')
    return db


def allowed(url, timeout=10):
    p = urllib.parse.urlsplit(url)
    host = p.scheme + '://' + p.netloc
    with _glock:
        rp = _robots.get(host)
    if rp is None:
        rp = urllib.robotparser.RobotFileParser()
        try:
            req = urllib.request.Request(host + '/robots.txt', headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                rp.parse(r.read().decode('utf-8', 'replace').splitlines())
        except urllib.error.HTTPError as e:
            rp.parse([]) if e.code in (404, 410) else rp.disallow_all.__class__  # no robots file: allowed; other errors: treated below
            if e.code not in (404, 410):
                rp.parse(['User-agent: *', 'Disallow: /'])
        except Exception:
            rp.parse([])
        with _glock:
            _robots[host] = rp
    return rp.can_fetch(UA, url)


def read(url, timeout=15):
    """(outcome, detail). ok | broken | unverified | error"""
    if not allowed(url, min(timeout, 10)):
        return 'unverified', 'robots.txt does not allow our crawler'
    host = urllib.parse.urlsplit(url).netloc
    with _glock:
        lock = _host_lock.setdefault(host, threading.Lock())
    with lock:
        wait = _host_last.get(host, 0) + 1.0 - time.time()
        if wait > 0:
            time.sleep(wait)
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'text/html,*/*;q=0.5'})
            try:
                _r = urllib.request.urlopen(req, timeout=timeout)
            except (TimeoutError, urllib.error.URLError, OSError) as _te:
                # errors OUR side can induce (the owner's 2026-11-28 audit of incorrectly induced errors): a read that timed out while this machine was busy is tried once more with a longer timeout
                if 'timed out' not in str(_te):
                    raise
                _r = urllib.request.urlopen(req, timeout=timeout * 2)
            with _r as r:
                final = r.geturl()
                r.read(2048)
                code = r.status
            a, b = urllib.parse.urlsplit(url), urllib.parse.urlsplit(final)
            if b.fragment and len(b.fragment) > 2:      # an app route on the same site (gleif.org/lei/X -> search.gleif.org/#/record/X), not a front page
                return 'ok', str(code)
            if any(h in b.netloc.lower() for h in ('perfdrive', 'captcha', 'challenge', 'datadome', 'cloudflare', 'akamai', 'incapsula', 'imperva', 'perimeterx')) or '__redirected' in (b.query or ''):
                return 'unverified', 'a bot-protection challenge answered our crawler'
            if b.path in ('', '/') and a.path not in ('', '/'):
                return 'broken', 'redirects to the site front page'
            return ('ok', str(code)) if code < 400 else ('error', str(code))
        except ValueError as e:      # a url urllib cannot parse (a "user:@host" login, a bad port, control characters) is OUR parsing limit, never the site being dead
            return 'unverified', f'our reader cannot parse this url: {str(e)[:80]}'
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):      # a redirect loop (urllib gives up) says nothing about the page
                return 'unverified', f'HTTP {e.code}: redirects without end'
            if e.code in (404, 410):
                return 'broken', f'HTTP {e.code}'
            if e.code in (401, 403, 429):
                return 'unverified', f'HTTP {e.code}: the site refuses our crawler'
            return 'error', f'HTTP {e.code}'
        except Exception as e:
            return 'error', str(e)[:120]
        finally:
            _host_last[host] = time.time()


def cited_urls(db, stale_before_ms, every_result=False):
    G = json.loads((ROOT / 'server' / 'cache' / 'rubric_grades.json').read_text())['grades']
    CITE = re.compile(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]')
    have = {u: (c, f) for u, c, f in db.execute('SELECT url, checked_at_ms, failures FROM summary_link_checks')}
    out = {}
    for k, a, i, q, cj in db.execute('SELECT c.employer_key, c.ai_summary, c.ai_impact_summary, c.employee_qol_summary, e.sources_json FROM scraped_employer_cache c JOIN employer_citations e ON e.employer_key = c.employer_key'):
        if k not in G or not cj:
            continue
        src = {int(x['n']): x.get('url') for x in json.loads(cj)}
        nums = set()
        for t in (a, i, q):
            for g in CITE.findall(t or ''):
                nums |= {int(x) for x in re.findall(r'\d+', g)}
        if every_result:
            nums = set(src)
        for n in nums:
            u = src.get(n)
            if u and u.startswith('http') and (u not in have or have[u][0] < stale_before_ms):
                out[u] = k
    return out


def main():
    a = sys.argv[1:]
    limit = int(a[a.index('--limit') + 1]) if '--limit' in a else 2000
    workers = int(a[a.index('--workers') + 1]) if '--workers' in a else 6
    stale = int(a[a.index('--stale-days') + 1]) if '--stale-days' in a else 45
    db = connect()
    now = int(time.time() * 1000)
    todo = list(cited_urls(db, now - stale * DAY_MS, every_result=(a[a.index('--scope') + 1] == 'results') if '--scope' in a else False))
    if '--recheck-broken' in a:
        # three-strikes rule (the owner, 2026-11-28): a link counts as broken only after 3 separate checks, so re-read the broken ones (checked over 10 minutes ago)
        todo = [u for (u,) in db.execute("SELECT url FROM summary_link_checks WHERE outcome = 'broken' AND checked_at_ms < ?", (now - 600000,))]
        try:      # a link that already has its three strikes is disqualified: reading it again changes nothing, so only the ones still short of three are re-read
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import lean_db as _L
            _done = {u[len('link:'):] for (u,) in _L.connect().execute("SELECT url FROM source_strikes WHERE url LIKE 'link:%' AND strikes >= 3")}
            todo = [u for u in todo if u not in _done]
        except Exception:
            pass
    # spread over hosts: interleave by host so one site is not hit back to back
    byhost = {}
    for u in todo:
        byhost.setdefault(urllib.parse.urlsplit(u).netloc, []).append(u)
    order = []
    while byhost and len(order) < limit:
        for h in list(byhost):
            order.append(byhost[h].pop())
            if not byhost[h]:
                del byhost[h]
    order = order[:limit]
    counts = {}

    def one(u):
        outcome, detail = read(u)
        return u, outcome, detail

    with ThreadPoolExecutor(workers) as pool:
        for u, outcome, detail in pool.map(one, order):
            prev = db.execute('SELECT failures, checked_at_ms FROM summary_link_checks WHERE url = ?', (u,)).fetchone()
            failures = 0
            if outcome == 'error':
                failures = (prev[0] + 1) if prev and now - prev[1] >= DAY_MS else (prev[0] if prev else 1)
                if failures >= 3:
                    outcome, detail = 'broken', f'unreachable on {failures} days: {detail}'
            db.execute('INSERT OR REPLACE INTO summary_link_checks (url, checked_at_ms, outcome, failures, detail) VALUES (?,?,?,?,?)', (u, int(time.time() * 1000), outcome, failures, detail))
            counts[outcome] = counts.get(outcome, 0) + 1
            db.commit()      # one row per transaction: a slow host pacing the reads must never keep the shared database's write lock for minutes (it held up every writer: go green 'the daemon is always fast', 2026-11-28)
    db.commit()
    print(json.dumps({'read': len(order), 'remainingUnread': max(0, len(todo) - len(order)), 'outcomes': counts}))


if __name__ == '__main__':
    main()
