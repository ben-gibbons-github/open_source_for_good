"""The improvement agent's spending cap (agent/PROGRAM.md; the owner's limit, 2026-10-03: $300 a 12-hour run on Gemini and
search). Off unless AGENT_SPEND_CAP_USD is set (scripts/agent_loop.sh sets it): then every paid search, live model call
and Batch API job checks the ledger first and refuses when the run would go over, and records what it spent.

    AGENT_SPEND_CAP_USD=300 AGENT_RUN_ID=2026-10-04 ...      the cap and the run it counts for
    python3 python/agent_budget.py                            what this run has spent and has left
"""
from __future__ import annotations

import datetime
import fcntl
import json
import os
from pathlib import Path

LEDGER = Path(__file__).resolve().parent.parent / 'agent' / 'spend.jsonl'


class OverBudget(RuntimeError):
    pass


def cap():
    value = os.environ.get('AGENT_SPEND_CAP_USD', '').strip()
    return float(value) if value else None


def run_id():
    return os.environ.get('AGENT_RUN_ID', 'manual')


def spent():
    if not LEDGER.exists():
        return 0.0
    total = 0.0
    for line in LEDGER.read_text().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get('run') == run_id():
            total += float(row.get('usd') or 0)
    return total


def guard(estimate, what):
    """Refuses (OverBudget) when spending `estimate` USD now would take the run over its cap. No cap: nothing."""
    limit = cap()
    if limit is None:
        return
    if spent() + estimate > limit:
        raise OverBudget(f'agent budget: {what} would cost about ${estimate:.2f}; ${spent():.2f} of ${limit:.2f} spent this run')


def charge(usd, what):
    """Records money spent (only when a cap is set)."""
    if cap() is None or not usd:
        return
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        handle.write(json.dumps({'run': run_id(), 'usd': round(float(usd), 5), 'what': what,
                                 'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}) + '\n')


if __name__ == '__main__':
    limit = cap()
    print(f'run {run_id()}: ${spent():.2f} spent' + (f' of ${limit:.2f} (${limit - spent():.2f} left)' if limit else ' (no cap set)'))
