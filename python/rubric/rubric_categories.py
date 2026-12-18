"""The three category types of every rubric-graded employer (rubricCategories.md; the site's chips, python/chips.py).

Separate from the grades (they do not change a grade, so they carry no rubric version): a table `categories` in rubric_grades.sqlite, filled
by haiku workers in sheets of 40 employers and exported beside the grades (rubric_db.py export adds each grade's `categories`).

    python3 python/rubric/rubric_categories.py claim WORKER [--second]   # --second: employers with Impact above 50 and one real category (needs a second)
    python3 python/rubric/rubric_categories.py claim WORKER      # a sheet of graded employers that have none yet (prints JSON; NO MORE WORK)
    python3 python/rubric/rubric_categories.py file SHEET OUT    # store the valid lines: {"key": "...", "categories": ["a", "b", "none"]}
    python3 python/rubric/rubric_categories.py release SHEET     # give a sheet back
    python3 python/rubric/rubric_categories.py status            # graded, with categories, missing, claimed
    python3 python/rubric/rubric_categories.py check             # exit 1 while any graded employer lacks three legal categories
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'python'))
import rubric_db as R  # noqa: E402
import chips  # noqa: E402

SHEET = 40
TTL = 30 * 60
DDL = """
CREATE TABLE IF NOT EXISTS categories (key TEXT PRIMARY KEY, c1 TEXT NOT NULL, c2 TEXT NOT NULL, c3 TEXT NOT NULL, worker TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS cat_claims (key TEXT PRIMARY KEY, worker TEXT NOT NULL, sheet TEXT NOT NULL, at REAL NOT NULL);
"""


def conn():
    db = R.connect()
    db.executescript(DDL)
    return db


def graded_keys(db):
    return [k for (k,) in db.execute('SELECT key FROM grades WHERE version = ? ORDER BY graded_at', (R.RUBRIC_VERSION,))]


def problems(values):
    """Exactly three tokens, legal (chips.py), real categories first then none, no repeats."""
    if not isinstance(values, list) or len(values) != 3:
        return ['categories must be a list of exactly 3 tokens (real categories it fits, best first, padded with none)']
    out = chips.problems(values)
    seen_none = False
    for v in values:
        if v == chips.NONE:
            seen_none = True
        elif seen_none:
            out.append('none must come after the real categories')
            break
    return out


def real_count(values):
    return sum(1 for v in (values or []) if v != chips.NONE)


def second_chip_problem(values, impact):
    """The owner's rule (2026-11-06): Impact above 50 with at least one real token needs at least two; all-none employers are exempt."""
    if impact is not None and impact > 50 and real_count(values) == 1:
        return ['an employer with Impact above 50 needs a second real category after the first (rubricCategories.md "Second chip")']
    return []


def second_keys():
    """Graded employers (the live export) with Impact above 50 and exactly one real category."""
    exp = json.loads((HERE.parents[1] / 'server' / 'cache' / 'rubric_grades.json').read_text())['grades']
    return [k for k, g in exp.items() if (g.get('impact', 0) > 50 and real_count(g.get('categories')) == 1) or (g.get('impact', 0) > 60 and real_count(g.get('categories')) == 0)]      # 2026-11-15: an Impact 80+ employer with no real chip at all (go green outlier rule 'impact against chips') is offered too


def claim(worker, n=SHEET, second=False):
    if second:
        return claim_second(worker, n)
    return claim_missing(worker, n)


def claim_second(worker, n):
    db = conn()
    db.isolation_level = None
    db.execute('BEGIN IMMEDIATE')
    now = time.time()
    todo = second_keys()
    claimed = {k for (k,) in db.execute('SELECT key FROM cat_claims WHERE at > ? AND sheet LIKE ?', (now - TTL, 'cat2-%'))}
    keys = [k for k in todo if k not in claimed][:n]
    if not keys:
        db.execute('COMMIT')
        return None
    sid = 'cat2-' + time.strftime('%Y%m%d-%H%M%S') + '-' + R.sha(worker, str(now))[:6]
    for k in keys:
        db.execute('INSERT OR REPLACE INTO cat_claims (key, worker, sheet, at) VALUES (?,?,?,?)', (k, worker, sid, now))
    db.execute('COMMIT')
    s = R.server_ro()
    rows = R.block_rows(s, keys)
    s.close()
    have = categories_of(db)
    R.WORK.mkdir(parents=True, exist_ok=True)
    path = R.WORK / f'{sid}.md'
    path.write_text('\n'.join(R.block_text(k, rows[k]) + f'CURRENT CATEGORIES: {have.get(k)}\n' for k in keys if k in rows))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(R.WORK / f'{sid}.jsonl'), 'count': len([k for k in keys if k in rows])}


