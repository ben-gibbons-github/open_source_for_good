"""Coordinator authentication (the owner's approval, 2026-10-27, item 1; guardrails.md, "Coordinator authentication").

Before, `JSFG_COORDINATOR=1` in the environment let a shell act as the coordinator. It is replaced by proof:

    python3 python/evidence_gateway.py coordinator init     # once: makes ~/.config/jsfg/coordinator.key (32 random bytes, mode 0600)
    export JSFG_COORDINATOR_TOKEN=$(python3 python/evidence_gateway.py coordinator token)   # in the coordinator's shell

A token is HMAC-SHA256(key, "coordinator|HOUR") for the current UTC hour, so it expires within the hour. Every coordinator action
checks it (is_coordinator / require) and is written to the coordinator log (coordinator_log, in the receipts database) with who
it was (the session, or the command), what it was (command and args), the --why that says why, and when. A coordinator action with
no --why is still logged; the sentinel's `coordinator_unattributed` check alerts on it (sentinel.py).

Limits, stated: agents run as the same OS user as this tool, so they could read the key file. The token is the coordinator's
convention and the log is what the sentinel checks; it is not a hard boundary against a process that reads the key.
Tests: python/tests/test_coordinator_auth.py (the key is a temporary file there, JSFG_COORDINATOR_KEY).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from pathlib import Path

KEY_ENV = 'JSFG_COORDINATOR_KEY'      # tests and dry runs only: another key file
WHY_HELP = 'a coordinator action: why (logged; the sentinel alerts on one with no why)'
TOKEN_ENV = 'JSFG_COORDINATOR_TOKEN'
HOW = 'evidence_gateway.py coordinator token, in the coordinator\'s shell (guardrails.md, "Coordinator authentication")'


def key_path() -> Path:
    return Path(os.environ.get(KEY_ENV) or Path.home() / '.config' / 'jsfg' / 'coordinator.key')


def init() -> Path:
    """Makes the key: 32 random bytes, mode 0600. Refused when a key exists (a key is made once and never overwritten)."""
    path = key_path()
    if path.exists():
        raise SystemExit(f'{path} exists: the coordinator key is made once and never overwritten')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(secrets.token_bytes(32))
    os.chmod(path, 0o600)
    return path


def load_key() -> bytes:
    path = key_path()
    if not path.exists():
        raise SystemExit(f'no coordinator key at {path}: evidence_gateway.py coordinator init (once)')
    data = path.read_bytes()
    if len(data) != 32:
        raise SystemExit(f'{path} is not 32 bytes: the coordinator key was changed')
    mode = path.stat().st_mode & 0o777
    if mode & 0o077:
        raise SystemExit(f'{path} is readable by others (mode {mode:o}): chmod 600 it')
    return data


def hour_of(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // 3600)


def token(now: float | None = None) -> str:
    """The token for the current UTC hour (or the hour of NOW)."""
    return hmac.new(load_key(), f'coordinator|{hour_of(now)}'.encode('utf-8'), hashlib.sha256).hexdigest()


def token_valid(text: str, now: float | None = None) -> bool:
    if not text or not text.strip():
        return False
    try:
        expected = token(now)
    except SystemExit:
        return False
    return hmac.compare_digest(expected, text.strip())


def is_coordinator(now: float | None = None) -> bool:
    """True when the environment carries this hour's token (JSFG_COORDINATOR_TOKEN)."""
    return token_valid(os.environ.get(TOKEN_ENV, ''), now)


def require(command: str) -> None:
    """Exits, naming the command, unless this shell carries a valid token. Nothing is done when it exits."""
    if not is_coordinator():
        raise SystemExit(f'{command} is a coordinator action: set {TOKEN_ENV} in the coordinator\'s shell ({HOW}). Nothing done.')


_WHY = ['']


def set_why(text: str) -> None:
    """The --why of this process's command (each CLI's main sets it), used by the authorise calls that do not pass one."""
    _WHY[0] = (text or '').strip()


def current_why() -> str:
    return _WHY[0]


def now_ms() -> int:
    return int(time.time() * 1000)


def log_action(command: str, *, args: str = '', why: str = '', session: str | None = None) -> None:
    """Writes one coordinator action to the coordinator log. Raises when it cannot: an action that is not logged is not done."""
    import evidence_gateway as eg   # lazy: evidence_gateway imports this module
    why = (why or '').strip() or current_why()
    db = eg.connect()
    try:
        with db:
            db.execute('INSERT INTO coordinator_log (at_ms, command, args, why, session) VALUES (?, ?, ?, ?, ?)',
                       (now_ms(), command, (args or '')[:500], (why or '').strip()[:500], session))
    finally:
        db.close()


def grant(monkeypatch=None) -> str:
    """Tests: makes the key if it is missing, sets this hour's token in the environment (when MONKEYPATCH is given), returns it."""
    if not key_path().exists():
        init()
    value = token()
    if monkeypatch is not None:
        monkeypatch.setenv(TOKEN_ENV, value)
    return value
