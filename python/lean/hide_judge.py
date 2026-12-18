"""Judging the summaries that mention a matter the hide policy hides an employer for (the owner, 2026-11-11: "guard against employers being shown when their summaries mention things that
should get them hidden"). python/lean/hide_terms.json lists the categories (severe legal, severe regulatory, serious worker protection, serious physical safety, scam, harmful business);
a keyword match is only a candidate (a hospital treating amputations, a modern-slavery policy and a phishing scam are matches that must NOT hide an employer), so a reader judges each
(employer, category) match: `hide` when the sentences tie that serious matter to THIS employer (or, for harmful_business, say it is its business), `ok` otherwise. The judgements are
exported to python/lean/hide_judged.json, which the server (RedFlagHiding.ts) uses to hide the `hide` ones and `npm run green` uses to assert every match is judged and every `hide` is hidden.

    python3 python/lean/hide_judge.py plan
    python3 python/lean/hide_judge.py claim WORKER [--n 12]
    python3 python/lean/hide_judge.py file SHEET OUT WORKER     # OUT: {"labels": [{"key","category","label":"hide"|"ok","why":"..."}]}
    python3 python/lean/hide_judge.py export                    # writes hide_judged.json
    python3 python/lean/hide_judge.py status
"""
import os
import hashlib
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
TERMS = json.loads((HERE / 'hide_terms.json').read_text())['categories']
RX = {k: re.compile(v, re.I) for k, v in TERMS.items()}
# The owner, 2026-11-15 ("hiding isn't a sticky property"): the extreme terms (python/lean/extreme_terms.json) are a keyword candidate like the others, judged per sentence by a reader: Thorn's own mission ("against child
# sexual abuse") is not an allegation against it. Exempt employers (hide_exemptions.json) are still skipped.
RX['extreme_case'] = re.compile(json.loads((HERE / 'extreme_terms.json').read_text())['pattern'], re.I)
TODO = HERE / 'work' / 'hide_todo.json'
OUT = HERE / 'hide_judged.json'


SIZED_RX = re.compile(r'\b(\d{1,3}(?:,\d{3})+|\d{3,6})\s+(?:employees|staff|workers|team members|colleagues|nurses|teachers|physicians|doctors|caregivers)\b', re.I)
SIZE_AGNOSTIC = ('scam', 'harmful_business', 'extreme_case')      # the categories that hide an employer whatever its size (the owner's 9.13.0 decision)


def sized(summaries):
    """100 or more staff by the summaries' own headcount (the same rule as sizedBySummaries in RedFlagHiding.ts)."""
    text = ' '.join(x or '' for x in summaries)
    if any(int(m.group(1).replace(',', '')) >= 100 for m in SIZED_RX.finditer(text)):
        return True
    return bool(re.search(r'\b(?:thousands|hundreds) of (?:employees|staff|workers)\b', text, re.I))


def sha(key, category, sentence):
    return hashlib.sha1(f'{key}|{category}|{sentence}'.encode()).hexdigest()[:16]


def _db():
    import lean_db as L
    c = sqlite3.connect(str(L.DB), timeout=120)
    c.execute('CREATE TABLE IF NOT EXISTS hide_judgements (sha TEXT PRIMARY KEY, key TEXT, category TEXT, label TEXT, why TEXT, worker TEXT, at REAL)')
    c.execute('CREATE TABLE IF NOT EXISTS hide_claims (sha TEXT PRIMARY KEY, worker TEXT, at REAL)')
    return c


def matches(key, summaries):
    """{category: [matching sentences]} of an employer's three summaries ('found no' lines left out)."""
    import lean_db as L
    sents = [x for t in summaries for x in L.split_sentences(t or '') if 'found no ' not in x[:90]]
    out = {}
    for cat, rx in RX.items():
        hit = [x for x in sents if rx.search(x)]
        if hit:
            out[cat] = hit
    return out


SIZED_OF = {}
CHECKED = {}      # {employer key: the hash of its summaries under the current hide rules} for every visible employer (filled by candidates())


def rules_hash():
    """The hide rules as they stand: the keyword categories, the exemptions and the size rule. A change to any of them makes every employer's hide check stale."""
    h = hashlib.sha1()
    for f in ('hide_terms.json', 'hide_exemptions.json'):
        h.update((HERE / f).read_bytes())
    h.update(repr((SIZE_AGNOSTIC, SIZED_RX.pattern)).encode())
    return h.hexdigest()[:12]


def employer_hash(summaries, rh=None):
    return hashlib.sha1(((rh or rules_hash()) + '|' + '\n'.join(x or '' for x in summaries)).encode()).hexdigest()[:16]


_HJ_ROWS = []
_HJ_CTX = {}


