"""Fast path for the writer tools (negatives.py, whatitdoes.py; cleanup.py has the same inline): forward `claim` and `file` to the central daemon (dbd.py) BEFORE the tool loads
its heavy imports, and WAIT while the daemon restarts (its loop is alive) instead of falling back to loading the rule book in every lane (2026-11-13: that fallback exhausted memory).

    if __name__ == '__main__': import daemon_fast; daemon_fast.run('negatives', 8, 'still open')
"""
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(tool, default_n, still_word):
    a = sys.argv[1:]
    if a[:1] not in (['claim'], ['file']):
        return
    sys.path.insert(0, str(HERE))
    import dbclient
    t0 = time.time()
    while not dbclient.SOCK.exists() and time.time() - t0 < 900:
        try:
            os.kill(int((HERE / 'dbd_loop.pid').read_text()), 0)
        except Exception:
            return          # no daemon loop: the tool does the work itself
        time.sleep(5)
    if not dbclient.SOCK.exists():
        return
    try:
        if a[0] == 'claim':
            r = dbclient.call(tool, 'claim', a[1], int(a[a.index('--n') + 1]) if '--n' in a else default_n)
            print(json.dumps(r) if r else 'NO MORE WORK')
        else:
            r = dbclient.call(tool, 'file', a[1], a[2])
            print(f"stored {r['stored']}, rejected {len(r['bad'])}, {still_word} {len(r['missing'])}")
            for k, p in r['bad']:
                print(f'  rejected {k}: {"; ".join(p)}')
    except dbclient.Unavailable:
        return
    sys.exit(0)
