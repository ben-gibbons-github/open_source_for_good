"""One cleanup pass over the published summaries for `npm run green` (the owner, 2026-11-07): rewrite the sentences the green checks flag, keeping their facts.

Flagged kinds (each is a green check):
  method      talks about the scoring methodology ("which is enough to count", "counted at half weight", "no rating is used")  python/lean/methodology_language.json
  unhelpful   a content-free sentence ("Name is an organization.")                                                          python/lean/unhelpful_sentences.json
  unattributed  a cited finding that does not say which source it comes from                                                 lean_db.unattributed_sentences
  dead        a sentence resting on a cited link the link checker found dead (summary_link_checks outcome 'broken')          python/lean/link_check.py
  lawsuit     a lawsuit sentence that a Sonnet checker found wrong (does not apply to the organisation, is misattributed, or rests on a source that is not
              reputable); the sheet shows the checkers' notes. The fix rewrites it to what the notes and the stored sources support, or deletes it. The new sentence
              is a new sentence: `lawsuits.py scan` then gives it two fresh Sonnet checks (the owner, 2026-11-09: "rewrite to what holds, then re-check").

    python3 python/lean/cleanup.py status
    python3 python/lean/cleanup.py claim WORKER [--n 8]     # a sheet of employers with flagged sentences (prints JSON; NO MORE WORK)
    python3 python/lean/cleanup.py file SHEET OUT           # lines {"key","fixes":[{"old","new","support"}]}
    python3 python/lean/cleanup.py release SHEET

A fix replaces one whole sentence (copied exactly) by a sentence that says the same fact without the flagged part, or by "" to delete it. The new sentence must
cite only stored LIVE sources of the employer, name the source in words, carry a support phrase (20+ characters copied exactly from that source's title or
excerpt), have no quotation marks, and match none of the flagged shapes. The old text is kept in lean.sqlite `cleanup_log`.
"""
import sys as _sys
if __name__ == '__main__' and _sys.argv[1:2] in (['claim'], ['file']):
    # Fast path (the owner, 2026-11-12: use the existing writer daemon): forward claim/file to the central daemon (dbd.py) BEFORE the heavy imports below
    # (the rule book alone takes 20-40 s and 1 GB to load), so 20 lanes cost one warm process instead of 20 cold ones. No daemon: fall through to the normal path.
    try:
        import json as _json
        from pathlib import Path as _P
        _sys.path.insert(0, str(_P(__file__).resolve().parent))
        import dbclient as _dbc
        import os as _os, time as _time
        _t0 = _time.time()
        while not _dbc.SOCK.exists() and _time.time() - _t0 < 900:
            # the daemon is restarting (its loop is alive): wait for it instead of loading the 1 GB rule book here (2026-11-13: lanes fell back and exhausted memory)
            try:
                _os.kill(int(_P(__file__).resolve().parent.joinpath('dbd_loop.pid').read_text()), 0)
            except Exception:
                break
            _time.sleep(5)
        if _dbc.SOCK.exists():
            _a = _sys.argv[1:]
            if _a[0] == 'claim':
                _r = _dbc.call('cleanup', 'claim', _a[1], int(_a[_a.index('--n') + 1]) if '--n' in _a else 8)
                print(_json.dumps(_r) if _r else 'NO MORE WORK')
            else:
                _r = _dbc.call('cleanup', 'file', _a[1], _a[2])
                print(f"filed {_r['stored']}, rejected {len(_r['bad'])}, still open {len(_r['missing'])}")
                for _k, _p in _r['bad']:
                    print(f'  rejected {_k}: {"; ".join(_p)}')
            _sys.exit(0)
    except _dbc.Unavailable if '_dbc' in dir() else Exception:
        pass
import json
import re
import sqlite3
import sys
import time
from pathlib import Path
CAPS = {'impact': 3500, 'qol': 3500, 'org': 15000}      # the summary length caps (go green step 5): the plan flags the longest sentences of an over-cap summary as kind 'cap'

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lean_db as L  # noqa: E402
import factcheck as F  # noqa: E402

METHOD = re.compile(json.loads((HERE / 'methodology_language.json').read_text())['pattern'], re.I)
UNH = json.loads((HERE / 'unhelpful_sentences.json').read_text())
UNH_RE = re.compile(UNH['pattern'], re.I)
NEG = re.compile(json.loads((HERE / 'negative_assertions.json').read_text())['pattern'], re.I)
import definitive_rules as DR      # 2026-11-10: definitive claims about conduct (definitive_rules.json)
import reference_rules as RR      # 2026-11-10: any reference to our own search/results/excerpt/sheet
import rule_book as RB            # 2026-11-11: the rule book (rule_book.json): lawsuit / figure / logic / search rules
FIELDS = {'org': ('ai_summary', 'org_summary'), 'impact': ('ai_impact_summary', 'impact_summary'), 'qol': ('employee_qol_summary', 'qol_summary')}
TTL = 30 * 60
DDL = """
CREATE TABLE IF NOT EXISTS cleanup_claims (key TEXT PRIMARY KEY, worker TEXT, sheet TEXT, at REAL);
CREATE TABLE IF NOT EXISTS cleanup_log (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, field TEXT, old TEXT, new TEXT, kind TEXT, at REAL, sheet TEXT);
"""


def conn():
    db = L.connect()
    L.ensure(db, DDL)
    return db


