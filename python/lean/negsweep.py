"""Haiku sweep of every published summary for negative sentences that name no source or give no date (the owner, 2026-11-26: "do a by hand sweep of all the summaries and add rules to step 5 that make sure every
negative sentence names a source and a date, or says undated with a source. Use an army of Haikus to do the sweep and collect all negative sentences without either a source, or a source but no date").

A Haiku reads a sheet of employers. Each employer lists its CANDIDATE sentences (a sentence with negative wording that does not already show a citation, a year or "undated", and an attribution), each with an id and
the cited sources' site, title and date. The Haiku answers for every candidate: is it a negative sentence about the employer, does it name its source, and is it dated, undated or missing a date. The answers are
stored (negsweep_found) so the main session can read the misses and write step 4 rules (style_rules.py) that catch them for good.

    bash python/lean/dbc.sh py lean/negsweep.py plan                    # the employers with candidate sentences (visible employers only), written to work/negsweep_todo.json
    bash python/lean/dbc.sh py lean/negsweep.py claim WORKER [--n 8]    # a sheet: JSON {sheet, sheet_file, out_file, count} or NO MORE WORK
    bash python/lean/dbc.sh py lean/negsweep.py file SHEET OUT_FILE     # lines {"key", "answers": [{"id", "negative": true|false, "source": true|false, "date": "dated"|"undated"|"missing", "note"}]}
    bash python/lean/dbc.sh py lean/negsweep.py release SHEET
    bash python/lean/dbc.sh py lean/negsweep.py report                  # counts and examples of what the Haikus found missing a source or a date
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
TODO = HERE / 'work' / 'negsweep_todo.json'
TODO2 = HERE / 'work' / 'negsweep_todo2.json'      # pass 2: the sentences pass 1 skipped (no negative-sounding word), sampled; its done / found rows carry the key prefix 'p2|'
TTL = 30 * 60
FIELDS = ('org', 'impact', 'qol')
DDL = (
    'CREATE TABLE IF NOT EXISTS negsweep_done (key TEXT PRIMARY KEY, sha TEXT, at REAL)',
    'CREATE TABLE IF NOT EXISTS negsweep_claims (key TEXT PRIMARY KEY, worker TEXT, sheet TEXT, at REAL)',
    'CREATE TABLE IF NOT EXISTS negsweep_sheets (id TEXT PRIMARY KEY, worker TEXT, keys TEXT, made_at REAL)',
    'CREATE TABLE IF NOT EXISTS negsweep_found (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, field TEXT, sentence TEXT, negative INTEGER, has_source INTEGER, date_state TEXT, note TEXT, worker TEXT, at REAL)',
)
# negative-sounding wording a Haiku is asked to judge (a broad net: the Haiku decides; the rules in style_rules.py are the precise ones)
BROAD = re.compile(r"\b(lack\w*|low|poor|problems?|issues?|concerns?|difficult\w*|challenges?|declin\w+|loss(?:es)?|cuts?|stress\w*|pressure|negative|worse|worst|decreas\w+|dropped|fell|shrank|closed|closure|shut\w*|fail\w*|weak\w*|unhappy|dissatisf\w+|complain\w*|criticis\w+|criticiz\w+|overwork\w*|burn(?:ed|t)? ?out|turnover|attrition|understaffed|unstable|instability|uncertain\w*|toxic|harsh|unfair\w*|disappoint\w*|struggl\w*|trouble|debt|deficit|shortfall|shortage\w*|cancel\w+|delay\w*|backlog|outage|incident|mixed|downsid\w+|drawback|slow|reduc\w+|reduction|strain|dismiss\w+|terminat\w+|fired|disciplin\w+|denied|refus\w+|banned|without pay|audit findings?|fiscal issues?|warned|declined|underpa\w+|unpaid|overtime|lawsuit\w*|sued|settle\w*|fined?|penalt\w+|violat\w+|fraud\w*|layoffs?|laid off|breach\w*|recall\w*|investigat\w+|probe|alleg\w+|accus\w+|harass\w+|discriminat\w+|injur\w+|fatal\w*|strikes?|struck|walkout|protest\w*|sanction\w*|scandal|bankrupt\w*|downgrad\w*|hiring freeze|furlough\w*|restructur\w+|downsiz\w+|wage theft|misconduct|retaliat\w+|whistleblow\w+|abuse\w*|neglect\w*|unsafe|hazard\w*|contaminat\w*|crash\w*|accident\w*|death\w*|died|killed)\b", re.I)
YEAR = re.compile(r'\b(?:19|20)\d\d\b')
UNDATED = re.compile(r'\bundated\b|\bno (?:stated |known )?date\b|\bdate (?:is )?unknown\b|\bnot dated\b', re.I)
ATTR = re.compile(r'according to|\b(?:says?|said|reports?|reported|states?|stated|notes?|noted|writes|wrote|claims?|claimed|announced|confirmed|per)\b|\bpage\b|\barticle\b|\breport\b|\bfiling\b|\bnotice\b|\brecord\b|\bdatabase\b|\bstatement\b|\blisting\b|\bdocket\b|\border\b', re.I)


class _MemoSearch:
    """Speed only (optimize go green, 2026-12-03): candidates() is called twice per employer (rest False and True) and searches BROAD on every sentence each time (3 s of a 26 s style_rules profile of 987 rows); the match of a pure pattern is remembered per text."""
    __slots__ = ("rx", "c")

    def __init__(self, rx):
        self.rx, self.c = rx, {}

    def search(self, s):
        try:
            return self.c[s]
        except KeyError:
            if len(self.c) > 60000:
                self.c.clear()
            r = self.c[s] = self.rx.search(s)
            return r

    def __getattr__(self, n):
        return getattr(self.rx, n)


BROAD = _MemoSearch(BROAD)



def conn():
    db = L.connect()
    for q in DDL:
        db.execute(q)
    return db


def _visible_keys():
    return sorted(L.visible_grades())      # hidden employers excluded, exactly as the audit's population (2026-12-03)


def _strip(s):
    return re.sub(r'\s*\[[\d,;\s–-]+\]', '', s)


def answered_for(db, key):
    """The sentences of one employer the sweep has already judged (a sentence is asked about once; a changed sentence is a new one)."""
    return {sn for (sn,) in db.execute('SELECT sentence FROM negsweep_found WHERE key IN (?, ?)', (key, 'p2|' + key))}


def candidates(texts, rest=False, answered=()):
    """[(id, field, sentence)] of one employer: negative-sounding sentences that do not already show a citation, a year or 'undated' AND an attribution."""
    out = []
    for f in FIELDS:
        for i, s in enumerate(L.split_sentences(texts.get(f) or ''), 1):
            p = _strip(s)
            if s.startswith('Not enough evidence') or (bool(BROAD.search(p)) == rest) or s in answered:
                continue
            has_cite = bool(L.CITATION.search(s))
            has_date = bool(YEAR.search(p) or UNDATED.search(p))
            if has_cite and has_date and ATTR.search(p):
                continue
            out.append((f'{f[0]}{i}', f, s))
    return out


def unswept_counts(texts, answered=()):
    """(pass 1, pass 2) candidate counts of one employer: THE definition of 'unswept' (style_rules.unswept_findings, the go green check 'summaries are swept for negative sentences', calls this; plan and claim use the same candidates())."""
    return len(candidates(texts, False, answered)), len(candidates(texts, True, answered))


PLAN_MEMO = HERE / 'work' / 'negsweep_plan_memo.json'
_CODE_FP = []


def _plan_fp(texts, answered):
    """Content hash of everything unswept_counts reads: the three texts, the answered sentences, and the code (this file + lean_db.py)."""
    import hashlib
    if not _CODE_FP:
        h = hashlib.sha1()
        for p in (Path(__file__), HERE / 'lean_db.py'):
            h.update(p.read_bytes())
        _CODE_FP.append(h.hexdigest())
    h = hashlib.sha1(_CODE_FP[0].encode())
    for f in FIELDS:
        h.update((texts.get(f) or '').encode() + b'\0')
    for s in sorted(answered):
        h.update(s.encode() + b'\1')
    return h.hexdigest()


def _sdb():
    return sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)


def plan(rest=False, sample=0):
    import factcheck as F
    import random
    sdb = _sdb()
    db = conn()
    ans = {}
    for k, sn in db.execute('SELECT key, sentence FROM negsweep_found'):
        ans.setdefault(k[3:] if k.startswith('p2|') else k, set()).add(sn)
    todo, todo2, n_emp = [], [], 0
    try:
        memo = json.loads(PLAN_MEMO.read_text())
    except Exception:
        memo = {}
    pre = 'p2|' if rest else ''
    allk = _visible_keys()
    if rest and sample:
        random.seed(26)
        allk = random.sample(allk, min(sample, len(allk)))
    for key in allk:
        texts = F.summaries(sdb, key)
        if not texts:
            continue
        n_emp += 1
        fp = _plan_fp(texts, ans.get(key, ()))
        hit = memo.get(key)
        if hit and hit[0] == fp:
            n1, n2 = hit[1], hit[2]      # speed only (round 31): same texts + same answered sentences + same code = same counts
        else:
            n1, n2 = unswept_counts(texts, ans.get(key, ()))
            memo[key] = [fp, n1, n2]
        # the audit's own function: both passes (2026-12-03: the plan used to count pass 1 only, 9 employers, while the check counted 2,675)
        if n1:
            todo.append(key)
        if n2:
            todo2.append(key)
    sdb.close()
    TODO.parent.mkdir(exist_ok=True)
    try:
        live = set(_visible_keys())
        tmpm = PLAN_MEMO.with_suffix('.tmp')
        tmpm.write_text(json.dumps({k: v for k, v in memo.items() if k in live}))
        tmpm.replace(PLAN_MEMO)
    except Exception:
        pass
    for tgt, lst in ((TODO, todo), (TODO2, todo2)):
        if rest and tgt is TODO and sample:
            continue      # a sampled run plans pass 2 only
        tmp = tgt.with_suffix('.tmp')      # atomic: a claim never reads a half-written plan
        tmp.write_text(json.dumps(lst))
        tmp.replace(tgt)
    return n_emp, len(set(todo) | set(todo2))


def claim(worker, n=8, rest=None, _replanned=False):
    """rest None (default): pass 1 sentences first, then pass 2, so a pool serves exactly what the audit flags. A snapshot that yields no sheet is never trusted: the plan is rebuilt from the audit's function once before answering NO MORE WORK."""
    if rest is None:
        r = claim(worker, n, False, True)
        if r:
            return r
        r = claim(worker, n, True, True)
        if r or _replanned:
            return r
        plan()
        return claim(worker, n, False, True) or claim(worker, n, True, True)
    import factcheck as F
    pre = 'p2|' if rest else ''
    tf = TODO2 if rest else TODO
    if not tf.exists():      # no plan snapshot (never planned, or removed): plan now instead of answering NO MORE WORK while the audit still counts unswept employers (2026-12-03)
        plan(rest)
    todo = json.loads(tf.read_text()) if tf.exists() else []
    db = conn()
    now = time.time()
    db.isolation_level = None
    sdb = _sdb()

    def _busy():
        return {k[len(pre):] for (k,) in db.execute('SELECT key FROM negsweep_claims WHERE at > ?', (time.time() - TTL,)) if k.startswith(pre) or (not pre and not k.startswith('p2|'))}
    # Speed only (step 1, 2026-12-03): the candidate scan (summaries + candidates() for up to the whole plan, 5-28 CPU seconds) used to run INSIDE BEGIN IMMEDIATE, holding lean.sqlite's write lock against every
    # claim, release and lease of every pool (a whatitdoes release waited 128 s). The scan now reads with no transaction; the write transaction only re-checks who is busy and inserts (milliseconds).
    picks = []
    for _attempt in range(4):
        busy = _busy()
        picks = []
        for key in todo:
            if key in busy:
                continue
            texts = F.summaries(sdb, key)
            if not texts:
                continue
            cands = candidates(texts, rest, answered_for(db, key))
            if not cands:
                continue
            picks.append((key, texts, cands))
            if len(picks) >= n:
                break
        if not picks:
            sdb.close()
            return None
        db.execute('BEGIN IMMEDIATE')
        busy = _busy()
        picks = [p for p in picks if p[0] not in busy]      # another worker took some while we scanned: keep the rest
        if picks:
            break
        db.execute('COMMIT')
    if not picks:
        sdb.close()
        return None
    sid = 'ns-' + time.strftime('%Y%m%d-%H%M%S') + '-' + str(abs(hash((worker, now))))[:6]
    for key, _t, _c in picks:
        db.execute('INSERT OR REPLACE INTO negsweep_claims (key, worker, sheet, at) VALUES (?,?,?,?)', (pre + key, worker, sid, now))
    db.execute('INSERT OR REPLACE INTO negsweep_sheets (id, worker, keys, made_at) VALUES (?,?,?,?)', (sid, worker, json.dumps([pre + k for k, _t, _c in picks]), now))
    db.execute('COMMIT')
    blocks = []
    for key, texts, cands in picks:
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
        src, _ = F.sources_of(sdb, key)
        byn = {int(a.get('n') or 0): a for a in src}
        lines = [f'## {key}', f'NAME: {name}', 'CANDIDATE SENTENCES (answer for EVERY id):']
        for sid_, f, s in cands:
            lines.append(f'  [{sid_}] ({f}) {s}')
            nums = sorted({int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)})
            for k in nums[:4]:
                a = byn.get(k)
                if a:
                    lines.append(f'      source [{k}]: {a.get("domain", "")} | {str(a.get("title", ""))[:90]} | date {a.get("date") or "none stored"}')
        blocks.append('\n'.join(lines) + '\n')
    sdb.close()
    L.WORK.mkdir(parents=True, exist_ok=True)
    path = L.WORK / f'{sid}.md'
    path.write_text('\n'.join(blocks))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(picks)}


