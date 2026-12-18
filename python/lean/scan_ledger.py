"""The summary scan ledger (the owner, 2026-11-22: "an assert that you've personally looked at each summary 100x ... keep track of how many times you checked a summary, and what you checked").

    scan_ledger.py record-chunk CHUNK.json PASS_ID A|B [LENS,...]   # a Haiku reader read these employers (every lens of its pass, or the named ones): one check per (employer, lens, pass)
    scan_ledger.py record-rules RUN_ID                               # a go green run audited every visible summary with every code rule of scan_lenses.json: one check per (rule, run)
    scan_ledger.py status [--json]                                   # counts: min / median checks per visible employer, lens coverage
    scan_ledger.py audit [--json]                                    # what go green's scan-ledger step reads
A check is honest only when a reader or rule really covered the summary; chunk files are the files the readers were given (their `key` lists say who was read).
An employer's total = distinct (kind, lens, pass) rows of its own + the distinct (rule, run) pairs of the global rule runs. Required: TOTAL_MIN 100 in all, AGENT_MIN 45 of them by readers (five passes over nine lenses).
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
DB = HERE / 'scan_ledger.sqlite'
CATALOG = HERE / 'scan_lenses.json'
TOTAL_MIN = 100
AGENT_MIN = 45
LENS_PASSES_MIN = 3
CLASS_MIN = 1     # an error class the readers found this many times needs a go green rule / rewrite (scan_classes.json) or a stated reason      # every reader lens covers every employer in at least this many passes


def catalog():
    return json.loads(CATALOG.read_text())


def con():
    c = sqlite3.connect(str(DB), timeout=60)
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('CREATE TABLE IF NOT EXISTS checks (key TEXT, kind TEXT, lens TEXT, pass_id TEXT, at REAL, PRIMARY KEY (key, kind, lens, pass_id))')
    c.execute('CREATE TABLE IF NOT EXISTS rule_runs (run_id TEXT, rule TEXT, at REAL, PRIMARY KEY (run_id, rule))')
    c.execute('CREATE INDEX IF NOT EXISTS checks_kind ON checks(kind, lens)')
    c.execute('CREATE TABLE IF NOT EXISTS findings (pass_id TEXT, chunk TEXT, key TEXT, field TEXT, cls TEXT, severity INTEGER, fix TEXT, quote TEXT, why TEXT, PRIMARY KEY (pass_id, chunk, key, field, cls, quote))')
    c.execute('CREATE INDEX IF NOT EXISTS findings_cls ON findings(cls)')
    return c


def lenses_of(kind):
    return list(catalog()['agent_lenses_' + kind])


def record_chunk(path, pass_id, kind, only=None):
    items = json.loads(Path(path).read_text())
    keys = sorted({x['key'] for x in items if isinstance(x, dict) and x.get('key')})
    ls = only or lenses_of(kind)
    c = con()
    now = time.time()
    c.executemany('INSERT OR IGNORE INTO checks VALUES (?,?,?,?,?)', [(k, 'agent' + kind, l, pass_id, now) for k in keys for l in ls])
    c.commit()
    return len(keys), len(ls)


def ingest_findings(src, out, pass_id, kind):
    """Stores what the reader of one chunk found (its out file): pass A findings carry key/field/quote; pass B issues point at an item index of the chunk file (its sentence and key)."""
    try:
        items = json.loads(Path(src).read_text())
        found = json.loads(Path(out).read_text())
    except Exception:
        return 0
    rows = []
    for x in found if isinstance(found, list) else []:
        if kind == 'A':
            key, field, quote = x.get('key'), x.get('field'), str(x.get('quote') or '')[:200]
        else:
            i = x.get('i')
            it = items[i] if isinstance(i, int) and 0 <= i < len(items) else None
            if not it:
                continue
            key, field, quote = it.get('key'), it.get('field'), str(it.get('sentence') or '')[:200]
        rows.append((pass_id, Path(src).stem, key, field, str(x.get('cls') or 'other'), int(x.get('severity') or 1), str(x.get('fix') or ''), quote, str(x.get('why') or '')[:300]))
    c = con()
    c.executemany('INSERT OR IGNORE INTO findings VALUES (?,?,?,?,?,?,?,?,?)', rows)
    c.commit()
    return len(rows)


def class_map():
    try:
        return json.loads((HERE / 'scan_classes.json').read_text())
    except Exception:
        return {}


def mapped(cm, cls):
    """The rule or reason that covers an error class: its own entry, else the first family pattern of scan_classes.json (_patterns) that matches its name."""
    e = cm.get(cls)
    if e and (e.get('rule') or e.get('reason')):
        return e.get('rule') or e.get('reason')
    import re
    for pat, kind, text in cm.get('_patterns', []):
        if re.search(pat, cls):
            return text
    return None


SWEEP_QUERIES = {      # the sweeps' own findings, one class per kind of failure (the owner, 2026-11-28: every kind of failure a double-checking reader finds needs a RULE that catches it, N = 1). The class names are the keys of scan_classes.json.
    'sweep:negative_no_source': ('negsweep_found', 'negative = 1 AND has_source = 0'),
    'sweep:negative_no_date': ('negsweep_found', "negative = 1 AND date_state = 'missing'"),
    'sweep:opening_not_what_it_does': ('opensweep_found', 'does = 0'),
    'sweep:personal_detail': ('fixsweep_found', "kind = 'personal' AND verdict = 'yes'"),
    'sweep:wrong_entity': ('fixsweep_found', "kind = 'entity' AND verdict = 'yes'"),
    'sweep:stale_present_tense': ('fixsweep_found', "kind = 'stale' AND verdict = 'yes'"),
}


def sweep_counts():
    """{class: n} of what the sweep readers found (their tables in lean.sqlite) plus every kind the error sweep logged ('errsweep:<kind>')."""
    out = {}
    try:
        import lean_db as _L
        lc = _L.connect()
        for cls, (table, where) in SWEEP_QUERIES.items():
            try:
                n = lc.execute(f'SELECT COUNT(*) FROM {table} WHERE {where}').fetchone()[0]
            except Exception:
                n = 0
            if n:
                out[cls] = n
        try:
            for kind, n in lc.execute('SELECT kind, COUNT(*) FROM errsweep_found GROUP BY kind'):
                out['errsweep:' + str(kind)] = n
        except Exception:
            pass
    except Exception:
        pass
    return out


def rule_of(cm, cls):
    """What covers a class. A sweep class (sweep:) needs a RULE entry, a stated reason alone is not enough (the owner, 2026-11-28); the error sweep's kinds (errsweep:) and the older classes keep the rule-or-reason rule (a reason is for a class with no countable signal)."""
    e = cm.get(cls)
    if cls.startswith('sweep:'):
        return (e or {}).get('rule')
    return mapped(cm, cls)


