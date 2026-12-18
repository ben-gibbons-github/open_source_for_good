"""Resubmission audit (the owner, 2026-12-03: "Add a step 4 test: any sentence that has ever failed a haiku or sonnet is either on the rule exempted list or will fail a submission").

For EVERY distinct sentence of the error queue (dropped_sentences: every sentence a go green pull dropped plus every failed Haiku / Sonnet check, the Sonnet and sweep backfill included) this module re-submits it to
the real door, without writing anything: a scratch copy of the employer's stored summaries holds the sentence (in place when it still stands, else appended) and the SAME refusal functions vet.admit uses judge it
with the employer's stored sources: vet.sentence_problems (the cleanup kinds, people names, citations, review and negative-article rules, lawsuit rules, door_rules, negative-claim rules), the repeat check
(vet.near_duplicate) and style_rules.introduced (every style / consistency finding the submission would add, whole-summary rules such as samematter and dup included). The live link check (network) is switched off.
Classes: refused_rule (some rule refuses it), refused_cite (only a citation / source problem refuses it: the sentence cannot be submitted as it stands, but no content rule is shown), exempt (the queue row is recorded
`norule:*` with a reason, or it cites a blocked source slot), gone (the employer or its summaries no longer exist), FAILS (nothing refuses it and nothing excuses it: a rule is missing, or a row marked with a rule that no
longer fires). Nothing is written but the memo (scan_cache/resub_memo.sqlite): a verdict is remembered per (sentence, employer's stored summaries, source count, sentences' judged-no sources) under the code signature
of the refusal path, so a clean run reads the memo (about a second) and an edit to a rule recomputes only the rows. Rows are run in forked workers like the sweep.

    bash python/lean/dbc.sh py lean/dropped_queue.py resubmit-audit [--json] [--budget S] [--limit N]
"""
import contextlib
import functools
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
MEMO = HERE / 'scan_cache' / 'resub_memo.sqlite'
WORKERS = max(1, min(6, (os.cpu_count() or 4) - 2))
CHUNK_ROWS = 150
_CITED = re.compile(r'\[\s*(\d+(?:\s*[,;–-]\s*\d+)*)\s*\]')
_ST = {'sig': None, 'conn': {}}
_CITE_PROBLEM = re.compile(r'cites source number|not stored live sources|has no \[n\] citation|dead right now|dead or thrown out|citation marker\(s\) must|^\S*\s*no source \[', re.I)      # a problem about the sentence's citations, not about its content


def signature():
    """The code signature of the refusal path: vet's sentence rules (codesig reach), this module, door_rules, and plugmemo's style signatures. Any failure: a hash of whole files (recomputes more, never less)."""
    if _ST['sig']:
        return _ST['sig']
    parts = []
    deep_ok = False
    try:
        import codesig
        import plugmemo as PM
        base = PM.sigs()
        if base:
            parts.append(repr(sorted(base.items())))
        for tag, f, roots in (('rs_vet', HERE / 'vet.py', ['sentence_problems', 'negative_claim_problems', 'lawsuit_precheck_problems', 'near_duplicate']), ('rs_me', HERE / 'resubmit.py', ['test_row', '_decided', '_pure_memos', '_classify', 'final', '_chunk'])):
            p = codesig.deep(str(f), roots, tag, PM.OPAQUE + ['style_rules', 'lean_db', 'codesig', 'plugmemo'])
            parts.append(hashlib.md5(Path(p).read_bytes()).hexdigest() if p else hashlib.md5(f.read_bytes()).hexdigest())
            deep_ok = bool(p)
            if not p:
                break
    except Exception:
        for n in ('vet.py', 'resubmit.py', 'style_rules.py', 'cleanup.py', 'lawsuit_rules.py'):
            parts.append(hashlib.md5((HERE / n).read_bytes()).hexdigest())
    for n in (() if deep_ok else ('door_rules.py', 'people_names.py', 'negative_articles.py')):      # round 27 (speed only): vet's deep reach already follows door_rules / people_names / negative_articles (none is opaque) through DR.problems, _PN.names_in and NA.flag_sentence, with their data files; the whole-file hashes (selftests, CASES, audits) moved the key on every unrelated edit. Whole files only when the reach failed
        try:
            parts.append(hashlib.md5((HERE / n).read_bytes()).hexdigest())
        except OSError:
            pass
    try:      # the rule-status epoch (2026-12-03): a candidate rule neither pulls nor refuses, so a verdict depends on every rule's status, which lives in the database and not in the code
        import rule_status as _RS
        _m = _RS.load(force=True)
        parts.append('rs:' + hashlib.md5(repr(sorted((r, v[0]) for r, v in (_m or {}).items())).encode()).hexdigest() + ('F' if _RS.FORCE_ALL else ''))
    except Exception:
        parts.append('rs:unreadable')
    _ST['sig'] = hashlib.md5('|'.join(parts).encode()).hexdigest()[:16]
    return _ST['sig']