def file_sheet(sheet, out_file, worker=''):
    import factcheck as F
    db = conn()
    r = db.execute('SELECT keys, worker FROM negsweep_sheets WHERE id = ?', (sheet,)).fetchone()
    if not r:
        raise SystemExit(f'no such sheet {sheet}')
    keys = set(json.loads(r[0]))
    worker = worker or r[1]
    pre = 'p2|' if any(k.startswith('p2|') for k in keys) else ''
    keys = {k[len(pre):] for k in keys}
    rest = bool(pre)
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
        texts = F.summaries(sdb, key) or {}
        cands = {i: (f, s) for i, f, s in candidates(texts, rest, answered_for(db, key))}
        ans = {str(a.get('id')): a for a in (v.get('answers') or []) if isinstance(a, dict)}
        miss = [i for i in cands if i not in ans]
        if miss:
            bad.append((key, [f'no answer for {", ".join(miss[:8])}']))
            continue
        probs = []
        for i, a in ans.items():
            if i not in cands:
                probs.append(f'unknown id {i}')
            elif a.get('negative') not in (True, False) or a.get('source') not in (True, False) or a.get('date') not in ('dated', 'undated', 'missing'):
                probs.append(f'{i}: negative / source must be true or false and date one of dated, undated, missing')
        if probs:
            bad.append((key, probs[:4]))
            continue
        for i, a in ans.items():
            f, s = cands[i]
            db.execute('DELETE FROM negsweep_found WHERE key = ? AND sentence = ?', (pre + key, s))
            db.execute('INSERT INTO negsweep_found (key, field, sentence, negative, has_source, date_state, note, worker, at) VALUES (?,?,?,?,?,?,?,?,?)',
                       (pre + key, f, s, int(bool(a['negative'])), int(bool(a['source'])), a['date'], str(a.get('note', ''))[:300], worker, time.time()))
        db.execute('INSERT OR REPLACE INTO negsweep_done (key, sha, at) VALUES (?,?,?)', (pre + key, F.current_sha(sdb, key), time.time()))
        db.execute('DELETE FROM negsweep_claims WHERE key = ?', (pre + key,))
        seen.add(key)
        stored += 1
    db.commit()
    sdb.close()
    return {'stored': stored, 'bad': bad, 'missing': sorted(keys - seen)}


