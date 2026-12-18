"""Writers' path for the coverage checks (the owner, 2026-11-15, popup "Haiku writers"): review-site ratings and staff-experience findings go into the QoL summary, financial statements into the org health summary.

    bash python/lean/dbc.sh py lean/addfacts.py plan                       # builds the todo from the audits (qol_ratings, qol_findings, financials): minutes
    bash python/lean/dbc.sh py lean/addfacts.py claim WORKER [--n 6]       # a sheet of employers with the facts each summary lacks, or NO MORE WORK
    bash python/lean/dbc.sh py lean/addfacts.py file SHEET OUT_FILE WORKER # lines {"key","kind","n","sentence","support"}: ONE cited sentence per fact
    bash python/lean/dbc.sh py lean/addfacts.py release SHEET
    bash python/lean/dbc.sh py lean/addfacts.py status

Where a sentence goes: review-site rating sentences at the FRONT of the QoL summary (review sentences come first); QoL findings at the end of the QoL summary; financial sentences at the end of the org summary.
A sentence that would take its summary over the length cap (QoL 3,500, org 15,000 characters) is refused: the cap is the one reason a fact may stay out.
"""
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
TODO = HERE / 'addfacts_todo.json'
CAPS = {'qol': 3500, 'org': 15000, 'impact': 3500}
TTL = 12 * 60      # a claim older than 12 minutes is free (2026-11-17: 40 minutes left ~800 abandoned or rejected sheets blocking their employers while only ~50 were in flight)