def _memo():
    pid = os.getpid()
    c = _ST['conn'].get(pid)
    if c is None:
        MEMO.parent.mkdir(exist_ok=True)
        c = sqlite3.connect(str(MEMO), timeout=60, isolation_level=None)
        try:
            c.execute('PRAGMA journal_mode=WAL')
            c.execute('PRAGMA synchronous=OFF')
            c.execute('CREATE TABLE IF NOT EXISTS m (sig TEXT, rd TEXT, v TEXT, PRIMARY KEY (sig, rd)) WITHOUT ROWID')
        except sqlite3.Error:
            pass
        _ST['conn'].clear()
        _ST['conn'][pid] = c
    return c


def _h(*p):
    return hashlib.sha1('\x00'.join(p).encode('utf-8', 'replace')).hexdigest()[:24]


def _without(text, s):
    """The summary text with the sentence taken out (the first occurrence), tidy."""
    i = text.find(s)
    if i < 0:
        return text
    return re.sub(r'\s{2,}', ' ', (text[:i] + ' ' + text[i + len(s):])).strip()


def _decided(problems):
    """True when `problems` already holds a content problem: _classify answers refused_rule with the FIRST content problem's label, and the later door steps only APPEND problems, so neither the class nor the label can change."""
    import vet
    return any(vet.reason_type(p) != 'citation / source' and not _CITE_PROBLEM.search(str(p)) for p in problems)


@contextlib.contextmanager
def _pure_memos():
    """Speed only: pure functions of their text that the rules call again for every sentence of the same summaries (lawsuits.is_lawsuit, lean_db.split_sentences, rules_dropped_dups._quants, style_rules._blob_numbers) are remembered while one chunk runs; the real functions are put back after."""
    import lawsuits as LW
    import lean_db as L
    import rules_dropped_dups as RDD
    import style_rules as SR
    real = (LW.is_lawsuit, L.split_sentences, RDD._quants, SR._blob_numbers)
    blobs = functools.lru_cache(maxsize=256)(lambda b: tuple(real[3](b)))      # the numbers of one cited page, read again for every figure of every sentence that cites it
    law = functools.lru_cache(maxsize=100000)(real[0])
    split = functools.lru_cache(maxsize=20000)(lambda t: tuple(real[1](t)))
    quants = functools.lru_cache(maxsize=50000)(real[2])
    LW.is_lawsuit, L.split_sentences, RDD._quants, SR._blob_numbers = law, (lambda t: list(split(t))), (lambda b: dict(quants(b))), blobs
    try:
        yield
    finally:
        LW.is_lawsuit, L.split_sentences, RDD._quants, SR._blob_numbers = real


