"""Floor exemptions (the owner, 2026-11-08: "Exempt list"). An employer whose summaries cannot reach their length floors from honest evidence is listed in
python/lean/floor_exemptions.json with its reason; `npm run green` ("summaries long enough") skips it.

    python3 python/lean/floorex.py build     # exempt every employer still under a floor that was already widened to its 40-search maximum (morefacts.py)
                                             # and had a rewrite round after it; keeps existing reasons, drops entries that now meet their floors
    python3 python/lean/floorex.py lock      # freezes the list: the green check honours ONLY the keys in floor_exemptions.lock.json
    python3 python/lean/floorex.py status
LOCKED (the owner, 2026-11-08: "lock the exemption list so that you don't start adding more employers to it without checking with me"): once the lock
file exists `build` refuses to run, the green check ignores any key that is not in the lock, and "floor exemption list is locked" fails when the
exemption file and the lock differ. Only the owner may change the list: ask first, then (with the owner's yes) delete the lock, rebuild, lock again.
An employer is NEVER exempted before it has been widened: the searches come first.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import morefacts as M  # noqa: E402
import negatives as N  # noqa: E402

FILE = HERE / 'floor_exemptions.json'
LOCK = HERE / 'floor_exemptions.lock.json'
REASON = ('The employer\'s 40 searches return mostly other organisations with similar names or too little about this one, so the summary cannot '
          'honestly reach its length floor (a longer one would attribute another organisation\'s facts to it). Exempted by the owner\'s decision, 2026-11-08.')


def load():
    if FILE.exists():
        return json.loads(FILE.read_text())
    return {'about': 'Employers exempt from the summary length floors, case by case (the owner, 2026-11-08). Built by python/lean/floorex.py.', 'exempt': {}}


def build():
    if LOCK.exists():
        raise SystemExit('the exemption list is LOCKED (floor_exemptions.lock.json): ask the owner before changing it')
    d = load()
    widened = {k for (k,) in M.log_db().execute('SELECT key FROM morefacts_log')}
    stuck = set(M.stuck_keys())
    new = {k: REASON for k in sorted(stuck & widened)}
    keep = {k: v for k, v in d['exempt'].items() if k in stuck}      # an entry that now meets its floors is dropped
    keep.update({k: v for k, v in new.items() if k not in keep})
    d['exempt'] = keep
    FILE.write_text(json.dumps(d, indent=1, ensure_ascii=False) + '\n')
    print(f'{len(keep)} employers exempt ({len(stuck - widened)} under a floor but not widened yet: not exempted)')


def lock():
    d = load()
    keys = sorted(d['exempt'])
    LOCK.write_text(json.dumps({'about': 'The locked floor-exemption list (the owner, 2026-11-08). Do not edit: ask the owner first.', 'lockedAt': __import__('time').strftime('%Y-%m-%d %H:%M:%S'), 'count': len(keys), 'keys': keys}, indent=1, ensure_ascii=False) + '\n')
    print(f'locked {len(keys)} employers')


if __name__ == '__main__':
    if sys.argv[1:2] == ['build']:
        build()
    elif sys.argv[1:2] == ['lock']:
        lock()
    else:
        d = load()
        print(json.dumps({'exempt': len(d['exempt']), 'stillUnderAFloor': len(M.stuck_keys())}))
