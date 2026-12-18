"""Double Haiku sweep of every published employer's three summaries for KINDS OF ERRORS that might deserve a rule (the owner, 2026-11-26: "do a haiku reading double sweep reading through all employer's 3 summaries, and look for
the kinds of errors I would want to know about that might need rules. Group them by type, and then give them to me. Then we can decide together which ones actually need rules or not").

Two independent readers (pass 1 and pass 2: neither sees the other's findings) read each employer's org, impact and QoL summaries and list problems a reader of the site would care about, each with a short snake_case KIND
label, the verbatim sentence and why. The labels are free (new kinds are the point); problems the existing rules already catch are listed on the sheet so they are not reported again. A kind found by both readers on the
same employer is a strong signal. `report` groups everything by kind with counts, both-reader agreement and examples, for the owner to decide which kinds become rules.

    bash python/lean/dbc.sh py lean/errsweep.py plan                       # visible employers still to read in each pass -> work/errsweep_todo1.json / todo2.json
    bash python/lean/dbc.sh py lean/errsweep.py claim WORKER --pass 1|2 [--n 4]
    bash python/lean/dbc.sh py lean/errsweep.py file SHEET OUT_FILE        # lines {"key", "findings": [{"field": "org|impact|qol", "kind": "snake_case", "quote": "verbatim text", "why": "..."}]}
    bash python/lean/dbc.sh py lean/errsweep.py release SHEET
    bash python/lean/dbc.sh py lean/errsweep.py report [--min N]           # grouped by kind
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

TTL = 40 * 60
FIELDS = ('org', 'impact', 'qol')
DDL = (
    'CREATE TABLE IF NOT EXISTS errsweep_done (key TEXT, pass INTEGER, sha TEXT, worker TEXT, at REAL, PRIMARY KEY (key, pass))',
    'CREATE TABLE IF NOT EXISTS errsweep_claims (key TEXT, pass INTEGER, worker TEXT, sheet TEXT, at REAL, PRIMARY KEY (key, pass))',
    'CREATE TABLE IF NOT EXISTS errsweep_sheets (id TEXT PRIMARY KEY, worker TEXT, pass INTEGER, keys TEXT, made_at REAL)',
    'CREATE TABLE IF NOT EXISTS errsweep_found (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, pass INTEGER, field TEXT, kind TEXT, quote TEXT, why TEXT, worker TEXT, at REAL)',
    'CREATE INDEX IF NOT EXISTS errsweep_found_kind ON errsweep_found (kind)',
    'CREATE INDEX IF NOT EXISTS errsweep_found_key ON errsweep_found (key)',
)
NO_EVIDENCE = re.compile(r'^\s*Not enough evidence was available during \d+ searches?\.?\s*$', re.I)


def conn():
    db = L.connect()
    for q in DDL:
        db.execute(q)
    return db


def _sdb():
    return sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)


def _todo_file(p):
    return HERE / 'work' / f'errsweep_todo{p}.json'


def plan():
    import factcheck as F
    sdb = _sdb()
    db = conn()
    vis = set(L.visible_grades())
    done = {1: {}, 2: {}}
    for k, p, sha in db.execute('SELECT key, pass, sha FROM errsweep_done'):
        done[p][k] = sha
    todo = {1: [], 2: []}
    for key, o, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if key not in vis or not ((o or '') + (i or '') + (q or '')).strip():
            continue
        if all(not (t or '').strip() or NO_EVIDENCE.match(t) for t in (o, i, q)):
            continue
        sha = L.R.summaries_hash(i or '', q or '', o or '')
        for p in (1, 2):
            if done[p].get(key) != sha:
                todo[p].append(key)
    sdb.close()
    L.WORK.mkdir(parents=True, exist_ok=True)
    for p in (1, 2):
        _todo_file(p).write_text(json.dumps(todo[p]))
    return len(vis), len(todo[1]), len(todo[2])


def claim(worker, p, n=4):
    import factcheck as F
    todo = json.loads(_todo_file(p).read_text()) if _todo_file(p).exists() else []
    db = conn()
    db.isolation_level = None
    now = time.time()
    db.execute('BEGIN IMMEDIATE')
    busy = {k for (k,) in db.execute('SELECT key FROM errsweep_claims WHERE pass = ? AND at > ?', (p, now - TTL))}
    done = {k: sha for k, sha in db.execute('SELECT key, sha FROM errsweep_done WHERE pass = ?', (p,))}
    sdb = _sdb()
    picks = []
    for key in todo:
        if key in busy or key in done:      # a finished employer is skipped without reading its summaries (a changed summary is picked up by the next plan)
            continue
        t = F.summaries(sdb, key)
        if not t:
            continue
        sha = L.R.summaries_hash(t['impact'], t['qol'], t['org'])
        if done.get(key) == sha:
            continue
        picks.append((key, t))
        if len(picks) >= n:
            break
    if not picks:
        db.execute('COMMIT')
        sdb.close()
        return None
    sid = f'es{p}-' + time.strftime('%Y%m%d-%H%M%S') + '-' + str(abs(hash((worker, now))))[:6]
    for key, _t in picks:
        db.execute('INSERT OR REPLACE INTO errsweep_claims (key, pass, worker, sheet, at) VALUES (?,?,?,?,?)', (key, p, worker, sid, now))
    db.execute('INSERT OR REPLACE INTO errsweep_sheets (id, worker, pass, keys, made_at) VALUES (?,?,?,?,?)', (sid, worker, p, json.dumps([k for k, _t in picks]), now))
    db.execute('COMMIT')
    blocks = []
    for key, t in picks:
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
        blocks.append(f'## {key}\nNAME: {name}\nORG HEALTH SUMMARY (org):\n{t["org"]}\nIMPACT SUMMARY (impact):\n{t["impact"]}\nQUALITY OF LIFE SUMMARY (qol):\n{t["qol"]}\n')
    sdb.close()
    path = L.WORK / f'{sid}.md'
    path.write_text('\n'.join(blocks))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(picks)}


def _norm(s):
    return re.sub(r'\s+', ' ', re.sub(r'\[[\d,;\s–-]+\]', '', s or '')).strip().lower()


def file_sheet(sheet, out_file, worker=''):
    import factcheck as F
    db = conn()
    r = db.execute('SELECT keys, worker, pass FROM errsweep_sheets WHERE id = ?', (sheet,)).fetchone()
    if not r:
        raise SystemExit(f'no such sheet {sheet}')
    keys = set(json.loads(r[0]))
    worker = worker or r[1]
    p = r[2]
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
        fl = v.get('findings')
        if not isinstance(fl, list):
            bad.append((key, ['"findings" must be a list (empty when you found nothing)']))
            continue
        t = F.summaries(sdb, key) or {}
        probs, rows = [], []
        for i, f in enumerate(fl[:25]):
            if not isinstance(f, dict):
                probs.append(f'finding {i + 1}: not an object')
                continue
            fld, kind, quote, why = f.get('field'), re.sub(r'[^a-z0-9_]+', '_', str(f.get('kind', '')).lower()).strip('_')[:48], str(f.get('quote', '')), str(f.get('why', ''))[:300]
            if fld not in FIELDS or not kind or len(quote) < 6 or _norm(quote)[:60] not in _norm(t.get(fld, '')):
                probs.append(f'finding {i + 1}: field must be org, impact or qol; kind snake_case; quote must be verbatim text of that summary')
                continue
            rows.append((key, p, fld, kind, quote[:400], why, worker, time.time()))
        if probs:
            bad.append((key, probs[:4]))
            continue
        db.execute('DELETE FROM errsweep_found WHERE key = ? AND pass = ?', (key, p))
        db.executemany('INSERT INTO errsweep_found (key, pass, field, kind, quote, why, worker, at) VALUES (?,?,?,?,?,?,?,?)', rows)
        db.execute('INSERT OR REPLACE INTO errsweep_done (key, pass, sha, worker, at) VALUES (?,?,?,?,?)', (key, p, F.current_sha(sdb, key), worker, time.time()))
        db.execute('DELETE FROM errsweep_claims WHERE key = ? AND pass = ?', (key, p))
        seen.add(key)
        stored += 1
    db.commit()
    sdb.close()
    return {'stored': stored, 'bad': bad, 'missing': sorted(keys - seen)}


def release(sheet):
    db = conn()
    db.execute('DELETE FROM errsweep_claims WHERE sheet = ?', (sheet,))
    db.commit()


def report(min_n=1):
    db = conn()
    done = {p: n for p, n in db.execute('SELECT pass, COUNT(*) FROM errsweep_done GROUP BY pass')}
    both = {}
    for kind, key in db.execute('SELECT kind, key FROM errsweep_found'):
        both.setdefault((kind, key), set())
    for kind, key, p in db.execute('SELECT kind, key, pass FROM errsweep_found'):
        both[(kind, key)].add(p)
    agree = {}
    for (kind, key), ps in both.items():
        a = agree.setdefault(kind, [0, 0])
        a[0] += 1
        a[1] += 1 if len(ps) == 2 else 0
    out = []
    for kind, n, emp in db.execute('SELECT kind, COUNT(*), COUNT(DISTINCT key) FROM errsweep_found GROUP BY kind ORDER BY 2 DESC'):
        if n < min_n:
            continue
        ex = [{'key': k, 'field': f, 'quote': q[:200], 'why': w[:160]} for k, f, q, w in db.execute('SELECT key, field, quote, why FROM errsweep_found WHERE kind = ? ORDER BY RANDOM() LIMIT 3', (kind,))]
        out.append({'kind': kind, 'findings': n, 'employers': emp, 'foundByBothReaders': agree[kind][1], 'examples': ex})
    return {'employersReadPass1': done.get(1, 0), 'employersReadPass2': done.get(2, 0), 'kinds': out}


def yellow():
    """The owner, 2026-11-26 (7 contradictions and 14 implausible numbers: "yellow flagged for investigation, but not a failure"): the sweep's contradiction and implausible-number findings, grouped per employer with the number of
    readers who raised each, written to python/lean/yellow_flags.json (read by nothing that fails: a list for a person to investigate). The red part of rule 7 (one source, two figures) is a step 5 check (flagrules.same_source_conflicts)."""
    import flagrules as FR
    db = conn()
    fam = {'contradiction': re.compile(r'contradict|conflict|inconsisten'), 'implausible': re.compile(r'implausible|suspicious|unrealistic')}
    items = {}
    for key, p, kind, field, quote, why in db.execute('SELECT key, pass, kind, field, quote, why FROM errsweep_found'):
        for name, rx in fam.items():
            if rx.search(kind):
                k = (key, name, field, re.sub(r'\W+', ' ', quote.lower())[:60])
                e = items.setdefault(k, {'key': key, 'flag': name, 'field': field, 'quote': quote[:300], 'why': why[:240], 'readers': set()})
                e['readers'].add(p)
    sdb = _sdb()
    for key, o, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        sents = [x for t in (o, i, q) for x in L.split_sentences(t or '')]
        for s, implied, stated in FR.implied_workforce_conflicts(sents):
            k = (key, 'implausible', 'any', re.sub(r'\W+', ' ', s.lower())[:60])
            items.setdefault(k, {'key': key, 'flag': 'implausible', 'field': 'any', 'quote': s[:300], 'why': f'implies a workforce of about {implied:,} but the summary states {stated:,}', 'readers': set()})['readers'].add(0)
    sdb.close()
    out = sorted(({**e, 'readers': sorted(e['readers'])} for e in items.values()), key=lambda e: (-len(e['readers']), e['flag'], e['key']))
    (HERE / 'yellow_flags.json').write_text(json.dumps(out))
    return {'flags': len(out), 'employers': len({e['key'] for e in out}), 'bothReaders': sum(1 for e in out if len(e['readers']) >= 2), 'contradiction': sum(1 for e in out if e['flag'] == 'contradiction'), 'implausible': sum(1 for e in out if e['flag'] == 'implausible')}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['plan']:
        print('visible employers %d, to read in pass 1: %d, pass 2: %d' % plan())
    elif a[:1] == ['claim']:
        r = claim(a[1], int(a[a.index('--pass') + 1]), int(a[a.index('--n') + 1]) if '--n' in a else 4)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['file']:
        r = file_sheet(a[1], a[2], a[3] if len(a) > 3 else '')
        print(f"filed {r['stored']}, rejected {len(r['bad'])}, still open {len(r['missing'])}")
        for k, p in r['bad']:
            print(f'  rejected {k}: {"; ".join(p)}')
    elif a[:1] == ['yellow']:
        print(json.dumps(yellow()))
    elif a[:1] == ['release']:
        release(a[1])
        print('released')
    elif a[:1] == ['report']:
        print(json.dumps(report(int(a[a.index('--min') + 1]) if '--min' in a else 1), indent=1))
    else:
        print(__doc__)