def is_unhelpful(s):
    return bool(UNH_RE.search(s)) and L.words(s) <= UNH['maxWords']


_DEAD_CACHE = {'at': 0.0, 'urls': set()}


def dead_urls(sdb):
    """Cached for a minute (2026-11-15: about 165,000 rows read on every claim, filing and scan made a one-sheet claim take 10 s under load); a copy is returned, callers add to it."""
    if time.time() - _DEAD_CACHE['at'] > 600:      # the daemon's background refresher (dbd.py scan_refresher) renews it every minute, so a claim never recomputes it (2026-11-16: the first claim after a minute paid 3 s)
        _DEAD_CACHE['urls'] = _dead_urls_uncached(sdb)
        _DEAD_CACHE['at'] = time.time()
    return set(_DEAD_CACHE['urls'])


def _dead_urls_uncached(sdb):
    # The links the link checker found broken or changed, plus every source thrown out of the evidence (invalid_sources: broken, changed, a cached page that lacks its snippet, an error
    # page; python/lean/source_validity.py sync). The owner, 2026-11-13: a summary may not cite a thrown-out source (green "cached pages hold the search snippets").
    out = {u for (u,) in sdb.execute("SELECT url FROM summary_link_checks WHERE outcome IN ('broken', 'changed')")}
    try:
        ldb = conn()
        out |= {u for (u,) in ldb.execute('SELECT url FROM invalid_sources')}
        ldb.close()
    except Exception:
        pass
    return out


def bad_item_nums(key):
    """The source numbers thrown out for THIS employer (invalid_items: a cached page lacks its snippet, an error page): they are DEAD on its sheet and may not be cited."""
    try:
        ldb_ = conn()
        out = {int(n_) for (n_,) in ldb_.execute('SELECT n FROM invalid_items WHERE key = ?', (key,))}
        try:      # plus the sources the shared judge rated "relevant: no" (the owner, 2026-11-18): dead for every purpose
            import judge_rubric as _JRb
            out |= {int(n_) for (n_,) in ldb_.execute('SELECT n FROM item_ratings WHERE key = ? AND match = 0 AND rhash = ?', (key, _JRb.hash12()))}
        except Exception:
            pass
        ldb_.close()
        return out
    except Exception:
        return set()


_RATING_NO = {}


def _rating_no():
    """{(key, source n)} the rating judge said are unusable, read once a minute (python/lean/item_judge.py kind rating)."""
    import time as _t
    if _t.time() - _RATING_NO.get('at', 0) > 60:
        import item_judge as _IJ
        _RATING_NO['set'] = _IJ.no_set('rating')
        _RATING_NO['at'] = _t.time()
    return _RATING_NO['set']


_REPEAT = {'at': 0.0, 'keys': set()}


def _repeat_keys():
    """Employers whose repeats the daemon's de-dupe could not remove (work/dedupe_refused.json, written by vet.repeats_audit): read once a minute."""
    import time as _t
    if _t.time() - _REPEAT['at'] > 60:
        _REPEAT['at'] = _t.time()
        try:
            import json as _j
            from pathlib import Path as _P
            m = _j.loads((_P(__file__).resolve().parent / 'work' / 'dedupe_refused.json').read_text())
            _REPEAT['keys'] = {k for k, at in m.items() if _t.time() - at < 24 * 3600}
        except Exception:
            _REPEAT['keys'] = set()
    return _REPEAT['keys']


# The predicates of the scan that are a function of the sentence alone (plus code and rules). plan() remembers their results per sentence from run to run (scan_textmemo.py, keyed on a fingerprint of the
# loaded code and rules they reach; optimize go green, 2026-12-05). Anything that also reads the employer, its sources or any verdict does NOT belong here.
def _p_method(s):
    return bool(METHOD.search(s))


def _p_unhelpful(s):
    return bool(is_unhelpful(s))


def _p_definitive(s):
    return bool(DR.definitive_hits(s))


def _p_reference(s):
    return bool(RR.meta_hits(s))


def _p_rulebook(s):
    return bool(RB.hits(s))


def _p_citeorder(s):
    import cite_tail as _CT
    return bool(L.CITATION.search(s) and _CT.violates(s))


def _p_negcand(s):
    import negative_articles as NA
    return bool(NA.is_candidate(s))


def _p_reviewcand(s):
    import review_dates as RD
    return bool(RD.review_sentence(s))


def _p_ratingcand(s):
    import review_dates as _RD
    return bool((_RD.RATING.search(s) or _RD.APPROVAL.search(s)) and L.CITATION.search(s))


TEXT_PREDS = (('method', _p_method), ('unhelpful', _p_unhelpful), ('definitive', _p_definitive), ('reference', _p_reference), ('citeorder', _p_citeorder), ('negcand', _p_negcand),
              ('reviewcand', _p_reviewcand), ('ratingcand', _p_ratingcand))
RB_PREDS = (('rulebook', _p_rulebook),)      # fingerprinted on its own: a rule added to the book recomputes only this one


def _known(remembered, name, pred, sentence):
    """The remembered result of `pred` on the sentence, else computed now."""
    return pred(sentence) if remembered is None else remembered[name]


