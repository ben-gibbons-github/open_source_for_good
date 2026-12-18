"""Random audits by code (the owner, 2026-10-26: "random audits chosen by code"; guardrails.md, "Random audits and holds").

    python3 python/audits.py status                       # the rolling error rate, the hold-all state, the open audits
    python3 python/audits.py next --session S             # a checker claims the next open audit and prints its answer
    python3 python/audits.py verdict LOCAL_ID ok|wrong --note "..." --session S
        ok: the answer's claims are all stated by the items it cites (the note's receipts: line proves the items read)
        wrong: the note says what is wrong; a checker hold is placed on the employer (checker_holds.py's record, source 'audit')

Routing (hand_score.py add calls route after a real add): an answer is audited when HMAC(gateway secret, "audit|LOCAL_ID") mod
N is 0, N = the guardrail_thresholds row audit_every_n (seed 5). The secret is the gateway's, so a writer cannot compute which
answers will be picked (it is the same file the receipts rely on).

Rolling error rate (the owner's rule): wrong / audited over the last 50 verdicts. Hold-all (hand_score's HOLD_ALL_HAND_ANSWERS = None,
the data-driven setting): ON while the rate is at least hold_all_error_rate (seed 0.10) with at least 30 verdicts in the window, or
while fewer than 30 verdicts exist. HOLD_ALL_HAND_ANSWERS True or False overrides it (the coordinator's flag).
The table audit_queue and the thresholds live in the receipts database (evidence_gateway.py) and the cache database
(ai_batch.CACHE_DB, guardrail_thresholds).
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import datetime
import hashlib
import hmac
import json
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ai_batch as ab  # noqa: E402
import sqlite_retry  # noqa: E402  (2026-10-27, item 10)
import checker_holds as ch  # noqa: E402
import evidence_gateway as eg  # noqa: E402

AUDIT_EVERY_CHECK = 'audit_every_n'
HOLD_ALL_CHECK = 'hold_all_error_rate'
SEEDS = {
    AUDIT_EVERY_CHECK: (5, 'owner 2026-10-26: random audits chosen by code: every Nth recorded hand answer is audited (chosen by an HMAC of its local id, so a writer cannot predict it)'),
    HOLD_ALL_CHECK: (0.10, 'owner 2026-10-26: hold every new answer until a sample is under 10% wrong'),
}
RATE_WINDOW = 50        # verdicts in the rolling error rate
MIN_AUDITS = 30         # below this many verdicts in the window, hold-all stays on
MIN_CHARS = 20          # a verdict's note says what was checked (and what is wrong)


def now_ms() -> int:
    return int(time.time() * 1000)


def ensure_seeds() -> None:
    """Seeds the two rows (INSERT OR IGNORE: the same rows the server seeds, GuardrailThresholds.ts). A database without the table
    (a test) is skipped."""
    try:
        db = sqlite_retry.connect(ab.CACHE_DB)   # 2026-10-27 (item 10): a seed write waits out a lock
        try:
            db.execute('CREATE TABLE IF NOT EXISTS guardrail_thresholds (check_name TEXT NOT NULL, scope TEXT NOT NULL, value REAL NOT NULL, '
                       'reason TEXT NOT NULL CHECK (length(trim(reason)) > 0), set_by TEXT NOT NULL, set_at TEXT NOT NULL, '
                       'PRIMARY KEY (check_name, scope))')
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            for check, (value, reason) in SEEDS.items():
                db.execute('INSERT OR IGNORE INTO guardrail_thresholds (check_name, scope, value, reason, set_by, set_at) '
                           "VALUES (?, 'global', ?, ?, 'seed', ?)", (check, value, reason, now))
            db.commit()
        finally:
            db.close()
    except sqlite3.Error:
        pass


def threshold(check: str, cache=None) -> float:
    """The row's value (the global row). `cache` is a connection the caller holds (hand_score's run database), read in place;
    without one the cache database is opened read only. The seed when the table or the row cannot be read (a test database, a
    database without the table): the same value the server seeds."""
    try:
        if cache is not None:
            row = cache.execute("SELECT value FROM guardrail_thresholds WHERE check_name = ? AND scope = 'global'", (check,)).fetchone()
        else:
            db = sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
            try:
                row = db.execute("SELECT value FROM guardrail_thresholds WHERE check_name = ? AND scope = 'global'", (check,)).fetchone()
            finally:
                db.close()
        if row is not None:
            return float(row[0])
    except Exception:   # the seed: see the docstring
        pass
    return float(SEEDS[check][0])


def audit_every_n(cache=None) -> int:
    return max(1, int(round(threshold(AUDIT_EVERY_CHECK, cache))))


def is_routed(secret: bytes, local_id: str, key: str, every: int) -> bool:
    """The HMAC pick: one answer in EVERY is audited, the same answer always the same way (for the same secret). The key is in the
    message too: one local id (hand-DATE-WHO) is shared by every employer that writer added that day."""
    digest = hmac.new(secret, f'audit|{local_id}|{key}'.encode('utf-8'), hashlib.sha256).digest()
    return int.from_bytes(digest[:8], 'big') % every == 0


def route(local_id: str, key: str, cited, writer: str, session: str = '', cache=None) -> bool:
    """Called after a real add: queues the answer for an audit when the pick says so. Returns True when it was queued."""
    ensure_seeds()
    every = audit_every_n(cache)
    secret = eg.load_secret(create=False)
    if not is_routed(secret, local_id, key, every):
        return False
    db = eg.connect()
    try:
        with db:
            cur = db.execute('INSERT OR IGNORE INTO audit_queue (local_id, key, writer, cited, routed_at_ms, status) VALUES (?, ?, ?, ?, ?, ?)',
                             (local_id, key, writer, json.dumps(sorted(set(int(n) for n in cited))), now_ms(), 'open'))
        return cur.rowcount == 1
    finally:
        db.close()


def route_released(local_id: str, key: str, cited) -> bool:
    """2026-10-27 (the owner's third fail line: more than 0.1% wrong after the reviewers): every released hand answer is queued for an
    audit at release, whatever the add-time pick said, so the rate after review can be measured (run_report.py --quality). An answer
    already queued keeps its row: an open add-time audit whose verdict comes after the release counts as a post-release audit. The writer
    is the answer's NAME (hand-DATE-NAME), so its own writer never audits it. Returns True when it was queued."""
    if not local_id.startswith('hand-'):
        return False
    writer = local_id.rsplit('-', 1)[-1]
    db = eg.connect()
    try:
        with db:
            cur = db.execute('INSERT OR IGNORE INTO audit_queue (local_id, key, writer, cited, routed_at_ms, status) VALUES (?, ?, ?, ?, ?, ?)',
                             (local_id, key, writer, json.dumps(sorted(set(int(n) for n in cited))), now_ms(), 'open'))
        return cur.rowcount == 1
    finally:
        db.close()


def hold_all_state(override=None, cache=None) -> dict:
    """{'on', 'rate', 'n', 'wrong', 'threshold', 'why', 'override'}: hold-all's state (see the module doc). override True/False wins.
    `cache`: the caller's connection to the cache database (the threshold is read there), when it has one."""
    limit = threshold(HOLD_ALL_CHECK, cache)
    db = eg.connect()
    try:
        rows = db.execute("SELECT verdict FROM audit_queue WHERE verdict IS NOT NULL ORDER BY verdict_at_ms DESC, local_id LIMIT ?",
                          (RATE_WINDOW,)).fetchall()
    finally:
        db.close()
    n = len(rows)
    wrong = sum(1 for (verdict,) in rows if verdict == 'wrong')
    rate = (wrong / n) if n else None
    if override is not None:
        on, why = bool(override), 'the coordinator override (HOLD_ALL_HAND_ANSWERS)'
    elif n < MIN_AUDITS:
        on, why = True, f'fewer than {MIN_AUDITS} audits in the window ({n})'
    elif rate >= limit:
        on, why = True, f'the rolling error rate {rate:.0%} is at least {limit:.0%}'
    else:
        on, why = False, f'the rolling error rate {rate:.0%} is under {limit:.0%}'
    return {'on': on, 'rate': rate, 'n': n, 'wrong': wrong, 'threshold': limit, 'why': why, 'override': override}


def coordinator_override():
    """hand_score's HOLD_ALL_HAND_ANSWERS (None: the data decides; True/False: the coordinator's override)."""
    import hand_score as hs
    return hs.HOLD_ALL_HAND_ANSWERS


def status_text() -> str:
    state = hold_all_state(coordinator_override())
    db = eg.connect()
    try:
        open_n = db.execute("SELECT COUNT(*) FROM audit_queue WHERE status IN ('open', 'claimed')").fetchone()[0]
        total = db.execute("SELECT COUNT(*) FROM audit_queue WHERE verdict IS NOT NULL").fetchone()[0]
    finally:
        db.close()
    rate = 'no audits yet' if state['rate'] is None else f"{state['rate']:.1%} wrong ({state['wrong']} of {state['n']})"
    lines = [f'rolling error rate (last {RATE_WINDOW} audits): {rate}',
             f'audits: {total} verdicts in all, {open_n} open or claimed; every {audit_every_n()}th recorded hand answer is audited',
             f'hold-all: {"ON" if state["on"] else "OFF"} ({state["why"]}; threshold {state["threshold"]:.0%}, {MIN_AUDITS} audits to judge)']
    return '\n'.join(lines)


def next_audit(session: str) -> str:
    """Claims the oldest open audit (or returns the one this checker already holds) and prints its answer."""
    db = eg.connect()
    try:
        who = eg.session_who(db, session)
        eg.authorise(session, 'audit')
        row = db.execute("SELECT local_id, key, cited FROM audit_queue WHERE status = 'claimed' AND checker = ? AND verdict IS NULL "
                         "ORDER BY claimed_at_ms LIMIT 1", (who,)).fetchone()
        # 2026-10-28 (au-batch1: checkers that called `next` again after their verdict left OHM Advisors, Celonis, Holmdel and Montefiore
        # claimed with no verdict): one verdict a session; a fresh session takes the next audit
        if row is None and db.execute("SELECT 1 FROM audit_queue WHERE session = ? AND status = 'verdict'", (session,)).fetchone():
            return 'This session has given its verdict: reply and stop (a new session takes the next audit).'
        if row is None:
            with db:
                db.execute('BEGIN IMMEDIATE')
                # a checker never claims an audit of an answer its own NAME wrote (the verdict refuses it too); a claim with no verdict for an
                # hour is open again; a released answer is audited first (run_report --quality counts audits after release only)
                stale = now_ms() - 3600 * 1000
                rows = db.execute("SELECT local_id, key, cited FROM audit_queue WHERE (status = 'open' OR (status = 'claimed' AND verdict IS NULL "
                                  "AND claimed_at_ms < ?)) AND (writer IS NULL OR lower(writer) != lower(?)) ORDER BY routed_at_ms, local_id LIMIT 2000",
                                  (stale, who)).fetchall()
                row = None
                if rows:
                    cache = sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
                    try:
                        released = {(r[0], r[1]) for r in cache.execute(
                            "SELECT local_id, key FROM ai_batch_review WHERE status = 'released' AND local_id IN (%s)" % ','.join('?' * len(rows)),
                            [r[0] for r in rows])}
                    finally:
                        cache.close()
                    # the newest release first (the current pipeline's accuracy), then the oldest open audit
                    picked = [r for r in rows if (r[0], r[1]) in released]
                    row = picked[-1] if picked else rows[0]
                if row is not None:
                    db.execute("UPDATE audit_queue SET status = 'claimed', checker = ?, session = ?, claimed_at_ms = ? WHERE local_id = ? AND key = ?",
                               (who, session, now_ms(), row[0], row[1]))
    finally:
        db.close()
    if row is None:
        return 'No open audit.'
    local_id, key, cited = row
    cache = sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
    try:
        answer = cache.execute('SELECT answer, employer_name FROM ai_batch_items WHERE local_id = ? AND key = ?', (local_id, key)).fetchone()
    finally:
        cache.close()
    text = answer[0] if answer and answer[0] else '(no answer text stored)'
    cites = json.loads(cited)
    return '\n'.join([
        f'AUDIT {local_id}  employer {key}  ({answer[1] if answer else "?"})',
        f'The answer cites items {", ".join(map(str, cites)) or "none"}. Open each whole: python3 python/evidence_gateway.py items "{key}" '
        + ','.join(map(str, cites)) + f' --session {session}',
        'The answer as stored:', text]
        + defaults_lines(text) + [
        f'Verdict: python3 python/audits.py verdict {local_id} ok|wrong --note "..." --session {session}  (the note needs a receipts: line)'])


def defaults_lines(text):
    """2026-10-28 (au-batch1: Piment Interim judged wrong over job_freedom=some and career_growth=some citing no item): the stored
    defaults, named as such (ai_batch.default_levels), so an auditor does not take them for claims."""
    try:
        return [line for line in ab.default_levels(json.loads(text)) if line]
    except Exception:  # noqa: BLE001
        return []


def verdict(local_id: str, result: str, note: str, session: str) -> str:
    if result not in ('ok', 'wrong'):
        raise SystemExit('the verdict is ok or wrong')
    note = (note or '').strip()
    if len(note) < MIN_CHARS:
        raise SystemExit(f'Say in --note what was checked and, for wrong, what is wrong (at least {MIN_CHARS} characters). Nothing recorded.')
    db = eg.connect()
    try:
        # 2026-10-28 (au-batch1, Montefiore's hand-2026-10-26-hk-9: an old worker id names answers of several employers): the row this
        # session claimed, else the only row of the id
        who_now = eg.session_who(db, session)
        rows = db.execute('SELECT key, cited, status, checker, writer FROM audit_queue WHERE local_id = ?', (local_id,)).fetchall()
        mine = [r for r in rows if r[2] == 'claimed' and (r[3] or '').casefold() == (who_now or '').casefold()]
        row = mine[0] if mine else (rows[0] if len(rows) == 1 else None)
        if rows and row is None:
            raise SystemExit(f'{local_id} names audits of several employers ({", ".join(r[0] for r in rows)}): claim it with audits.py next. Nothing recorded.')
        if row is None:
            raise SystemExit(f'{local_id}: not an audit. Nothing recorded.')
        key, cited_json, status, checker, writer = row
        if status == 'verdict':
            raise SystemExit(f'{local_id}: the audit has a verdict already. Nothing recorded.')
        eg.authorise(session, 'audit', key=key, local_id=local_id)   # the checker role; a refusal names the rule
        who = eg.session_who(db, session)
        if checker and checker.casefold() != who.casefold():
            raise SystemExit(f'{local_id} is claimed by {checker}, not {who}: claim it with audits.py next. Nothing recorded.')
        cited = json.loads(cited_json)
        problems, codes = eg.check_review('audit', key, session, note, cited)
        if problems:
            raise SystemExit('The verdict\'s receipts do not verify for this session:\n  ' + '\n  '.join(problems) + '\nNothing recorded.')
        eg.store_review('audit', local_id, key, session, who, cited, codes)
    finally:
        db.close()
    hold_id = None
    if result == 'wrong':
        hold_id = place_hold(local_id, key, who, session, cited, note)
    db = eg.connect()
    try:
        with db:
            db.execute("UPDATE audit_queue SET status = 'verdict', verdict = ?, checker = ?, session = ?, verdict_at_ms = ?, note = ? "
                       "WHERE local_id = ? AND key = ?", (result, who, session, now_ms(), note, local_id, key))
    finally:
        db.close()
    import suspensions as sus
    if result == 'wrong':
        sus.evaluate_after_wrong(local_id, key)
    if writer:
        sus.evaluate_worker_audits(writer)
    import run_log   # 2026-10-27 (safeguards J): the verdict is a run action with its session's run tag
    run_log.record('audit', session=session, who=who, key=key, local_id=local_id, outcome=result)
    text = f'audit {local_id} ({key}): {result}'
    if hold_id:
        text += f'; checker hold #{hold_id} placed'
    return text


def place_hold(local_id: str, key: str, who: str, session: str, cited, note: str) -> int:
    """A checker hold for a wrong verdict (checker_holds' record). The audited answer may be held (not live): the hold is written
    for it, and the live answer, if any, is reopened as checker_holds.hold does."""
    import stop_flag
    stop_flag.check('hold')
    ch_db = ch.connect()
    try:
        name_row = ch_db.execute('SELECT employer_name FROM ai_batch_items WHERE local_id = ? AND key = ? LIMIT 1', (local_id, key)).fetchone()
        name = name_row[0] if name_row else key
        with ch_db:
            cursor = ch_db.execute("INSERT INTO checker_holds (key, employer_name, held_by, reason, items, local_id, held_at_ms, session, source) "
                                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'audit')",
                                   (key, name, who, f'audit {local_id} (WRONG): {note}', ','.join(map(str, cited)), local_id, now_ms(), session))
            hold_id = cursor.lastrowid
    finally:
        ch_db.close()
    cache = ch.connect()
    try:
        live = ab.published_answers(cache).get(key)
    finally:
        cache.close()
    if live and live[0] != local_id:
        try:
            ab.reopen([key], note=f'audit {local_id} (WRONG): {note}')   # the live answer is put back under review too
        except SystemExit:
            pass
    import run_log   # 2026-10-27 (safeguards J): the hold, under the checker's session's run tag
    run_log.record('hold', session=session, who=who, key=key, local_id=local_id, ref=hold_id, outcome='open')
    return hold_id


