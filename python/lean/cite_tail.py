"""Citations at the end of the sentence (the owner, 2026-11-11: "all citations are at the end of sentences ... just move the citations to the end of each sentence; it's ok if a
sentence ends with multiple citations").  A citation marker is [3], [3, 5] or [3-5]; "at the end" means every marker of a sentence sits in the run just before the sentence's
closing punctuation:  "The company's own website says it serves 40 clinics [2][7]."  A marker anywhere else in the sentence breaks the rule (`npm run green`: "citations are at
the end of the sentence").  `run` moves the markers (nothing else in the sentence changes) in the served summaries and the lean answers, and keeps the old text in
lean.sqlite `cite_tail_log`.

    python3 python/lean/cite_tail.py test "A sentence [4] with a marker."
    python3 python/lean/cite_tail.py audit              # how many sentences / employers break the rule (visible employers)
    python3 python/lean/cite_tail.py run [--limit N]    # move them in every employer's three summaries
"""
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
CITE = r'\[(?:\d+(?:\s*[,;–-]\s*\d+)*)\]'
MARK = re.compile(CITE)
# head, the trailing run of markers, the closing punctuation (quotes and brackets included); the same expression runs in server/green/green.check.ts
SPLIT = re.compile(r'^(.*?)((?:\s*' + CITE + r')*)([.!?"”’\')\s]*)$', re.S)


def _pieces(sentence):
    """The real sentences inside what the loose splitter calls one (a sentence that opens on a digit or a currency sign): a marker that ends one of them is NOT mid-sentence."""
    import vet as _V
    s = (sentence or '').strip()
    return _V._strict_split(s) if s else []


def violates(sentence):
    ps = _pieces(sentence)
    if len(ps) > 1:
        return any(violates(p) for p in ps)
    m = SPLIT.match(sentence.strip())
    return bool(m and MARK.search(m.group(1)))


def move(sentence):
    """The sentence with every marker moved to the end (in order of appearance, an exact repeat dropped); a sentence that already complies is returned unchanged."""
    s = sentence.strip()
    ps = _pieces(s)
    if len(ps) > 1:      # each real sentence keeps its own markers
        return ' '.join(move(p) for p in ps) if violates(s) else sentence
    m = SPLIT.match(s)
    if not m or not MARK.search(m.group(1)):
        return sentence
    head, tail, punct = m.group(1), m.group(2), m.group(3)
    marks = []
    for tok in MARK.findall(head) + MARK.findall(tail):
        if tok not in marks:
            marks.append(tok)
    body = re.sub(r'\s*' + CITE, '', head)
    body = re.sub(r'[ \t]{2,}', ' ', body)
    body = re.sub(r'\s+([,;:.!?)])', r'\1', body).rstrip()
    return f"{body} {''.join(marks)}{punct}"


def sentences(text):
    # 2026-12-04: the STRICT split (a sentence that opens on a digit or a currency sign starts a new one). With lean_db.split_sentences '... website [5]. $2.4B ... [54].' counted as ONE sentence, so this tool moved [5]
    # onto the second claim (a wrong attribution) and the uncited pull then removed the first sentence.
    import vet as _V
    return _V._strict_split(text or '') if (text or '').strip() else []


def move_text(text):
    out = text
    for x in sentences(text):
        if violates(x):
            out = out.replace(x, move(x), 1)
    return out


def audit():
    import lean_db as L
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    n, emp, total = 0, set(), 0
    ex = []
    for key, a, i, q in s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if key not in G:
            continue
        for t in (a, i, q):
            for x in sentences(t):
                if MARK.search(x):
                    total += 1
                if violates(x):
                    n += 1
                    emp.add(key)
                    if len(ex) < 4:
                        ex.append((key, x[:160], move(x)[-60:]))
    return n, len(emp), total, ex


MEMO = HERE / 'scan_cache' / 'cite_tail_memo.json'


def _code_hash():
    """Hash of everything that decides whether a text needs a move: the regexes, violates / move / move_text and the sentence splitter (speed memo, optimize go green 2026-12-04)."""
    import hashlib
    import inspect
    import lean_db as L
    h = hashlib.sha256()
    for part in (CITE, SPLIT.pattern, str(SPLIT.flags), inspect.getsource(violates), inspect.getsource(move), inspect.getsource(move_text), inspect.getsource(sentences), inspect.getsource(L.split_sentences), L.ABBREV.pattern):
        h.update(part.encode())
    return h.hexdigest()[:16]


def run(limit=None, dry=False):
    import hashlib
    import json
    import lean_db as L
    code = _code_hash()
    try:
        _m = json.loads(MEMO.read_text())
        clean = set(_m['h']) if _m.get('code') == code else set()
    except (OSError, ValueError, AttributeError, KeyError):
        clean = set()
    newclean = set()
    db = L.conn() if hasattr(L, 'conn') else sqlite3.connect(str(L.DB), timeout=120)
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}', uri=True, timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    db.execute('CREATE TABLE IF NOT EXISTS cite_tail_log (key TEXT, field TEXT, old TEXT, new TEXT, at REAL)')
    F = {'ai_summary': ('org', 'org_summary'), 'ai_impact_summary': ('impact', 'impact_summary'), 'employee_qol_summary': ('qol', 'qol_summary')}
    rows = sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache').fetchall()
    changed = 0
    for key, a, i, q in rows:
        new = {}
        for col, text in zip(F, (a, i, q)):
            if not text:
                continue
            th = hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest()[:20]      # only a text that needed no move is remembered
            if th in clean:
                newclean.add(th)
                continue
            if any(violates(x) for x in sentences(text)):
                moved = move_text(text)
                if moved != text:
                    new[col] = (text, moved)
                    continue
            newclean.add(th)
        if not new:
            continue
        if dry:
            changed += 1
            continue
        import vet as _VET
        if _VET.handled(key, {c: v[1] for c, v in new.items()}, 'cite_tail', sdb):      # staged for a rescore (the owner, 2026-11-16)
            continue
        with sdb:
            sdb.execute('UPDATE scraped_employer_cache SET ' + ', '.join(f'{c} = ?' for c in new) + ', updated_at_ms = ? WHERE employer_key = ?',
                        [*[v[1] for v in new.values()], int(time.time() * 1000), key])
        with db:
            for col, (old, moved) in new.items():
                db.execute('INSERT INTO cite_tail_log (key, field, old, new, at) VALUES (?,?,?,?,?)', (key, F[col][0], old, moved, time.time()))
                db.execute(f'UPDATE answers SET {F[col][1]} = ? WHERE key = ?', (moved, key))
        changed += 1
        if limit and changed >= limit:
            return changed
    try:
        tmp = MEMO.with_suffix('.tmp')
        tmp.write_text(json.dumps({'code': code, 'h': sorted(newclean)}))
        tmp.replace(MEMO)
    except OSError:
        pass
    return changed


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['test']:
        print(violates(a[1]), '|', move(a[1]))
    elif a[:1] == ['audit']:
        n, e, t, ex = audit()
        print(f'{n} of {t} cited sentences break the rule, in {e} employers')
        for x in ex:
            print(' ', x)
    elif a[:1] == ['run']:
        lim = int(a[a.index('--limit') + 1]) if '--limit' in a else None
        print(f'moved the citations in {run(lim, dry="--dry" in a)} employers')
    else:
        print(__doc__)
