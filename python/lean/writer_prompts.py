"""The writers' compact rule block (the owner, 2026-12-04: "a step 4 rule that the writer prompt has been updated for every type of defect found (within reason, keep the prompt compressed)").

writer_rules.json maps globs over ACCEPTED rule ids (rule_status; several globs joined with |) to ONE short instruction each. `block()` is printed at the top of every writer sheet (cleanup, negatives,
whatitdoes, addfacts). `audit()` is go green step 4's check: every accepted rule id must match an entry, every line stays short, the block stays under the cap, and every writer tool must print it.

    bash python/lean/dbc.sh py lean/writer_prompts.py audit      # {"accepted": n, "uncovered": [...], "tooLong": [...], "blockChars": n, "toolsMissing": [...]}
    bash python/lean/dbc.sh py lean/writer_prompts.py block      # the block as the writers see it
"""
import fnmatch
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
FILE = HERE / 'writer_rules.json'
LINE_CAP = 260      # one line: a short instruction
BLOCK_CAP = 3000      # characters of the whole block: keep it compressed
TOOLS = ('cleanup', 'negatives', 'whatitdoes', 'addfacts')


def _entries():
    return json.loads(FILE.read_text()).get('entries', {})


def block():
    """The block every writer sheet starts with."""
    try:
        e = _entries()
    except Exception:
        return ''
    return 'RULES EVERY SENTENCE YOU WRITE MUST FOLLOW (each one is checked and a sentence that breaks one is rejected or dropped):\n' + '\n'.join(f'- {v}' for v in e.values()) + '\n\n'


def rating_note(key, n):
    """2026-12-04 (pipeline flaw): a writer was shown a source whose review rating the rating judge found unusable, wrote the rating, and vet refused it, again and again. The sheet now says so on the source."""
    try:
        import cleanup as C
        if (key, int(n or 0)) in C._rating_no():
            return ' [RATING UNUSABLE (another organisation or no scale): never state a rating, score or review count from this source]'
    except Exception:
        pass
    return ''


MAX_SHEETS = 3      # 2026-12-04 (pipeline flaw): an employer no stored source can fill was served again and again (about ten refusals each); after 3 sheets in a day with no progress it waits for more searches


def served_out(db, table):
    """The employers of a claim table that had MAX_SHEETS sheets in the last 24 hours with no change since (sig): not served again until they change or the day passes."""
    import time
    _ensure(db, table)
    return {k: s for k, s in db.execute(f'SELECT key, sig FROM {table} WHERE tries >= ? AND since > ?', (MAX_SHEETS, time.time() - 86400))}


def _ensure(db, table):
    have = {r[1] for r in db.execute(f'PRAGMA table_info({table})')}
    for col, typ in (('tries', 'INTEGER NOT NULL DEFAULT 0'), ('sig', "TEXT NOT NULL DEFAULT ''"), ('since', 'REAL NOT NULL DEFAULT 0')):
        if col not in have:
            db.execute(f'ALTER TABLE {table} ADD COLUMN {col} {typ}')


def lease(db, table, key, worker, sheet, sig):
    """Records one sheet for an employer: the try count goes up while its signature (what the summaries hold) is unchanged within a day, and starts again otherwise."""
    import time
    _ensure(db, table)
    now = time.time()
    r = db.execute(f'SELECT tries, sig, since FROM {table} WHERE key = ?', (key,)).fetchone()
    tries, since = (r[0] + 1, r[2]) if r and r[1] == sig and r[2] > now - 86400 else (1, now)
    db.execute(f'INSERT OR REPLACE INTO {table} (key, worker, sheet, at, tries, sig, since) VALUES (?,?,?,?,?,?,?)', (key, worker, sheet, now, tries, sig, since))


def _covers(rule_id, entries):
    rid = re.sub(r'^style:', '', rule_id)
    for pats in entries:
        for pat in pats.split('|'):
            if fnmatch.fnmatchcase(rid, pat.strip()):
                return True
    return False


def audit():
    import rule_status as RS
    e = _entries()
    ids = [r['rule'] for r in RS.listing() if r['status'] == 'accepted']
    uncovered = sorted(i for i in ids if not _covers(i, e))
    too_long = [v[:50] for v in e.values() if len(v) > LINE_CAP]
    b = block()
    missing = []
    for t in TOOLS:
        src = (HERE / f'{t}.py').read_text()
        if 'writer_prompts' not in src:
            missing.append(t)
    return {'accepted': len(ids), 'entries': len(e), 'uncovered': uncovered, 'tooLong': too_long, 'blockChars': len(b), 'blockCap': BLOCK_CAP, 'toolsMissing': missing}


def selftest():
    """Unit proof of the step 4 check (guard_selftest.py): the audit names an accepted rule no entry covers and passes a covered one. Returns a list of problems."""
    import rule_status as RS
    real = RS.listing
    try:
        probe = 'selftest_rule_with_no_line'
        RS.listing = lambda *a, **k: [{'rule': probe, 'status': 'accepted'}, {'rule': probe + '_candidate', 'status': 'candidate'}]
        got = audit()['uncovered']
    finally:
        RS.listing = real
    bad = []
    if got != ['selftest_rule_with_no_line']:
        bad.append(f'writer prompts: the audit did not name exactly the uncovered accepted rule (got {got})')
    if not _covers('style:abc_x', {'abc_*|zzz': 'line'}):
        bad.append('writer prompts: a covering glob was not honoured')
    return bad


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['block']:
        print(block())
    else:
        print(json.dumps(audit()))
