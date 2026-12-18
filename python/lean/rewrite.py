"""Rewrite + rescore (the owner, 2026-11-16: "if the daemon receives a rewrite, it should immediately prompt the agent to score using the latest rubric. A rewrite without a rescore is rejected. Then the score and the
rewrite are compared against all the tests / requirements").

REDESIGNED 2026-11-17 (the owner: "submitted rewrites should apply immediately (no queue) and then be added to the scoring queue only if we've passed step 8 in the last 60 minutes"): a rewrite that passes vet.admit is WRITTEN AT ONCE by its tool; vet.admit then puts the employer on the scoring queue (pending_rewrites holds only the key, no text) when step 8 passed within 60 minutes, else nothing is queued and step 8's bulk regrade scores it. The scoring agent grades the employer's CURRENT stored summaries and the grade is stored only for exactly that text (hash check). The text below describes the older staged-text flow; the agent's steps are unchanged:

A summary rewrite from a writer tool (addfacts, cleanup, negatives, whatitdoes, serious, handfix) was never stored on its own. vet.admit staged it here and answered `RESCORE REQUIRED` with the instructions; the agent then

    bash python/lean/dbc.sh py lean/rewrite.py sheet KEY              # the grading sheet: the NEW summaries (and the computed review-site line), no search evidence (rubric 1.8.0), under the latest rubric
    bash python/lean/dbc.sh py lean/rewrite.py file KEY OUT_FILE WORKER   # one JSON line: the score of the rewrite

and only then are the rewrite and its score stored TOGETHER, after both pass every check: the rewrite passes the whole vetting (vet.admit, commit mode), the score passes rubric_db's own checks (scale, formula, hide, evidence proof,
QoL anchor, categories) and vet.admit_grade (chips, exceptional minimums). The stored grade carries the hash of the NEW summaries, so it is never stale. A staged rewrite that is not scored within 2 hours is discarded.

    bash python/lean/dbc.sh py lean/rewrite.py status                  # the staged rewrites
    bash python/lean/dbc.sh py lean/rewrite.py discard KEY             # drop one
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
TTL = 6 * 3600      # a staged rewrite waits for its rescore up to 6 hours (the rescore queue is long: 2 hours would discard work still in line)
OFF = HERE / 'rewrite_rescore.off'      # the owner's switch: while this file exists a rewrite is stored without a rescore (never create it from a worker)
COLS = {'org': ('ai_summary', 'org_summary'), 'qol': ('employee_qol_summary', 'qol_summary'), 'impact': ('ai_impact_summary', 'impact_summary')}
LINE = ('{"key": "KEY", "impact": 0-100, "qol": 0-100, "org": 0-100, "overall": 0-100, "hide": 0 or 1, "why": "one reason line", '
        '"categories": ["<token>", "<token>", "<token>"]}')


import threading
_TLR = threading.local()      # the self-test forces the gate open for its own thread only
STEP8_STAMP = HERE / 'work' / 'step8_pass.at'
STEP8_WINDOW = 3600      # the owner, 2026-11-17: a rewrite is rescored at once only when go green step 8 (all scoring) passed within the last 60 minutes; otherwise it is stored unscored and the grades are redone in bulk when go green reaches step 8


def note_step8():
    """Called by the daemon every 30 s: a green_progress.json that shows step 8 green stamps the time (the progress file is overwritten by later runs, the stamp is not)."""
    try:
        p = json.loads((HERE.parents[1] / 'server' / 'cache' / 'green_progress.json').read_text())
        if p.get('handReviewBatch') is not None:
            return      # a hand review batch marks step 8 pass without running it: that is no proof the scoring is fresh
        if any(s.get('step') == 6 and s.get('status') == 'green' for s in p.get('steps', [])):
            at = p.get('updatedAt', 0) / 1000.0 or time.time()
            old = float(STEP8_STAMP.read_text()) if STEP8_STAMP.exists() else 0
            if at > old:
                STEP8_STAMP.parent.mkdir(exist_ok=True)
                STEP8_STAMP.write_text(str(at))
    except Exception:
        pass


def step8_recent():
    try:
        return time.time() - float(STEP8_STAMP.read_text()) < STEP8_WINDOW
    except Exception:
        return False


def required():
    f = getattr(_TLR, 'force', None)      # the self-test's own thread forces the gate (checked before the owner's switch)
    if f is not None:
        return f
    if OFF.exists():
        return False
    return step8_recent()


SUMMARY_CAPS = {'impact': 3500 - 120, 'qol': 3500, 'org': 15000}      # impact is judged AS SERVED (the identity lead adds up to ~120 characters)


def store_direct(key, texts):
    """Writes summary texts straight to both databases (no score: the gate is closed or the edit is a guard's own repair); the grades turn stale and step 8 regrades them. The two databases are written one AFTER the other, each in its own short transaction (never holding one write lock while waiting for the other: filings take them in the other order and the two waited out the 120 s busy timeout, a 125 s lock hold in step 1)."""
    import lean_db as L
    ldb = L.connect()
    for field, text in texts.items():
        if field in COLS:
            ldb.execute(f'UPDATE answers SET {COLS[field][1]} = ? WHERE key = ?', (text, key))
    ldb.commit()
    wdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    wdb.execute('PRAGMA busy_timeout=120000')
    for field, text in texts.items():
        if field in COLS:
            wdb.execute(f'UPDATE scraped_employer_cache SET {COLS[field][0]} = ?, updated_at_ms = ? WHERE employer_key = ?', (text, int(time.time() * 1000), key))
    wdb.commit()
    wdb.close()


QUEUE_DB = None      # the self-test points the scoring queue (pending_rewrites, rescore_claims) at a scratch file so it never contends with the pools for lean.sqlite's write lock (2026-12-03); None = lean.sqlite


def _db():
    import lean_db as L
    c = sqlite3.connect(str(QUEUE_DB or L.DB), timeout=60)
    c.execute('PRAGMA busy_timeout=60000')
    if QUEUE_DB:
        c.execute('PRAGMA journal_mode=WAL')      # a scratch queue: readers never block its writer (a cursor another test left open held the lock for the whole timeout)
    c.execute('CREATE TABLE IF NOT EXISTS pending_rewrites (key TEXT PRIMARY KEY, tool TEXT, new_json TEXT, at REAL)')
    try:      # first_at: when the employer FIRST entered the queue; a later edit merges into the same row and must not send it to the back (the owner, 2026-11-17)
        c.execute('ALTER TABLE pending_rewrites ADD COLUMN first_at REAL')
    except sqlite3.Error:
        pass
    return c


def stored_text(key):
    import lean_db as L
    c = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=30)
    r = c.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
    c.close()
    return {'impact': (r[0] if r else '') or '', 'org': (r[1] if r else '') or '', 'qol': (r[2] if r else '') or ''}


