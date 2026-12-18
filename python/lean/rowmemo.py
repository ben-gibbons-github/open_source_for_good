"""A per-employer memory for audits that redo the same pattern matching on every run (optimize go green, 2026-12-02). One result per employer, keyed by a hash of exactly what the computation reads (its inputs here, its
rules and code in `version`), so an unchanged employer is never recomputed and a changed text or rule always is. The memory is scan_cache/memo_<name>.json (git-ignored, rebuilt when missing or unreadable)."""
import hashlib
import inspect
import json
import os
from pathlib import Path

DIR = Path(__file__).resolve().parent / 'scan_cache'


def version_of(*things):
    """A digest of the rules a computation depends on: compiled patterns (pattern and flags), functions (their source), files (their bytes) or any value's repr."""
    h = hashlib.sha1()
    for t in things:
        if hasattr(t, 'pattern'):
            h.update(f'{t.pattern}|{t.flags}'.encode())
        elif isinstance(t, Path):
            h.update(t.read_bytes())
        elif inspect.isfunction(t) or inspect.ismodule(t):
            h.update(inspect.getsource(t).encode())
        else:
            h.update(repr(t).encode())
        h.update(b'\x00')
    return h.hexdigest()


def run(name, rows, version, text_of, compute):
    """[compute(row) for row in rows], remembering each by row[0] and a hash of text_of(row). Results must be JSON values (tuples come back as lists)."""
    path = DIR / f'memo_{name}.json'
    try:
        memo = json.loads(path.read_text())
        memo = memo['rows'] if memo['version'] == version else {}
    except Exception:
        memo = {}
    out, kept, computed = [], {}, 0
    for row in rows:
        sha = hashlib.sha1(text_of(row).encode('utf-8', 'replace')).hexdigest()[:20]
        hit = memo.get(row[0])
        if not hit or hit[0] != sha:
            hit = [sha, compute(row)]
            computed += 1
        kept[row[0]] = hit
        out.append(hit[1])
    if computed or len(kept) != len(memo):
        try:
            DIR.mkdir(exist_ok=True)
            tmp = path.with_suffix(f'.{os.getpid()}.tmp')
            tmp.write_text(json.dumps({'version': version, 'rows': kept}))
            os.replace(tmp, path)
        except OSError:
            pass      # only a speed-up
    return out