def _hj_part(i):
    """One contiguous share of the summaries (a worker process): ([(key, hash)], [(key, matches, sized)])."""
    G, ex, rh = _HJ_CTX['G'], _HJ_CTX['ex'], _HJ_CTX['rh']
    checked, found = [], []
    for key, a, i_, q in _HJ_ROWS[i]:
        if key in G:
            checked.append((key, employer_hash((a, i_, q), rh)))
        if key in G and key not in ex:
            m = matches(key, (a, i_, q))
            if m:
                found.append((key, m, sized((a, i_, q))))
    return checked, found


def candidates():
    """optimize go green (2026-11-25): the per-employer matching runs in forked worker processes over contiguous shares, merged in order, so the result equals the serial pass."""
    global _HJ_ROWS
    import lean_db as L
    import multiprocessing as mp
    G = L.visible_grades()
    ex = set(json.loads((HERE / 'hide_exemptions.json').read_text())['exempt'])
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows = list(s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'))
    s.close()
    out = {}
    CHECKED.clear()
    _HJ_CTX.update({'G': G, 'ex': ex, 'rh': rules_hash()})
    # optimize go green (2026-12-02): each employer's matches are remembered while its summaries and the rules are unchanged (rowmemo.py), instead of matching 29,000 employers again on every run
    import rowmemo as RM
    rh = _HJ_CTX['rh']
    for key, a, i_, q in rows:
        if key in G:
            CHECKED[key] = employer_hash((a, i_, q), rh)
    wanted = [r for r in rows if r[0] in G and r[0] not in ex]
    version = RM.version_of(*[x for k in sorted(RX) for x in (k, RX[k])], SIZED_RX, matches, sized, L.split_sentences, L.ABBREV)

    def one(row):
        m = matches(row[0], row[1:])
        return [m, sized(row[1:]) if m else False]
    for row, (m, sz) in zip(wanted, RM.run('hide_judge', wanted, version, lambda r: '\x00'.join(str(x) for x in r[1:]), one)):
        if m:
            out[row[0]] = m
            SIZED_OF[row[0]] = sz
    return out


def plan():
    c = _db()
    done = {r[0] for r in c.execute('SELECT sha FROM hide_judgements')}
    cand = candidates()
    todo = []
    for key, m in cand.items():
        for cat, sents in m.items():
            if all(sha(key, cat, x) in done for x in sents):
                continue
            todo.append({'key': key, 'category': cat, 'sentences': sents[:3], 'shas': [sha(key, cat, x) for x in sents]})
    TODO.parent.mkdir(exist_ok=True)
    TODO.write_text(json.dumps(todo))
    print(f'{len(todo)} (employer, category) matches to judge, in {len({t["key"] for t in todo})} employers')


def claim(worker, n=12):
    todo = json.loads(TODO.read_text()) if TODO.exists() else []
    c = _db()
    now = time.time()
    done = {r[0] for r in c.execute('SELECT sha FROM hide_judgements')}
    busy = {r[0] for r in c.execute('SELECT sha FROM hide_claims WHERE at > ?', (now - 40 * 60,))}
    pick = [t for t in todo if not all(x in done for x in t['shas']) and t['shas'][0] not in busy][:n]
    if not pick:
        return None
    import lean_db as L
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    lines = []
    for i, t in enumerate(pick, 1):
        name = (s.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (t['key'],)).fetchone() or [t['key']])[0]
        lines.append(f"{i}. EMPLOYER: {name}  | CATEGORY: {t['category']}")
        for x in t['sentences']:
            lines.append(f'     - {x}')
        lines.append('')
        c.execute('INSERT OR REPLACE INTO hide_claims (sha, worker, at) VALUES (?,?,?)', (t['shas'][0], worker, now))
    c.commit()
    sid = f'hj{int(now)}-{worker}'
    (HERE / 'work' / f'{sid}.md').write_text('\n'.join(lines))
    (HERE / 'work' / f'{sid}.meta.json').write_text(json.dumps(pick))
    return {'sheet': sid, 'sheet_file': str(HERE / 'work' / f'{sid}.md'), 'out_file': str(HERE / 'work' / f'{sid}.json'), 'count': len(pick)}


def file_sheet(sheet, path, worker):
    pick = json.loads((HERE / 'work' / f'{sheet}.meta.json').read_text())
    try:
        labels = json.loads(Path(path).read_text())['labels']
        assert len(labels) == len(pick), f'needs {len(pick)} labels, got {len(labels)}'
        for t, l in zip(pick, labels):
            assert l.get('key') == t['key'] and l.get('category') == t['category'], f"label {l.get('key')} does not match sheet entry {t['key']} ({t['category']})"
            assert l.get('label') in ('hide', 'ok'), 'label is hide or ok'
            assert len(str(l.get('why', ''))) >= 20, 'why: 20+ characters'
    except Exception as e:
        sys.exit(f'REJECTED: {e}')
    c = _db()
    now = time.time()
    for t, l in zip(pick, labels):
        for h in t['shas']:
            c.execute('INSERT OR REPLACE INTO hide_judgements (sha, key, category, label, why, worker, at) VALUES (?,?,?,?,?,?,?)', (h, t['key'], t['category'], l['label'], l['why'][:400], worker, now))
        c.execute('DELETE FROM hide_claims WHERE sha = ?', (t['shas'][0],))
    c.commit()
    print(f'filed {len(pick)}: hide {sum(1 for l in labels if l["label"] == "hide")}, ok {sum(1 for l in labels if l["label"] == "ok")}')


