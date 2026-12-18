"""Haiku sweep of every published employer's impact opening sentence (the owner, 2026-11-26: "I noticed this as an opening impact sentence: Tennessee's government and the Energy Department describe its plan for about
$1.7 billion of investment in a center at Oak Ridge that would recycle used nuclear fuel. This is not a 'what it does' sentence. Do a sweep reading through all employer's impact openings using Haikus and flag any employer that
doesn't have the correct opening sentence that explains what the employer does, then add step 4 rules that catch these employers. We don't need to drop any sentences, the employers just need a new opening sentence").

A Haiku reads a sheet of employers: its NAME, the OPENING sentence of its impact summary, the sentences after it, and the opening of its org summary. It answers per employer: does the opening sentence say what the EMPLOYER ITSELF
does (its business, products, services, mission activity)? A verdict belongs to the exact opening sentence it judged (opensweep_found). A "no" verdict makes the employer fail step 5 ("impact openings say what the employer does",
style_rules.py finding opening_not_doing) and puts it on the what-it-does writers' list (whatitdoes.failing: they ADD a new opening sentence in front; nothing is dropped). A changed opening has no verdict yet: it is unswept
until a Haiku reads it (finding opening_unswept).

    bash python/lean/dbc.sh py lean/opensweep.py plan                    # visible employers whose current opening has no verdict -> work/opensweep_todo.json
    bash python/lean/dbc.sh py lean/opensweep.py claim WORKER [--n 12]   # a sheet: JSON {sheet, sheet_file, out_file, count} or NO MORE WORK
    bash python/lean/dbc.sh py lean/opensweep.py file SHEET OUT_FILE     # lines {"key", "does": true|false, "note"}
    bash python/lean/dbc.sh py lean/opensweep.py release SHEET
    bash python/lean/dbc.sh py lean/opensweep.py report
"""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L  # noqa: E402

ROOT = HERE.parents[1]
TODO = HERE / 'work' / 'opensweep_todo.json'
TTL = 30 * 60
NO_EVIDENCE = re.compile(r'^\s*Not enough evidence was available during \d+ searches?\.?\s*$', re.I)
DDL = (
    'CREATE TABLE IF NOT EXISTS opensweep_found (key TEXT PRIMARY KEY, sentence TEXT, does INTEGER, note TEXT, worker TEXT, at REAL)',
    'CREATE TABLE IF NOT EXISTS opensweep_claims (key TEXT PRIMARY KEY, worker TEXT, sheet TEXT, at REAL)',
    'CREATE TABLE IF NOT EXISTS opensweep_sheets (id TEXT PRIMARY KEY, worker TEXT, keys TEXT, made_at REAL)',
)


def conn():
    db = L.connect()
    for q in DDL:
        db.execute(q)
    return db


def _sdb():
    return sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)


def opening_of(impact):
    import whatitdoes as W
    return W.green_first_sentence(impact or '')


def verdicts():
    """{key: (sentence, does)} of every Haiku verdict (read-only, for the rules)."""
    try:
        db = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
        out = {k: (s, d) for k, s, d in db.execute('SELECT key, sentence, does FROM opensweep_found')}
        db.close()
        return out
    except Exception:
        return {}


def tried_keys(max_attempts=2):
    """The employers whose opening the what-it-does writers have rewritten max_attempts times or more since the opening sweep began (the owner's standing path for what cannot be fixed, 2026-11-18: try, then exempt): an
    employer whose sources say nothing about what it does (a legal form, a review count, a headcount) gets the best sentence they allow and is then excused from the Haiku verdict."""
    try:
        db = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
        start = (db.execute('SELECT MIN(at) FROM opensweep_found').fetchone() or [0])[0] or 0
        out = {k for (k,) in db.execute('SELECT key FROM whatitdoes_log WHERE at >= ? GROUP BY key HAVING COUNT(*) >= ?', (start, max_attempts))}
        try:      # a sheet that included the employer is an attempt even when its sentence was refused (a thin-evidence employer never stores one): 3 claims since the sweep started
            out |= {k for (k,) in db.execute('SELECT key FROM whatitdoes_attempts WHERE n >= ? AND last_at >= ?', (max_attempts + 1, start))}
        except sqlite3.OperationalError:
            pass
        db.close()
        return out
    except Exception:
        return set()


def _visible_keys():
    return set(L.visible_grades())


def _candidates(rows, vis, have):
    for key, impact in rows:
        if key not in vis or not (impact or '').strip() or NO_EVIDENCE.match(impact):
            continue
        op = opening_of(impact)
        if op and have.get(key, (None,))[0] != op:
            yield key


def plan():
    sdb = _sdb()
    vis = _visible_keys()
    have = verdicts()
    todo = list(_candidates(sdb.execute('SELECT employer_key, ai_impact_summary FROM scraped_employer_cache'), vis, have))
    sdb.close()
    L.WORK.mkdir(parents=True, exist_ok=True)
    tmp = TODO.with_suffix('.tmp')      # atomic: a claim never reads a half-written plan
    tmp.write_text(json.dumps(todo))
    tmp.replace(TODO)
    return len(vis), len(todo)