def test_row(key, field, sentence, stored, sdb, ctx_cache, full=False):
    """The list of problems the real door gives this sentence. Reads only; the live link check is off. Unless `full`, the door stops as soon as the verdict (class and label) is settled (_decided)."""
    import lean_db as L
    import vet
    import style_rules as SR
    fld = field if field in ('org', 'impact', 'qol') else 'org'
    s = sentence.strip()
    standing = s in stored[fld]
    old = dict(stored)
    if standing:
        old[fld] = _without(stored[fld], s)
        new = dict(stored)
    else:
        new = dict(stored)
        new[fld] = (stored[fld] + ' ' + s).strip()
    if 'ctx' not in ctx_cache:
        ctx_cache['ctx'] = vet._context(sdb, key)
    ctx = dict(ctx_cache['ctx'])
    ctx['others'] = [x for f in ('impact', 'org', 'qol') for x in L.split_sentences(new[f] or '') if x != s]
    problems = list(vet.sentence_problems(key, fld, s, ctx))
    if s in vet.uncited_sentences(new[fld]) and not L.CITATION.search(s):      # vet.admit refuses a summary holding a sentence with no [n] (and the step 3 pull drops a stored one): the door's summary-level check, applied to this sentence
        problems.append(f"{fld}: has no [n] citation (vet.uncited_sentences)")
    _all_old = L.split_sentences(re.sub(r'\s+', ' ', old[fld]).strip())
    if any(vet.near_duplicate(s, o) for o in _all_old):
        problems.append(f"{fld}: the new sentence repeats a sentence the summary already holds")
    if not full and _decided(problems):      # speed: the whole-summary style rules below are about 80% of a row's cost
        return problems
    problems += SR.introduced(key, old, new)
    if problems:
        return problems
    # position-dependent rules (a pronoun opening the summary, an identity sentence not first): a submission may put the sentence first, so it is also judged there
    first = dict(old)
    first[fld] = (s + ' ' + old[fld]).strip()
    problems += SR.introduced(key, old, first)
    if problems:
        return problems
    try:      # the door repairs some defects itself (vet._admit: tidy, restyle_text, style_autofix): such a sentence is corrected, never admitted as it stands
        nm = ctx.get('name') or ''
        nm = '' if re.search(r'[|,]', nm) else nm
        if SR.tidy(s) != s:
            return ['__autocorrected__ tidy']
        _rt, _rc = SR.restyle_text(first[fld], nm, fld)
        if _rc and _rt != first[fld]:
            return ['__autocorrected__ restyle: ' + ', '.join(sorted({c_[0] for c_ in _rc}))]
        _sa, _sd = vet.style_autofix(key, old, first, fld)
        if _sd and _sa != first[fld]:
            return ['__autocorrected__ style autofix: ' + ', '.join(sorted(set(_sd)))]
    except Exception:
        pass
    return problems


def _label(problems):
    import vet
    types = [vet.reason_type(p) for p in problems]
    return types


def _classify(problems, row, blocked):
    """(class, label)."""
    import vet
    if problems and str(problems[0]).startswith('__autocorrected__'):
        return 'autocorrected', str(problems[0])[18:60]
    if problems:
        types = [vet.reason_type(p) for p in problems]
        content = [(t, p) for t, p in zip(types, problems) if t != 'citation / source' and not _CITE_PROBLEM.search(str(p))]
        if content:
            return 'refused_rule', content[0][0] if content[0][0] != 'other' else re.sub(r'\s+', ' ', content[0][1])[:60]
        return 'refused_cite', 'citation / source'
    return None, ''


def final(reviewed, rule, key, sentence, blocked):
    """(class, label) of a sentence the door ADMITS: exempt when its queue row is recorded norule with a reason, or it cites a blocked source slot; else 'fails' (no rule refuses it and nothing excuses it)."""
    cited = {int(x) for g in _CITED.findall(sentence or '') for x in re.findall(r'\d+', g)}
    if reviewed and (rule or '').startswith('norule:'):
        return 'exempt', rule
    if any((key, n) in blocked for n in cited):
        return 'exempt', 'blocked_slot'
    return 'fails', ''


