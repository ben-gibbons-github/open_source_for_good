"""The disk floor (the owner, 2026-10-25, guardrails batch 3 check 29): the dev server and the scoring tools stop when the data volume has
less than FLOOR_GB (20 GB, decimal) free. The dev server's side is server/.../ConfigGuardrails.diskFloorCheck (the same number).

    from disk_floor import require_free
    require_free()            # exits with a message below the floor; used by score_queue.py next/add
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

FLOOR_GB = 20
ROOT = Path(__file__).resolve().parent.parent


def free_gb(path=ROOT / 'server' / 'cache') -> float:
    target = Path(path)
    return shutil.disk_usage(target if target.exists() else ROOT).free / 1e9


def require_free(floor_gb=FLOOR_GB, path=ROOT / 'server' / 'cache', free=free_gb) -> float:
    """The free GB; exits (code 1) below the floor, saying how much is free and what to do."""
    gb = free(path)
    if gb < floor_gb:
        sys.exit(f'Only {gb:.1f} GB free on the data volume (floor {floor_gb} GB): the scoring tools stop here. Free space first '
                 '(checkpoint the -wal files from Python, clear server/cache/http and old backups; see sqlite-wal-disk-space).')
    return gb


if __name__ == '__main__':
    print(f'{require_free():.1f} GB free (floor {FLOOR_GB} GB)')
