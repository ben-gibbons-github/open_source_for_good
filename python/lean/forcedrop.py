"""Drops ONE named stored sentence, forced through (the owner, 2026-12-03: a sentence that must be dropped is dropped even when it breaks other rules; the gap it leaves is the writers' next work).

    bash python/lean/dbc.sh py lean/forcedrop.py drop KEY~WITH~TILDES org|qol|impact --contains TEXT~WITH~TILDES --reason TEXT~WITH~TILDES [--dry]

Finds exactly ONE stored sentence of that employer's field containing the text (refuses 0 or 2+, printing the candidates) and drops it through vet.drop_direct (tool dropdead: no floor or coverage rule refuses it;
the sentence is written to the error queue first, kind forced_drop, with the reason). Every call is also logged in work/forcedrop.jsonl.
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))


def drop(key, field, needle, reason, dry=False):
    import lean_db as L
    import rewrite as RW
    import vet
    old = RW.stored_text(key)
    if field not in old:
        return f'REFUSED: field must be one of {sorted(old)}'
    parts = L.split_sentences(old[field])
    hits = [s for s in parts if needle in s]
    if len(hits) != 1:
        return f'REFUSED: {len(hits)} stored sentences of {key} {field} contain that text' + ''.join(f'\n  - {h}' for h in hits)
    s = hits[0]
    print('SENTENCE:', s)
    if dry:
        return 'DRY RUN: would drop it'
    new = {field: ' '.join(x for x in parts if x != s)}
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
    try:
        ok = vet.drop_direct(key, new, sdb, 'forcedrop', {(field, s): ('forced_drop', reason)})
    finally:
        sdb.close()
    with open(HERE / 'work' / 'forcedrop.jsonl', 'a') as f:
        f.write(json.dumps({'at': time.time(), 'key': key, 'field': field, 'sentence': s, 'reason': reason, 'dropped': bool(ok)}) + '\n')
    return 'DROPPED (error queue row written)' if ok else 'NOT DROPPED: vet.drop_direct returned False'


def main():
    a = sys.argv[1:]
    if len(a) >= 3 and a[0] == 'drop' and '--contains' in a and '--reason' in a:
        def opt(n):
            i = a.index(n)
            return a[i + 1].replace('~', ' ') if i + 1 < len(a) else ''
        print(drop(a[1].replace('~', ' '), a[2], opt('--contains'), opt('--reason'), '--dry' in a))
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