def enqueue(key, tool):
    """Puts the employer on the scoring queue (pending_rewrites: key, tool, time; no text). The rewrite itself is ALREADY stored (the owner, 2026-11-17: submitted rewrites apply at once, there is no queue of texts to flush); the queue only says "this employer's stored summaries need a score". Called by vet.admit only while step 8 passed within the last 60 minutes; the employer keeps its place when edited again."""
    c = _db()
    row = c.execute('SELECT tool, COALESCE(first_at, at) FROM pending_rewrites WHERE key = ?', (key,)).fetchone()
    first_at = row[1] if row else time.time()
    if row and row[0] != tool:
        import vet as _vm
        if row[0] not in _vm.MECHANICAL or tool not in _vm.MECHANICAL:
            tool = 'cleanup'
    c.execute('INSERT OR REPLACE INTO pending_rewrites (key, tool, new_json, at, first_at) VALUES (?,?,?,?,?)', (key, tool, '{}', time.time(), first_at))
    c.commit()
    c.close()


def staged(key):
    """The employer's CURRENT stored summaries when it is on the scoring queue (None when it is not queued or has waited over 6 hours): the text the grader sees and the grade is stored for."""
    c = _db()
    row = c.execute('SELECT at FROM pending_rewrites WHERE key = ?', (key,)).fetchone()
    c.close()
    if not row or time.time() - row[0] > TTL:
        return None
    return stored_text(key)


