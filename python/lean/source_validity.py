"""Search-result links that are gone or no longer match what the search returned (the owner, 2026-11-12: "we need something that validates the data of any page we're going
to reference ... a 404 ... automated check that checks that source, throws it out, and removes it from the search results as invalid ... a 'server go green' check that validates
the search results links as healthy and current with the search snippets we received").

The reading itself is already done by two readers that fill one table, summary_link_checks (server/cache/scraped_jobs.sqlite): the server's SummaryLinkCheck.ts (404/410, a not-found
page, a redirect to the front page, unreachable on three days = `broken`; a full page that no longer holds the snippet's and title's words = `changed`) and python/lean/link_check.py
(our crawler's name, robots.txt, one request at a time per host; `--scope results` reads EVERY stored search result of the graded employers, not just the cited ones). A site that
refuses our crawler stays `unverified`: never invalid, reported as unread.

    python3 python/lean/source_validity.py sync         # copy every broken/changed link into lean.sqlite `invalid_sources` (the evidence readers skip these)
    python3 python/lean/source_validity.py audit [--json]   # the green check: every stored result of the visible employers, valid or not, and what still cites an invalid one
    python3 python/lean/source_validity.py status

An invalid source is THROWN OUT of the evidence: python/rubric/evidence.py items() skips it (its [n] stays unused, so no other citation moves), so graders, writers and checkers never see it,
and a summary sentence that still cites it is a `dead` sentence for cleanup.py (the writers cite a live source or delete the sentence). The audit fails while an invalid source is in the
evidence a grader sees, while a visible summary cites one, or while a broken/changed link is not yet in `invalid_sources` (run `sync`).
"""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L  # noqa: E402

DDL = 'CREATE TABLE IF NOT EXISTS invalid_sources (url TEXT PRIMARY KEY, outcome TEXT NOT NULL, detail TEXT, checked_at_ms INTEGER, synced_at REAL NOT NULL)'
CITE = re.compile(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]')
BAD = ('broken', 'changed')
STRIKES_NEEDED = 3      # the owner, 2026-11-27: a source must be marked problematic 3 times (three separate checks) before it is disqualified
STRIKE_DDL = 'CREATE TABLE IF NOT EXISTS source_strikes (url TEXT PRIMARY KEY, strikes INTEGER NOT NULL, last_ms INTEGER NOT NULL, detail TEXT)'


def confirm(db, candidates, ns='link:'):
    """{url: (checked_at_ms, detail)} of the sources a check found problematic -> the set of urls with STRIKES_NEEDED strikes. One strike per NEW check (its time is later than the last strike's); a url no check flags any more loses its strikes. A first sighting of 'unreachable on N days' starts at N strikes (three failed days are three checks)."""
    db.execute(STRIKE_DDL)
    have = {u[len(ns):]: (n, t) for u, n, t in db.execute('SELECT url, strikes, last_ms FROM source_strikes WHERE url LIKE ?', (ns + '%',))}      # one namespace per check family (link: the link check, cache: the cached page)
    out, rows = set(), []
    for u, (ts, detail) in candidates.items():
        n, last = have.get(u, (0, -1))
        if u not in have:
            m = re.match(r'unreachable on (\d+) days', detail or '')
            n = min(STRIKES_NEEDED, int(m.group(1))) if m else 1
        elif (ts or 0) > last:
            n += 1
        rows.append((ns + u, n, max(ts or 0, last), (detail or '')[:200]))
        if n >= STRIKES_NEEDED:
            out.add(u)
    db.executemany('INSERT OR REPLACE INTO source_strikes (url, strikes, last_ms, detail) VALUES (?,?,?,?)', rows)
    gone = [u for u in have if u not in candidates]
    db.executemany('DELETE FROM source_strikes WHERE url = ?', [(ns + u,) for u in gone])
    return out

# Wikipedia mirrors and scrapers (the owner, 2026-11-20 popup: "treat the hosts as invalid sources"): sites that republish Wikipedia's text on another domain. A summary sentence that cites one reads as the employer's own site
# or as Wikipedia itself, and it is neither, so their results are invalid sources like a dead link (outcome 'mirror'): the evidence drops them and the pull of dead sentences removes the sentences that cite one.
# Institutional wikis (wiki.ubc.ca, wiki.unmc.edu ...) are real sources and are NOT listed.
MIRROR_EXPLICIT = {'lydiaa.bnb.dweb3.wtf', 'wiki.seekkey.tech', 'wiki.ryanmichaelcurry.com', 'wiki.chogus.org', 'wiki.louhefner.org', 'wiki.tyfsadik.org', 'wiki.smallrat.net', 'wiki.arcsnet.dev', 'wiki.bitter.house',
                   'wiki.jamain.dev', 'wiki.cyberandi.synology.me', 'wikiwand.com', 'wikimili.com', 'alchetron.com', 'dbpedia.org'}