def _chunk(job):
    rows, patched = job
    import lean_db as L
    import vet
    import style_rules as SR
    sig = signature()
    vet.live_link_problems = lambda urls: []      # no network: a dead link is the link check's own rule, not a content rule
    vet._TL.quiet = True
    vet._TL.noqueue = True
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    ldb = L.connect()
    memo = _memo()
    out, new = [], []
    cur = {'key': None}
    fcache = {}
    _real_findings = SR.findings

    def findings(texts, *a, **k):      # the same employer's before-state is judged again for every row of it: remembered inside one employer only (same arguments, same result)
        ck = (repr(sorted(texts.items())), repr(a)[:200], repr(sorted(k.items()))[:200])
        if ck not in fcache:
            fcache[ck] = _real_findings(texts, *a, **k)
        return fcache[ck]
    SR.findings = findings
    pure = _pure_memos()
    pure.__enter__()
    done = 0

    def flush():      # written as the chunk goes: a run stopped by its budget keeps the rows already judged
        if new:
            try:
                memo.execute('BEGIN')
                memo.executemany('INSERT OR REPLACE INTO m VALUES (?,?,?)', new)
                memo.execute('COMMIT')
                new.clear()
            except Exception:
                try:
                    memo.execute('ROLLBACK')
                except Exception:
                    pass
    try:
        for rid, key, field, sentence, sha, reviewed, rule, standing_col in rows:
            done += 1
            if done % 25 == 0:
                flush()
            try:
                if cur['key'] != key:
                    cur.clear()
                    cur['key'] = key
                    fcache.clear()
                    r = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
                    cur['stored'] = {'org': r[0] or '', 'impact': r[1] or '', 'qol': r[2] or ''} if r else None
                    cur['norel'] = sorted(vet.norel_nums(key))
                    try:
                        cur['size'] = ldb.execute('SELECT length(results) FROM sources WHERE key = ?', (key,)).fetchone()
                        cur['size'] = (cur['size'] or [0])[0]
                    except Exception:
                        cur['size'] = 0
                stored = cur['stored']
                if stored is None or not any(stored.values()):
                    out.append((rid, 'gone', 'no stored summaries', []))
                    continue
                rd = _h(key, field, sentence, stored['org'], stored['impact'], stored['qol'], str(cur['size']), repr(cur['norel']))
                hit = memo.execute('SELECT v FROM m WHERE sig = ? AND rd = ?', (sig, rd)).fetchone()
                if hit:
                    v = json.loads(hit[0])
                else:
                    problems = test_row(key, field, sentence, stored, sdb, cur)
                    cls, lab = _classify(problems, None, None)
                    v = {'cls': cls, 'label': lab, 'why': [str(p)[:160] for p in problems[:3]]}
                    new.append((sig, rd, json.dumps(v)))
                out.append((rid, v['cls'], v['label'], v['why']))
            except Exception as e:
                out.append((rid, 'error', str(e)[:80], []))
    finally:
        SR.findings = _real_findings
        pure.__exit__(None, None, None)
        flush()
        sdb.close()
    return out


def _blocked():
    try:
        import lean_db as L
        db = L.connect()
        return {(k, n) for k, n in db.execute('SELECT key, n FROM blocked_slots')}
    except Exception:
        return set()


def _recall(rows, sig):
    """Speed only: {rowid: (class, label, why)} for every row whose verdict needs no worker (the memo holds it under `sig` and the row digest of its CURRENT inputs, or its employer is gone), read in bulk by the parent.
    The digest is built from the same values _chunk reads (the three stored summaries, the stored results' length, the sorted judged-no source numbers), but with one read of the memo and one of the judge's table
    instead of a new lean connection per employer in forked workers. Any doubt leaves the row to _chunk."""
    try:
        import judge_rubric as JR
        import lean_db as L
        memo = dict(_memo().execute('SELECT rd, v FROM m WHERE sig = ?', (sig,)))
        sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        ldb = L.connect()
        norel = {}
        for k, n in ldb.execute('SELECT key, n FROM item_ratings WHERE match = 0 AND rhash = ?', (JR.hash12(),)):
            norel.setdefault(k, []).append(n)
    except Exception:
        return {}
    out, cur_key, cur = {}, None, None
    try:
        for rid, key, field, sentence in (r[:4] for r in rows):
            try:
                if key != cur_key or cur is None:
                    cur_key, cur = key, None
                    r = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
                    stored = (r[0] or '', r[1] or '', r[2] or '') if r else None
                    if stored is None or not any(stored):
                        cur = (None, '', '')
                    else:
                        try:
                            nr = sorted({int(n) for n in norel.get(key, ())})
                        except Exception:
                            nr = []
                        try:
                            size = (ldb.execute('SELECT length(results) FROM sources WHERE key = ?', (key,)).fetchone() or [0])[0]
                        except Exception:
                            size = 0
                        cur = (stored, str(size), repr(nr))
                if cur[0] is None:
                    out[rid] = ('gone', 'no stored summaries', [])
                    continue
                hit = memo.get(_h(key, field, sentence, *cur[0], cur[1], cur[2]))
                if hit is not None:
                    v = json.loads(hit)
                    out[rid] = (v['cls'], v['label'], v['why'])
            except Exception:
                cur = None
    finally:
        sdb.close()
        ldb.close()
    return out