def claim(worker, n=12, _replanned=False):
    """A plan snapshot that yields no sheet is never trusted: the plan is rebuilt once from the audit's own rule (opening != the judged sentence) before NO MORE WORK (2026-12-03)."""
    import factcheck as F
    if not TODO.exists():      # never planned or removed: plan now instead of NO MORE WORK (2026-12-03)
        plan()
    todo = json.loads(TODO.read_text()) if TODO.exists() else []
    db = conn()
    db.isolation_level = None
    now = time.time()
    # speed only (step 1, 2026-12-03): the scan reads with no transaction; BEGIN IMMEDIATE only re-checks who is busy and inserts (the scan used to hold lean.sqlite's write lock against every pool)
    have = {k: s for k, (s, _d) in verdicts().items()}
    sdb = _sdb()
    picks = []
    for _attempt in range(4):
        busy = {k for (k,) in db.execute('SELECT key FROM opensweep_claims WHERE at > ?', (time.time() - TTL,))}
        picks = []
        for key in todo:
            if key in busy:
                continue
            t = F.summaries(sdb, key)
            if not t or NO_EVIDENCE.match(t['impact'] or '') or not (t['impact'] or '').strip():
                continue
            op = opening_of(t['impact'])
            if not op or have.get(key) == op:
                continue
            picks.append((key, t, op))
            if len(picks) >= n:
                break
        if not picks:
            break
        db.execute('BEGIN IMMEDIATE')
        busy = {k for (k,) in db.execute('SELECT key FROM opensweep_claims WHERE at > ?', (time.time() - TTL,))}
        picks = [p for p in picks if p[0] not in busy]
        if picks:
            break
        db.execute('COMMIT')
    if not picks:
        sdb.close()
        if not _replanned:
            plan()
            return claim(worker, n, True)
        return None
    sid = 'os-' + time.strftime('%Y%m%d-%H%M%S') + '-' + str(abs(hash((worker, now))))[:6]
    for key, _t, _o in picks:
        db.execute('INSERT OR REPLACE INTO opensweep_claims (key, worker, sheet, at) VALUES (?,?,?,?)', (key, worker, sid, now))
    db.execute('INSERT OR REPLACE INTO opensweep_sheets (id, worker, keys, made_at) VALUES (?,?,?,?)', (sid, worker, json.dumps([k for k, _t, _o in picks]), now))
    db.execute('COMMIT')
    blocks = []
    for key, t, op in picks:
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
        import whatitdoes as W
        rest = [s for s in L.split_sentences(t['impact'])][1:3]
        org1 = (L.split_sentences(t['org'] or '') or [''])[0]
        lines = [f'## {key}', f'NAME: {name}', f'IMPACT OPENING SENTENCE: {op}']
        for i, s in enumerate(rest, 1):
            lines.append(f'  impact sentence {i + 1}: {s[:300]}')
        if org1:
            lines.append(f'  org summary begins: {org1[:300]}')
        blocks.append('\n'.join(lines) + '\n')
    sdb.close()
    path = L.WORK / f'{sid}.md'
    path.write_text('\n'.join(blocks))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(picks)}


def file_sheet(sheet, out_file, worker=''):
    import factcheck as F
    db = conn()
    r = db.execute('SELECT keys, worker FROM opensweep_sheets WHERE id = ?', (sheet,)).fetchone()
    if not r:
        raise SystemExit(f'no such sheet {sheet}')
    keys = set(json.loads(r[0]))
    worker = worker or r[1]
    sdb = _sdb()
    stored, bad, seen = 0, [], set()
    for line in Path(out_file).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            v = json.loads(line)
        except Exception:
            bad.append(('(unparsable line)', ['not valid JSON']))
            continue
        key = str(v.get('key', '')).replace('## ', '', 1).strip()
        if key not in keys:
            bad.append((key or '(no key)', ['key is not on this sheet']))
            continue
        if v.get('does') not in (True, False):
            bad.append((key, ['"does" must be true or false']))
            continue
        t = F.summaries(sdb, key) or {}
        op = opening_of(t.get('impact', ''))
        if not op:
            continue
        db.execute('INSERT OR REPLACE INTO opensweep_found (key, sentence, does, note, worker, at) VALUES (?,?,?,?,?,?)', (key, op, int(bool(v['does'])), str(v.get('note', ''))[:300], worker, time.time()))
        db.execute('DELETE FROM opensweep_claims WHERE key = ?', (key,))
        seen.add(key)
        stored += 1
    db.commit()
    sdb.close()
    return {'stored': stored, 'bad': bad, 'missing': sorted(keys - seen)}


def release(sheet):
    db = conn()
    db.execute('DELETE FROM opensweep_claims WHERE sheet = ?', (sheet,))
    db.commit()


def report():
    db = conn()
    tot = db.execute('SELECT COUNT(*), SUM(1 - does) FROM opensweep_found').fetchone()
    ex = [{'key': k, 'sentence': s[:220], 'note': n} for k, s, n in db.execute('SELECT key, sentence, note FROM opensweep_found WHERE does = 0 ORDER BY RANDOM() LIMIT 25')]
    return {'judged': tot[0], 'notWhatItDoes': tot[1] or 0, 'examples': ex}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['plan']:
        print('visible employers %d, openings still to judge %d' % plan())
    elif a[:1] == ['claim']:
        r = claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 12)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['file']:
        r = file_sheet(a[1], a[2], a[3] if len(a) > 3 else '')
        print(f"filed {r['stored']}, rejected {len(r['bad'])}, still open {len(r['missing'])}")
        for k, p in r['bad']:
            print(f'  rejected {k}: {"; ".join(p)}')
    elif a[:1] == ['release']:
        release(a[1])
        print('released')
    elif a[:1] == ['report']:
        print(json.dumps(report(), indent=1))
    else:
        print(__doc__)
