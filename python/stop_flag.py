"""The agents' stop flag (the owner, 2026-10-27: sentinel). While the flag file exists, the commands that let agents write answers
refuse: hand_score.py next and add, ai_batch.py release, fix and reask, checker_holds.py hold. Written by `sentinel.py stop`, by
`sentinel.py check` on a critical alert, and cleared by `sentinel.py resume` (a coordinator only).

    import stop_flag
    stop_flag.check('add')          # exits with the reason while the flag exists
    stop_flag.read()                # the flag's record, or None
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLAG = ROOT / 'server' / 'cache' / 'STOP_AGENTS'


def read():
    """The flag's record ({reason, at, by, checks}) when it exists, else None. A flag file that does not parse still stops."""
    if not FLAG.exists():
        return None
    try:
        return json.loads(FLAG.read_text())
    except (OSError, ValueError):
        return {'reason': 'the stop flag file does not parse', 'at': None, 'by': '?', 'checks': []}


def check(command: str) -> None:
    """Exits, naming the reason, while the flag exists. Called before the command does anything."""
    record = read()
    if record is None:
        return
    raise SystemExit(f'{command} refused: the agents are stopped (server/cache/STOP_AGENTS: {record.get("reason", "")}). '
                     'Nothing was written. The coordinator resumes with python3 python/sentinel.py resume (guardrails.md, Sentinel).')


def write(reason: str, by: str, checks=()) -> None:
    """Sets the flag (replaces an earlier one, keeping the first reason and time when there is one)."""
    previous = read()
    record = {'reason': reason, 'at': time.time() if previous is None else previous.get('at', time.time()), 'by': by,
              'checks': list(checks)}
    if previous and previous.get('checks') and reason.startswith('sentinel'):
        record['checks'] = sorted(set(previous['checks']) | set(checks))
    FLAG.parent.mkdir(parents=True, exist_ok=True)
    tmp = FLAG.with_name(FLAG.name + f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(record, indent=1))
    os.replace(tmp, FLAG)


def clear() -> bool:
    """Removes the flag. True when one was removed."""
    if FLAG.exists():
        FLAG.unlink()
        return True
    return False