def run(budget=600, limit=0, recall=True):
    """{counts by class, FAILS by kind, examples}. Pending rows (budget ran out) are untested and listed as `pending`; the memo makes the next call continue where this one stopped."""
    import dropped_queue as DQ
    t0 = time.time()
    c0 = os.times()
    c = DQ.conn()
    rows = c.execute('SELECT rowid, key, field, sentence, sha, reviewed, rule, standing, failure_kind FROM dropped_sentences ORDER BY key, rowid').fetchall()
    c.close()
    seen, uniq = set(), []
    for r in rows:      # one test per distinct (employer, sentence): the same sentence failing twice is one sentence
        k = (r[1], (r[3] or '').strip())
        if k in seen or not (r[3] or '').strip():
            continue
        seen.add(k)
        uniq.append(r)
    if limit:
        uniq = uniq[:limit]
    by_id = {r[0]: r for r in uniq}
    blocked = _blocked()
    results = _recall(uniq, signature()) if recall else {}      # the rows the memo answers are read here; only the others go to the workers
    todo = [r for r in uniq if r[0] not in results]
    recalled = len(results)
    chunks, cur = [], []
    for r in todo:
        if len(cur) >= CHUNK_ROWS and cur[-1][1] != r[1]:
            chunks.append(cur)
            cur = []
        cur.append(r)
    if cur:
        chunks.append(cur)

    def feed():
        if len(todo) < 300:
            for ch in chunks:
                if time.time() - t0 > budget:
                    return
                yield _chunk(([x[:8] for x in ch], None))
            return
        import multiprocessing as mp
        pool =mp.get_context('fork').Pool(WORKERS)
        try:
            for res in pool.imap_unordered(_chunk, [([x[:8] for x in ch], None) for ch in chunks]):
                yield res
                if time.time() - t0 > budget:
                    return
        finally:
            pool.terminate()
            pool.join()
    for res in feed():
        for rid, cls, lab, why in res:
            results[rid] = (cls, lab, why)
    counts, fails_kind, labels = {}, {}, {}
    examples, fail_rows = [], []
    for rid, r in by_id.items():
        if rid not in results:
            counts['pending'] = counts.get('pending', 0) + 1
            continue
        cls, lab, why = results[rid]
        rev, rule = r[5], r[6] or ''
        if cls is None:
            cls, lab = final(rev, rule, r[1], r[3], blocked)
            if cls == 'fails':
                kind = (r[8] or '').split('+')[0]
                fails_kind[kind] = fails_kind.get(kind, 0) + 1
                if len(fail_rows) < 20000:
                    fail_rows.append({"rowid": rid, "key": r[1], "field": r[2], "kind": kind, "rule": rule, "reviewed": rev, "sentence": r[3]})
                if len(examples) < 6:
                    examples.append(f'#{rid} {r[1]} [{r[2]}; {r[8]}; ' + ('marked ' + rule if rev else 'unreviewed') + f']: {r[3][:150]}')
        counts[cls] = counts.get(cls, 0) + 1
        if cls in ('refused_rule', 'exempt', 'autocorrected'):
            labels[lab] = labels.get(lab, 0) + 1
    fails = counts.get('fails', 0)
    return {'tested': sum(v for k, v in counts.items() if k != 'pending'), 'distinct': len(uniq), 'counts': counts, 'failsByKind': dict(sorted(fails_kind.items(), key=lambda x: -x[1])), 'fails': fails,
            'topLabels': dict(sorted(labels.items(), key=lambda x: -x[1])[:15]), 'examples': examples, 'failRows': fail_rows, 'seconds': round(time.time() - t0, 1), 'cpuS': round(sum(os.times()[:4]) - sum(c0[:4]), 1), 'recalled': recalled, 'sig': signature()}