def _db():
    import lean_db as L
    c = sqlite3.connect(str(L.DB), timeout=120)
    have = {n for (n,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}      # a read: CREATE TABLE IF NOT EXISTS takes the write lock and waited minutes behind the writers
    if 'addfacts_claims' not in have:
        c.execute('CREATE TABLE IF NOT EXISTS addfacts_claims (key TEXT PRIMARY KEY, worker TEXT, sheet TEXT, at REAL)')
    __import__('writer_prompts')._ensure(c, 'addfacts_claims')      # tries / sig / since: the serve cap in claim() (2026-12-11)
    if 'addfacts_log' not in have:
        c.execute('CREATE TABLE IF NOT EXISTS addfacts_log (key TEXT, kind TEXT, n INTEGER, sentence TEXT, at REAL)')
    if 'addfacts_rejects' not in have:
        c.execute('CREATE TABLE IF NOT EXISTS addfacts_rejects (key TEXT, kind TEXT, n INTEGER, at REAL)')      # 2026-11-30: one row per fact whose edit the vetting rejected; counts toward MAX_TRIES like a filing (without it one fact whose source is judged not relevant was offered and rejected 300+ times an hour)
    if 'not_fileable' not in have:
        c.execute('CREATE TABLE IF NOT EXISTS not_fileable (key TEXT, kind TEXT, n INTEGER, reason TEXT, sentence TEXT, worker TEXT, at REAL, PRIMARY KEY (key, kind, n))')
    return c


REASONS = ('rule_rejected', 'source_not_employer', 'no_source_date', 'no_scale', 'other')      # why a fact is "tried, not fileable"


def validate(key, kind, n, sent, support):
    """The problems the filer would find with one sentence for one fact (empty: it would be accepted); nothing is written. The same checks as file_sheet."""
    import lean_db as L
    import evidence as EV
    import cleanup as C
    import cite_tail as CT
    import qol_ratings as QR
    import financials as FIN
    todo = json.loads(TODO.read_text())
    f = {(x['kind'], x['n']): x for x in todo.get(key, {}).get('facts', [])}.get((kind, int(n)))
    # 2026-11-30: one source often holds several figures (revenue, expenses, net assets, earnings) planned under the SAME (kind, n); the dict above keeps only the last, so a sentence stating the others was refused for lacking that last one. A financial sentence is accepted when it states ANY figure planned for that source.
    _figs = [x.get('figure') for x in todo.get(key, {}).get('facts', []) if x['kind'] == kind and x['n'] == int(n) and x.get('figure')]
    if kind == 'financial' and _figs:      # 2026-11-30: only figures the org summary does not state yet (the plan is a snapshot: a figure filed since stays in it, and a paraphrase of a figure the summary already holds was filed 7 times for one source)
        try:
            _sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
            _row = _sdb.execute('SELECT ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            _sdb.close()
            _have = FIN.kinds_in(_row[0] or '') if _row else set()
            _figs = [g for g in _figs if g not in _have] or _figs[-1:]
        except Exception:
            pass
    if not f:
        return ['that kind and source number is not one of the planned facts of this employer (run plan)']
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0]
    sdb.close()
    byn = {int(a.get('n') or 0): a for a in EV.items(key)}
    sent = re.sub(r'\s+', ' ', sent).strip()
    probs = C.fix_problems(sent, support, byn, set(), name, f['field'])
    cited = {int(x) for grp in L.CITATION.findall(sent) for x in re.findall(r'\d+', grp)}
    if f['n'] not in cited:
        probs.append(f'cite the source number [{f["n"]}] of the fact')
    if CT.violates(sent):
        probs.append('put the citation marker(s) at the very end of the sentence, before the full stop')
    if len(L.split_sentences(sent)) != 1:
        probs.append('exactly one sentence')
    if kind == 'qolrating' and not (QR.label_of(f['site']) in sent.lower() and any(abs(x - f['rating']) <= 0.051 for x in [float(y) for y in QR.NUM.findall(sent)])):
        probs.append(f'name {f["site"]} and state its rating {f["rating"]}')
    if kind == 'financial' and not (any(FIN.KINDS[g].search(sent) for g in (_figs or [f['figure']])) and FIN.MONEY.search(sent)):
        probs.append(f'state the {" or the ".join(_figs or [f["figure"]])} with its money figure')
    return probs


def _stored_date(key, n):
    """'YYYY-MM' (or 'YYYY') when source [n] of the employer carries a date the review / negative-article rules accept (its stored date, or the page's own 'updated' text), else ''."""
    try:
        import evidence as _EVD
        import review_dates as _RDD
        it = next((x for x in _EVD.items(key) if int(x.get('n') or 0) == int(n)), None)
        d = _RDD.source_date(it) if it else None
        if not d and it:
            import review_format as _RFD
            d = _RFD.updated_of(it)
        return (f'{d[0]}-{d[1]:02d}' if d[1] else str(d[0])) if d else ''
    except Exception:
        return ''


def record_not_fileable(key, kind, n, reason, sentence='', worker=''):
    """Stores "tried, not fileable" (the owner, 2026-11-16): the coverage checks exempt the item; reversible with reopen."""
    assert kind in ('qolrating', 'qolfinding', 'impactverified', 'impactdoeswell', 'floor', 'financial'), 'kind must be qolrating, qolfinding, impactverified, impactdoeswell, floor or financial'      # financial: the owner's yes, 2026-11-25 (popup): a figure the writers tried and could not honestly state is recorded and excused from the financial check
    assert reason in REASONS, 'reason must be one of ' + ', '.join(REASONS)
    if reason == 'no_source_date':      # the owner, 2026-11-27: 6,000 dated sources were recorded as 'no date' because the writers saw only the excerpt: a source with a STORED date is never 'no_source_date'
        _d = _stored_date(key, n)
        if _d:
            raise ValueError(f'source [{n}] has a stored date ({_d}): file the sentence with its month and year ("updated Month YYYY"); no_source_date is refused for a dated source')
    c = _db()
    c.execute('INSERT OR REPLACE INTO not_fileable (key, kind, n, reason, sentence, worker, at) VALUES (?,?,?,?,?,?,?)', (key, kind, int(n), reason, sentence[:400], worker, time.time()))
    c.commit()      # optimize go green (2026-11-19): COMMIT BEFORE the flip below: item_judge.flip opens a second connection and writes, which waited on THIS uncommitted insert for its whole 120 s timeout while this process held the database write lock (every writer in the system queued behind it: nothing was filed for hours)
    if kind in ('impactverified', 'impactdoeswell', 'qolfinding'):      # the owner, 2026-11-18: "flip any item that gets rejected during rewrite from judged yes to judged no": an item a writer could not file is not critical (and not a match when its source was not the employer); ratings are not flipped: a rating judged not a match must not be stated in a summary
        try:
            import item_judge as _IJ
            _IJ.flip(key, n, not_a_match=(reason == 'source_not_employer'))
        except Exception:
            pass
    c.commit()


def match_rating_source(items, lab, rating, nrev):
    """The stored finding a review-site reading came from: the site's own host, and its rating written any usual way (4, 4.0, 3.75) or else its review count."""
    forms = {str(rating), f'{rating:.1f}', f'{rating:g}', f'{rating:.2f}'}
    cands = [x for x in items if lab in str(x.get('domain') or '').lower() or lab in str(x.get('url') or '').lower()]
    for x in cands:
        text = ' '.join(str(x.get(f) or '') for f in ('title', 'excerpt', 'passage'))
        if any(f in text for f in forms):
            return x
    for x in cands:
        text = ' '.join(str(x.get(f) or '') for f in ('title', 'excerpt', 'passage'))
        if nrev and (str(nrev) in text or f'{int(nrev):,}' in text):
            return x
    return None


def _plan_ctx():
    import item_judge as IJ
    return {'staff': IJ.selector('staff'), 'impact': IJ.selector('impact'), 'rating': IJ.no_set('rating')}


def _facts_of(key, name, org, qol, imp, ctx):
    """The facts go green flags for ONE employer right now (2026-11-30: factored out of plan() so prewarm can rebuild any flagged employer's entry; the stored plan went stale when the item judge rated more sources relevant and the pools served sources go green no longer asked for)."""
    import evidence as EV
    import qol_ratings as QR
    import qol_reviews as Q
    import qol_findings as QF
    import financials as FIN
    NO_STAFF, NO_IMPACT, NO_RATING = ctx['staff'], ctx['impact'], ctx['rating']
    items = EV.items(key)
    facts = []
    # review-site ratings
    miss = QR.missing_for(qol, QR.required_readings(key, NO_RATING, qol), QR.SMALL_MIN)
    for lab, rating, nrev in miss:
        src = None      # the owner, 2026-11-18: the reading's OWN source first (qol_reviews.readings_src, the one the audit and the rating judge use): a recorded "tried, not fileable" is keyed by that source number, so planning a different item (a text re-match) left the exemption on the wrong source and the audit kept flagging it
        for _h, _r, _n, _s in Q.readings_src(key):
            if (key, _s) in NO_RATING:
                continue      # 2026-11-22: a reading whose source the rating judge excused is not what the audit asks for (BrainPOP: glassdoor.co.in judged no, glassdoor.com.hk still required): plan the SAME source the audit counts
            if QR.label_of(_h) == lab and abs(float(_r) - float(rating)) < 0.051 and _n == nrev:
                src = next((x for x in items if int(x.get('n') or 0) == int(_s)), None)
                break
        if not src:
            src = match_rating_source(EV.relevant_items(key), lab, rating, nrev)      # 2026-11-30: only judge-matched sources (the owner: every test that forces facts uses judge-matched, non-excused sources); the text re-match used to pick among ALL items
        if src:
            facts.append({'kind': 'qolrating', 'field': 'qol', 'n': int(src.get('n') or 0), 'label': f'{lab} rating {rating} out of 5 from {nrev} reviews', 'excerpt': str(src.get('excerpt') or src.get('passage') or '')[:420], 'site': lab, 'rating': rating})
    # staff-experience findings (at most 4 an employer, within the cap)
    if len(qol or '') + QF.SENTENCE_ROOM <= QF.QOL_CAP:      # the same near-the-cap room as the audit (3 sentences, the owner 2026-11-18), not a private 160
        for x in QF.missing_findings(qol, items, name, key, NO_STAFF)[:4]:
            facts.append({'kind': 'qolfinding', 'field': 'qol', 'n': int(x.get('n') or 0), 'label': str(x.get('title') or '')[:90], 'excerpt': str(x.get('excerpt') or x.get('passage') or '')[:420]})
    # financial statements
    if len(org or '') + FIN.SENTENCE_ROOM <= FIN.ORG_CAP:
        sk = FIN.source_kinds(EV.relevant_items(key))      # 2026-11-30: the AUDIT's own source set (judge match yes only; planning from ALL items served pools sources 22 and 24 for aliaxis while go green asked for 44, 173 and 195, so 416 employers never cleared)
        _nfs = FIN._nf_for(key)
        sk = {k_: v_ for k_, v_ in ((k_, [x for x in v_ if x[0] not in _nfs]) for k_, v_ in sk.items()) if v_} if _nfs else sk      # a source recorded as tried, not fileable is excused
        have = FIN.kinds_in(org)
        for kind in sorted(k for k in sk if k not in have):
            n_, dom = sk[kind][0]
            src = next((x for x in items if int(x.get('n') or 0) == n_), {})
            facts.append({'kind': 'financial', 'field': 'org', 'n': n_, 'label': f'{kind} figure', 'excerpt': str(src.get('excerpt') or src.get('passage') or '')[:420], 'figure': kind})
    # positive impact things the impact summary does not cover (impact_coverage.py; verified first, then what it does well), only while the summary has room
    import impact_coverage as IC
    if len(imp or '') + IC.SENTENCE_ROOM <= IC.IMPACT_CAP:
        cited_i = {int(n) for n in IC.CITE.findall(imp or '')}
        for n_, cl in IC.classify(items, name, key, NO_IMPACT).items():
            if n_ in cited_i:
                continue
            src = next((x for x in items if int(x.get('n') or 0) == n_), {})
            facts.append({'kind': 'impactverified' if cl == 'verified' else 'impactdoeswell', 'field': 'impact', 'n': n_, 'label': str(src.get('title') or '')[:90], 'excerpt': str(src.get('excerpt') or src.get('passage') or '')[:420]})
    import floor_sources as FS      # the owner, 2026-11-19: an employer under a length floor with outstanding citable sources (floor_sources.py, go green step 5): up to 4 of them, most important first, into the field under its floor
    _under, _left, _fitems = FS.one(key, org, imp, qol)
    if _under and _left:
        for n_ in _left[:4]:
            src = _fitems[n_]
            _fld = FS.field_for(src, _under)      # 2026-12-04: the field by the source's TYPE; a source no under-floor field can take is not served (it was forced into _under[0] and the filer refused it as off topic)
            if not _fld:
                continue
            facts.append({'kind': 'floor', 'field': _fld, 'n': n_, 'label': str(src.get('title') or '')[:90], 'excerpt': str(src.get('excerpt') or src.get('passage') or '')[:420]})
    return facts



def plan(only=None):      # only = a set of employer keys: re-plan just those and merge them into the stored plan (2026-11-22: one employer under its floor no longer costs a 10-minute full rebuild)
    import lean_db as L
    import item_judge as IJ
    NO_STAFF, NO_IMPACT = IJ.selector('staff'), IJ.selector('impact')
    NO_RATING = IJ.no_set('rating')
    import evidence as EV
    import qol_ratings as QR
    import qol_reviews as Q
    import qol_findings as QF
    import financials as FIN
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    todo = {}
    _ctx = _plan_ctx()
    for key, name, org, qol, imp in s.execute('SELECT employer_key, name, ai_summary, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache'):
        if key not in G:
            continue
        if only is not None and key not in only:
            continue
        facts = _facts_of(key, name, org, qol, imp, _ctx)
        if facts:
            todo[key] = {'name': name or key, 'facts': facts}
    if only is not None:
        _old = json.loads(TODO.read_text()) if TODO.exists() else {}
        for _k in only:
            _old.pop(_k, None)
        _old.update(todo)
        todo = _old
    TODO.write_text(json.dumps(todo))
    print(f'{len(todo)} employers, {sum(len(v["facts"]) for v in todo.values())} facts to add (qol ratings {sum(1 for v in todo.values() for f in v["facts"] if f["kind"] == "qolrating")}, qol findings {sum(1 for v in todo.values() for f in v["facts"] if f["kind"] == "qolfinding")}, financial {sum(1 for v in todo.values() for f in v["facts"] if f["kind"] == "financial")})')


RETRY_AFTER = 30 * 60      # a fact logged this recently is waiting for its rescore; older and still missing from the plan means the filing never reached the summary
MAX_TRIES = 3
TRY_WINDOW = 6 * 3600      # only filings of the last 6 hours count toward MAX_TRIES


def open_map(todo, kinds=None, c=None):
    """{key: [open facts]} (the owner, 2026-11-17: 'done' must mean the fact reached the summary): the todo is the plan of facts MISSING from the summaries; a fact is open again unless its filing was logged in the last 30 minutes (its rewrite is being scored), its employer has a staged rewrite, or it was tried 3 times (then the writers record it as not fileable). Facts logged long ago that are still missing (a staged rewrite that was discarded, overwritten or rejected at commit) are offered again."""
    import rewrite as RW
    own = c is None
    if own:
        c = _db()
    now = time.time()
    seen = {}
    for k, kd, n_, cnt, last in c.execute('SELECT key, kind, n, COUNT(*), MAX(at) FROM addfacts_log WHERE at > ? GROUP BY key, kind, n', (now - TRY_WINDOW,)):      # the owner, 2026-11-18: the retry limit (MAX_TRIES) counts RECENT filings only; a fact filed 3 times long ago whose sentence later vanished (staged rewrites of the old protocol, dedupe, cleanup) was excluded for good while go green still flagged it
        seen[(k, kd, int(n_))] = (cnt, last)
    try:
        for k, kd, n_, cnt, last in c.execute('SELECT key, kind, n, COUNT(*), MAX(at) FROM addfacts_rejects WHERE at > ? GROUP BY key, kind, n', (now - TRY_WINDOW,)):      # vetting rejections are tries too
            c0, l0 = seen.get((k, kd, int(n_)), (0, 0))
            seen[(k, kd, int(n_))] = (c0 + cnt, max(l0, last) if c0 else 0)      # a rejection never waits for a rescore: only filings do
    except Exception:
        pass
    _norel = {}      # 2026-11-30: the plan is a snapshot; a source the judge has since rated relevant: no (or a dead link) can never be cited (vet rejects it), so its facts are not offered: they were retried 300+ times an hour
    try:
        import judge_rubric as _JR
        for _k, _n in c.execute('SELECT key, n FROM item_ratings WHERE match = 0 AND rhash = ?', (_JR.hash12(),)):
            _norel.setdefault(_k, set()).add(int(_n))
    except Exception:
        _norel = {}
    out = {}
    for k, v in todo.items():
        fs_ = []
        for f in v['facts']:
            if kinds and f['kind'] not in kinds:
                continue
            if int(f['n']) in _norel.get(k, ()):
                continue
            cnt, last = seen.get((k, f['kind'], int(f['n'])), (0, 0))
            if cnt >= MAX_TRIES or (cnt and now - last < RETRY_AFTER):
                continue
            fs_.append(f)
        if fs_:
            out[k] = fs_
    if own:
        c.close()
    return out


_LIVE = {'at': 0}
_STALE = {}


def _live_setup():
    """The audits' own selectors, built once per 5 minutes (the claim and the self-test judge employers with go green's own per-employer functions)."""
    if time.time() - _LIVE['at'] < 300 and _LIVE.get('ok'):
        return
    import item_judge as IJ
    import qol_ratings as QR
    import qol_findings as QF
    import impact_coverage as IC
    QR._NO['no'] = IJ.no_set('rating')
    QF._NO['sel'] = IJ.selector('staff')
    IC._NO['sel'] = IJ.selector('impact')
    _LIVE['at'] = time.time()
    _LIVE['ok'] = True


def live_kinds(key, name, qol, imp):
    """{the fact kinds go green's step 6 audits flag for this employer RIGHT NOW}: it runs the audits' own per-employer functions (qol_ratings._qr_one, qol_findings._qf_one, impact_coverage._ic_one), so what a pool serves can never differ from what green reports (the owner, 2026-11-17: 'the daemon was picking different employers than the go green script')."""
    import qol_ratings as QR
    import qol_findings as QF
    import impact_coverage as IC
    _live_setup()
    out = set()
    if QR._qr_one((key, qol))[2]:
        out.add('qolrating')
    if QF._qf_one((key, qol, name))[3]:
        out.add('qolfinding')
    try:
        import floor_sources as FS
        import sqlite3 as _sq
        import lean_db as _L
        _s = _sq.connect(f'file:{_L.SERVER_DB}?mode=ro', uri=True, timeout=60)
        try:
            _o = _s.execute('SELECT ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        finally:
            _s.close()
        _u, _l, _i = FS.one(key, (_o[0] if _o else ''), imp, qol)
        if _u and _l:
            out.add('floor')
    except Exception:
        pass
    try:      # financial statements in the org summary (go green step 6, financials.py): the audit's own per-employer function decides
        import financials as FIN
        import sqlite3 as _sq2
        import lean_db as _L2
        _s2 = _sq2.connect(f'file:{_L2.SERVER_DB}?mode=ro', uri=True, timeout=60)
        try:
            _o2 = _s2.execute('SELECT ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        finally:
            _s2.close()
        if FIN._fin_one((key, (_o2[0] if _o2 else '')))[2]:
            out.add('financial')
    except Exception:
        pass
    r = IC._ic_one((key, imp, name))
    if r[5]:
        out.add('impactverified')
    if r[7]:
        out.add('impactdoeswell')
    return out


def serve_keys(candidates, live, n):
    """(served, dropped): the first n candidate employers go green still flags (live(key) -> the kinds it flags now, None when unknown), each with the kinds both the plan and green flag; an employer green no longer flags is dropped from the plan (a stale snapshot never decides who is served)."""
    served, dropped = [], []
    for k, facts in candidates:
        lk = live(k)
        if lk is None:
            served.append((k, facts))
        else:
            fs = [f for f in facts if f['kind'] in lk]
            if fs:
                served.append((k, fs))
            else:
                dropped.append(k)
        if len(served) >= n:
            break
    return served, dropped


def fact_importance(key, nums):
    """{source n: importance 1-10} the shared judge gave these search results of the employer under the latest rubric (0 when not judged or not a match): the addfacts sheet sorts by it."""
    out = {}
    try:
        import judge_rubric as JR
        c = _db()
        h = JR.hash12()
        for n in nums:
            r = c.execute('SELECT importance FROM item_ratings WHERE key = ? AND n = ? AND rhash = ? AND match = 1', (key, int(n), h)).fetchone()
            out[int(n)] = int(r[0]) if r and r[0] is not None else 0
    except Exception:
        pass
    return out


def order_facts(facts, cited_by_field, importance):
    """The facts of one employer in the order the writer sees them: sorted by the judge's importance, highest first (ties by source number), then the facts whose source another summary already cites moved to the back; each group keeps its importance order."""
    return sorted(facts, key=lambda f: (1 if cited_elsewhere(f, cited_by_field) else 0, -importance.get(int(f['n']), 0), int(f['n'])))


def cited_elsewhere(fact, cited_by_field):
    """The other summaries of the employer that already cite this fact's source (the owner, 2026-11-18: "mark evidence already cited elsewhere in the summary so the addfacts writers know to avoid it unless that is the only evidence left"). [] when none does."""
    return [fld for fld in ('qol', 'org', 'impact') if fld != fact['field'] and int(fact['n']) in cited_by_field.get(fld, ())]


_WORD = re.compile(r"[a-z0-9][a-z0-9'\-]{4,}")


def _closest_stated(summary, source_text):
    """The sentence of `summary` whose distinctive words (5+ letters) are mostly found in the fact's source text: the summary probably already states this fact (a hint on the claim sheet; '' when none is close)."""
    import lean_db as L
    src = set(_WORD.findall((source_text or '').lower()))
    best, best_r = '', 0.0
    for sent in L.split_sentences(summary or ''):
        w = set(_WORD.findall(sent.lower()))
        if len(w) < 4:
            continue
        r = len(w & src) / len(w)
        if r > best_r:
            best, best_r = sent, r
    return best[:220] if best_r >= 0.6 else ''


_RATING_FIG = re.compile(r'\b\d(?:\.\d{1,2})?\s*(?:out of 5|/\s*5|stars?)\b|\brating\b', re.I)


def autoexcuse_reason(fact, summaries):
    """('other', note) when the fact's own summary already covers it (the owner, 2026-11-21: "excuse sources that already state things that the summary already covers"); None otherwise. Conservative on purpose:
    - a review-site rating (qolrating): the QoL summary already has a sentence naming the same site with a rating figure (writers recorded these as "already stated" after reading them, 690 an hour);
    - an impact / staff item (impactverified, impactdoeswell, qolfinding): the summary already has a sentence (citing any source) built from at least 60% of the fact's distinctive words (_closest_stated) that also holds every figure of 3+ digits in the fact's label."""
    kind = fact.get('kind')
    text = summaries.get(fact.get('field')) or ''
    if not text:
        return None
    if kind == 'qolrating':
        label = (fact.get('label') or '').lower()
        site = re.split(r'\s+(?:rating|score)\b', label)[0].strip()
        if not site or len(site) < 3:
            return None
        for sent in L_split(text):
            low = sent.lower()
            if site in low and _RATING_FIG.search(sent):
                return ('other', 'already stated (auto): ' + sent[:200])
        return None
    if kind in ('impactverified', 'impactdoeswell', 'qolfinding'):
        n = int(fact.get('n') or 0)
        src = (fact.get('label') or '') + ' ' + (fact.get('excerpt') or '')
        hit = _closest_stated(text, src)
        if not hit:
            return None
        figs = set(re.findall(r'\b\d{3,}\b', fact.get('label') or ''))
        if any(f_ not in hit for f_ in figs):
            return None
        return ('other', 'already stated (auto): ' + hit[:200])
    return None


def L_split(text):
    import lean_db as L
    return L.split_sentences(text or '')


def _outstanding(key, name, sums):
    """{(kind, n)} go green flags for this employer RIGHT NOW (the audits' own per-employer functions, so a fact a writer already filed, or the summary already satisfies, is never touched)."""
    import evidence as EV
    import qol_ratings as QR
    import qol_findings as QF
    import impact_coverage as IC
    out = set()
    try:
        r = QR.required_readings(key, QR._NO.get('no'), sums['qol'])
        miss = {m[0] for m in QR.missing_for(sums['qol'], r, QR.SMALL_MIN)}
        if miss:
            for h, rt, nrev, sn in __import__('qol_reviews').readings_src(key):
                if QR.label_of(h) in miss and (nrev or 0) >= QR.SMALL_MIN:
                    out.add(('qolrating', int(sn)))
    except Exception:
        pass
    try:
        items = EV.items(key)
        for x in (QF.missing_findings(sums['qol'], items, name, key, QF._NO['sel']) or []):
            out.add(('qolfinding', int(x.get('n') or 0)))
    except Exception:
        pass
    try:
        cls = IC.classify(EV.items(key), name, key, IC._NO['sel'])
        cited = {int(n) for n in IC.CITE.findall(sums['impact'] or '')}
        for n, c in (cls or {}).items():
            if n not in cited and c in ('verified', 'does_well'):
                out.add(('impactverified' if c == 'verified' else 'impactdoeswell', int(n)))
    except Exception:
        pass
    try:      # 2026-11-30: financial statements (go green step 5): the audit's own per-employer function
        import financials as _FIN
        _r = _FIN._fin_one((key, sums['org'], ','.join(str(x) for x in sorted(_FIN._nf_for(key)))))
        if _r[2]:
            for _lst in _r[2]['sources'].values():
                for _x in _lst:
                    out.add(('financial', int(_x[0])))
    except Exception:
        pass
    return out


def autoexcuse(dry=True, limit=None, kinds=None):
    """One-shot, by hand: records 'tried, not fileable, other' for the facts autoexcuse_reason finds already covered, for the employers go green flags now (reversible with reopen; each note says `already stated (auto)`)."""
    import lean_db as L
    import item_judge as IJ
    todo = json.loads(TODO.read_text()) if TODO.exists() else {}
    flagged = _flagged_keys(max_age=86400)
    _live_setup()
    nf = {k: IJ.not_fileable_set(k) for k in ('impact', 'staff', 'rating')}
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    counts, examples, n_emp = {}, [], 0
    _dbg = {}
    _tc = _db()      # 2026-11-30: writers' tries per fact (filings that never reached the audit + vetting rejections) in the last TRY_WINDOW
    tries = {}
    for _tbl in ('addfacts_log', 'addfacts_rejects'):
        for _k, _kd, _n, _c in _tc.execute(f'SELECT key, kind, n, COUNT(*) FROM {_tbl} WHERE at > ? GROUP BY key, kind, n', (time.time() - TRY_WINDOW,)):
            tries[(_k, _kd, int(_n))] = tries.get((_k, _kd, int(_n)), 0) + _c
    _tc.close()
    for key, v in todo.items():
        if flagged is not None and key not in flagged:
            continue
        r = s.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not r:
            continue
        sums = {'org': r[0] or '', 'impact': r[1] or '', 'qol': r[2] or ''}
        now_out = _outstanding(key, v.get('name') or key, sums)
        _dbg['considered'] = _dbg.get('considered', 0) + 1
        _dbg['flagged_fin'] = _dbg.get('flagged_fin', 0) + any(k_ == 'financial' for k_, _ in now_out)
        _dbg['flagged_fin_tried3'] = _dbg.get('flagged_fin_tried3', 0) + any(k_ == 'financial' and tries.get((key, k_, n_), 0) >= MAX_TRIES for k_, n_ in now_out)
        did = False
        for f in v.get('facts', []):
            if kinds and f.get('kind') not in kinds:
                continue
            try:
                n = int(f.get('n') or 0)
            except Exception:
                continue
            cat = IJ.FACT_KIND.get(f.get('kind'))
            if cat and (key, n) in nf.get(cat, ()):
                continue
            if (f.get('kind'), n) not in now_out:
                continue      # not flagged by go green now: nothing to excuse
            res = autoexcuse_reason(f, sums)
            if not res and tries.get((key, f.get('kind'), n), 0) >= MAX_TRIES:      # writers tried it MAX_TRIES times in the window and go green still flags it: recorded as tried, not fileable (the owner's 2026-11-16 path), never retried forever
                res = ('other', f'tried {tries[(key, f.get("kind"), n)]} times in {TRY_WINDOW // 3600} hours without the fact reaching the summary (auto)')
            if not res:
                continue
            counts[f['kind']] = counts.get(f['kind'], 0) + 1
            did = True
            if len(examples) < 6:
                examples.append(f'{key} [{f["kind"]} {n}]: {res[1][:150]}')
            if not dry:
                record_not_fileable(key, f['kind'], n, res[0], res[1], worker='autoexcuse')
            if limit and sum(counts.values()) >= limit:
                break
        n_emp += did
        if limit and sum(counts.values()) >= limit:
            break
    s.close()
    print(json.dumps({'dry': dry, 'employers': n_emp, 'excused': counts, 'examples': examples, 'debug': _dbg}))


_FLAGGED_FILE = HERE / 'work' / 'addfacts_flagged.json'


def _flagged_keys(max_age=3600):
    """{employer key} go green flagged at the last `prewarm` (None when there is no fresh scan). optimize go green (2026-11-21): a claim walked up to 60 employers in 3 s of the plan, thousands of them already satisfied, so pools got NO MORE WORK with 2,700 employers flagged."""
    try:
        d = json.loads(_FLAGGED_FILE.read_text())
        if time.time() - float(d.get('at', 0)) < max_age:
            return set(d.get('keys', []))
    except Exception:
        pass
    return None


def audit_flagged(max_age=None):
    """{employer key: {kinds}} go green's OWN step 4 audits flag, read from the files each audit run leaves (flagged_out.py: work/flagged_<kind>.json, written at the end of qol_ratings / qol_findings / impact_coverage / financials / floor_sources `audit()`, which go green's audit step runs through chunkmemo). The claim NEVER runs an audit (2026-12-04: five audits inside one daemon call hit the 30 s probe limit): a file of any age is served, the next go green run refreshes it. Before the first audit run leaves its files, the last v2 snapshot is read instead."""
    import flagged_out as FO
    out = {}
    got = False
    for kind, kinds in (('qolrating', ('qolrating',)), ('qolfinding', ('qolfinding',)), ('impact', ('impactverified', 'impactdoeswell')), ('financial', ('financial',)), ('floor', ('floor',))):
        r = FO.read(kind)
        if r is None:
            continue
        got = True
        for k in r[0]:
            out.setdefault(k, set()).update(kinds)
    if not got:
        try:
            d = json.loads(_FLAGGED_FILE.read_text())
            if d.get('v') == 2:
                out = {k: set(v) for k, v in d['kinds'].items()}
        except Exception:
            pass
    return out


def _merge_plan(entries):
    """Merges {key: {'name', 'facts'}} into the stored plan (atomic replace; the filer and `try` read the facts of a claimed employer from it)."""
    if not entries:
        return
    todo = json.loads(TODO.read_text()) if TODO.exists() else {}
    todo.update(entries)
    _tmp = TODO.with_suffix(f'.{os.getpid()}.tmp')      # 2026-12-15: one temp file per process (parallel claims shared one '.tmp' and interleaved their writes, leaving trailing data that broke every claim)
    _tmp.write_text(json.dumps(todo))
    os.replace(_tmp, TODO)


def prewarm(limit=None):
    """One-shot, by hand (no loop): runs live_kinds (go green's own per-employer functions) over the plan and writes the employers it flags now to work/addfacts_flagged.json, which claim() then walks instead of the whole plan."""
    # 2026-11-30: scans EVERY visible employer (not only the stored plan's keys: an employer go green began to flag after the plan was built was never served) and refreshes the plan entry of each flagged employer whose facts differ from what go green flags now (the item judge keeps rating sources relevant, so the snapshot went stale: pools were served sources 22 and 24 while the audit asked for 44, 173 and 195)
    import lean_db as L
    todo = json.loads(TODO.read_text()) if TODO.exists() else {}
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    ctx = _plan_ctx()
    sig = lambda fs: sorted((f['kind'], int(f['n']), f.get('figure') or '') for f in fs)
    keys, n, changed, added = [], 0, 0, 0
    _fl = _flagged_keys(max_age=10 ** 9) or set()
    _scope = None if '--all' in sys.argv else (set(todo) | _fl)      # default: the plan's employers and the ones flagged last time (about 4,400, minutes); --all scans every visible employer (29,000, 10+ minutes) to find employers go green began to flag after the plan was built
    for k, name, org, qol, imp in s.execute('SELECT employer_key, name, ai_summary, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache').fetchall():
        if k not in G or (_scope is not None and k not in _scope):
            continue
        if limit and n >= limit:
            break
        try:
            lk = live_kinds(k, name, qol, imp)
        except Exception:
            lk = {'x'}
        n += 1
        if not lk:
            continue
        keys.append(k)
        try:
            fresh = _facts_of(k, name, org, qol, imp, ctx)
        except Exception:
            fresh = None
        if fresh is not None and sig(fresh) != sig(todo.get(k, {}).get('facts', [])):
            if k in todo:
                changed += 1
            else:
                added += 1
            if fresh:
                todo[k] = {'name': name or k, 'facts': fresh}
            else:
                todo.pop(k, None)
    s.close()
    if changed or added:
        _tmp = TODO.with_suffix(f'.{os.getpid()}.tmp')      # 2026-12-15: one temp file per process (parallel claims shared one '.tmp' and interleaved their writes, leaving trailing data that broke every claim)
        _tmp.write_text(json.dumps(todo))
        os.replace(_tmp, TODO)
    _FLAGGED_FILE.write_text(json.dumps({'at': time.time(), 'keys': keys}))
    print(json.dumps({'scanned': n, 'flagged': len(keys), 'planRefreshed': changed, 'planAdded': added}))


def claimable_count(kinds=None):
    """How many employers go green's audits flag that a claim could serve now: not leased, and not looked at and passed over in the last 20 minutes (2026-12-05: the pending-jobs count kept listing such employers and empty lanes were launched)."""
    now = time.time()
    busy = {k for (k,) in _db().execute('SELECT key FROM addfacts_claims WHERE at > ?', (now - TTL,))}
    return sum(1 for k, v in audit_flagged().items() if k not in busy and now - _STALE.get(k, 0) > 1200 and (not kinds or (v & set(kinds))))


def claim(worker, n=6, kinds=None):
    import lean_db as L
    c = _db()
    now = time.time()
    _aud = audit_flagged()      # go green's own audits decide WHO is served; the stored plan is only where the filer finds an employer's facts
    todo = {}      # the facts of the employers looked at (built live by the audits' own selectors, never read from the plan snapshot)
    busy = {k for (k,) in c.execute('SELECT key FROM addfacts_claims WHERE at > ?', (now - TTL,))}
    _s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    _ctx = _plan_ctx()
    import random as _rnd
    _keys = [k for k in _aud if k not in busy and now - _STALE.get(k, 0) > 1200 and (not kinds or (_aud[k] & set(kinds)))]
    _rnd.shuffle(_keys)      # concurrent claims start at different employers

    def _live(k):
        try:
            r = _s.execute('SELECT name, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone()
            return live_kinds(k, r[0], r[1], r[2]) if r else set()
        except Exception:
            return None      # the live check failed: serve what the audit flagged rather than stall the pool
    _served, _dropped = [], []
    _SIG = {}
    # 2026-12-11 (the owner's goal: do not sit on a handful of employers in step 4 for hours): the cap the negatives and what-it-does pools already have. An employer served
    # MAX_SHEETS sheets in a day with its summaries unchanged (nothing was filed) is not offered again until they change or the day passes (Genuine Parts, Granite, Canon and
    # American Red Cross drew 28 to 38 refused drafts each in a day).
    _so = __import__('writer_prompts').served_out(c, 'addfacts_claims')
    _t_walk = time.time()
    for _i in range(0, len(_keys), 12):      # lazily, 12 employers at a time, until n are served (a 1.5 s budget)
        _chunk = {}
        for k in _keys[_i:_i + 12]:
            if _chunk and time.time() - _t_walk > 1.5:      # hard time budget (2026-12-04: a daemon call is judged by CPU, 1 to 3 s): serve what is built, the pool loops
                break
            r = _s.execute('SELECT name, ai_summary, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone()
            if not r:
                continue
            _sg = __import__('hashlib').sha1('\x00'.join((r[1] or '', r[2] or '', r[3] or '')).encode('utf-8', 'replace')).hexdigest()[:16]
            if _so.get(k) == _sg:
                continue
            _SIG[k] = _sg
            try:
                fs_ = _facts_of(k, r[0], r[1], r[2], r[3], _ctx)
            except Exception:
                continue
            if fs_:
                _chunk[k] = {'name': r[0] or k, 'facts': fs_}
            else:
                _dropped.append(k)      # the audit's flag is gone (a summary changed since): not served
        todo.update(_chunk)
        _sv, _dr = serve_keys(list(open_map(_chunk, kinds, c).items()), _live, n - len(_served))
        _served += _sv
        _dropped += _dr
        if len(_served) >= n or time.time() - _t_walk > 1.5:
            break
    _s.close()
    _STALE.update({k: now for k in _dropped})      # green does not flag it any more: skipped for 20 minutes (the 38 MB plan itself is rebuilt by the daemon's refresh)
    _open = dict(_served)
    _merge_plan({k: todo[k] for k, _ in _served})
    open_facts = lambda k: _open.get(k, [])
    keys = [k for k, _ in _served][:n]
    if not keys:
        return None
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    sid = f'af{int(now)}-{worker}'
    for k_ in keys:
        __import__('writer_prompts').lease(c, 'addfacts_claims', k_, worker, sid, _SIG.get(k_, ''))      # optimize go green (2026-11-19): ALL the leases in one short transaction BEFORE the sheet is built (the insert sat inside the per-employer loop, so the write lock was held for the whole heavy sheet build and every filing queued behind it)
    c.commit()
    blocks = []
    for k in keys:
        org, qol, imp = s.execute('SELECT ai_summary, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone() or ('', '', '')
        lines = [f'## {k}', f'EMPLOYER: {todo[k]["name"]}', f'QOL SUMMARY NOW ({len(qol or "")} of {CAPS["qol"]} characters): {qol}', f'ORG SUMMARY NOW ({len(org or "")} of {CAPS["org"]} characters): {(org or "")[-700:]}', 'FACTS TO ADD (one cited sentence for each; the MOST IMPORTANT evidence comes FIRST: sorted by the judge\'s importance rating 1-10, unmarked facts before ones already cited elsewhere):']
        _of = open_facts(k)
        _cbf = {'qol': {int(x) for x in re.findall(r'\[(\d+)\]', qol or '')}, 'org': {int(x) for x in re.findall(r'\[(\d+)\]', org or '')}, 'impact': {int(x) for x in re.findall(r'\[(\d+)\]', imp or '')}}
        _imp = fact_importance(k, [f_['n'] for f_ in _of])
        _of = order_facts(_of, _cbf, _imp)      # the owner, 2026-11-18: by the judge's importance (most important first), then the facts whose source another summary already cites moved to the back (each group keeps its importance order)
        if any(f['field'] == 'impact' for f in _of):      # the owner, 2026-11-18: the impact facts go into a summary the writer was never shown (the sheet held only the QoL and org summaries), so 80% of the rejections were "repeats a sentence the summary already holds"
            lines.insert(4, f'IMPACT SUMMARY NOW ({len(imp or "")} of {CAPS["impact"]} characters): {imp}')
        _now = {'qol': qol or '', 'org': org or '', 'impact': imp or ''}
        try:      # the owner, 2026-11-27: the sheet shows each source's STORED date (the writers read only the excerpt, saw no date, and recorded 3,124 dated sources as 'no_source_date')
            import evidence as _EVD
            _sdates = {int(x.get('n') or 0): str(x.get('date') or '') for x in _EVD.items(key)}
        except Exception:
            _sdates = {}
        for i, f in enumerate(_of, 1):
            _dup = _closest_stated(_now.get(f['field'], ''), f['label'] + ' ' + f['excerpt'])
            _ce = cited_elsewhere(f, _cbf)
            _ip = _imp.get(int(f['n']), 0)
            lines.append(f'  {i}. [{f["kind"]}] goes in the {f["field"].upper()} summary; cite [{f["n"]}]; importance {_ip}/10; {f["label"]}; source text: {f["excerpt"]}' + (f'  SOURCE DATE (stored): {_sdates[int(f["n"])]}' if _sdates.get(int(f['n'])) else '') + (f'  ALREADY STATED? the summary already says: "{_dup}" : if that is this fact, do not file a second sentence for it, record it as tried, not fileable (reason other)' if _dup else '') + (f'  ALREADY CITED in the {" and ".join(x.upper() for x in _ce)} summary: this source is already used elsewhere, so file this fact ONLY when it is the last open fact of this employer; otherwise record it as tried, not fileable (reason other)' if _ce else ''))
        _dh = __import__('dropped_hint').hint_block(k)      # 2026-12-04: what was dropped for a fault is never written again
        if _dh:
            lines.append(_dh)
        blocks.append('\n'.join(lines) + '\n')
    c.commit()
    path = HERE / 'work' / f'{sid}.md'
    path.parent.mkdir(exist_ok=True)
    path.write_text(__import__('writer_prompts').block() + '\n'.join(blocks))      # 2026-12-04: the compact rule block every writer sheet starts with (writer_prompts.py; go green step 4 asserts every accepted rule is covered)
    (HERE / 'work' / f'{sid}.keys.json').write_text(json.dumps(keys))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(HERE / 'work' / f'{sid}.jsonl'), 'count': len(keys)}


def release(sheet):
    c = _db()
    c.execute('UPDATE addfacts_claims SET at = 0 WHERE sheet = ?', (sheet,))      # the row stays: its try count survives the release
    c.commit()
    print('released')


def file_sheet(sheet, path, worker=''):
    import lean_db as L
    import evidence as EV
    import cleanup as C
    import cite_tail as CT
    import qol_ratings as QR
    import financials as FIN
    import vet as VET      # admission vetting: every proposed summary is audited here, before it is written (the owner, 2026-11-16)
    todo = json.loads(TODO.read_text())
    keys = json.loads((HERE / 'work' / f'{sheet}.keys.json').read_text())
    c = _db()
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    db = c      # ONE connection to the lean database: a second one hit 'database is locked' on its own uncommitted write (2026-11-15 pilot)
    done, bad = 0, []
    nf_done = 0
    staged_n = 0
    W_SDB, W_DB = [], []
    by_key = {}
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        try:
            g = json.loads(line)
            assert g['key'] in keys
            if g.get('notfileable'):      # a fact the writer tried and could not file (the owner, 2026-11-16)
                assert g['notfileable'] in REASONS, 'notfileable must be one of ' + ', '.join(REASONS)
                record_not_fileable(g['key'], g['kind'], g['n'], g['notfileable'], str(g.get('sentence', '')), worker)
                nf_done += 1
                continue
            by_key.setdefault(g['key'], []).append(g)
        except Exception as e:
            bad.append(f'unreadable line: {e}')
    for key, lines in by_key.items():
        items = EV.items(key)
        byn = {int(a.get('n') or 0): a for a in items}
        row = sdb.execute('SELECT name, ai_summary, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        name, org, qol, imp = row
        facts = {(f['kind'], f['n']): f for f in todo.get(key, {}).get('facts', [])}
        _figs_by = {}      # 2026-11-30: every figure planned for one (kind, n) (see validate())
        for _f in todo.get(key, {}).get('facts', []):
            if _f.get('figure'):
                _figs_by.setdefault((_f['kind'], _f['n']), []).append(_f['figure'])
        try:      # only figures the org summary does not state yet (see validate())
            import financials as _FIN
            _have_o = _FIN.kinds_in(org or '')
            _figs_by = {k_: ([g for g in v_ if g not in _have_o] or v_[-1:]) for k_, v_ in _figs_by.items()}
        except Exception:
            pass
        front, back_q, back_o, back_i = [], [], [], []
        _wrote = set()      # 2026-11-30: the fields whose new summary was really written or staged for a rescore (a rejected edit logged its sentences as filed, which burned the fact's tries: MAX_TRIES)
        for g in lines:
            sent = str(g.get('sentence', '')).strip()
            f = facts.get((g.get('kind'), int(g.get('n') or 0)))
            probs = []
            if not f:
                probs.append('that kind and source number is not one of the facts on the sheet')
            else:
                probs = C.fix_problems(sent, str(g.get('support', '')), byn, set(), name, f['field'], lawsuit=g.get('lawsuit'))
                cited = {int(x) for grp in L.CITATION.findall(sent) for x in re.findall(r'\d+', grp)}
                if f['n'] not in cited:
                    probs.append(f'cite the source number [{f["n"]}] of the fact')
                if CT.violates(sent):
                    probs.append('put the citation marker(s) at the very end of the sentence, before the full stop')
                if len(L.split_sentences(sent)) != 1:
                    probs.append('exactly one sentence')
                if f['kind'] == 'qolrating' and not (QR.label_of(f['site']) in sent.lower() and any(abs(x - f['rating']) <= 0.051 for x in [float(y) for y in QR.NUM.findall(sent)])):
                    probs.append(f'name {f["site"]} and state its rating {f["rating"]}')
                if f['kind'] == 'financial' and not (any(FIN.KINDS[g].search(sent) for g in (_figs_by.get((f['kind'], f['n'])) or [f['figure']])) and FIN.MONEY.search(sent)):
                    probs.append(f'state the {" or the ".join(_figs_by.get((f["kind"], f["n"])) or [f["figure"]])} with its money figure')
            if probs:
                bad.append(f'{key}: ' + '; '.join(probs))
                continue
            (front if f['kind'] == 'qolrating' else back_q if f['field'] == 'qol' else back_i if f['field'] == 'impact' else back_o).append((sent, f))
        _ph = re.compile(r'^Not enough evidence was available during \d+ searches\.\s*')      # a summary that was only the placeholder is REPLACED by the new sentences (2026-11-16: the placeholder was left beside them)
        new_qol = ' '.join([x for x, _ in front] + [_ph.sub('', qol or '') if (front or back_q) else (qol or '')] + [x for x, _ in back_q]).strip()
        new_org = ' '.join([_ph.sub('', org or '') if back_o else (org or '')] + [x for x, _ in back_o]).strip()
        new_imp = ' '.join([imp or ''] + [x for x, _ in back_i]).strip()
        for field, new, cap in (('qol', new_qol, CAPS['qol']), ('org', new_org, CAPS['org']), ('impact', new_imp, CAPS['impact'])):
            if (field == 'qol' and (front or back_q)) or (field == 'org' and back_o) or (field == 'impact' and back_i):
                _u = {field: new}
                _vp = VET.admit(key, _u, 'addfacts', sdb)
                if _vp and any('RESCORE REQUIRED' in x for x in _vp):
                    staged_n += 1      # staged for a rescore: not a rejection; the facts are logged and the claim released below
                    _wrote.add(field)
                    continue
                _AUTO = lambda x: ('repeats a sentence' in x) or ("lacks its finding's year" in x)      # the two reasons no rewording can cure: the summary already states it, or the source states no date for the figure (the owner, 2026-11-18)
                if _vp and all(_AUTO(x) for x in _vp):
                    # the owner, 2026-11-18: the summary already states these facts in near-identical words (the vet's duplicate rule), though the audit counts the item as missing because its source number is not cited. No rewording can fix that, so each sentence that
                    # repeats one is recorded as "tried, not fileable" (the owner's 2026-11-16 route) instead of rejecting the whole batch for the writer to retry; the sentences that do not repeat are filed. Probes are quiet (not counted as submissions) and never queue a rescore.
                    _grp = (front + back_q) if field == 'qol' else (back_i if field == 'impact' else back_o)
                    _base = {'qol': qol, 'impact': imp, 'org': org}[field] or ''
                    _keep = []
                    VET._TL.quiet = True
                    VET._TL.noqueue = True
                    try:
                        for _s, _f in _grp:
                            _pr = VET.admit(key, {field: (_s + ' ' + _base) if _f['kind'] == 'qolrating' else (_base + ' ' + _s)}, 'addfacts', sdb)
                            if _pr and all(_AUTO(x) for x in _pr):
                                _undated = all("lacks its finding's year" in x for x in _pr)
                                try:
                                    record_not_fileable(key, _f['kind'], _f['n'], 'no_source_date' if _undated else 'rule_rejected', (('the source states no date for this figure: ' if _undated else 'already stated in the summary: ') + _s)[:300], worker)
                                except ValueError:      # a dated source is never recorded as no_source_date: leave the fact for a retry (the sheet now shows its stored date)
                                    continue
                                nf_done += 1
                            else:
                                _keep.append((_s, _f))
                    finally:
                        VET._TL.quiet = False
                        VET._TL.noqueue = False
                    if len(_keep) == len(_grp):      # no single sentence repeats on its own: the repeat is between the new sentences
                        bad.append(f'{key}: VETTED, rejected: ' + '; '.join(_vp[:4]))
                        continue
                    _kset = {id(x) for x in _keep}
                    front[:] = [x for x in front if id(x) in _kset]
                    back_q[:] = [x for x in back_q if id(x) in _kset]
                    back_i[:] = [x for x in back_i if id(x) in _kset]
                    back_o[:] = [x for x in back_o if id(x) in _kset]
                    if not _keep:
                        continue
                    new = (' '.join([x for x, _ in front] + [_ph.sub('', qol or '') if (front or back_q) else (qol or '')] + [x for x, _ in back_q]).strip() if field == 'qol'
                           else ' '.join([imp or ''] + [x for x, _ in back_i]).strip() if field == 'impact'
                           else ' '.join([_ph.sub('', org or '') if back_o else (org or '')] + [x for x, _ in back_o]).strip())
                    _u = {field: new}
                    _vp = VET.admit(key, _u, 'addfacts', sdb)
                    if _vp and any('RESCORE REQUIRED' in x for x in _vp):
                        staged_n += 1
                        _wrote.add(field)
                        continue
                    if not _vp:
                        new = _u[field]
                if _vp:
                    bad.append(f'{key}: VETTED, rejected: ' + '; '.join(_vp[:4]))
                    continue
                new = _u[field]      # easy errors were corrected by the vetting (citation moved to the end, ...)
            if len(new) > cap:
                bad.append(f'{key}: the {field} summary would pass its {cap}-character cap: the cap is the one reason a fact stays out; keep fewer sentences')
                new = None
            if new is None:
                continue
            if field == 'qol' and (front or back_q):
                _wrote.add('qol')
                W_SDB.append(('UPDATE scraped_employer_cache SET employee_qol_summary = ?, updated_at_ms = ? WHERE employer_key = ?', (new, int(time.time() * 1000), key)))
                W_DB.append(('UPDATE answers SET qol_summary = ? WHERE key = ?', (new, key)))
            if field == 'org' and back_o:
                _wrote.add('org')
                W_SDB.append(('UPDATE scraped_employer_cache SET ai_summary = ?, updated_at_ms = ? WHERE employer_key = ?', (new, int(time.time() * 1000), key)))
                W_DB.append(('UPDATE answers SET org_summary = ? WHERE key = ?', (new, key)))
            if field == 'impact' and back_i:
                _wrote.add('impact')
                W_SDB.append(('UPDATE scraped_employer_cache SET ai_impact_summary = ?, updated_at_ms = ? WHERE employer_key = ?', (new, int(time.time() * 1000), key)))
                W_DB.append(('UPDATE answers SET impact_summary = ? WHERE key = ?', (new, key)))
        for sent, f in front + back_q + back_o + back_i:
            if f['field'] not in _wrote:      # the edit of this field was rejected by the vetting: nothing was written; it is logged as a REJECTED try (addfacts_rejects), never as a filing
                W_DB.append(('INSERT INTO addfacts_rejects (key, kind, n, at) VALUES (?,?,?,?)', (key, f['kind'], f['n'], time.time())))
                continue
            W_DB.append(('INSERT INTO addfacts_log (key, kind, n, sentence, at) VALUES (?,?,?,?,?)', (key, f['kind'], f['n'], sent, time.time())))
            done += 1
        W_DB.append(('UPDATE addfacts_claims SET at = 0 WHERE key = ?', (key,)))
    # every write happens HERE, in two short batches (2026-11-15: the validation above takes minutes and used to hold the write locks of both databases open for all of it, so every other writer's claim waited for the 120 s busy timeout)
    for sql, params in W_SDB:
        sdb.execute(sql, params)
    sdb.commit()
    for sql, params in W_DB:
        db.execute(sql, params)
    db.execute('UPDATE addfacts_claims SET at = 0 WHERE sheet = ?', (sheet,))      # 2026-11-30: the whole sheet is released when its output is filed (an employer the worker had no line for stayed leased up to TTL = 12 minutes, so 1,700 of 2,000 leases were held by finished sheets while the pools ended with NO MORE WORK)
    db.commit()
    print(f'filed {done} sentences for {len(by_key)} employers' + (f'; {staged_n} summaries STAGED for a rescore (counted as filed, nothing more to do)' if staged_n else '') + (f'; recorded {nf_done} tried-not-fileable facts' if nf_done else '') + (f'; REJECTED: ' + ' | '.join(bad) if bad else ''))


def status():
    c = _db()
    todo = json.loads(TODO.read_text()) if TODO.exists() else {}
    log = c.execute('SELECT kind, COUNT(*) FROM addfacts_log GROUP BY kind').fetchall()
    print(json.dumps({'employersToDo': len(todo), 'sentencesFiled': dict(log), 'employersDone': c.execute('SELECT COUNT(DISTINCT key) FROM addfacts_log').fetchone()[0]}))


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['opencount']:      # the daemon asks this in a forked child every 5 minutes: parsing the 38 MB plan inside the daemon competed with its request threads
        _todo = json.loads(TODO.read_text()) if TODO.exists() else {}
        print(len(open_map(_todo, {'qolrating', 'qolfinding', 'impactverified', 'impactdoeswell', 'floor'})))
    elif a[:1] == ['plan']:
        plan(set(json.loads(Path(a[a.index('--keys') + 1]).read_text())) if '--keys' in a else None)
    elif a[:1] == ['claim']:
        r = claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 6, set(a[a.index('--kinds') + 1].split(',')) if '--kinds' in a else None)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['file']:
        file_sheet(a[1], a[2], a[3] if len(a) > 3 else '')
    elif a[:1] == ['try']:      # try KEY KIND N SENTENCE [SUPPORT]
        p = validate(a[1].replace('~', ' '), a[2], a[3], a[4].replace('~', ' '), a[5].replace('~', ' ') if len(a) > 5 else '')      # 2026-12-04: dbc.sh splits on spaces, so key, sentence and support are written with tildes (sentences hold none)
        print('FILEABLE: the filer would accept this sentence' if not p else 'NOT ACCEPTED: ' + ' | '.join(p))
    elif a[:1] == ['notfileable']:      # notfileable KEY KIND N REASON [SENTENCE]
        record_not_fileable(a[1].replace('~', ' '), a[2], a[3], a[4], ' '.join(a[5:]) if len(a) > 5 else '')
        print('recorded: tried, not fileable (the coverage checks exempt it)')
    elif a[:1] == ['park-tried']:      # park-tried [run] [MIN]: 2026-12-04 (the owner: "record the 240 employers as not fileable"): the 6-hour retry window lets an exhausted fact come back every 6 hours; a planned fact that has had MIN (default 6, i.e. two full windows) filings or vetting rejections over ALL time and is still missing is recorded as tried, not fileable (reason rule_rejected, the last try's count in the note). Dry by default.
        _min = int(a[2]) if len(a) > 2 else 6
        c = _db()
        _tot = {}
        for k, kd, n_, cnt in c.execute('SELECT key, kind, n, COUNT(*) FROM addfacts_log GROUP BY key, kind, n'):
            _tot[(k, kd, int(n_))] = _tot.get((k, kd, int(n_)), 0) + cnt
        try:
            for k, kd, n_, cnt in c.execute('SELECT key, kind, n, COUNT(*) FROM addfacts_rejects GROUP BY key, kind, n'):
                _tot[(k, kd, int(n_))] = _tot.get((k, kd, int(n_)), 0) + cnt
        except Exception:
            pass
        _done = {(k, kd, int(n_)) for k, kd, n_ in c.execute('SELECT key, kind, n FROM not_fileable')}
        _todo = json.loads(TODO.read_text()) if TODO.exists() else {}
        _park = [(k, f['kind'], int(f['n']), _tot[(k, f['kind'], int(f['n']))]) for k, v in _todo.items() for f in v['facts'] if _tot.get((k, f['kind'], int(f['n'])), 0) >= _min and (k, f['kind'], int(f['n'])) not in _done]
        print(f'{len(_park)} planned facts with {_min}+ tries and still missing, over {len({p[0] for p in _park})} employers')
        if a[1:2] == ['run']:
            _ok = 0
            for k, kd, n_, cnt in _park:
                try:
                    record_not_fileable(k, kd, n_, 'rule_rejected', f'auto: {cnt} tries over all time (filings and vetting rejections) never reached the summary', 'park-tried')
                    _ok += 1
                except Exception as e:
                    print('skipped', k, kd, n_, str(e)[:100])
            print(f'recorded {_ok} as tried, not fileable (reversible: addfacts.py reopen KEY KIND N)')
    elif a[:1] == ['reopen']:      # reopen KEY KIND N
        c = _db()
        c.execute('DELETE FROM not_fileable WHERE key = ? AND kind = ? AND n = ?', (a[1].replace('~', ' '), a[2], int(a[3])))      # 2026-12-01: dbc.sh splits arguments on spaces, so the key is written with tildes (it matched nothing before)
        c.commit()
        print('reopened')
    elif a[:1] == ['fileable-list']:
        print(json.dumps([{'key': k, 'kind': kd, 'n': n, 'reason': r} for k, kd, n, r in _db().execute('SELECT key, kind, n, reason FROM not_fileable ORDER BY at DESC LIMIT 200')]))
    elif a[:1] == ['explain']:      # explain KEY: why the claim serves or skips an employer (read-only; the owner, 2026-11-18: a pool answered NO MORE WORK while go green flagged 684 rating employers)
        import lean_db as L
        _k = a[1].replace('~', ' ')
        _t = (json.loads(TODO.read_text()) if TODO.exists() else {}).get(_k)
        print('planned facts:', [(f['kind'], f['n']) for f in (_t or {}).get('facts', [])])
        _s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
        _r = _s.execute('SELECT name, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache WHERE employer_key = ?', (_k,)).fetchone()
        print('live kinds (what go green flags):', sorted(live_kinds(_k, _r[0], _r[1], _r[2])) if _r else 'no such employer')
        print('tried-not-fileable:', [tuple(x) for x in _db().execute('SELECT kind, n, reason FROM not_fileable WHERE key = ?', (_k,))][:12])
        print('leased:', [tuple(x) for x in _db().execute('SELECT worker, sheet, at FROM addfacts_claims WHERE key = ?', (_k,))])
    elif a[:1] == ['autoexcuse']:      # autoexcuse [--apply] [--limit N] [--kinds a,b]: dry run unless --apply
        autoexcuse('--apply' not in a, int(a[a.index('--limit') + 1]) if '--limit' in a else None, set(a[a.index('--kinds') + 1].split(',')) if '--kinds' in a else None)
    elif a[:1] == ['qrdebug']:      # qrdebug KEY~WITH~TILDES: the rating readings the audit uses vs the planned facts (read-only)
        import qol_reviews as _Q
        import qol_ratings as _QR
        import item_judge as _IJ
        _k = a[1].replace('~', ' ')
        _NO = _IJ.no_set('rating')
        print(json.dumps({'readings_src': [(h, r, n, sn, (_k, sn) in _NO) for h, r, n, sn in _Q.readings_src(_k)], 'planned': [(f['kind'], f['n'], f['label']) for f in json.loads(TODO.read_text()).get(_k, {}).get('facts', []) if f['kind'] == 'qolrating']}, default=str))
    elif a[:1] == ['autoexcuse-one']:      # autoexcuse-one KEY~WITH~TILDES: shows what autoexcuse would do for one employer (read-only)
        import lean_db as L
        _k = a[1].replace('~', ' ')
        _live_setup()
        _s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        _r = _s.execute('SELECT name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (_k,)).fetchone()
        _sums = {'org': _r[1] or '', 'impact': _r[2] or '', 'qol': _r[3] or ''}
        _td = json.loads(TODO.read_text()).get(_k, {})
        _out = _outstanding(_k, _r[0], _sums)
        print(json.dumps({'outstanding': sorted(_out), 'facts': [(f['kind'], f['n']) for f in _td.get('facts', [])], 'reasons': [(f['kind'], f['n'], autoexcuse_reason(f, _sums)) for f in _td.get('facts', [])]}, default=str)[:1500])
    elif a[:1] == ['prewarm']:
        prewarm(int(a[1]) if len(a) > 1 else None)
    elif a[:1] == ['release-stale']:      # one-shot, by hand (the owner, 2026-11-21: invalidate any leases that get stuck): frees every lease older than MINUTES (default 5; 0 = all)
        _c = _db()
        _cut = time.time() - (float(a[1]) if len(a) > 1 else 5.0) * 60
        _n = _c.execute('DELETE FROM addfacts_claims WHERE at <= ?', (_cut,)).rowcount
        _c.commit()
        print(json.dumps({'released': _n, 'leasesLeft': _c.execute('SELECT COUNT(*) FROM addfacts_claims').fetchone()[0]}))
    elif a[:1] == ['release']:
        release(a[1])
    elif a[:1] == ['status']:
        status()
    else:
        print(__doc__)