MIRROR_PATTERN = re.compile(r'^wikipedia\.(?!org$)[a-z0-9-]+(?:\.[a-z0-9-]+)+$|\.dweb3?\.', re.I)      # wikipedia.<another domain> (wikipedia.thedupacs.net), and the dweb gateways


def is_mirror_host(host):
    h = (host or '').lower().removeprefix('www.')
    return h in MIRROR_EXPLICIT or bool(MIRROR_PATTERN.search(h))


def mirror_urls(db):
    """Every stored search-result url whose host is a Wikipedia mirror (lean `sources`; a LIKE pre-filter keeps it to the rows that can hold one)."""
    import hashlib
    # 2026-12-04 (optimizer, speed only): the LIKE scan reads 1.5 GB of results (~7 CPU s every sync). Cached by a fingerprint of the table (row count, max rowid, total length) and of the host rules; same answer while nothing changed.
    fp = hashlib.sha1(repr((db.execute("SELECT count(*), max(rowid), sum(length(results)) FROM sources").fetchone(), sorted(MIRROR_EXPLICIT), MIRROR_PATTERN.pattern)).encode()).hexdigest()
    db.execute("CREATE TABLE IF NOT EXISTS mirror_cache (id INTEGER PRIMARY KEY CHECK (id = 1), fp TEXT, urls TEXT)")
    _c = db.execute("SELECT fp, urls FROM mirror_cache WHERE id = 1").fetchone()
    if _c and _c[0] == fp:
        return set(json.loads(_c[1]))
    from urllib.parse import urlparse
    likes = ['%' + h + '%' for h in sorted(MIRROR_EXPLICIT)] + ['%//wikipedia.%', '%dweb%']
    out = set()
    for (res,) in db.execute('SELECT results FROM sources WHERE ' + ' OR '.join('results LIKE ?' for _ in likes), likes):
        try:
            items = json.loads(res)
        except ValueError:
            continue
        for x in items:
            u = str((x or {}).get('url') or '') if isinstance(x, dict) else ''
            if u.startswith('http') and is_mirror_host(urlparse(u).hostname):
                out.add(u)
    db.execute("INSERT OR REPLACE INTO mirror_cache (id, fp, urls) VALUES (1, ?, ?)", (fp, json.dumps(sorted(out))))
    db.commit()
    return out


def checks():
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    try:
        return {u: (o, d, t) for u, o, d, t in s.execute('SELECT url, outcome, detail, checked_at_ms FROM summary_link_checks')}
    finally:
        s.close()


def sync():
    c = checks()
    db = L.connect()
    db.execute(DDL)
    prev = {u for (u,) in db.execute("SELECT url FROM invalid_sources WHERE outcome IN ('broken', 'changed', 'mirror')")}
    bad = {u: v for u, v in c.items() if v[0] in BAD}
    _ok = confirm(db, {u: (v[2], v[1]) for u, v in bad.items()})      # three strikes before a link is invalid
    bad = {u: v for u, v in bad.items() if u in _ok}
    mirrors = mirror_urls(db)
    old_at = dict(db.execute('SELECT url, synced_at FROM invalid_sources'))      # EVERY outcome: the cached-page check holds some of the same urls as page_gone, and each takeover re-stamped them
    db.execute("DELETE FROM invalid_sources WHERE outcome IN ('broken', 'changed', 'mirror')")
    now = time.time()
    # 2026-12-01 (the owner: optimize CPU usage): a row that stays invalid KEEPS its synced_at. Every audit's cache key holds max(synced_at) (chunkmemo.epoch): re-stamping all 36,000 rows on every sync (every 15 minutes) made every chunk of every audit miss (296 of 296, 100-230 s each) although nothing had changed.
    _at = lambda u, outcome: old_at.get(u, now)
    db.executemany('INSERT OR REPLACE INTO invalid_sources (url, outcome, detail, checked_at_ms, synced_at) VALUES (?,?,?,?,?)', [(u, v[0], (v[1] or '')[:300], v[2], _at(u, v[0])) for u, v in bad.items()])
    db.executemany("INSERT OR IGNORE INTO invalid_sources (url, outcome, detail, checked_at_ms, synced_at) VALUES (?,'mirror','a Wikipedia mirror, not the employer or Wikipedia',0,?)", [(u, _at(u, 'mirror')) for u in mirrors if u not in bad])
    db.commit()
    try:      # as soon as a link is detected dead (the owner, 2026-11-18): its judgements become not-a-match, lowest importance
        newly = [u for u in list(bad) + list(mirrors) if u not in prev]
        marked = mark_dead(newly) if newly else 0
    except Exception:
        marked = -1
    print(json.dumps({'mirror': len(mirrors), 'invalidSources': len(bad), 'broken': sum(1 for v in bad.values() if v[0] == 'broken'), 'changed': sum(1 for v in bad.values() if v[0] == 'changed')}))


