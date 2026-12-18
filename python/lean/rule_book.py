"""The rule book (the owner's goal, 2026-11-10, raised 2026-11-11 to 1000: new rules, each catching 25+ summary issues, for incorrect lawsuits, figures, bad logic and mentions of search results).

Every rule is a regular expression tested on a whole sentence (case-insensitive, citation markers [n] left in). `add` refuses a rule that does not catch at least MIN_HITS
sentences in the visible employers' summaries today (a rule that catches fewer is not worth the maintenance), and records how many it caught. A sentence that breaks any rule
fails `npm run green` ("no sentence breaks a rule of the rule book") and is fixed by the cleanup pass (kind "rulebook": rewrite to what the named source states, or delete).

  kind: lawsuit (a lawsuit sentence that cannot be right or cannot be checked), figure (a number, percentage, amount, date or count that cannot be right or has no source),
        logic (a sentence whose reasoning is bad: inference stated as fact, causal claims, comparisons without a basis, circular or empty), search (mentions the search, results,
        sheet, sources "found", or absence of evidence).

    python3 python/lean/rule_book.py dump                        # refresh the sentence snapshot (rulebook_sentences.jsonl in the scratchpad dir python/lean/work/)
    python3 python/lean/rule_book.py try  'REGEX' [--show N] [--seed S]  # how many sentences it catches (from the snapshot) and examples; nothing is written
    python3 python/lean/rule_book.py add ID KIND 'REGEX' 'note'   # try, and when it catches >= 25 sentences, write it to rule_book.json
    python3 python/lean/rule_book.py status                        # rules by kind, total, goal progress
    python3 python/lean/rule_book.py audit [--json]               # live hits of each rule on the current summaries
    python3 python/lean/rule_book.py test 'a sentence'
"""
import os
import fcntl
import json
import random
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
BOOK = HERE / 'rule_book.json'
SNAP = HERE / 'work' / 'rulebook_sentences.jsonl'
MIN_HITS = 25
MAX_HITS = 400
KINDS = ('lawsuit', 'figure', 'logic', 'search')
GOAL = 1000


def load():
    return json.loads(BOOK.read_text()) if BOOK.exists() else {'about': __doc__.strip().split('\n')[0], 'rules': []}


# speed only (2026-12-04): run as a script in a child of the daemon's fork server, the module `rule_book` is already imported with every pattern compiled; reuse those (same pattern text, same flag) instead of
# compiling 5,000 of them again (1.4 s of every audit; re's own cache holds only 512)
_WARM = {r.pattern: r for _i, _k, r in getattr(sys.modules.get('rule_book'), 'RULES', [])} if __name__ == '__main__' else {}
RULES = [(r['id'], r['kind'], _WARM.get(r['pattern']) or re.compile(r['pattern'], re.I)) for r in load()['rules'] if not r.get('pending')]      # a rule marked pending is waiting for the owner's hand audit (2026-11-28) and is NOT applied anywhere (not to employers, not to submissions) until `approve`


import hashlib
_PH = ['']      # _PH[n] = hash of the first n rules (id + pattern): a cached row is valid for exactly that prefix of the book
_h = hashlib.sha1()
for _r in [x for x in load()['rules'] if not x.get('pending')]:
    _h.update(f"{_r['id']}\t{_r['pattern']}\n".encode())
    _PH.append(_h.hexdigest()[:12])
import threading as _th
_BOOK_STAMP = [BOOK.stat().st_mtime if BOOK.exists() else 0.0]
_REFRESH_LOCK = _th.Lock()


def _refresh():
    """The rules are SHARED between the go green checks and the sentence submission gate (vet.admit -> cleanup.fix_problems -> hits): a rule added to rule_book.json while the daemon runs (the rule-writing pools, 'add') applies to the very next submission, with no restart (the owner, 2026-11-28: a failure that was caught becomes a rule, and the same failing sentence can never be submitted again). RULES and _PH are updated IN PLACE, so every module holding a reference sees the new rules."""
    try:
        m = BOOK.stat().st_mtime
    except OSError:
        return
    if m == _BOOK_STAMP[0]:
        return
    with _REFRESH_LOCK:
        if m == _BOOK_STAMP[0]:
            return
        book = [x for x in load()['rules'] if not x.get('pending')]
        new_rules = [(r['id'], r['kind'], re.compile(r['pattern'], re.I)) for r in book]
        h = hashlib.sha1()
        new_ph = ['']
        for r in book:
            h.update(f"{r['id']}\t{r['pattern']}\n".encode())
            new_ph.append(h.hexdigest()[:12])
        _PH[:] = new_ph
        RULES[:] = new_rules
        _BOOK_STAMP[0] = m


import threading as _th
_LOCK = _th.Lock()      # serialises the statements of every connection below (kept: a cheap guard for the shared writes)
_TLS = _th.local()      # one connection PER THREAD (the pool-speed check, 2026-11-16: the daemon's scan refresher and its claim threads shared one connection and sqlite3 raised "API misuse" in the refresher). A thread's connection is closed when the thread ends.


def _cache():
    """Per-sentence hit cache (python/lean/work/rule_hits.sqlite, table hits2): sha1(sentence) -> (n rules evaluated, hash of those n rules, ids hit). The book is append-only, so a row
    from an earlier book is still valid for its first n rules: only the rules added since are tested (a removed or edited rule changes the prefix hash and the row is recomputed)."""
    c = getattr(_TLS, 'conn', None)
    if c is None:
        import sqlite3 as _sq
        c = _sq.connect(str(HERE / 'work' / 'rule_hits.sqlite'), timeout=120, isolation_level=None)
        with _LOCK:
            c.execute('PRAGMA journal_mode=WAL')
            c.execute('CREATE TABLE IF NOT EXISTS hits2 (h TEXT PRIMARY KEY, n INTEGER, ph TEXT, ids TEXT)')
            c.execute('CREATE TABLE IF NOT EXISTS sumhits (h TEXT PRIMARY KEY, n INTEGER, ph TEXT, flagged TEXT)')
        _TLS.conn = c
    return c


CONFIRMED_FILE = HERE / 'flag_confirmed.json'
CONFIRMED_ID = 'flag_confirmed_by_reviewers'
_CONFIRMED = {'m': -1.0, 'set': frozenset()}


def _confirmed_norm(t):
    return re.sub(r'\s+', ' ', re.sub(r'\s*\[[\d,;\s–-]+\]', '', t or '')).strip().lower()[:160]


def _confirmed():
    """The sentences an automated reviewer (the negative-sentence sweep, a lawsuit Haiku reviewer) marked as a problem and a second Haiku reader confirmed as still wrong (the owner, 2026-11-28/29: an error a reviewer catches is
    turned into a rule): they break the rule CONFIRMED_ID in every hits() call, so the cleanup writers rewrite them and the submission gate refuses them back (the file is shared by the go green check and vet.admit)."""
    try:
        m = CONFIRMED_FILE.stat().st_mtime
    except OSError:
        return _CONFIRMED['set']
    if m != _CONFIRMED['m']:
        try:
            _CONFIRMED['set'] = frozenset(json.loads(CONFIRMED_FILE.read_text()))
            _CONFIRMED['m'] = m
        except Exception:
            pass
    return _CONFIRMED['set']


def hits(sentence):
    """The ids of the rules this sentence breaks (empty: fine)."""
    ids = _hits_rules(sentence)
    if len(sentence or '') >= 25 and _confirmed_norm(sentence) in _confirmed():
        ids = list(ids) + [CONFIRMED_ID]
    return ids


def _hits_rules(sentence):
    _refresh()      # a rule added since the last call is in force at once (shared with the go green checks)
    sentence = sentence or ''
    h = hashlib.sha1(sentence.encode('utf-8', 'replace')).hexdigest()[:20]
    c = _cache()
    with _LOCK:
        row = c.execute('SELECT n, ph, ids FROM hits2 WHERE h = ?', (h,)).fetchone()
    ids, start = [], 0
    if row and row[0] is not None and row[0] <= len(RULES) and row[1] == _PH[row[0]]:      # a NULL count (a row left by an older write) is a miss, not a crash: the crash killed the cleanup scan thread (the pool-speed check, 2026-11-16)
        ids, start = (json.loads(row[2]) if row[2] else []), row[0]
        if start == len(RULES):
            return ids
    ids = ids + [i for i, _k, rx in RULES[start:] if rx.search(sentence)]
    try:
        with _LOCK:
            c.execute('INSERT OR REPLACE INTO hits2 (h, n, ph, ids) VALUES (?, ?, ?, ?)', (h, len(RULES), _PH[len(RULES)], json.dumps(ids) if ids else ''))
    except Exception:
        pass
    return ids


