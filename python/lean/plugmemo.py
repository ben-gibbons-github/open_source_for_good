"""Per-rule-module memo for the step 4 style audit (speed only, optimize go green round 23, 2026-12-03).

Why: style_rules' chunk memo is keyed on everything `_one` reaches, rule modules included, so an agent's edit to ONE rule module (rules_dropped_*.py, detail_rules2.py, matter_rules.py ...) re-ran the whole of
`findings()` for all 29,585 employers (about 92 s on 6 workers). Here the rule modules that style_rules runs through `_plug_run` are memoised ROW BY ROW, each under the signature of its own code only
(codesig.deep from the module's entry function, plus the glue and helpers every plugin receives: `_plug_run`, strip_cites, _cached_text, lean_db's split_sentences / CITATION, and lawsuits.py whole, which the
plugins get as an object), and the core (everything else in findings()) under the signature of the code it reaches with those modules held opaque. A rule module's edit moves only its own key: its rows are
recomputed (that module's cost), the core and the other modules' results come from here. A change to ANY code a part reaches moves that part's key, so a rule that changed always recomputes. The chunk memo itself is
unchanged (its key still covers everything), so what is stored per chunk is still the complete findings. New rule modules: add a tag to PLUGS and a branch to style_rules._plug_run.
Store: scan_cache/plug_memo.sqlite (git-ignored), (tag, sig, rd) -> JSON list of [rule, item]; rd digests the row's inputs (key, the three summaries, name, stored-result size; the core also the locale and sweep stamps).
Only a plugin that ran without an exception is stored."""
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = HERE / 'scan_cache' / 'plug_memo.sqlite'
PLUGS = {
    'entity': [('entity_rules.py', ['entity_findings']), ('entity_rules2.py', ['entity_findings2'])],
    'detail2': [('detail_rules2.py', ['findings'])],
    'src2': [('source_rules2.py', ['findings'])],
    'rdsrc': [('rules_dropped_src.py', ['findings'])],
    'rdentity': [('rules_dropped_entity.py', ['findings'])],
    'detail': [('rules_dropped_detail.py', ['findings'])],
    'sweeps': [('rules_dropped_sweeps.py', ['findings'])],
    'rdstyle': [('rules_dropped_style.py', ['findings'])],
    'fact': [('rules_dropped_fact.py', ['findings'])],
    'events': [('rules_dropped_events.py', ['findings'])],
    'frag': [('rules_dropped_frag.py', ['findings'])],
    'dups': [('rules_dropped_dups.py', ['findings'])],
    'tense': [('rules_dropped_tense.py', ['findings'])],
    'reltime': [('rules_dropped_reltime.py', ['findings'])],
    'lawnames': [('rules_names_legal.py', ['findings'])],
    'matter': [('matter_rules.py', ['findings'])],
    'fdang': [('rules_fleet_dangle.py', ['findings'])],
    'fconf': [('rules_fleet_conflict.py', ['findings'])],
    'fhost': [('rules_fleet_host.py', ['findings'])],
    'fstale': [('rules_fleet_stale.py', ['findings'])],
    'fgarb': [('rules_fleet_garble.py', ['findings'])],
}
OPAQUE = sorted({f[:-3] for specs in PLUGS.values() for f, _r in specs})
_SIGS = {'stamp': None, 'sigs': None}
_CONN = {}


def _stamp():
    import codesig
    parts = []
    import re
    volatile = re.compile(r'todo|golden|batch|asleep|janitor|pace|hide_judged|outlier|server_wanted|exempt|transcripts|rule_book|flag_confirmed')      # round 24: rule DATA files (tracker_sites.json ...) are part of the signatures (codesig.deep hashes them), so an edit of one must also move this stamp; files that change all day and no rule reads are left out (only costs speed)
    for d in (HERE, HERE.parent / 'rubric'):
        for p in list(d.glob('*.py')) + [q for q in d.glob('*.json') if not volatile.search(q.name)]:
            try:
                st = p.stat()
                parts.append((p.name, st.st_mtime_ns, st.st_size))
            except OSError:
                pass
    return hashlib.md5(repr(sorted(parts)).encode()).hexdigest()


def sigs():
    """sigs() of the code + data files, with the core's signature mixed with the digest of the few rule-book rules the style core reads (round 24: rule_book.json itself is NOT hashed by codesig, a rule added to the book all day would invalidate every employer's findings; style_rules._rb_digest holds only the rules the core can use)."""
    s = _sigs_stamped()
    if not s:
        return s
    try:
        import style_rules as _SR
        s = dict(s)
        s['core'] = hashlib.md5((s['core'] + '|' + _SR._rb_digest()).encode()).hexdigest()[:12]
    except Exception:
        return None
    return s