def pairs_from_rows(rows, urls):
    """[(key, n)] of the stored search results whose url is one of `urls`: rows are (key, json list of results) from the lean tables."""
    urls = set(urls)
    out = []
    for key, blob in rows:
        try:
            items = json.loads(blob) if blob else []
        except Exception:
            continue
        for x in items:
            if isinstance(x, dict) and str(x.get('url') or '') in urls:
                out.append((key, int(x.get('n') or 0)))
    return out


def dead_pairs(db, urls):
    """(key, n) of every lean search result with one of these (dead) urls. Few urls: a LIKE look-up of each; many: one scan of the lean tables."""
    urls = list(urls)
    rows = []
    if len(urls) <= 30:
        # 2026-12-04 (optimizer, speed only): ONE streamed pass over each table with a substring pre-filter (the raw url, its JSON-escaped form, and the "\/" form) instead of one LIKE scan per url over 1.5 GB (8 urls took 15 s);
        # a row is parsed only when it holds a needle, and pairs_from_rows still matches the url exactly, so the pairs are the same (checked 2026-12-04 on 8 live urls: 8 pairs both ways).
        needles = set()
        for u in urls:
            e = json.dumps(u)[1:-1]
            needles.update((u, e, e.replace('/', '\\/')))
        needles = tuple(needles)
        for tbl, col in (('answers', 'sources'), ('sources', 'results')):
            for key, blob in db.execute(f'SELECT key, {col} FROM {tbl} WHERE {col} IS NOT NULL'):
                if isinstance(blob, (bytes, bytearray)):
                    blob = bytes(blob).decode('utf-8', 'replace')
                if isinstance(blob, str) and any(n_ in blob for n_ in needles):
                    rows.append((key, blob))
    else:
        rows = db.execute("SELECT key, sources FROM answers WHERE sources IS NOT NULL AND sources != ''").fetchall() + db.execute("SELECT key, results FROM sources WHERE results IS NOT NULL AND results != ''").fetchall()
    return sorted(set(pairs_from_rows(rows, urls)))


def mark_dead(urls):
    """The owner, 2026-11-18: "if a link goes dead, it should be marked as the lowest rating and a NO for not relevant as soon as we detect that it is dead": every judgement of a dead source becomes not a match with importance 1 (item_judge.mark_dead)."""
    import item_judge as IJ
    db = L.connect()
    pairs = dead_pairs(db, urls)
    return IJ.mark_dead(pairs)


def raw_items(db, key):
    row = db.execute('SELECT sources FROM answers WHERE key = ?', (key,)).fetchone()
    out = json.loads(row[0]) if row and row[0] else []
    if not out:
        row = db.execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
        out = json.loads(row[0]) if row and row[0] else []
    return [x for x in out if isinstance(x, dict)]


_SVG = {}


def _sv_part(keys_part):
    """The per-employer judgement of audit() for a share of the employers (a worker process): (results, read, invalid, in_evidence, cited, unsynced, not_relevant)."""
    import evidence as E  # noqa: E402
    c, flagged, norel = _SVG['c'], _SVG['flagged'], _SVG['norel']
    db = L.connect()
    results = read = invalid = 0
    in_evidence, cited, unsynced, not_relevant = {}, {}, {}, {}
    for key in keys_part:
        items = raw_items(db, key)
        by_n = {int(x.get('n') or 0): str(x.get('url') or '') for x in items}
        kept_urls = None      # optimize go green (2026-11-20): the evidence is read only when this employer has a flagged result (E.items parses and filters every stored source: it was read twice per employer, 29,000 employers)      # an invalid source is in the evidence when its URL is (a stored result list can repeat a number for different URLs: the number alone matches the wrong source)
        for n, u in by_n.items():
            if not u.startswith('http'):
                continue
            results += 1
            o = (c.get(u) or ('', '', 0))[0]
            if o and o != 'unverified':
                read += 1
            if o in BAD:
                invalid += 1
                if u not in flagged:
                    unsynced.setdefault(key, f'[{n}] {u} is {o} but is not in invalid_sources (run sync)')
                if kept_urls is None:
                    kept_urls = {str(x.get('url') or '') for x in E.items(key)}
                if u in kept_urls:
                    in_evidence.setdefault(key, f'[{n}] {u} ({o}) is still in the evidence a grader sees')
        row = db.execute('SELECT impact_summary, org_summary, qol_summary FROM answers WHERE key = ?', (key,)).fetchone()
        if row:
            nums = set()
            for t in row:
                for g in CITE.findall(t or ''):
                    nums |= {int(x) for x in re.findall(r'\d+', g)}
            for n in sorted(nums):
                u = by_n.get(n, '')
                if (c.get(u) or ('',))[0] in BAD:
                    cited.setdefault(key, f'cites [{n}] {u} ({c[u][0]})')
                if (key, n) in norel:
                    not_relevant.setdefault(key, f'cites [{n}] {u}, which the judge rated relevant: no')
    return results, read, invalid, in_evidence, cited, unsynced, not_relevant


