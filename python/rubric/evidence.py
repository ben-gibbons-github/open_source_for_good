"""The search evidence a rubric grader must have seen (the owner, 2026-11-11: "when rubric scoring an employer, the rubric score agent has seen all the search evidence, not just
the summaries ... a hard requirement of all rubric scoring for any reason").

Every grading sheet (claim, re-check, a summary writer's own grade) carries ALL of an employer's stored search evidence (its sources with their excerpts) and ends the employer's
block with an EVIDENCE RECEIPT: an HMAC over the employer, the evidence's hash and the number of sources. A grade line is stored only when it echoes that receipt, says how many
sources it saw (`evidence_seen`) and names the sources it relied on (`cited`: at least two when the employer has two). The grade row keeps all of it; `npm run green` asserts that every
visible employer's grade carries a receipt that still matches the evidence now, and `stale` treats a grade without one as stale, so it is regraded from a sheet.

    python3 python/rubric/evidence.py KEY            # prints the evidence block and the receipt
"""
import hashlib
import hmac
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

SUMMARIES_ONLY = True      # the owner, 2026-12-13 (rubric 1.8.0: "for this new grading rubric, the new rule is: don't show the evidence, only the summaries. This should make the grading much faster"):
#                           a grading sheet carries the employer's three summaries and the code-computed review-site rating line, no search evidence and no receipt, and no grade needs evidence proof.
#                           This replaces the 2026-11-11 rule above for every grade of rubric 1.8.0 and later. Set False only on the owner's word.

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LEAN = Path(os.environ.get('LEAN_DB') or ROOT / 'python' / 'lean' / 'lean.sqlite')
SECRET_FILE = HERE / 'evidence_secret.key'       # git-ignored; created once


def _secret():
    if not SECRET_FILE.exists():
        SECRET_FILE.write_text(os.urandom(32).hex())
    return SECRET_FILE.read_text().strip().encode()


_invalid = {'at': 0.0, 'urls': frozenset()}


def invalid_urls():
    """Links read as gone (`broken`) or no longer matching what search returned (`changed`): python/lean/source_validity.py sync (the owner, 2026-11-12). Their sources are thrown out of the evidence."""
    try:
        m = LEAN.stat().st_mtime
    except OSError:
        return frozenset()
    if m != _invalid['at'] and time.time() - _invalid.get('loaded', 0.0) > 60:      # reload at most once a minute (2026-11-15: the writers change the file's mtime constantly, so every call per employer reloaded the whole table)
        try:
            c = sqlite3.connect(f'file:{LEAN}?mode=ro', uri=True, timeout=60)
            _invalid['urls'] = frozenset(u for (u,) in c.execute('SELECT url FROM invalid_sources'))
            c.close()
        except Exception:
            _invalid['urls'] = frozenset()
        _invalid['at'] = m
        _invalid['loaded'] = time.time()
    return _invalid['urls']


def invalid_items(key):
    """Source numbers of THIS employer whose cached page no longer holds the snippet search returned (source_cache.py verdicts)."""
    try:      # speed only (optimize go green, 2026-12-03): the process's one shared read-only connection (as raw_items), not a new connection per employer: 0.42 ms of the 0.59 ms an items() call took, repeated by every audit for every employer
        c = _lean_conn()
        return {n for (n,) in c.execute('SELECT n FROM invalid_items WHERE key = ?', (key,)).fetchall()}
    except Exception:
        _ldb.clear()
        return set()


SERVER_DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
SERVER_EXCERPT = 400          # older-pipeline sources are ~111 per employer: their excerpts are trimmed to this many characters (the owner, 2026-11-13: graders see ALL of them)
_sdb = {}
_raw_cache = {}
_ldb = {}


def _server_conn():
    pid = os.getpid()
    if _sdb.get('pid') != pid:
        _sdb.clear()
        _sdb['pid'] = pid
        _sdb['c'] = sqlite3.connect(f'file:{SERVER_DB}?mode=ro', uri=True, timeout=60, check_same_thread=False)
    return _sdb['c']


def _lean_conn():
    """One read-only connection to the lean database per process (2026-11-16, optimisation: raw_items opened and closed a connection for every employer, 40,000 times in each audit that reads evidence)."""
    pid = os.getpid()
    if _ldb.get('pid') != pid or time.time() - _ldb.get('born', 0.0) > 30:      # renewed every 30 s: a long-lived read connection can pin an old snapshot of the lean database (a cursor left open), and the writers' claims inside the daemon then saw no judged results while go green's forked audits saw them (2026-11-18)
        _ldb.clear()
        _ldb['pid'] = pid
        _ldb['born'] = time.time()
        _ldb['c'] = sqlite3.connect(f'file:{LEAN}?mode=ro', uri=True, timeout=60, check_same_thread=False)
        _ldb['c'].execute('PRAGMA mmap_size=1073741824')      # optimize go green (2026-11-19, idea 5): memory-mapped reads and a bigger cache for the evidence reader (a read-only connection)
        _ldb['c'].execute('PRAGMA cache_size=-32768')
    return _ldb['c']


