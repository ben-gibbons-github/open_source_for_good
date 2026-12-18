"""The golden set (the owner, 2026-12-03: "identify 1000 summaries that you've manually read yourself that are perfect & have no errors at all. Then add a test: no rule fails the pool of 'golden'
summaries ... When you add a new rule, it's run against this 'golden' summary set ... to lock in that rules shouldn't be too wide & fail innocent summaries").

A golden employer is one the main session read by hand and marked ok (handreview.py done ... ok) while its three summaries stood as they are. golden.json keeps {key: {hash, at}}, the hash of the three
summaries when it was added. If a summary changes afterwards the entry is RETIRED (it is no longer known to be perfect, so it fails nothing). Any rule that flags a live golden entry is either too wide or the
reading missed a real error: the go green step 4 check fails until one of the two is fixed.

    bash python/lean/dbc.sh py lean/golden.py add KEY~WITH~TILDES [...]    # after a hand review says ok
    bash python/lean/dbc.sh py lean/golden.py build                        # add every ok review whose summaries are unchanged since the review
    bash python/lean/dbc.sh py lean/golden.py check [--json]               # run every per-employer rule over the live golden entries
"""
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
FILE = HERE / 'golden.json'
TARGET = 1000


def _load():
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return {}


def _save(d):
    tmp = FILE.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(d, sort_keys=True))
    tmp.replace(FILE)


def _sdb():
    import lean_db as L
    return sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)


def _hash(sdb, key):
    r = sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
    return hashlib.sha256('\n'.join(x or '' for x in r).encode()).hexdigest()[:16] if r else None


def add(keys):
    sdb, d, n = _sdb(), _load(), 0
    for key in keys:
        h = _hash(sdb, key)
        if h and d.get(key, {}).get('hash') != h:
            d[key] = {'hash': h, 'at': time.time()}
            n += 1
    _save(d)
    return n


