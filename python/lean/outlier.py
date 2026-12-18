"""Review pool for the step 5 outlier rules (the owner, 2026-11-14, popup: "Haiku review pool, I sample"). Go green writes server/cache/outliers.json at the end of every run: for each outlier rule the employers
it flagged and why. A reviewer takes a sheet of employers, reads each one's grade, reason line, three summaries and stored evidence, and decides:

  exempt   the grade is right as it stands: the employer is recorded in server/green/reviewed_outliers.json under every rule that flagged it, with the reviewer's note (go green then skips it);
  regrade  the grade is wrong: the employer is queued in python/lean/outlier_regrade.json for the main session (queue it, grade it, re-balance);
  summary  the grade is right but the org summary leaves out the matter the grade charges: queued in the same file for the main session (the serious-matters writers add the matter, then it is re-checked).

    bash python/lean/dbc.sh outlier claim WORKER [--n 6]          # a sheet (JSON: sheet, sheet_file, out_file, count) or NO MORE WORK
    bash python/lean/dbc.sh outlier file SHEET OUT_FILE WORKER     # lines {"key","decision":"exempt"|"regrade"|"summary","note":"what you read and why (40+ characters)"}
    bash python/lean/dbc.sh outlier release SHEET
The main session samples the decisions (python3 python/lean/outlier.py decisions) before trusting the exemptions; every decision is also kept in lean.sqlite outlier_decisions.
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'python' / 'rubric'))
import lean_db as L  # noqa: E402

FLAGS = ROOT / 'server' / 'cache' / 'outliers.json'
ALLOW = ROOT / 'server' / 'green' / 'reviewed_outliers.json'
REGRADE = HERE / 'outlier_regrade.json'
TTL = 30 * 60


def conn():
    c = sqlite3.connect(str(L.DB), timeout=120)
    c.execute('CREATE TABLE IF NOT EXISTS outlier_claims (key TEXT PRIMARY KEY, worker TEXT, sheet TEXT, at REAL)')
    c.execute('CREATE TABLE IF NOT EXISTS outlier_decisions (key TEXT, decision TEXT, note TEXT, rules TEXT, worker TEXT, at REAL)')
    return c


def flagged():
    """{key: {rule: reason}} from the last go green run."""
    try:
        d = json.loads(FLAGS.read_text())
    except Exception:
        return {}
    out = {}
    for rule, items in d.get('rules', {}).items():
        for it in items:
            out.setdefault(it['key'], {})[rule] = it['reason']
    return out


def claim(worker, n=6):
    import evidence as EV
    c = conn()
    now = time.time()
    # A second round (at most three reviews per employer): an employer sent back for a regrade or a summary sentence that still trips a rule gets one more review, which sees the first note.
    nrev = {}
    last = {}
    for k, d, note in c.execute('SELECT key, decision, note FROM outlier_decisions ORDER BY at'):
        nrev[k] = nrev.get(k, 0) + 1
        last[k] = (d, note)
    done = {k for k, n_ in nrev.items() if n_ >= 3 or last[k][0] == 'exempt'}
    busy = {k for (k,) in c.execute('SELECT key FROM outlier_claims WHERE at > ?', (now - TTL,))}
    todo = [k for k in flagged() if k not in done and k not in busy][:n]
    if not todo:
        return None
    g = json.loads((ROOT / 'server' / 'cache' / 'rubric_grades.json').read_text())['grades']
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    sid = f'ol{int(now)}-{worker}'
    blocks = []
    fl = flagged()
    for k in todo:
        c.execute('INSERT OR REPLACE INTO outlier_claims (key, worker, sheet, at) VALUES (?,?,?,?)', (k, worker, sid, now))
        r = s.execute('SELECT name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone() or (k, '', '', '')
        gr = g.get(k, {})
        prev = f"ROUND 2: a reviewer first said {last[k][0]!r} because: {last[k][1]} Since then the employer was regraded or its org summary was changed; judge what it looks like NOW and exempt it when the grade now matches the evidence." if k in last else ''
        lines = [f'## {k}', prev, f'EMPLOYER: {r[0] or k}', 'FLAGGED BY: ' + ' | '.join(f'{rule}: {why}' for rule, why in fl[k].items()),
                 f"GRADES: Impact {gr.get('impact')}, QoL {gr.get('qol')}, Org {gr.get('org')} (raw {gr.get('raw')}); chips {gr.get('categories')}", f"GRADER'S REASON: {gr.get('why', '')}",
                 f'ORG SUMMARY: {r[1]}', f'IMPACT SUMMARY: {r[2]}', f'QOL SUMMARY: {r[3]}', 'STORED EVIDENCE (n, domain, title, excerpt; every item the reason line or a summary cites is shown, then the first 25):']
        import re as _re
        allit = EV.items(k)
        cited_nums = {int(x) for t in (str(gr.get('why', '')), r[1] or '', r[2] or '', r[3] or '') for x in _re.findall(r'\[(\d+)\]', t)}
        first = allit[:25]
        extra = [a for a in allit[25:] if int(a.get('n') or 0) in cited_nums][:45]      # every item the reason line or a summary cites is shown (2026-11-15: reviewers could not verify [101] or [27] and kept sending employers back)
        for a in first + extra:
            lines.append(f"  [{a.get('n')}] {a.get('domain', '')} | {a.get('title', '')} | {str(a.get('excerpt') or a.get('passage') or '')[:300].replace(chr(10), ' ')}")
        blocks.append('\n'.join(lines) + '\n')
    c.commit()
    path = HERE / 'work' / f'{sid}.md'
    path.parent.mkdir(exist_ok=True)
    path.write_text('\n'.join(blocks))
    (HERE / 'work' / f'{sid}.keys.json').write_text(json.dumps(todo))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(HERE / 'work' / f'{sid}.jsonl'), 'count': len(todo)}


def release(sheet):
    c = conn()
    c.execute('DELETE FROM outlier_claims WHERE sheet = ?', (sheet,))
    c.commit()


def file_sheet(sheet, out_file, worker=''):
    keys = set(json.loads((HERE / 'work' / f'{sheet}.keys.json').read_text()))
    fl = flagged()
    c = conn()
    allow = json.loads(ALLOW.read_text()) if ALLOW.exists() else {}
    regrade = json.loads(REGRADE.read_text()) if REGRADE.exists() else {}
    stored, bad = {'exempt': 0, 'regrade': 0, 'summary': 0}, []
    seen = set()
    for line in Path(out_file).read_text().splitlines():
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except ValueError:
            bad.append('a line is not JSON')
            continue
        k, dec, note = d.get('key'), d.get('decision'), str(d.get('note') or '').strip()
        if k not in keys:
            bad.append(f'{k}: not on this sheet')
        elif dec not in ('exempt', 'regrade', 'summary'):
            bad.append(f'{k}: decision must be "exempt", "regrade" or "summary"')
        elif len(note) < 40:
            bad.append(f'{k}: the note must say what you read and why (40+ characters)')
        else:
            rules = list(fl.get(k, {}))
            if dec == 'exempt':
                for rule in rules:
                    allow.setdefault(rule, {})[k] = f'Haiku review ({worker}): {note}'
            else:
                regrade[k] = {'kind': dec, 'rules': rules, 'note': note, 'worker': worker, 'at': time.time()}
            c.execute('INSERT INTO outlier_decisions (key, decision, note, rules, worker, at) VALUES (?,?,?,?,?,?)', (k, dec, note, json.dumps(rules), worker, time.time()))
            c.execute('DELETE FROM outlier_claims WHERE key = ?', (k,))
            stored[dec] += 1
            seen.add(k)
    c.commit()
    ALLOW.write_text(json.dumps(allow, indent=1, ensure_ascii=False) + '\n')
    REGRADE.write_text(json.dumps(regrade, indent=1, ensure_ascii=False) + '\n')
    missing = sorted(keys - seen)
    print(f"stored {stored['exempt']} exempt, {stored['regrade']} regrade, {stored['summary']} summary; rejected {len(bad)}; still open {len(missing)}" + (' | ' + ' | '.join(bad[:6]) if bad else ''))
    if bad:
        sys.exit(3)


def decisions(n=20):
    c = conn()
    rows = c.execute('SELECT key, decision, rules, note FROM outlier_decisions ORDER BY at DESC LIMIT ?', (n,)).fetchall()
    for k, d, r, note in rows:
        print(f'{d:8s} {k} {r}\n    {note[:300]}')


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['decisions']:
        decisions(int(a[1]) if len(a) > 1 else 20)
    elif a[:1] == ['status']:
        c = conn()
        print(json.dumps({'flagged': len(flagged()), 'decided': c.execute('SELECT COUNT(*) FROM outlier_decisions').fetchone()[0], 'regrade': len(json.loads(REGRADE.read_text())) if REGRADE.exists() else 0}))
    else:
        print(__doc__)
