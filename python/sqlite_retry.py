"""Writers' SQLite connections that wait out a lock (the owner's approval, 2026-10-27, item 10: database contention).

    import sqlite_retry
    db = sqlite_retry.connect(path)            # busy timeout 60 s, and the retrying connection class below
    with db:                                   # the commit of a `with` block is retried too
        db.execute('INSERT ...')

Every write call of a RetryConnection (execute, executemany, executescript, commit, and the commit at the end of a `with`
block) is retried on "database is locked" or "database is busy", with backoff from 0.1 s doubling to 5 s, until 300 s have
passed in all. SQLite's own busy timeout (60 s, set on the connection) comes first; the retry is the second line. Any other
error is raised at once, and a retry that runs out raises an OperationalError that says how long it waited.

Reads are not retried here (they are not what locks a database). Tests: python/tests/test_sqlite_retry.py.
"""
from __future__ import annotations

import sqlite3
import time
from typing import Callable, TypeVar

BUSY_TIMEOUT_S = 60
BUSY_TIMEOUT_MS = BUSY_TIMEOUT_S * 1000
RETRY_TOTAL_S = 300
BACKOFF_START_S = 0.1
BACKOFF_CAP_S = 5.0
LOCKED_TEXT = ('database is locked', 'database is busy')

T = TypeVar('T')


def is_locked(error: BaseException) -> bool:
    """True for SQLite's lock errors (the text is the only stable mark the driver gives)."""
    return isinstance(error, sqlite3.OperationalError) and any(text in str(error).lower() for text in LOCKED_TEXT)


def retry_locked(call: Callable[[], T], *, label: str = 'write', total_s: float | None = None,
                 sleep: Callable[[float], None] | None = None, clock: Callable[[], float] | None = None) -> T:
    """Calls CALL, and calls it again while it raises a lock error, backing off, until TOTAL_S (RETRY_TOTAL_S) has passed.
    Returns CALL's value. The defaults are read at call time (so a test may replace them)."""
    total_s = RETRY_TOTAL_S if total_s is None else total_s
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    start = clock()
    delay = BACKOFF_START_S
    tries = 0
    while True:
        try:
            return call()
        except sqlite3.OperationalError as error:
            if not is_locked(error):
                raise
            tries += 1
            waited = clock() - start
            if waited >= total_s:
                raise sqlite3.OperationalError(f'{label}: still locked after {waited:.0f} s and {tries} tries: {error}') from error
            sleep(min(delay, BACKOFF_CAP_S, total_s - waited))
            delay = min(delay * 2, BACKOFF_CAP_S)


class RetryConnection(sqlite3.Connection):
    """A connection whose write calls wait out a lock (see the module doc)."""

    def execute(self, sql, parameters=(), /):
        return retry_locked(lambda: super(RetryConnection, self).execute(sql, parameters), label=_label(sql))

    def executemany(self, sql, parameters, /):
        return retry_locked(lambda: super(RetryConnection, self).executemany(sql, parameters), label=_label(sql))

    def executescript(self, script, /):
        return retry_locked(lambda: super(RetryConnection, self).executescript(script), label='script')

    def commit(self):
        return retry_locked(lambda: super(RetryConnection, self).commit(), label='commit')

    def __exit__(self, exc_type, exc, tb):
        # The with-block's commit runs inside the C code, so it is retried here; an error inside the block rolls back as usual.
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        return False


def _label(sql: str) -> str:
    return ' '.join(str(sql).split()[:3])[:60] or 'write'


def connect(database, **kwargs) -> RetryConnection:
    """sqlite3.connect with the busy timeout (60 s, also as the PRAGMA) and RetryConnection. Keyword arguments go to sqlite3.connect."""
    timeout = kwargs.pop('timeout', BUSY_TIMEOUT_S)
    kwargs['factory'] = RetryConnection
    db = sqlite3.connect(database, timeout=timeout, **kwargs)
    db.execute(f'PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}')
    return db