def server_sources(key):
    """The older pipelines keep an employer's sources in the server database: employer_citations.sources_json, else the scorecard JSON (the same resolver as factcheck.sources_of), about 111
    sources an employer with excerpts. Excerpts are trimmed to SERVER_EXCERPT characters."""
    try:
        c = _server_conn()
        r = c.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone()
        out = json.loads(r[0]) if r and r[0] else []
        if not out:
            j = c.execute('SELECT scorecard_json FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            out = (json.loads(j[0]).get('sources', []) if j and j[0] else [])
    except Exception:
        return []
    keep = ('n', 'url', 'title', 'domain', 'date', 'excerpt', 'passage')
    res = []
    for x in out:
        if not isinstance(x, dict):
            continue
        y = {k: x.get(k) for k in keep if x.get(k) is not None}
        for f in ('excerpt', 'passage'):
            if isinstance(y.get(f), str) and len(y[f]) > SERVER_EXCERPT:
                y[f] = y[f][:SERVER_EXCERPT]
        res.append(y)
    return res


def raw_items(key):
    """Every stored source of the employer before invalid ones are removed: the lean answer's own sources, else the lean stored results, else the older pipelines' (server database)."""
    import time as _t
    hit = _raw_cache.get(key)
    if hit and _t.time() - hit[0] < 5:
        return hit[1]
    try:
        c = _lean_conn()
        row = c.execute('SELECT sources FROM answers WHERE key = ?', (key,)).fetchone()
        out = json.loads(row[0]) if row and row[0] else []
        if not out:
            row = c.execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
            out = json.loads(row[0]) if row and row[0] else []
    except Exception as _e_raw:
        _log_read_error('raw_items', _e_raw)
        out = []
        _ldb.clear()      # a failed read drops the shared connection: the next call reconnects, as every call did before
    if not out:
        out = server_sources(key)
    if len(_raw_cache) > 64:
        _raw_cache.clear()
    _raw_cache[key] = (_t.time(), out)
    return out


def items(key):
    """Every VALID stored source of the employer (raw_items minus the invalid ones). A source whose link is dead or no longer matches its snippet (`invalid_sources`) is thrown out; its [n]
    stays unused so no other citation moves."""
    out = raw_items(key)
    bad = invalid_urls()
    badn = invalid_items(key)
    return sorted((x for x in out if isinstance(x, dict) and str(x.get('url') or '') not in bad and int(x.get('n') or 0) not in badn), key=lambda x: int(x.get('n') or 0))


def _log_read_error(where, error):
    """A failed lean read is never silent (2026-11-18: an evidence read that failed inside the daemon looked like \"no evidence\" and the writers' claims found nothing): the first errors of a process are appended to python/lean/work/evidence_errors.log."""
    try:
        n = _ldb.get('errs', 0)
        if n < 30:
            _ldb['errs'] = n + 1
            with open(Path(__file__).resolve().parents[1] / 'lean' / 'work' / 'evidence_errors.log', 'a') as f:
                f.write(f'{time.strftime("%H:%M:%S")} pid {os.getpid()} {where}: {type(error).__name__}: {error}\n')
    except Exception:
        pass


def relevant_items(key):
    """items(key) limited to the search results the shared judge rated match YES (not "relevant: no", and never an unjudged result) (match NO: about another employer, or a dead link) under the latest rubric. Every COVERAGE check (what a summary must state: ratings, financial statements, negative articles, serious matters, staff findings, impact items) and the review-site anchor read this, never items(): a test may never force a summary to carry something about the wrong employer (the owner, 2026-11-18). The graders keep items() (they see ALL the evidence)."""
    base = items(key)
    try:      # the owner, 2026-11-18: "they should only flag missing facts if those facts come from sources that are marked as employer matching = yes": ONLY the results the judge rated match YES under the latest rubric (a result never judged, or judged not a match, is never required)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lean'))
        import judge_rubric as JR
        yes = {int(n) for (n,) in _lean_conn().execute('SELECT n FROM item_ratings WHERE key = ? AND match = 1 AND rhash = ?', (key, JR.hash12()))}
    except Exception as _e_rel:
        _log_read_error('relevant_items', _e_rel)
        return []
    return [x for x in base if int(x.get('n') or 0) in yes]


def lean_items(key):
    """The VALID stored LEAN search results of the employer: the lean answer's own sources, else the lean stored results, never the older pipelines' (the owner, 2026-11-18, popup: the judge covers the lean search
    results only). Same numbering as items(); an employer with no lean results has none."""
    try:
        c = _lean_conn()
        row = c.execute('SELECT sources FROM answers WHERE key = ?', (key,)).fetchone()
        out = json.loads(row[0]) if row and row[0] else []
        if not out:
            row = c.execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
            out = json.loads(row[0]) if row and row[0] else []
    except Exception:
        out = []
        _ldb.clear()
    bad = invalid_urls()
    badn = invalid_items(key)
    return sorted((x for x in out if isinstance(x, dict) and str(x.get('url') or '') not in bad and int(x.get('n') or 0) not in badn), key=lambda x: int(x.get('n') or 0))


def text(key):
    """The evidence block text (all sources, full excerpts)."""
    lines = []
    for a in items(key):
        body = re.sub(r'\s+', ' ', str(a.get('excerpt') or a.get('passage') or '')).strip()
        host = a.get('domain') or re.sub(r'^https?://([^/]+).*$', r'\1', str(a.get('url') or ''))
        lines.append(f"  [{a.get('n')}] {host} | {a.get('title', '')} | {a.get('date', '')} | {body}")
    return '\n'.join(lines)


def digest(key):
    return hashlib.sha256(text(key).encode()).hexdigest()[:16]


def count(key):
    return len(items(key))


def receipt(key):
    return hmac.new(_secret(), f'{key}|{digest(key)}|{count(key)}'.encode(), 'sha256').hexdigest()[:12]


def block(key):
    """What a sheet shows for the employer: the evidence and the receipt to echo."""
    n = count(key)
    body = text(key) or '  (no stored search evidence for this employer)'
    hint = ''
    try:
        import qol_reviews as Q
        a = Q.anchor(key)
        hint = ('REVIEW-SITE RATING (read from the evidence above; QoL anchor, rubric section 4): ' + ('; '.join(f'{h} {r}/5 from {c} reviews' for h, r, c in a[3]) + f' -> weighted {a[1]}/5 from {a[2]} reviews, anchor {a[0]}' if a else f'none with {Q.MIN_REVIEWS}+ reviews: no rating, baseline 61') + '\n')
        _small = [x for x in Q.readings(key) if x[2] < Q.MIN_REVIEWS]
        if _small:      # the owner, 2026-11-17: ratings from fewer than 20 reviews stay in the summaries when a writer includes them, but they never anchor the grade and are never required
            hint += 'SMALL-POOL RATINGS (fewer than ' + str(Q.MIN_REVIEWS) + ' reviews: never part of the anchor; the QoL summary must state them while it has room under its length cap): ' + '; '.join(f'{h} {r}/5 from {c} reviews' for h, r, c in _small) + '\n'
    except Exception:
        hint = ''
    if SUMMARIES_ONLY:      # the owner, 2026-12-13: the grader reads the three summaries only; only the computed review-site figure (the QoL anchor of section 4) is printed, never a source
        return (hint.replace('(read from the evidence above; QoL anchor, rubric section 4)', '(computed by code from the review-site pages; QoL anchor, rubric section 4)') + '\n') if hint else ''
    return f'SEARCH EVIDENCE ({n} sources: read ALL of it before you grade; the summaries above were written from it):\n{body}\n{hint}EVIDENCE RECEIPT: {receipt(key)}  (sources: {n})\n'


def proof_problems(key, g):
    """Why a grade line does not prove its grader saw the evidence (empty: it does)."""
    if SUMMARIES_ONLY:      # the owner, 2026-12-13: graders no longer see the evidence, so no grade needs proof of it
        return []
    out = []
    n = count(key)
    if str(g.get('evidence_receipt', '')).strip() != receipt(key):
        out.append('evidence_receipt: copy the EVIDENCE RECEIPT code printed at the end of this employer\'s block (read the SEARCH EVIDENCE above it first)')
    if g.get('evidence_seen') != n:
        out.append(f'evidence_seen: must be {n}, the number of sources in this employer\'s SEARCH EVIDENCE')
    cited = g.get('cited')
    numbers = {int(a.get('n') or 0) for a in items(key)}
    need = min(2, n)
    if need == 2:      # the owner, 2026-12-13 (popup: "Rewrite from the one good source"): an employer whose judged-relevant evidence is exactly ONE source (every other result is another organisation with a similar name) needs one cited source, not two; a grader may not cite a source about another organisation
        try:
            if len(relevant_items(key)) == 1:
                need = 1
        except Exception:
            pass
    if not isinstance(cited, list) or not all(isinstance(x, int) and x in numbers for x in cited) or len(set(cited)) < need:
        out.append(f'cited: a list of at least {need} source numbers from the SEARCH EVIDENCE that you relied on (numbers present: {sorted(numbers)[:12]})')
    return out


def stored_ok(key, row_sha, row_receipt, row_n):
    """True when a stored grade's proof still matches the evidence now."""
    if SUMMARIES_ONLY:      # the owner, 2026-12-13: a grade no longer carries or needs evidence proof, so evidence changes never make one stale
        return True
    if not row_receipt:
        return False
    d = digest(key)      # speed only (optimizer 2026-12-04): one evidence read; receipt() and count() each re-read and re-rendered it. Same three comparisons
    n = count(key)
    return row_receipt == hmac.new(_secret(), f'{key}|{d}|{n}'.encode(), 'sha256').hexdigest()[:12] and row_sha == d and row_n == n


if __name__ == '__main__':
    k = ' '.join(sys.argv[1:])
    print(block(k) if k else __doc__)