def kinds_of(sentence, dead_nums, urls=None, name='', check_source=False, remembered=None):
    """`remembered`: this sentence's stored predicate results (plan() only); None computes them."""
    out = []
    if _known(remembered, 'method', _p_method, sentence):
        out.append('method')
    if _known(remembered, 'unhelpful', _p_unhelpful, sentence):
        out.append('unhelpful')
    if _known(remembered, 'definitive', _p_definitive, sentence):
        out.append('definitive')      # states a conclusion about the employer's conduct or character as fact (definitive_rules.json)
    if _known(remembered, 'reference', _p_reference, sentence):
        out.append('reference')      # talks about our own search / results / excerpt / sheet (reference_rules.json)
    if _known(remembered, 'rulebook', _p_rulebook, sentence):
        out.append('rulebook')       # breaks a rule of the rule book (rule_book.json)
    if check_source and L.unattributed_sentences(sentence, urls, name):
        out.append('unattributed')
    nums = {int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)}
    if nums & dead_nums:
        out.append('dead')
    return out


def failing_lawsuit_shas():
    import lawsuits
    db = sqlite3.connect(str(L.DB), timeout=120)
    try:
        have = db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'lawsuit_checks'").fetchone()
        out = {sha for (sha,) in db.execute('SELECT DISTINCT sha FROM lawsuit_checks WHERE applies = 0 OR attributed = 0 OR reputable = 0 OR outcome_ok = 0')} if have else set()
        if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'lawsuit_haiku'").fetchone():      # the Haiku evidence reviews (lawsuit_haiku.py)
            out |= {sha for (sha,) in db.execute('SELECT DISTINCT sha FROM lawsuit_haiku WHERE applies = 0 OR attributed = 0 OR reputable = 0')}
        if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'lawsuit_cases'").fetchone():      # the case log: the employer is not among the case's parties
            out |= {sha for (sha,) in db.execute('SELECT sha FROM lawsuit_cases WHERE employer_in_parties = 0')}
        try:
            import lawsuit_rules      # the code-decidable rules (lawsuit_rules.py): year, amount, court, outcome, weak source, no citation
            out |= lawsuit_rules.failing()
        except Exception:
            pass
        if (L.DB.parent / 'hold_source_failures').exists():      # 2026-12-02: the owner has not yet said whether trackers and breach listings are acceptable sources: sentences failed ONLY on their source are not served to writers until then
            out -= {sha for (sha,) in db.execute("SELECT sha FROM lawsuit_haiku WHERE applies = 0 OR attributed = 0 OR reputable = 0 GROUP BY sha HAVING SUM(NOT (reputable = 0 OR note LIKE '[source]%')) = 0")}
        return out
    finally:
        db.close()


