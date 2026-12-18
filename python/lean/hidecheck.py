"""Case-by-case exemptions from the extreme-case hiding rule (the owner, 2026-11-07).

An employer whose summaries discuss sexual abuse, murder, rape or extreme corporate misconduct (python/lean/extreme_terms.json) is hidden on the
live site unless it is exempt in python/lean/hide_exemptions.json with a specific reason. This tool hands reviewers the matching sentences:

    python3 python/lean/hidecheck.py status
    python3 python/lean/hidecheck.py claim WORKER [--n 20]     # a sheet of matching employers not yet decided (prints JSON; NO MORE WORK)
    python3 python/lean/hidecheck.py file SHEET OUT            # lines {"key", "decision": "exempt"|"hide", "reason"}; exempt ones are written to hide_exemptions.json
    python3 python/lean/hidecheck.py release SHEET

Exempt only when the term appears as the employer's MISSION or SERVICE or as coverage by a publisher (a charity for survivors, a rape-crisis service, a
news outlet, a school's safeguarding policy), and no summary states an allegation, finding, conviction or settlement of such an act BY the employer or its
staff. Anything else stays hidden ("hide"). A decision is final until someone edits the file.
"""
import fcntl
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lean_db as L  # noqa: E402

TERMS = re.compile(json.loads((HERE / 'extreme_terms.json').read_text())['pattern'], re.I)
EX = HERE / 'hide_exemptions.json'
TTL = 30 * 60
DDL = """CREATE TABLE IF NOT EXISTS hidecheck_claims (key TEXT PRIMARY KEY, worker TEXT, sheet TEXT, at REAL);
CREATE TABLE IF NOT EXISTS hidecheck_log (key TEXT PRIMARY KEY, at REAL, decision TEXT, reason TEXT, sheet TEXT);"""


def conn():
    db = L.connect()
    db.executescript(DDL)
    return db


def matches():
    G = json.loads((L.ROOT / 'server' / 'cache' / 'rubric_grades.json').read_text())['grades']
    exempt = json.loads(EX.read_text()).get('exempt', {})
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    out = {}
    for k, a, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if k not in G or k in exempt:
            continue
        sents = [x for t in (a, i, q) for x in L.split_sentences(t or '') if 'found no ' not in x[:90] and TERMS.search(x)]
        if sents:
            out[k] = sents
    sdb.close()
    return out


def claim(worker, n=20):
    db = conn()
    db.isolation_level = None
    m = matches()
    now = time.time()
    db.execute('BEGIN IMMEDIATE')
    done = {k for (k,) in db.execute('SELECT key FROM hidecheck_log')}
    busy = {k for (k,) in db.execute('SELECT key FROM hidecheck_claims WHERE at > ?', (now - TTL,))}
    # employers already hidden by the grade (hide flag) or by Org Health under 50 gain nothing from an exemption: they stay hidden whatever is decided
    G = json.loads((L.ROOT / 'server' / 'cache' / 'rubric_grades.json').read_text())['grades']
    keys = [k for k in m if k not in done and k not in busy and G[k].get('hide') != 1 and G[k]['org'] >= 50][:n]
    if not keys:
        db.execute('COMMIT')
        return None
    sid = 'hide-' + time.strftime('%Y%m%d-%H%M%S') + '-' + L.R.sha(worker, str(now))[:6]
    for k in keys:
        db.execute('INSERT OR REPLACE INTO hidecheck_claims (key, worker, sheet, at) VALUES (?,?,?,?)', (k, worker, sid, now))
    db.execute('COMMIT')
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    blocks = []
    for k in keys:
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone() or [k])[0]
        impact = (sdb.execute('SELECT ai_impact_summary FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone() or [''])[0] or ''
        blocks.append('\n'.join([f'## {k}', f'NAME: {name}', 'WHAT IT DOES: ' + (L.split_sentences(impact) or [''])[0][:300], 'SENTENCES THAT MATCH A TERM:'] + [f'  - {x[:500]}' for x in m[k][:6]]) + '\n')
    sdb.close()
    path = L.WORK / f'{sid}.md'
    L.WORK.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(blocks))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(keys)}


def file_sheet(sheet, path):
    db = conn()
    keys = {k for (k,) in db.execute('SELECT key FROM hidecheck_claims WHERE sheet = ?', (sheet,))}
    if not keys:
        raise SystemExit(f'no such sheet {sheet}')
    stored, bad = 0, []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            v = json.loads(line)
        except Exception:
            bad.append(('(unparsable line)', ['not valid JSON']))
            continue
        key = str(v.get('key', '')).replace('## ', '', 1).strip()
        dec = str(v.get('decision', '')).lower()
        reason = re.sub(r'\s+', ' ', str(v.get('reason', ''))).strip()
        if key not in keys:
            bad.append((key or '(no key)', ['key is not on this sheet']))
            continue
        if dec not in ('exempt', 'hide'):
            bad.append((key, ['decision must be "exempt" or "hide"']))
            continue
        if len(reason) < 40:
            bad.append((key, ['give a specific reason of at least 40 characters (what the term is about, and that no summary states such an act by the employer or its staff)']))
            continue
        if dec == 'exempt':
            with open(EX, 'r+') as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                d = json.load(f)
                d.setdefault('exempt', {})[key] = reason + ' (decided by a Haiku reviewer, 2026-11-07)'
                f.seek(0); f.truncate(); json.dump(d, f, indent=1, ensure_ascii=False)
        with db:
            db.execute('INSERT OR REPLACE INTO hidecheck_log (key, at, decision, reason, sheet) VALUES (?,?,?,?,?)', (key, time.time(), dec, reason, sheet))
            db.execute('DELETE FROM hidecheck_claims WHERE key = ?', (key,))
        stored += 1
    missing = [k for k in keys if db.execute('SELECT 1 FROM hidecheck_claims WHERE key = ?', (k,)).fetchone()]
    return {'stored': stored, 'bad': bad, 'missing': missing}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['status']:
        m = matches(); db = conn()
        done = {k: d for k, d in db.execute('SELECT key, decision FROM hidecheck_log')}
        print(json.dumps({'matching': len(m), 'decided': len([k for k in m if k in done]), 'exempt': len(json.loads(EX.read_text()).get('exempt', {}))}))
    elif a[:1] == ['claim']:
        r = claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 20)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['file']:
        r = file_sheet(a[1], a[2])
        print(f"stored {r['stored']}, rejected {len(r['bad'])}, still undecided {len(r['missing'])}")
        for k, p in r['bad']:
            print(f'  rejected {k}: {"; ".join(p)}')
    else:
        print(__doc__)