def _sigs_stamped():
    """{'core': sig, tag: sig ...} (12 hex each), recomputed only when some lean/ or rubric/ file changed (work/plug_sigs.json remembers them by a stamp of the files' mtimes and sizes)."""
    st = _stamp()
    if _SIGS['stamp'] == st and _SIGS['sigs']:
        return _SIGS['sigs']
    memo = HERE / 'work' / 'plug_sigs.json'
    try:
        m = json.loads(memo.read_text())
        if m.get('stamp') == st and m.get('sigs'):
            _SIGS.update(stamp=st, sigs=m['sigs'])
            return m['sigs']
    except Exception:
        pass
    import codesig
    out = {}
    sr = str(HERE / 'style_rules.py')

    def dsig(path, roots, tag, opaque=()):
        p = codesig.deep(path, roots, tag, opaque)
        if not p:
            return None
        return Path(p).read_bytes()
    common = [dsig(sr, ['_plug_run', 'strip_cites', '_cached_text'], 'plug_common', OPAQUE), dsig(str(HERE / 'lean_db.py'), ['split_sentences', 'CITATION'], 'plug_common_l')]
    try:
        common.append((HERE / 'lawsuits.py').read_bytes())
    except OSError:
        common.append(None)
    core = dsig(sr, ['findings', '_PLUG_SKIP', 'sources_of'], 'plug_core', OPAQUE)
    ok = core is not None and all(c is not None for c in common)
    if not ok:
        return None      # any failure of the reach computation: no per-module memo, the audit computes everything
    out['core'] = hashlib.md5(core).hexdigest()[:12]
    ch = hashlib.md5()
    for c in common:
        ch.update(c)
    for tag, specs in PLUGS.items():
        h = hashlib.md5(ch.digest())
        for i, (f, roots) in enumerate(specs):
            b = dsig(str(HERE / f), roots, f'plug_{tag}_{i}')
            if b is None:
                return None
            h.update(b)
        out[tag] = h.hexdigest()[:12]
    try:
        memo.write_text(json.dumps({'stamp': st, 'sigs': out}))
    except OSError:
        pass
    _SIGS.update(stamp=st, sigs=out)
    return out


def _conn():
    pid = os.getpid()
    c = _CONN.get(pid)
    if c is None:
        DB.parent.mkdir(exist_ok=True)
        c = sqlite3.connect(str(DB), timeout=60, isolation_level=None)
        try:
            c.execute('PRAGMA journal_mode=WAL')
            c.execute('PRAGMA synchronous=OFF')
            c.execute('CREATE TABLE IF NOT EXISTS m (tag TEXT, sig TEXT, rd TEXT, v TEXT, PRIMARY KEY (tag, sig, rd)) WITHOUT ROWID')
        except sqlite3.Error:
            pass
        _CONN.clear()
        _CONN[pid] = c
    return c


def prune(current):
    """Delete the entries of every (tag, sig) that is not current (parent process, once per audit)."""
    try:
        c = _conn()
        keep = {(t, s) for t, s in current.items()}
        for t, s in c.execute('SELECT DISTINCT tag, sig FROM m').fetchall():
            if (t, s) not in keep:
                c.execute('DELETE FROM m WHERE tag = ? AND sig = ?', (t, s))
    except Exception:
        pass


def get(tag, sig, rd):
    """The remembered list of [rule, item] or None."""
    try:
        r = _conn().execute('SELECT v FROM m WHERE tag = ? AND sig = ? AND rd = ?', (tag, sig, rd)).fetchone()
        return json.loads(r[0]) if r else None
    except Exception:
        return None


def put(tag, sig, rd, items):
    try:
        v = json.dumps(items)
        _conn().execute('INSERT OR REPLACE INTO m VALUES (?, ?, ?, ?)', (tag, sig, rd, v))
    except Exception:
        pass


_NSFP = {}


def _negsweep_fp():
    try:
        st = (HERE / 'negsweep.py').stat()
        k = (st.st_mtime_ns, st.st_size)
        if _NSFP.get('k') != k:
            _NSFP.update(k=k, v=hashlib.md5((HERE / 'negsweep.py').read_bytes()).hexdigest()[:12])
        return _NSFP['v']
    except OSError:
        return ''


def row_digests(key, a, i, q, nm, sl, loc, sw):
    """(digest for the rule modules, digest for the core)."""
    h = hashlib.sha1()
    for x in (key, a, i, q, nm, sl):
        h.update(str(x).encode('utf-8', 'replace'))
        h.update(b'\x00')
    c = h.copy()
    c.update(f'{loc}\x00{sw}\x00{_negsweep_fp()}'.encode('utf-8', 'replace'))      # 2026-12-04: the core row digest also holds negsweep.py (unswept_findings imports it inside the function, so neither the core signature nor the resubmission signature sees it; a changed candidates() left 166 stale findings)
    return h.hexdigest()[:24], c.hexdigest()[:24]


def _equal(n):
    """`bash python/lean/dbc.sh py lean/plugmemo.py equal N [SKIP]`: style_rules._one and _one_layered (cold, then warm) return identical findings for N stored employers (a proof, nothing is written but the plug memo itself)."""
    import time
    import style_rules as SR
    import lean_db as L
    SR._PM['sigs'] = sigs()
    assert SR._PM['sigs'], 'signatures failed'
    prune(SR._PM['sigs'])
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows = []
    skip = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    for k, a, i, q, nm in s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary, name FROM scraped_employer_cache WHERE ai_summary IS NOT NULL OR ai_impact_summary IS NOT NULL ORDER BY employer_key LIMIT ? OFFSET ?', (n, skip)):
        rows.append((k, a or '', i or '', q or '', SR.locale_for(k), 0, nm or '', ''))
    t0 = time.time()
    base = [json.dumps(SR._one(r), sort_keys=True, default=list) for r in rows]
    t1 = time.time()
    cold = [json.dumps(SR._one_layered(r), sort_keys=True, default=list) for r in rows]
    t2 = time.time()
    warm = [json.dumps(SR._one_layered(r), sort_keys=True, default=list) for r in rows]
    t3 = time.time()
    bad = [rows[j][0] for j in range(len(rows)) if not (base[j] == cold[j] == warm[j])]
    print(json.dumps({'rows': len(rows), 'differ': len(bad), 'examples': bad[:5], 'one_s': round(t1 - t0, 2), 'layered_cold_s': round(t2 - t1, 2), 'layered_warm_s': round(t3 - t2, 2), 'withFindings': sum(1 for b in base if b != '{}')}))


if __name__ == '__main__' and sys.argv[1:2] == ['equal']:
    sys.path.insert(0, str(HERE))
    sys.path.insert(0, str(HERE.parent / 'rubric'))
    _equal(int(sys.argv[2]) if len(sys.argv) > 2 else 300)