def plan():
    """{key: [(field, sentence, kinds)]} for scored employers."""
    import lawsuits
    failing = failing_lawsuit_shas()
    G = L.visible_grades()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    dead = dead_urls(sdb)
    out = {}
    cites = {k: j for k, j in sdb.execute('SELECT employer_key, sources_json FROM employer_citations')}
    import source_validity as _SV
    _SV_raw = _SV.raw_items
    _ldb_plan = conn()
    bad_items = {}      # (employer, n) sources thrown out for THAT employer (a cached page lacks its snippet, an error page): source_cache.py verdicts -> invalid_items
    try:
        ldb_ = conn()
        for k_, n_ in ldb_.execute('SELECT key, n FROM invalid_items'):
            bad_items.setdefault(k_, set()).add(int(n_))
        try:      # a source the shared judge rated "relevant: no" counts as dead too: no sentence may cite it (the owner, 2026-11-18)
            import judge_rubric as _JRc
            for k_, n_ in ldb_.execute('SELECT key, n FROM item_ratings WHERE match = 0 AND rhash = ?', (_JRc.hash12(),)):
                bad_items.setdefault(k_, set()).add(int(n_))
        except Exception:
            pass
        ldb_.close()
    except Exception:
        pass
    names = {k: n for k, n in sdb.execute('SELECT employer_key, name FROM scraped_employer_cache')}
    # speed only (optimize go green, 2026-12-05): the sentence-only predicates are remembered between scans (scan_textmemo.py); any failure to set that up computes everything as before
    try:
        import scan_textmemo as TM
        RB._refresh()
        RB._confirmed()      # both load lazily: loaded before the fingerprint is taken
        memo = TM.Memo('cleanup', TEXT_PREDS, RB_PREDS)
    except Exception:
        memo = None
    for key, a, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if key not in G:
            continue
        dead_nums = set()
        urls = []
        if cites.get(key):
            try:
                lst = sorted(json.loads(cites[key]), key=lambda x: int(x['n']))
                dead_nums = {int(x['n']) for x in lst if x.get('url') in dead}
                dead_nums |= bad_items.get(key, set())
                urls = [x.get('url') or '' for x in lst]
            except Exception:
                pass
        dead_nums |= bad_items.get(key, set())
        try:      # the sources go green's check reads are the lean search results (morefacts appends new numbers there): a number whose url was thrown out counts as dead even when the server's citation list does not have it (go green step 3, 2026-11-18)
            _rows = list(_SV_raw(_ldb_plan, key))
            _r2 = _ldb_plan.execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()      # go green reads the lean `sources.results` (all searches, the numbers morefacts appended); `answers.sources` can be an older shorter copy
            if _r2 and _r2[0]:
                _rows += [x for x in json.loads(_r2[0]) if isinstance(x, dict)]
            for _x in _rows:
                if str(_x.get('url') or '') in dead:
                    dead_nums.add(int(_x.get('n') or 0))
        except Exception:
            pass
        scope = G[key].get('source') == 'lean_pipeline'      # the green check names-the-source test covers the lean pipeline's summaries only
        hits = []
        neg_items = None
        for field, text in (('org', a), ('impact', i), ('qol', q)):
            try:      # go green splits sentences its own way (rejoined only after a short abbreviation list): a fragment of one of OUR sentences that it sees without a [n] (an "ul." or "Ste." followed by a capital) fails there
                import whatitdoes as _WD
                _gs = re.split(r'(?<=[.!?])\s+(?=[A-Z"“(])', (text or '').strip())
                _gj = []
                for _p in _gs:
                    if _gj and _WD._GREEN_ABBREV.search(_gj[-1]):
                        _gj[-1] += ' ' + _p
                    else:
                        _gj.append(_p)
                _gbad = [g for g in _gj if g.strip() and not L.CITATION.search(g) and not g.startswith('Not enough evidence')]
            except Exception:
                _gbad = []
            _rep = set()
            if key in _repeat_keys():      # the daemon could not de-duplicate this employer by itself (word floor / coverage): a writer rewrites the repeat (go green step 5, the owner 2026-11-17)
                try:
                    import vet as _VT
                    _parts = L.split_sentences(text or '')
                    _kept = _VT.dedupe_sentences(_parts)
                    _rep = {x for x in _parts if x not in _kept} or {x for i, x in enumerate(_parts) if x in _parts[:i]}
                except Exception:
                    _rep = set()
            _long = set()
            if len(text or '') > CAPS[field]:      # served over its cap (go green step 5, the owner 2026-11-17): the daemon's capfix could not drop a sentence without opening a gap, so a writer CONDENSES the two longest sentences
                _long = set(sorted(L.split_sentences(text or ''), key=len, reverse=True)[:2])
            for s in L.split_sentences(text or ''):
                tm = memo.get(s) if memo else None
                k = kinds_of(s, dead_nums, urls, names.get(key) or '', scope, tm)
                if s in _rep:
                    k = [*k, 'repeat']
                if s in _long:
                    k = [*k, 'cap']
                try:
                    if _known(tm, 'citeorder', _p_citeorder, s):
                        k = [*k, 'citeorder']
                except Exception:
                    pass
                if _gbad and any(g in s for g in _gbad) and 'uncited' not in k:
                    k = [*k, 'uncited']
                if s.startswith('Not enough evidence was available') and len(L.split_sentences(text or '')) > 1 and 'uncited' not in k:
                    k = [*k, 'uncited']      # the placeholder stands ALONE for a summary that could not be written; beside real sentences it is wrong and carries no [n]: delete it
                try:
                    import negative_articles as NA
                    if _known(tm, 'negcand', _p_negcand, s):
                        if neg_items is None:
                            import evidence as _EV
                            neg_items = {int(x.get('n') or 0): x for x in _EV.items(key)}
                        if NA.flag_sentence(s, neg_items, names.get(key) or key):
                            k = [*k, 'negdate']
                except Exception:
                    pass
                try:      # the owner, 2026-11-15: a review figure in the org summary states the year and month of the finding it cites (review_dates.py)
                    import review_dates as RD
                    if field == 'org' and _known(tm, 'reviewcand', _p_reviewcand, s):
                        if neg_items is None:
                            import evidence as _EV
                            neg_items = {int(x.get('n') or 0): x for x in _EV.items(key)}
                        if RD.flag_sentence(s, neg_items):
                            k = [*k, 'reviewdate']
                except Exception:
                    pass
                try:      # the owner, 2026-11-16: a review-site score names its kind, states the page's updated date or says it is undated (review_format.py)
                    import review_format as RF
                    import review_dates as _RD
                    if _known(tm, 'ratingcand', _p_ratingcand, s):
                        if neg_items is None:
                            import evidence as _EV
                            neg_items = {int(x.get('n') or 0): x for x in _EV.items(key)}
                        if RF.review_sentence(s, neg_items) and RF.flags(s, neg_items):
                            k = [*k, 'reviewfmt']
                        _rno = _rating_no()
                        if any((key, int(x)) in _rno for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)):
                            k = [*k, 'wrongrating']      # the rating judge said this page is not a usable rating of this employer (owner 2026-11-16)
                except Exception:
                    pass
                if failing and lawsuits.sha_of(key, field, s) in failing:
                    k = [*k, 'lawsuit']
                if k:
                    hits.append((field, s, k))
        if hits:
            out[key] = hits
    if memo:
        memo.save()
    sdb.close()
    _ldb_plan.close()
    return out


