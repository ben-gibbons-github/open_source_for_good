"""Rubric grades: the database, the work queue, the claim and filing commands the grading workers use, and the export the server reads.

The owner, 2026-11-05: the medal-based scores are retired in favour of a rubric (rubricGrading.md): every employer gets three
numbers (Impact, QoL, Org Health) from its three summaries, written by Haiku workers, fast. This is the whole mechanism:

    python3 python/rubric/rubric_db.py build-queue            # the order to grade in: vibe + size priority (rank_db.priority), top down
    python3 python/rubric/rubric_db.py claim WORKER [--n 25]  # a worker takes the next sheet; prints its sheet file and the file to write
    python3 python/rubric/rubric_db.py file SHEET OUTFILE     # validates and stores the grades a worker wrote (idempotent; bad lines are listed)
    python3 python/rubric/rubric_db.py status                 # counts, rate, queue head
    python3 python/rubric/rubric_db.py export                 # writes server/cache/rubric_grades.json (what the server displays and searches by)
    python3 python/rubric/rubric_db.py check                  # the asserts the go-green script repeats

Storage: python/rubric/rubric_grades.sqlite (git-ignored, WAL). A grade is keyed by (employer key, rubric version) and carries the hash
of the rubric text, the pipeline version of the summaries it was graded from, and a hash of those summaries (a changed summary
means the grade is stale). The server never writes here; it reads the export.

Order (the owner, 2026-11-05: "employers are chosen in order for rubric grading based on a combination of (vibe grade + employer
size), just like it was before"): rank_db.priority = adjusted vibe rank + size bonus, highest first, more jobs first among equals;
employers with no jobs in the index (no priority) come last. Nothing here reads a medal answer or a score.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'python'))
sys.path.insert(0, str(ROOT / 'python' / 'vibe'))
from rubric_version import RUBRIC_VERSION, WEIGHTS, rubric_hash  # noqa: E402
import evidence as EV  # noqa: E402   (the search evidence a grader must have seen: python/rubric/evidence.py)

DB = Path(os.environ.get('RUBRIC_DB') or HERE / 'rubric_grades.sqlite')       # RUBRIC_DB / RUBRIC_WORK: a test run's own files
WORK = Path(os.environ.get('RUBRIC_WORK') or HERE / 'work')
SERVER_DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
RANKS_DB = ROOT / 'python' / 'vibe' / 'ranks.sqlite'
EXPORT = ROOT / 'server' / 'cache' / 'rubric_grades.json'
VIBE_EXPORT = ROOT / 'server' / 'cache' / 'dev_reader_grades.json'
CLAIM_TTL = 30 * 60           # a claim not filed in half an hour goes back to the queue (a sheet takes a worker about five minutes)
MAX_ATTEMPTS = 3              # a key whose sheets failed this many times is set aside
SHEET_SIZE = 10               # employers per sheet (25 until 2026-11-11; a sheet now carries every employer's whole search evidence, about 10 KB each, beside its summaries)

SCHEMA = """
CREATE TABLE IF NOT EXISTS grades (
  key TEXT NOT NULL, version TEXT NOT NULL, rubric_hash TEXT NOT NULL,
  impact INTEGER NOT NULL, qol INTEGER NOT NULL, org INTEGER NOT NULL, overall INTEGER NOT NULL, hide INTEGER NOT NULL,
  why TEXT NOT NULL, worker TEXT NOT NULL, source TEXT NOT NULL, pipeline_version TEXT NOT NULL DEFAULT '',
  summaries_sha TEXT NOT NULL DEFAULT '', graded_at REAL NOT NULL, PRIMARY KEY (key, version));