def bench(n=600, offset=0, prof=False):
    """`resubmit-bench N [--offset K] [--prof]`: on N distinct rows, one process, the verdict computed directly the old way (full door, no pure memos) and the fast way, with the CPU seconds of each and every row whose class or label differs. Reads only; the real memo is not touched."""
    import cProfile
    import io
    import pstats
    import tempfile
    import dropped_queue as DQ
    import lean_db as L
    import style_rules as SR
    import vet
    c = DQ.conn()
    rows = c.execute('SELECT rowid, key, field, sentence FROM dropped_sentences ORDER BY key, rowid').fetchall()
    c.close()
    keys = sorted({r[1] for r in rows})
    step = max(1, len(keys) // max(1, n // 7))
    pick = set(keys[offset::step])
    rows = [r for r in rows if r[1] in pick][:n]
    live, quiet = vet.live_link_problems, (getattr(vet._TL, 'quiet', False), getattr(vet._TL, 'noqueue', False))
    vet.live_link_problems = lambda urls: []
    vet._TL.quiet = vet._TL.noqueue = True
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    real_findings = SR.findings

    def pass_(full):
        cur, fcache, out = {}, {}, {}

        def findings(texts, *a, **k):      # as in _chunk, in both passes
            ck = (repr(sorted(texts.items())), repr(a)[:200], repr(sorted(k.items()))[:200])
            if ck not in fcache:
                fcache[ck] = real_findings(texts, *a, **k)
            return fcache[ck]
        SR.findings = findings
        t0 = time.process_time()
        try:
            with (contextlib.nullcontext() if full else _pure_memos()):
                for rid, key, field, sentence in rows:
                    if cur.get('key') != key:
                        r = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
                        cur = {'key': key, 'stored': {'org': r[0] or '', 'impact': r[1] or '', 'qol': r[2] or ''} if r else None}
                        fcache.clear()
                    if cur['stored'] and any(cur['stored'].values()):
                        try:
                            out[rid] = _classify(test_row(key, field, sentence, cur['stored'], sdb, cur, full=full), None, None)
                        except Exception as e:
                            out[rid] = ('error', str(e)[:80])
        finally:
            SR.findings = real_findings
        return out, time.process_time() - t0
    pr = cProfile.Profile() if prof else None
    try:
        pass_(False)      # warm up: imports, compiled patterns and per-process caches, so neither timed pass pays them
        direct, t_old = pass_(True)
        if pr:
            pr.enable()
        fast, t_new = pass_(False)
        if pr:
            pr.disable()
        # the audit's own path (_chunk) on a throwaway memo: computed, then read back from the memo
        global MEMO
        keep = MEMO, dict(_ST['conn'])
        with tempfile.TemporaryDirectory(prefix='resubbench') as tmp:
            MEMO = Path(tmp) / 'm.sqlite'
            _ST['conn'].clear()
            try:
                job = ([(r[0], r[1], r[2], r[3], '', 0, '', 0) for r in rows], None)
                computed = {x[0]: (x[1], x[2]) for x in _chunk(job)}
                t0 = time.process_time()
                recalled = {x[0]: (x[1], x[2]) for x in _chunk(job)}
                t_memo = time.process_time() - t0
                vet.live_link_problems = lambda urls: []
                vet._TL.quiet = vet._TL.noqueue = True
            finally:
                MEMO = keep[0]
                _ST['conn'].clear()
                _ST['conn'].update(keep[1])
    finally:
        vet.live_link_problems = live
        vet._TL.quiet, vet._TL.noqueue = quiet
    bad = [(r[1], r[3][:120], direct[r[0]], fast.get(r[0])) for r in rows if r[0] in direct and direct[r[0]] != fast.get(r[0])]
    bad += [(r[1], r[3][:120], direct[r[0]], computed.get(r[0]), recalled.get(r[0])) for r in rows if r[0] in direct and not (direct[r[0]] == computed.get(r[0]) == recalled.get(r[0]))]
    kinds = {}
    for v in direct.values():
        kinds[str(v[0])] = kinds.get(str(v[0]), 0) + 1
    out = {'rows': len(rows), 'tested': len(direct), 'differ': len(bad), 'examples': bad[:5], 'classes': kinds, 'direct_cpu_s': round(t_old, 1), 'fast_cpu_s': round(t_new, 1), 'memo_read_cpu_s': round(t_memo, 1)}
    if pr:
        s = io.StringIO()
        st = pstats.Stats(pr, stream=s)
        st.sort_stats('tottime').print_stats(25)
        st.sort_stats('cumulative').print_stats(45)
        st.sort_stats('tottime').print_callers(8)
        p = HERE / 'work' / 'resub_prof.txt'
        p.write_text(s.getvalue())
        out['profile'] = str(p)
    return out


# ---------------------------------------------------------------------------------------------------------------- self-tests (vet.py selftest calls these)
def selftest_tests():
    """[(name, ok, detail)]: classification and memo plumbing on stubbed doors; nothing real is read or written."""
    import tempfile
    out = []
    t = lambda name, ok, detail='': out.append((name, bool(ok), str(detail)[:200]))
    import vet
    real = (MEMO, _ST['conn'].copy(), _ST['sig'])
    try:
        cl = lambda p: _classify(p, None, None)
        t('resubmit: a content rule that refuses the sentence is refused_rule', cl(['org: "x": names a person (A B)'])[0] == 'refused_rule' and cl(['org: "x": lawsuit rule defendant_differs'])[0] == 'refused_rule', cl(['org: "x": lawsuit rule defendant_differs']))
        t('resubmit: only a citation / source problem is refused_cite (no content rule shown)', cl(['org: "x": cites source number(s) [9] that are not stored live sources of this employer'])[0] == 'refused_cite', cl(['has no [n] citation']))
        t('resubmit: a sentence nothing refuses is not classified (the caller makes it exempt or FAILS)', cl([])[0] is None, cl([]))
        t('resubmit: a norule row (with its reason) is exempt, a blocked-slot citation is exempt, an admitted sentence with a rule mark or none FAILS', final(1, 'norule:judgement_only', 'k', 'S [3].', set())[0] == 'exempt' and final(0, '', 'k', 'S [3].', {('k', 3)})[0] == 'exempt'
          and final(1, 'pronoun_first', 'k', 'S [3].', set())[0] == 'fails' and final(0, '', 'k', 'S [3].', set())[0] == 'fails', '')
        tmp = tempfile.mkdtemp(prefix='resub')
        import resubmit as me
        me.MEMO = Path(tmp) / 'm.sqlite'
        me._ST['conn'].clear()
        me._ST['sig'] = 'sigA'
        m = me._memo()
        m.execute("INSERT INTO m VALUES ('sigA', 'rd1', '{\"cls\": \"refused_rule\", \"label\": \"x\", \"why\": []}')")
        t('resubmit: a verdict is reused under the same code signature and not under another (memo reuse)', m.execute("SELECT 1 FROM m WHERE sig='sigA' AND rd='rd1'").fetchone() and not m.execute("SELECT 1 FROM m WHERE sig='sigB' AND rd='rd1'").fetchone(), '')
        t('resubmit: the sentence is taken out of a standing summary for the before-state (in place), and an absent one is left alone', _without('A one [1]. B two [2]. C three [3].', 'B two [2].') == 'A one [1]. C three [3].' and _without('A [1].', 'Z [1].') == 'A [1].', _without('A one [1]. B two [2]. C three [3].', 'B two [2].'))
        try:      # the bulk recall must build the same row digest as the worker: a verdict the worker files is found by it, a changed sentence or signature is not
            import lean_db as _L
            _db = _L.connect()
            _k = _db.execute('SELECT key FROM item_ratings WHERE match = 0 AND rhash = ? LIMIT 1', (__import__('judge_rubric').hash12(),)).fetchone()
            _k = (_k or _db.execute('SELECT key FROM sources LIMIT 1').fetchone())[0]
            _db.close()
            _keep = me.test_row, vet.live_link_problems, getattr(vet._TL, 'quiet', False), getattr(vet._TL, 'noqueue', False)
            me.test_row = lambda *a_, **k_: ['org: "x": names a person (A B)']
            try:
                _rows = [(1, _k, 'org', 'Resubmit selftest sentence [1].', '', 0, '', 0), (2, 'resubmit-selftest-no-such-employer', 'org', 'S [1].', '', 0, '', 0)]
                _w = {x[0]: (x[1], x[2], x[3]) for x in me._chunk((_rows, None))}
            finally:
                me.test_row, vet.live_link_problems, vet._TL.quiet, vet._TL.noqueue = _keep
            _got = me._recall(_rows, 'sigA')
            _other = me._recall([(1, _k, 'org', 'Another sentence [1].')], 'sigA')
            t('resubmit: the bulk recall finds exactly the verdicts the worker filed (same row digest; an employer that is gone is gone; a changed sentence or signature is not recalled)', _got == _w and not _other and 1 not in me._recall(_rows, 'sigB'), (_w, _got, _other))
        except Exception as _e:
            t('resubmit: the bulk recall finds exactly the verdicts the worker filed', False, _e)
        try:      # round 27: the key holds the door rules a refusal can reach (the rule functions and their patterns), not door_rules' selftests / CASES / audit
            me._ST['sig'] = None      # compute fresh (a cached signature returns before the reach file is written)
            signature()
            me._ST['sig'] = 'sigA'
            import codesig as _cx, plugmemo as _pm      # signature() can return a cached value without writing the reach file: ask for the file itself
            _cx.deep(str(HERE / 'vet.py'), ['sentence_problems', 'negative_claim_problems', 'lawsuit_precheck_problems', 'near_duplicate'], 'rs_vet', _pm.OPAQUE + ['style_rules', 'lean_db', 'codesig', 'plugmemo'])
            _sg = (HERE / 'work' / 'sig_deep_rs_vet.txt').read_text()
            _dr = _sg.split('## door_rules.py', 1)[1].split('\n## ', 1)[0] if '## door_rules.py' in _sg else ''
            t('resubmit: the code signature holds the door rule functions and not door_rules selftests (an unrelated edit keeps the memo rows; an edit of a rule moves the key)', _dr and "FunctionDef(name='dismissal'" in _dr and "name='selftest_repeats'" not in _dr and '## door_rules.py WHOLE' not in _sg, len(_dr))
        except Exception as _e:
            t('resubmit: the code signature holds the door rule functions and not door_rules selftests', False, _e)
        src = Path(__file__).read_text()
        body = src.split('# ---------------------------------------------------------------')[0]
        t('resubmit: the audit writes nothing but its memo (no store call, no admit commit, no write to the real databases)', 'store_direct' not in body and 'commit=True' not in body and 'vet.admit(' not in body and body.count('INSERT') == 1 and 'DELETE' not in body and 'UPDATE' not in body, (body.count('INSERT'), 'DELETE' in body, 'UPDATE' in body))
    finally:
        me2 = sys.modules.get('resubmit')
        if me2:
            me2.MEMO, me2._ST['sig'] = real[0], real[2]
            me2._ST['conn'].clear()
    return out


def selftest():
    return [f'{n}: {d}' for n, ok, d in selftest_tests() if not ok]


if __name__ == '__main__':
    a = sys.argv[1:]
    r = run(budget=int(a[a.index('--budget') + 1]) if '--budget' in a else 600, limit=int(a[a.index('--limit') + 1]) if '--limit' in a else 0)
    print(json.dumps(r) if '--json' in a else r)