def _protected(k, name):
    """{n: (kind, tag)}: the stored results whose facts the summaries must keep carrying (go green step 6: serious matters in the org summary, staff-experience findings in the QoL summary). A cleanup that drops or re-cites one is rejected as
    "this edit opens a coverage gap" (two thirds of all rejected cleanups, 2026-12-03), so the claim sheet marks them. Reads only what the daemon has already built (never builds the judge selectors here); any failure gives no marks."""
    out = {}
    try:
        import evidence as _EVp
        import evidence_fairness as _EFp
        import qol_findings as _QFp
        import vet as _Vp
        its = _EVp.relevant_items(k)
        for n, fam, _it in _EFp.serious_items(name, its):
            out[int(n)] = ('serious', f' SERIOUS MATTER ({fam}): the org summary must keep stating it and citing [{n}]')
        sel = getattr(_Vp, '_SEL', None) or {}
        if sel.get('staff') is not None:
            for it in _QFp.qualifying(its, name, k, sel['staff']):
                n = int(it.get('n') or 0)
                out.setdefault(n, ('staff', f' STAFF FINDING: the QoL summary must keep stating it and citing [{n}]'))
    except Exception:
        pass
    return out


def _protect_note(prot, field, s):
    """The sheet line under a flagged sentence that carries a protected fact (empty when it carries none)."""
    if not prot:
        return ''
    cited = sorted({int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)})
    hit = [n for n in cited if n in prot and ((prot[n][0] == 'serious' and field == 'org') or (prot[n][0] == 'staff' and field == 'qol'))]
    if not hit:
        return ''
    return '      PROTECTED: this sentence carries the ' + ('serious matter' if prot[hit[0]][0] == 'serious' else 'staff finding') + ' of ' + ', '.join(f'[{n}]' for n in hit) + ': your replacement MUST still cite ' + ' '.join(f'[{n}]' for n in hit) + ' and still state that matter (keep the words naming it: layoffs, lawsuit, breach, injury, pay ...); fix only the flagged part (a date, a relative time word, the wording of the source); never "new": "" and never a different matter'


def claim(worker, n=8):
    db = conn()
    db.isolation_level = None
    p = plan()
    now = time.time()
    L.begin_claim(db)
    busy = {k for (k,) in db.execute('SELECT key FROM cleanup_claims WHERE at > ?', (now - TTL,))}
    last = dict(db.execute('SELECT key, at FROM cleanup_claims').fetchall())      # when each employer was last handed out: never-claimed first, then the longest ago (an employer the writers cannot fix no longer sits at the head of the line and starves the rest)
    keys = sorted((k for k in p if k not in busy), key=lambda k: last.get(k, 0))[:n]
    if not keys:
        db.execute('COMMIT')
        return None
    sid = 'clean-' + time.strftime('%Y%m%d-%H%M%S') + '-' + L.R.sha(worker, str(now))[:6]
    for k in keys:
        db.execute('INSERT OR REPLACE INTO cleanup_claims (key, worker, sheet, at) VALUES (?,?,?,?)', (k, worker, sid, now))
    db.execute('COMMIT')
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    dead = dead_urls(sdb)
    blocks = []
    for k in keys:
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone() or [k])[0]
        src, _ = F.live_sources_of(sdb, k)
        bad_nums = bad_item_nums(k)
        lines = [f'## {k}', f'NAME: {name}', 'FLAGGED SENTENCES (copy "old" exactly):']
        prot = _protected(k, name)      # 2026-12-03: the facts a rewrite must keep (the coverage rejections were two thirds of all rejected cleanups)
        for field, s, kinds in p[k]:
            lines.append(f'  [{field}; {", ".join(kinds)}] {s}')
            _pm = _protect_note(prot, field, s)
            if _pm:
                lines.append(_pm)
            if 'wrongrating' in kinds:
                lines.append('      WRONG RATING: the rating judge found the cited page is not a usable rating of THIS employer (another organisation with a similar name, or a scale the page does not show): delete the sentence (new = "") or rewrite it using only facts the page states about THIS employer')
            if 'reviewfmt' in kinds:
                try:
                    import review_format as RF
                    import evidence as _EV4
                    its = {int(x.get('n') or 0): x for x in _EV4.items(k)}
                    ups = [RF.updated_of(its[n]) for n in sorted({int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)}) if n in its]
                    ups = [u for u in ups if u]
                    lines.append('      REVIEW FORMAT: missing ' + ', '.join(RF.flags(s, its)) + '; the page states its update as ' + (', '.join(f'{RF.MONTHS[m - 1].title()} {y}' for y, m in ups) if ups else 'nothing (write "undated")'))
                except Exception:
                    pass
            if 'reviewdate' in kinds:
                try:
                    import review_dates as RD
                    import evidence as _EV3
                    its = {int(x.get('n') or 0): x for x in _EV3.items(k)}
                    ds = [RD.source_date(its[n]) for n in sorted({int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)}) if n in its]
                    lines.append('      REVIEW DATE: the cited finding is dated ' + ', '.join(f'{y}' + (f'-{m:02d}' if m else '') for y, m in [d for d in ds if d]) + ': the sentence must state that month and year (for example "in March 2024")')
                except Exception:
                    pass
            if 'negdate' in kinds:
                try:
                    import negative_articles as NA
                    import evidence as _EV2
                    lines.append('      ' + NA.rule_text(s, {int(x.get('n') or 0): x for x in _EV2.items(k)}))
                except Exception:
                    pass
            if 'lawsuit' in kinds:
                import lawsuits
                ldb = sqlite3.connect(str(L.DB), timeout=120)
                for w, ap, at, rp, note in ldb.execute('SELECT worker, applies, attributed, reputable, note FROM lawsuit_checks WHERE sha = ?', (lawsuits.sha_of(k, field, s),)):
                    lines.append(f'      SONNET CHECK (applies={bool(ap)}, attributed={bool(at)}, reputable={bool(rp)}): {note}')
                sha_ = lawsuits.sha_of(k, field, s)
                if ldb.execute("SELECT 1 FROM sqlite_master WHERE name = 'lawsuit_haiku'").fetchone():
                    for ap, at, rp, note in ldb.execute('SELECT applies, attributed, reputable, note FROM lawsuit_haiku WHERE sha = ? AND (applies = 0 OR attributed = 0 OR reputable = 0) LIMIT 3', (sha_,)):
                        lines.append(f'      HAIKU REVIEW FAILED (applies={bool(ap)}, attributed={bool(at)}, reputable={bool(rp)}): {note}')
                    row = ldb.execute('SELECT caption, parties, employer_in_parties FROM lawsuit_cases WHERE sha = ?', (sha_,)).fetchone() if ldb.execute("SELECT 1 FROM sqlite_master WHERE name = 'lawsuit_cases'").fetchone() else None
                    if row:
                        lines.append(f'      CASE LOG: {row[0]} | parties the source names: {row[1]}' + ('' if row[2] else ' | THIS EMPLOYER IS NOT AMONG THE PARTIES: the sentence is about another organisation: delete it unless a stored source ties the case to this employer'))
                try:
                    import lawsuit_rules
                    sb = {int(a.get('n', 0)): a for a in src}
                    for code in lawsuit_rules.rules_for(s, sb):
                        lines.append(f'      RULE BROKEN {code}: {lawsuit_rules.MESSAGES[code]}')
                except Exception:
                    pass
                ldb.close()
        try:      # 2026-12-03: the Sonnet outcome check failed 166 of 441 rewritten event sentences because the same matter was told in two summaries; the writer could not see the other sentence
            import lawsuits as _LW
            import matter_rules as _MR
            if any(_LW.is_lawsuit(s_) or _LW.is_event(f_, s_) or _MR.classes(s_) for f_, s_, _k in p[k]):
                _flag = {s_ for _f, s_, _k in p[k]}
                _others = [x for x in _LW.related(sdb, k, '', limit=14) if x.split('] ', 1)[-1] not in _flag]
                if _others:
                    lines.append('THE SAME MATTER MAY BE TOLD TWICE: these are the employer\'s OTHER lawsuit and event sentences in all three summaries. If your rewritten sentence repeats one of them (the same layoff, WARN notice, breach, death, settlement or case: same event, figure and year, even in other words), rewrite it to add what it lacks (the outcome, a different figure, a later step) or keep only the better one and delete the other ("new": ""); never leave one matter told in two places:')
                    lines += [f'  {x.strip()}' for x in _others]
        except Exception:
            pass
        lines.append('STORED SOURCES (n, domain, title, excerpt; DEAD = the link is gone: never cite it):')
        for a in sorted(src, key=lambda a: int(a.get('n', 0)))[:24]:
            tag = ' DEAD' if a.get('url') in dead or int(a['n']) in bad_nums else ''
            tag += prot.get(int(a.get('n', 0)), ('', ''))[1]
            lines.append(f'  [{a.get("n")}]{tag} {a.get("domain", "")} | {a.get("title", "")} | {re.sub(chr(10), " ", (a.get("excerpt") or a.get("passage") or ""))[:380]}')
        _dh = __import__('dropped_hint').hint_block(k)      # 2026-12-04: what was dropped for a fault is never written again
        if _dh:
            lines.append(_dh)
        blocks.append('\n'.join(lines) + '\n')
    sdb.close()
    path = L.WORK / f'{sid}.md'
    L.WORK.mkdir(parents=True, exist_ok=True)
    path.write_text(__import__('writer_prompts').block() + '\n'.join(blocks))      # 2026-12-04: the compact rule block every writer sheet starts with (writer_prompts.py; go green step 4 asserts every accepted rule is covered)
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(keys)}