def reopen_wrong(since_ms: int = 0) -> str:
    """2026-10-28 (the two review passes): a wrong audit verdict places a checker hold but leaves the answer live, where a reviewer cannot
    reach it (rv-batch20 found "No answers are held" for University of Maryland Global Campus and Yulius). Reopens the live answer of each
    employer with a wrong verdict (at or after since_ms) whose answer is not already held, so review pass 1 can fix it and clear the hold.
    A coordinator's act (JSFG_COORDINATOR_TOKEN); prints one line an employer."""
    db = eg.connect()
    try:
        rows = db.execute("SELECT DISTINCT key FROM audit_queue WHERE verdict = 'wrong' AND verdict_at_ms >= ?", (since_ms,)).fetchall()
    finally:
        db.close()
    run = ab.Run(large=False)
    held = {r[2] for r in ab.held_rows(run.db, {k for (k,) in rows})} if rows else set()
    out = []
    for (key,) in rows:
        if key in held:
            out.append(f'{key}: held already')
            continue
        try:
            ab.reopen([key], note='audit pass 2 judged it wrong (a checker hold): reopened for a reviewer to fix and clear the hold')
            out.append(f'{key}: reopened')
        except SystemExit as error:
            out.append(f'{key}: not reopened ({str(error)[:160]})')
    return '\n'.join(out) or 'no wrong verdicts'


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('status')
    n = sub.add_parser('next')
    n.add_argument('--session', required=True)
    v = sub.add_parser('verdict')
    v.add_argument('local_id')
    v.add_argument('result', choices=['ok', 'wrong'])
    v.add_argument('--note', required=True)
    v.add_argument('--session', required=True)
    v.add_argument('--seal', default='', help='the seal line of a manual session\'s prompt (its first gated command)')
    r = sub.add_parser('reopen-wrong', help='2026-10-28: reopen the live answer of each employer with a wrong verdict (coordinator)')
    r.add_argument('--since-ms', type=int, default=0)
    args = parser.parse_args(argv)
    import evidence_gateway as eg_seal   # 2026-10-27 (O2)
    eg_seal.set_request_seal(getattr(args, 'seal', ''))
    if args.command == 'status':
        print(status_text())
    elif args.command == 'next':
        print(next_audit(args.session))
    elif args.command == 'verdict':
        print(verdict(args.local_id, args.result, args.note, args.session))
    elif args.command == 'reopen-wrong':
        print(reopen_wrong(args.since_ms))
    return 0


if __name__ == '__main__':
    sys.exit(main())
