"""Automatic suspensions (the owner, 2026-10-26: "I really like all of your ideas. Make it happen"; guardrails.md, "Audits and
suspensions").

    python3 python/suspensions.py list [--open]
    JSFG_COORDINATOR_TOKEN=... python3 python/suspensions.py clear NAME --note "what was settled" --why "why"   # the coordinator only

Rules (checked by the code, never by a person):
  - a WORKER NAME is suspended when 2 of its last 5 audited answers are wrong (audits.py verdict), or when 3 of its last 5 REAL add
    attempts (never a --dry-run: add_log dry = 0) were refused by the claim checks (figure, quote, staff, copy, cite:
    evidence_gateway.CLAIM_CHECKS). 1.7.2: the refusals count only adds made in the last 24 hours AND in the NAME's current run
    tag (the run tag of its latest session), so a name reused by a later run starts clean (the pilot's reused names);
  - a REVIEWER NAME is suspended when an audit finds a wrong claim in an answer it released (review_receipts, kind release).
While a NAME is suspended, its add, release, fix and reask refuse (evidence_gateway.SUSPENDED_ACTIONS), and every answer it
added (a worker) or released (a reviewer) in the last 24 hours gets a checker hold (checker_holds' table, source 'suspension').
Tables: agent_suspensions (receipts database). The suspension is recorded with its reason and time; clear keeps the row.
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import datetime
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ai_batch as ab  # noqa: E402
import checker_holds as ch  # noqa: E402
import coordinator_auth  # noqa: E402
import evidence_gateway as eg  # noqa: E402

WORKER_WINDOW = 5          # the last N audited answers / add attempts
WORKER_WRONG = 2           # suspended at this many wrong of the last WORKER_WINDOW audited answers
WORKER_CLAIM_REFUSED = 3   # suspended at this many claim-check refusals among the last WORKER_WINDOW add attempts
HOLD_HOURS = 24
CLAIM_WINDOW_HOURS = 24    # 1.7.2: only adds this recent count toward a claim-check suspension (and only in the same run tag)


def now_ms() -> int:
    return int(time.time() * 1000)


def open_suspension(db, who: str):
    return db.execute('SELECT id, role, reason, since_ms FROM agent_suspensions WHERE lower(who) = lower(?) AND cleared_at_ms IS NULL '
                      'ORDER BY id DESC LIMIT 1', (who,)).fetchone()


def suspend(who: str, role: str, reason: str) -> int | None:
    """Suspends WHO as ROLE (a no-op when already suspended). Its recent answers get a checker hold. Returns the suspension's id."""
    if not who:
        return None
    db = eg.connect()
    try:
        if open_suspension(db, who):
            return None
        with db:
            cursor = db.execute('INSERT INTO agent_suspensions (who, role, reason, since_ms) VALUES (?, ?, ?, ?)', (who, role, reason, now_ms()))
            sid = cursor.lastrowid
    finally:
        db.close()
    held = hold_recent(who, role, reason)
    print(f'SUSPENDED {who} as a {role} (suspension {sid}): {reason}. Held in the last {HOLD_HOURS} hours: {held} answer(s).')
    return sid


def recent_answers(who: str, role: str):
    """(local_id, key) of the answers WHO added (a worker) or released (a reviewer) in the last HOLD_HOURS hours."""
    since = now_ms() - HOLD_HOURS * 3600 * 1000
    db = eg.connect()
    try:
        if role == 'reviewer':
            rows = db.execute("SELECT local_id, key FROM review_receipts WHERE kind = 'release' AND lower(who) = lower(?) AND recorded_at_ms >= ?",
                              (who, since)).fetchall()
        else:
            rows = db.execute('SELECT local_id, key FROM answer_receipts WHERE lower(who) = lower(?) AND recorded_at_ms >= ?',
                              (who, since)).fetchall()
    finally:
        db.close()
    return rows


def hold_recent(who: str, role: str, reason: str) -> int:
    """A checker hold for each recent answer that has no open hold (held_by 'suspensions'). The live answer, when it is one of them,
    is reopened for review as checker_holds does."""
    rows = recent_answers(who, role)
    if not rows:
        return 0
    text = f'{who} is suspended as a {role} ({reason}): this answer is held for a fresh read'
    db = ch.connect()
    count = 0
    try:
        live = ab.published_answers(db)
        for local_id, key in rows:
            if db.execute('SELECT 1 FROM checker_holds WHERE key = ? AND local_id = ? AND cleared_at_ms IS NULL', (key, local_id)).fetchone():
                continue
            name_row = db.execute('SELECT employer_name FROM ai_batch_items WHERE local_id = ? AND key = ? LIMIT 1', (local_id, key)).fetchone()
            name = name_row[0] if name_row else key
            with db:
                db.execute("INSERT INTO checker_holds (key, employer_name, held_by, reason, items, local_id, held_at_ms, session, source) "
                           "VALUES (?, ?, 'suspensions', ?, '', ?, ?, NULL, 'suspension')", (key, name, text, local_id, now_ms()))
            count += 1
            if live.get(key) and live[key][0] == local_id:
                try:
                    ab.reopen([key], note=text)
                except SystemExit:
                    pass
    finally:
        db.close()
    return count