def class_counts():
    c = con()
    return {cls: (n, len(set())) for cls, n in c.execute('SELECT cls, COUNT(*) FROM findings GROUP BY cls')}


def record_dir(scan_dir, a_pass, b_pass, outname='out'):
    """Records every finished chunk (an output file in scan_dir/out whose input chunk exists) of pass A (a_pass) and B (b_pass); returns (chunks, employers-lens rows added)."""
    d = Path(scan_dir)
    n = 0
    for out in sorted((d / outname).glob('[AB]_*.json')):
        kind = out.name[0]
        src = d / kind / out.name
        if src.exists():
            record_chunk(str(src), a_pass if kind == 'A' else b_pass, kind)
            ingest_findings(str(src), str(out), a_pass if kind == 'A' else b_pass, kind)
            n += 1
    return n


def record_rules(run_id):
    c = con()
    now = time.time()
    c.executemany('INSERT OR IGNORE INTO rule_runs VALUES (?,?,?)', [(run_id, r, now) for r in catalog()['code_rules']])
    c.commit()
    return len(catalog()['code_rules'])


def audit():
    import lean_db as L
    vis = sorted(L.visible_grades())
    c = con()
    rule_n = c.execute('SELECT COUNT(*) FROM rule_runs').fetchone()[0]
    per = {}
    for k, kind, n in c.execute('SELECT key, kind, COUNT(*) FROM checks GROUP BY key, kind'):
        per.setdefault(k, {})[kind] = n
    lens_pass = {}
    for k, kind, l, n in c.execute('SELECT key, kind, lens, COUNT(*) FROM checks WHERE kind=\'agentA\' GROUP BY key, kind, lens'):
        lens_pass.setdefault(k, {})[l] = n
    cat = catalog()
    nolens = [k for kind in ('A', 'B') for k, v in cat['agent_lenses_' + kind].items() if not v.get('rule')]
    totals, agent, short_total, short_agent, short_lens = [], [], [], [], []
    for k in vis:
        a = sum(per.get(k, {}).values())
        t = a + rule_n
        totals.append(t)
        agent.append(a)
        if t < TOTAL_MIN:
            short_total.append(k)
        if a < AGENT_MIN:
            short_agent.append(k)
        lp = lens_pass.get(k, {})
        if any(lp.get(l, 0) < LENS_PASSES_MIN for l in lenses_of('A')):
            short_lens.append(k)
    totals.sort()
    cm = class_map()
    cc = {cls: n for cls, n in c.execute('SELECT cls, COUNT(*) FROM findings GROUP BY cls')}
    cc.update(sweep_counts())
    unmapped = sorted([f'{k} ({n})' for k, n in cc.items() if n >= CLASS_MIN and not rule_of(cm, k)], key=lambda x: -int(x.rsplit('(', 1)[1][:-1]))
    return {'findingClasses': len(cc), 'findings': sum(cc.values()), 'unmappedClasses': unmapped, 'employers': len(vis), 'ruleChecks': rule_n, 'minTotal': totals[0] if totals else 0, 'medianTotal': totals[len(totals) // 2] if totals else 0,
            'belowTotal': len(short_total), 'belowAgent': len(short_agent), 'belowLensPasses': len(short_lens), 'lensesWithoutRule': nolens,
            'examples': [f'{k}: {sum(per.get(k, {}).values())} reader checks + {rule_n} rule checks' for k in short_total[:6]],
            'required': {'total': TOTAL_MIN, 'agent': AGENT_MIN, 'lensPasses': LENS_PASSES_MIN}}


FLAG_DDL = 'CREATE TABLE IF NOT EXISTS flag_exemptions (key TEXT NOT NULL, sentence TEXT NOT NULL, reason TEXT NOT NULL, at REAL, PRIMARY KEY (key, sentence))'


def _norm(sn):
    import re as _re
    return _re.sub(r'\s+', ' ', _re.sub(r'\s*\[[\d,;\s–-]+\]', '', sn or '')).strip().lower()


def flagged_sentences():
    """{(key, norm-sentence): (field, sentence, reviewer)}: every sentence an AUTOMATED reviewer marked as a problem, for the two reviewers the owner named (2026-11-28): the negative-sentence sweep (no source / no date) and the lawsuit Haiku reviewers (a failed check)."""
    import lean_db as _L
    lc = _L.connect()
    out = {}

    def put(key, field, sent, who):
        if key and sent:
            out.setdefault((key, _norm(sent)[:160]), (field, sent, who))
    # The owner, 2026-11-29 ("upping the threshold for the reviewers to only catch information that is WRONG vs omissions or minor grammar errors" / "yeah change the sweep's definition"): the negative-sentence
    # sweep records only OMISSIONS (no named source, no date); an omission is the owner's own attribution / date rules' job (style_rules: the mechanical pulls, step 5 "negative sentences state a year", "name
    # their source"), never a reviewer finding that needs a rule or an exemption. The sweep's rows therefore no longer count as flagged problems; the lawsuit reviewers below judge correctness and stay.
    for key, field, sent, kind in lc.execute('SELECT key, field, sentence, kind FROM lawsuit_failures'):      # the lawsuit Haiku reviewers' failing sentences (lawsuit_haiku.py record_failure)
        put(key, field, sent, 'lawsuit:' + str(kind))
    return out


FLAG_CAUGHT_DDL = 'CREATE TABLE IF NOT EXISTS flag_caught (key TEXT NOT NULL, ns TEXT NOT NULL, by TEXT NOT NULL, at REAL, PRIMARY KEY (key, ns))'
STYLE_BUDGET_S = 100.0      # seconds of style_rules work per audit run (the results are remembered in flag_caught, so repeated runs converge)


def _norm_text(t):
    import re as _re
    return _re.sub(r'\s+', ' ', _re.sub(r'\s*\[[\d,;\s–-]+\]', '', t or '')).strip().lower()


def flagged_audit(limit_examples=12):
    """The step 4 rule (the owner, 2026-11-28): every sentence an automated reviewer marked as a problem has either been EXEMPTED (flag_exemptions, with a reason) or a RULE now catches that type of failure (a rule-book rule or a style_rules finding on that very sentence), so the step 5 pull and the vet gate act on it. A flagged sentence no longer in the summaries was rewritten or dropped: it passes. A sentence not yet tested for lack of time (the style_rules stage works through them in budgeted runs) counts as uncaught until tested."""
    import sqlite3 as _sq
    import lean_db as _L
    import style_rules as SR
    import rule_book as RB
    t0 = time.time()
    flagged = flagged_sentences()
    by_key = {}
    for (key, ns), v in flagged.items():
        by_key.setdefault(key, []).append((ns, v))
    c = con()
    c.execute(FLAG_DDL)
    c.execute(FLAG_CAUGHT_DDL)
    exempt = {(k, _norm(sn)[:160]) for k, sn in c.execute('SELECT key, sentence FROM flag_exemptions')}
    caught_before = {(k, ns) for k, ns in c.execute('SELECT key, ns FROM flag_caught')}
    cur = {}
    for key, i, o, q in _L.connect().execute('SELECT key, impact_summary, org_summary, qol_summary FROM answers'):      # the compact copy of the three summaries (the server database's employer table holds huge blobs per row)
        if key in by_key:
            cur[key] = {'org': o or '', 'impact': i or '', 'qol': q or ''}
    present = exempted = by_book = by_style = 0
    uncaught, pending_style, full_uncaught = [], {}, []
    for key, items in by_key.items():
        texts = cur.get(key)
        if not texts:
            continue
        blob = ' || '.join(_norm_text(texts[f]) for f in ('org', 'impact', 'qol'))
        for ns, v in items:
            core = _norm_text(v[1])[:160]
            if len(core) < 25 or core not in blob:
                continue
            present += 1
            if (key, ns) in exempt:
                exempted += 1
                continue
            if (key, ns) in caught_before:
                by_style += 1
                continue
            if RB.hits(v[1]):      # the same function the submission gate (cleanup.fix_problems / vet.admit) applies to a new sentence
                by_book += 1
                continue
            pending_style.setdefault(key, []).append((ns, v))
    new_rows = []
    # Speed only (the owner, 2026-12-03): an employer's style findings are remembered (as the normalised sentences they hit) while its summaries, the style code and the shared inputs (chunkmemo.epoch) are unchanged.
    import hashlib as _hl
    import chunkmemo as _CM
    try:      # speed only (optimize go green, 2026-12-03): the style code is what findings / locale_for / sources_of / _name_of reach in style_rules.py and the rule modules (codesig.deep), plus review_dates.py whole (the same key as the style audit's), so an edit to the pull or a selftest no longer re-runs every employer; any failure keeps the whole file
        import codesig as _CS
        _sig = _CS.deep(str(HERE / 'style_rules.py'), ['findings', 'locale_for', 'sources_of', '_name_of'], 'scan_ledger_style')
        _style_code = Path(_sig).read_bytes() if _sig else (HERE / 'style_rules.py').read_bytes()
    except Exception:
        _style_code = (HERE / 'style_rules.py').read_bytes()
    _code = _hl.sha1(_style_code + Path(__file__).read_bytes()).hexdigest()[:10] + _CM.epoch()
    c.execute('CREATE TABLE IF NOT EXISTS style_memo (key TEXT PRIMARY KEY, h TEXT, hits TEXT)')
    memo = {k: (h, hs) for k, h, hs in c.execute('SELECT key, h, hits FROM style_memo')}
    for key, items in pending_style.items():
        texts = cur[key]
        style = None
        _h = _hl.sha1((_code + json.dumps(texts, sort_keys=True)).encode()).hexdigest()
        if key in memo and memo[key][0] == _h:
            style = {'memo': [(0, h_) for h_ in json.loads(memo[key][1])]}
        elif time.time() - t0 < STYLE_BUDGET_S + 60:
            try:
                style = SR.findings(texts, SR.locale_for(key), SR.sources_of(key), SR._name_of(key), key)
                c.execute('INSERT OR REPLACE INTO style_memo (key, h, hits) VALUES (?,?,?)', (key, _h, json.dumps(sorted({_norm_text(it[1])[:160] for its in style.values() for it in its if isinstance(it, tuple) and len(it) > 1}))))
            except Exception:
                style = {}
        for ns, v in items:
            sn = v[1]
            hit = style is not None and any(isinstance(it, tuple) and len(it) > 1 and _norm_text(it[1])[:160] == _norm_text(sn)[:160] for its in style.values() for it in its)
            if hit:
                by_style += 1
                new_rows.append((key, ns, 'style_rules', time.time()))
            else:
                uncaught.append(f'{key}: [{v[2]}] {sn[:200]}')
                full_uncaught.append({'key': key, 'reviewer': v[2], 'field': v[0], 'sentence': sn})
        if time.time() - t0 > STYLE_BUDGET_S:
            style = None
    if new_rows:
        c.executemany('INSERT OR REPLACE INTO flag_caught (key, ns, by, at) VALUES (?,?,?,?)', new_rows)
    c.commit()
    try:      # the whole list, for the adjudication pool (exempt with a reason, or a rule to build)
        (HERE / 'work').mkdir(exist_ok=True)
        (HERE / 'work' / 'flagged_uncaught.json').write_text(json.dumps(full_uncaught))
    except Exception:
        pass
    return {'flagged': len(flagged), 'stillPresent': present, 'exempt': exempted, 'caughtByRuleBook': by_book, 'caughtByStyleRule': by_style, 'uncaught': len(uncaught), 'examples': uncaught[:limit_examples]}


def exempt_sentence(key, sentence, reason):
    c = con()
    c.execute(FLAG_DDL)
    c.execute('INSERT OR REPLACE INTO flag_exemptions (key, sentence, reason, at) VALUES (?,?,?,?)', (key, sentence, reason, time.time()))
    c.commit()
    return 1


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
    elif a[0] == 'record-chunk':
        n, l = record_chunk(a[1], a[2], a[3], a[4].split(',') if len(a) > 4 else None)
        print(json.dumps({'employers': n, 'lenses': l}))
    elif a[0] == 'record-dir':
        print(json.dumps({'chunks': record_dir(a[1], a[2], a[3], a[4] if len(a) > 4 else 'out')}))
    elif a[0] == 'classes':
        cm = class_map()
        for cls, n in sorted(con().execute('SELECT cls, COUNT(*) FROM findings GROUP BY cls').fetchall(), key=lambda x: -x[1])[:int(a[1]) if len(a) > 1 else 40]:
            print(n, cls, '->', mapped(cm, cls) or 'UNMAPPED')
    elif a[0] == 'unique':      # how many distinct flagged sentences, and how many passes re-flagged each (a precision proxy: a sentence flagged by 3+ independent passes is likelier real)
        c = con()
        rows = c.execute('SELECT key, field, quote, COUNT(DISTINCT pass_id) n FROM findings WHERE quote != \'\' GROUP BY key, field, quote').fetchall()
        from collections import Counter
        dist = Counter(min(r[3], 6) for r in rows)
        print(json.dumps({'distinctSentences': len(rows), 'byPassesThatFlaggedIt': dict(sorted(dist.items())), 'employersWithAFlag': len({r[0] for r in rows})}))
    elif a[0] == 'record-rules':
        print(json.dumps({'rules': record_rules(a[1])}))
    elif a[0] == 'flagged-count':
        t = time.time()
        fs_ = flagged_sentences()
        print(json.dumps({'flagged': len(fs_), 'seconds': round(time.time() - t, 1)}))
    elif a[0] == 'flagged':
        print(json.dumps(flagged_audit()))
    elif a[0] == 'exempt-file':      # exempt-file FILE.json [{key, sentence, reason}] (2026-11-30: dbc.sh splits its arguments on spaces, so a sentence cannot be passed on the command line; {key, sentence, delete: true} removes a row stored by mistake)
        _rows = json.loads(Path(a[1]).read_text())
        _n = _d = 0
        for _r in _rows:
            if _r.get('delete'):
                _c = con()
                _c.execute(FLAG_DDL)
                _d += _c.execute('DELETE FROM flag_exemptions WHERE key = ? AND sentence = ?', (_r['key'], _r['sentence'])).rowcount
                _c.commit()
            else:
                assert len(str(_r.get('reason', ''))) >= 20, 'a reason of at least 20 characters is required'
                _n += exempt_sentence(_r['key'], _r['sentence'], _r['reason'])
        print(json.dumps({'exempted': _n, 'deleted': _d}))
    elif a[0] == 'exempt':      # exempt KEY 'sentence' 'reason' (the owner, 2026-11-28: a flagged sentence is exempted with a reason, or a rule is built)
        print(json.dumps({'exempted': exempt_sentence(a[1], a[2], a[3])}))
    elif a[0] in ('audit', 'status'):
        r = audit()
        print(json.dumps(r) if '--json' in a else json.dumps(r, indent=1))
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