def sentences(only_visible=True):
    import lean_db as L
    G = L.visible_grades() if only_visible else None
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    for key, a, i, q in s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if G is not None and key not in G:
            continue
        for field, t in (('org', a), ('impact', i), ('qol', q)):
            for x in L.split_sentences(t or ''):
                yield key, field, x


def dump():
    SNAP.parent.mkdir(exist_ok=True)
    n = 0
    with SNAP.open('w') as f:
        for key, field, x in sentences():
            f.write(json.dumps([key, field, x]) + '\n')
            n += 1
    print(f'{n} sentences')


_SNAP = []


def snapshot():
    if not _SNAP:
        if not SNAP.exists():
            dump()
        _SNAP.extend(json.loads(l) for l in SNAP.open())
    return _SNAP


def try_rule(pattern, show=5, seed=None):
    rx = re.compile(pattern, re.I)
    found = [(k, f, x) for k, f, x in snapshot() if rx.search(x)]
    emp = {k for k, _f, _x in found}
    if seed is not None:
        random.Random(seed).shuffle(found)
    return len(found), len(emp), found[:show]


def cmd_try(a):
    show = int(a[a.index('--show') + 1]) if '--show' in a else 5
    seed = int(a[a.index('--seed') + 1]) if '--seed' in a else None
    n, e, ex = try_rule(a[1], show, seed)
    print(f'{n} sentences in {e} employers')
    for k, f, x in ex:
        print(f'  {k} [{f}] {x[:220]}')