def release(sheet):
    db = conn()
    db.execute('DELETE FROM negsweep_claims WHERE sheet = ?', (sheet,))
    db.commit()


def report():
    db = conn()
    done = db.execute('SELECT COUNT(*) FROM negsweep_done').fetchone()[0]
    todo = len(json.loads(TODO.read_text())) if TODO.exists() else 0
    tot = db.execute('SELECT COUNT(*), SUM(negative) FROM negsweep_found').fetchone()
    miss = db.execute('SELECT COUNT(*) FROM negsweep_found WHERE negative = 1 AND (has_source = 0 OR date_state = "missing")').fetchone()[0]
    nosrc = db.execute('SELECT COUNT(*) FROM negsweep_found WHERE negative = 1 AND has_source = 0').fetchone()[0]
    nodate = db.execute('SELECT COUNT(*) FROM negsweep_found WHERE negative = 1 AND date_state = "missing"').fetchone()[0]
    ex = [{'key': k, 'field': f, 'sentence': s[:200], 'source': bool(hs), 'date': d} for k, f, s, hs, d in
          db.execute('SELECT key, field, sentence, has_source, date_state FROM negsweep_found WHERE negative = 1 AND (has_source = 0 OR date_state = "missing") ORDER BY RANDOM() LIMIT 25')]
    return {'employersSwept': done, 'employersInPlan': todo, 'sentencesAnswered': tot[0], 'negative': tot[1] or 0, 'negativeMissingSourceOrDate': miss, 'noSource': nosrc, 'noDate': nodate, 'examples': ex}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['plan']:
        print('visible employers %d, employers with candidate sentences still to sweep %d' % plan('--rest' in a, int(a[a.index('--sample') + 1]) if '--sample' in a else 0))
    elif a[:1] == ['claim']:
        r = claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 8, True if '--rest' in a else None)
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