def audit(as_json):
    import evidence as E  # noqa: E402
    E._invalid['loaded'] = 0.0      # the audit must see the invalid_sources a sync wrote a moment ago (the evidence module reloads them at most once a minute, so a forked audit could hold a stale set: go green step 3, 2026-11-18)
    c = checks()
    db = L.connect()
    db.execute(DDL)
    flagged = {u for (u,) in db.execute('SELECT url FROM invalid_sources')}
    try:      # the three-strikes rule (the owner, 2026-11-27): a link a check marked broken or changed is INVALID only once it has its strikes (or is already in invalid_sources); until then it is pending, never flagged here
        db.execute(STRIKE_DDL)
        _strong = {u[len('link:'):] for (u,) in db.execute("SELECT url FROM source_strikes WHERE url LIKE 'link:%' AND strikes >= ?", (STRIKES_NEEDED,))}
        c = {u: (v if (v[0] not in BAD or u in _strong or u in flagged) else ('pending', v[1], v[2])) for u, v in c.items()}
    except Exception:
        pass
    keys = set(L.visible_grades())
    results = read = invalid = 0
    in_evidence, cited, unsynced, not_relevant = {}, {}, {}, {}
    try:      # the sources the shared judge rated "relevant: no" (match NO) under the latest rubric: no summary sentence may cite one (the owner, 2026-11-18)
        import judge_rubric as _JRv
        norel = {(k, int(n)) for k, n in db.execute('SELECT key, n FROM item_ratings WHERE match = 0 AND rhash = ?', (_JRv.hash12(),))}
    except Exception:
        norel = set()
    # optimize go green (2026-11-25): the same per-employer judgement (_sv_part) in forked worker processes: the link checks, flagged set and judge verdicts are inherited, never re-read, and the
    # employers are disjoint between workers, so the merged result equals the serial loop's
    global _SVG
    _SVG = {'c': c, 'flagged': flagged, 'norel': norel}
    import multiprocessing as _mp
    import os as _os
    nproc = max(1, min(6, (_os.cpu_count() or 4) - 2))
    ordered = sorted(keys)
    parts = [ordered[i::nproc * 4] for i in range(nproc * 4)]
    with _mp.get_context('fork').Pool(nproc) as pool:
        outs = pool.map(_sv_part, parts)
    for r_, rd_, inv_, ie_, ci_, un_, nr_ in outs:
        results += r_
        read += rd_
        invalid += inv_
        in_evidence.update(ie_)
        cited.update(ci_)
        unsynced.update(un_)
        not_relevant.update(nr_)
    res = {'employers': len(keys), 'results': results, 'read': read, 'invalid': invalid, 'inEvidence': in_evidence, 'cited': cited, 'unsynced': unsynced, 'notRelevant': not_relevant}
    if as_json:
        print(json.dumps(res))
    else:
        print(json.dumps({k: (v if not isinstance(v, dict) else len(v)) for k, v in res.items()}))
        for name in ('inEvidence', 'cited', 'unsynced', 'notRelevant'):
            for k, why in list(res[name].items())[:5]:
                print(f'  {name} {k}: {why}')


def main():
    a = sys.argv[1:]
    cmd = a[0] if a else 'status'
    if cmd == 'sync':
        sync()
    elif cmd == 'markdead':      # one-off backfill: every source already known dead (invalid_sources)
        print(json.dumps({'marked': mark_dead([u for (u,) in L.connect().execute("SELECT url FROM invalid_sources WHERE outcome IN ('broken', 'changed')")])}))
    elif cmd in ('audit', 'status'):
        audit('--json' in a)
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
