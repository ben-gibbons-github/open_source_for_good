"""Go green's audits leave the employers they flag in work/flagged_<kind>.json (one atomic write at the end of each audit run), so the addfacts claim never runs an audit itself: it reads these files (2026-12-04: the claim ran five audits inside one daemon call and hit the 30 s probe limit)."""
import json
import os
import time
from pathlib import Path

WORK = Path(__file__).resolve().parent / 'work'


def write(kind, keys):
    try:
        WORK.mkdir(exist_ok=True)
        p = WORK / f'flagged_{kind}.json'
        t = p.with_suffix('.tmp')
        t.write_text(json.dumps({'at': time.time(), 'keys': list(keys)}))
        os.replace(t, p)
    except Exception:
        pass


def read(kind):
    """(keys, at) or None."""
    try:
        d = json.loads((WORK / f'flagged_{kind}.json').read_text())
        return list(d.get('keys', [])), float(d.get('at', 0))
    except Exception:
        return None
