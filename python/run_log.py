"""Run IDs (safeguards J, the owner, 2026-10-27; guardrails.md, "Run IDs and rollback").

A run is a tag (`evidence_gateway.py session start --tag RUN-...`, `manual.py render --tag`, or the JSFG_RUN_TAG environment
variable). Every write a run makes is recorded with its tag in the run_actions table (evidence receipts database): claims
(score_queue.py next), adds (held, published or refused: evidence_gateway.log_add), holds and clears (checker_holds.py), audit
verdicts (audits.py), and releases, fixes, discards, reopens and reasks (ai_batch.py). rollback.py plans and undoes one run from
these rows. Nothing here changes an answer; it only writes the record.

The tag of a write: the one given (tag=), else its session's run_tag, else JSFG_RUN_TAG, else the worker's most recent session
that carries a tag (a claim has no session). A write with no tag is recorded with run_tag NULL: rollback cannot find it by run,
and `rollback.py plan` counts such rows so that they are visible.

    python3 python/run_log.py show RUN            # the actions a run recorded, in order (read-only)
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

ACTIONS = ('add', 'claim', 'hold', 'clear', 'audit', 'release', 'fix', 'discard', 'reopen', 'reask')
TAG_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{2,63}$')
ENV = 'JSFG_RUN_TAG'


def now_ms() -> int:
    return int(time.time() * 1000)


def clean_tag(tag) -> str | None:
    """The tag as stored: stripped, or None for an empty one. A tag must be 3 to 64 letters, digits, '_', '.' or '-'."""
    text = (tag or '').strip()
    if not text:
        return None
    if not TAG_RE.match(text):
        raise ValueError(f'run tag {text!r}: 3 to 64 letters, digits, _ . or - (e.g. RUN-2026-10-27)')
    return text


def tag_for(db, session: str | None = None, who: str | None = None, tag: str | None = None) -> str | None:
    """The run tag a write is recorded under (the order is in the docstring)."""
    explicit = clean_tag(tag)
    if explicit:
        return explicit
    if session:
        row = db.execute('SELECT run_tag FROM sessions WHERE session = ?', (session,)).fetchone()
        if row and row[0]:
            return row[0]
    env = clean_tag(os.environ.get(ENV, ''))
    if env:
        return env
    if who:
        row = db.execute('SELECT run_tag FROM sessions WHERE who = ? AND run_tag IS NOT NULL ORDER BY started_at_ms DESC LIMIT 1',
                         (who,)).fetchone()
        if row:
            return row[0]
    return None


def record(action: str, *, session: str | None = None, who: str | None = None, key: str = '', local_id: str = '', ref: str = '',
           outcome: str = '', tag: str | None = None) -> int:
    """Writes one action of a run to run_actions and returns its id. It raises when it cannot write: a caller that has changed
    the data says so loudly rather than leave an action no run can find."""
    if action not in ACTIONS:
        raise ValueError(f'run_log: unknown action {action!r} (one of {", ".join(ACTIONS)})')
    import evidence_gateway as eg   # lazy: evidence_gateway imports the modules that call this one
    db = eg.connect()
    try:
        run_tag = tag_for(db, session, who, tag)
        with db:
            cursor = db.execute('INSERT INTO run_actions (at_ms, run_tag, session, who, action, key, local_id, ref, outcome) '
                                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                                (now_ms(), run_tag, session or None, who or None, action, key or None, local_id or None,
                                 str(ref) if ref not in ('', None) else None, outcome or None))
        return cursor.lastrowid
    finally:
        db.close()


def actions(db, tag: str) -> list[dict]:
    """Every action a run recorded, in the order it was recorded (read-only)."""
    cols = ('id', 'at_ms', 'run_tag', 'session', 'who', 'action', 'key', 'local_id', 'ref', 'outcome', 'undone_at_ms', 'undo_note')
    rows = db.execute(f"SELECT {', '.join(cols)} FROM run_actions WHERE run_tag = ? ORDER BY id", (tag,)).fetchall()
    return [dict(zip(cols, row)) for row in rows]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)
    show = commands.add_parser('show')
    show.add_argument('tag')
    args = parser.parse_args(argv)
    import evidence_gateway as eg
    db = eg.connect()
    try:
        for row in actions(db, args.tag):
            print(f"#{row['id']} {row['action']} key={row['key'] or '-'} local={row['local_id'] or '-'} ref={row['ref'] or '-'} "
                  f"outcome={row['outcome'] or '-'} who={row['who'] or '-'} undone={'yes' if row['undone_at_ms'] else 'no'}")
    finally:
        db.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