CREATE INDEX IF NOT EXISTS grades_time ON grades (graded_at);
CREATE INDEX IF NOT EXISTS grades_version ON grades (version);
CREATE TABLE IF NOT EXISTS queue (pos INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, priority REAL NOT NULL, jobs INTEGER NOT NULL,
  pipeline_version TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS claims (key TEXT PRIMARY KEY, worker TEXT NOT NULL, sheet TEXT NOT NULL, at REAL NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'open');
CREATE TABLE IF NOT EXISTS rechecks (key TEXT NOT NULL, version TEXT NOT NULL, impact INTEGER NOT NULL, qol INTEGER NOT NULL, org INTEGER NOT NULL,
  overall INTEGER NOT NULL, hide INTEGER NOT NULL, worker TEXT NOT NULL, sheet TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (key, version));
CREATE TABLE IF NOT EXISTS pending (key TEXT PRIMARY KEY, version TEXT NOT NULL, rubric_hash TEXT NOT NULL, impact INTEGER NOT NULL, qol INTEGER NOT NULL,
  org INTEGER NOT NULL, overall INTEGER NOT NULL, hide INTEGER NOT NULL, why TEXT NOT NULL, worker TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sheets (id TEXT PRIMARY KEY, worker TEXT NOT NULL, keys TEXT NOT NULL, made_at REAL NOT NULL, filed_at REAL);
"""


SCHEMA_NAMES = re.findall(r'CREATE (?:TABLE|INDEX) IF NOT EXISTS (\w+)', SCHEMA)


def connect():
    """Opens the rubric database. The schema is only written when something is missing: every statement in SCHEMA and every ALTER below is
    a no-op on an up-to-date file, but the old code took the write lock on every call, so a read (status, claim) waited behind any writer
    for up to the 60 s busy timeout (the owner's pool rule, 2026-11-16: pool calls are never blocked by daemon slowness). Reads now stay read-only."""
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=60)
    if db.execute('PRAGMA journal_mode').fetchone()[0].lower() != 'wal':
        db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=NORMAL')
    have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'index')")}
    if not all(n in have for n in SCHEMA_NAMES):
        db.executescript(SCHEMA)
    for table in ('grades', 'rechecks', 'pending'):       # the proof that the grader saw the search evidence (python/rubric/evidence.py), 2026-11-11
        cols = {r[1] for r in db.execute(f'PRAGMA table_info({table})')}
        for col, typ in (('evidence_sha', "TEXT NOT NULL DEFAULT ''"), ('evidence_n', 'INTEGER NOT NULL DEFAULT -1'), ('evidence_receipt', "TEXT NOT NULL DEFAULT ''"), ('evidence_cited', "TEXT NOT NULL DEFAULT ''")):
            if col not in cols:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {col} {typ}')
    return db


def server_ro():
    return sqlite3.connect(f'file:{SERVER_DB}?mode=ro', uri=True, timeout=120)


def sha(*parts):
    return hashlib.sha1('\n'.join(parts).encode()).hexdigest()[:12]


def summaries_hash(impact, qol, org):
    """The hash stored next to a rubric score (the owner, 2026-11-09): sha256 of the employer's three summaries combined, impact + qol + org health, in that order, joined by
    newlines, first 16 hex characters, the summaries exactly as stored, citation markers included (the owner, 2026-11-11: "Citation markers should be included in the hash"; so moving
    a marker is an edit and the score is regraded). `npm run green` asserts that it still matches the employer's current summaries, so a score always says which summaries it was
    graded from; every writer of a grade stores it, and a grade's hash is replaced only when the employer gets a new score."""
    return hashlib.sha256('\n'.join([impact or '', qol or '', org or '']).encode()).hexdigest()[:16]


def norm_summary(text):
    """Citation markers taken out: used ONLY by restore_raw_hashes() below (a one-off that undoes the short-lived 2026-11-11 marker-blind hash)."""
    import re
    t = re.sub(r'\s*\[(?:\d+(?:\s*[,;\u2013-]\s*\d+)*)\]', '', text or '')
    t = re.sub(r'\s+([,;:.!?)])', r'\1', t)
    return re.sub(r'\s+', ' ', t).strip()


def restore_raw_hashes():
    """One-off (2026-11-11): the owner decided the hash includes the markers, undoing the marker-blind stamps made a few hours earlier. A grade whose stored hash equals the
    marker-blind hash of its employer's CURRENT summaries (the content is the one it was graded on) gets the raw hash of those summaries back; any other grade keeps its hash
    (it is stale or already correct). Returns (graded, restored)."""
    db = connect()
    s = server_ro()
    n = restored = 0
    with db:
        for key, sha in db.execute('SELECT key, summaries_sha FROM grades WHERE version = ?', (RUBRIC_VERSION,)).fetchall():
            r = s.execute('SELECT ai_impact_summary, employee_qol_summary, ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            if not r:
                continue
            n += 1
            raw = summaries_hash(*r)
            blind = hashlib.sha256('\n'.join([norm_summary(r[0]), norm_summary(r[1]), norm_summary(r[2])]).encode()).hexdigest()[:16]
            if sha == blind and sha != raw:
                db.execute('UPDATE grades SET summaries_sha = ? WHERE key = ? AND version = ?', (raw, key, RUBRIC_VERSION))
                restored += 1
    s.close()
    return n, restored


# -- the formula (rubric section 7) and the checks a filed line must pass ------------------------------------------------

def half_up(x):
    return int(x + 0.5)


def formula(impact, qol, org):
    """Rubric section 7 (1.2.0): the weighted base, the exceptional-work lift (0.8 per Impact point above 72), at most 100, and the
    floor (Impact 90 or more: overall at least Impact). The grave cap is the worker's, applied after."""
    base = WEIGHTS['impact'] * impact + WEIGHTS['qol'] * qol + WEIGHTS['org'] * org
    lift = 0.8 * (impact - 72) if impact > 72 else 0
    overall = min(98, half_up(base + lift))
    if impact >= 90:
        overall = max(overall, impact)
    return overall


def line_problems(row):
    """[problem] for one graded line: scale, overall against the formula (or the grave cap), hide against its rule, a reason."""
    out = []
    for c in ('impact', 'qol', 'org', 'overall'):
        v = row.get(c)
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 100:
            out.append(f'{c} must be a whole number 0-100')
    if out:
        return out
    f = formula(row['impact'], row['qol'], row['org'])
    # the rubric's caps only ever lower an overall: a grave finding caps it at 55; allow one point for rounding order
    if not (abs(row['overall'] - f) <= 1 or (row['overall'] == 55 and f > 55) or (row['overall'] < f and row['overall'] in (49, 55))):
        out.append(f"overall {row['overall']} is not the formula's {f} (or the 55 cap)")
    if row.get('hide') not in (0, 1) or row['hide'] != int(row['overall'] < 50 or row['impact'] <= 40):
        out.append('hide must be 1 exactly when overall is under 50 or impact is 40 or below')
    if row['org'] < 25 and not any(w in str(row.get('why') or '').lower() for w in ('scam', 'ghost')):
        out.append('org is never under 25 (rubric 1.1.0) unless the employer is itself a scam or ghost listing: say so in why')
    if len(str(row.get('why') or '').strip()) < 12:
        out.append('why: one reason line (the largest adjustment in each category and the arithmetic)')
    return out


# -- blocks --------------------------------------------------------------------------------------------------------------

def block_rows(db, keys):
    """{key: (name, type, what, run, staff, pipeline_version)} for these employers, from the server's cache (read only)."""
    out = {}
    for key in keys:
        r = db.execute("SELECT name, ai_impact_summary, ai_summary, employee_qol_summary, scorecard_json, scorecard_pipeline_version "
                       "FROM scraped_employer_cache WHERE employer_key = ?", (key,)).fetchone()
        if not r:
            continue
        kind = 'unknown'
        try:
            org_type = (json.loads(r[4] or '{}').get('answers') or {}).get('impact', {}).get('organisation_type')
            kind = (org_type.get('level') if isinstance(org_type, dict) else org_type) or 'unknown'
        except Exception:
            pass
        out[key] = (r[0] or key, kind, r[1] or '', r[2] or '', r[3] or '', r[5] or '')
    return out


def block_text(key, row):
    _, kind, what, run, staff, _ = row
    return '\n'.join([f'## {key}', f'TYPE: {kind}', f'WHAT IT DOES: {what}', f'HOW IT IS RUN: {run}', f'STAFF: {staff}', EV.block(key)])


def meets_min_prompt(prompt_version):
    """The server shows no summary written by a prompt older than COMPANY_AI_MIN_PROMPT_VERSION (8.0; PromptVersionGate.ts), so
    grading one would be wasted work: only employers whose summaries the site shows are queued."""
    def parts(v):
        try:
            return tuple(int(x) for x in str(v or '').strip().split('.'))
        except ValueError:
            return (0,)
    return parts(prompt_version) >= parts(os.environ.get('COMPANY_AI_MIN_PROMPT_VERSION') or '8.0')


# -- the queue -----------------------------------------------------------------------------------------------------------

def build_queue(keys=None, merge=False):
    """keys: queue exactly these employer keys, in this order (a test run). The grading order: every employer with all three summaries and no grade at the current rubric version, highest vibe+size
    priority first (rank_db.priority), more jobs first among equals; employers with no priority (no jobs in the index) last."""
    db = connect()
    if keys is not None:
        # the real vibe + size priority of each key (the green check "grading order" compares it), best first; keys with no priority last
        try:
            import rank_db
            rk = sqlite3.connect(f'file:{RANKS_DB}?mode=ro', uri=True, timeout=60)
            pri = {r[0]: (r[1], r[2]) for r in rk.execute('SELECT key, priority, jobs FROM priority')}
            rk.close()
            renames = rank_db.renames_map()
        except Exception:
            pri, renames = {}, {}
        rows = []
        for k in keys:
            p = pri.get(k) or pri.get(renames.get(k, ''))
            rows.append((p[0] if p else -1.0, p[1] if p else 0, k))
        rows.sort(key=lambda r: (-r[0], -r[1], r[2]))
        if merge:      # optimize go green (2026-11-19): `stale --regrade` (run by the daemon after new evidence) queued ONLY the stale keys and deleted the whole grading queue (20,000 employers became 10): the stale keys go first, every other queued employer keeps its place behind them
            front = {k for _, _, k in rows}
            rows = rows + [(p_, j_, k_) for k_, p_, j_ in db.execute('SELECT key, priority, jobs FROM queue ORDER BY pos') if k_ not in front]
        with db:
            db.execute('DELETE FROM queue')
            db.executemany('INSERT INTO queue (pos, key, priority, jobs, pipeline_version) VALUES (?, ?, ?, ?, "")', [(i, k, p, j) for i, (p, j, k) in enumerate(rows)])
        return len(keys)
    import rank_db
    s = server_ro()
    cand = {k: v for k, v in ((r[0], r[1] or '') for r in s.execute(
        "SELECT employer_key, scorecard_pipeline_version, prompt_version FROM scraped_employer_cache "
        "WHERE ai_summary != '' AND ai_impact_summary != '' AND employee_qol_summary != ''") if meets_min_prompt(r[2]))}
    s.close()
    rk = sqlite3.connect(f'file:{RANKS_DB}?mode=ro', uri=True, timeout=60)
    pri = {r[0]: (r[1], r[2]) for r in rk.execute('SELECT key, priority, jobs FROM priority')}
    rk.close()
    renames = rank_db.renames_map()
    done = {k for (k,) in db.execute('SELECT key FROM grades WHERE version = ?', (RUBRIC_VERSION,))}
    # only an employer whose LATEST grade row hides it is skipped: an old-version hide flag (idexx was hidden at 1.2.0 and graded visible at 1.3.0) must not block its regrade (2026-11-14)
    # the owner, 2026-11-27: hidden employers ARE regraded under a new version (their hide flag is recalculated), so nothing is skipped for an old hide
    rows = []
    for key, pv in cand.items():
        if key in done:
            continue
        p = pri.get(key) or pri.get(renames.get(key, ''))
        rows.append((p[0] if p else -1.0, p[1] if p else 0, key, pv))
    rows.sort(key=lambda r: (-r[0], -r[1], r[2]))
    with db:
        db.execute('DELETE FROM queue')
        db.executemany('INSERT INTO queue (pos, key, priority, jobs, pipeline_version) VALUES (?, ?, ?, ?, ?)',
                       [(i, k, p, j, pv) for i, (p, j, k, pv) in enumerate(rows)])
    return len(rows)


# -- claiming and filing -------------------------------------------------------------------------------------------------

SCAN = 4000      # queue rows a claim looks through for employers that are not held back
EVIDENCE_BUDGET = 300_000      # characters of search evidence on one grading sheet (2026-12-10: was 150k; a worker's fixed ~85k tokens are paid once per sheet, so more employers a sheet is cheaper per employer; a sheet is read in one turn as part files)


PART_CHARS = 40_000      # one part is read by one Read call (about 10-14k tokens, well under the tool's limit)
LINE_CHARS = 1500        # longer lines are wrapped so the Read tool never cuts one


def sheet_parts(path):
    """The sheet's own text again, cut into files a worker reads all at once (parallel Read calls in one turn). Same words, nothing dropped: long lines are wrapped at spaces."""
    lines = []
    for ln in path.read_text().split('\n'):
        while len(ln) > LINE_CHARS:
            cut = ln.rfind(' ', 0, LINE_CHARS)
            cut = cut if cut > 0 else LINE_CHARS
            lines.append(ln[:cut])
            ln = ln[cut:].lstrip(' ')
        lines.append(ln)
    parts, buf, size = [], [], 0
    for ln in lines:
        if buf and size + len(ln) + 1 > PART_CHARS:
            parts.append(buf)
            buf, size = [], 0
        buf.append(ln)
        size += len(ln) + 1
    parts.append(buf)
    out = []
    for i, p in enumerate(parts, 1):
        f = path.with_name(f'{path.stem}.part{i}.txt')
        f.write_text('\n'.join(p))
        out.append(str(f))
    return out


def read_list(path):
    """Every file a grading worker reads, as absolute paths: the rubric, the category list, then the sheet's parts (a worker without CLAUDE.md guessed the rubric's folder and spent two calls finding it)."""
    root = Path(__file__).resolve().parents[2]
    return [str(root / 'rubricGrading.md'), str(root / 'rubricCategories.md')] + sheet_parts(path)


def claim(worker, n=SHEET_SIZE):
    """The next sheet for a worker: the first n queue keys nobody holds (a claim older than two hours is free) and that have no
    grade yet. Writes work/<sheet>.md (the blocks) and returns {sheet, sheet_file, out_file, count}. A worker that asks again
    before filing gets the sheet it already holds."""
    WORK.mkdir(parents=True, exist_ok=True)
    db = connect()
    allowed = None
    if not db.execute("SELECT 1 FROM claims WHERE worker = ? AND state = 'open' AND at > ? LIMIT 1", (worker, time.time() - CLAIM_TTL)).fetchone():
        cand = [k for (k,) in db.execute("""SELECT q.key FROM queue q LEFT JOIN claims c ON c.key = q.key LEFT JOIN grades g ON g.key = q.key AND g.version = ?
               WHERE g.key IS NULL AND (c.key IS NULL OR (c.state = 'open' AND c.at < ?) OR (c.state = 'retry')) AND COALESCE(c.attempts, 0) < ? ORDER BY q.pos LIMIT ?""", (RUBRIC_VERSION, time.time() - CLAIM_TTL, MAX_ATTEMPTS, SCAN)).fetchall()]      # SCAN rows, not n * 8: the front of the queue held the already-graded employers that wait for rewrites, so a claim saw nothing else (2026-11-23)
        allowed = _pending_filter(cand, n, scan=SCAN)      # employers whose summaries wait for a rewrite are skipped (they are graded after it)
    db.isolation_level = None
    db.execute('BEGIN IMMEDIATE')
    now = time.time()
    held = db.execute("SELECT sheet FROM claims WHERE worker = ? AND state = 'open' AND at > ? LIMIT 1", (worker, now - CLAIM_TTL)).fetchone()
    if held:
        sid = held[0]
        keys = json.loads(db.execute('SELECT keys FROM sheets WHERE id = ?', (sid,)).fetchone()[0])
        db.execute('COMMIT')
        again = True
    else:
        again = False
        rows = db.execute(
            """SELECT q.key FROM queue q
               LEFT JOIN claims c ON c.key = q.key
               LEFT JOIN grades g ON g.key = q.key AND g.version = ?
               WHERE g.key IS NULL AND (c.key IS NULL OR (c.state = 'open' AND c.at < ?) OR (c.state = 'retry'))
                 AND COALESCE(c.attempts, 0) < ? ORDER BY q.pos LIMIT ?""", (RUBRIC_VERSION, now - CLAIM_TTL, MAX_ATTEMPTS, SCAN)).fetchall()
        keys, used = [], 0
        for (k,) in rows:
            if len(keys) >= n:
                break
            if allowed is not None and k not in allowed:
                continue
            size = len(EV.text(k))      # an older-pipeline employer carries about 111 sources: a sheet holds as many employers as fit the budget (at least one)
            if keys and used + size > EVIDENCE_BUDGET:
                break
            keys.append(k)
            used += size
        if not keys:
            db.execute('COMMIT')
            return None
        sid = time.strftime('%Y%m%d-%H%M%S') + '-' + sha(worker, str(now))[:6]
        for k in keys:
            prev = db.execute('SELECT attempts FROM claims WHERE key = ?', (k,)).fetchone()
            db.execute('INSERT OR REPLACE INTO claims (key, worker, sheet, at, attempts, state) VALUES (?, ?, ?, ?, ?, ?)',
                       (k, worker, sid, now, (prev[0] if prev else 0) + 1, 'open'))
        db.execute('INSERT INTO sheets (id, worker, keys, made_at) VALUES (?, ?, ?, ?)', (sid, worker, json.dumps(keys), now))
        db.execute('COMMIT')
    s = server_ro()
    rows = block_rows(s, keys)
    s.close()
    path = WORK / f'{sid}.md'
    if not path.exists() or again:
        path.write_text('\n'.join(block_text(k, rows[k]) for k in keys if k in rows))
    return {'sheet': sid, 'sheet_file': str(path), 'read': read_list(path), 'out_file': str(WORK / f'{sid}.jsonl'), 'count': len([k for k in keys if k in rows])}


def claim_recheck(worker, n=SHEET_SIZE):
    """A sheet of already-graded employers (a spread across the graded set, none re-checked yet) for an independent second grading: the live
    test-retest measure (`quality`). Its lines are filed with `file` like any sheet but stored as re-checks, never as grades."""
    WORK.mkdir(parents=True, exist_ok=True)
    db = connect()
    rows = db.execute('SELECT g.key FROM grades g LEFT JOIN rechecks r ON r.key = g.key AND r.version = g.version WHERE g.version = ? AND r.key IS NULL '
                      'ORDER BY ((g.graded_at * 7919) % 10007) LIMIT ?', (RUBRIC_VERSION, n * 8)).fetchall()
    keys = _pending_filter([r[0] for r in rows], n)      # an employer whose summaries wait for a rewrite is not re-graded either
    if len(keys) < n:
        return None
    sid = 'rc-' + time.strftime('%Y%m%d-%H%M%S') + '-' + sha(worker, str(time.time()))[:6]
    with db:
        db.execute('INSERT INTO sheets (id, worker, keys, made_at) VALUES (?, ?, ?, ?)', (sid, worker, json.dumps(keys), time.time()))
    s = server_ro()
    blocks = block_rows(s, keys)
    s.close()
    path = WORK / f'{sid}.md'
    path.write_text('\n'.join(block_text(k, blocks[k]) for k in keys if k in blocks))
    return {'sheet': sid, 'sheet_file': str(path), 'read': read_list(path), 'out_file': str(WORK / f'{sid}.jsonl'), 'count': len(blocks)}


def quality():
    """Agreement between each graded employer's grade and its independent re-check (the same rubric, another worker, no sight of the grade)."""
    import statistics
    db = connect()
    rows = db.execute('SELECT g.impact, g.qol, g.org, g.overall, g.hide, r.impact, r.qol, r.org, r.overall, r.hide FROM grades g JOIN rechecks r '
                      'ON r.key = g.key AND r.version = g.version WHERE g.version = ?', (RUBRIC_VERSION,)).fetchall()
    n = len(rows)
    out = {'rechecked': n}
    if n < 5:
        return out
    def corr(i, j):
        x, y = [r[i] for r in rows], [r[j] for r in rows]
        if len(set(x)) < 2 or len(set(y)) < 2:
            return None
        return round(statistics.correlation(x, y), 3)
    for name, i, j in (('overall', 3, 8), ('impact', 0, 5), ('qol', 1, 6), ('org', 2, 7)):
        diffs = [abs(r[i] - r[j]) for r in rows]
        out[name] = {'r': corr(i, j), 'within5': round(sum(d <= 5 for d in diffs) / n, 3), 'meanAbsDiff': round(sum(diffs) / n, 2)}
    out['hideAgreement'] = round(sum(r[4] == r[9] for r in rows) / n, 3)
    try:   # the re-checkers also name the three category types: how often their first category and their set agree with the grader's
        crow = db.execute('SELECT c.c1, c.c2, c.c3, r.c1, r.c2, r.c3 FROM categories c JOIN recheck_categories r ON r.key = c.key').fetchall()
        if crow:
            out['categories'] = {'rechecked': len(crow), 'firstAgrees': round(sum(a[0] == a[3] for a in crow) / len(crow), 3),
                                 'sameSet': round(sum({a[0], a[1], a[2]} - {'none'} == {a[3], a[4], a[5]} - {'none'} for a in crow) / len(crow), 3)}
    except Exception:
        pass
    return out


def qol_problems(key, g):
    """The review-site rule at FILING (the owner, 2026-11-12, rubric 1.5.0 section 4; green "QoL follows the review-site rating"): a rated employer's QoL ends within the tolerance of 20 x its rating,
    or further only for a pull the reason line names; an unrated employer is not graded above 75 without a named pull (an award, a lawsuit...). A line that breaks it is rejected with the anchor."""
    try:
        import qol_reviews as Q
        q = g.get('qol')
        a = Q.anchor(key)
        reason = Q.qol_reason(g.get('why'))
        if a is None:
            if q is not None and q > 75 and not Q.PULL.search(reason):
                return [f'QoL {q} is above 75 but the employer has no review-site rating of {Q.MIN_REVIEWS}+ reviews: grade QoL 75 or lower, or name the award or other pull in the QoL part of why']
            if q is not None and q < 75 and not re.search(r'[+\-\u2212]\s?\d', reason):      # rubric 1.6.0 (owner 2026-11-23): an unrated employer with very little data starts at 75; below it needs a stated QoL fact (a signed adjustment) or a pull in the reason line
                return [f'QoL {q} with no review-site rating and no stated QoL fact or pull in the QoL part of why: an unrated employer with very little data starts at 75 (rubric 1.6.0, section 4); grade QoL 75, or state the +/- adjustments or the complaint that put it elsewhere']
            return []
        tol = Q.tolerance(a[2])
        if q is not None and abs(q - a[0]) > tol and not Q.PULL.search(reason):
            return [f'QoL {q} is {q - a[0]:+d} from its review-site anchor {a[0]} (rating {a[1]}/5 from {a[2]} reviews; tolerance {tol}): set QoL within {tol} of {a[0]}, or name the pull (a lawsuit, horrible reviews, another rating or award, a small pool) in the QoL part of why']
    except Exception:
        pass
    return []


def _vet_fix(g):
    try:
        lean = str(Path(__file__).resolve().parent.parent / 'lean')
        if lean not in sys.path:
            sys.path.insert(0, lean)
        import vet
        return vet.fix_grade(g)
    except Exception:
        return []


def _pending_filter(keys, limit, scan=None):
    """The first `limit` of `keys` whose summaries are NOT pending a rewrite (vet.pending_rewrite; the owner, 2026-11-21: hide an employer from the regrade pools while its summary waits for a rewrite). Looks at no more than 8 x limit keys; never raises."""
    out = []
    try:
        lean = str(Path(__file__).resolve().parent.parent / 'lean')
        if lean not in sys.path:
            sys.path.insert(0, lean)
        import vet
        import sqlite3 as _sq
        import lean_db as _L
        s = _sq.connect(f'file:{_L.SERVER_DB}?mode=ro', uri=True, timeout=60)
        ever = _ever_graded()      # owner 2026-11-23: the filter is for REgrades; a never-graded employer is graded first so it enters the exported universe every check, writer and audit reads (its rewrites then stale the grade and the regrade picks it up)
        try:
            for k in keys[:scan or limit * 8]:
                if k not in ever or not vet.pending_rewrite(k, sdb=s):
                    out.append(k)
                    if len(out) >= limit:
                        break
        finally:
            s.close()
    except Exception:
        return keys[:limit]
    return out


def _ever_graded():
    """Keys with a stored grade of any version (superseded ones included)."""
    try:
        return {k for (k,) in connect().execute('SELECT DISTINCT key FROM grades')}
    except Exception:
        return set()


def _vet_grade(key, g, cats):
    """The admission audit of a submitted score (python/lean/vet.py admit_grade): chip counts by Impact and the exceptional-employer minimums, rejected with a reason."""
    try:
        lean = str(Path(__file__).resolve().parent.parent / 'lean')
        if lean not in sys.path:
            sys.path.insert(0, lean)
        import vet
        return vet.admit_grade(key, g, cats, pending=key in _ever_graded())      # a first grade of a never-graded employer is not refused for a pending rewrite (2026-11-23)
    except Exception:
        return []


def file_grades(sheet, path, worker=None):
    """Store the valid lines of a worker's file. Idempotent: a key already graded at this version is skipped. Returns
    {stored, skipped, bad: [(key, problems)], missing: [keys of the sheet still ungraded]}."""
    db = connect()
    row = db.execute('SELECT worker, keys FROM sheets WHERE id = ?', (sheet,)).fetchone()
    if not row:
        raise SystemExit(f'no such sheet {sheet}')
    keys = json.loads(row[1])
    worker = worker or row[0]
    s = server_ro()
    blocks = block_rows(s, keys)
    s.close()
    stored, skipped, bad, seen = 0, 0, [], set()
    rhash = rubric_hash()
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            g = json.loads(line)
        except Exception:
            bad.append(('(unparsable line)', ['not valid JSON: ' + line[:60]]))
            continue
        key = str(g.get('key', '')).replace('## ', '', 1).strip()
        if key not in keys:
            bad.append((key or '(no key)', ['key is not on this sheet (use the heading exactly)']))
            continue
        cats = g.get('categories')
        _vet_fix(g)      # arithmetic errors (overall off the formula, hide off its rule) are corrected, not rejected (python/lean/vet.py fix_grade)
        _vc = cats
        if _vc is None:      # a line that names no categories is checked against the employer's STORED categories (2026-11-24: the 15-minute grade audit re-queued ~45 employers whose regrade named none)
            _sr = db.execute('SELECT c1, c2, c3 FROM categories WHERE key = ?', (key,)).fetchone()
            _vc = list(_sr) if _sr else None
        try:      # the owner, 2026-11-25: a score that is too low or too high is ADJUSTED up or down into the scoring rules, not rejected (python/rubric/score_adjust.py)
            if all(isinstance(g.get(_x), int) and not isinstance(g.get(_x), bool) and 0 <= g[_x] <= 100 for _x in ('impact', 'qol', 'org')):
                import score_adjust as _SA
                _adj = _SA.adjust_one(key, g, _vc)
                if _adj:
                    print(f'adjusted {key}: ' + '; '.join(_adj), file=sys.stderr)
        except Exception:
            pass
        problems = line_problems(g) + EV.proof_problems(key, g) + qol_problems(key, g) + _vet_grade(key, g, _vc)      # a grade is stored only when its grader proves it saw ALL the search evidence (2026-11-11), and passes the admission audit (python/lean/vet.py, 2026-11-16)
        try:
            import vet as _vo
            _vo.record_outcome('score', 'rubric_db', problems)
        except Exception:
            pass
        if cats is not None and not problems:   # optional: the three category types (rubricCategories.md), stored beside the grade
            try:
                import rubric_categories
                problems = rubric_categories.problems(cats)
            except Exception as error:
                problems = [f'categories could not be checked: {error}']
        if problems:
            bad.append((key, problems))
            continue
        b = blocks.get(key)
        if sheet.startswith('rc-'):
            with db:
                cur = db.execute('INSERT OR IGNORE INTO rechecks (key, version, impact, qol, org, overall, hide, worker, sheet, at, evidence_sha, evidence_n, evidence_receipt, evidence_cited) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                 (key, RUBRIC_VERSION, g['impact'], g['qol'], g['org'], g['overall'], g['hide'], worker, sheet, time.time(), EV.digest(key), EV.count(key), EV.receipt(key), json.dumps(g.get('cited') or [])))
            rc = g.get('categories')
            if rc is not None:
                try:
                    import rubric_categories
                    if not rubric_categories.problems(rc):
                        with db:
                            db.execute('CREATE TABLE IF NOT EXISTS recheck_categories (key TEXT PRIMARY KEY, c1 TEXT, c2 TEXT, c3 TEXT)')
                            db.execute('INSERT OR IGNORE INTO recheck_categories (key, c1, c2, c3) VALUES (?,?,?,?)', (key, rc[0], rc[1], rc[2]))
                except Exception:
                    pass
            stored += cur.rowcount
            skipped += 1 - cur.rowcount
            seen.add(key)
            continue
        with db:
            cur = db.execute(
                'INSERT OR IGNORE INTO grades (key, version, rubric_hash, impact, qol, org, overall, hide, why, worker, source, '
                'pipeline_version, summaries_sha, graded_at, evidence_sha, evidence_n, evidence_receipt, evidence_cited) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (key, RUBRIC_VERSION, rhash, g['impact'], g['qol'], g['org'], g['overall'], g['hide'], str(g['why']).strip()[:1200],
                 worker, 'existing_summaries', b[5] if b else '', summaries_hash(b[2], b[4], b[3]) if b else '', time.time(),
                 EV.digest(key), EV.count(key), EV.receipt(key), json.dumps(g.get('cited') or [])))
            db.execute("UPDATE claims SET state = 'done' WHERE key = ?", (key,))
            if cats is not None:
                import rubric_categories
                rubric_categories.conn()
                db.execute('INSERT OR REPLACE INTO categories (key, c1, c2, c3, worker, at) VALUES (?,?,?,?,?,?)', (key, cats[0], cats[1], cats[2], worker, time.time()))
        stored += cur.rowcount
        skipped += 1 - cur.rowcount
        seen.add(key)
    if sheet.startswith('rc-'):
        done = {k for (k,) in db.execute('SELECT key FROM rechecks WHERE version = ?', (RUBRIC_VERSION,)) if k in keys}
        missing = [k for k in keys if k not in done]
        if not missing:
            with db:
                db.execute('UPDATE sheets SET filed_at = ? WHERE id = ?', (time.time(), sheet))
        return {'stored': stored, 'skipped': skipped, 'bad': bad, 'missing': missing}
    graded = {k for (k,) in db.execute('SELECT key FROM grades WHERE version = ?', (RUBRIC_VERSION,)) if k in keys}
    missing = [k for k in keys if k not in graded]
    if not missing:
        with db:
            db.execute('UPDATE sheets SET filed_at = ? WHERE id = ?', (time.time(), sheet))
    return {'stored': stored, 'skipped': skipped, 'bad': bad, 'missing': missing}


def grade_new(key, path, worker):
    """The summary-writing worker's own grade (the owner, 2026-11-05: "companies should be given rubric grades during the process of writing
    the summaries by the same Haiku workers ... based on the same search results used to create summaries"): graded from the evidence it
    searched and the three summaries it just drafted. It is held as PENDING until those summaries are applied to the employer (the
    verify phase records the answer, the apply layer applies it); settle_pending() then makes it the employer's grade."""
    g = json.loads(Path(path).read_text().strip().splitlines()[0])
    k = str(g.get('key', key)).replace('## ', '', 1).strip()
    if k != key:
        raise SystemExit(f'the line is for {k!r}, not {key!r}')
    problems = line_problems(g) + EV.proof_problems(key, g)      # the summary writer's own grade needs the same proof (run: python3 python/rubric/evidence.py KEY)
    if not problems:   # every graded employer also gets its three category types (rubricCategories.md): the same worker names them
        import rubric_categories
        problems = rubric_categories.problems(g.get('categories')) if g.get('categories') is not None else ['categories: required, exactly three tokens from rubricCategories.md (real categories first, then none)']
    if problems:
        raise SystemExit('REJECTED: ' + '; '.join(problems))
    s = server_ro()
    exists = s.execute('SELECT 1 FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
    s.close()
    if not exists:
        raise SystemExit(f'no employer {key!r}')
    db = connect()
    with db:
        db.execute('INSERT OR REPLACE INTO pending (key, version, rubric_hash, impact, qol, org, overall, hide, why, worker, at, evidence_sha, evidence_n, evidence_receipt, evidence_cited) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (key, RUBRIC_VERSION, rubric_hash(), g['impact'], g['qol'], g['org'], g['overall'], g['hide'], str(g['why']).strip()[:1200], worker, time.time(), EV.digest(key), EV.count(key), EV.receipt(key), json.dumps(g.get('cited') or [])))
        import rubric_categories
        rubric_categories.conn()
        c3 = g['categories']
        db.execute('INSERT OR REPLACE INTO categories (key, c1, c2, c3, worker, at) VALUES (?,?,?,?,?,?)', (key, c3[0], c3[1], c3[2], worker, time.time()))
    return True


def settle_pending():
    """Pending grades whose new summaries have been applied (a hand answer applied to the employer after the grade was filed, and the employer
    shows three summaries on a prompt the site shows) become the employer's grade for this version, replacing a grade made from its older
    summaries. Returns how many."""
    db = connect()
    rows = db.execute('SELECT key, version, rubric_hash, impact, qol, org, overall, hide, why, worker, at, evidence_sha, evidence_n, evidence_receipt, evidence_cited FROM pending').fetchall()
    if not rows:
        return 0
    s = server_ro()
    n = 0
    for key, version, rh, i, q, o, ov, h, why, worker, at, esha, en, erec, ecit in rows:
        if version != RUBRIC_VERSION:
            continue
        applied = s.execute("SELECT MAX(applied_at_ms) FROM ai_batch_items WHERE key = ? AND task = 'company-ai' AND local_id LIKE 'hand-%'", (key,)).fetchone()[0] or 0
        if applied <= at * 1000:
            continue
        r_ = s.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary, prompt_version, scorecard_pipeline_version FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not r_ or not (r_[0] and r_[1] and r_[2]) or not meets_min_prompt(r_[3]):
            continue
        with db:
            db.execute('INSERT OR REPLACE INTO grades (key, version, rubric_hash, impact, qol, org, overall, hide, why, worker, source, pipeline_version, summaries_sha, graded_at, evidence_sha, evidence_n, evidence_receipt, evidence_cited) '
                       'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (key, version, rh, i, q, o, ov, h, why, worker, 'new_summaries', r_[4] or '', summaries_hash(r_[0], r_[2], r_[1]), time.time(), esha, en, erec, ecit))
            db.execute('DELETE FROM pending WHERE key = ?', (key,))
        n += 1
    s.close()
    return n


def release(sheet):
    """Put a sheet's ungraded employers back in the queue (a worker died or gave up): the attempt stays counted."""
    db = connect()
    keys = json.loads(db.execute('SELECT keys FROM sheets WHERE id = ?', (sheet,)).fetchone()[0])
    with db:
        for k in keys:
            if not db.execute('SELECT 1 FROM grades WHERE key = ? AND version = ?', (k, RUBRIC_VERSION)).fetchone():
                db.execute("UPDATE claims SET state = 'retry' WHERE key = ?", (k,))
    return len(keys)


# -- status, export, checks ----------------------------------------------------------------------------------------------

def status():
    db = connect()
    now = time.time()
    n = db.execute('SELECT COUNT(*) FROM grades WHERE version = ?', (RUBRIC_VERSION,)).fetchone()[0]
    hour = db.execute('SELECT COUNT(*) FROM grades WHERE version = ? AND graded_at > ?', (RUBRIC_VERSION, now - 3600)).fetchone()[0]
    ten = db.execute('SELECT COUNT(*) FROM grades WHERE version = ? AND graded_at > ?', (RUBRIC_VERSION, now - 600)).fetchone()[0]
    q = db.execute('SELECT COUNT(*) FROM queue q LEFT JOIN grades g ON g.key = q.key AND g.version = ? WHERE g.key IS NULL', (RUBRIC_VERSION,)).fetchone()[0]
    open_ = db.execute("SELECT COUNT(*) FROM claims WHERE state = 'open' AND at > ?", (now - CLAIM_TTL,)).fetchone()[0]
    failed = db.execute('SELECT COUNT(*) FROM claims WHERE attempts >= ? AND state != "done"', (MAX_ATTEMPTS,)).fetchone()[0]
    hidden = db.execute('SELECT COUNT(*) FROM grades WHERE version = ? AND hide = 1', (RUBRIC_VERSION,)).fetchone()[0]
    return {'rubricVersion': RUBRIC_VERSION, 'graded': n, 'lastHour': hour, 'last10min': ten, 'ratePerHour': max(hour, ten * 6),
            'queued': q, 'claimedOpen': open_, 'setAside': failed, 'hidden': hidden}


def export(path=EXPORT):
    """The file the server reads (server/cache/rubric_grades.json): the grades at the current version by employer key, plus `order`:
    employers by rubric overall, highest first, then every employer without one by vibe grade (the order of dev_reader_grades.json)."""
    settle_pending()
    db = connect()
    grades = {}
    for key, version, rh, i, q, o, ov, h, why, src, pv, at, shash, esha, en, erec, ecit in db.execute(
            'SELECT key, version, rubric_hash, impact, qol, org, overall, hide, why, source, pipeline_version, graded_at, summaries_sha, evidence_sha, evidence_n, evidence_receipt, evidence_cited FROM grades WHERE version = ?',
            (RUBRIC_VERSION,)):
        grades[key] = {'impact': i, 'qol': q, 'org': o, 'overall': ov, 'hide': h, 'version': version, 'rubricHash': rh, 'why': why,
                       'source': src, 'pipelineVersion': pv, 'gradedAt': int(at), 'summariesHash': shash,
                       'evidenceHash': esha, 'evidenceSeen': en, 'evidenceReceipt': erec, 'evidenceCited': json.loads(ecit) if ecit else []}
    try:   # the three category types of each graded employer (rubricCategories.md), kept beside the grades
        import rubric_categories
        cats = rubric_categories.categories_of(db)
        for key, g in grades.items():
            if key in cats:
                g['categories'] = cats[key]
    except Exception as error:
        print(f'export: categories not attached: {error}', file=sys.stderr)
    rebalance = None
    try:   # the post-score re-balance (rubric_rebalance.py): balanced numbers replace the raw ones, which travel as `raw`
        import rubric_rebalance
        rebalance = rubric_rebalance.apply(grades, db)
    except Exception as error:
        print(f'export: re-balance not applied: {error}', file=sys.stderr)
    ranked = sorted(grades, key=lambda k: (-grades[k]['overall'], -(WEIGHTS['impact'] * grades[k]['impact'] + WEIGHTS['qol'] * grades[k]['qol'] + WEIGHTS['org'] * grades[k]['org']), k))
    grades = {k: grades[k] for k in ranked}      # the file lists employers best first (ties by the weighted base): a reader that ranks by overall with a stable sort (go green: Thorn in the top 1%) sees the same order as `order`
    tail = []
    try:
        vibe = json.loads(VIBE_EXPORT.read_text())
        v = vibe.get('grades') or {}
        tail = [k for k in sorted(v, key=lambda k: (-(v[k].get('overall') or 0), k)) if k not in grades]
    except Exception:
        pass
    doc = {'about': 'Rubric grades (rubricGrading.md) by employer key, written by python/rubric/rubric_db.py export; the server only reads it.',
           'version': 1, 'rubricVersion': RUBRIC_VERSION, 'rubricHash': rubric_hash(), 'exportedAt': int(time.time() * 1000),
           'count': len(grades), 'rebalance': rebalance, 'grades': grades, 'order': ranked, 'orderAfter': tail}
    tmp = Path(f'{path}.{os.getpid()}.tmp')   # one per process: two supervisors may export at once
    tmp.write_text(json.dumps(doc, ensure_ascii=False))
    os.replace(tmp, path)
    return len(grades)


def check():
    """[problem]: every stored grade passes the line checks; hashes match the rubric; the queue is in priority order; the grading has
    no gap from the top (the first floor(2n/3) queue positions, n = employers graded, are all graded or set aside)."""
    db = connect()
    problems = []
    rh = rubric_hash()
    for key, i, q, o, ov, h, why, ghash in db.execute('SELECT key, impact, qol, org, overall, hide, why, rubric_hash FROM grades WHERE version = ?', (RUBRIC_VERSION,)):
        p = line_problems({'impact': i, 'qol': q, 'org': o, 'overall': ov, 'hide': h, 'why': why})
        if p:
            problems.append(f'{key}: {"; ".join(p)}')
        if ghash != rh:
            problems.append(f'{key}: graded with another text of the rubric ({ghash}, now {rh}); bump the version')
            break
    prev = None
    for pos, pri_, jobs in db.execute('SELECT pos, priority, jobs FROM queue ORDER BY pos'):
        if prev is not None and (pri_, jobs) > prev:
            problems.append(f'queue out of order at position {pos}')
            break
        prev = (pri_, jobs)
    n = db.execute('SELECT COUNT(*) FROM grades WHERE version = ?', (RUBRIC_VERSION,)).fetchone()[0]
    window = (2 * n) // 3
    gaps = db.execute(
        """SELECT q.key FROM queue q LEFT JOIN grades g ON g.key = q.key AND g.version = ? LEFT JOIN claims c ON c.key = q.key
           WHERE q.pos < ? AND g.key IS NULL AND NOT (c.state = 'open' AND c.at > ?) AND NOT COALESCE(c.attempts, 0) >= ?
           LIMIT 5""", (RUBRIC_VERSION, window, time.time() - CLAIM_TTL, MAX_ATTEMPTS)).fetchall()
    if gaps:
        problems.append(f'grading left gaps inside the first {window} positions: {[k for (k,) in gaps]}')
    return problems


def current_hashes(keys=None):
    """{key: summaries_hash of the employer's CURRENT stored summaries} for the graded employers (or these keys)."""
    db = connect()
    keys = keys or [k for (k,) in db.execute('SELECT key FROM grades WHERE version = ?', (RUBRIC_VERSION,))]
    s = server_ro()
    out = {}
    for key in keys:
        r = s.execute('SELECT ai_impact_summary, employee_qol_summary, ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if r:
            out[key] = summaries_hash(r[0], r[1], r[2])
    s.close()
    return out


def backfill_summaries_hash():
    """Sets every current-version grade's hash to the hash of the employer's current summaries (the owner, 2026-11-09: "you can backfill the hashes so that this test passes")."""
    db = connect()
    cur = current_hashes()
    changed = 0
    with db:
        for key, h in cur.items():
            changed += db.execute('UPDATE grades SET summaries_sha = ? WHERE key = ? AND version = ? AND summaries_sha != ?', (h, key, RUBRIC_VERSION, h)).rowcount
    return len(cur), changed


def _ce_one(row):
    """One graded employer's evidence proof (a worker process): skip (hidden) | missing | changed | pass."""
    key, esha, erec, en, hide = row
    if hide == 1:
        return 'skip'
    if not erec:
        return 'missing'
    return 'pass' if EV.stored_ok(key, esha, erec, en) else 'changed'


def check_evidence():
    """The green check "every rubric score was made by a grader that saw all the search evidence": for every graded, not hidden employer at the current version, the grade carries a
    receipt that matches the employer's evidence now (the evidence has not changed since, and the grader echoed the receipt, the source count and at least two cited sources).
    Optimize go green (2026-11-20): chunks of 100 employers in worker processes with the chunk memory (it was one serial loop of 87 s: every employer's evidence hashed in turn); the results are the single-pass ones."""
    import os
    if EV.SUMMARIES_ONLY:      # the owner, 2026-12-13 (rubric 1.8.0: graders see the summaries only): no grade carries or needs evidence proof, so every grade passes this check
        _db = connect()
        _keys = [k for (k,) in _db.execute('SELECT key FROM grades WHERE version = ?', (RUBRIC_VERSION,))]
        return {'graded': len(_keys), 'withoutProof': 0, 'proofOutOfDate': 0, 'examples': [], 'failing': {}, 'passing': _keys}
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'lean'))
    import chunkmemo as CM
    db = connect()
    rows = [(key, esha, erec, en, hide) for key, esha, erec, en, hide in db.execute('SELECT key, evidence_sha, evidence_receipt, evidence_n, hide FROM grades WHERE version = ?', (RUBRIC_VERSION,))]
    res, _st = CM.run('rubric_check_evidence', rows, _ce_one, lambda r: '|'.join(str(x) for x in r), lambda x: x != 'changed', max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], per_key=True, reach=(__file__, ['_ce_one'], 'rubric_check_evidence'))
    n, missing, changed, ex, failing, passing = 0, 0, 0, [], {}, []
    for row, st in zip(rows, res):
        key = row[0]
        if st == 'skip':
            continue
        n += 1
        if st == 'missing':
            missing += 1
            failing[key] = 'no proof'
            if len(ex) < 8:
                ex.append(f'{key}: graded without proof that the grader saw the search evidence')
        elif st == 'changed':
            changed += 1
            failing[key] = 'proof out of date'
            if len(ex) < 8:
                ex.append(f'{key}: its proof does not match the search evidence now (the evidence changed after it was graded)')
        else:
            passing.append(key)
    return {'graded': n, 'withoutProof': missing, 'proofOutOfDate': changed, 'examples': ex, 'failing': failing, 'passing': passing}


_PM = {}
_PM_FILE = HERE.parent / 'lean' / 'scan_cache' / 'stale_proof_ok.json'


def _proof_memo_ctx():
    """Optimizer 2026-12-04 (speed only): the inputs every employer's proof check shares: the evidence code and secret, and the invalid-source set. A memo of employers whose proof matched is reused only under the same ctx and the same per-employer stamp (the raw stored source text, its invalid items and the stored proof); a failing employer is never memoised."""
    import inspect
    code = ''.join(inspect.getsource(f) for f in (EV.text, EV.items, EV.raw_items, EV.server_sources, EV.digest, EV.count, EV.stored_ok))
    bad = hashlib.sha1('\n'.join(sorted(EV.invalid_urls())).encode()).hexdigest()
    return hashlib.sha1((code + bad + EV._secret().decode() + str(EV.SERVER_EXCERPT)).encode()).hexdigest()[:16]


def _proof_stamp(key):
    c = EV._lean_conn()
    a = c.execute('SELECT sources FROM answers WHERE key = ?', (key,)).fetchone()
    b = c.execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
    parts = [a[0] if a else None, b[0] if b else None]
    if not (a and a[0] and json.loads(a[0])) and not (b and b[0] and json.loads(b[0])):
        s = EV._server_conn()
        parts.append(s.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone())
        parts.append(s.execute('SELECT scorecard_json FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone())
    parts.append(sorted(EV.invalid_items(key)))
    return hashlib.sha1(repr(parts).encode('utf-8', 'replace')).hexdigest()[:20]


def _proof_ok(key, row):
    if not _PM:
        ctx = _proof_memo_ctx()
        try:
            d = json.loads(_PM_FILE.read_text())
            rows = d['rows'] if d.get('ctx') == ctx else {}
        except Exception:
            rows = {}
        _PM.update({'ctx': ctx, 'rows': rows, 'dirty': False})
    try:
        stamp = _proof_stamp(key) + '|' + repr(tuple(row))
    except Exception:
        return EV.stored_ok(key, row[0], row[1], row[2])
    if _PM['rows'].get(key) == stamp:
        return True
    ok = EV.stored_ok(key, row[0], row[1], row[2])
    if ok:
        _PM['rows'][key] = stamp
        _PM['dirty'] = True
    return ok


def _proof_memo_save():
    if _PM.get('dirty'):
        try:
            _PM_FILE.write_text(json.dumps({'ctx': _PM['ctx'], 'rows': _PM['rows']}))
        except Exception:
            pass
    _PM.clear()


def stale(regrade=False, qol=False, keys=None):
    """The graded employers whose summaries changed after their score (hash mismatch). regrade=True retires each stale grade (kept as a `<version>-superseded-<time>` row)
    and queues exactly these employers for a new grade by the normal workers; their new grade carries the hash of the new summaries."""
    db = connect()
    cur = current_hashes()
    have = {k: h for k, h in db.execute('SELECT key, summaries_sha FROM grades WHERE version = ?', (RUBRIC_VERSION,))}
    hidden = {k for (k,) in db.execute('SELECT key FROM grades WHERE version = ? AND hide = 1', (RUBRIC_VERSION,))}      # the owner, 2026-11-09: hidden employers are not checked (nor regraded)
    proof = {k: (a, b_, c_) for k, a, b_, c_ in db.execute('SELECT key, evidence_sha, evidence_receipt, evidence_n FROM grades WHERE version = ?', (RUBRIC_VERSION,))}
    # a grade is also stale when its grader did not prove it saw ALL the search evidence (python/rubric/evidence.py; the owner, 2026-11-11), or the evidence changed since
    bad = sorted(k for k, h in cur.items() if k not in hidden and (have.get(k) != h or not _proof_ok(k, proof.get(k, ('', '', -1)))))
    _proof_memo_save()
    if qol:      # also regrade the employers whose QoL is off its review-site anchor with no named pull (the go green check "QoL follows the review-site rating"; the sheet prints the anchor)
        import qol_reviews as _Q
        aud = _Q.audit()
        extra = [k for k in list(aud['off']) + list(aud['unratedHigh']) + list(aud.get('unratedLow', {})) if k in have and k not in bad]
        bad = sorted(set(bad) | set(extra))
    if keys:      # employers an outlier reviewer sent back (python/lean/outlier.py, the owner's popup 2026-11-14): retired and queued by this same path, never by hand
        bad = sorted(set(bad) | {k for k in keys if k in have})
    if regrade and bad:
        tag = f'{RUBRIC_VERSION}-superseded-{time.strftime("%Y%m%d%H%M%S")}'
        q = ','.join('?' * len(bad))
        with db:
            db.execute(f'INSERT OR REPLACE INTO grades (key, version, rubric_hash, impact, qol, org, overall, hide, why, worker, source, pipeline_version, summaries_sha, graded_at) '
                       f'SELECT key, ?, rubric_hash, impact, qol, org, overall, hide, why, worker, source, pipeline_version, summaries_sha, graded_at FROM grades WHERE version = ? AND key IN ({q})', [tag, RUBRIC_VERSION, *bad])
            db.execute(f'DELETE FROM grades WHERE version = ? AND key IN ({q})', [RUBRIC_VERSION, *bad])
            db.execute(f'DELETE FROM claims WHERE key IN ({q})', bad)
        build_queue(bad, merge=True)
    return bad


FLAGS_CACHE = HERE.parent / 'lean' / 'scan_cache' / 'finding_flags.json'


def finding_flags():
    """{employer key: (states a lawsuit, states a negative finding)} for every employer in the server cache: a lawsuit is a lawsuit sentence of the summaries (lawsuits.is_lawsuit); a negative finding is a lawsuit or a cited
    sentence with serious or negative wording (style_rules.SERIOUS_TRIGGER / NEGSENT) that is not a review-site line and not a "found no" / "Not enough evidence" line. One definition for the Org floors (score_adjust) and for
    the go green check "Org health graded consistently" (the owner, 2026-12-01).
    Optimize go green (the owner, 2026-12-02): classifying every sentence of every employer took 71 s a run, so each employer's answer is remembered (scan_cache/finding_flags.json) under a hash of its three summaries; the
    whole memory is dropped when any classifying rule changes (the five patterns, the sentence splitter, is_lawsuit or this function)."""
    import inspect
    import sqlite3 as _sq
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lean'))
    import lean_db as _L
    import lawsuits as _W
    import style_rules as _SR
    rules = [(p.pattern, p.flags) for p in (_W.STRONG, _W.WEAK, _W.EXCLUDE, _W.TS_ABBREV, _SR.REVIEWISH, _SR.SERIOUS_TRIGGER, _SR.NEGSENT)]
    code = ''.join(inspect.getsource(fn) for fn in (_W.ts_split, _W.is_lawsuit, finding_flags))
    version = hashlib.sha1((repr(rules) + code).encode()).hexdigest()
    try:
        memo = json.loads(FLAGS_CACHE.read_text())
        memo = memo['rows'] if memo['version'] == version else {}
    except Exception:
        memo = {}
    sdb = _sq.connect(f'file:{_L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    out, kept, computed = {}, {}, 0
    for key, o, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        sha = hashlib.sha1(f'{o}\x00{i}\x00{q}'.encode('utf-8', 'replace')).hexdigest()[:20]
        hit = memo.get(key)
        if hit and hit[0] == sha:
            out[key] = (hit[1], hit[2])
            kept[key] = hit
            continue
        has_lawsuit = has_neg = False
        for text in (o, i, q):
            for s in _W.ts_split(text or ''):
                if not s or s.startswith('Not enough evidence') or 'found no ' in s[:90]:
                    continue
                if _W.is_lawsuit(s):
                    has_lawsuit = has_neg = True
                elif not _SR.REVIEWISH.search(s) and (_SR.SERIOUS_TRIGGER.search(s) or _SR.NEGSENT.search(s)):
                    has_neg = True
        out[key] = (has_lawsuit, has_neg)
        kept[key] = [sha, has_lawsuit, has_neg]
        computed += 1
    sdb.close()
    if computed or len(kept) != len(memo):
        try:
            FLAGS_CACHE.parent.mkdir(exist_ok=True)
            tmp = FLAGS_CACHE.with_suffix(f'.{os.getpid()}.tmp')
            tmp.write_text(json.dumps({'version': version, 'rows': kept}))
            os.replace(tmp, FLAGS_CACHE)
        except OSError:
            pass
    return out


def org_floors():
    """{employer key: the Org floor}: 70 when its summaries state no negative finding, 60 when they state no lawsuit, else 0 (rubric 1.7.0, section 6)."""
    import time as _t
    hit = _FLOOR_MEMO.get('v')
    if hit and _t.time() - hit[0] < 120:      # context() is built per filed sheet: the classification of the whole cache is kept two minutes
        return hit[1]
    v = {k: (70 if not neg else 60 if not law else 0) for k, (law, neg) in finding_flags().items()}
    _FLOOR_MEMO['v'] = (_t.time(), v)
    return v


_FLOOR_MEMO = {}


def org_consistency():
    """Org health graded consistently (the owner, 2026-12-01: "it looks like an issue of inconsistently grading org health ... no org health is lower than 60 if the employer has no lawsuits and no lower than 70 with no negative
    findings"): over the exported (re-balanced) grades of the visible employers, (a) an employer whose summaries state no lawsuit must have Org 60 or more, (b) an employer whose summaries state no negative finding (a cited sentence
    with serious or negative wording: style_rules.SERIOUS_TRIGGER / NEGSENT, not a review-site line and not a "found no" line) must have Org 70 or more. Returns {'graded', 'noLawsuit', 'noNegative', 'lowNoLawsuit': [...], 'lowNoNegative': [...]}."""
    doc = json.loads(Path(EXPORT).read_text())
    grades = doc.get('grades', {})
    out = {'graded': 0, 'noLawsuit': 0, 'noNegative': 0, 'lowNoLawsuit': [], 'lowNoNegative': []}
    flags = finding_flags()
    for key, (has_lawsuit, has_neg) in flags.items():
        g = grades.get(key)
        if not g or g.get('hide'):
            continue
        out['graded'] += 1
        org = g.get('org')
        if org is None:
            continue
        if not has_lawsuit:
            out['noLawsuit'] += 1
            if org < 60:
                out['lowNoLawsuit'].append([key, org])
        if not has_neg:
            out['noNegative'] += 1
            if org < 70:
                out['lowNoNegative'].append([key, org])
    return out


def promote(from_version, reason):
    """Carries every grade of `from_version` over to the current rubric version and text hash WITHOUT regrading (the owner, 2026-12-01, popup: "1.6.1 + carry grades"). It is only for a rubric change that cannot move a
    grade (here: four employer names removed from example rows, no anchor, rule or number changed): the grade rows, their pending / re-check rows and the re-balance's rows are relabelled to RUBRIC_VERSION and the new
    rubric_hash, and the promotion is recorded (table rubric_promotions: when, from, to, both hashes, how many grades, the reason) so the grades' provenance says plainly that they were carried, not regraded."""
    db = connect()
    new_hash = rubric_hash()
    db.execute('CREATE TABLE IF NOT EXISTS rubric_promotions (at REAL, from_version TEXT, to_version TEXT, from_hash TEXT, to_hash TEXT, grades INTEGER, reason TEXT)')
    old_hashes = sorted({h for (h,) in db.execute('SELECT DISTINCT rubric_hash FROM grades WHERE version = ?', (from_version,))})
    if from_version == RUBRIC_VERSION and set(old_hashes) <= {new_hash}:      # same version: allowed only to refresh the text hash of grades carried earlier in the same version's draft (2026-12-13, 1.8.0)
        raise SystemExit(f'nothing to promote: {from_version} is the current version')
    n = db.execute('SELECT COUNT(*) FROM grades WHERE version = ?', (from_version,)).fetchone()[0]
    with db:
        for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            cols = [c[1] for c in db.execute(f'PRAGMA table_info({t})')]
            if 'version' not in cols or t in ('rubric_promotions', 'rebalance_runs'):
                continue
            if t == 'grades':      # a current grade already stored for the same employer wins (never overwritten)
                db.execute('UPDATE OR IGNORE grades SET version = ?, rubric_hash = ? WHERE version = ?', (RUBRIC_VERSION, new_hash, from_version))
            elif 'rubric_hash' in cols:
                db.execute(f'UPDATE OR IGNORE {t} SET version = ?, rubric_hash = ? WHERE version = ?', (RUBRIC_VERSION, new_hash, from_version))
            else:
                db.execute(f'UPDATE OR IGNORE {t} SET version = ? WHERE version = ?', (RUBRIC_VERSION, from_version))
        db.execute('INSERT INTO rubric_promotions VALUES (?,?,?,?,?,?,?)', (time.time(), from_version, RUBRIC_VERSION, ','.join(old_hashes), new_hash, n, reason))
    left = db.execute('SELECT COUNT(*) FROM grades WHERE version = ?', (from_version,)).fetchone()[0]
    return n, left


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('build-queue'); p.add_argument('--keys', help='a JSON list of employer keys to queue in that order (a test run)')
    p = sub.add_parser('claim'); p.add_argument('worker'); p.add_argument('--n', type=int, default=SHEET_SIZE)
    p = sub.add_parser('file'); p.add_argument('sheet'); p.add_argument('path'); p.add_argument('--worker')
    p = sub.add_parser('release'); p.add_argument('sheet')
    p = sub.add_parser('grade-new'); p.add_argument('key'); p.add_argument('path'); p.add_argument('--session'); p.add_argument('--who', default='writer')
    sub.add_parser('settle')
    p = sub.add_parser('retry'); p.add_argument('--keys', required=True, help='a JSON file of ungraded employer keys whose lease history is cleared so they are served again')
    p = sub.add_parser('claim-recheck'); p.add_argument('worker'); p.add_argument('--n', type=int, default=SHEET_SIZE)
    sub.add_parser('quality')
    sub.add_parser('status')
    sub.add_parser('export'); sub.add_parser('backfill-summaries-hash'); sub.add_parser('restore-raw-hashes'); p = sub.add_parser('stale'); p.add_argument('--regrade', action='store_true'); p.add_argument('--qol', action='store_true'); p.add_argument('--keys', help='a JSON file with employer keys to retire and regrade')
    p = sub.add_parser('promote'); p.add_argument('--from-version', required=True); p.add_argument('--reason', required=True)
    p = sub.add_parser('orgcheck'); p.add_argument('--json', action='store_true')
    sub.add_parser('check')
    sub.add_parser('check-evidence')
    p = sub.add_parser('evidence'); p.add_argument('key')
    a = ap.parse_args(argv)
    if a.cmd == 'build-queue':
        print(f"queued {build_queue(json.loads(Path(a.keys).read_text()) if a.keys else None)} employers")
    elif a.cmd == 'claim':
        r = claim(a.worker, a.n)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a.cmd == 'grade-new':
        grade_new(a.key, a.path, a.who)
        print(f'pending: {a.key} (it becomes the employer\'s grade when its new summaries are applied)')
    elif a.cmd == 'retry':      # 2026-12-01: probe claims used up the three attempts of six ungraded employers; only lease rows of employers with no current grade are cleared
        _ks = json.loads(Path(a.keys).read_text())
        _db = connect()
        with _db:
            _n = sum(_db.execute('DELETE FROM claims WHERE key = ? AND NOT EXISTS (SELECT 1 FROM grades g WHERE g.key = ? AND g.version = ?)', (k, k, RUBRIC_VERSION)).rowcount for k in _ks)
        print(f'cleared {_n} leases')
    elif a.cmd == 'settle':
        print(f'settled {settle_pending()} pending grades')
    elif a.cmd == 'claim-recheck':
        r = claim_recheck(a.worker, a.n)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a.cmd == 'quality':
        print(json.dumps(quality()))
    elif a.cmd == 'file':
        r = file_grades(a.sheet, a.path, a.worker)
        print(f"stored {r['stored']}, already stored {r['skipped']}, rejected {len(r['bad'])}, still ungraded {len(r['missing'])}")
        if r['stored'] and __import__('random').random() < 0.5:      # the owner, 2026-11-15: nags that make the AI fix problems before the go green script flags them
            print('FOLLOW-UP nag for the MAIN THREAD (graders: ignore, finish your sheet): new rubric scores were just filed. Check their reasonableness BEFORE green flags them: the outlier rules (grades that disagree, a top Org beside '
                  'serious-matter words, Impact 80+ with no real chip, Org 30 or less with no serious matter in the org summary, anything under 15 or over 98), QoL against its review-site anchor (python3 python/rubric/qol_reviews.py; wrong-company pages go in '
                  'qol_wrong_entity.json), three legal chips, the evidence receipt and summaries hash (rubric_db.py stale), then `python3 python/rubric/rubric_rebalance.py run`. Read each flagged employer against its evidence; exempt only after reading.')
        for key, probs in r['bad']:
            print(f'  REJECTED {key}: {"; ".join(probs)}')
        if r['missing']:
            print('  UNGRADED:', ', '.join(r['missing'][:30]))
        sys.exit(0 if not r['bad'] and not r['missing'] else 3)
    elif a.cmd == 'release':
        print(f'released sheet {a.sheet}: {release(a.sheet)} employers checked')
    elif a.cmd == 'backfill-summaries-hash':
        n, changed = backfill_summaries_hash()
        print(f'{n} graded employers: {changed} hashes set to the hash of their current summaries')
    elif a.cmd == 'restore-raw-hashes':
        n, r_ = restore_raw_hashes()
        print(f'{n} graded employers: {r_} hashes restored to the raw summaries hash')
    elif a.cmd == 'orgcheck':
        r_ = org_consistency()
        if a.json:
            print(json.dumps({**r_, 'lowNoLawsuit': r_['lowNoLawsuit'][:200], 'lowNoNegative': r_['lowNoNegative'][:200], 'nLowNoLawsuit': len(r_['lowNoLawsuit']), 'nLowNoNegative': len(r_['lowNoNegative'])}))
        else:
            print(f"{r_['graded']} graded visible employers: {r_['noLawsuit']} state no lawsuit ({len(r_['lowNoLawsuit'])} have Org under 60), {r_['noNegative']} state no negative finding ({len(r_['lowNoNegative'])} have Org under 70)")
            for k_, o_ in r_['lowNoLawsuit'][:6] + r_['lowNoNegative'][:6]:
                print(f'  {k_}: Org {o_}')
    elif a.cmd == 'promote':
        n_, left_ = promote(a.from_version, a.reason.replace('~', ' '))
        print(f'promoted {n_} grades from {a.from_version} to {RUBRIC_VERSION} (rubric hash {rubric_hash()}); {left_} left under {a.from_version}')
    elif a.cmd == 'check-evidence':
        print(json.dumps(check_evidence()))
    elif a.cmd == 'evidence':
        print(EV.block(a.key))
    elif a.cmd == 'stale':
        bad = stale(a.regrade, a.qol, json.load(open(a.keys)) if a.keys else None)
        print(json.dumps({'staleScores': len(bad), 'sample': bad[:10], 'queuedForRegrade': bool(a.regrade and bad)}))
    elif a.cmd == 'status':
        print(json.dumps(status()))
    elif a.cmd == 'export':
        print(f'exported {export()} grades to {EXPORT}')
    elif a.cmd == 'check':
        problems = check()
        print('rubric check: ' + ('OK' if not problems else f'{len(problems)} problem(s)'))
        for p in problems:
            print('  ' + p)
        sys.exit(1 if problems else 0)


if __name__ == '__main__':
    main()