def export():
    """Hiding is not sticky (the owner, 2026-11-15: "employers are default shown and then only hidden if they match the hiding criteria on that pass"): an employer is listed to hide only when one of its CURRENT
    summary sentences matches a hide category and was judged hide-worthy; a judgement of a sentence that has since been rewritten away hides nobody. `checked` holds, for every visible employer whose matches are all judged
    (or that has none), the hash of its summaries under the current hide rules: green asserts every visible employer's hash is current."""
    c = _db()
    rows = c.execute('SELECT sha, key, category, label, why FROM hide_judgements').fetchall()
    cand = candidates()
    current = {sha(k, cat, x) for k, m in cand.items() for cat, sents in m.items() for x in sents}
    label_of = {r[0]: r[3] for r in rows}
    hide = {}
    stale = 0
    for _sha, k, cat, lab, why in rows:
        if lab != 'hide':
            continue
        if _sha not in current:
            stale += 1
            continue
        if not any(r['category'] == cat for r in hide.get(k, [])):
            hide.setdefault(k, []).append({'category': cat, 'why': why})
    checked = {}
    for k, h in CHECKED.items():
        m = cand.get(k)
        if not m or all(sha(k, cat, x) in label_of for cat, sents in m.items() for x in sents):
            checked[k] = h
    OUT.write_text(json.dumps({'about': 'Judgements of summary matches for python/lean/hide_terms.json (hide_judge.py export): `hide` lists the employers a reader judged to be tied to a hide-worthy matter by a sentence their summaries STILL hold; `checked` is each visible employer\'s hide-check hash under the rules in `rulesHash`.',
                               'rulesHash': rules_hash(), 'hide': hide, 'checked': checked}, ensure_ascii=False, indent=1))
    print(f'exported {len(rows)} judgements, {len(hide)} employers to hide ({stale} hide judgements ignored: their sentence is no longer in the summaries), {len(checked)} employers checked under rules {rules_hash()}')


def audit():
    """For the green check: the visible employers' matches that are not judged yet, the employers judged hide (by a sentence they still hold; they must be hidden), and the employers whose hide check is not current under the latest rules."""
    c = _db()
    done = {r[0]: r[3] for r in c.execute('SELECT sha, key, category, label FROM hide_judgements')}
    cand = candidates()
    unjudged, hide = {}, {}
    for key, m in cand.items():
        for cat, sents in m.items():
            labels = [done.get(sha(key, cat, x)) for x in sents]
            if any(l is None for l in labels):
                unjudged.setdefault(key, []).append(cat)
            if any(l == 'hide' for l in labels) and (cat in SIZE_AGNOSTIC or not SIZED_OF.get(key)):
                hide.setdefault(key, []).append(cat)      # a sized employer is hidden only for a scam or a harmful business
    try:
        exported = json.loads(OUT.read_text())
    except Exception:
        exported = {}
    checked = exported.get('checked') or {}
    unchecked = sorted(k for k, h in CHECKED.items() if checked.get(k) != h and k not in unjudged)
    return {'matches': sum(len(m) for m in cand.values()), 'employers': len(cand), 'unjudged': unjudged, 'hide': hide, 'unchecked': unchecked[:200], 'uncheckedCount': len(unchecked), 'visible': len(CHECKED), 'rulesHash': rules_hash()}


def status():
    c = _db()
    todo = json.loads(TODO.read_text()) if TODO.exists() else []
    done = {r[0] for r in c.execute('SELECT sha FROM hide_judgements')}
    left = [t for t in todo if not all(x in done for x in t['shas'])]
    lab = dict(c.execute('SELECT label, COUNT(*) FROM hide_judgements GROUP BY label').fetchall())
    print(json.dumps({'toJudge': len(todo), 'left': len(left), 'judgements': lab}))


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['plan']:
        plan()
    elif a[:1] == ['claim']:
        r = claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 12)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['file']:
        file_sheet(a[1], a[2], a[3] if len(a) > 3 else '')
    elif a[:1] == ['export']:
        export()
    elif a[:1] == ['audit']:
        print(json.dumps(audit()))
    elif a[:1] == ['status']:
        status()
    else:
        print(__doc__)