def stale_staged(minutes=30):
    """(how many staged rewrites have waited over `minutes` for a rescore, the oldest one's age in minutes)."""
    c = _db()
    row = c.execute('SELECT COUNT(*), MIN(at) FROM pending_rewrites WHERE at < ? AND at > ?', (time.time() - minutes * 60, time.time() - TTL)).fetchone()
    c.close()
    return (row[0] or 0, round((time.time() - row[1]) / 60) if row[1] else 0)


def tool_of(key):
    c = _db()
    row = c.execute('SELECT tool FROM pending_rewrites WHERE key = ?', (key,)).fetchone()
    c.close()
    return row[0] if row else ''


def discard(key):
    c = _db()
    c.execute('DELETE FROM pending_rewrites WHERE key = ?', (key,))
    c.commit()
    c.close()


def instructions(key):
    from rubric_version import RUBRIC_VERSION
    return (f'RESCORE REQUIRED (the owner, 2026-11-16): the rewrite of {key} is STAGED, not stored, and it is NOT a rejection. A rewrite is stored only together with a score under the latest rubric (rubricGrading.md, version {RUBRIC_VERSION}); '
            f'a rescore pool grades it (lean/rewrite.py claim / filesheet); an unscored rewrite is discarded after 6 hours. Do not rewrite the text and do not score it yourself unless you are a rescore worker.')



SETTLE = 300      # a staged text is claimed only 5 minutes after its LAST edit: later fixes of the same employer merge into it first, so one rescore covers them all


def text_sha(key):
    """The hash of the employer's stored summaries (the same hash a grade carries)."""
    import rubric_db as R
    t = stored_text(key)
    return R.summaries_hash(t['impact'], t['qol'], t['org'])


def claim(worker, n=3):
    """The next staged rewrites nobody holds (a claim older than 10 minutes is free): one JSON {sheet_file, out_file, keys}; each key's grading sheet is in sheet_file, each grade goes on one line of out_file."""
    c = _db()
    c.execute('CREATE TABLE IF NOT EXISTS rescore_claims (key TEXT PRIMARY KEY, worker TEXT, at REAL)')
    try:      # the hash of the summaries the grader is given: a grade is stored only for exactly that text
        c.execute('ALTER TABLE rescore_claims ADD COLUMN sha TEXT')
    except sqlite3.Error:
        pass
    now = time.time()
    rows = c.execute('SELECT p.key FROM pending_rewrites p LEFT JOIN rescore_claims r ON r.key = p.key WHERE p.at > ? AND p.at < ? AND (r.key IS NULL OR r.at < ?) ORDER BY (p.tool = "addfacts"), COALESCE(p.first_at, p.at) LIMIT ?', (now - TTL, now - SETTLE, now - 600, n)).fetchall()
    keys = [k for (k,) in rows]
    for k in keys:
        c.execute('INSERT OR REPLACE INTO rescore_claims (key, worker, at, sha) VALUES (?,?,?,?)', (k, worker, now, text_sha(k)))
    c.commit()
    c.close()
    if not keys:
        return None
    sid = time.strftime('%Y%m%d-%H%M%S') + '-' + worker
    d = HERE / 'work'
    d.mkdir(exist_ok=True)
    (d / f'rescore-{sid}.md').write_text('\n\n'.join(sheet(k) for k in keys))
    return {'sheet_file': str(d / f'rescore-{sid}.md'), 'out_file': str(d / f'rescore-{sid}.jsonl'), 'keys': keys}


