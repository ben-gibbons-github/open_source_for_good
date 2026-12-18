"""One writer scan (cleanup / negatives / whatitdoes plan) computed in a FORKED CHILD of the daemon (the owner's goal, 2026-11-17: no lock held long).

The scans are minutes of CPU; computed in a daemon thread they hold the GIL and every filing in the daemon slowed ten-fold (a `cleanup file` held its lock for 125 s, go green step 1 failed). The daemon's refresh now runs this script through its fork server and loads the pickle it writes (scan_cache/NAME.fresh.pkl). Run by the daemon only; never by hand.
"""
import pickle
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))


def main(name):
    import cleanup
    import negatives
    import whatitdoes
    # the daemon replaces cleanup.plan / negatives.plan / whatitdoes.failing by caching wrappers (and keeps the raw functions as _plan_raw / _failing_raw): this child must compute, never read the cache
    fn = {'cleanup': getattr(cleanup, '_plan_raw', cleanup.plan), 'negatives': getattr(negatives, '_plan_raw', negatives.plan), 'whatitdoes': getattr(whatitdoes, '_failing_raw', whatitdoes.failing)}[name]
    value = fn()
    out = HERE / 'scan_cache' / f'{name}.fresh.pkl'
    out.parent.mkdir(exist_ok=True)
    tmp = out.with_suffix('.tmp')
    tmp.write_bytes(pickle.dumps(value))
    tmp.replace(out)
    print('ok', name)


if __name__ == '__main__':
    main(sys.argv[1])
