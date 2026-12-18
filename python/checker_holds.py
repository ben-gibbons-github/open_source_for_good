"""Checker holds (the owner, 2026-10-26: "the double checking agents should be able to put a hold in the database on an employer
level; if any employer is held this way the dev server won't start until it's fixed").

    python3 python/checker_holds.py hold KEY --by NAME --reason "..." [--items N,M] [--session S]
        opens a hold on the employer (several may be open) and reopens its live answer for review with the same note
    python3 python/checker_holds.py list [--open]
    python3 python/checker_holds.py show KEY
    python3 python/checker_holds.py clear KEY --hold ID --by NAME --note "what was fixed" --session S
        refused unless the employer's answer was released (or discarded) after the hold, the note's receipts line verifies
        for the items the reason named (evidence_gateway.py), and the clearing agent is not the one who placed the hold
    python3 python/checker_holds.py backfill [--since 2026-10-26]
        turns every checker's reopen of an answer (a note "Reopened: ... check DATE: ...") that is not yet a hold into one;
        re-runnable: a reopen that already has a hold (same employer, same answer) is skipped

The holds live in ai_batch's database (ai_batch.CACHE_DB, table checker_holds, created with the review table). The dev server's
guardrail "checker holds" (DevGuardrails.ts) refuses to start while any hold is open.
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import datetime
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ai_batch as ab  # noqa: E402
import coordinator_auth  # noqa: E402
import sqlite_retry  # noqa: E402  (2026-10-27, item 10)
import evidence_gateway as eg  # noqa: E402

MIN_REASON = 20
MIN_NOTE = 20
BACKFILL_SINCE = '2026-10-26'
# A checker's reopen note: "Reopened: spot check 2026-10-26 (WRONG): ...", "Reopened: check 2026-10-26: ...", "Reopened: large-hold check ...".
CHECKER_NOTE = re.compile(r'^Reopened: ((?:[A-Za-z-]+ )?check (\d{4}-\d{2}-\d{2}))')
ITEMS_IN_TEXT = re.compile(r'\bitems?\s+(\d+(?:\s*(?:,|and|&)\s*\d+)*)', re.IGNORECASE)


def now_ms() -> int:
    return int(time.time() * 1000)


def when(ms) -> str:
    return datetime.datetime.fromtimestamp(int(ms) / 1000, datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC') if ms else '-'


def connect() -> sqlite3.Connection:
    db = sqlite_retry.connect(ab.CACHE_DB)   # 2026-10-27 (item 10): writes wait out a lock (python/sqlite_retry.py)
    db.executescript(ab.AI_BATCH_TABLES_SQL + ab.REVIEW_TABLE_SQL + ab.CHECKER_HOLDS_SQL)
    return db


def parse_items(text: str) -> list[int]:
    """The item numbers a text names: "item 77", "items 27, 29 and 31"."""
    nums: set[int] = set()
    for group in ITEMS_IN_TEXT.findall(text or ''):
        nums.update(int(n) for n in re.findall(r'\d+', group))
    return sorted(n for n in nums if n > 0)


def items_arg(text: str) -> list[int]:
    out = []
    for part in (text or '').split(','):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit() or int(part) < 1:
            raise SystemExit(f'--items takes item numbers, comma separated (got {part!r})')
        out.append(int(part))
    return sorted(set(out))


def stored_items(text) -> list[int]:
    return [int(n) for n in (text or '').split(',') if n.strip().isdigit()]


def hold(key: str, by: str, reason: str, items: str = '', session: str = '') -> int:
    import stop_flag   # 2026-10-27: while the agents are stopped (sentinel.py), no hold is placed
    stop_flag.check('hold')
    by, reason = (by or '').strip(), (reason or '').strip()
    if not by:
        raise SystemExit('Say who places the hold: --by NAME')
    if len(reason) < MIN_REASON:
        raise SystemExit(f'The reason must say what is wrong (at least {MIN_REASON} characters). Nothing held.')
    if session:
        check = eg.connect()
        try:
            eg.session_who(check, session)
        finally:
            check.close()
    db = connect()
    live = ab.published_answers(db).get(key)
    if not live:
        db.close()
        raise SystemExit(f'{key}: no live answer to hold. Nothing held.')
    local_id, name = live[0], live[1]
    # 2026-10-26: the role (evidence_gateway.authorise): a checker's session places holds; without one, only a coordinator's shell
    eg.authorise(session or None, 'hold', key=key, local_id=local_id)
    named = sorted(set(parse_items(reason)) | set(items_arg(items)))
    with db:
        cursor = db.execute("INSERT INTO checker_holds (key, employer_name, held_by, reason, items, local_id, held_at_ms, session, source) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'hold')",
                            (key, name, by, reason, ','.join(map(str, named)), local_id, now_ms(), session or None))
        hold_id = cursor.lastrowid
    db.close()
    try:
        ab.reopen([key], note=reason)   # the reviewer sees the same note; the live answer stays live until a new one is released
    except BaseException:
        cleanup = connect()
        with cleanup:
            cleanup.execute('DELETE FROM checker_holds WHERE id = ?', (hold_id,))
        cleanup.close()
        raise
    import run_log   # 2026-10-27 (safeguards J): the hold is a run action with its session's run tag
    run_log.record('hold', session=session or None, who=by, key=key, local_id=local_id, ref=hold_id, outcome='open')
    print(f'Hold {hold_id} on {key} ({name}) by {by}: live answer {local_id} reopened for review. Items: {", ".join(map(str, named)) or "none named"}.')
    return hold_id


def system_hold(key: str, by: str, reason: str, source: str) -> int | None:
    """A hold the sentinel places by code (2026-10-27, O3: a subagent whose prompt does not match its render log). No session: the
    checks of the role do not apply, but the stop flag does, and the hold reopens the live answer like any hold. Returns the hold's
    id, or None when the employer has no live answer (nothing to hold)."""
    import stop_flag
    stop_flag.check('hold')
    db = connect()
    live = ab.published_answers(db).get(key)
    if not live:
        db.close()
        return None
    local_id, name = live[0], live[1]
    named = sorted(set(parse_items(reason)))
    with db:
        cursor = db.execute("INSERT INTO checker_holds (key, employer_name, held_by, reason, items, local_id, held_at_ms, session, source) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (key, name, by, reason, ','.join(map(str, named)), local_id, now_ms(), None, source))
        hold_id = cursor.lastrowid
    db.close()
    try:
        ab.reopen([key], note=reason)
    except BaseException:
        cleanup = connect()
        with cleanup:
            cleanup.execute('DELETE FROM checker_holds WHERE id = ?', (hold_id,))
        cleanup.close()
        raise
    import run_log   # 2026-10-27 (safeguards J): a sentinel hold has no session; it is recorded under JSFG_RUN_TAG or none
    run_log.record('hold', who=by, key=key, local_id=local_id, ref=hold_id, outcome='open')
    return hold_id


def list_holds(open_only: bool = False) -> None:
    db = connect()
    where = 'WHERE cleared_at_ms IS NULL' if open_only else ''
    rows = db.execute(f'SELECT id, key, employer_name, held_by, reason, items, held_at_ms, cleared_at_ms, cleared_by FROM checker_holds {where} '
                      'ORDER BY held_at_ms, id').fetchall()
    db.close()
    if not rows:
        print('No open checker holds.' if open_only else 'No checker holds.')
        return
    for hid, key, name, by, reason, items, held, cleared, cleared_by in rows:
        state = f'cleared {when(cleared)} by {cleared_by}' if cleared else 'OPEN'
        print(f'#{hid} {key} ({name}) held by {by} {when(held)}; items {items or "-"}; {state}')
        print(f'    {" ".join(reason.split())[:200]}')
    print(f'{len(rows)} hold(s).')


def show(key: str) -> None:
    db = connect()
    rows = db.execute('SELECT id, local_id, held_by, reason, items, held_at_ms, session, cleared_at_ms, cleared_by, clear_note, '
                      'fixed_local_id, source FROM checker_holds WHERE key = ? ORDER BY id', (key,)).fetchall()
    db.close()
    if not rows:
        print(f'{key}: no checker holds.')
        return
    for hid, local_id, by, reason, items, held, session, cleared, cleared_by, note, fixed, source in rows:
        print(f'#{hid} [{source}] answer {local_id}; held by {by} at {when(held)}; session {session or "-"}; items {items or "-"}')
        print(f'    reason: {reason}')
        if cleared:
            print(f'    cleared {when(cleared)} by {cleared_by}; fixed by {fixed or "(discarded)"}: {note}')
        else:
            print('    OPEN')


def clear(key: str, hold_id: int, by: str, note: str, session: str) -> None:
    by, note = (by or '').strip(), (note or '').strip()
    if not by or not session:
        raise SystemExit('clear needs --by NAME and --session S (evidence_gateway.py session start --who NAME --role reviewer)')
    eg.authorise(session, 'clear', key=key)   # 2026-10-26: the role; a checker's session may not clear (evidence_gateway.ROLE_ACTIONS)
    if len(note) < MIN_NOTE:
        raise SystemExit(f'Say in --note what was fixed (at least {MIN_NOTE} characters). Nothing cleared.')
    db = connect()
    row = db.execute('SELECT id, held_by, held_at_ms, local_id, items, cleared_at_ms FROM checker_holds WHERE id = ? AND key = ?',
                     (hold_id, key)).fetchone()
    db.close()
    if row is None:
        raise SystemExit(f'{key}: no hold #{hold_id}. Nothing cleared.')
    hid, held_by, held_at, local_id, items, cleared_at = row
    if cleared_at:
        raise SystemExit(f'Hold #{hid} was cleared already. Nothing cleared.')
    if by.casefold() == held_by.casefold():
        raise SystemExit(f'{by} placed hold #{hid}: the agent that placed a hold may not clear it. Nothing cleared.')
    gw = eg.connect()
    try:
        who = eg.session_who(gw, session)
    finally:
        gw.close()
    if who.casefold() != by.casefold():
        raise SystemExit(f'session {session} belongs to {who}, not {by}. Nothing cleared.')
    if who.casefold() == held_by.casefold():
        raise SystemExit(f"session {session} is {held_by}'s, who placed hold #{hid}. Nothing cleared.")
    db = connect()
    after = db.execute("SELECT local_id, status FROM ai_batch_review WHERE key = ? AND task = 'company-ai' "
                       "AND status IN ('released', 'discarded') AND reviewed_at_ms > ? ORDER BY reviewed_at_ms DESC LIMIT 1",
                       (key, held_at)).fetchone()
    db.close()
    if after is None:
        raise SystemExit(f'{key}: no answer was released or discarded after hold #{hid} ({when(held_at)}). Fix it and release it '
                         '(ai_batch release, with a receipts: line), then clear. Nothing cleared.')
    fixed, status = (after[0], None) if after[1] == 'released' else (None, 'discarded')
    numbers = stored_items(items)
    problems, codes = eg.check_review('checker-clear', key, session, note, numbers)
    if problems:
        raise SystemExit('The clear note\'s receipts do not verify for this session:\n  ' + '\n  '.join(problems) + '\nNothing cleared.')
    if fixed is not None:
        # 2026-10-27 (safeguards G): only the reviewer who released the fix may clear the hold (the owner's rule; the release's
        # receipt names the reviewer). Nothing cleared otherwise. A sentinel re-check (sentinel.check_hold_clears) reads the same rows.
        gw = eg.connect()
        try:
            releasers = sorted({r[0] for r in gw.execute(
                "SELECT who FROM review_receipts WHERE local_id = ? AND key = ? AND kind IN ('release', 'fix')", (fixed, key))})
        finally:
            gw.close()
        if by.casefold() not in {r.casefold() for r in releasers}:
            raise SystemExit(f'{key}: answer {fixed} was released by {", ".join(releasers) or "nobody on record"}, not by {by}: only '
                             'the reviewer who released the fix may clear the hold. Nothing cleared.')
    eg.store_review('checker-clear', local_id, key, session, who, numbers, codes)
    db = connect()
    with db:
        db.execute('UPDATE checker_holds SET cleared_at_ms = ?, cleared_by = ?, clear_note = ?, fixed_local_id = ?, cleared_session = ? '
                   'WHERE id = ?', (now_ms(), by, note, fixed, session, hid))
    db.close()
    import run_log   # 2026-10-27 (safeguards J)
    run_log.record('clear', session=session, who=by, key=key, local_id=local_id, ref=hid, outcome='cleared')
    print(f'Cleared hold #{hid} on {key}: ' + (f'answer {fixed} released after it.' if fixed else f'the answer was {status} after it.'))


def lift_hold(db, hold_id: int, why: str) -> bool:
    """Rollback's lift (safeguards J, rollback.py): an OPEN hold is closed without a fix, because the run that placed it is being
    undone. Only a hold nothing has cleared (cleared_at_ms NULL). The reopened answer stays held for a reviewer. Returns True when
    the hold was open and is closed now."""
    with db:
        cursor = db.execute("UPDATE checker_holds SET cleared_at_ms = ?, cleared_by = 'rollback', clear_note = ? "
                            'WHERE id = ? AND cleared_at_ms IS NULL', (now_ms(), why[:500], hold_id))
    return cursor.rowcount == 1


def backfill(since: str = BACKFILL_SINCE) -> dict:
    """Every checker reopen (a review note "Reopened: ... check DATE") dated `since` or later that is not yet a hold becomes one:
    open while its answer is still held; cleared by backfill when a later release or discard of the employer exists."""
    import backup_data as bd   # 2026-10-27 (item 6): a bulk command takes a snapshot first; a snapshot that fails refuses it
    bd.require_snapshot(f'checker_holds backfill since {since}', count=None)
    db = connect()
    counts = {'opened': 0, 'cleared': 0, 'discarded': 0, 'already': 0, 'other': 0}
    notes = db.execute("SELECT local_id, task, key, employer_name, status, held_at_ms, reviewed_at_ms, note FROM ai_batch_review "
                       "WHERE task = 'company-ai' AND note LIKE 'Reopened:%' ORDER BY reviewed_at_ms, local_id").fetchall()
    for local_id, task, key, name, status, held_at, reviewed, note in notes:
        match = CHECKER_NOTE.match(note or '')
        if not match or match.group(2) < since:
            continue
        if status not in ('held', 'released'):
            counts['other'] += 1   # reasked or discarded by its own review: not a hold to place (none so far)
            continue
        if db.execute('SELECT 1 FROM checker_holds WHERE key = ? AND local_id = ?', (key, local_id)).fetchone():
            counts['already'] += 1
            continue
        reopened_ms = reviewed or held_at
        held_by = re.sub(r'\s+check\b', '-check', match.group(1))
        reason = note[len('Reopened: '):].strip()
        items = ','.join(map(str, parse_items(reason)))
        cleared = None
        if status == 'released':
            # released by its own review after the reopen (not seen in the data today; handled for re-runs)
            cleared = (reviewed, 'backfill', f'released after reopen before holds existed (local_id {local_id})', local_id)
            kind = 'cleared'
        else:
            after = db.execute("SELECT local_id, status, reviewed_at_ms FROM ai_batch_review WHERE key = ? AND task = 'company-ai' "
                               "AND status IN ('released', 'discarded') AND reviewed_at_ms > ? AND local_id != ? "
                               "ORDER BY reviewed_at_ms DESC LIMIT 1", (key, reopened_ms, local_id)).fetchone()
            if after and after[1] == 'released':
                cleared = (after[2], 'backfill', f'released after reopen before holds existed (local_id {after[0]})', after[0])
                kind = 'cleared'
            elif after:
                cleared = (after[2], 'backfill', f'discarded after reopen before holds existed (local_id {after[0]})', None)
                kind = 'discarded'
            else:
                kind = 'opened'
        with db:
            if cleared:
                db.execute("INSERT INTO checker_holds (key, employer_name, held_by, reason, items, local_id, held_at_ms, source, "
                           "cleared_at_ms, cleared_by, clear_note, fixed_local_id) VALUES (?, ?, ?, ?, ?, ?, ?, 'backfill', ?, ?, ?, ?)",
                           (key, name, held_by, reason, items, local_id, reopened_ms, cleared[0], cleared[1], cleared[2], cleared[3]))
            else:
                db.execute("INSERT INTO checker_holds (key, employer_name, held_by, reason, items, local_id, held_at_ms, source) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, 'backfill')", (key, name, held_by, reason, items, local_id, reopened_ms))
        counts[kind] += 1
    db.close()
    print(f'Backfill (reopens dated {since} or later): {counts["opened"]} open hold(s) made, {counts["cleared"]} cleared as released '
          f'after reopen, {counts["discarded"]} cleared as discarded after reopen, {counts["already"]} already a hold, '
          f'{counts["other"]} other.')
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('hold')
    p.add_argument('--why', default='', help=coordinator_auth.WHY_HELP)
    p.add_argument('key')
    p.add_argument('--by', required=True)
    p.add_argument('--reason', required=True)
    p.add_argument('--items', default='')
    p.add_argument('--session', default='')
    p.add_argument('--seal', default='', help='the seal line of a manual session\'s prompt (its first gated command)')
    p = commands.add_parser('list')
    p.add_argument('--open', action='store_true')
    p.add_argument('--session', default='', help='2.3.0 (9.128.4): the agent\'s session, which the hook requires; a read has no gate, so it is accepted and not used')
    p = commands.add_parser('show')
    p.add_argument('key')
    p.add_argument('--session', default='', help='2.3.0 (9.128.4): the agent\'s session, which the hook requires; a read has no gate, so it is accepted and not used')
    p = commands.add_parser('clear')
    p.add_argument('key')
    p.add_argument('--hold', type=int, required=True)
    p.add_argument('--by', required=True)
    p.add_argument('--note', required=True)
    p.add_argument('--session', required=True)
    p.add_argument('--seal', default='', help='the seal line of a manual session\'s prompt (its first gated command)')
    p = commands.add_parser('backfill')
    p.add_argument('--since', default=BACKFILL_SINCE)
    args = parser.parse_args(argv)
    coordinator_auth.set_why(getattr(args, 'why', ''))
    eg.set_request_seal(getattr(args, 'seal', ''))   # 2026-10-27 (O2)
    if args.command == 'hold':
        hold(args.key, args.by, args.reason, args.items, args.session)
    elif args.command == 'list':
        list_holds(args.open)
    elif args.command == 'show':
        show(args.key)
    elif args.command == 'clear':
        clear(args.key, args.hold, args.by, args.note, args.session)
    elif args.command == 'backfill':
        backfill(args.since)
    return 0


if __name__ == '__main__':
    sys.exit(main())
