"""Haiku verify-and-fix pools for three error kinds the owner picked after the double Haiku sweep (2026-11-26):
  personal  (16) "We don't want any personal details ... replaced with vague generalizations like 'a person', 'a family'": a sentence that describes an individual (family tie, age, bereavement, their own story, an address) is rewritten
            with the details generalized;
  entity    (13) "wrong entity could be pretty bad. Make sure to catch those": a sentence that is about a namesake, a parent group or another legal entity, not this employer, is judged and (when confirmed) dropped by the step 5 pull;
  stale      (9) "Stale information should use past tense": a sentence tied to an old year (two or more years back) but written in the present or future tense is rewritten in the past tense, changing nothing else.
Candidates come from the sweep's own flags (errsweep_found, either reader) plus precise patterns (flagrules.py); a Haiku reads each candidate with the employer's name and the cited sources and answers yes / no and (personal, stale) the
rewrite. Rewrites are checked here: same citations, same figures, and every word of the new sentence is a word of the old one, a generic word, or a past-tense form of an old word. A verdict belongs to the exact sentence it judged.

    bash python/lean/dbc.sh py lean/fixsweep.py plan KIND                     # employers with an unjudged candidate -> work/fixsweep_todo_KIND.json
    bash python/lean/dbc.sh py lean/fixsweep.py claim WORKER KIND [--n 10]
    bash python/lean/dbc.sh py lean/fixsweep.py file SHEET OUT_FILE           # lines {"key", "answers": [{"id", "verdict": "yes"|"no", "rewrite": "...", "note": "..."}]}
    bash python/lean/dbc.sh py lean/fixsweep.py release SHEET
    bash python/lean/dbc.sh py lean/fixsweep.py report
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
import flagrules as FR  # noqa: E402

TTL = 40 * 60
KINDS = ('personal', 'entity', 'stale')
FAMILY = {
    'personal': re.compile(r'personal|person_name|private|sensitive_personal'),
    'entity': re.compile(r'wrong_entity|entity|namesake|parent_company|subsidiar|misidentif'),
    'stale': re.compile(r'stale|outdated|obsolete'),
}
DDL = (
    'CREATE TABLE IF NOT EXISTS fixsweep_found (key TEXT, kind TEXT, field TEXT, sentence TEXT, verdict TEXT, rewrite TEXT, note TEXT, worker TEXT, at REAL, PRIMARY KEY (key, kind, sentence))',
    'CREATE TABLE IF NOT EXISTS fixsweep_claims (key TEXT, kind TEXT, worker TEXT, sheet TEXT, at REAL, PRIMARY KEY (key, kind))',
    'CREATE TABLE IF NOT EXISTS fixsweep_sheets (id TEXT PRIMARY KEY, worker TEXT, kind TEXT, keys TEXT, made_at REAL)',
)
GENERIC = frozenset('a an the of and or to in on at by for with from as its it their this that these those some one another other several person people individual individuals someone somebody family families relative relatives member members child children adult adults student students patient patients resident residents worker workers employee employees man woman girl boy parent parents victim victims client clients former current local young older elderly who whose which was were is are has have had been be being not no also after before during over under about according reports report news said says states stated claimed claims alleged alleges alleging filed lawsuit settled settlement paid pay died death injured suffered case matter incident'.split())
IRREG = {'is': 'was', 'are': 'were', 'has': 'had', 'have': 'had', 'does': 'did', 'do': 'did', 'can': 'could', 'will': 'would', 'runs': 'ran', 'run': 'ran', 'makes': 'made', 'make': 'made', 'gives': 'gave', 'give': 'gave', 'holds': 'held', 'hold': 'held', 'sells': 'sold', 'sell': 'sold', 'builds': 'built', 'build': 'built', 'pays': 'paid', 'pay': 'paid', 'says': 'said', 'say': 'said', 'shows': 'showed', 'show': 'showed', 'leads': 'led', 'lead': 'led', 'teaches': 'taught', 'teach': 'taught', 'begins': 'began', 'begin': 'began', 'becomes': 'became', 'become': 'became', 'finds': 'found', 'find': 'found', 'gets': 'got', 'get': 'got', 'takes': 'took', 'take': 'took', 'sees': 'saw', 'see': 'saw', 'brings': 'brought', 'bring': 'brought', 'keeps': 'kept', 'keep': 'kept', 'spends': 'spent', 'spend': 'spent', 'meets': 'met', 'meet': 'met', 'writes': 'wrote', 'write': 'wrote', 'grows': 'grew', 'grow': 'grew', 'serves': 'served', 'plans': 'planned', 'aims': 'aimed', 'intends': 'intended', 'employs': 'employed', 'operates': 'operated', 'provides': 'provided', 'offers': 'offered', 'lists': 'listed', 'reports': 'reported', 'states': 'stated', 'describes': 'described', 'includes': 'included', 'supports': 'supported'}
_W = re.compile(r"[A-Za-z0-9$%'’.,-]+")


def conn():
    db = L.connect()
    for q in DDL:
        db.execute(q)
    return db


def _sdb():
    return sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)


def _norm(s):
    return re.sub(r'\s+', ' ', FR.CITE.sub(' ', s or '')).strip().lower()


def _cites(s):
    return sorted(re.findall(r'\[[\d,;\s–-]+\]', s or ''))


def _nums(s):
    return sorted(re.findall(r'\d+(?:[.,]\d+)*', FR.CITE.sub(' ', s or '')))


def _words(s):
    return [w.strip(".,'’").lower() for w in _W.findall(FR.CITE.sub(' ', s or '')) if w.strip(".,'’")]


def _past_forms(words):
    out = set()
    for w in words:
        out.add(w)
        if w in IRREG:
            out.add(IRREG[w])
        if w.endswith('s') and len(w) > 3:
            b = w[:-1]
            out.update({b + 'ed', b + 'd', b[:-1] + 'ied' if b.endswith('y') else b + 'ed', b + 'ped' if False else b + 'ed'})
            if w.endswith('es'):
                out.update({w[:-2] + 'ed', w[:-2] + 'd'})
        out.update({w + 'ed', w + 'd'})
    return out


def check_rewrite(kind, old, new):
    """[reasons] a rewrite is refused. The new sentence keeps the citations and the figures and adds no word that is not a word of the old sentence, a generic word or the past-tense form of an old word."""
    why = []
    new = (new or '').strip()
    if not new or new == (old or '').strip():
        return ['the rewrite is empty or unchanged']
    if _cites(new) != _cites(old):
        why.append('the citation markers must stay exactly as they are')
    if kind == 'stale' and _nums(new) != _nums(old):
        why.append('the figures must stay exactly as they are (only the tense changes)')
    if kind == 'personal' and not set(_nums(new)) <= set(_nums(old)):
        why.append('no new figure may appear')
    ow = set(_words(old))
    ok = ow | GENERIC | _past_forms(ow)
    extra = [w for w in _words(new) if w not in ok and not w.isdigit()]
    if extra:
        why.append('new words not found in the original sentence: ' + ', '.join(sorted(set(extra))[:6]) + ' (only generic words and past-tense forms are allowed)')
    if len(_words(new)) > len(_words(old)) + 6:
        why.append('the rewrite is longer than the original')
    if kind == 'stale' and not FR.stale_present(old):
        pass
    return why


def _sweep_quotes(db, key, kind):
    rx = FAMILY[kind]
    return [_norm(q) for k, q in db.execute('SELECT kind, quote FROM errsweep_found WHERE key = ?', (key,)) if rx.search(k)]


def candidates(key, texts, kind, quotes):
    """[(id, field, sentence)] for one employer: sentences a sweep reader flagged for this kind (their quote sits in the sentence) or a precise pattern matches."""
    out = []
    n = 0
    for f in ('org', 'impact', 'qol'):
        for s in L.split_sentences(texts.get(f, '') or ''):
            if s.startswith('Not enough evidence'):
                continue
            ns = _norm(s)
            flagged = any(len(q) >= 12 and q[:60] in ns for q in quotes)
            hit = False
            if kind == 'personal':
                hits = [h for h in FR.personal_hits(s) if h != 'age_of_person' or re.search(r'\b\d{1,2}-year-old\b', s, re.I)]
                hit = bool(hits)
            elif kind == 'stale':
                flagged = flagged and FR.stale_present(s)
                hit = False
            if flagged or hit:
                n += 1
                out.append((f'{f[0]}{n}', f, s))
    return out


def verdicts(db=None):
    own = db is None
    if own:
        db = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
    try:
        return {(k, kd, s): (v, rw) for k, kd, s, v, rw in db.execute('SELECT key, kind, sentence, verdict, rewrite FROM fixsweep_found')}
    except Exception:
        return {}
    finally:
        if own:
            db.close()


def plan(kind):
    sdb = _sdb()
    db = conn()
    vis = set(L.visible_grades())
    have = verdicts(db)
    todo = []
    for key, o, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if key not in vis:
            continue
        quotes = _sweep_quotes(db, key, kind)
        texts = {'org': o or '', 'impact': i or '', 'qol': q or ''}
        if any((key, kind, s) not in have for _id, _f, s in candidates(key, texts, kind, quotes)):
            todo.append(key)
    sdb.close()
    L.WORK.mkdir(parents=True, exist_ok=True)
    (L.WORK / f'fixsweep_todo_{kind}.json').write_text(json.dumps(todo))
    return len(vis), len(todo)


def claim(worker, kind, n=10, _replanned=False):
    import factcheck as F
    tf = L.WORK / f'fixsweep_todo_{kind}.json'
    if not tf.exists():
        plan(kind)
    todo = json.loads(tf.read_text()) if tf.exists() else []
    db = conn()
    db.isolation_level = None
    now = time.time()
    # speed only (step 1, 2026-12-03): scan with no transaction, BEGIN IMMEDIATE only to re-check who is busy and insert
    have = verdicts(db)
    sdb = _sdb()
    picks = []
    for _attempt in range(4):
        busy = {k for (k,) in db.execute('SELECT key FROM fixsweep_claims WHERE kind = ? AND at > ?', (kind, time.time() - TTL))}
        picks = []
        for key in todo:
            if key in busy:
                continue
            t = F.summaries(sdb, key)
            if not t:
                continue
            cands = [c for c in candidates(key, t, kind, _sweep_quotes(db, key, kind)) if (key, kind, c[2]) not in have]
            if not cands:
                continue
            picks.append((key, t, cands))
            if len(picks) >= n:
                break
        if not picks:
            break
        db.execute('BEGIN IMMEDIATE')
        busy = {k for (k,) in db.execute('SELECT key FROM fixsweep_claims WHERE kind = ? AND at > ?', (kind, time.time() - TTL))}
        picks = [p for p in picks if p[0] not in busy]
        if picks:
            break
        db.execute('COMMIT')
    if not picks:
        sdb.close()
        if not _replanned:      # a snapshot that yields no sheet is never trusted: rebuild it once before NO MORE WORK (2026-12-03)
            plan(kind)
            return claim(worker, kind, n, True)
        return None
    sid = f'fx{kind[0]}-' + time.strftime('%Y%m%d-%H%M%S') + '-' + str(abs(hash((worker, now))))[:6]
    for key, _t, _c in picks:
        db.execute('INSERT OR REPLACE INTO fixsweep_claims (key, kind, worker, sheet, at) VALUES (?,?,?,?,?)', (key, kind, worker, sid, now))
    db.execute('INSERT OR REPLACE INTO fixsweep_sheets (id, worker, kind, keys, made_at) VALUES (?,?,?,?,?)', (sid, worker, kind, json.dumps([k for k, _t, _c in picks]), now))
    db.execute('COMMIT')
    blocks = []
    for key, t, cands in picks:
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
        src, _ = F.sources_of(sdb, key)
        byn = {int(a.get('n') or 0): a for a in src}
        org1 = (L.split_sentences(t['org'] or '') or [''])[0]
        lines = [f'## {key}', f'NAME: {name}', f'  org summary begins: {org1[:260]}', 'CANDIDATE SENTENCES (answer for EVERY id):']
        for cid, f, s in cands:
            lines.append(f'  [{cid}] ({f}) {s}')
            for k in sorted({int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)})[:4]:
                a = byn.get(k)
                if a:
                    lines.append(f'      source [{k}]: {a.get("domain", "")} | {str(a.get("title", ""))[:100]}')
        blocks.append('\n'.join(lines) + '\n')
    sdb.close()
    path = L.WORK / f'{sid}.md'
    path.write_text('\n'.join(blocks))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(picks), 'kind': kind}


def file_sheet(sheet, out_file, worker=''):
    import factcheck as F
    db = conn()
    r = db.execute('SELECT keys, worker, kind FROM fixsweep_sheets WHERE id = ?', (sheet,)).fetchone()
    if not r:
        raise SystemExit(f'no such sheet {sheet}')
    keys, worker, kind = set(json.loads(r[0])), worker or r[1], r[2]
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
        t = F.summaries(sdb, key) or {}
        have = verdicts(db)
        cands = {cid: (f, s) for cid, f, s in candidates(key, t, kind, _sweep_quotes(db, key, kind)) if (key, kind, s) not in have}
        ans = {str(a.get('id')): a for a in (v.get('answers') or []) if isinstance(a, dict)}
        miss = [i for i in cands if i not in ans]
        if miss:
            bad.append((key, [f'no answer for {", ".join(miss[:8])}']))
            continue
        probs, rows = [], []
        for cid, a in ans.items():
            if cid not in cands:
                probs.append(f'unknown id {cid}')
                continue
            if a.get('verdict') not in ('yes', 'no'):
                probs.append(f'{cid}: verdict must be yes or no')
                continue
            f, s = cands[cid]
            rw = str(a.get('rewrite') or '').strip()
            if a['verdict'] == 'yes' and kind in ('personal', 'stale'):
                why = check_rewrite(kind, s, rw)
                if why:
                    probs.append(f'{cid}: {"; ".join(why)}')
                    continue
            rows.append((key, kind, f, s, a['verdict'], rw if a['verdict'] == 'yes' and kind != 'entity' else '', str(a.get('note', ''))[:300], worker, time.time()))
        if probs:
            bad.append((key, probs[:5]))
            continue
        db.executemany('INSERT OR REPLACE INTO fixsweep_found (key, kind, field, sentence, verdict, rewrite, note, worker, at) VALUES (?,?,?,?,?,?,?,?,?)', rows)
        db.execute('DELETE FROM fixsweep_claims WHERE key = ? AND kind = ?', (key, kind))
        seen.add(key)
        stored += 1
    db.commit()
    sdb.close()
    return {'stored': stored, 'bad': bad, 'missing': sorted(keys - seen)}


def release(sheet):
    db = conn()
    db.execute('DELETE FROM fixsweep_claims WHERE sheet = ?', (sheet,))
    db.commit()


def report():
    db = conn()
    out = {}
    for kind, v, n in db.execute('SELECT kind, verdict, COUNT(*) FROM fixsweep_found GROUP BY kind, verdict'):
        out.setdefault(kind, {})[v] = n
    return out


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['plan']:
        print('visible employers %d, employers with a candidate still to judge (%s): %d' % ((plan(a[1])[0], a[1], plan(a[1])[1]) if False else (lambda r: (r[0], a[1], r[1]))(plan(a[1]))))
    elif a[:1] == ['claim']:
        r = claim(a[1], a[2], int(a[a.index('--n') + 1]) if '--n' in a else 10)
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