def fix_problems(new, support, byn, dead_nums, name='', field=None, lawsuit=None):
    """lawsuit: the writer's flag (the owner, 2026-11-25: \"for agents adding lawsuit sentences, they should submit a flag in the daemon during submission of the sentence that says it's a lawsuit\"): a sentence about a lawsuit
    is accepted only with \"lawsuit\": true on its line, and a flagged sentence goes through every automated lawsuit check (lawsuit_rules.py, the employer's name included) before it is accepted."""
    if not new:
        return []
    out = []
    try:
        import lawsuits as _LWf
        if _LWf.is_lawsuit(new) and lawsuit is not True:
            out.append('this is a lawsuit sentence: resubmit the line with "lawsuit": true so the daemon applies every lawsuit check to it')
    except Exception:
        pass
    nums = {int(x) for g in L.CITATION.findall(new) for x in re.findall(r'\d+', g)}
    if not nums or not nums <= set(byn):
        out.append('cite the [n] of a stored source (only those on the sheet)')
    if nums & dead_nums:
        out.append('a DEAD source is cited: cite a live one or delete the sentence')
    if '"' in new or '“' in new:
        out.append('no quotation marks')
    if METHOD.search(new):
        out.append('still talks about the scoring methodology')
    if DR.definitive_hits(new):
        out.append('states a conclusion about conduct or character as fact: say who says it (a named source, a review, a court, the employer itself)')
    if NEG.search(new[:140]) or RR.meta_hits(new):
        out.append('says what the results did not hold, or refers to the search results themselves: write only what is present, citing the source by name')
    if RB.hits(new):
        out.append('breaks a rule of the rule book (' + ', '.join(RB.hits(new)[:3]) + '): write only what the named source states, with no unsupported figure, inference or reference to the search')
    if is_unhelpful(new):
        out.append('too bare ("X is an organization")')
    try:      # the owner, 2026-11-15: a negative review or article states its year, matching the cited source's year, and the source names the employer (negative_articles.py)
        import negative_articles as NA
        if NA.is_candidate(new):
            bad = NA.flag_sentence(new, byn, name or '')
            if bad:
                out.append('a negative review or article must state its year (the year of the cited source), cite a source that names the employer and has a date: ' + ', '.join(bad))
    except Exception:
        pass
    try:      # a review-site score names its kind and states the page's updated date or says it is undated (review_format.py)
        import review_format as RF
        if RF.review_sentence(new, byn):
            _bad = RF.flags(new, byn)
            if _bad:
                out.append('a review-site score must say what KIND of score it is (overall, culture, work-life balance, pay ...), state the page\'s updated month and year when it has one, else say it is undated: ' + ', '.join(_bad))
    except Exception:
        pass
    try:      # a review figure states the year and month of the finding it cites (review_dates.py)
        import review_dates as RD
        if field in (None, 'org') and RD.review_sentence(new):      # the owner's rule is for the ORG health summary (2026-11-15); a QoL rating sentence needs no month and year
            bad = RD.flag_sentence(new, byn)
            if bad:
                out.append('a review figure (a rating or an approval percentage) must state the year and month of the search finding it cites: ' + ', '.join(bad))
    except Exception:
        pass
    # The code-decidable lawsuit rules (lawsuit_rules.py: a year, amount, court or outcome the cited source does not show, a private person named through a caption, a weak source) apply AT FILING
    # to every lawsuit sentence a writer adds (the owner, 2026-11-13): a sentence that would fail them was filed, flagged by green and deleted by the cleanup, and the serious-matters work looped.
    try:
        import lawsuits as _LW
        import lawsuit_rules as _LR
        if lawsuit is True or _LW.is_lawsuit(new):
            for code in _LR.rules_for(new, byn, name or None):
                out.append(f'lawsuit rule {code}: ' + _LR.MESSAGES.get(code, ''))
    except Exception:
        pass
    # the url list is indexed by citation number (urls[n - 1]); 2026-12-07: it was built in the order of the live sources, so where an employer's numbering has gaps (thrown-out sources) a sentence that named its
    # cited site ("according to a pacermonitor.com docket [188].") was refused as not naming its source (20 of 65 writer drafts on the writer bench)
    _urls = [''] * (max(byn) if byn else 0)
    for _k, _a in byn.items():
        if 1 <= int(_k) <= len(_urls):
            _urls[int(_k) - 1] = _a.get('url') or ''
    if L.unattributed_sentences(new, _urls, name):
        out.append('name the source in words ("The company\'s own website [2] says ...")')
    if nums and nums <= set(byn):
        sup = re.sub(r'\s+', ' ', str(support or '')).strip().lower()
        if len(sup) < 20 or not any(sup in re.sub(r'\s+', ' ', ' '.join(str(byn[x].get(f) or '') for f in ('title', 'excerpt', 'passage'))).lower() for x in nums):
            out.append('support: copy 20+ characters exactly from the cited source title or excerpt')
    return out