def evaluate_worker_audits(who: str) -> int | None:
    """Two wrong of the last five audited answers WHO wrote: suspended (returns the suspension id)."""
    db = eg.connect()
    try:
        rows = db.execute("SELECT verdict FROM audit_queue WHERE lower(writer) = lower(?) AND verdict IS NOT NULL "
                          "ORDER BY verdict_at_ms DESC, local_id LIMIT ?", (who, WORKER_WINDOW)).fetchall()
    finally:
        db.close()
    wrong = sum(1 for (verdict,) in rows if verdict == 'wrong')
    if wrong >= WORKER_WRONG:
        return suspend(who, 'worker', f'{wrong} of its last {len(rows)} audited answers are wrong')
    return None


def current_run_tag(db, who: str):
    """The run tag of WHO's latest session (None when it has none, or no session). 1.7.2."""
    row = db.execute('SELECT run_tag FROM sessions WHERE lower(who) = lower(?) ORDER BY started_at_ms DESC, rowid DESC LIMIT 1',
                     (who,)).fetchone()
    return row[0] if row else None


def evaluate_claim_refusals(who: str) -> int | None:
    """Three of WHO's last five REAL add attempts refused by the claim checks, all within CLAIM_WINDOW_HOURS and in WHO's current run
    tag: suspended. 1.7.2: an add is counted only with its session's run tag equal to the name's current run tag (NULL matches NULL)."""
    since = now_ms() - CLAIM_WINDOW_HOURS * 3600 * 1000
    db = eg.connect()
    try:
        # 1.7.1: REAL adds only (dry = 0). A dry run's refusal is an iteration by design (the writers and verifiers check with dry runs),
        # never a strike; the window is the last five real adds.
        tag = current_run_tag(db, who)
        rows = db.execute('SELECT a.checks FROM add_log a LEFT JOIN sessions s ON s.session = a.session '
                          'WHERE lower(a.who) = lower(?) AND a.dry = 0 AND a.at_ms >= ? AND s.run_tag IS ? '
                          'ORDER BY a.at_ms DESC, a.rowid DESC LIMIT ?', (who, since, tag, WORKER_WINDOW)).fetchall()
    finally:
        db.close()
    refused = sum(1 for (checks,) in rows if any(kind in eg.CLAIM_CHECKS for kind in json.loads(checks or '[]')))
    if refused >= WORKER_CLAIM_REFUSED:
        return suspend(who, 'worker', f'{refused} of its last {len(rows)} adds (last {CLAIM_WINDOW_HOURS} hours, run tag {tag or "none"}) '
                                      'were refused by the claim checks')
    return None


def evaluate_after_wrong(local_id: str, key: str) -> int | None:
    """An audit found a wrong claim: the reviewer that released the answer is suspended (when it released it)."""
    db = eg.connect()
    try:
        row = db.execute("SELECT who FROM review_receipts WHERE local_id = ? AND key = ? AND kind = 'release'", (local_id, key)).fetchone()
    finally:
        db.close()
    if row is None:
        return None
    return suspend(row[0], 'reviewer', f'an audit found a wrong claim in {local_id} ({key}), an answer it released')


def clear(who: str, note: str, why: str = '') -> int:
    """Clears WHO's open suspension (coordinator only: this hour's token, coordinator_auth). The clear is logged with WHY.
    Returns the number of rows cleared."""
    coordinator_auth.require('suspensions clear')
    if len((note or '').strip()) < 20:
        raise SystemExit('Say in --note why the suspension is cleared (at least 20 characters). Nothing cleared.')
    db = eg.connect()
    try:
        with db:
            cursor = db.execute('UPDATE agent_suspensions SET cleared_at_ms = ?, cleared_by = ?, clear_note = ? '
                                'WHERE lower(who) = lower(?) AND cleared_at_ms IS NULL', (now_ms(), 'coordinator', note.strip(), who))
    finally:
        db.close()
    if cursor.rowcount == 0:
        raise SystemExit(f'{who}: no open suspension. Nothing cleared.')
    coordinator_auth.log_action('suspensions clear', args=who, why=why)
    print(f'Cleared {cursor.rowcount} suspension(s) of {who}: {note.strip()}')
    return cursor.rowcount


def listing(open_only: bool = False) -> str:
    db = eg.connect()
    try:
        where = 'WHERE cleared_at_ms IS NULL' if open_only else ''
        rows = db.execute(f'SELECT id, who, role, reason, since_ms, cleared_at_ms, cleared_by FROM agent_suspensions {where} ORDER BY id').fetchall()
    finally:
        db.close()
    if not rows:
        return 'No open suspensions.' if open_only else 'No suspensions.'
    out = []
    for sid, who, role, reason, since, cleared, by in rows:
        state = 'OPEN' if cleared is None else f'cleared by {by}'
        when = datetime.datetime.fromtimestamp(since / 1000, datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
        out.append(f'#{sid} {who} ({role}) since {when}: {state}; {reason}')
    return '\n'.join(out)


def open_count() -> int:
    db = eg.connect()
    try:
        return db.execute('SELECT COUNT(*) FROM agent_suspensions WHERE cleared_at_ms IS NULL').fetchone()[0]
    finally:
        db.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('list')
    p.add_argument('--open', action='store_true')
    p = sub.add_parser('clear')
    p.add_argument('who')
    p.add_argument('--note', required=True)
    p.add_argument('--why', default='', help='why the coordinator clears it (logged: the sentinel alerts on a clear with no why)')
    args = parser.parse_args(argv)
    coordinator_auth.set_why(getattr(args, 'why', ''))
    if args.command == 'list':
        print(listing(args.open))
    elif args.command == 'clear':
        clear(args.who, args.note, args.why)
    return 0


if __name__ == '__main__':
    sys.exit(main())