def file_sheet(path):
    out = []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        try:
            g = json.loads(line)
            k = str(g.get('key', '')).replace('## ', '', 1).strip()
        except Exception as error:
            out.append(f'REJECTED line: {error}')
            continue
        problems, stored = commit(k, g, g.get('worker', 'rescore'))
        out.append(f'{k}: stored with its rewrite' if stored else f'{k}: REJECTED (nothing stored, it stays staged): ' + ' | '.join(problems[:6]))
    return '\n'.join(out) or 'no lines'


def sheet(key):
    import rubric_db as R
    new = staged(key)
    if new is None:
        return f'no staged rewrite for {key} (it was never staged, already scored, or older than 6 hours)'
    s = R.server_ro()
    rows = R.block_rows(s, [key])
    s.close()
    if key not in rows:
        return f'no employer {key!r}'
    name, kind, what, run, staff, pv = rows[key]
    row = (name, kind, new.get('impact', what), new.get('org', run), new.get('qol', staff), pv)
    head = (f'RESCORE SHEET (the owner, 2026-11-16): grade THIS REWRITE (the summaries below are the proposed new ones; they are not stored yet) by the latest rubric, rubricGrading.md version {R.RUBRIC_VERSION}.\n'
            f'Grade from the three summaries only (rubric 1.8.0: no search evidence is shown). Answer with one JSON line: {LINE.replace("KEY", key)}\n')
    return head + R.block_text(key, row)


def commit(key, g, worker='', dry=False):
    """(problems, stored): checks the staged rewrite and its score together and stores both when everything passes (dry: checks only, stores nothing)."""
    import lean_db as L
    import evidence as EV
    import rubric_db as R
    import vet
    new = staged(key)
    if new is None:
        return ['no staged rewrite for this employer (it was never staged, already scored, or older than 6 hours): submit the rewrite first'], False
    try:      # a grade is stored only for exactly the text the grader was given (a later edit changes the hash: the employer stays queued and is scored again)
        _c = _db()
        _r = _c.execute('SELECT sha FROM rescore_claims WHERE key = ?', (key,)).fetchone()
        _c.close()
        if _r and _r[0] and _r[0] != text_sha(key):
            return ['the summaries were edited again while you graded them: nothing was stored, the employer stays on the scoring queue and will be graded again on its new text'], False
    except sqlite3.Error:
        pass
    problems = []
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    try:
        texts = dict(new)
        problems += ['the rewrite: ' + p for p in vet.admit(key, texts, 'rescore-commit', sdb, commit=True, mechanical=(tool_of(key) in vet.MECHANICAL))]
    finally:
        sdb.close()
    cats = g.get('categories')
    problems += R.line_problems(g) + EV.proof_problems(key, g) + R.qol_problems(key, g) + vet.admit_grade(key, g, cats)
    try:
        import rubric_categories as RC
        problems += RC.problems(cats) if cats is not None else ['categories: required, exactly three tokens from rubricCategories.md (real categories first, then none)']
    except Exception as error:
        problems.append(f'categories could not be checked: {error}')
    problems += [f'score line: {p}' for p in ([] if str(g.get('key', key)).replace('## ', '', 1).strip() == key else ['the line is for another employer'])]
    bad_text = [p for p in problems if p.startswith('the rewrite:')]
    if bad_text and not dry:      # a staged rewrite that no longer passes its own vetting (a source it cites was thrown out since, a rule changed) can never be stored: discard it and send the employer back to the writers (the daemon rebuilds their plans)
        discard(key)
        try:
            (HERE / 'work').mkdir(exist_ok=True)
            (HERE / 'work' / 'restage_due.at').write_text(time.strftime('%Y-%m-%d %H:%M:%S'))
        except OSError:
            pass
        return problems + ['THE STAGED REWRITE WAS DISCARDED and the employer goes back to the writers: it no longer passes the vetting'], False
    if problems or dry:
        return problems, False
    s = R.server_ro()
    rows = R.block_rows(s, [key])
    s.close()
    name, kind, what, run, staff, pv = rows[key]
    impact_t, org_t, qol_t = texts.get('impact', what), texts.get('org', run), texts.get('qol', staff)
    db = R.connect()
    with db:
        db.execute(
            'INSERT OR REPLACE INTO grades (key, version, rubric_hash, impact, qol, org, overall, hide, why, worker, source, pipeline_version, summaries_sha, graded_at, evidence_sha, evidence_n, evidence_receipt, evidence_cited) '
            'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (key, R.RUBRIC_VERSION, R.rubric_hash(), g['impact'], g['qol'], g['org'], g['overall'], g['hide'], str(g['why']).strip()[:1200], worker, 'rewrite', pv or '', R.summaries_hash(impact_t, qol_t, org_t), time.time(),
             EV.digest(key), EV.count(key), EV.receipt(key), json.dumps(g.get('cited') or [])))
        import rubric_categories
        rubric_categories.conn()
        db.execute('INSERT OR REPLACE INTO categories (key, c1, c2, c3, worker, at) VALUES (?,?,?,?,?,?)', (key, cats[0], cats[1], cats[2], worker, time.time()))
    ldb = L.connect()      # the summaries are already stored (rewrites apply at once): only the score is stored now
    ldb.execute('UPDATE answers SET impact = ?, qol = ?, org = ?, overall = ?, hide = ?, why = ?, categories = ? WHERE key = ?', (g['impact'], g['qol'], g['org'], g['overall'], g['hide'], str(g['why']).strip()[:1200], json.dumps(cats), key))
    ldb.commit()
    discard(key)
    try:      # a stored rewrite can change which evidence items are candidates: the daemon re-plans the item judging within minutes (the owner, 2026-11-17: no later step may leave step 4 red)
        (HERE / 'work').mkdir(exist_ok=True)
        (HERE / 'work' / 'judge_plan_due.at').write_text(time.strftime('%Y-%m-%d %H:%M:%S'))
    except OSError:
        pass
    return [], True