def file_sheet(sheet, path):
    db = conn()
    keys = {k for (k,) in db.execute('SELECT key FROM cleanup_claims WHERE sheet = ?', (sheet,))}
    if not keys:
        raise SystemExit(f'no such sheet {sheet}')
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}', uri=True, timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    dead = dead_urls(sdb)
    stored, bad = 0, []
    for line in Path(path).read_text().splitlines():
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
        cur = F.summaries(sdb, key)
        src, _ = F.live_sources_of(sdb, key)
        byn = {int(a['n']): a for a in src}
        dead_nums = {n for n, a in byn.items() if a.get('url') in dead} | bad_item_nums(key)
        texts = {f: list(L.split_sentences(cur[f])) for f in FIELDS}
        probs, applied = [], []
        for fx in v.get('fixes') or []:
            old = str(fx.get('old', '')).strip()
            new = re.sub(r'\s+', ' ', str(fx.get('new', ''))).strip()
            where = next((f for f in FIELDS if old in texts[f]), None)
            if where is None:
                probs.append(f'"{old[:50]}": not a sentence of the current summaries (copy it exactly)')
                continue
            p = fix_problems(new, fx.get('support'), byn, dead_nums, (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key, where, lawsuit=fx.get('lawsuit'))
            if p:
                probs.append(f'"{old[:50]}": ' + '; '.join(p))
                continue
            if not new and 'dead' not in kinds_of(old, dead_nums):      # 2026-12-02: a checker failure over a date, detail or attribution is rewritten, never deleted (delete_guard.py)
                import delete_guard
                import lawsuits as _W
                _hosts = {str(byn[int(n)].get('url') or '').split('/')[2].removeprefix('www.') for g in L.CITATION.findall(old) for n in re.findall(r'\d+', g) if int(n) in byn and '//' in str(byn[int(n)].get('url') or '')}
                _gdb = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
                try:
                    _ok = delete_guard.may_delete(_gdb, _W.sha_of(key, where, old), _hosts)
                finally:
                    _gdb.close()
                if not _ok:
                    probs.append(f'"{old[:50]}": do not delete this: fewer than half the checkers say it is another organisation\'s or badly sourced. Rewrite it (say when the source said it, cite the source that does say it, or drop only the unsupported detail)')
                    continue
            if new:      # 2026-12-02: a fix may not replace a failed claim with an unrelated fact
                import delete_guard as _DG
                import lawsuits as _W2
                if (_W2.is_lawsuit(old) or _W2.is_event(where, old)) and _DG.is_swap(old, new):
                    probs.append(f'"{old[:50]}": the new sentence is about something else: rewrite THIS matter (or leave it for another writer), never swap in a different fact')
                    continue
            idx = texts[where].index(old)
            if new:
                texts[where][idx] = new
            else:
                texts[where].pop(idx)
            applied.append((where, old, new, ','.join(kinds_of(old, dead_nums)) or 'flagged'))
        if probs:
            bad.append((key, probs))
        if not applied:
            continue
        new_texts = {f: ' '.join(texts[f]) for f in FIELDS if ' '.join(texts[f]) != cur[f]}
        try:      # the owner, 2026-11-16 ("we bounce endlessly between steps 6, 5, 4"): a cleanup fix must not break an EARLIER step: one that takes a summary at its length floor to below it (go green step 5) is refused
            _w = getattr(L, 'words', None) or (lambda t: len(re.sub(r'\[\d+(?:\s*[,;\u2013-]\s*\d+)*\]', '', t or '').split()))
            import vet as _VX
            _cut = [] if _VX._floor_exempt(key) else [f for f, t in new_texts.items() if _w(t) < L.FLOORS[FIELDS[f][1]] <= _w(cur[f]) and not re.match(r'^Not enough evidence was available during \d+ searches\.', t.strip())]
        except Exception:
            _cut = []
        if _cut:
            bad.append((key, [f'this fix would take the {f} summary under its word floor (go green step 5): rewrite the flagged sentence to say the same fact (supported by its source) instead of deleting it, or add a sourced sentence' for f in _cut]))
            continue
        import vet as _VET      # admission vetting (the owner, 2026-11-16): the proposed summaries are audited against every per-employer go green check before they are written
        _vp = _VET.admit(key, new_texts, 'cleanup', sdb)
        if _vp:
            bad.append((key, ['VETTED, rejected: ' + p for p in _vp[:4]]))
            continue
        sets = ', '.join(f'{FIELDS[f][0]} = ?' for f in new_texts)
        with sdb:
            sdb.execute(f'UPDATE scraped_employer_cache SET {sets}, updated_at_ms = ? WHERE employer_key = ?', [*new_texts.values(), int(time.time() * 1000), key])
        with db:
            for f, t in new_texts.items():
                db.execute(f'UPDATE answers SET {FIELDS[f][1]} = ? WHERE key = ?', (t, key))
            for where, old, new, kind in applied:
                db.execute('INSERT INTO cleanup_log (key, field, old, new, kind, at, sheet) VALUES (?,?,?,?,?,?,?)', (key, where, old, new, kind, time.time(), sheet))
            if not probs:
                db.execute('DELETE FROM cleanup_claims WHERE key = ?', (key,))
        stored += 1
    sdb.close()
    missing = [k for k in keys if db.execute('SELECT 1 FROM cleanup_claims WHERE key = ?', (k,)).fetchone()]
    return {'stored': stored, 'bad': bad, 'missing': missing}



def release(sheet):
    """Frees a sheet's claim. The daemon's `cleanup release` op calls this (the pool-speed check claims and releases a probe sheet; a missing release left it claimed for 30 minutes)."""
    db = conn()
    with db:
        db.execute('DELETE FROM cleanup_claims WHERE sheet = ?', (sheet,))


def daemon_up():
    import dbclient
    return dbclient.SOCK.exists()


def via_daemon(op, *args):
    """Ask the central database daemon (dbd.py) to do it; if it is down, do it here."""
    import dbclient
    try:
        return dbclient.call('cleanup', op, *args)
    except dbclient.Unavailable:
        return (claim if op == 'claim' else file_sheet)(*args)


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['status']:
        p = plan()
        c = {}
        for hits in p.values():
            for _f, _s, kinds in hits:
                for k in kinds:
                    c[k] = c.get(k, 0) + 1
        print(json.dumps({'employersWithFlaggedSentences': len(p), 'sentencesByKind': c}))
    elif a[:1] == ['claim']:
        r = via_daemon('claim', a[1], int(a[a.index('--n') + 1]) if '--n' in a else 8) if daemon_up() else claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 8)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['file']:
        r = via_daemon('file', a[1], a[2]) if daemon_up() else file_sheet(a[1], a[2])
        print(f"filed {r['stored']}, rejected {len(r['bad'])}, still open {len(r['missing'])}")
        for k, p in r['bad']:
            print(f'  rejected {k}: {"; ".join(p)}')
    elif a[:1] == ['release']:
        import dbclient
        try:
            if daemon_up():
                dbclient.call('cleanup', 'release', a[1])
            else:
                release(a[1])
        except dbclient.Unavailable:
            release(a[1])
        print('released')
    else:
        print(__doc__)