def cmd_add(a):
    rid, kind, pattern, note = a[1], a[2], a[3], a[4]
    if kind not in KINDS:
        sys.exit(f'kind must be one of {KINDS}')
    if re.search(r'\(\?P|\(\?[a-z]+[:)]|\\Z|\\A', pattern):
        sys.exit('REFUSED: Python-only regex syntax (green runs the rule in JavaScript too)')
    if len(note) < 40:
        sys.exit('REFUSED: the note must say what is wrong with the sentences the rule catches (40+ characters)')
    snap = snapshot()
    mine = _hitset(pattern)                    # one scan of the snapshot: the count, the employers and the overlap check all use it
    n = len(mine)
    e = len({snap[i][0] for i in mine})
    if n < MIN_HITS:
        sys.exit(f'REFUSED: catches {n} sentences (needs {MIN_HITS}+)')
    if n > MAX_HITS:
        sys.exit(f'REFUSED: catches {n} sentences (over {MAX_HITS}: too broad to be a defect; narrow it)')
    if e < 15:
        sys.exit(f'REFUSED: all in only {e} employers (needs 15+ employers: a rule about one employer is not a rule)')
    for r in load()['rules']:         # a rule that catches (nearly) the same sentences as an existing one adds nothing (outside the lock)
        if r['kind'] == kind and len(mine & _hitset(r['pattern'], r['id'])) / max(1, n) > 0.8:
            sys.exit(f'REFUSED: 80%+ of what it catches is already caught by rule {r["id"]}')
    try:      # the golden gate (the owner, 2026-12-03): a rule that fails a golden summary is refused and flagged for a double check
        import golden as G
        g = G.gate_pattern(rid, pattern)
        if g['failing'] or g.get('broad'):
            sys.exit('REFUSED: ' + G.refusal(g, rid))
    except ImportError:
        pass
    with open(HERE / 'work' / 'rule_book.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        book = load()
        if any(r['id'] == rid or r['pattern'] == pattern for r in book['rules']):
            sys.exit('that id or pattern is already in the book')
        book['rules'].append({'id': rid, 'kind': kind, 'pattern': pattern, 'note': note, 'hitsAtAdd': n, 'employersAtAdd': e, 'pending': True})      # a new rule is applied only after the owner's hand audit (`rule_book.py approve ID`)
        BOOK.write_text(json.dumps(book, indent=1, ensure_ascii=False))
    try:      # keep the new rule's hit set for the next overlap checks (so nobody rescans it)
        _ovdb().execute('INSERT OR REPLACE INTO ruleset (id, pattern, stamp, idx) VALUES (?,?,?,?)', (rid, pattern, SNAP.stat().st_mtime, ','.join(map(str, sorted(mine)))))
    except Exception:
        pass
    print(f'added {rid} ({kind}): {n} sentences in {e} employers; {len(book["rules"])} rules')


_OV = []


def _ovdb():
    """Hit sets of the book's rules for the overlap check: one row per (rule id, pattern) in python/lean/work/rule_hits.sqlite table ruleset (indexes into the snapshot)."""
    if not _OV:
        import sqlite3 as _sq
        c = _sq.connect(str(HERE / 'work' / 'rule_hits.sqlite'), timeout=120, isolation_level=None)
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('CREATE TABLE IF NOT EXISTS ruleset (id TEXT, pattern TEXT, stamp REAL, idx TEXT, PRIMARY KEY (id, pattern, stamp))')
        _OV.append(c)
    return _OV[0]


def _hitset(pattern, rid=None):
    """The snapshot indexes a pattern matches; an existing rule's set is stored per rule (keyed by id + pattern + snapshot time)."""
    stamp = SNAP.stat().st_mtime
    c = _ovdb()
    if rid:
        row = c.execute('SELECT idx FROM ruleset WHERE id = ? AND pattern = ? AND stamp = ?', (rid, pattern, stamp)).fetchone()
        if row:
            return set(map(int, row[0].split(','))) if row[0] else set()
    rx = re.compile(pattern, re.I)
    found = {i for i, (_k, _f, x) in enumerate(snapshot()) if rx.search(x)}
    if rid:
        try:
            c.execute('INSERT OR REPLACE INTO ruleset (id, pattern, stamp, idx) VALUES (?,?,?,?)', (rid, pattern, stamp, ','.join(map(str, sorted(found)))))
        except Exception:
            pass
    return found


def _overlap(p1, p2, rid2=None):
    a = _hitset(p1)
    b = _hitset(p2, rid2)
    return len(a & b) / max(1, len(a))


def cmd_status():
    book = load()
    per = {}
    for r in book['rules']:
        per[r['kind']] = per.get(r['kind'], 0) + 1
    ok = [r for r in book['rules'] if r['hitsAtAdd'] >= MIN_HITS]
    print(json.dumps({'rules': len(book['rules']), 'byKind': per, 'withAtLeast25': len(ok), 'goal': GOAL, 'toGo': max(0, GOAL - len(ok))}))


STOP = set("a an the of and or to in for on at by with from as is are was were be been being it its this that these those their there they he she we you your our his her i not no but if so than then which who whom whose what when where while also into over under about after before between across per via has have had do does did can could will would may might must should up out off".split())
CAND = HERE / 'work' / 'ngram_candidates.txt'


def cmd_ngrams(a):
    """Frequent phrases (3-5 words, content words at both ends) in a random sample of the sentences that NO rule flags yet, most frequent first (python/lean/work/ngram_candidates.txt):
    the raw material for new rules. `candidates --offset N --n 40` prints a slice."""
    size = int(a[a.index('--sample') + 1]) if '--sample' in a else 90000
    rnd = random.Random(int(a[a.index('--seed') + 1]) if '--seed' in a else 7)
    snap = snapshot()
    idx = rnd.sample(range(len(snap)), min(size, len(snap)))
    count, example = {}, {}
    mark = re.compile(r'\s*\[[\d,;\u2013\s-]+\]')
    for i in idx:
        x = snap[i][2]
        if hits(x):
            continue
        toks = re.findall(r"[a-z][a-z'-]*", mark.sub('', x).lower())
        seen = set()
        for n in (3, 4, 5):
            for j in range(len(toks) - n + 1):
                g = toks[j:j + n]
                if g[0] in STOP or g[-1] in STOP or all(t in STOP for t in g):
                    continue
                seen.add(' '.join(g))
        for g in seen:
            count[g] = count.get(g, 0) + 1
            if g not in example:
                example[g] = x[:140]
    keep = {g: c for g, c in count.items() if c >= 8}
    out = []
    kept_long = []
    for g, c in sorted(keep.items(), key=lambda kv: (-len(kv[0].split()), -kv[1])):
        if any(g in L and lc >= 0.8 * c for L, lc in kept_long):
            continue
        kept_long.append((g, c))
    for g, c in sorted(kept_long, key=lambda kv: -kv[1])[:2500]:
        out.append(f'{c}\t{g}\t{example[g]}')
    CAND.write_text('\n'.join(out))
    print(f'{len(out)} candidate phrases from {len(idx)} sampled sentences -> {CAND}')


def cmd_candidates(a):
    off = int(a[a.index('--offset') + 1]) if '--offset' in a else 0
    n = int(a[a.index('--n') + 1]) if '--n' in a else 40
    if not CAND.exists():
        sys.exit('no candidates yet: python3 python/lean/rule_book.py ngrams')
    lines = CAND.read_text().split('\n')
    print(f'candidates {off}-{off + n} of {len(lines)} (count in the sample | phrase | an example sentence; a phrase that is not a defect is simply skipped)')
    for l in lines[off:off + n]:
        print(l)


# -- the quality audit (the owner, 2026-11-11: "once you hit 1000 rules, trim down the ruleset to only keep the rules that actually catch real issues; audit them for quality") ----------
AUDIT_DB = HERE / 'work' / 'rule_audit.sqlite'
RETIRED = HERE / 'rule_book_retired.json'
PER = 12          # sentences each independent reader judges per rule
MIN_PRECISION = 0.8


def _adb():
    import sqlite3 as _sq
    c = _sq.connect(str(AUDIT_DB), timeout=120, isolation_level=None)
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('CREATE TABLE IF NOT EXISTS audits (id TEXT, pattern TEXT, n INTEGER, defects INTEGER, hits INTEGER, worker TEXT, at REAL, detail TEXT, PRIMARY KEY (id, pattern))')
    c.execute('CREATE TABLE IF NOT EXISTS claims (id TEXT, pattern TEXT, worker TEXT, at REAL, PRIMARY KEY (id, pattern))')
    return c


def cmd_audit_claim(a):
    """A sheet of up to --n unaudited rules, each with PER random sentences it catches now (python/lean/work/ruleaudit-*.md); prints JSON or NO MORE WORK."""
    import time
    worker = a[1]
    n = int(a[a.index('--n') + 1]) if '--n' in a else 4
    c = _adb()
    now = time.time()
    done = {(i, p) for i, p in c.execute('SELECT id, pattern FROM audits')}
    busy = {(i, p) for i, p, at in c.execute('SELECT id, pattern, at FROM claims') if now - at < 40 * 60}
    todo = [r for r in load()['rules'] if (r['id'], r['pattern']) not in done and (r['id'], r['pattern']) not in busy][:n]
    if not todo:
        print('NO MORE WORK')
        return
    snap = snapshot()
    sid = f'{int(now)}-{worker}'
    lines, meta = [], []
    for r in todo:
        rx = re.compile(r['pattern'], re.I)
        found = [(k, f, x) for k, f, x in snap if rx.search(x)]
        rnd = random.Random(r['id'])
        rnd.shuffle(found)
        pick = found[:PER]
        meta.append({'id': r['id'], 'pattern': r['pattern'], 'hits': len(found), 'n': len(pick)})
        lines.append(f"## RULE {r['id']} ({r['kind']})\nWHAT THE RULE SAYS IS WRONG WITH THE SENTENCES IT CATCHES: {r['note']}\n")
        for j, (k, f, x) in enumerate(pick, 1):
            lines.append(f'  {j}. [{k} / {f}] {x}')
        lines.append('')
        c.execute('INSERT OR REPLACE INTO claims (id, pattern, worker, at) VALUES (?,?,?,?)', (r['id'], r['pattern'], worker, now))
    sheet = HERE / 'work' / f'ruleaudit-{sid}.md'
    sheet.write_text('\n'.join(lines))
    (HERE / 'work' / f'ruleaudit-{sid}.meta.json').write_text(json.dumps(meta))
    print(json.dumps({'sheet': sid, 'sheet_file': str(sheet), 'out_file': str(HERE / 'work' / f'ruleaudit-{sid}.jsonl'), 'count': len(todo)}))


def cmd_audit_file(a):
    """audit-file SHEET OUT: lines {"id": ..., "defect": [true, false, ...], "note": "..."}; one verdict per sentence of that rule on the sheet."""
    import time
    sid, out = a[1], a[2]
    meta = {m['id']: m for m in json.loads((HERE / 'work' / f'ruleaudit-{sid}.meta.json').read_text())}
    c = _adb()
    ok = bad = 0
    seen = set()
    for line in Path(out).read_text().split('\n'):
        if not line.strip():
            continue
        try:
            o = json.loads(line)
            m = meta[o['id']]
            d = o['defect']
            assert isinstance(d, list) and len(d) == m['n'] and all(isinstance(x, bool) for x in d), f"needs {m['n']} true/false verdicts"
            assert len(str(o.get('note', ''))) >= 30, 'note of 30+ characters: what the sentences show'
        except Exception as e:
            bad += 1
            print(f'REJECTED {line[:80]}: {e}')
            continue
        c.execute('INSERT OR REPLACE INTO audits (id, pattern, n, defects, hits, worker, at, detail) VALUES (?,?,?,?,?,?,?,?)',
                  (o['id'], m['pattern'], m['n'], sum(d), m['hits'], a[3] if len(a) > 3 else '', time.time(), json.dumps({'defect': d, 'note': o.get('note')})))
        c.execute('DELETE FROM claims WHERE id = ?', (o['id'],))
        seen.add(o['id'])
        ok += 1
    missing = [i for i in meta if i not in seen]
    print(f'filed {ok}, rejected {bad}, missing {len(missing)}' + (f': {missing}' if missing else ''))


def cmd_audit_status():
    c = _adb()
    book = load()['rules']
    audited = {(i, p): (n, d, h) for i, p, n, d, h in c.execute('SELECT id, pattern, n, defects, hits FROM audits')}
    rows = [audited.get((r['id'], r['pattern'])) for r in book]
    done = [x for x in rows if x]
    low = [x for x in done if x[0] and x[1] / x[0] < MIN_PRECISION]
    print(json.dumps({'rules': len(book), 'audited': len(done), 'unaudited': len(book) - len(done), 'belowPrecision': len(low),
                      'meanPrecision': round(sum(x[1] / x[0] for x in done if x[0]) / max(1, len(done)), 3)}))


def cmd_trim(a):
    """List (or with --apply retire) the audited rules that do not catch real issues: precision (defects / sentences read) under MIN_PRECISION, or fewer than 25 estimated real
    issues (precision x hits). Retired rules move to rule_book_retired.json with their audit."""
    apply = '--apply' in a
    c = _adb()
    audited = {(i, p): (n, d, h) for i, p, n, d, h in c.execute('SELECT id, pattern, n, defects, hits FROM audits')}
    keep, drop = [], []
    book = load()
    for r in book['rules']:
        x = audited.get((r['id'], r['pattern']))
        if not x:
            keep.append(r)
            continue
        n, d, h = x
        prec = d / n if n else 0
        if prec < MIN_PRECISION or (prec * h < MIN_HITS and not r.get('coverage')):
            drop.append({**r, 'audit': {'sentencesRead': n, 'defects': d, 'precision': round(prec, 2), 'hitsAtAudit': h, 'estimatedRealIssues': round(prec * h)}})
        else:
            keep.append(r)
    print(f'{len(keep)} rules kept, {len(drop)} would be retired')
    for r in drop[:15]:
        print(f"  {r['id']}: precision {r['audit']['precision']} ({r['audit']['defects']}/{r['audit']['sentencesRead']}), ~{r['audit']['estimatedRealIssues']} real issues")
    if apply and drop:
        with open(HERE / 'work' / 'rule_book.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            cur = load()
            ids = {r['id'] for r in drop}
            old = json.loads(RETIRED.read_text()) if RETIRED.exists() else {'rules': []}
            old['rules'].extend(drop)
            RETIRED.write_text(json.dumps(old, indent=1, ensure_ascii=False))
            cur['rules'] = [r for r in cur['rules'] if r['id'] not in ids]
            BOOK.write_text(json.dumps(cur, indent=1, ensure_ascii=False))
        print(f'retired {len(drop)} rules into {RETIRED.name}; the book now has {len(keep)}')


# -- complete coverage of "what is not there" and of self-reference (the owner, 2026-11-11: "the summary really really shouldn't assert anything about what isn't there, and it should
# also not self reflect on its own scoring system or search status. We need to catch all the instances ... it's ok if we go below the 25 threshold") --------------------------
ABS_DB = HERE / 'work' / 'absence.sqlite'
_SRC = r"(?:sources?|search(?:es)?|results?|pages?|listings?|records?|sites?|websites?|excerpts?|snippets?|articles?|reviews?|reviewers?|profiles?|documents?|filings?|reports?|data|evidence|information|material|texts?|entry|entries|items?|directory|database|figures?|numbers?|counts?|ratings?|pdfs?|posts?|postings?|ads?|adverts?|statements?|descriptions?|mentions?)"
_NEG = r"(?:\bno\b|\bnot\b|\bnone\b|\bnever\b|\bwithout\b|\blacks?\b|\blacking\b|\bmissing\b|\babsent\b|\bunavailable\b|\bunspecified\b|\bundisclosed\b|\bunclear\b|\bneither\b|\bnor\b|n't\b|\bcannot\b|\bunable\b|\bomits?\b|\bsilent\b|\bnothing\b|\bunknown\b|\bunverified\b)"
_SELF = r"(?:\bscor(?:e|ed|es|ing)\b|\bgrad(?:e|ed|es|ing)\b|\bcredit\b|\bcounts? (?:as|toward|towards|for|in)\b|\bcounted\b|\bweigh(?:t|ted|ts|s)?\b|\bbaseline\b|\brubric\b|\bmedals?\b|\bthis (?:summary|profile|record|answer|grade|rating|page of results)\b|\bour (?:search|score|rating|grade|results|summary)\b|\bcharged\b|\bnot a finding\b|\bsingle (?:review|source|post)\b|\bonly (?:one|a single) (?:source|review|page|listing)\b|\bthe (?:search|results|sources|evidence|excerpts?|snippets?)\b|\bnot (?:been )?verified\b|\bunverified\b|\bsearch(?:es)?\b|\bthis site\b|\bthe site's\b|\btoo few\b|\bnot (?:been )?(?:weigh|weight|counted|used)\w*|\brather than (?:a|an|the)\b|\bsample (?:is|was) small\b|\bone (?:reviewer|person|employee)'s view\b|\bonly\b[^.;]{0,25}\b(?:listing|page|source|review)s?\b|\bnothing\b|\bdoes not (?:say|state|give|list|name|mention|show|describe|provide|break)\b)"
_BROAD = re.compile(r"(?:" + _SRC + r"\b[^.;]{0,90}" + _NEG + r"|" + _NEG + r"[^.;]{0,90}\b" + _SRC + r"\b|" + _SELF + r")", re.I)


def _abs_db():
    import sqlite3 as _sq
    c = _sq.connect(str(ABS_DB), timeout=120, isolation_level=None)
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('CREATE TABLE IF NOT EXISTS pool (h TEXT PRIMARY KEY, sentence TEXT, key TEXT, src TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS labels (h TEXT PRIMARY KEY, label TEXT, worker TEXT, at REAL)')
    c.execute('CREATE TABLE IF NOT EXISTS claims (h TEXT PRIMARY KEY, worker TEXT, at REAL)')
    return c


def _h(x):
    return hashlib.sha1(x.encode('utf-8', 'replace')).hexdigest()[:20]


def cmd_abs_pool(a):
    """Every sentence the broad detector flags and no rule catches yet ('cand'), plus a random blind-spot sample of the rest ('rand'), goes into the labelling pool."""
    import reference_rules as RR
    nrand = int(a[a.index('--random') + 1]) if '--random' in a else 3000
    c = _abs_db()
    snap = snapshot()
    rnd = random.Random(int(a[a.index('--seed') + 1]) if '--seed' in a else 21)
    have = {r[0] for r in c.execute('SELECT h FROM pool')}
    cand, rest = [], []
    for k, f, x in snap:
        h = _h(x)
        if h in have:
            continue
        if _BROAD.search(x):
            if not hits(x) and not RR.meta_hits(x):
                cand.append((h, x, k, 'cand'))
        else:
            rest.append((h, x, k, 'rand'))
    rnd.shuffle(rest)
    if '--all' in a:      # the whole corpus (the detector has blind spots: a random sample showed ~5% bad sentences outside it)
        rest = [(h, x, k, 'all') for h, x, k, _s in rest if not hits(x) and not RR.meta_hits(x)]
        nrand = len(rest)
    rows = cand + rest[:nrand]
    c.execute('BEGIN')
    c.executemany('INSERT OR IGNORE INTO pool (h, sentence, key, src) VALUES (?,?,?,?)', rows)
    c.execute('COMMIT')
    print(f'pool: +{len(cand)} candidates (flagged by the broad detector, caught by no rule), +{min(nrand, len(rest))} random blind-spot sentences')


def cmd_abs_claim(a):
    import time
    worker = a[1]
    n = int(a[a.index('--n') + 1]) if '--n' in a else 40
    c = _abs_db()
    now = time.time()
    rows = c.execute("SELECT p.h, p.sentence FROM pool p LEFT JOIN labels l ON l.h = p.h LEFT JOIN claims c ON c.h = p.h AND c.at > ? WHERE l.h IS NULL AND c.h IS NULL "
                     "ORDER BY CASE p.src WHEN 'rand' THEN 0 ELSE 1 END, RANDOM() LIMIT ?", (now - 40 * 60, n)).fetchall()
    if not rows:
        print('NO MORE WORK')
        return
    sid = f'{int(now)}-{worker}'
    (HERE / 'work' / f'abs-{sid}.md').write_text('\n'.join(f'{i}. {x}' for i, (h, x) in enumerate(rows, 1)))
    (HERE / 'work' / f'abs-{sid}.meta.json').write_text(json.dumps([h for h, _x in rows]))
    c.executemany('INSERT OR REPLACE INTO claims (h, worker, at) VALUES (?,?,?)', [(h, worker, now) for h, _x in rows])
    print(json.dumps({'sheet': sid, 'sheet_file': str(HERE / 'work' / f'abs-{sid}.md'), 'out_file': str(HERE / 'work' / f'abs-{sid}.json'), 'count': len(rows)}))


def cmd_abs_file(a):
    """abs-file SHEET OUT: OUT is JSON {"labels": ["absence"|"selfref"|"ok", ...]} with one label per numbered sentence."""
    import time
    sid, out = a[1], a[2]
    hs = json.loads((HERE / 'work' / f'abs-{sid}.meta.json').read_text())
    try:
        labels = json.loads(Path(out).read_text())['labels']
        assert len(labels) == len(hs), f'needs {len(hs)} labels, got {len(labels)}'
        assert all(l in ('absence', 'selfref', 'ok') for l in labels), 'each label is absence, selfref or ok'
    except Exception as e:
        sys.exit(f'REJECTED: {e}')
    c = _abs_db()
    now = time.time()
    c.execute('BEGIN')
    c.executemany('INSERT OR REPLACE INTO labels (h, label, worker, at) VALUES (?,?,?,?)', [(h, l, a[3] if len(a) > 3 else '', now) for h, l in zip(hs, labels)])
    c.executemany('DELETE FROM claims WHERE h = ?', [(h,) for h in hs])
    c.execute('COMMIT')
    print(f'filed {len(hs)}: ' + ', '.join(f'{k} {labels.count(k)}' for k in ('absence', 'selfref', 'ok')))


# -- tightening the over-flagging rules (the owner's answer, 2026-11-12: "tighten first") ------------------------------------------------------------------------------------
TIGHT = HERE / 'work' / 'tightened.jsonl'


def _labels_by_rule(ids):
    """{rule id: {'bad': [sentences], 'ok': [sentences], 'sole': [bad sentences only this rule catches]}} over the labelled corpus, for the given rules."""
    rx = {i: re.compile(p, re.I) for i, _k, p_ in [(r['id'], 0, 0) for r in load()['rules'] if r['id'] in ids] for p in [next(q['pattern'] for q in load()['rules'] if q['id'] == i)]}
    out = {i: {'bad': [], 'ok': [], 'sole': []} for i in rx}
    for h, x, src, lab in _labeled():
        hit = [i for i in rx if rx[i].search(x)]
        if not hit:
            continue
        allhit = hits(x) if lab != 'ok' else None
        for i in hit:
            if lab == 'ok':
                out[i]['ok'].append(x)
            else:
                out[i]['bad'].append(x)
                if allhit == [i]:
                    out[i]['sole'].append(x)
    return out


def over_flagging(min_ok=5):
    """The coverage rules that flag min_ok or more ok-labelled sentences, worst first."""
    book = load()['rules']
    cov = {r['id'] for r in book if r.get('coverage') and not r.get('ownerRule')}      # the ordering rules (ownerRule) are a different rule family: never tightened here
    cnt = {}
    for h, x, src, lab in _labeled():
        if lab == 'ok':
            for i in hits(x):
                if i in cov:
                    cnt[i] = cnt.get(i, 0) + 1
    return sorted(((n, i) for i, n in cnt.items() if n >= min_ok), reverse=True)


def cmd_tighten_claim(a):
    import time
    worker = a[1]
    n = int(a[a.index('--n') + 1]) if '--n' in a else 5
    c = _abs_db()
    c.execute('CREATE TABLE IF NOT EXISTS tclaims (id TEXT PRIMARY KEY, worker TEXT, at REAL)')
    now = time.time()
    done = set()
    if TIGHT.exists():
        done = {json.loads(l)['id'] for l in TIGHT.read_text().split('\n') if l.strip()}
    busy = {i for (i,) in c.execute('SELECT id FROM tclaims WHERE at > ?', (now - 40 * 60,))}
    todo = [i for _n, i in over_flagging() if i not in done and i not in busy][:n]
    if not todo:
        print('NO MORE WORK')
        return
    info = _labels_by_rule(set(todo))
    book = {r['id']: r for r in load()['rules']}
    lines = []
    for i in todo:
        r, d = book[i], info[i]
        lines.append(f"## RULE {i}\nNOTE: {r['note']}\nPATTERN: {r['pattern']}\nIt catches {len(d['bad'])} sentences labelled BAD ({len(d['sole'])} of them are caught by no other rule: every one of those MUST stay caught) and wrongly flags {len(d['ok'])} sentences labelled OK.")
        lines.append('BAD sentences it must keep catching (the sole-covered first):')
        for x in (d['sole'] + [y for y in d['bad'] if y not in d['sole']])[:10]:
            lines.append(f'  + {x[:230]}')
        lines.append('OK sentences it wrongly flags (the new pattern should stop matching these):')
        for x in d['ok'][:12]:
            lines.append(f'  - {x[:230]}')
        lines.append('')
        c.execute('INSERT OR REPLACE INTO tclaims (id, worker, at) VALUES (?,?,?)', (i, worker, now))
    sid = f'tt{int(now)}-{worker}'
    (HERE / 'work' / f'{sid}.md').write_text('\n'.join(lines))
    print(json.dumps({'sheet': sid, 'sheet_file': str(HERE / 'work' / f'{sid}.md'), 'count': len(todo)}))


def cmd_tighten_propose(a):
    """tighten-propose ID 'NEW' : checks the new pattern against the labels (every sole-covered bad sentence must still match; ok matches must fall) and records it for tighten-apply."""
    rid, new = a[1], a[2]
    if re.search(r'\(\?P|\(\?[a-z]+[:)]|\\Z|\\A', new):
        sys.exit('REFUSED: Python-only regex syntax')
    d = _labels_by_rule({rid})[rid]
    nr = re.compile(new, re.I)
    lost = [x for x in d['sole'] if not nr.search(x)]
    ok_after = sum(1 for x in d['ok'] if nr.search(x))
    bad_after = sum(1 for x in d['bad'] if nr.search(x))
    if lost:
        sys.exit(f'REFUSED: it no longer catches {len(lost)} bad sentences that no other rule catches, e.g. {lost[0][:150]}')
    if ok_after > 0.5 * len(d['ok']):
        sys.exit(f'REFUSED: it still flags {ok_after} of the {len(d["ok"])} ok sentences (it must flag half or fewer)')
    with open(HERE / 'work' / 'rule_book.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = next(r['pattern'] for r in load()['rules'] if r['id'] == rid)
        with TIGHT.open('a') as f:
            f.write(json.dumps({'id': rid, 'old': old, 'new': new, 'okBefore': len(d['ok']), 'okAfter': ok_after, 'badBefore': len(d['bad']), 'badAfter': bad_after}) + '\n')
    print(f'recorded: ok-flagged {len(d["ok"])} -> {ok_after}, bad caught {len(d["bad"])} -> {bad_after}, no sole-covered bad sentence lost')


def cmd_tighten_apply():
    """Applies every recorded proposal at once, then checks that every labelled-bad sentence is still caught by some rule (a proposal that loses one is reverted)."""
    props = {}
    if TIGHT.exists():
        for l in TIGHT.read_text().split('\n'):
            if l.strip():
                o = json.loads(l)
                props[o['id']] = o
    book = load()
    rules = {r['id']: r for r in book['rules']}
    bad = [x for h, x, src, lab in _labeled() if lab != 'ok']
    changed = {i: p for i, p in props.items() if i in rules}
    while True:
        pats = {r['id']: (changed[r['id']]['new'] if r['id'] in changed else r['pattern']) for r in book['rules']}
        rxs = {i: re.compile(p, re.I) for i, p in pats.items()}
        lost, blame = 0, set()
        for x in bad:
            m = [i for i, rx in rxs.items() if rx.search(x)]
            if not m:
                lost += 1
                blame |= {i for i in changed if re.compile(changed[i]['old'], re.I).search(x)}
        print(f'{len(changed)} proposals applied; {lost} labelled-bad sentences uncaught; reverting {len(blame)}')
        if not lost:
            break
        for i in blame:
            changed.pop(i, None)
        if not blame:
            sys.exit('could not find the proposals to blame')
    with open(HERE / 'work' / 'rule_book.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cur = load()
        for r in cur['rules']:
            if r['id'] in changed:
                r['pattern'] = changed[r['id']]['new']
                r['tightened'] = True
        BOOK.write_text(json.dumps(cur, indent=1, ensure_ascii=False))
    print(f'tightened {len(changed)} rules; run: python3 python/lean/rule_book.py catch-up')


def cmd_abs_recheck_claim(a):
    """A sheet of labelled-bad sentences that no rule catches yet and that fewer than two independent re-readers have judged (the first labellers over-labelled plain facts)."""
    import time
    worker = a[1]
    n = int(a[a.index('--n') + 1]) if '--n' in a else 40
    c = _abs_db()
    c.execute('CREATE TABLE IF NOT EXISTS rechecks (h TEXT, worker TEXT, label TEXT, at REAL, PRIMARY KEY (h, worker))')
    c.execute('CREATE TABLE IF NOT EXISTS reclaims (h TEXT, worker TEXT, at REAL, PRIMARY KEY (h, worker))')
    now = time.time()
    rows = c.execute("SELECT p.h, p.sentence FROM labels l JOIN pool p ON p.h = l.h WHERE l.label IN ('absence', 'selfref') "
                     "AND (SELECT COUNT(*) FROM rechecks r WHERE r.h = l.h) < 2 "
                     "AND NOT EXISTS (SELECT 1 FROM rechecks r WHERE r.h = l.h AND r.worker = ?) "
                     "AND (SELECT COUNT(*) FROM reclaims q WHERE q.h = l.h AND q.at > ?) + (SELECT COUNT(*) FROM rechecks r WHERE r.h = l.h) < 2 "
                     "ORDER BY RANDOM() LIMIT ?", (worker, now - 40 * 60, n * 6)).fetchall()
    rows = [(h, x) for h, x in rows if not _caught(x)][:n]
    if not rows:
        print('NO MORE WORK')
        return
    sid = f'rc{int(now)}-{worker}'
    (HERE / 'work' / f'abs-{sid}.md').write_text('\n'.join(f'{i}. {x}' for i, (h, x) in enumerate(rows, 1)))
    (HERE / 'work' / f'abs-{sid}.meta.json').write_text(json.dumps([h for h, _x in rows]))
    c.executemany('INSERT OR REPLACE INTO reclaims (h, worker, at) VALUES (?,?,?)', [(h, worker, now) for h, _x in rows])
    print(json.dumps({'sheet': sid, 'sheet_file': str(HERE / 'work' / f'abs-{sid}.md'), 'out_file': str(HERE / 'work' / f'abs-{sid}.json'), 'count': len(rows)}))


def cmd_abs_recheck_file(a):
    """abs-recheck-file SHEET OUT WORKER: stores the re-reader's labels; a sentence two independent re-readers both call ok is relabelled ok (it was over-labelled)."""
    import time
    sid, out, worker = a[1], a[2], a[3]
    hs = json.loads((HERE / 'work' / f'abs-{sid}.meta.json').read_text())
    try:
        labels = json.loads(Path(out).read_text())['labels']
        assert len(labels) == len(hs), f'needs {len(hs)} labels, got {len(labels)}'
        assert all(l in ('absence', 'selfref', 'ok') for l in labels), 'each label is absence, selfref or ok'
    except Exception as e:
        sys.exit(f'REJECTED: {e}')
    c = _abs_db()
    now = time.time()
    flipped = 0
    c.execute('BEGIN')
    for h, l in zip(hs, labels):
        c.execute('INSERT OR REPLACE INTO rechecks (h, worker, label, at) VALUES (?,?,?,?)', (h, worker, l, now))
        c.execute('DELETE FROM reclaims WHERE h = ? AND worker = ?', (h, worker))
        rows = c.execute('SELECT label FROM rechecks WHERE h = ?', (h,)).fetchall()
        if len(rows) >= 2 and all(r[0] == 'ok' for r in rows):
            flipped += c.execute("UPDATE labels SET label = 'ok' WHERE h = ? AND label != 'ok'", (h,)).rowcount
    c.execute('COMMIT')
    print(f'filed {len(hs)}: ' + ', '.join(f'{k} {labels.count(k)}' for k in ('absence', 'selfref', 'ok')) + f'; {flipped} sentences relabelled ok by two re-readers')


def _vt():
    import os
    r = os.environ.get('ABS_ROUND', '')
    return f'validation{r}', f'vclaims{r}'


def cmd_abs_validate_claim(a):
    """A sheet of random sentences the first labellers called ok and no rule catches, for an INDEPENDENT second labelling (the check that nothing escapes: the first labellers may have missed bad ones)."""
    VT, VC = _vt()
    import time
    worker = a[1]
    n = int(a[a.index('--n') + 1]) if '--n' in a else 40
    c = _abs_db()
    c.execute(f'CREATE TABLE IF NOT EXISTS {VT} (h TEXT PRIMARY KEY, worker TEXT, label TEXT, at REAL)')
    c.execute(f'CREATE TABLE IF NOT EXISTS {VC} (h TEXT PRIMARY KEY, worker TEXT, at REAL)')
    now = time.time()
    cap = int(a[a.index('--cap') + 1]) if '--cap' in a else 4000
    if c.execute(f'SELECT COUNT(*) FROM {VT}').fetchone()[0] + c.execute(f'SELECT COUNT(*) FROM {VC} WHERE at > ?', (now - 40 * 60,)).fetchone()[0] >= cap:
        print('NO MORE WORK')
        return
    rows = c.execute(f"SELECT p.h, p.sentence FROM labels l JOIN pool p ON p.h = l.h WHERE l.label = 'ok' AND l.h NOT IN (SELECT h FROM {VT}) "
                     f"AND l.h NOT IN (SELECT h FROM {VC} WHERE at > ?) ORDER BY RANDOM() LIMIT ?", (now - 40 * 60, n * 3)).fetchall()
    rows = [(h, x) for h, x in rows if not _caught(x)][:n]
    if not rows:
        print('NO MORE WORK')
        return
    sid = f'vl{int(now)}-{worker}'
    (HERE / 'work' / f'abs-{sid}.md').write_text('\n'.join(f'{i}. {x}' for i, (h, x) in enumerate(rows, 1)))
    (HERE / 'work' / f'abs-{sid}.meta.json').write_text(json.dumps([h for h, _x in rows]))
    c.executemany(f'INSERT OR REPLACE INTO {VC} (h, worker, at) VALUES (?,?,?)', [(h, worker, now) for h, _x in rows])
    print(json.dumps({'sheet': sid, 'sheet_file': str(HERE / 'work' / f'abs-{sid}.md'), 'out_file': str(HERE / 'work' / f'abs-{sid}.json'), 'count': len(rows)}))


def cmd_abs_validate_file(a):
    """abs-validate-file SHEET OUT WORKER: stores the second labels; a sentence the new reader calls absence/selfref is relabelled bad (it then needs two re-readers and a rule)."""
    VT, VC = _vt()
    import time
    sid, out, worker = a[1], a[2], a[3]
    hs = json.loads((HERE / 'work' / f'abs-{sid}.meta.json').read_text())
    try:
        labels = json.loads(Path(out).read_text())['labels']
        assert len(labels) == len(hs), f'needs {len(hs)} labels, got {len(labels)}'
        assert all(l in ('absence', 'selfref', 'ok') for l in labels), 'each label is absence, selfref or ok'
    except Exception as e:
        sys.exit(f'REJECTED: {e}')
    c = _abs_db()
    now = time.time()
    c.execute('BEGIN')
    for h, l in zip(hs, labels):
        c.execute(f'INSERT OR REPLACE INTO {VT} (h, worker, label, at) VALUES (?,?,?,?)', (h, worker, l, now))
        c.execute(f'DELETE FROM {VC} WHERE h = ?', (h,))
        if l != 'ok':
            c.execute('UPDATE labels SET label = ? WHERE h = ?', (l, h))
    c.execute('COMMIT')
    print(f'filed {len(hs)}: ' + ', '.join(f'{k} {labels.count(k)}' for k in ('absence', 'selfref', 'ok')))


def cmd_abs_validate_status():
    VT, VC = _vt()
    c = _abs_db()
    c.execute(f'CREATE TABLE IF NOT EXISTS {VT} (h TEXT PRIMARY KEY, worker TEXT, label TEXT, at REAL)')
    rows = c.execute(f'SELECT label, COUNT(*) FROM {VT} GROUP BY label').fetchall()
    d = dict(rows)
    n = sum(d.values())
    print(json.dumps({'validated': n, 'flaggedBad': n - d.get('ok', 0), 'rate': round((n - d.get('ok', 0)) / n, 4) if n else None}))


def _labeled():
    c = _abs_db()
    return c.execute("SELECT p.h, p.sentence, p.src, l.label FROM labels l JOIN pool p ON p.h = l.h").fetchall()


def _caught(x):
    import reference_rules as RR
    return bool(hits(x) or RR.meta_hits(x))


def cmd_abs_status():
    c = _abs_db()
    pool = c.execute('SELECT src, COUNT(*) FROM pool GROUP BY src').fetchall()
    rows = _labeled()
    bad = [r for r in rows if r[3] in ('absence', 'selfref')]
    miss = [r for r in bad if not _caught(r[1])]
    rand = [r for r in rows if r[2] == 'rand']
    rbad = [r for r in rand if r[3] != 'ok']
    print(json.dumps({'pool': dict(pool), 'labeled': len(rows), 'unlabeled': sum(n for _s, n in pool) - len(rows), 'bad': len(bad), 'ok': len(rows) - len(bad),
                      'badStillUncaught': len(miss), 'blindSpotSample': len(rand), 'badInBlindSpot': len(rbad)}))


def cmd_abs_misses(a):
    off = int(a[a.index('--offset') + 1]) if '--offset' in a else 0
    n = int(a[a.index('--n') + 1]) if '--n' in a else 30
    miss = sorted((r for r in _labeled() if r[3] in ('absence', 'selfref') and not _caught(r[1])), key=lambda r: r[0])
    print(f'{len(miss)} labelled bad sentences are caught by no rule; showing {off}-{off + n}')
    for h, x, src, lab in miss[off:off + n]:
        print(f'[{lab}] {x}')


def _abs_eval(pattern):
    rx = re.compile(pattern, re.I)
    m = [(x, lab) for h, x, src, lab in _labeled() if rx.search(x)]
    bad = sum(1 for _x, lab in m if lab != 'ok')
    newly = sum(1 for x, lab in m if lab != 'ok' and not _caught(x))
    return len(m), bad, newly


def cmd_abs_check(a):
    n, bad, newly = _abs_eval(a[1])
    print(f'{n} labelled sentences match: {bad} bad, {n - bad} ok (precision {bad / n:.2f}); {newly} bad ones were caught by no rule before' if n else '0 labelled sentences match')
    if '--show-ok' in a:
        rx = re.compile(a[1], re.I)
        for h, x, src, lab in _labeled():
            if lab == 'ok' and rx.search(x):
                print('  OK-LABELLED:', x[:200])


def cmd_abs_add(a):
    """abs-add ID 'REGEX' 'note': a coverage rule (kind search, no minimum number of hits): it must match labelled-bad sentences no rule catches yet, with labelled precision >= 0.9."""
    VT, VC = _vt()
    rid, pattern, note = a[1], a[2], a[3]
    if re.search(r'\(\?P|\(\?[a-z]+[:)]|\\Z|\\A', pattern):
        sys.exit('REFUSED: Python-only regex syntax (green runs the rule in JavaScript too)')
    if len(note) < 30:
        sys.exit('REFUSED: the note must say what is wrong with the sentences the rule catches (30+ characters)')
    n, bad, newly = _abs_eval(pattern)
    if newly < 1:
        sys.exit(f'REFUSED: it catches no labelled-bad sentence that is uncaught today ({n} labelled matches, {bad} bad)')
    if n and bad / n < 0.9:
        sys.exit(f'REFUSED: labelled precision {bad / n:.2f} (needs 0.9): {n - bad} ok sentences match; narrow it (abs-check PATTERN --show-ok lists them)')
    snap = snapshot()
    rx = re.compile(pattern, re.I)
    idx = [i for i, (_k, _f, x) in enumerate(snap) if rx.search(x)]
    with open(HERE / 'work' / 'rule_book.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        book = load()
        if any(r['id'] == rid or r['pattern'] == pattern for r in book['rules']):
            sys.exit('that id or pattern is already in the book')
        book['rules'].append({'id': rid, 'kind': 'search', 'pattern': pattern, 'note': note, 'hitsAtAdd': len(idx), 'employersAtAdd': len({snap[i][0] for i in idx}), 'coverage': True})
        BOOK.write_text(json.dumps(book, indent=1, ensure_ascii=False))
    print(f'added {rid}: {len(idx)} sentences now, {newly} labelled-bad misses newly covered; {len(book["rules"])} rules')


def cmd_cache_status():
    """How far the cache is behind the book: summaries and sentences by the number of rules they were last checked against (the book has len(RULES) rules)."""
    c = _cache()
    total = len(RULES)

    def dist(table):
        out = {'current': 0, 'behind': 0, 'invalid': 0}
        behind_by = {}
        with _LOCK:      # the scan thread writes through this same connection: read the rows under the lock (2026-11-16: an unguarded read raised sqlite3 "API misuse")
            rows = c.execute(f'SELECT n, ph FROM {table}').fetchall()
        for n, ph in rows:
            if n > total or ph != _PH[n]:
                out['invalid'] += 1          # a rule before position n was removed or edited: recomputed on next use
            elif n == total:
                out['current'] += 1
            else:
                out['behind'] += 1
                behind_by[total - n] = behind_by.get(total - n, 0) + 1
        return out, dict(sorted(behind_by.items())[:6])
    sd, sb = dist('sumhits')
    hd, hb = dist('hits2')
    print(json.dumps({'rulesInBook': total, 'summaries': sd, 'summariesBehindByRules': sb, 'sentences': hd, 'sentencesBehindByRules': hb}))


def _catchup_chunk(keys):
    import lean_db as L
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    n = 0
    for key in keys:
        r = s.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        for t in r or ():
            summary_flags(t)
            n += 1
    return n


def cmd_catch_up(a):
    """Runs ONLY the missing rules (the difference since each summary was last checked) over every visible employer's summaries, in parallel, so the next green run is a cache read."""
    from multiprocessing import Pool
    import lean_db as L
    procs = int(a[a.index('--procs') + 1]) if '--procs' in a else 4
    keys = sorted(L.visible_grades())
    chunks = [keys[i:i + 400] for i in range(0, len(keys), 400)]
    done = 0
    with Pool(procs) as pool:
        for n in pool.imap_unordered(_catchup_chunk, chunks):
            done += n
    print(f'{done} summaries brought up to date with the {len(RULES)} rules of the book')


def summary_flags(text):
    """[[sentence, [rule ids]], ...] for the sentences of one summary that break a rule. Cached per SUMMARY text (the owner, 2026-11-11: "you can also cache summaries against rules, so the
    rules only need to run against summaries that change"): a summary is looked up by its hash and re-checked only when it is new or the book has changed (rules appended: then only
    the new rules run, per sentence, through hits())."""
    text = text or ''
    if not text.strip():
        return []
    c = _cache()
    h = hashlib.sha1(text.encode('utf-8', 'replace')).hexdigest()[:20]
    with _LOCK:
        row = c.execute('SELECT n, ph, flagged FROM sumhits WHERE h = ?', (h,)).fetchone()
    if row and row[0] == len(RULES) and row[1] == _PH[len(RULES)]:
        conf = _confirmed()      # the reviewer-confirmed id is not part of the rule hash: re-evaluate it against the CURRENT flag_confirmed.json (a sentence exempted since is no longer a hit; a sentence ADDED to the file later needs `rule_book.py trim`/the cache cleared)
        res = []
        for x, ids in json.loads(row[2]):
            ids2 = [i for i in ids if i != CONFIRMED_ID]
            if CONFIRMED_ID in ids and len(x) >= 25 and _confirmed_norm(x) in conf:
                ids2.append(CONFIRMED_ID)
            if ids2:
                res.append([x, ids2])
        return res
    import lean_db as L
    out = []
    for x in L.split_sentences(text):
        ids = hits(x)
        if ids:
            out.append([x, ids])
    try:
        with _LOCK:
            c.execute('INSERT OR REPLACE INTO sumhits (h, n, ph, flagged) VALUES (?, ?, ?, ?)', (h, len(RULES), _PH[len(RULES)], json.dumps(out)))
    except Exception:
        pass
    return out


LAST_CHECKED = 0      # the visible summary sentences the last audit() read (the owner, 2026-11-23: the go green page counts every regex tested as a check: sentences x rules)


def _rb_part(rows):
    """One contiguous share of the visible employers' summaries (a worker process): (sentences, hits, employers, per rule, per kind, examples in order)."""
    kind_of = {i: k for i, k, _rx in RULES}
    kind_of[CONFIRMED_ID] = 'logic'      # the reviewer-confirmed sentences (flag_confirmed.json) are one synthetic rule of kind logic
    full = '--full' in sys.argv
    per, kinds, ex, emp, bad, nsent = {}, {}, [], set(), 0, 0
    for key, a, i, q in rows:
        for field, t in (('org', a), ('impact', i), ('qol', q)):
            nsent += len(L_.split_sentences(t or ''))
            for x, ids in summary_flags(t):
                bad += 1
                emp.add(key)
                for n in ids:
                    per[n] = per.get(n, 0) + 1
                    kinds[kind_of[n]] = kinds.get(kind_of[n], 0) + 1
                if len(ex) < (10 ** 6 if full else 8):      # --full: every hit, whole sentences (the manual fixes of 2026-11-23)
                    ex.append({'key': key, 'field': field, 'sentence': x if full else x[:170], 'rules': ids[:3]})
    return nsent, bad, emp, per, kinds, ex


L_ = None
_RB_ROWS = []


def _rb_row(row):
    """One employer's share of the audit as plain lists (chunkmemo.py): (sentences, hits, employer keys, per rule, per kind, examples in order)."""
    ns, bd, em, pr, kd, ee = _rb_part([row])
    return [ns, bd, sorted(em), pr, kd, ee]


def _rb_job(i):
    return _rb_part(_RB_ROWS[i])


def audit():
    global LAST_CHECKED, L_, _RB_ROWS
    """The visible employers' sentences that break a rule: (sentences, employers, per rule, per kind, examples). optimize go green (2026-11-25): the summaries are checked in forked worker processes over contiguous
    shares, merged in order, so the totals and the first examples equal the serial pass."""
    import lean_db as L
    L_ = L
    import multiprocessing as mp
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows = [(key, a, i, q) for key, a, i, q in s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache') if key in G]
    s.close()
    # Speed only (optimize go green, 2026-12-03): chunkmemo (chunks of 25 employers, a chunk is reused while its summaries, the rule book and its pending marks, the reviewer-confirmed file, lean_db.py's sentence splitter, this
    # file and the --full flag are unchanged), the per-employer result being exactly what _rb_part gives for that one employer; the totals and the first examples are merged in order as before.
    _ctx = hashlib.sha1()
    for _f in (BOOK, CONFIRMED_FILE, HERE / 'lean_db.py'):
        try:
            _ctx.update(_f.read_bytes())
        except OSError:
            _ctx.update(b'\x00')
        _ctx.update(b'\x01')
    _ctx.update(repr('--full' in sys.argv).encode())
    _ctx = _ctx.hexdigest()[:20]
    import chunkmemo as CM
    nproc = max(1, min(6, (os.cpu_count() or 4) - 2))
    outs, _st = CM.run('rule_book', rows, _rb_row, lambda r: _ctx + '|' + '|'.join(str(x) for x in r), lambda x: True, nproc, [__file__], use_epoch=False, reach=(__file__, ['_rb_row'], 'rule_book'))
    per, kinds, ex, emp, bad, nsent = {}, {}, [], set(), 0, 0
    limit = 10 ** 6 if '--full' in sys.argv else 8
    for ns, bd, em, pr, kd, ee in outs:
        nsent += ns
        bad += bd
        emp |= set(em)
        for k_, v_ in pr.items():
            per[k_] = per.get(k_, 0) + v_
        for k_, v_ in kd.items():
            kinds[k_] = kinds.get(k_, 0) + v_
        ex += ee
    ex = ex[:limit]
    LAST_CHECKED = nsent
    return bad, len(emp), per, kinds, ex


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['dump']:
        dump()
    elif a[:1] == ['try']:
        cmd_try(a)
    elif a[:1] == ['quarantine-since']:      # quarantine-since N: every rule at book position N or later becomes pending (waiting for the hand audit, applied nowhere)
        book = load()
        n = 0
        for r in book['rules'][int(a[1]):]:
            if not r.get('pending'):
                r['pending'] = True
                n += 1
        BOOK.write_text(json.dumps(book, indent=1, ensure_ascii=False))
        print(json.dumps({'quarantined': n, 'active': sum(1 for r in book['rules'] if not r.get('pending'))}))
    elif a[:1] == ['pending']:
        book = load()
        print(json.dumps({'pending': [r['id'] for r in book['rules'] if r.get('pending')]}))
    elif a[:1] == ['revise']:      # revise ID 'REGEX' 'note': the hand audit narrows a pending rule (it stays pending; its hit counts are recomputed)
        book = load()
        for r in book['rules']:
            if r['id'] == a[1] and r.get('pending'):
                import golden as G      # the golden gate also covers a revised pattern
                _g = G.gate_pattern(a[1], a[2])
                if _g['failing'] or _g.get('broad'):
                    sys.exit('REFUSED: ' + G.refusal(_g, a[1]))
                n, e, _f = try_rule(a[2], show=0)
                r['pattern'], r['note'] = a[2], (a[3] if len(a) > 3 else r['note'])
                r['hitsAtAdd'], r['employersAtAdd'] = n, e
                r['revised'] = '2026-11-28 by hand'
                BOOK.write_text(json.dumps(book, indent=1, ensure_ascii=False))
                print(json.dumps({'revised': r['id'], 'hits': n, 'employers': e}))
                break
        else:
            print(json.dumps({'revised': None}))
    elif a[:1] in (['approve'], ['reject']):      # approve ID ... | reject ID ... : the result of the hand audit (reject deletes the rule)
        book = load()
        ids = set(a[1:])
        if a[0] == 'approve':
            n = 0
            for r in book['rules']:
                if r['id'] in ids and r.get('pending'):
                    r.pop('pending', None)
                    r['audited'] = '2026-11-28 by hand'
                    n += 1
        else:
            n = len([r for r in book['rules'] if r['id'] in ids])
            book['rules'] = [r for r in book['rules'] if r['id'] not in ids]
        BOOK.write_text(json.dumps(book, indent=1, ensure_ascii=False))
        print(json.dumps({a[0] + 'd': n}))
    elif a[:1] == ['add']:
        cmd_add(a)
    elif a[:1] == ['ngrams']:
        cmd_ngrams(a)
    elif a[:1] == ['candidates']:
        cmd_candidates(a)
    elif a[:1] == ['abs-pool']:
        cmd_abs_pool(a)
    elif a[:1] == ['abs-claim']:
        cmd_abs_claim(a)
    elif a[:1] == ['abs-file']:
        cmd_abs_file(a)
    elif a[:1] == ['tighten-claim']:
        cmd_tighten_claim(a)
    elif a[:1] == ['tighten-propose']:
        cmd_tighten_propose(a)
    elif a[:1] == ['tighten-apply']:
        cmd_tighten_apply()
    elif a[:1] == ['abs-recheck-claim']:
        cmd_abs_recheck_claim(a)
    elif a[:1] == ['abs-recheck-file']:
        cmd_abs_recheck_file(a)
    elif a[:1] == ['abs-validate-claim']:
        cmd_abs_validate_claim(a)
    elif a[:1] == ['abs-validate-file']:
        cmd_abs_validate_file(a)
    elif a[:1] == ['abs-validate-status']:
        cmd_abs_validate_status()
    elif a[:1] == ['abs-status']:
        cmd_abs_status()
    elif a[:1] == ['abs-misses']:
        cmd_abs_misses(a)
    elif a[:1] == ['abs-check']:
        cmd_abs_check(a)
    elif a[:1] == ['abs-add']:
        cmd_abs_add(a)
    elif a[:1] == ['audit-claim']:
        cmd_audit_claim(a)
    elif a[:1] == ['audit-file']:
        cmd_audit_file(a)
    elif a[:1] == ['audit-status']:
        cmd_audit_status()
    elif a[:1] == ['trim']:
        cmd_trim(a)
    elif a[:1] == ['status']:
        cmd_status()
    elif a[:1] == ['test']:
        print(hits(a[1]))
    elif a[:1] == ['cache-status']:
        cmd_cache_status()
    elif a[:1] == ['catch-up']:
        cmd_catch_up(a)
    elif a[:1] == ['audit']:
        bad, emp, per, kinds, ex = audit()
        if '--json' in a:
            print(json.dumps({'sentences': bad, 'employers': emp, 'byRule': per, 'byKind': kinds, 'examples': ex, 'rules': len(RULES), 'checked': LAST_CHECKED}))
        else:
            print(f'{bad} sentences in {emp} employers: {kinds}')
            for e in ex:
                print(f"  {e['key']} [{e['field']}] {e['rules']}: {e['sentence']}")
    else:
        print(__doc__)
