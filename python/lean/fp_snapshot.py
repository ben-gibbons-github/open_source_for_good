"""One snapshot of chunkmemo.fingerprints() for a whole go green audit step (speed only, optimize go green, 2026-12-03).
Fourteen audits each ran the same five GROUP BY / size queries over lean.sqlite and the citations table (0.7 s alone, 3 to 4 s when they ran together). dbd.audit_step takes the snapshot ONCE before it starts the step's
audits (`snapshot`) and removes it when they have finished; chunkmemo.fingerprints() reads it while it is under SNAP_TTL old. A fingerprint only decides whether a remembered chunk is reused, and the snapshot is taken
BEFORE any audit reads its rows, so a chunk's stored result is never older than the fingerprint it is filed under (a change after the snapshot shows up in the next run's fingerprint and recomputes the chunk).
`compare` prints whether the stored snapshot equals fingerprints() computed afresh (a test aid)."""
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
FILE = HERE / 'scan_cache' / 'fp_step.json'


def snapshot():
    import chunkmemo as CM
    FILE.parent.mkdir(exist_ok=True)
    fp = CM._fingerprints_live()
    tmp = FILE.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps({'at': time.time(), 'fp': fp}))
    os.replace(tmp, FILE)
    return len(fp)


def remove():
    try:
        FILE.unlink()
    except OSError:
        pass


if __name__ == '__main__':
    a = sys.argv[1:2]
    if a == ['snapshot']:
        print(snapshot())
    elif a == ['remove']:
        remove()
    elif a == ['compare']:
        import chunkmemo as CM
        snap = json.loads(FILE.read_text())['fp']
        live = CM._fingerprints_live()
        diff = [k for k in set(snap) | set(live) if snap.get(k) != live.get(k)]
        print(f'snapshot {len(snap)} keys, live {len(live)} keys, different {len(diff)}', diff[:5])