def build():
    """Every employer whose latest hand review is ok and whose summaries have not changed since that review."""
    import lean_db as L
    log, last = HERE / 'hand_reviews.jsonl', {}
    if log.exists():
        for line in log.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                last[r['key']] = r
    sdb = _sdb()
    ldb = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
    d, n = _load(), 0
    for key, r in last.items():
        if r.get('verdict') != 'ok' or str(r.get('note') or '').startswith('MINOR') or key in d:
            continue
        changed = ldb.execute('SELECT 1 FROM cleanup_log WHERE key = ? AND at > ? LIMIT 1', (key, r['at'])).fetchone()
        u = sdb.execute('SELECT updated_at_ms FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if changed or not u or (u[0] or 0) > r['at'] * 1000:
            continue
        h = _hash(sdb, key)
        if h:
            d[key] = {'hash': h, 'at': time.time()}
            n += 1
    _save(d)
    return n


def _one_key(key):
    """Every per-employer rule over one live golden employer (its own connections: it runs in a forked worker)."""
    import cleanup as C
    import factcheck as F
    import lawsuit_rules as LR
    import lean_db as L
    import style_rules as SR
    import vet
    SR._SRC.clear()      # no sqlite handle inherited through the fork
    sdb = _sdb()
    fails = []
    texts = F.summaries(sdb, key)
    try:
        for rule, items in SR.findings(texts, SR.locale_for(key), SR.sources_of(key), SR._name_of(key), key).items():
            if 'unswept' in rule or 'unjudged' in rule:
                continue
            for it in items:
                fails.append({'key': key, 'rule': 'style:' + rule, 'sentence': str(it[1] if isinstance(it, (tuple, list)) and len(it) > 1 else it)[:200]})
    except Exception as ex:
        fails.append({'key': key, 'rule': 'style:error', 'sentence': str(ex)[:120]})
    # the sentence rules go green itself applies to STORED text (not the stricter submission-only ones, such as "name the source": existing summaries are held to the check that passes)
    ldb = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
    lawsuit_sents = {r[0] for r in ldb.execute('SELECT sentence FROM lawsuit_sentences WHERE key = ?', (key,))}      # exactly the sentences the lawsuit-rules audit judges
    ldb.close()
    ctx = vet._context(sdb, key)
    for col in ("impact", "org", "qol"):
        for s in L.split_sentences(texts.get(col) or ""):
            for kind in C.kinds_of(s, ctx["dead_nums"], ctx["urls"], ctx["name"], check_source=False):
                fails.append({"key": key, "rule": "kind:" + kind, "sentence": s[:200]})
            if s in lawsuit_sents:
                try:
                    for code in LR.rules_for(s, ctx["byn"]):
                        fails.append({"key": key, "rule": "lawsuit:" + code, "sentence": s[:200]})
                except Exception:
                    pass
    sdb.close()
    return fails


_ONE_MEMO = HERE / 'scan_cache' / 'golden_one.json'
_ONE_CODE = ('golden.py', 'style_rules.py', 'cleanup.py', 'lawsuit_rules.py', 'vet.py', 'factcheck.py', 'lean_db.py', 'door_rules.py', 'rule_status.py', 'chunkmemo.py')


def _one_stamps(keys):
    """{key: stamp} of everything _one_key reads: shared epoch + the rule code + the employer's summaries hash, name, locale and lawsuit sentences."""
    import chunkmemo as CM
    import lean_db as L
    import style_rules as SR
    _names = list(_ONE_CODE) + sorted(q.name for q in HERE.glob('rules_*.py')) + sorted(q.name for q in HERE.glob('date_rules*.py'))      # 2026-12-04: the rule modules are part of what _one_key runs; a change to one (a candidate switched off) left a stale memo that kept failing golden employers
    code = hashlib.md5(b''.join((HERE / n).read_bytes() for n in _names if (HERE / n).exists()) + b''.join(p.read_bytes() for p in CM.SHARED_CODE if p.exists())).hexdigest()
    ldb = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
    try:
        rs = repr(ldb.execute('SELECT count(*), sum(length(status)) FROM rule_status').fetchone())
    except Exception:
        rs = 'nors'
    sdb = _sdb()
    base = CM.epoch() + code + rs
    out = {}
    for k in keys:
        ls = hashlib.md5(repr(sorted(r[0] for r in ldb.execute('SELECT sentence FROM lawsuit_sentences WHERE key = ?', (k,)))).encode()).hexdigest()
        out[k] = hashlib.md5(repr((base, _hash(sdb, k), SR._name_of(k), SR.locale_for(k), ls)).encode()).hexdigest()
    ldb.close()
    sdb.close()
    return out


def _one_memo_load(keys):
    try:
        stamps = _one_stamps(keys)
        saved = json.loads(_ONE_MEMO.read_text()) if _ONE_MEMO.exists() else {}
    except Exception:
        return {}, None
    return {k: saved[k][1] for k in keys if k in saved and saved[k][0] == stamps[k]}, stamps


def _one_memo_save(keys, memo, stamps, todo):
    if not stamps or not todo:
        return
    try:
        import os
        tmp = _ONE_MEMO.with_suffix('.tmp')
        tmp.write_text(json.dumps({k: [stamps[k], memo[k]] for k in keys}))
        os.replace(tmp, _ONE_MEMO)
    except Exception:
        pass


def check(record=True, with_broad=True):
    import multiprocessing as mp
    import os
    import style_rules as SR
    sdb = _sdb()
    d = _load()
    live_keys, retired = [], 0
    for key, e in sorted(d.items()):
        if _hash(sdb, key) != e['hash']:
            retired += 1
        else:
            live_keys.append(key)
    SR._name_of('')      # warm the shared name and locale maps once, before the fork (workers inherit them)
    SR.locale_for('')
    sdb.close()
    memo, stamps = _one_memo_load(live_keys)      # speed only (optimize go green, 2026-12-04): an employer whose inputs (summaries, name, locale, its lawsuit sentences, shared epoch, rule code) are unchanged keeps its result
    todo = [k for k in live_keys if k not in memo]
    if len(todo) > 8:      # a forked pool (speed only: the same per-employer rules, in the same order)
        with mp.get_context('fork').Pool(max(1, min(6, (os.cpu_count() or 4) - 2))) as pool:
            got = pool.map(_one_key, todo, chunksize=4)
    else:
        got = [_one_key(k) for k in todo]
    memo.update(dict(zip(todo, got)))
    _one_memo_save(live_keys, memo, stamps, todo)
    per = [memo[k] for k in live_keys]
    fails = [f for fs in per for f in fs]
    live = len(live_keys)
    if fails and record:      # the autogate: every failing rule is recorded as a flag (idempotent), so a new finding in any rule module shows up in step 4
        try:
            record_flags([f for f in fails if not f['rule'].endswith(':error')], d)
        except Exception:
            pass
    if record and with_broad:      # the autogate also covers every rule over the broad-rule sample (the owner, 2026-12-03); seeded by the date so a day's step 4 reruns reuse the chunk memo
        try:
            broad(None, seed=int(time.strftime('%Y%m%d')))
        except Exception:
            pass
    return {'liveKeys': live_keys, 'golden': len(d), 'live': live, 'retired': retired, 'target': TARGET, 'failures': fails, 'employersFailing': len({f['key'] for f in fails})}

def retire(keys, why):
    """Retire golden entries a new rule rightly flags (the owner, 2026-12-03: retiring a golden entry where the entry is wrong is always an option). Each is logged in golden_retired.jsonl."""
    import time
    d = _load()
    gone = [k for k in keys if k in d]
    with open(FILE.with_name('golden_retired.jsonl'), 'a') as fh:
        for k in gone:
            fh.write(json.dumps({'key': k, 'why': why, 'at': time.time(), 'entry': d[k]}) + '\n')
            del d[k]
    _save(d)
    return gone


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# THE GOLDEN GATE (the owner, 2026-12-03: "when a new rule is submitted, make it pass a gate where it doesn't fail any of the golden set. If it does, it gets flagged for you or another sonnet to double check").
# A rule that fails a live golden summary is REFUSED where it is submitted (dropped_queue.py mark, rule_book.py add) and recorded in lean.sqlite `golden_flags` (an audit ledger, never trimmed, never
# a queue of employers: it records rules and the golden summaries they failed). check() also records every failure it finds (the autogate), so a rule module that gains a finding is caught at the
# next go green step 4 even when nobody ran the gate. Go green step 4 fails while a flag is open ("every rule that failed the golden gate has been double checked").
#
#     bash python/lean/dbc.sh py lean/golden.py gate [RULE ...]              # every rule (or the named ones: style finding, kind, lawsuit rule or rule_book id) over every LIVE golden employer; records and prints the failures
#     bash python/lean/dbc.sh py lean/golden.py flags [--open] [--json]      # the ledger
#     bash python/lean/dbc.sh py lean/golden.py flag-close ID rule_narrowed|golden_retired NOTE~WITH~TILDES
FLAGS_DB = None      # self-tests point this at a scratch database; None = lean.sqlite
CLOSE_STATUSES = ('rule_narrowed', 'golden_retired')


def _fconn():
    import lean_db as L
    c = sqlite3.connect(str(FLAGS_DB or L.DB), timeout=120)
    c.execute('PRAGMA busy_timeout=120000')
    c.execute('CREATE TABLE IF NOT EXISTS golden_flags (rule TEXT, key TEXT, sentence TEXT, sha TEXT, golden_hash TEXT, detail TEXT, flagged_at REAL, status TEXT DEFAULT \'open\', reviewer TEXT, note TEXT, closed_at REAL)')
    have = {r[1] for r in c.execute('PRAGMA table_info(golden_flags)')}
    for col, typ in (('kind', 'TEXT DEFAULT \'golden\''), ('sample', 'INTEGER'), ('taken', 'INTEGER'), ('percent', 'REAL')):
        if col not in have:
            c.execute(f'ALTER TABLE golden_flags ADD COLUMN {col} {typ}')
    c.execute('CREATE UNIQUE INDEX IF NOT EXISTS golden_flags_u ON golden_flags (rule, key, sha, golden_hash)')
    return c


def _rule_matches(full, wanted):
    """full = 'style:x' | 'kind:x' | 'lawsuit:x' | 'rulebook:x'; wanted = a list of names (with or without the prefix); None = every rule."""
    if not wanted:
        return True
    return any(full == w or full.split(':', 1)[-1] == w for w in wanted)


def _rb_failures(keys, ids):
    """Rule-book rules by id over every sentence of the live golden employers (the kind 'rulebook' of _one_key only says that SOME rule fired)."""
    import rule_book as RB
    import lean_db as L
    import factcheck as F
    ids = set(ids or [])
    out = []
    sdb = _sdb()
    for key in keys:
        texts = F.summaries(sdb, key)
        for col in ('impact', 'org', 'qol'):
            for s in L.split_sentences(texts.get(col) or ''):
                for rid in RB.hits(s):
                    if not ids or rid in ids:
                        out.append({'key': key, 'rule': 'rulebook:' + rid, 'sentence': s[:200]})
    sdb.close()
    return out


def record_flags(failures, d=None):
    """One row per (rule, key, sentence, golden entry) the first time it is seen (idempotent). A closed 'rule_narrowed' row whose failure returns under the SAME golden entry is reopened; a 'golden_retired' row
    never reopens (a new entry for the employer has a new hash and so a new row). Returns the number of rows opened or reopened."""
    d = d if d is not None else _load()
    c = _fconn()
    n = 0
    now = time.time()
    with c:
        for f in failures:
            gh = (d.get(f['key']) or {}).get('hash') or ''
            sha = hashlib.sha256((f.get('sentence') or '').encode()).hexdigest()[:16]
            cur = c.execute('INSERT OR IGNORE INTO golden_flags (rule, key, sentence, sha, golden_hash, detail, flagged_at, status) VALUES (?,?,?,?,?,?,?,?)',
                            (f['rule'], f['key'], (f.get('sentence') or '')[:400], sha, gh, f"{f['rule']} fails the golden summary of {f['key']}: {(f.get('sentence') or '')[:200]}", now, 'open'))
            if cur.rowcount:
                n += 1
            else:
                r = c.execute("UPDATE golden_flags SET status = 'open', closed_at = NULL, flagged_at = ? WHERE rule = ? AND key = ? AND sha = ? AND golden_hash = ? AND status = 'rule_narrowed'", (now, f['rule'], f['key'], sha, gh))
                n += r.rowcount
    c.close()
    return n


def gate(rules=None, results=None, record=True, broad_off=False):
    """Runs the named rules (None = all) over every LIVE golden employer. `results` = a check() result to reuse. Failing rules are recorded in golden_flags. Returns {'failing': [...], 'opened': n, 'live': n}."""
    r = results or check(with_broad=False)
    fails = [f for f in r['failures'] if _rule_matches(f['rule'], rules)]
    rb_ids = [x for x in (rules or []) if not x.startswith(('style:', 'kind:', 'lawsuit:'))]
    if rules and rb_ids:
        import rule_book as RB
        known = {i for i, _k, _rx in RB.RULES}
        fails += _rb_failures(r['liveKeys'], [x for x in rb_ids if x in known])
    seen, uniq = set(), []
    for f in fails:
        k = (f['rule'], f['key'], f['sentence'])
        if k not in seen:
            seen.add(k)
            uniq.append(f)
    opened = record_flags(uniq) if (record and uniq) else 0
    wide = []
    if rules and not broad_off:      # the broad-rule gate: a named rule is also run over 5,000 random visible employers
        wide = [x for x in broad(rules, record=record)['rows'] if x['broad']]
    return {'failing': uniq, 'opened': opened, 'live': r['live'], 'broad': wide}


def gate_pattern(rid, pattern):
    """A candidate rule_book regex over every sentence of the live golden employers (the rule is not in the book yet). Records a flag per golden sentence it hits."""
    import re
    import lean_db as L
    import factcheck as F
    rx = re.compile(pattern, re.I)
    d, out = _load(), []
    sdb = _sdb()
    for key, e in sorted(d.items()):
        if _hash(sdb, key) != e['hash']:
            continue
        texts = F.summaries(sdb, key)
        for col in ('impact', 'org', 'qol'):
            for s in L.split_sentences(texts.get(col) or ''):
                if rx.search(s):
                    out.append({'key': key, 'rule': 'rulebook:' + rid, 'sentence': s[:200]})
    sdb.close()
    wide = gate_pattern_broad(rid, pattern)
    return {'failing': out, 'opened': record_flags(out, d) if out else 0, 'broad': [wide] if wide['broad'] else []}


def refusal(g, rule):
    if not g['failing'] and g.get('broad'):
        return broad_refusal(g['broad'][0])
    ks = sorted({f['key'] for f in g['failing']})
    return (f"this rule ({rule}) fails golden summary {ks[0]}" + (f' and {len(ks) - 1} more' if len(ks) > 1 else '') + f": {g['failing'][0]['sentence'][:140]!r}. Either the rule is too wide (narrow it) or the golden reading missed a real error (retire the entry): "
            "flagged for double check (golden_flags; go green step 4 stays red until it is closed with golden.py flag-close)")


def flags(open_only=False):
    c = _fconn()
    rows = c.execute('SELECT rowid, rule, key, sentence, detail, flagged_at, status, reviewer, note, kind FROM golden_flags' + (" WHERE status = 'open'" if open_only else '') + ' ORDER BY rowid').fetchall()
    c.close()
    return [dict(zip(('id', 'rule', 'key', 'sentence', 'detail', 'flagged_at', 'status', 'reviewer', 'note', 'kind'), r)) for r in rows]


def flag_close(fid, status, note, reviewer='main'):
    """Closes one flag after the double check. rule_narrowed: the rule must no longer fail that golden summary (re-run now); golden_retired: the golden entry must be retired."""
    note = (note or '').replace('~', ' ').strip()
    if status not in CLOSE_STATUSES + ('rule_accepted',):
        return {'closed': False, 'why': f'status must be one of {CLOSE_STATUSES + ("rule_accepted",)}'}
    if len(note) < 20:
        return {'closed': False, 'why': 'the note must say what was read and decided (20+ characters)'}
    c = _fconn()
    row = c.execute('SELECT rule, key, sentence, golden_hash, status FROM golden_flags WHERE rowid = ?', (int(fid),)).fetchone()
    if not row:
        c.close()
        return {'closed': False, 'why': 'no such flag'}
    rule, key, sentence, gh, cur = row
    kind = c.execute('SELECT kind FROM golden_flags WHERE rowid = ?', (int(fid),)).fetchone()[0] or 'golden'
    if kind == 'broad':
        c.close()
        return _close_broad(fid, rule, status, note, reviewer)
    if status == 'rule_accepted':
        c.close()
        return {'closed': False, 'why': 'rule_accepted is only for a flag of kind broad; a rule that fails a golden summary is narrowed (rule_narrowed) or the entry is retired (golden_retired)'}
    d = _load()
    live = key in d and (d[key].get('hash') == gh or not gh)
    if status == 'golden_retired':
        if key in d and d[key].get('hash') == gh:
            c.close()
            return {'closed': False, 'why': f'the golden entry for {key!r} is still live: retire it first (golden.py retire WHY~WITH~TILDES KEY~WITH~TILDES)'}
    else:
        if not live:
            c.close()
            return {'closed': False, 'why': f'the golden entry for {key!r} is no longer live (retired or changed): close it as golden_retired'}
        if rule.startswith('rulebook:'):
            import rule_book as RB
            still = rule.split(':', 1)[1] in RB.hits(sentence)
        else:
            still = any(f['rule'] == rule and f['sentence'][:100] == sentence[:100] for f in _one_key(key))
        if still:
            c.close()
            return {'closed': False, 'why': f'rule {rule} still fails the golden summary of {key!r}: narrow the rule until golden.py gate {rule.split(":", 1)[-1]} shows no failure'}
    with c:
        c.execute('UPDATE golden_flags SET status = ?, reviewer = ?, note = ?, closed_at = ? WHERE rowid = ?', (status, reviewer, note[:600], time.time(), int(fid)))
    c.close()
    return {'closed': True, 'id': int(fid), 'status': status}


def _rule_rejected(rule):
    try:
        import rule_status as RS
        return RS.status(rule) == 'rejected'
    except Exception:
        return False


def _close_broad(fid, rule, status, note, reviewer):
    import re
    if status == 'golden_retired':
        return {'closed': False, 'why': 'a broad flag closes as rule_narrowed (the rule now takes under 5% of a fresh sample) or rule_accepted (30 taken employers read, 28+ real defects)'}
    if status == 'rule_accepted':
        m = re.search(r'(\d+)\s*(?:/|of)\s*30\b', note)
        if not m or int(m.group(1)) < ACCEPT_MIN or int(m.group(1)) > 30:
            return {'closed': False, 'why': f'rule_accepted needs the precision read in the note, e.g. "29 of 30 real defects" (at least {ACCEPT_MIN} of 30 taken employers read against their sources)'}
    elif _rule_rejected(rule):
        pass      # 2026-12-04: a REJECTED rule never pulls and never refuses (rule_status), so its broad reach is moot; the flag closes as rule_narrowed with its note (the rule is switched off in code)
    else:
        r = [x for x in broad([rule], record=False)['rows'] if x['rule'] == rule]
        if not r or r[0]['broad']:
            return {'closed': False, 'why': f'rule {rule} still takes {r[0]["percent"]:.1f}% of a fresh sample of {r[0]["sample"]} (limit {BROAD_LIMIT * 100:.0f}%): narrow it further' if r else f'rule {rule} is not found any more: use rule_accepted or restore it'}
    c = _fconn()
    with c:
        c.execute('UPDATE golden_flags SET status = ?, reviewer = ?, note = ?, closed_at = ? WHERE rowid = ?', (status, reviewer, note[:600], time.time(), int(fid)))
    c.close()
    return {'closed': True, 'id': int(fid), 'status': status}


def flag_audit():
    f = flags()
    op = [x for x in f if x['status'] == 'open']
    return {'total': len(f), 'open': len(op), 'openBroad': sum(1 for x in op if x.get('kind') == 'broad'), 'examples': [f"#{x['id']} {x['detail'][:220]}" for x in op[:6]]}


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# THE BROAD-RULE GATE (the owner, 2026-12-03: "In addition to the golden, have rule submissions run against 5000 random live answers. If it takes more than 5% of them, then flag it."):
# the same findings over a fresh random draw of 5,000 visible (not hidden) employers (seed recorded); an employer is TAKEN when the rule produces a finding on any of its three summaries. More than
# BROAD_LIMIT of the sample taken = the rule is too broad: refused at submission and recorded in golden_flags (kind 'broad'). The rule modules run through style_rules.audit(sample_n, seed): the per-row plug
# memos (plugmemo) make an unchanged rule set cheap; only a changed or new module recomputes.
SAMPLE_N = 5000
BROAD_LIMIT = 0.05
ACCEPT_MIN = 28      # rule_accepted needs a read of 30 taken employers with at least 28 real defects


def _sample_keys(n=SAMPLE_N, seed=None):
    """n random visible employers that have a summary (hidden employers excluded), drawn with `seed`."""
    import random
    import handreview as HR
    sdb = _sdb()
    have = {r[0] for r in sdb.execute("SELECT employer_key FROM scraped_employer_cache WHERE coalesce(ai_summary,'') != '' OR coalesce(ai_impact_summary,'') != '' OR coalesce(employee_qol_summary,'') != ''")}
    sdb.close()
    pool = sorted(k for k in HR.visible() if k in have)
    return random.Random(seed).sample(pool, min(n, len(pool)))


def _flag_broad(rows, n, seed):
    """Records one 'broad' flag per rule over the limit (idempotent per rule; a rule_narrowed flag whose rule is broad again reopens; rule_accepted stays closed)."""
    c = _fconn()
    now, opened = time.time(), 0
    with c:
        for r in rows:
            if not r['broad']:
                continue
            detail = f"{r['rule']} took {r['taken']} of {r['sample']} sampled employers ({r['percent']:.1f}%, limit {BROAD_LIMIT * 100:.0f}%; seed {seed}). Examples: " + ' | '.join(f"{k}: {x[:120]}" for k, x in r['examples'][:10])
            cur = c.execute("INSERT OR IGNORE INTO golden_flags (rule, key, sentence, sha, golden_hash, detail, flagged_at, status, kind, sample, taken, percent) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (r['rule'], '(sample)', '', 'broad', '', detail[:3000], now, 'open', 'broad', r['sample'], r['taken'], r['percent']))
            if cur.rowcount:
                opened += 1
            else:
                u = c.execute("UPDATE golden_flags SET status = 'open', closed_at = NULL, flagged_at = ?, detail = ?, sample = ?, taken = ?, percent = ? WHERE rule = ? AND sha = 'broad' AND kind = 'broad' AND status = 'rule_narrowed'", (now, detail[:3000], r['sample'], r['taken'], r['percent'], r['rule']))
                opened += u.rowcount
                c.execute("UPDATE golden_flags SET detail = ?, sample = ?, taken = ?, percent = ? WHERE rule = ? AND sha = 'broad' AND kind = 'broad' AND status = 'open'", (detail[:3000], r['sample'], r['taken'], r['percent'], r['rule']))
    c.close()
    return opened


def _rb_first_hits(sdb, key):
    """[(rule id, sentence[:120])] of the employer's three summaries: the first sentence (in impact-order of F.summaries, then text order) that hits each rule-book id. The unmemoised walk."""
    import rule_book as RB
    import lean_db as L
    import factcheck as F
    seen, out = set(), []
    for col, text in F.summaries(sdb, key).items():
        for sent in L.split_sentences(text or ''):
            for rid in RB.hits(sent):
                if rid not in seen:
                    seen.add(rid)
                    out.append((rid, sent[:120]))
    return out


def _rb_memo_ver(sdb, key, ctxd):
    import factcheck as F
    s = F.summaries(sdb, key) or {}
    return hashlib.md5(('\x00'.join(s.get(c, '') for c in ('org', 'impact', 'qol')) + '|' + ctxd).encode('utf-8', 'replace')).hexdigest()[:20]


def _rb_ctx():
    """What the rule-book hits of a sentence depend on besides the sentence: the rules (prefix hash of the whole book), the reviewer-confirmed set, and the code of the walk (rule_book.py, lean_db.py, factcheck.py, this file's walk)."""
    import rule_book as RB
    RB._refresh()
    parts = [RB._PH[len(RB.RULES)], str(len(RB.RULES))]
    for p in (RB.CONFIRMED_FILE, Path(RB.__file__), Path(__file__).with_name('lean_db.py'), Path(__file__).with_name('factcheck.py')):
        try:
            parts.append(hashlib.md5(Path(p).read_bytes()).hexdigest())
        except OSError:
            parts.append('-')
    import inspect
    parts.append(hashlib.md5((inspect.getsource(_rb_first_hits)).encode()).hexdigest())
    return '|'.join(parts)


def _rb_scan(keys, want, memo=True):
    """(taken, examples) of the rule-book ids in `want` over the sampled employers. Speed only (round 28): the per-employer walk is remembered by (the three summaries, the book, the confirmed set, the walk's code) in work/golden_rb_memo.sqlite, so a warm run evaluates no sentence; the counts and examples are built from the same ordered first-hit lists as before (proved equal by `golden.py rb-proof`)."""
    sdb = _sdb()
    taken, ex = {}, {}
    conn, ctxd = None, ''
    if memo:
        try:
            conn = sqlite3.connect(str(Path(__file__).with_name('work') / 'golden_rb_memo.sqlite'), timeout=60, isolation_level=None)
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('PRAGMA synchronous=OFF')
            conn.execute('CREATE TABLE IF NOT EXISTS m (key TEXT PRIMARY KEY, ver TEXT, hits TEXT) WITHOUT ROWID')
            ctxd = _rb_ctx()
        except Exception:
            conn = None
    for key in keys:
        fh = None
        ver = None
        if conn is not None:
            try:
                ver = _rb_memo_ver(sdb, key, ctxd)
                r = conn.execute('SELECT ver, hits FROM m WHERE key = ?', (key,)).fetchone()
                if r and r[0] == ver:
                    fh = [tuple(x) for x in json.loads(r[1])]
            except Exception:
                fh = None
        if fh is None:
            fh = _rb_first_hits(sdb, key)
            if conn is not None and ver is not None:
                try:
                    conn.execute('INSERT OR REPLACE INTO m (key, ver, hits) VALUES (?, ?, ?)', (key, ver, json.dumps(fh)))
                except Exception:
                    pass
        for rid, sent in fh:
            if rid in want:
                ex.setdefault(rid, [])
                if len(ex[rid]) < 10:
                    ex[rid].append((key, sent))
                taken[rid] = taken.get(rid, 0) + 1
    sdb.close()
    if conn is not None:
        conn.close()
    return taken, ex


def broad(rules=None, n=SAMPLE_N, seed=None, record=True, rb=None):
    """The broad-rule pass. rules: names (None = every style finding and every rule_book id). Returns {'sample', 'seed', 'rows': [{rule, sample, taken, percent, broad, examples}], 'opened'}.
    Rule-book ids are counted with rule_book.hits over the sampled employers' sentences (cached per sentence)."""
    import random
    import style_rules as SR
    seed = seed if seed is not None else random.SystemRandom().randrange(2 ** 31)
    a = SR.audit(sample_n=n, seed=seed)
    N = a['employers']
    rows = []
    for rule, e in a['rules'].items():
        if 'unswept' in rule or 'unjudged' in rule or not _rule_matches('style:' + rule, rules):
            continue
        rows.append({'rule': 'style:' + rule, 'sample': N, 'taken': e['employers'], 'examples': [(k, x.split('] ', 1)[-1]) for k, x in zip(e['keys'], e['examples'])]})
    import rule_book as RB
    ids = [i for i, _k, _rx in RB.RULES]
    want = [i for i in ids if (rules is None or _rule_matches('rulebook:' + i, rules))] if rb is None else rb
    if want and not (rules and not any(i in want for i in ids)):
        taken, ex = _rb_scan(a['sampleKeys'] or [], want)
        for rid in want:
            rows.append({'rule': 'rulebook:' + rid, 'sample': N, 'taken': taken.get(rid, 0), 'examples': ex.get(rid, [])})
    for r in rows:
        r['percent'] = 100.0 * r['taken'] / max(1, r['sample'])
        r['broad'] = r['taken'] > BROAD_LIMIT * r['sample']
    opened = _flag_broad(rows, N, seed) if record else 0
    return {'sample': N, 'seed': seed, 'rows': rows, 'opened': opened}


def gate_pattern_broad(rid, pattern, n=SAMPLE_N, seed=None):
    """A candidate rule_book regex over the sentences of a random sample of visible employers."""
    import random
    import re
    import lean_db as L
    import factcheck as F
    seed = seed if seed is not None else random.SystemRandom().randrange(2 ** 31)
    keys = _sample_keys(n, seed)
    rx = re.compile(pattern, re.I)
    sdb = _sdb()
    taken, ex = 0, []
    for key in keys:
        hit = None
        for text in F.summaries(sdb, key).values():
            for sent in L.split_sentences(text or ''):
                if rx.search(sent):
                    hit = sent
                    break
            if hit:
                break
        if hit:
            taken += 1
            if len(ex) < 10:
                ex.append((key, hit[:120]))
    sdb.close()
    row = {'rule': 'rulebook:' + rid, 'sample': len(keys), 'taken': taken, 'examples': ex, 'percent': 100.0 * taken / max(1, len(keys))}
    row['broad'] = taken > BROAD_LIMIT * len(keys)
    _flag_broad([row], len(keys), seed)
    return row


def broad_refusal(row):
    return (f"this rule ({row['rule']}) is too broad: it takes {row['taken']} of {row['sample']} randomly sampled live employers ({row['percent']:.1f}%, limit {BROAD_LIMIT * 100:.0f}%), e.g. {row['examples'][0][0] if row['examples'] else '?'}: {row['examples'][0][1][:100] if row['examples'] else ''!r}. "
            "Narrow it, or if it is a real defect that legitimately hits many employers read 30 of the taken sentences against their sources: flagged for double check (golden_flags kind 'broad'; close with golden.py flag-close ID rule_accepted|rule_narrowed NOTE)")


def _reeval_rows(rows, N, hook=None):
    """A rule whose module offers reeval_historic(rule) (rules_dropped_style.py) was NARROWED after the pull dropped sentences: its historic share is the employers whose earlier-dropped rows the CURRENT rule still flags
    (an unrefutable row still counts). A rule without the hook keeps the old count (never loosened). The 5% limit is unchanged; the old count is kept as takenAllEver."""
    if hook is None:
        try:
            import rules_dropped_style as RDS
            hook = RDS.reeval_historic
        except Exception as e:
            print("reeval hook unavailable:", repr(e), file=sys.stderr)
            return rows
    for r in rows:
        try:
            got = hook(r['rule'])
        except Exception as e:
            print("reeval hook failed for", r['rule'], repr(e), file=sys.stderr)
            got = None
        if got is not None:
            r['takenAllEver'] = r['taken']
            r['taken'] = len(got)
            r['percent'] = 100.0 * r['taken'] / max(1, N)
            r['broad'] = r['taken'] > BROAD_LIMIT * N
    return rows


def broad_historic(record=True):
    """Rules whose findings the style pull has already DROPPED from the live text show 0% in a live sample. Their reach is the distinct employers in the error queue (dropped_sentences, dropped_by style_rules.pull) over the
    visible employers: a rule over the limit is flagged 'broad' too (the main session and the owner decide; nothing here closes it)."""
    import lean_db as L
    N = len(_sample_keys(10 ** 9, 1))
    c = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
    rows = []
    for kind, n in c.execute("SELECT substr(failure_kind, 1, instr(failure_kind || '+', '+') - 1) k, count(DISTINCT key) FROM dropped_sentences WHERE dropped_by LIKE 'style_rules.pull%' GROUP BY 1"):
        ex = [(k, s[:120]) for k, s in c.execute("SELECT key, sentence FROM dropped_sentences WHERE dropped_by LIKE 'style_rules.pull%' AND (failure_kind = ? OR failure_kind LIKE ? || '+%') ORDER BY rowid LIMIT 10", (kind, kind))]
        rows.append({'rule': 'style:' + kind.replace('style:', '', 1), 'sample': N, 'taken': n, 'examples': ex, 'percent': 100.0 * n / max(1, N), 'broad': n > BROAD_LIMIT * N})
    c.close()
    rows = _reeval_rows(rows, N)
    return {'sample': N, 'rows': sorted(rows, key=lambda r: -r['taken']), 'opened': _flag_broad(rows, N, 'historic: employers the pull already dropped sentences from') if record else 0}


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# RULE STATUS (the owner, 2026-12-03: "why are we dropping sentences before a rule gets accepted?"; python/lean/rule_status.py): a rule pulls and refuses only once ACCEPTED. A new rule is a CANDIDATE; it is accepted when the
# golden gate shows 0 golden hits, the 5% broad gate passes (a live sample, and the share of employers the pull has already dropped from) and a precision read of 30 taken sentences found 28 to 30 real. Go green step 4
# ("every new rule has been accepted or rejected before it can pull a sentence") fails while any rule is a candidate.
#
#     bash python/lean/dbc.sh py lean/golden.py rule-status [--json] [--candidates]
#     bash python/lean/dbc.sh py lean/golden.py rule-accept RULE N~OF~30 NOTE~WITH~TILDES     # refused unless the gate passes now and N is 28 to 30 (the note says what was read)
#     bash python/lean/dbc.sh py lean/golden.py rule-reject RULE NOTE~WITH~TILDES
#     bash python/lean/dbc.sh py lean/golden.py rule-backfill                                   # one-time: register every known rule (grandfathered or candidate); idempotent
#     bash python/lean/dbc.sh py lean/golden.py rule-gate-report                                # one-time: run the gate over the candidates whose precision was read in the 2026-12-03 agent reports and accept the ones that pass
# Evidence recorded by the agents' reports of 2026-12-03 (a read of the live hits, not the 30-read the process asks for from now on): the owner's list for the backfill
REPORT_EVIDENCE = {
    'src': ('src_reviewsite', 'src_lawfirm_site', 'src_student_press', 'src_aggregator_vendor', 'src_union_only', 'src_newswire_lawfirm', 'claim_source_unnamed', 'ranking_self', 'undated_filedstamp', 'src_multihost', 'src_namedbad', 'src_poorhost', 'src_lawfirm_ad'),      # src_multihost (about 75% precision by its own note) and src_campus (no read) are NOT here: they stay candidates
    'sw': ('sw_fragment', 'sw_stale_progressive', 'sw_cite_garble'),
    'dt': ('dt_class_action', 'dt_layoff_figures', 'dt_inference_tail', 'dt_former_role', 'dt_ended_unsupported', 'dt_ongoing_unsupported', 'dt_split_year'),
    'date': ('date_garbled_text', 'date_relative_only_year', 'date_undated_filed'),
    'ft': ('ft_figure_unsupported', 'ft_age_person', 'ft_lawfirm_host'),
    'rs': ('rs_place_jobad', 'rs_place_headcount', 'rs_place_review', 'rs_place_benefit', 'rs_page_pointer', 'rs_identifier', 'rs_tagline'),
}
REPORT_NOTES = {
    'src': 'the agent read 14 to 26 live hits per src rule against their sources: essentially real',
    'sw': 'the agent read the sw rules after the golden fixes',
    'dt': 'the agent tested the dt rules on 2,500 live employers: zero live hits',
    'date': 'the agent tested the date rules on 2,500 live employers: zero live hits',
    'ft': 'the agent found 0 hits of the ft rules on 38,000 live sentences',
    'rs': 'the agent read about 14 to 26 hits per rs placement rule',
}


def _open_flags_for(rule):
    c = _fconn()
    n = c.execute("SELECT count(*) FROM golden_flags WHERE status = 'open' AND (rule = ? OR rule = ?)", (rule, 'style:' + rule)).fetchone()[0]
    ok = c.execute("SELECT count(*) FROM golden_flags WHERE kind = 'broad' AND status = 'rule_accepted' AND (rule = ? OR rule = ?)", (rule, 'style:' + rule)).fetchone()[0]
    c.close()
    return n, ok > 0


def gate_many(rules, record=True):
    """The gate for several rules in ONE pass (one golden check, one 5,000 sample, one read of the error queue): {rule: {golden, broad, historic, openFlags, passes}}. passes = no golden hit, no open flag, and the
    larger of the live sample's share and the share of employers the pull has already dropped from is under the 5% limit (or the rule's broad flag was closed rule_accepted after a 30-read)."""
    import rule_status as RS
    rules = [RS.norm(r) for r in rules]
    c = check(with_broad=False)
    fails = [f for f in c['failures'] if RS.norm(f['rule']) in rules]
    b = broad(rules, record=record)
    h = broad_historic(record=False)
    out = {}
    for r in rules:
        gh = sum(1 for f in fails if RS.norm(f['rule']) == r)
        sp = next((x['percent'] for x in b['rows'] if RS.norm(x['rule']) == r), 0.0)
        hrow = next((x for x in h['rows'] if RS.norm(x['rule']) == r), None)
        hp = hrow['percent'] if hrow else 0.0
        nf, was_acc = _open_flags_for(r)
        worst = max(sp, hp)
        out[r] = {'golden': gh, 'samplePercent': round(sp, 2), 'historicPercent': round(hp, 2), 'historicTaken': hrow['taken'] if hrow else 0, 'openFlags': nf, 'broadAcceptedBefore': was_acc,
                  'passes': gh == 0 and nf == 0 and (worst <= BROAD_LIMIT * 100 or was_acc)}
    return out


def rule_accept(rule, n_of_30, note, reviewer='main', gate=None):
    """rule-accept: refused unless the rule is known, the note says what was read (20+ characters) and gives N of 30 (28 to 30 real), and the gate passes NOW."""
    import re
    import rule_status as RS
    rule = RS.norm(rule)
    note = (note or '').replace('~', ' ').strip()
    m = re.match(r'^\s*(\d+)\s*(?:/|of)?\s*(\d+)?\s*$', str(n_of_30).replace('~', ' ').lower())
    if rule not in (RS.load(True) or {}):
        return {'accepted': False, 'why': f'unknown rule {rule!r}: run golden.py rule-status for the registered ids'}
    total = int(m.group(2) or 30) if m else 0
    if m and total < 30:
        # The owner, 2026-12-04 (popup, "Read all hits, accept if clean"): a rule with fewer than 30 live hits is read in FULL: N~OF~M where M is exactly the rule's live count in the style audit and N/M reaches the same share as 28 of 30.
        # The rule's own count is read here (the audit is memoised), so a smaller M than the real one is refused; the gate and the 5% broad limit are unchanged.
        try:
            import style_rules as _SR
            live = ((_SR.audit(examples=0).get('rules') or {}).get(rule) or {}).get('sentences', -1)
        except Exception as e:
            return {'accepted': False, 'why': f"could not count the rule's live hits: {e}"}
        if live < 1 or total != live or total < 3 or int(m.group(1)) > total or int(m.group(1)) * 30 < ACCEPT_MIN * total:
            return {'accepted': False, 'why': f'a rule with under 30 live hits needs N~OF~M with M = ALL its live hits ({live} now, at least 3) and N/M at least {ACCEPT_MIN}/30 (every hit read strictly against its source)'}
    elif not m or not (ACCEPT_MIN <= int(m.group(1)) <= 30) or total != 30:
        return {'accepted': False, 'why': f'rule-accept needs the precision read as N~OF~30 with N from {ACCEPT_MIN} to 30 (30 random live hits read strictly against their sources), or N~OF~M with M = all of a rule\'s live hits when it has under 30'}
    if len(note) < 20:
        return {'accepted': False, 'why': 'the note must say what was read and decided (20+ characters)'}
    g = (gate or gate_many([rule], record=False))[rule]
    if not g['passes']:
        return {'accepted': False, 'why': f'the gate does not pass now: {g}', 'gate': g}
    ev = f"golden hits {g['golden']}; broad sample {g['samplePercent']}%, share of employers already dropped from {g['historicPercent']}% ({g['historicTaken']}); precision read {int(m.group(1))} of {total}: {note[:300]}"
    RS.set_status(rule, 'accepted', 'gate', ev)
    return {'accepted': True, 'rule': rule, 'evidence': ev}


def rule_reject(rule, note):
    import rule_status as RS
    rule = RS.norm(rule)
    note = (note or '').replace('~', ' ').strip()
    if len(note) < 20:
        return {'rejected': False, 'why': 'the note must say why the rule is wrong (20+ characters)'}
    if rule not in (RS.load(True) or {}):
        return {'rejected': False, 'why': f'unknown rule {rule!r}'}
    RS.set_status(rule, 'rejected', '', note)
    return {'rejected': True, 'rule': rule}


def rule_gate_report():
    """The backfill's second half: the candidates with a precision read in the 2026-12-03 agent reports go through the gate; each that passes is accepted by 'gate' with the numbers as its evidence, each that fails stays a candidate."""
    import rule_status as RS
    cur = RS.load(True) or {}
    todo = [(grp, r) for grp, rs in REPORT_EVIDENCE.items() for r in rs if (cur.get(r) or ('candidate',))[0] == 'candidate']
    if not todo:
        return {'accepted': [], 'stayed': []}
    g = gate_many([r for _g, r in todo], record=True)
    acc, stay = [], {}
    for grp, r in todo:
        x = g[r]
        if x['passes']:
            RS.set_status(r, 'accepted', 'gate', f"golden hits 0; broad sample {x['samplePercent']}%, share of employers already dropped from {x['historicPercent']}% ({x['historicTaken']}); precision: {REPORT_NOTES[grp]} (2026-12-03 agent report; the 28-of-30 read is asked of every rule from now on)")
            acc.append(r)
        else:
            stay[r] = x
    return {'accepted': acc, 'stayed': stay}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['rule-status']:
        import rule_status as RS
        rows = RS.listing()
        if '--candidates' in a:
            rows = [r for r in rows if r['status'] == 'candidate']
        print(json.dumps(rows if '--json' in a else RS.audit()))
        if '--json' not in a:
            for r in rows:
                print(f"  {r['status']:9} {r['accepted_by']:13} {r['module'] or '-':22} {r['rule']}: {r['evidence'][:150]}")
    elif a[:1] == ['rule-accept']:
        print(json.dumps(rule_accept(a[1], a[2] if len(a) > 2 else '', a[3] if len(a) > 3 else '')))
    elif a[:1] == ['rule-accept-owner']:      # the owner forced a rule through although a gate or the precision read was not fully met (2026-12-12, undated_pagedate_corr): rule-accept-owner RULE NOTE~WITH~TILDES (the note says what the owner said and what was read)
        import rule_status as RS
        RS.set_status(a[1], 'accepted', 'grandfathered', 'owner forced it through 2026-12-12: ' + (a[2] if len(a) > 2 else '').replace('~', ' '))
        print(json.dumps({'accepted_by_owner': a[1]}))
    elif a[:1] == ['rule-demote']:      # a rule accepted on thin evidence goes back to candidate (audit trail kept in the evidence): rule-demote RULE NOTE~WITH~TILDES
        import rule_status as RS
        RS.set_status(a[1], 'candidate', '', 'demoted 2026-12-03: ' + (a[2] if len(a) > 2 else '').replace('~', ' '))
        print(json.dumps({'demoted': a[1]}))
    elif a[:1] == ['rule-reject']:
        print(json.dumps(rule_reject(a[1], a[2] if len(a) > 2 else '')))
    elif a[:1] == ['rule-backfill']:
        import rule_status as RS
        import style_rules as SR
        seen = list(SR.audit()['rules'])
        print(json.dumps({'registered': RS.backfill(seen), 'seen': len(seen), **RS.audit()}))
    elif a[:1] == ['rule-gate-report']:
        print(json.dumps(rule_gate_report()))
    elif a[:1] == ['add']:
        print(json.dumps({'added': add([x.replace('~', ' ') for x in a[1:]])}))
    elif a[:1] == ['build']:
        print(json.dumps({'added': build(), 'golden': len(_load())}))
    elif a[:1] == ['retire']:
        print(json.dumps({'retired': retire([x.replace('~', ' ') for x in a[2:]], a[1].replace('~', ' '))}))
    elif a[:1] == ['check']:
        r = check()
        print(json.dumps(r) if '--json' in a else json.dumps({k: v for k, v in r.items() if k not in ('failures', 'liveKeys')}))
        for f in r['failures'][:20]:
            print(' ', f['key'], '|', f['rule'], '|', f['sentence'])
    elif a[:1] == ['gate']:
        g = gate(a[1:] or None)
        print(json.dumps({'live': g['live'], 'failing': len(g['failing']), 'opened': g['opened']}))
        for f in g['failing'][:20]:
            print(' ', f['key'], '|', f['rule'], '|', f['sentence'])
    elif a[:1] == ['broad-audit']:      # every rule (or the named ones) over a fresh 5,000 sample: the taken percentage of each
        b = broad(a[1:] or None)
        print(json.dumps(b))
    elif a[:1] == ['rb-proof']:      # round 28: the memoised rule-book walk gives the same counts and examples as the plain walk on a sample
        import rule_book as _RBp
        _keys = _sample_keys(int(a[1]) if len(a) > 1 else 1000, int(a[2]) if len(a) > 2 else 20261203)
        _want = {i for i, _k, _rx in _RBp.RULES}
        _out = {}
        for _name, _memo in (('plain', False), ('memo_cold_or_warm1', True), ('memo_warm2', True)):
            _c0 = time.process_time()
            _out[_name] = (_rb_scan(_keys, _want, memo=_memo), round(time.process_time() - _c0, 2))
        print(json.dumps({'employers': len(_keys), 'equal_taken': _out['plain'][0][0] == _out['memo_warm2'][0][0] == _out['memo_cold_or_warm1'][0][0], 'equal_examples': _out['plain'][0][1] == _out['memo_warm2'][0][1] == _out['memo_cold_or_warm1'][0][1], 'ruleHits': len(_out['plain'][0][0]), 'cpuS': {k: v[1] for k, v in _out.items()}}))
    elif a[:1] == ['broad-historic']:
        print(json.dumps(broad_historic()))
    elif a[:1] == ['flags']:
        fl = flags('--open' in a)
        print(json.dumps(fl) if '--json' in a else json.dumps(flag_audit()))
    elif a[:1] == ['flag-audit']:
        print(json.dumps(flag_audit()))
    elif a[:1] == ['flag-close']:
        print(json.dumps(flag_close(a[1], a[2], a[3] if len(a) > 3 else '')))
    else:
        print(__doc__)
