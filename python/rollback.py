"""Run IDs with one-command rollback (safeguards J, the owner, 2026-10-27; guardrails.md, "Run IDs and rollback").

Every write a run makes is recorded with the run's tag (run_log.py). Two commands use that record:

    python3 python/rollback.py plan RUN                  # read-only: each action of the run and what undoing it means
    python3 python/rollback.py undo RUN --why "..."      # a coordinator action (JSFG_COORDINATOR_TOKEN); a snapshot first

What an undo does, per action (the plan says the same, before anything changes):
  add, held and still held for review          -> discard that held answer (ai_batch.discard_rows; nothing was published)
  claim, no outcome yet (the worker still holds it) -> reopen it: its claim row is deleted and the employer returns to the queue
  hold, still open (nothing cleared it)         -> lift it (checker_holds.lift_hold); the answer it reopened stays held for a reviewer
  everything else (releases, fixes, reopens, reasks, discards, clears, audit verdicts, published adds) -> LISTED, never undone:
    a published answer is live and a release or a verdict is a record, so a reviewer decides
  already undone, or its state has changed since the run -> reported and skipped

Idempotent: a performed step is marked in run_actions (undone_at_ms), so a second undo finds nothing to do. Each performed step is
logged in coordinator_log with the --why, and the snapshot is taken before the first change (backup_data.snapshot, kinds
review, checker_holds, run_actions, claims). Actions recorded with no run tag cannot be found by run; `plan` counts them.
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'vibe'))
import ai_batch as ab  # noqa: E402
import backup_data as bd  # noqa: E402
import checker_holds as ch  # noqa: E402
import coordinator_auth  # noqa: E402
import evidence_gateway as eg  # noqa: E402
import rank_db  # noqa: E402
import run_log  # noqa: E402
import sqlite_retry  # noqa: E402

MIN_WHY = 20
UNDO_KINDS = ('discard', 'reopen_claim', 'lift_hold')
SNAPSHOT_KINDS = ('review', 'checker_holds', 'run_actions', 'claims')
COMMAND = 'rollback undo'


def read_only(path) -> sqlite3.Connection | None:
    """A read-only connection to an existing database, or None when the file does not exist (nothing is created)."""
    path = Path(path)
    if not path.exists():
        return None
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=60)


def _row(db, sql, args=()):
    if db is None:
        return None
    try:
        return db.execute(sql, args).fetchone()
    except sqlite3.OperationalError:   # the table does not exist yet: nothing recorded there
        return None


def describe(action: dict, dbs: dict) -> dict:
    """What undoing ACTION does now, from the databases in DBS ({'receipts', 'cache', 'ranks'}, read-only connections or None).
    Returns the action with kind (discard, reopen_claim, lift_hold, list or nothing) and text."""
    step = dict(action)
    kind = action['action']
    key, local_id, ref, outcome, who = action['key'] or '', action['local_id'] or '', action['ref'] or '', action['outcome'] or '', action['who'] or ''
    if action['undone_at_ms']:
        return {**step, 'kind': 'nothing', 'text': f"already undone ({action['undo_note'] or 'earlier'})"}
    if kind == 'add':
        if outcome == 'refused':
            return {**step, 'kind': 'nothing', 'text': 'refused: nothing was recorded'}
        review = _row(dbs['cache'], "SELECT status FROM ai_batch_review WHERE local_id = ? AND task = 'company-ai' AND key = ?", (local_id, key))
        if outcome == 'held' and review and review[0] == 'held':
            return {**step, 'kind': 'discard', 'text': f'discard the held answer {local_id} (never published)'}
        applied = _row(dbs['cache'], "SELECT applied_at_ms FROM ai_batch_items WHERE local_id = ? AND task = 'company-ai' AND key = ?",
                       (local_id, key))
        if applied and applied[0] and applied[0] > 0:
            return {**step, 'kind': 'list', 'text': f'answer {local_id} is live: a reviewer reads it (rollback never unpublishes)'}
        return {**step, 'kind': 'nothing', 'text': f'answer {local_id} is no longer held (status {review[0] if review else "none"})'}
    if kind == 'claim':
        claim = _row(dbs['ranks'], 'SELECT worker FROM claims WHERE key = ?', (key,))
        if claim and claim[0] == who and not claim[0].startswith('done:'):
            return {**step, 'kind': 'reopen_claim', 'text': f'reopen the claim by {who} (no outcome yet): back to the queue'}
        return {**step, 'kind': 'nothing', 'text': 'finished or claimed by someone else now: nothing to reopen'}
    if kind == 'hold':
        hold = _row(dbs['cache'], 'SELECT cleared_at_ms, cleared_by FROM checker_holds WHERE id = ?', (int(ref),)) if ref.isdigit() else None
        if hold is None:
            return {**step, 'kind': 'nothing', 'text': f'hold #{ref} is not in the checker holds'}
        if hold[0] is None:
            return {**step, 'kind': 'lift_hold', 'text': f'lift hold #{ref} (nothing has cleared it); its answer stays held for a reviewer'}
        return {**step, 'kind': 'nothing', 'text': f'hold #{ref} was cleared by {hold[1]}: a fix stands'}
    if kind == 'clear':
        return {**step, 'kind': 'list', 'text': f'a clear of hold #{ref} is a record: a reviewer decides'}
    if kind == 'audit':
        return {**step, 'kind': 'list', 'text': f'audit verdict {outcome}: a record; a reviewer decides'}
    if kind in ('release', 'fix', 'reask', 'reopen', 'discard'):
        return {**step, 'kind': 'list', 'text': f'{kind} of {local_id or key}: a reviewer decides (a published answer is not unpublished here)'}
    return {**step, 'kind': 'nothing', 'text': f'{kind}: nothing to undo'}


class Dbs:
    """Read-only connections for the planning, and the paths the undo writes to (resolved at call time, so a test can point them
    at fixture files)."""

    def __init__(self):
        self.paths = {'receipts': eg.db_path(), 'cache': ab.CACHE_DB, 'ranks': rank_db.DB}
        self.conns = {name: read_only(path) for name, path in self.paths.items()}

    def __getitem__(self, name):
        return self.conns[name]

    def close(self):
        for conn in self.conns.values():
            if conn is not None:
                conn.close()


def plan(tag: str) -> tuple[list[dict], int]:
    """(each action of TAG with what undoing it means, the number of actions with no run tag). Read-only."""
    receipts = read_only(eg.db_path())
    if receipts is None:
        return [], 0
    try:
        try:
            actions = run_log.actions(receipts, tag)
        except sqlite3.OperationalError:   # a receipts database from before run IDs: no run_actions table yet
            actions = []
        unattributed = (_row(receipts, 'SELECT COUNT(*) FROM run_actions WHERE run_tag IS NULL') or (0,))[0]
    finally:
        receipts.close()
    dbs = Dbs()
    try:
        return [describe(action, dbs) for action in actions], unattributed
    finally:
        dbs.close()


def show(tag: str, steps: list[dict], unattributed: int) -> None:
    print(f'run {tag}: {len(steps)} action(s); {unattributed} action(s) with no run tag are not part of any run')
    for step in steps:
        print(f"  #{step['id']} {step['action']} key={step['key'] or '-'} {step['kind']:<12} {step['text']}")
    counts = {}
    for step in steps:
        counts[step['kind']] = counts.get(step['kind'], 0) + 1
    print('  would undo: ' + ', '.join(f'{counts.get(k, 0)} {k}' for k in UNDO_KINDS)
          + f"; listed for a reviewer: {counts.get('list', 0)}; nothing to do: {counts.get('nothing', 0)}")


def _mark(receipts, action_id: int, note: str) -> None:
    with receipts:
        receipts.execute('UPDATE run_actions SET undone_at_ms = ?, undo_note = ? WHERE id = ?', (run_log.now_ms(), note[:500], action_id))


def undo(tag: str, why: str, root: Path | None = None) -> dict:
    """Undoes the run TAG's undoable actions (see the module docstring). Returns the counts. Refused, changing nothing, without the
    coordinator token, a why of at least MIN_WHY characters, or a run with no actions."""
    coordinator_auth.require(COMMAND)
    why = (why or '').strip()
    if len(why) < MIN_WHY:
        raise SystemExit(f'Say why in --why (at least {MIN_WHY} characters). Nothing undone.')
    steps, _ = plan(tag)
    if not steps:
        raise SystemExit(f'run {tag}: no actions recorded under this tag. Nothing undone.')
    if not any(step['kind'] in UNDO_KINDS for step in steps):
        print(f'run {tag}: nothing to undo (see plan).')
        return {'done': 0, 'listed': sum(step['kind'] == 'list' for step in steps)}
    snapshot = bd.snapshot(f'rollback undo {tag}: {why}', kinds=SNAPSHOT_KINDS, root=root)
    print(f'snapshot taken first: {snapshot}')
    # Plan again after the snapshot: the state the steps act on is the state at the time of the change.
    steps, _ = plan(tag)
    counts = {'discard': 0, 'reopen_claim': 0, 'lift_hold': 0, 'list': 0, 'nothing': 0}
    cache = sqlite_retry.connect(ab.CACHE_DB)
    ranks = sqlite_retry.connect(rank_db.DB) if rank_db.DB.exists() else None
    receipts = sqlite_retry.connect(eg.db_path())
    try:
        for step in steps:
            kind = step['kind']
            counts[kind] = counts.get(kind, 0) + 1
            if kind not in UNDO_KINDS:
                if kind == 'list':
                    print(f"  listed, not undone: #{step['id']} {step['action']} key={step['key'] or '-'}: {step['text']}")
                continue
            if kind == 'discard':
                ab.discard_rows(cache, [step['key']], [(step['local_id'], 'company-ai', step['key'])],
                                note=f'rollback {tag}: {why}', record=False)
                done = f"discarded {step['local_id']}"
            elif kind == 'reopen_claim':
                with ranks:
                    ranks.execute("DELETE FROM claims WHERE key = ? AND worker = ? AND worker NOT LIKE 'done:%'", (step['key'], step['who']))
                done = f"reopened the claim on {step['key']}"
            else:
                ch.lift_hold(cache, int(step['ref']), f'rollback {tag}: {why}')
                done = f"lifted hold #{step['ref']}"
            coordinator_auth.log_action(COMMAND, args=f"{tag} #{step['id']} {kind} {step['key']}", why=why)
            _mark(receipts, step['id'], f'{kind}: {why}')
            print(f"  #{step['id']} {kind}: {done}")
    finally:
        for conn in (cache, ranks, receipts):
            if conn is not None:
                conn.close()
    print(f"run {tag} undone: {counts['discard']} discarded, {counts['reopen_claim']} claim(s) reopened, {counts['lift_hold']} hold(s) lifted; "
          f"{counts['list']} listed for a reviewer.")
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)
    p_plan = commands.add_parser('plan', help='read-only: what undoing a run would do')
    p_plan.add_argument('run')
    p_undo = commands.add_parser('undo', help='undo a run (coordinator token; snapshot first)')
    p_undo.add_argument('run')
    p_undo.add_argument('--why', default='', help=coordinator_auth.WHY_HELP)
    args = parser.parse_args(argv)
    tag = run_log.clean_tag(args.run)
    if tag is None:
        raise SystemExit('give the run tag (e.g. RUN-2026-10-27)')
    coordinator_auth.set_why(args.why if args.command == 'undo' else '')
    if args.command == 'plan':
        steps, unattributed = plan(tag)
        if not steps:
            print(f'run {tag}: no actions recorded under this tag.')
            return 0
        show(tag, steps, unattributed)
        return 0
    undo(tag, args.why)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