def claim_missing(worker, n=SHEET):
    db = conn()
    db.isolation_level = None
    db.execute('BEGIN IMMEDIATE')
    now = time.time()
    held = db.execute('SELECT sheet FROM cat_claims WHERE worker = ? AND at > ? LIMIT 1', (worker, now - TTL)).fetchone()
    if held:
        sid = held[0]
        keys = [k for (k,) in db.execute('SELECT key FROM cat_claims WHERE sheet = ?', (sid,))]
        db.execute('COMMIT')
    else:
        rows = db.execute("""SELECT g.key FROM grades g LEFT JOIN categories c ON c.key = g.key LEFT JOIN cat_claims q ON q.key = g.key
                             WHERE g.version = ? AND c.key IS NULL AND (q.key IS NULL OR q.at < ?) ORDER BY g.graded_at LIMIT ?""",
                          (R.RUBRIC_VERSION, now - TTL, n)).fetchall()
        keys = [r[0] for r in rows]
        if not keys:
            db.execute('COMMIT')
            return None
        sid = 'cat-' + time.strftime('%Y%m%d-%H%M%S') + '-' + R.sha(worker, str(now))[:6]
        for k in keys:
            db.execute('INSERT OR REPLACE INTO cat_claims (key, worker, sheet, at) VALUES (?,?,?,?)', (k, worker, sid, now))
        db.execute('COMMIT')
    s = R.server_ro()
    rows = R.block_rows(s, keys)
    s.close()
    R.WORK.mkdir(parents=True, exist_ok=True)
    path = R.WORK / f'{sid}.md'
    path.write_text('\n'.join(R.block_text(k, rows[k]) for k in keys if k in rows))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(R.WORK / f'{sid}.jsonl'), 'count': len([k for k in keys if k in rows])}


def file_sheet(sheet, path):
    db = conn()
    keys = [k for (k,) in db.execute('SELECT key FROM cat_claims WHERE sheet = ?', (sheet,))]
    if not keys:
        raise SystemExit(f'no such sheet {sheet}')
    stored, bad = 0, []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            g = json.loads(line)
        except Exception:
            bad.append(('(unparsable line)', ['not valid JSON']))
            continue
        key = str(g.get('key', '')).replace('## ', '', 1).strip()
        if key not in keys:
            bad.append((key or '(no key)', ['key is not on this sheet']))
            continue
        p = problems(g.get('categories'))
        second = sheet.startswith('cat2-')
        if second and not p:
            _imp = (json.loads((HERE.parents[1] / 'server' / 'cache' / 'rubric_grades.json').read_text())['grades'].get(key) or {}).get('impact', 0)
            if real_count(g['categories']) < (2 if _imp > 75 else 1) or (real_count(g['categories']) < 2 and (db.execute('SELECT c1 FROM categories WHERE key = ?', (key,)).fetchone() or ('',))[0] != chips.NONE):
                p = ['this sheet is for real categories: give at least two real tokens when Impact is above 75, else at least one (and two when the employer already has one real category)']
            else:
                first = db.execute('SELECT c1 FROM categories WHERE key = ?', (key,)).fetchone()
                if first and first[0] != chips.NONE and g['categories'][0] != first[0]:
                    p = [f'keep the first category ({first[0]}) and add the second after it']
        if p:
            bad.append((key, p))
            continue
        c = g['categories']
        with db:
            cur = db.execute(('INSERT OR REPLACE' if second else 'INSERT OR IGNORE') + ' INTO categories (key, c1, c2, c3, worker, at) VALUES (?,?,?,?,?,?)',
                             (key, c[0], c[1], c[2], sheet.split('-')[0] if False else sheet, time.time()))
        stored += cur.rowcount
    done = {k for (k,) in db.execute('SELECT key FROM categories')}
    missing = [k for k in keys if k not in done]
    return {'stored': stored, 'bad': bad, 'missing': missing}


def release(sheet):
    db = conn()
    with db:
        db.execute('DELETE FROM cat_claims WHERE sheet = ? AND key NOT IN (SELECT key FROM categories)', (sheet,))


def categories_of(db=None):
    db = db or conn()
    return {k: [a, b, c] for k, a, b, c in db.execute('SELECT key, c1, c2, c3 FROM categories')}


def status():
    db = conn()
    g = set(graded_keys(db))
    have = set(categories_of(db)) & g
    now = time.time()
    claimed = db.execute('SELECT count(*) FROM cat_claims WHERE at > ? AND key NOT IN (SELECT key FROM categories)', (now - TTL,)).fetchone()[0]
    return {'graded': len(g), 'withCategories': len(have), 'missing': len(g - have), 'claimedOpen': claimed}


def check():
    db = conn()
    cats = categories_of(db)
    out = []
    for k in graded_keys(db):
        c = cats.get(k)
        if c is None:
            out.append(f'{k}: no categories')
        else:
            out += [f'{k}: {p}' for p in problems(c)]
    return out


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['claim']:
        r = claim(a[1], second='--second' in a)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['file']:
        r = file_sheet(a[1], a[2])
        print(f"stored {r['stored']}, rejected {len(r['bad'])}, still without categories {len(r['missing'])}")
        for k, p in r['bad']:
            print(f'  rejected {k}: {"; ".join(p)}')
        for k in r['missing'][:20]:
            print(f'  missing {k}')
    elif a[:1] == ['release']:
        release(a[1])
        print('released')
    elif a[:1] == ['status']:
        print(json.dumps(status()))
    elif a[:1] == ['check']:
        p = check()
        print('OK' if not p else f'{len(p)} problem(s)')
        for line in p[:20]:
            print('  ' + line)
        sys.exit(1 if p else 0)
    else:
        print(__doc__)