def file_score(key, path, worker=''):
    try:
        lines = [l for l in Path(path).read_text().splitlines() if l.strip()]
        g = json.loads(lines[0])
    except Exception as error:
        return f'REJECTED: the out file must hold one JSON line: {error}'
    problems, stored = commit(key, g, worker)
    if stored:
        return f'stored: the rewrite of {key} and its score together (the grade carries the hash of the new summaries)'
    return 'REJECTED (nothing was stored; the rewrite stays staged for 2 hours): ' + ' | '.join(problems[:8])


def main():
    a = sys.argv[1:]
    if a[:1] == ['sheet'] and len(a) >= 2:
        print(sheet(a[1].replace('~', ' ')))
    elif a[:1] == ['claim'] and len(a) >= 2:
        r = claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 3)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['filesheet'] and len(a) >= 2:
        print(file_sheet(a[1]))
    elif a[:1] == ['file'] and len(a) >= 3:
        print(file_score(a[1].replace('~', ' '), a[2], a[3] if len(a) > 3 else ''))
    elif a[:1] == ['discard'] and len(a) >= 2:
        discard(a[1].replace('~', ' '))
        print('discarded')
    elif a[:1] == ['status']:
        c = _db()
        rows = c.execute('SELECT key, tool, at FROM pending_rewrites ORDER BY at').fetchall()
        c.close()
        print(json.dumps({'staged': [{'key': k, 'tool': t, 'ageMin': round((time.time() - at) / 60)} for k, t, at in rows], 'required': required(), 'waitingOver30min': stale_staged()[0], 'oldestMin': stale_staged()[1]}))
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
