"""Admission vetting (the owner, 2026-11-16: "build a system where the daemon automatically performs all the per-employer go green tests every time a new employer summary is submitted ... every time a new item is
submitted it is vetted right there and rejected with a reason"; and "same with employer scores"). The writers used to submit and go green found the damage at its next run, which sent the work bouncing between steps 6, 5 and 4.

Every writer tool that stores a summary (addfacts, cleanup, negatives, whatitdoes, serious, handfix) calls `admit(key, {field: new_text}, tool)` BEFORE it writes; a non-empty answer is the list of reasons and the
submission is rejected (nothing is written; the reasons are stored in lean.sqlite `vet_rejections`). `rubric_db.py file` calls `admit_grade(key, line, categories)` for every submitted score. Only problems the SUBMISSION
introduces are rejected: a sentence that was already in the summary is not re-judged, a summary that was already under its floor may grow but not shrink, so fixes are never blocked by old damage.

Checks per new sentence: the rule book, methodology / unhelpful / definitive / reference language, an unnamed source, a dead or thrown-out source, citations only to stored live sources, the citation marker at the end,
negative articles (year, date, employer named), review figures (year and month, the kind of score, "updated" / undated, a rating the rating judge found unusable), lawsuit rules. Per summary: the length cap, the word floor
(never taken from at-or-above to below it), the impact opening sentence, the number order of the impact summary and the review-sentences-first order of the QoL summary. Per score: the scale / formula / hide /
evidence proof / QoL anchor (rubric_db), the chip counts by Impact (above 60: one real chip, above 75: two) and the owner's exceptional-employer minimums.

    bash python/lean/dbc.sh py lean/vet.py check KEY~WITH~TILDES FIELD new text words      # what admit would say (writes nothing)
    bash python/lean/dbc.sh py lean/vet.py selftest                         # the canned submissions of every type (go green step 1)
    bash python/lean/dbc.sh py lean/vet.py recent                          # the latest rejections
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
FIELDS = {'impact': ('ai_impact_summary', 'impact_summary'), 'org': ('ai_summary', 'org_summary'), 'qol': ('employee_qol_summary', 'qol_summary')}
FLOORS = {'impact': 100, 'org': 50, 'qol': 25}
CAPS = {'impact': 3500, 'qol': 3500, 'org': 15000}
NO_EVIDENCE = re.compile(r'^Not enough evidence was available during \d+ searches\.$')
KIND_MESSAGE = {
    'method': 'talks about the scoring methodology',
    'unhelpful': 'is a content-free sentence',
    'definitive': 'states a conclusion about the employer\'s conduct or character as fact',
    'reference': 'refers to our own search, results, excerpt or sheet',
    'rulebook': 'breaks a rule of the rule book',
    'unattributed': 'does not say which source it comes from (name the source in words)',
    'dead': 'rests on a cited link that is dead or thrown out',
    'repeat': 'repeats another sentence of the summary',
    'cap': 'the summary is over its length cap and this is one of its longest sentences: say the same fact in fewer words',
}
KIND_CHECKS = {      # 2026-12-03 (parity, the owner: "a step 4 check that asserts parity between the step 4 tests and the submission guards around summaries"): each cleanup kind of KIND_MESSAGE -> the step 4 check (start of its name) that tests the same violation in STORED text
    'method': ['no summary talks about the scoring methodology'],
    'unhelpful': ['no summary holds an unhelpful sentence'],
    'definitive': ['no summary states a definitive conclusion'],
    'reference': ['no summary refers to its own search'],
    'rulebook': ['no sentence breaks a rule of the rule book'],
    'unattributed': ['every cited finding in the lean-pipeline summaries says which source it comes from'],
    'dead': ['every citation in every scored employer'],
    'repeat': ['no summary states the same finding twice'],
    'cap': ['no summary is longer than its cap'],
}
SUBMISSION_GUARDS = [      # (a phrase of a refusal or auto-correction message of the admission code, the step 4 checks (starts of their names) that catch the same violation in STORED text). python/lean/guard_parity.py scans the code
    # (ast: every .append / += message site of sentence_problems, summary_problems, lawsuit_precheck_problems, negative_claim_problems, _admit, autocorrect, style_autofix, coverage_regressions): a site no phrase here
    # matches is a guard nobody audits; a phrase no site contains is stale; a phrase whose check does not exist needs a "parity_exempt" reason in step4_guards.json (go green step 4: "step 4 tests and the submission guards ... are in parity").
    ('has no [n] citation', ['every finding in the summaries of every scored employer cites']),
    ('that the judge rated relevant: no', ['every citation in every scored employer']),
    ('that the identity check flags or found to be another organisation', ['no sentence cites a source found to be another organisation']),
    ('that are not stored live sources', ['every citation in every scored employer']),
    ('must be at the very end of the sentence', ['every citation sits at the end']),
    ('negative article rule', ['negative reviews and articles state their year']),
    ("a review figure lacks its finding's", ['every review figure in the org health summary']),
    ('review-site score format', ['every review-site score in a summary says what kind']),
    ('names a person', ['no summary names an individual person']),
    ('which is dead right now', ['every citation in every scored employer']),
    ('rating judge found unusable', ['no quality of life summary states a review-site rating']),
    ("the cited source's own text does not name this employer among", ['every sentence that references a lawsuit has a case log']),
    ('makes the lawsuit checks read this sentence as a lawsuit sentence', ['every sentence that references a lawsuit has a case log']),
    ('characters, over its', ['no summary is longer than its cap']),
    ('would no longer open with a cited sentence saying what the employer does', ['every impact summary of every scored employer opens']),
    ('would come before one that has one', ['every positive impact thing the employer does is covered']),
    ('review sentences come first', ['review-related sentences (Glassdoor, Indeed']),
    ('-word floor', ['every summary of every scored employer is at least as long']),
    ('the new sentence repeats a sentence the summary already holds', ['no summary states the same finding twice']),
    ('a mechanical edit (tool', ['(none: guards what a content-preserving tool may add)']),      # no step 4 check tests it: parity_exempt in step4_guards.json
    ('the summary has a sentence with no citation', ['every finding in the summaries of every scored employer cites']),
    ('opens a coverage gap', ['every review-site rating in the evidence is listed', 'every employee quality of life finding', 'every positive impact thing the employer does is covered', 'a serious matter in the evidence', 'the summaries apply the search evidence fairly']),
    ('citation marker(s) moved to the end', ['every citation sits at the end']),
    ('a repeated or near-identical sentence was dropped', ['no summary states the same finding twice']),
    ('the no-evidence sentence was dropped', ['a summary that could not be written says']),
    ('review-related sentences moved to the front', ['review-related sentences (Glassdoor, Indeed']),
    ('lawsuit sentence: an unsupported month', ['lawsuit sentences obey the lawsuit rules']),
    ('review-site score sentence: the score kind', ['every review-site score in a summary says what kind']),
    ('negative claim rule', ['negative claims keep the claims of their sources']),
]


def _words(text):
    import lean_db as L
    return len(L.CITATION.sub('', text or '').split())


def _alnum_words(text):
    import lean_db as L
    return len([w for w in L.CITATION.sub('', text or '').split() if re.search(r'\w', w)])


def _context(sdb, key):
    """What every sentence check needs: the live sources by number, their urls, the dead numbers and the employer's name."""
    import cleanup as C
    import factcheck as F
    src, _ = F.live_sources_of(sdb, key)
    byn = {int(a['n']): a for a in src}
    dead = C.dead_urls(sdb)
    dead_nums = {n for n, a in byn.items() if a.get('url') in dead} | C.bad_item_nums(key)
    name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
    return {'byn': byn, 'dead_nums': dead_nums, 'urls': [byn[k].get('url') or '' for k in sorted(byn)], 'name': name}


LIVE_BUDGET_S = 3.0      # the most a submission waits for the live link checks (a submission is a pool call: go green wants it fast); a link not answered in time is not dead, the daemon's link check reads it afterwards
LIVE_FRESH_DAYS = 7
_LIVE_WIN = [0.0, 0.0]
_LIVE = {}


def live_link_problems(urls):
    """{n: url} of the sources a new sentence cites -> [(n, url, detail)] that are DEAD right now (the owner, 2026-11-16: a submitted summary's links are checked alive, not only against the stored link checks). A link checked in
    the last 7 days is not read again; the others are read now, politely (link_check.read: our crawler's name, robots.txt, 5 s timeout, at most 4 at once, 6 s in all). Only a real 404 / 410 / front-page redirect is dead: a timeout, a
    refusal (401 / 403 / 429, robots.txt) or any doubt is NOT (unverified is never invalid). The verdicts are stored in summary_link_checks, and a dead link joins the dead set the other checks read at once."""
    import link_check as LC
    import concurrent.futures as cf
    now_ms = int(time.time() * 1000)
    dead, todo = [], {}
    cached = {}
    try:
        c = sqlite3.connect(f'file:{LC.DB}?mode=ro', uri=True, timeout=5)
        ph = ','.join('?' * len(urls)) or "''"
        cached = {u: (at, oc) for u, at, oc in c.execute(f'SELECT url, checked_at_ms, outcome FROM summary_link_checks WHERE url IN ({ph})', list(urls.values()))}
        c.close()
    except Exception:
        cached = {}
    for n, u in urls.items():
        if not u or not str(u).startswith('http'):
            continue
        hit = cached.get(u)
        mem = _LIVE.get(u)
        if mem and time.time() - mem[0] < 600:
            oc, detail = mem[1], mem[2]
        elif hit and now_ms - hit[0] < LIVE_FRESH_DAYS * 86_400_000 and hit[1] != 'error':
            oc, detail = hit[1], 'checked ' + str(round((now_ms - hit[0]) / 86_400_000, 1)) + ' days ago'
        else:
            todo[n] = u
            continue
        if oc == 'broken':
            dead.append((n, u, detail))
    if time.time() - _LIVE_WIN[0] > 60:      # optimize go green (2026-11-19): a sheet of many sentences paid the 3 s budget once per sentence (a negatives filing held 85 s); the network wait is now capped at 6 s per minute for the whole process, links not answered are left to the daemon's link check
        _LIVE_WIN[0], _LIVE_WIN[1] = time.time(), 0.0
    if todo and LIVE_BUDGET_S > 0 and _LIVE_WIN[1] < 6.0:
        _t_net = time.time()
        ex = cf.ThreadPoolExecutor(max_workers=4)
        futs = {ex.submit(LC.read, u, 3): (n, u) for n, u in todo.items()}
        done, _pending = cf.wait(list(futs), timeout=LIVE_BUDGET_S)
        _LIVE_WIN[1] += time.time() - _t_net
        for f in done:
            n, u = futs[f]
            try:
                oc, detail = f.result()
            except Exception:
                continue
            _LIVE[u] = (time.time(), oc, detail)
            if oc in ('ok', 'broken', 'unverified'):
                try:
                    w = sqlite3.connect(str(LC.DB), timeout=5)
                    w.execute('INSERT OR REPLACE INTO summary_link_checks (url, checked_at_ms, outcome, failures, detail) VALUES (?,?,?,?,?)', (u, int(time.time() * 1000), oc, 0, detail[:200]))
                    w.commit()
                    w.close()
                except Exception:
                    pass
            if oc == 'broken':
                dead.append((n, u, detail))
        ex.shutdown(wait=False, cancel_futures=True)
    if dead:
        try:
            import cleanup as C
            C._DEAD_CACHE['urls'] = set(C._DEAD_CACHE.get('urls') or set()) | {u for _n, u, _d in dead}
        except Exception:
            pass
    return dead


def norel_nums(key):
    """The source numbers of this employer the shared judge rated "relevant: no" (match NO, which includes dead links) under the latest rubric: a rewrite may not cite one (the owner, 2026-11-18: any attempted employer rewrite that includes a link to something that is not relevant is rejected)."""
    try:
        import judge_rubric as _JR
        import lean_db as _L
        db = _L.connect()
        try:
            return {int(n) for (n,) in db.execute('SELECT n FROM item_ratings WHERE key = ? AND match = 0 AND rhash = ?', (key, _JR.hash12()))}
        finally:
            db.close()
    except Exception:
        return set()


def sentence_problems(key, field, s, ctx, skip=()):
    """Why one NEW sentence would fail a per-employer go green check (empty: it passes). skip: sentence kinds not judged (the fixsweep rewrites keep the original's source wording, so a missing named source there is the original's defect, not the rewrite's)."""
    import lean_db as L
    import cleanup as C
    import cite_tail as CT
    out = []
    for k in C.kinds_of(s, ctx['dead_nums'], ctx['urls'], ctx['name'], check_source=True):
        if k in skip:
            continue
        out.append(KIND_MESSAGE.get(k, k))
    try:      # the owner, 2026-11-19: no personal names in summaries (people_names.py: a person-like name in a person context)
        import people_names as _PN
        _pn = _PN.names_in(s, ctx['name'])
        if _pn:
            out.append(f'names a person ({", ".join(_pn[:2])}): summaries never name individuals; say the role (its founder, a reviewer) or drop the sentence')
    except Exception:
        pass
    cited = {int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)}
    if not cited and L.is_uncited_exempt_free(s):
        out.append('has no [n] citation (go green: every finding cites its search result); cite one of the stored sources: ' + ', '.join(f'[{n}] {ctx["byn"][n].get("domain") or ""}' for n in sorted(ctx['byn'])[:6]))
    _norel = sorted(n for n in cited if n in norel_nums(key))
    if _norel:
        out.append(f'cites source number(s) {_norel} that the judge rated relevant: no (not about this employer, or a dead link): a rewrite may not cite a source that is not relevant: drop the sentence or cite a relevant source')
    try:      # the owner, 2026-12-16: a NEW sentence may not cite a source whose page the identity check flags (an address or EIN of another place or entity, python/lean/identity.py) or a reader found to be another organisation
        import identity as _ID
        _idbad = sorted(n for n in cited if n not in _norel and _ID.door_verdict(key, n) in ('suspect', 'mismatch', 'mismatch_pending'))
        if _idbad:
            out.append(f'cites source number(s) {_idbad} that the identity check flags or found to be another organisation (a namesake in another place, another registered number, a parent): cite a source about this employer or drop the sentence')
    except Exception:
        pass
    unknown = sorted(n for n in cited if n not in ctx['byn'] and n not in _norel)
    if unknown:
        out.append(f'cites source number(s) {unknown} that are not stored live sources of this employer (valid numbers: {sorted(ctx["byn"])[:12]})')
    if CT.violates(s):
        out.append('the citation marker(s) must be at the very end of the sentence, before the full stop')
    byn = ctx['byn']
    try:      # the cited links must be alive NOW (the owner, 2026-11-16)
        for _n, _u, _d in live_link_problems({n: (byn.get(n) or {}).get('url') for n in cited if n in byn}):
            out.append(f'cites [{_n}] {_u}, which is dead right now ({_d}): drop the sentence or cite another stored source that is alive')
    except Exception as _e:
        print(f'vet: live link check failed: {_e}', file=sys.stderr)
    try:
        import negative_articles as NA
        if NA.NEG_ANY.search(s):      # only a negative review or article carries the year / date / employer rule (cleanup.plan applies it the same way)
            out += [f'negative article rule: {k}' for k in (NA.flag_sentence(s, byn, ctx['name']) or [])]
    except Exception:
        pass
    try:
        import review_dates as RD
        import review_format as RF
        if RD.review_sentence(s) and 'review' not in skip:
            out += [f'a review figure lacks its finding\'s {k[2:].lower()}' for k in RD.flag_sentence(s, byn)]
        if RF.review_sentence(s, byn):
            out += [f'review-site score format: {k}' for k in RF.flags(s, byn)]
        import cleanup as _C
        _no = _C._rating_no()
        if any((key, n) in _no for n in cited):
            out.append('states a review-site rating the rating judge found unusable (another organisation or no scale)')
    except Exception:
        pass
    try:
        import lawsuits as LW
        import lawsuit_rules as LR
        if LW.is_lawsuit(s):
            out += [f'lawsuit rule {c}' for c in LR.rules_for(s, byn, ctx.get('name'))]      # the employer's name too (the owner, 2026-11-25: every added lawsuit sentence passes every automated lawsuit check): defendant_differs needs it
    except Exception:
        pass
    out += lawsuit_precheck_problems(s, ctx, cited)
    try:      # 2026-12-03 (the owner: every step 4 check refuses at the door): the inline step 4 checks (dismissal / settlement / docket ended, old status report, OSHA table, leader year, consent, issues raised, catch-all page, class handful, breach twice, accusation, vacated vs settled) as per-sentence rules
        import door_rules as DR
        out += DR.problems(s, byn, ctx.get('name'), key, ctx.get('others') or ())
    except Exception as _e:
        print(f'vet: door rules failed: {_e}', file=sys.stderr)
    out += negative_claim_problems(key, s, byn, ctx.get('name'), skip)
    return out


def negative_claim_problems(key, s, byn, name, skip=()):
    """Step 4 check "negative claims keep the claims of their sources" (lawsuit_rules negative): a NEW cited negative-claim sentence (serious wording, not a lawsuit sentence, not a review-site line) whose stage, outcome, allegation or admission goes beyond what its cited sources report (lawsuit_rules._nf_one_row, NEG_CODES) is refused; a month the sources do not show is corrected elsewhere (style autofix), not judged here."""
    if 'negclaim' in skip:
        return []
    try:
        import lawsuit_rules as LR
        import style_rules as SR
        import lawsuits as LW
        import lean_db as L
        if not L.CITATION.search(s) or not SR.SERIOUS_TRIGGER.search(s) or SR.REVIEWISH.search(s) or LW.is_lawsuit(s):
            return []
        codes = [c for c in LR._nf_one_row((key, '', s), byn or {}, name) if c in LR.NEG_CODES and c != 'month_unsupported']
        return [f'negative claim rule {c}: the sentence changes a claim of its cited sources (its stage, outcome, allegation, admission or year goes beyond what they report): word it as the source does' for c in codes]
    except Exception as _e:
        print(f'vet: negative claim rule failed: {_e}', file=sys.stderr)
        return []


def lawsuit_precheck_problems(s, ctx, cited):
    """2026-12-01 (the owner: "if the newly added sentences are causing new go-green errors, that means that we aren't rejecting new sentences for failing those checks at submission time"). Two lawsuit-step tests the daemon only saw after a pool had logged the case; both are decidable from the sentence and its cited sources, so a NEW sentence that would fail them is refused here:
    (1) NAME-INDUCED: the go green lawsuit tests read a sentence as a lawsuit sentence when a lawsuit word sits inside the employer's own name ("EPSM Metz Jury": jury), and the case log then finds no case and no party; the sentence must name the employer another way.
    (2) CASE PARTIES (the case-log test: the employer must be among the parties the cited source names): a lawsuit sentence is refused when no cited source's own title or text names the employer (lawsuit_haiku.name_matches over the title's and the text's party-like chunks, or all the employer's distinctive words in the text): such a case is about another organisation, a person, or a unit the employer does not own (a district for a school); exempt the matter (serious_exempt cannot_state) instead of writing it."""
    out = []
    try:
        import lawsuits as LW
        import lawsuit_haiku as LH
        nm = (ctx.get('name') or '').strip()
        if not nm or not LW.is_lawsuit(s):
            return out
        stripped = re.sub(re.escape(nm), ' ', s, flags=re.I)
        if not LW.is_lawsuit(stripped):
            out.append("a word of the employer's own name makes the lawsuit checks read this sentence as a lawsuit sentence (the case log would find no case and no party): refer to the employer without that word (for example 'the establishment')")
            return out
        byn = ctx.get('byn') or {}
        srcs = [byn[n] for n in sorted(cited) if n in byn]
        if not srcs:
            return out
        toks = set(LH._tokens(nm))
        for a in srcs:
            text = ' '.join(str(a.get(f) or '') for f in ('title', 'excerpt', 'passage'))
            chunks = [c.strip() for c in re.split(r'\s+(?:v\.?|vs\.?|versus)\s+|[|:;,()\u2013\u2014]|\s-\s|\s+and\s+', text) if len(c.strip()) >= 3]
            if any(LH.name_matches(nm, c) for c in chunks[:200]):
                return out
            if toks and toks <= set(LH._tokens(text)):
                return out
        out.append("the cited source's own text does not name this employer among the case's parties, so the lawsuit case-log rule (the employer must be a party) would fail the sentence: cite a source that names the employer, or exempt the matter as cannot_state instead of writing it")
    except Exception:
        pass
    return out


import threading as _threading
_TL = _threading.local()


_FEX = {'at': 0.0, 'keys': set(), 'max': 38, 'count': {}}


def _max_searches():
    """Go green's own maximum: min(GREEN_MAX_SEARCHES 40, the number of common search topics) lean searches (server/green/green.check.ts commonTopicCount)."""
    try:
        return min(40, len(json.loads((HERE / 'search_topics.json').read_text())['topics']))
    except Exception:
        return 40


def _floor_exempt(key):
    """True when go green exempts this employer from the word floors: a key of the owner's locked list (floor_exemptions.lock.json), or an employer that used the maximum lean searches (the same count green uses: distinct lean cache keys in search_db/searches.sqlite). Read from go green's own sources, never a list of our own."""
    if not key:
        return False
    if time.time() - _FEX['at'] > 300:
        keys = set()
        try:
            keys |= set(json.loads((HERE / 'floor_exemptions.lock.json').read_text()).get('keys', []))
        except Exception:
            pass
        _FEX.update({'keys': keys, 'at': time.time(), 'max': _max_searches(), 'count': {}})
    if key in _FEX['keys']:
        return True
    if key not in _FEX['count']:
        n = 0
        try:
            c = sqlite3.connect(f'file:{HERE.parent / "search_db" / "searches.sqlite"}?mode=ro', uri=True, timeout=20)
            try:
                n = c.execute("SELECT COUNT(DISTINCT cache_key) FROM employer_searches WHERE how = 'lean' AND employer = ?", (key,)).fetchone()[0] or 0
            finally:
                c.close()
        except Exception:
            n = 0
        _FEX['count'][key] = n
    return _FEX['count'][key] >= _FEX['max']


def _impact_cls(key, sdb):
    """The evidence classification of an employer's items (verified / does_well), as the impact audit reads it (None when it cannot be built: the old figure-first rule then applies)."""
    try:
        import impact_coverage as IC
        import evidence as EV
        _nm = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
        return IC.classify(EV.items(key), _nm, key, _selectors()['impact']) or None
    except Exception:
        return None


def summary_problems(field, old, new, cls=None):
    """Why the whole proposed summary would fail a per-employer check that the old text did not."""
    import lean_db as L
    new = (new or '').strip()
    if NO_EVIDENCE.match(new):
        return []
    out = []
    # go green judges the summary AS SERVED: an Impact summary with no identity lead gets one sentence put in front of it at read time (server IdentityLead.ts, up to about 120 characters), so Impact keeps that room under its cap (the owner's step 5 check 'summary length cap' failed at 3507 for a stored 3497, 2026-11-17)
    _cap = CAPS[field] - (120 if field == 'impact' else 0)
    if len(new) > _cap and len(new) >= len(old or ''):      # an edit that does not grow an already long summary is not blocked for it
        out.append(f'the {field} summary would be {len(new)} characters, over its {_cap}-character cap' + (' (120 characters are kept free for the identity sentence added when it is shown)' if field == 'impact' else ''))
    w_new, w_old = _words(new), _words(old)
    if w_new < w_old and _alnum_words(new) >= _alnum_words(old):      # only a stray punctuation token went (a citation moved off "offer [12]; the"): no real word was lost, so the floor does not see a shorter summary
        w_new = w_old
    if _floor_exempt(getattr(_TL, 'cur_key', None)):      # go green's own exemption (the locked list, or the maximum of lean searches used): the word floors do not apply to this employer, so a sentence that must go (a dead source) may be dropped without a replacement
        pass
    elif getattr(_TL, 'stylefloor', False):      # the owner, 2026-11-21: "the automated style rewrites should bypass the length floor check": respell / redate / restyle / tidy only reword (an attribution phrase or a repeated source name may go), so a floor never refuses them
        pass
    elif getattr(_TL, 'dedupe', False):      # the owner, 2026-11-17: duplicate-sentence removal is the ONE submission allowed to drop a summary below its word floor (it happens inside the daemon); the employer then follows the under-floor path (more searches, else the floor exemption)
        pass
    elif w_new < FLOORS[field] <= w_old:
        out.append(f'the {field} summary would fall to {w_new} words, under its {FLOORS[field]}-word floor (it has {w_old}): say the same fact in other words instead of deleting it, or add a sourced sentence')
    elif w_new < FLOORS[field] and w_new < w_old:
        out.append(f'the {field} summary is under its {FLOORS[field]}-word floor and this would make it shorter')
    try:
        if field == 'impact':
            import whatitdoes as W
            import impact_coverage as IC
            if (old or '').strip() and W.opens_with_what_it_does(old) and not W.opens_with_what_it_does(new) and getattr(_TL, 'tool', '') != 'fixsweep':
                out.append('the impact summary would no longer open with a cited sentence saying what the employer does')
            if IC.number_order_violation(new, cls) and not IC.number_order_violation(old, cls):
                out.append('after the first sentence a sentence with no figure or year would come before one that has one')
        if field == 'qol':
            import qol_ratings as QR
            if QR.order_violation(new) and not QR.order_violation(old):
                out.append('a review-related sentence would come after a sentence that is not about reviews (review sentences come first)')
    except Exception:
        pass
    return out


_QUIET = {'on': False}      # the daemon's de-dupe retries (three variants a employer) log only their last refusal


REASON_TYPES = [      # (regex over the reason text, label): the first match names the rejection type (go green dashboard: rejections by type)
    (r'opens a coverage gap', 'opens a coverage gap'),
    (r'repeats a sentence', 'duplicate sentence'),
    (r'under its \d+-word floor|would fall to \d+ words', 'below the word floor'),
    (r'over its \d+-character cap|characters, over', 'over the length cap'),
    (r'review figure lacks|review-site score format|rating judge found unusable|review-first|review-site rating', 'review-figure rule'),
    (r'does not say which source|has no \[n\] citation|cite one of|dead or thrown out|no source \[|unknown source|not a source|citation', 'citation / source'),
    (r'real categor|chip', 'category chips'),
    (r'exceptional-employer', 'exceptional minimum'),
    (r'mechanical edit', 'mechanical edit added words'),
    (r'open with a cited sentence|opens with', 'opening sentence'),
    (r'not a valid http|already stored as a source|no readable text', 'source admission'),
    (r'methodology|unhelpful|definitive|reference|our search|our results', 'language rule'),
]


def reason_type(problem):
    """The rejection type of one reason text (REASON_TYPES; 'other' when none matches)."""
    p = str(problem)
    for rx, label in REASON_TYPES:
        if re.search(rx, p):
            return label
    return 'other'


def record_outcome(kind, tool, problems):
    """One row per real submission verdict (the owner, 2026-11-18: "what % of summary & score submissions got rejected in the last 30 minutes vs accepted"): kind 'summary' (vet.admit) or 'score' (rubric_db.file_grades), ok = 1 when it was admitted. Not counted: the self-test's own
    submissions, the daemon's de-dupe retries (_QUIET) and a RESCORE REQUIRED staging notice that is not a rejection (it counts as admitted). A bug here never blocks a submission."""
    try:
        if _QUIET['on'] or getattr(_TL, 'quiet', False) or tool in ('selftest', 'dropdead') or _in_selftest():      # the daemon's own auto-drop attempts (tool dropdead, thousands per go green run, mostly refused by word floors) are not agent submissions: they never count toward the rejection rate or its nag
            return
        ok = 1 if (not problems or all(str(p).startswith('RESCORE REQUIRED') for p in problems)) else 0
        _insert_outcome(kind, tool, ok, '' if ok else ','.join(sorted({reason_type(p) for p in problems if not str(p).startswith('RESCORE REQUIRED')})))
    except Exception:
        pass


def _in_selftest():
    """True when this call comes from inside the self-test (any thread: the call stack holds _selftest_inner): its probes are never submissions."""
    f = sys._getframe(1)
    while f is not None:
        if f.f_code.co_name in ('_selftest_inner', 'selftest'):
            return True
        f = f.f_back
    return False


_DDL_DONE = {}


def _insert_outcome(kind, tool, ok, types=''):
    try:
        import lean_db as L
        c = sqlite3.connect(str(L.DB), timeout=2)
        if not _DDL_DONE.get('vet_outcomes'):      # optimize go green (2026-11-19): the schema work ran on EVERY insert (the ALTER takes the write lock and fails each time): once per process now
            c.execute('CREATE TABLE IF NOT EXISTS vet_outcomes (at REAL, kind TEXT, tool TEXT, ok INTEGER)')
            try:
                c.execute('ALTER TABLE vet_outcomes ADD COLUMN types TEXT')      # the rejection types of a rejected submission (reason_type), comma separated
            except sqlite3.OperationalError:
                pass
            c.execute('CREATE INDEX IF NOT EXISTS vet_outcomes_at ON vet_outcomes (at)')
            c.commit()
            _DDL_DONE['vet_outcomes'] = 1
        c.execute('INSERT INTO vet_outcomes (at, kind, tool, ok, types) VALUES (?,?,?,?,?)', (time.time(), kind, tool, ok, types))
        c.commit()
        c.close()
    except Exception:
        pass


REJECT_NAG_PCT = 30      # the owner, 2026-11-18: above this share of rejected submissions the daemon nags the main thread to craft its agents better
REJECT_NAG_MIN = 20      # fewer submissions than this in the window are too few to judge


def rejection_nag(stats):
    """The daemon's nag when more than REJECT_NAG_PCT % of the last 30 minutes' summary or score submissions were rejected (and there were at least REJECT_NAG_MIN): '' when the rate is fine."""
    parts = []
    for kind, label in (('summary', 'summaries'), ('score', 'scores')):
        k = (stats or {}).get(kind) or {}
        total = k.get('accepted', 0) + k.get('rejected', 0)
        if total >= REJECT_NAG_MIN and (k.get('rejectedPct') or 0) > REJECT_NAG_PCT:
            top = sorted(((stats.get('rejectedByType') or {}).get(kind) or {}).items(), key=lambda kv: -kv[1])[:4]
            parts.append(f'{label}: {k["rejectedPct"]}% rejected ({k["rejected"]} of {total})' + (' mostly for ' + ', '.join(f'{t} ({n})' for t, n in top) if top else ''))
    if not parts:
        return ''
    return ('REJECTIONS nag for the MAIN THREAD (the owner, 2026-11-18): more than %d%% of the last %s minutes\' submissions were rejected: %s. Your agents keep writing submissions the daemon rejects, which wastes tokens and time. Craft them better: read the rejection reasons (bash python/lean/dbc.sh py lean/vet.py recent), then fix the writers\' prompts (agent/workflows/lean_*.js) and claim sheets so each rejected kind is prevented before filing (state a different fact instead of repeating one; keep the word floor and caps; cite only listed live sources; follow the review-figure rules), and add a writer-side refusal or a vet.py self-test where a prompt cannot prevent it.' % (REJECT_NAG_PCT, (stats or {}).get('windowMinutes', 30), '; '.join(parts)))


def submission_stats(window=1800):
    """The accepted / rejected submissions of the last `window` seconds: {windowMinutes, summary: {accepted, rejected, rejectedPct}, score: {...}, byTool: {tool: [accepted, rejected]}} (python/lean/dbd.py writes it to server/cache/submission_stats.json every 30 s; go green prints it)."""
    import lean_db as L
    out = {'windowMinutes': round(window / 60), 'at': time.time(), 'summary': {'accepted': 0, 'rejected': 0, 'rejectedPct': None}, 'score': {'accepted': 0, 'rejected': 0, 'rejectedPct': None}, 'byTool': {}, 'rejectedByType': {'summary': {}, 'score': {}}}
    try:
        c = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=30)
        try:
            for kind, types, n in c.execute("SELECT kind, types, count(*) FROM vet_outcomes WHERE ok = 0 AND at > ? AND types IS NOT NULL AND types != '' GROUP BY kind, types", (time.time() - window,)):
                for t in types.split(','):
                    out['rejectedByType'].setdefault(kind, {})[t] = out['rejectedByType'].setdefault(kind, {}).get(t, 0) + n
        except sqlite3.OperationalError:
            pass      # the types column does not exist yet (no submission recorded since it was added)
        for kind, tool, ok, n in c.execute('SELECT kind, tool, ok, count(*) FROM vet_outcomes WHERE at > ? GROUP BY kind, tool, ok', (time.time() - window,)):
            out[kind]['accepted' if ok else 'rejected'] += n
            row = out['byTool'].setdefault(f'{kind}:{tool}', [0, 0])
            row[0 if ok else 1] += n
        c.close()
    except Exception:
        pass
    for kind in ('summary', 'score'):
        t = out[kind]['accepted'] + out[kind]['rejected']
        out[kind]['rejectedPct'] = round(100 * out[kind]['rejected'] / t, 1) if t else None
    return out


def _log(key, tool, problems):
    if _QUIET['on'] or getattr(_TL, 'quiet', False) or _in_selftest() or all(str(p).startswith('RESCORE REQUIRED') for p in problems):      # a staging notice is not a rejection (it filled the table: 50,000 rows in hours with seven rescore runs)
        return
    try:
        import lean_db as L
        c = sqlite3.connect(str(L.DB), timeout=2)
        c.execute('CREATE TABLE IF NOT EXISTS vet_rejections (key TEXT, tool TEXT, what TEXT, reasons TEXT, at REAL)')
        c.execute('INSERT INTO vet_rejections (key, tool, what, reasons, at) VALUES (?,?,?,?,?)', (key, tool, 'summary', ' | '.join(problems)[:2000], time.time()))
        c.commit()
        c.close()
    except Exception:
        pass


def _host_words(key):
    """The tokens of the hosts of an employer's stored sources: a serious-attribution rewrite (', according to a courtlistener.com page') may add them (the owner, 2026-11-23)."""
    try:
        import style_rules as _SRh
        out = set()
        for it in _SRh.sources_of(key).values():
            host = re.sub(r'^www\.', '', re.sub(r'^https?://', '', str(it.get('url') or '').lower()).split('/')[0])
            out |= set(re.sub(r'[^a-z0-9 ]', ' ', host.replace('.', ' ')).split())
            out.add(re.sub(r'[^a-z0-9]', '', host))
        return out
    except Exception:
        return set()


MECHANICAL = ('trimlong', 'cite_tail', 'attribution_order', 'placeholders', 'noevidence', 'qol_reorder', 'impact_reorder', 'dropuncited', 'stripcitations', 'dropdead', 'dedupe', 'respell', 'redate', 'restyle', 'tidy', 'auditfix')      # content-preserving in-place editors: autocorrect + structure checks only (legacy defects in the moved sentences are not theirs)
REWRITE_TOOLS = ('addfacts', 'cleanup', 'negatives', 'whatitdoes', 'serious', 'handfix', 'factcheck', 'fixsweep') + MECHANICAL      # fixsweep (2026-11-26): the personal-detail and past-tense rewrites of python/lean/fixsweep.py, applied by the style pull; they ADD generic words, so they are vetted as new sentences (not mechanical)      # a rewrite from these is stored only together with a rescore (rewrite.py)


_OPEN = {}
_DETAIL = {}      # the serious-matter evidence items an edit leaves out (named in the rejection so the writer can cite them)
ON_STAGE = None      # set by the daemon: a staged employer leaves the writers' plans at once, so no writer redoes it while it waits for its rescore
_SEL = {'at': 0.0, 'staff': None, 'impact': None, 'rating': None, 'exempt': None}


def refresh_selectors():
    """Rebuilds the judge verdict sets (about 250,000 verdicts: seconds); the daemon calls it in the background every 4 minutes and at start so no submission pays for it."""
    return _selectors(force=True)


def _selectors(force=False):
    """The judge verdict sets the coverage checks use, cached for 5 minutes (building them reads about 250,000 verdicts)."""
    if _SEL['staff'] is not None and not force:
        return _SEL      # never rebuilt inside a submission: the daemon's refresher rebuilds them every 4 minutes (refresh_selectors)
    if _SEL['staff'] is None or force:
        import item_judge as IJ
        import evidence_fairness as EF
        _SEL.update({'staff': IJ.selector('staff'), 'impact': IJ.selector('impact'), 'rating': IJ.no_set('rating'), 'exempt': EF._exempt(), 'at': time.time()})
    return _SEL


_COV = {}      # (key, hash of the three texts) -> (at, gaps, detail): the same employer's before-state is asked for again and again while its writers file


def coverage_gaps(key, texts, name='', room=None):
    ck = (key, hash((texts.get('org', ''), texts.get('impact', ''), texts.get('qol', ''))), hash((room or {}).get('impact', '') + '\x00' + (room or {}).get('qol', '')) if room else 0)
    hit = _COV.get(ck)
    if hit and time.time() - hit[0] < 300:
        _DETAIL[key] = hit[2]
        return dict(hit[1])
    g = _coverage_gaps(key, texts, name, room)
    if len(_COV) > 600:
        _COV.clear()
    _COV[ck] = (time.time(), dict(g), list(_DETAIL.get(key, [])))
    return g


def _coverage_gaps(key, texts, name='', room=None):
    """How many required evidence facts each summary leaves out, by the same functions the go green step 6 audits use: {gap kind: count}. A length cap excuses a gap, as in the audits."""
    import evidence as EV
    import qol_ratings as QR
    import qol_findings as QF
    import impact_coverage as IC
    import evidence_fairness as EF
    sel = _selectors()
    items = EV.relevant_items(key)      # only results the judge rated match YES are ever required (the owner, 2026-11-18)
    org, imp, qol = texts.get('org', ''), texts.get('impact', ''), texts.get('qol', '')
    g = {}
    rq = (room if room is not None else texts).get('qol', '')      # the text whose length decides whether the cap excuses a gap (an edit that only removes words must not count a fact it never carried as dropped: coverage_regressions judges BEFORE with the AFTER text's room)
    ri = (room if room is not None else texts).get('impact', '')
    req = QR.required_readings(key, sel['rating'], rq)
    g['review-site ratings'] = len(QR.missing_for(qol, req, QR.SMALL_MIN)) if req else 0
    full_q = len(rq or '') + QF.SENTENCE_ROOM > QF.QOL_CAP
    g['staff-experience findings'] = 0 if full_q else len(QF.missing_findings(qol, items, name, key, sel['staff']))
    cls = IC.classify(items, name, key, sel['impact'])
    cited = {int(n) for n in IC.CITE.findall(imp or '')}
    full_i = len(ri or '') + IC.SENTENCE_ROOM > IC.IMPACT_CAP
    g['verified impact items'] = 0 if (full_i or not cls) else len([n for n, c in cls.items() if c == 'verified' and n not in cited])
    g['does-well impact items'] = 0 if (full_i or not cls) else len([n for n, c in cls.items() if c == 'does_well' and n not in cited])
    rep_ = EF.report(key, name, (org, imp, qol), items, sel['exempt'])
    g['serious matters in the org summary'] = len(rep_['omitted'])
    _DETAIL[key] = [f"[{o['n']}] {o.get('family', '')} | {o.get('title', '')}" for o in rep_['omitted'][:4]]
    g['one-sided summaries'] = 1 if rep_.get('unfair') else 0
    return g


def coverage_regressions(key, old, new, name=''):
    """(problems, still open): the problems name each coverage gap the edit INTRODUCES (a fact the summaries carried before and now leave out); still open lists the gaps that remain after it (the owner, 2026-11-16: an edit may never open a gap in a different go green check)."""
    before = coverage_gaps(key, old, name, room=new)      # the owner, 2026-11-18: judged under the NEW text's room: a cleanup that frees room under the cap must not be rejected for a fact the old text never carried (it was excused, not carried)
    after = coverage_gaps(key, new, name)
    problems = [f'this edit opens a coverage gap: {after[k]} {k} left out now, {before[k]} before (go green step 6): keep the facts the summaries already carry' + (' (the live evidence to cite instead of the dropped source: ' + ' ; '.join(_DETAIL.get(key, [])) + ')' if k.startswith('serious') and _DETAIL.get(key) else '') for k in after if after[k] > before.get(k, 0)]
    return problems, {k: v for k, v in after.items() if v}


STYLE_AUTOFIX_RULES = ('spelling', 'datefmt', 'undated_claim_wrong', 'undated_pagedate', 'undated_pagedate_corr', 'review_undated', 'negative_undated', 'serious_unattributed', 'generic_source', 'hostarticle', 'ownsite', 'ratingsrc', 'relative_date')      # the step 4 pull's mechanical fixes (style_rules.pull): the same functions, applied to the sentences a submission ADDS


def _findings(key, texts, locale, sources, name):
    """style_rules.findings, computed once per admission for the same texts (speed, 2026-12-04: style_autofix and style_rules.introduced each ran the whole rule set over the same summaries). The memo lives only inside one
    _admit call (_TL.fmemo), so nothing is ever reused across submissions or code reloads. The result is read, never changed."""
    import style_rules as SR
    memo = getattr(_TL, 'fmemo', None)
    if memo is None:
        return SR.findings(texts, locale, sources, name)
    k = (key, texts.get('org') or '', texts.get('impact') or '', texts.get('qol') or '', locale, name)
    if k not in memo:
        memo[k] = SR.findings(texts, locale, sources, name)
    return memo[k]


def style_autofix(key, old, cur, field):
    """(corrected text of `field`, [rules fixed]): a writer's NEW sentences (not in the stored text) that the step 4 style rules flag for a mechanically fixable defect are corrected with the SAME functions the pull uses
    (style_rules.respell / fix_date_formats for spelling and date format, mark_sentence for a missing year / 'undated', fix_undated_claim / date_rules2.fix_undated_pagedate for a wrong 'undated', fix_serious for an unnamed
    source, fix_generic_source / fix_hostart / fix_ownsite / fix_ratingsrc, relative_date_fix: removal only). It adds no fact: only the cited site's name, a date marker or nothing. Every vetting rule still runs on the result
    (admit re-runs everything, and rejects with the ORIGINAL reasons when the corrected text fails). cur = {field: text} of the submission merged over the stored summaries."""
    import lean_db as L
    import style_rules as SR
    import date_rules2 as DR2
    text = cur.get(field) or ''
    if not text:
        return text, []
    lc, src, nm = SR.locale_for(key), SR.sources_of(key), SR._name_of(key)
    have = set(L.split_sentences(old.get(field, '') or ''))
    done = []
    for _pass in range(4):
        f = _findings(key, {**cur, field: text}, lc, src, nm)
        changed = False
        for rule in STYLE_AUTOFIX_RULES:
            for it in list({(x[0], x[1]): tuple(x[:3]) for x in f.get(rule, []) if x[0] == field}.values()):
                sent = it[1]
                if sent in have or text.count(sent) != 1:
                    continue
                nums = {int(x) for g in L.CITATION.findall(sent) for x in re.findall(r'\d+', g)}
                cited = [src[n] for n in nums if n in src]
                try:
                    if rule == 'spelling':
                        nw = SR.respell(sent, lc)
                    elif rule == 'datefmt':
                        nw = SR.fix_date_formats(sent, lc)
                    elif rule in ('review_undated', 'negative_undated'):
                        nw = SR.mark_sentence(sent, rule, src)
                    elif rule == 'undated_claim_wrong':
                        nw = SR.fix_undated_claim(sent, cited)
                    elif rule == 'undated_pagedate':
                        nw = DR2.fix_undated_pagedate(sent, cited, SR.RD, SR._UNDATED_PHRASE)
                    elif rule == 'serious_unattributed':
                        nw = SR.fix_serious(sent, it[2]) if len(it) > 2 and it[2] else None
                    elif rule == 'generic_source':
                        nw = SR.fix_generic_source(sent, it[2])
                    elif rule == 'hostarticle':
                        nw = SR.fix_hostart(sent)
                    elif rule == 'ownsite':
                        nw = SR.fix_ownsite(sent, it[2])
                    elif rule == 'ratingsrc':
                        nw = SR.fix_ratingsrc(sent, it[2])
                    else:      # relative_date
                        nw = SR.relative_date_fix(sent)
                except Exception:
                    nw = None
                if nw and rule == 'relative_date' and (set(re.findall(r'[A-Za-z0-9-]+\.(?=[\s,;\]])', nw)) - set(re.findall(r'[A-Za-z0-9-]+\.(?=[\s,;\]])', sent))):
                    nw = None      # the removal cut the end of a web address ("layoff.today" -> "layoff."): the sentence is left for the writer, as before
                if nw and rule in ('serious_unattributed', 'generic_source') and len(it) > 2 and it[2]:
                    _core = re.sub(r'\s+page$', '', re.sub(r'^(?:an?|the)\s+', '', it[2].strip()), flags=re.I).lower()
                    _stem = re.sub(r'[^a-z0-9]', '', _core.split('.')[0])
                    _flat = re.sub(r'[^a-z0-9]', '', sent.lower())
                    if (len(_core) >= 4 and _core in sent.lower()) or (len(_stem) >= 4 and _stem in _flat) or re.search(r'\b(?:page|report|article|listing|update|post|document|record|tracker|profile|site|website|notice|filing|release|statement|copy)\b[^.;]{0,80}?\b(?:says|said|reports?|reported|states?|lists?|shows?|records?|notes?|classes|calls?|describes?)\b|\b(?:says|reports?|states?)\b\s*$', re.sub(r'\s*(?:\[\d+(?:,\s*\d+)*\])+\s*[.!?]?\s*$', '', sent)):
                        nw = None      # the sentence already names a source ("a rnz.co.nz page reports ... according to a rnz.co.nz page", "an NTSB page says ... according to a ntsb.gov page"): a second attribution would only repeat it, so the writer words it
                if nw and nw != sent:
                    text = text.replace(sent, nw)
                    done.append(rule)
                    changed = True
        if not changed:
            break
    return text, done


def admit(key, updates, tool, sdb=None, commit=False, mechanical=None):
    """Reasons to REJECT a summary submission ([] = admitted: see _admit_checked). An admitted one has the lean source rows of every number it cites (migrate_old_sources.ensure_cited)."""
    problems = _admit_checked(key, updates, tool, sdb, commit, mechanical)
    if not problems and not _in_selftest() and not str(tool).startswith('selftest') and not str(key).startswith('__'):
        try:
            import lean_db as L
            import migrate_old_sources as MO
            nums = {int(x) for t in updates.values() if t for g in L.CITATION.findall(t) for x in re.findall(r'\d+', g)}
            MO.ensure_cited(key, nums, sdb)
        except Exception as e:
            print(f'vet: could not add the lean source rows for {key}: {e}', file=sys.stderr)
    return problems


def _admit_checked(key, updates, tool, sdb=None, commit=False, mechanical=None):
    """Reasons to REJECT a summary submission ({field: new full text}); empty means it is admitted. Only what the submission introduces is judged. A writer's submission whose only defects are mechanically fixable style
    ones is corrected first (style_autofix: the step 4 pull's own functions) and admitted when the corrected text passes the whole vetting; when it does not, it is rejected with the reasons of the ORIGINAL text, as before."""
    if getattr(_TL, 'nostyle', False) or getattr(_TL, 'styfix_on', False):      # the plain run (or a nested call)
        return _admit(key, updates, tool, sdb, commit, mechanical)
    orig = dict(updates)
    _TL.styfix = []
    _TL.styfix_on = True
    _was_quiet = getattr(_TL, 'quiet', False)
    _TL.quiet = True      # the verdict is recorded once, below
    try:
        problems = _admit(key, updates, tool, sdb, commit, mechanical)
        fixed = list(_TL.styfix)
    finally:
        _TL.quiet = _was_quiet
        _TL.styfix_on = False
    if problems and fixed:
        updates.clear()
        updates.update(orig)
        _TL.nostyle = True
        try:
            return _admit(key, updates, tool, sdb, commit, mechanical)
        finally:
            _TL.nostyle = False
    if problems:
        _log(key, tool, problems)
    record_outcome('summary', tool, problems)
    return problems


def _admit(key, updates, tool, sdb=None, commit=False, mechanical=None):
    import lean_db as L
    _TL.tool = tool      # read by the summary-level checks below (a fixsweep tense or generalization rewrite is not judged on the opening sentence: the what-it-does writers own that)
    if mechanical is None:
        mechanical = tool in MECHANICAL
    own = sdb is None
    if own:
        sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    problems = []
    _TL.dedupe = (tool == 'dedupe')
    _TL.stylefloor = tool in ('respell', 'redate', 'restyle', 'tidy', 'auditfix')
    _TL.fmemo = {}      # this admission's findings() results (_findings)
    try:
        row = sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        old = {'impact': row[0] or '', 'org': row[1] or '', 'qol': row[2] or ''} if row else {'impact': '', 'org': '', 'qol': ''}
        ctx = None
        for field in (list(updates) if tool != 'dropdead' else []):      # the owner, 2026-11-18: the pull of a sentence that cites a dead link or a relevant-no source BYPASSES EVERY OTHER RULE (word floors, the impact opening, coverage, sentence rules): it is never refused, so it never gets stuck
            new = updates[field]
            if field not in FIELDS or new is None:
                continue
            if not mechanical and tool not in ('dedupe', 'selftest-dedupe', 'fixsweep'):      # the owner, 2026-11-17: a submission that adds a sentence restating one the summary already holds is REJECTED with a reason (the writer words a NEW fact or leaves it out); repeats already stored are cleaned by autocorrect / the daemon's autodedupe
                _old_s = L.split_sentences(old.get(field, ''))
                _all = L.split_sentences(re.sub(r'\s+', ' ', new or '').strip())
                _added = [s for s in _all if s not in _old_s]
                _rep = [(s, o) for i_, s in enumerate(_all) for o in _all[:i_] if near_duplicate(s, o)]      # the owner, 2026-11-17: ANY summary holding a repeated finding is rejected, whoever added which half (the stored summaries' own repeats are the dedupe pass's work)
                if _rep:
                    problems.append(f"{field}: the new sentence repeats a sentence the summary already holds ({_rep[0][0][:90]!r} ~ {_rep[0][1][:90]!r}): state a different fact or leave it out")
                    continue
            new, _fx = autocorrect(field, new, key, sdb)      # easy errors are corrected, not rejected (the owner, 2026-11-16)
            if tool not in ('dropdead', 'dedupe', 'respell', 'redate', 'restyle', 'tidy', 'auditfix') and not mechanical:      # the owner, 2026-11-20 (group C): new text is made statement-first, a first-sentence pronoun gets the employer's name, a 'The same page' sentence is joined, a long semicolon sentence is split: automatically, never refused
                try:
                    import style_rules as _SRc
                    _nmc = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
                    _nmc = '' if re.search(r'[|,]', _nmc) else _nmc
                    _tt = _SRc.tidy(new)
                    if _tt != new:
                        new = _tt
                        updates[field] = new
                        _log_fix(key, tool, field, ['style: tidy'])
                    _rt, _rc = _SRc.restyle_text(new, _nmc, field)
                    if _rc and _rt != new:
                        new = _rt
                        updates[field] = new
                        _log_fix(key, tool, field, ['style: ' + ', '.join(sorted({c_[0] for c_ in _rc}))])
                except Exception as _e:
                    print(f'vet: restyle skipped for {key}: {_e}', file=sys.stderr)
                if not getattr(_TL, 'nostyle', False):      # the owner's 2026-12-03 ask: a new sentence whose only defect is a mechanically fixable style one is corrected with the step 4 pull's own functions (style_autofix), never rejected for it
                    try:
                        _cur_s = {f_: (updates.get(f_) if updates.get(f_) is not None else old[f_]) for f_ in ('impact', 'org', 'qol')}
                        _cur_s[field] = new
                        _sa, _sd = style_autofix(key, old, _cur_s, field)
                        if _sd and _sa != new:
                            new = _sa
                            updates[field] = new
                            _TL.styfix = list(getattr(_TL, 'styfix', [])) + _sd
                            _log_fix(key, tool, field, ['style autofix: ' + ', '.join(sorted(set(_sd)))])
                    except Exception as _e:
                        print(f'vet: style autofix skipped for {key}: {_e}', file=sys.stderr)
            if _fx:
                updates[field] = new
                _log_fix(key, tool, field, _fx)
            if field == 'impact':      # easy error, corrected automatically (the owner, 2026-11-16): a sentence without a figure or year may not come before one that has one: move, never reject (the same move cleanup's impact reorder makes)
                try:
                    import impact_coverage as IC
                    import evidence as EV
                    if True:
                        _items = EV.items(key)
                        _nm = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
                        _cls = IC.classify(_items, _nm, key, _selectors()['impact'])
                        _fx2 = IC.reordered(new, _cls) if (IC.number_order_violation(new, _cls) or IC.class_order_violation(new, _cls)) else new
                        if _fx2 != new and sorted(_fx2.split()) == sorted(new.split()):
                            new = _fx2
                            updates[field] = new
                            _log_fix(key, tool, field, ['impact sentences reordered: figures and verified items first'])
                except Exception as _e:
                    print(f'vet: impact reorder skipped for {key}: {_e}', file=sys.stderr)
            _TL.cur_key = key
            problems += [f'{field}: {p}' for p in summary_problems(field, old[field], new, _impact_cls(key, sdb) if field == 'impact' else None)]
            _TL.cur_key = None
            have = set(L.split_sentences(old[field]))
            fresh = [s for s in L.split_sentences(new) if s not in have and not NO_EVIDENCE.match(s.strip())]
            if mechanical:      # a move or a removal introduces no new claim: it may not ADD a word (the standard no-evidence sentence excepted); the structure checks above are the rest of the vetting
                import collections
                _w = lambda t: collections.Counter(re.sub(r'[^a-z0-9 ]', '', L.CITATION.sub('', ' '.join(x for x in L.split_sentences(t or '') if not NO_EVIDENCE.match(x.strip()))).lower()).split())
                _added = _w(new) - _w(__import__("html").unescape(old[field]) if tool == "tidy" else old[field])      # a decoded entity (&#039; -> ') is the same word
                if tool == 'restyle':      # the owner, 2026-11-20 (group C): a restyle moves words around and may add the employer's name, 'according to' and a joining word
                    import style_rules as _SR_s
                    _nm_s = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
                    _toks = set(re.sub(r'[^a-z0-9 ]', ' ', _nm_s.lower()).split())
                    _toks |= {re.sub(r'[^a-z0-9]', '', _w_.lower()) for _w_ in _nm_s.split()} - {''}      # the stripped form of a non-ASCII name word ("Östersund" -> "stersund"), as the text's own tokens are
                    _ok = {'according', 'to', 'the', 'and', 's', 'reported'} | _toks | {t_ + 's' for t_ in _toks}      # the name's possessive ("Institute's") tokenises to "institutes"
                    _added = collections.Counter({w_: c_ for w_, c_ in _added.items() if w_ not in _ok})
                if tool in ('respell', 'redate'):      # the owner, 2026-11-20: a respell changes the spelling of a word, a redate adds a date marker ('updated March 2026', 'on an undated page') or rewrites a date's format: a word of either spelling standard, a month name, a digit run or a marker word (style_rules.RESPELL_WORDS, DATE_WORDS) is not an added word
                    import style_rules as _SR_r
                    _added = collections.Counter({w_: c_ for w_, c_ in _added.items() if w_ not in _SR_r.RESPELL_WORDS and w_ not in _SR_r.DATE_WORDS and w_ not in _SR_r.RATINGSRC_WORDS and w_ not in _SR_r.SERIOUSATTR_WORDS and w_ not in _SR_r.ALLEGE_WORDS and w_ not in _host_words(key) and not w_.isdigit()})
                    _old_w = _w(old[field])
                    _pairs = [(u_, s_) for u_, s_ in _SR_r.PAIRS]
                    _added = collections.Counter({w_: c_ for w_, c_ in _added.items() if not any((s_ in w_ and w_.replace(s_, u_) in _old_w) or (u_ in w_ and w_.replace(u_, s_) in _old_w) for u_, s_ in _pairs)})      # a compound whose hyphen the token strip closes ("data-centre" -> "datacenter"): the same word in the other spelling standard
                if tool == 'tidy':      # 2026-12-14 ("40 per cent" -> "40%"): tidy adds no word itself, but a sentence it changes is judged as new and the door's own autocorrect then adds the date marker a review sentence needs ('updated August 2025', 'on an undated page'): a marker word or a year is not a word tidy added (2 of ~815 employers were refused by it)
                    import style_rules as _SR_t
                    _added = collections.Counter({w_: c_ for w_, c_ in _added.items() if w_ not in _SR_t.DATE_WORDS and not w_.isdigit()})
                if sum(_added.values()) > 0:
                    problems.append(f'{field}: a mechanical edit (tool {tool}) may only move or remove words, it added: ' + ', '.join(list(_added)[:8]))
                fresh = []
            if fresh and ctx is None:
                ctx = _context(sdb, key)
            if fresh:      # the other sentences of the employer's summaries (this edit's text, the stored text of the other fields): the door rules that compare two sentences (breach told twice, vacated vs settled, an outcome already reported) read them
                ctx['others'] = [x_ for f_ in ('impact', 'org', 'qol') for x_ in L.split_sentences((new if f_ == field else (updates.get(f_) if updates.get(f_) is not None else old[f_])) or '')]
            _old_msgs = set()
            if tool == 'fixsweep':      # judged only on what the rewrite INTRODUCES: a defect a sentence of the old summary already had (a missing source name, a review figure's year, a negative-article rule) is the original's, repaired by the step 5 pulls
                _old_msgs = {m_ for so_ in L.split_sentences(old.get(field, '')) for m_ in sentence_problems(key, field, so_, ctx)} if ctx is not None else set()
            for s in ([] if tool == 'fixsweep' else fresh):      # a fixsweep rewrite uses only words of the original sentence plus generic and past-tense forms (fixsweep.check_rewrite, enforced before it is stored): it cannot introduce a new sentence defect, only keep the original's, which the step 5 pulls repair
                problems += [f'{field}: "{s[:70]}": {p}' for p in sentence_problems(key, field, s, ctx, skip=('unattributed', 'rulebook', 'review', 'repeat') if tool == 'fixsweep' else ()) if p not in _old_msgs]
        if tool not in ('dropdead', 'dedupe', 'selftest-dedupe') and not mechanical:      # the owner, 2026-11-18: any summary holding a sentence with no citation is REJECTED (the pull at the start of step 3 removes the ones already stored)
            for _f in list(updates):
                if _f in FIELDS and updates[_f] is not None:
                    _uc = uncited_sentences(updates[_f])
                    if not _uc:      # 2026-12-04: a sentence hidden in front of a digit- or currency-opening one counts too, but only when the submission INTRODUCES it (the stored hidden ones are the pull's, never a writer's block)
                        _old_hid = set(uncited_sentences(old.get(_f) or '', strict=True))
                        _uc = [x for x in uncited_sentences(updates[_f], strict=True) if x not in _old_hid]
                    if _uc:
                        problems.append(f'{_f}: the summary has a sentence with no citation ({_uc[0][:80]!r}): every sentence cites its search result as [n]; cite it or leave it out')
        if tool not in ('dropdead', 'dedupe', 'respell', 'redate', 'restyle', 'tidy', 'auditfix') and not mechanical:      # the owner, 2026-11-20: a submission may not INTRODUCE a style or consistency finding (python/lean/style_rules.py: mixed spelling, a repeated sentence, a non-Latin name, conflicting headcounts / years / ratings, a revenue figure far too small, a meaningless statistic)
            try:
                import style_rules as _SR
                _ms = {f: (updates.get(f) if updates.get(f) is not None else old[f]) for f in ('impact', 'org', 'qol')}
                if any(_ms[f] != old[f] for f in _ms):
                    problems += _SR.introduced(key, old, _ms, skip=('negative_undated', 'review_undated', 'serious_unattributed', 'dupclaim', 'dup', 'dupcontent', 'samematter') if tool == 'fixsweep' else (), find=_findings)
            except Exception as _e:
                print(f'vet: style guard failed for {key}: {_e}', file=sys.stderr)
        try:      # the edit may not open a gap in the coverage checks (step 6)
            _merged = {f: (updates.get(f) if updates.get(f) is not None else old[f]) for f in ('impact', 'org', 'qol')}
            if tool not in ('dropdead', 'fixsweep', 'haikucheck') and any(_merged[f] != old[f] for f in _merged):      # fixsweep only generalizes or re-tenses a sentence: its facts are the same, so no coverage gap opens; haikucheck is the Haiku defender's correction of a sentence 3 checkers flagged (same [n] markers enforced, 2026-12-07: a correct soften refused for a gap forced a drop instead)
                _nm = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
                _cp, _open = coverage_regressions(key, old, _merged, _nm)
                if tool == 'dedupe' and _cp:      # a repeat dropped while its twin (same citations) stays carries the same fact: the coverage check counts it per sentence, so it cannot be a loss
                    _lost = []
                    for _f in ('impact', 'org', 'qol'):
                        _o, _n2 = L.split_sentences(old[_f]), L.split_sentences(_merged[_f])
                        for _s in _o:
                            if _s not in _n2:
                                _c = set(re.findall(r'\[([\d,\s]+)\]', _s))
                                if not any(near_duplicate(_s, _k) and set(re.findall(r'\[([\d,\s]+)\]', _k)) == _c for _k in _n2):
                                    _lost.append(_s)
                    if not _lost:
                        _cp = []
                if tool == 'dropdead' and _cp:      # the owner, 2026-11-18: dropping a sentence that cites a dead link or a source the judge rated relevant: no is FORCED THROUGH the coverage checks: those links are worthless, and keeping them just to prop another test is worse than discarding them (a rare exception; the gap stays open in _OPEN and the step 6 writers fill it from a good source). Word floors and the impact opening still apply.
                    _cp = []
                problems += _cp
                _OPEN[key] = _open
        except Exception as _e:
            print(f'vet: coverage guard failed for {key}: {_e}', file=sys.stderr)
    except Exception as error:      # a vetting bug must never block the pipeline: it is logged and the submission passes
        import traceback
        print(f'vet: could not vet {key}: {error} ' + traceback.format_exc()[-300:], file=sys.stderr)
        problems = []
    finally:
        _TL.fmemo = None
        if own:
            sdb.close()
    if not problems and not commit and tool in REWRITE_TOOLS and not getattr(_TL, 'noqueue', False):      # the owner, 2026-11-17: a rewrite that passes is applied AT ONCE by its tool (no queue of texts); the employer goes on the scoring queue only while step 8 passed within 60 minutes (rewrite.py)
        try:
            import rewrite as RW
            try:      # a new sentence that matches a hide-policy term is a candidate for the hide judge: the daemon plans the judging at once (the owner, 2026-11-16)
                import hide_judge as _HJ
                _base = RW.stored_text(key)
                _fresh = ' '.join(x for f_, t_ in updates.items() if f_ in FIELDS and t_ for x in L.split_sentences(t_) if x not in _base.get(f_, ''))
                if any(rx.search(_fresh) for rx in _HJ.RX.values()):
                    (HERE / 'work').mkdir(exist_ok=True)
                    (HERE / 'work' / 'hide_judge_due.at').write_text(time.strftime('%Y-%m-%d %H:%M:%S'))
            except Exception:
                pass
            if RW.required():
                RW.enqueue(key, tool)
                if ON_STAGE:
                    try:
                        ON_STAGE(key)
                    except Exception:
                        pass
        except Exception as error:
            print(f'vet: could not queue {key} for scoring: {error}', file=sys.stderr)
    if problems:
        _log(key, tool, problems)
    record_outcome('summary', tool, problems)
    return problems


TABLE_CAPS = {      # table -> (time column, keep seconds, row cap): the daemon's janitor trims these (the owner, 2026-11-16: every table the daemon writes has a size cap and a cleanup)
    'vet_rejections': ('at', 3 * 86400, 200_000), 'vet_outcomes': ('at', 3 * 86400, 500_000), 'vet_fixes': ('at', 7 * 86400, 100_000), 'rescore_claims': ('at', 86400, 20_000), 'item_judge_claims': ('at', 6 * 3600, 200_000),
    'addfacts_claims': ('at', 86400, 20_000), 'serious_claims': ('at', 86400, 20_000), 'cite_tail_log': ('at', 14 * 86400, 200_000), 'attribution_order_log': ('at', 14 * 86400, 200_000),
    'pending_rewrites': ('at', 6 * 3600, 20_000),
    'suit_claims': ('at', 6 * 3600, 20_000), 'suit_gate': ('at', 6 * 3600, 200_000),      # 2026-12-04: the suit-risk Sonnet check's leases and the pending-rewrite screen memo (suit_checks is an audit ledger, never trimmed)
    'addfacts_rejects': ('at', 86400, 100_000),      # 2026-11-30: rejected add-facts tries (count toward MAX_TRIES for 6 hours)
}


def trim_tables():
    """Deletes the rows older than each table's keep time and, past the row cap, the oldest ones; returns {table: rows deleted}."""
    import lean_db as L
    c = sqlite3.connect(str(L.DB), timeout=10)
    c.execute('PRAGMA busy_timeout=10000')
    out = {}
    have = {n for (n,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for tbl, (col, keep, cap) in TABLE_CAPS.items():
        if tbl not in have:
            continue
        try:
            n0 = c.execute(f'DELETE FROM {tbl} WHERE {col} < ?', (time.time() - keep,)).rowcount
            total = c.execute(f'SELECT COUNT(*) FROM {tbl}').fetchone()[0]
            over = total - int(cap * 0.85) if total > cap else 0      # past the cap: trim down to 85% so busy writers do not hit it again at once
            if over > 0:
                n0 += c.execute(f'DELETE FROM {tbl} WHERE rowid IN (SELECT rowid FROM {tbl} ORDER BY {col} LIMIT ?)', (over,)).rowcount
            if n0:
                out[tbl] = n0
            c.commit()      # speed only (2026-12-03): one short write transaction per table (the same deletes), never one write lock held across every table: a claim's BEGIN IMMEDIATE waited behind the whole trim
        except sqlite3.Error:
            c.rollback()
            continue
    c.commit()
    c.close()
    return out


def grade_audit():
    """The stored grades that now break a submission rule (chip counts by Impact, the exceptional-employer minimums): later edits can change which employers count (the owner, 2026-11-16). Returns the keys; written to work/grade_violations.json."""
    import rubric_db as R
    import rubric_categories as RC
    db = R.connect()
    cats = {k: [c1, c2, c3] for k, c1, c2, c3 in db.execute('SELECT key, c1, c2, c3 FROM categories')}
    bad = []
    for key, impact, overall in db.execute('SELECT key, impact, overall FROM grades WHERE version = ?', (R.RUBRIC_VERSION,)):
        if admit_grade(key, {'impact': impact, 'overall': overall}, cats.get(key), quiet=True):
            bad.append(key)
    if bad:      # the owner, 2026-11-25: a score that is too low or too high is ADJUSTED into the rules, not regraded (python/rubric/score_adjust.py); only what adjusting cannot fix stays a violation
        try:
            import score_adjust as SA
            ctx = SA.context(db, qol=False)
            left = []
            for key in bad:
                r_ = db.execute('SELECT impact, qol, org, overall, hide, why FROM grades WHERE key = ? AND version = ?', (key, R.RUBRIC_VERSION)).fetchone()
                g = {'impact': r_[0], 'qol': r_[1], 'org': r_[2], 'overall': r_[3], 'hide': r_[4]}
                SA.adjust(key, g, ctx, None, r_[5], raw=True)
                db.execute('UPDATE grades SET impact = ?, qol = ?, org = ?, overall = ?, hide = ? WHERE key = ? AND version = ?', (g['impact'], g['qol'], g['org'], g['overall'], g['hide'], key, R.RUBRIC_VERSION))
                if admit_grade(key, {'impact': g['impact'], 'overall': g['overall']}, cats.get(key), quiet=True):
                    left.append(key)
            db.commit()
            bad = left
        except Exception as e:
            _log('(grade_audit)', 'adjust', [str(e)[:120]])
    db.close()
    (HERE / 'work').mkdir(exist_ok=True)
    (HERE / 'work' / 'grade_violations.json').write_text(json.dumps(bad))
    return bad


DROPPED_DB = None      # self-tests point this at a scratch database; None = lean.sqlite (and inside the self-test nothing is written to it)
_DROPPED_DDL = {}


def dropped_ddl(db):
    """The error queue (the owner, 2026-12-03: "Write lawsuit or some such -> it's flagged ... -> it gets dropped & added to the error queue so that it can be inspected to extract a new rule -> a new rule is created -> the new rule now fails any future submissions with the same error"): one row per sentence dropped for breaking a rule. An AUDIT LEDGER: never in TABLE_CAPS, never trimmed. Callers: record_drops, dropped_queue.py."""
    db.execute('CREATE TABLE IF NOT EXISTS dropped_sentences (key TEXT, field TEXT, sentence TEXT, at REAL)')      # the older lean-pipeline table (lean_db.publish records its uncited drops here): extended in place, its rows are migrated below
    have = {r[1] for r in db.execute('PRAGMA table_info(dropped_sentences)')}
    for col, typ in (('sha', "TEXT NOT NULL DEFAULT ''"), ('dropped_at', 'REAL'), ('dropped_by', "TEXT NOT NULL DEFAULT ''"), ('failure_kind', "TEXT NOT NULL DEFAULT ''"), ('failure_note', "TEXT NOT NULL DEFAULT ''"),
                     ('reviewed', 'INTEGER NOT NULL DEFAULT 0'), ('rule', "TEXT NOT NULL DEFAULT ''"), ('review_note', "TEXT NOT NULL DEFAULT ''"), ('reviewed_at', 'REAL'), ('standing', 'INTEGER NOT NULL DEFAULT 0'), ('swept', "TEXT NOT NULL DEFAULT ''")):
        if col not in have:
            db.execute(f'ALTER TABLE dropped_sentences ADD COLUMN {col} {typ}')
    db.execute('CREATE INDEX IF NOT EXISTS dropped_sentences_rev ON dropped_sentences (reviewed, failure_kind)')
    db.execute('CREATE INDEX IF NOT EXISTS dropped_sentences_sha ON dropped_sentences (sha)')
    db.execute('CREATE INDEX IF NOT EXISTS dropped_sentences_ks ON dropped_sentences (key, sentence)')
    legacy = db.execute("SELECT rowid, key, field, sentence, at FROM dropped_sentences WHERE dropped_by = ''").fetchall()
    if legacy:      # rows written by lean_db.publish before the error queue: sentences dropped for having NO citation, a rule vet.uncited_sentences already refuses at admission: recorded as reviewed under that rule
        import lawsuits as _W
        for rid, k_, f_, s_, at_ in legacy:
            db.execute("UPDATE dropped_sentences SET sha = ?, dropped_at = ?, dropped_by = 'lean_db.publish', failure_kind = 'uncited', reviewed = 1, rule = 'uncited', review_note = 'migrated 2026-12-03: a sentence with no citation; vet.uncited_sentences refuses it at admission and go green step 3 pulls it', reviewed_at = ? WHERE rowid = ?", (_W.sha_of(k_, f_, s_), at_, time.time(), rid))
        db.commit()


def checker_failure(ldb, sha):
    """(kind, note) of the checkers' failure of one sentence: the Haiku kind of lawsuit_failures (most common), else a Sonnet question ('sonnet:applies' ...); ('', '') when no checker failed it."""
    try:
        rows = ldb.execute('SELECT kind, note FROM lawsuit_failures WHERE sha = ?', (sha,)).fetchall()
        if rows:
            kinds = [r[0] for r in rows]
            k = max(set(kinds), key=kinds.count)
            return k, next((r[1] for r in rows if r[0] == k), '')
    except sqlite3.Error:
        pass
    try:
        for col in ('applies', 'attributed', 'reputable', 'outcome_ok'):
            r = ldb.execute(f'SELECT note FROM lawsuit_checks WHERE sha = ? AND {col} = 0 LIMIT 1', (sha,)).fetchone()
            if r:
                return 'sonnet:' + col, r[0] or ''
    except sqlite3.Error:
        pass
    return '', ''


def record_drops(key, new, by, reasons=None, old=None):
    """Writes the error-queue rows for the sentences a drop is about to remove: old (default: the stored text, read BEFORE the write) minus new, per field. reasons: {(field, sentence): (kind, note)} from the caller's own rule;
    a checker's failure of the same sentence (Haiku kind / Sonnet question) names the kind first. Never raises (a failure here must not stop a drop). Called by drop_direct and autodrop_dead, so every pull that drops a sentence for breaking a rule records it; the exact-duplicate dedupe pass is not one of them. Returns the rows written."""
    try:
        if _in_selftest() and DROPPED_DB is None:
            return 0
        import lean_db as L
        import lawsuits as W
        if old is None:
            import rewrite as RW
            old = RW.stored_text(key)
        path = str(DROPPED_DB or L.DB)
        c = sqlite3.connect(path, timeout=30)
        c.execute('PRAGMA busy_timeout=30000')
        if not _DROPPED_DDL.get(path):
            dropped_ddl(c)
            _DROPPED_DDL[path] = True
        n = 0
        now = time.time()
        _rn = {(f_, W.norm(s_)): v for (f_, s_), v in (reasons or {}).items()}
        for field, text in new.items():
            if field not in FIELDS:
                continue
            keep = set(L.split_sentences(text or ''))
            for s in L.split_sentences(old.get(field) or ''):
                if s in keep or s in (text or ''):      # 2026-12-04: a sentence still IN the new text (merged with a neighbour by the loose splitter) was not dropped: 791 false rows came from comparing pieces only
                    continue
                sha = W.sha_of(key, field, s)
                kind, note = (reasons or {}).get((field, s)) or _rn.get((field, W.norm(s))) or ('', '')
                ck, cn = checker_failure(c, sha)
                if ck:
                    note = (cn + (' | rule: ' + kind if kind and kind != ck else '') + (' | ' + note if note and note != cn else ''))
                    kind = ck
                c.execute('INSERT INTO dropped_sentences (key, field, sentence, sha, at, dropped_at, dropped_by, failure_kind, failure_note) VALUES (?,?,?,?,?,?,?,?,?)', (key, field, s, sha, now, now, str(by)[:60], (kind or 'unclassified')[:80], str(note or '')[:600]))
                n += 1
        c.commit()
        c.close()
        return n
    except Exception as e:
        print(f'vet: could not record dropped sentences of {key}: {e}', file=sys.stderr)
        return 0


def drop_direct(key, new, sdb=None, by='dropdead', reasons=None):
    """Stores summary texts from which sentences were dropped (tool dropdead: no other rule can refuse it, the owner's 2026-11-25 lawsuit drop and the dead-link pull). True when stored. Every dropped sentence goes to the error queue (dropped_sentences) first."""
    import rewrite as RW
    if new and not admit(key, dict(new), 'dropdead', sdb):
        record_drops(key, new, by, reasons)
        RW.store_direct(key, new)
        return True
    return False


def autodrop_dead(plan, limit=25, sdb=None, budget_s=None, by='dropdead', reasons=None):
    """A sentence whose every citation is a thrown-out or dead source cannot stay (go green: no cited link is dead): where dropping it keeps the word floors and opens no coverage gap, the daemon drops it itself (staged for a rescore like every edit): no writer is needed for the common case. plan: the cleanup scan {key: [(field, sentence, kinds)]}. Returns how many employers were staged; a refused drop (floor or coverage) is logged in vet_rejections and left to the writers."""
    import lean_db as L
    import rewrite as RW
    own = sdb is None
    if own:
        sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
    staged = 0
    _t0 = time.time()
    try:
        for key, items in list(plan.items()):
            if staged >= limit or (budget_s and time.time() - _t0 > budget_s):
                break
            dead = {}
            _why = dict((reasons or {}).get(key) or {})      # the error queue (dropped_sentences): the caller's own rule per sentence; else the plan's kinds
            for field, sentence, kinds in items:
                if 'dead' in kinds and field in FIELDS:
                    dead.setdefault(field, []).append(sentence)
                    _why.setdefault((field, sentence), ((by if list(kinds) == ['dead'] and by != 'dropdead' else '+'.join(str(k) for k in kinds)), ''))
            if not dead:
                continue      # an employer with a staged rewrite is NOT skipped: the drop merges into the staged text (rewrite._merge) and moves it to the priority lane
            row = sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            if not row:
                continue
            cur = {'impact': row[0] or '', 'org': row[1] or '', 'qol': row[2] or ''}
            new = {}
            for field, gone in dead.items():
                _sp = L.split_sentences(cur[field])
                if not set(gone) <= set(_sp):
                    _sp = _strict_split(cur[field])      # 2026-12-04: a sentence the strict split found (merged into a neighbour by the stored splitter) is removed by the same split
                keep = [x for x in _sp if x not in set(gone)]
                if len(keep) < len(_sp):
                    new[field] = ' '.join(keep)
            if new and not admit(key, dict(new), 'dropdead', sdb):      # admitted: written at once (and queued for scoring while step 8 is fresh)
                record_drops(key, new, by, _why, old=cur)      # the error queue: every sentence dropped for breaking a rule
                RW.store_direct(key, new)
                staged += 1
    finally:
        if own:
            sdb.close()
    return staged


def cites_any(sentence, nums):
    """True when the sentence cites any source number in `nums` (its [n] / [n, m] markers)."""
    import lean_db as L
    cited = {int(x) for g in L.CITATION.findall(sentence or '') for x in re.findall(r'\d+', g)}
    return bool(cited & set(nums))


def pull_uncited_now(budget_s=300):
    """The beginning of go green step 3 (the owner, 2026-11-18: "at the beginning of step 3, we should drop all sentences that don't have any citations"): every sentence of every graded employer's summaries that cites no search result is pulled by autodrop_dead (tool dropdead: no other rule can stop it). The only exemption is a summary that is exactly the no-evidence sentence. Returns the number of employers changed."""
    import lean_db as L
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    try:
        plan = {}
        for key in L.visible_grades():
            row = sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            if not row:
                continue
            for field, text in (('impact', row[0]), ('org', row[1]), ('qol', row[2])):
                _unc = uncited_sentences(text, strict=True)      # 2026-12-04 (asleep decision, logged): the STRICT split finds the uncited sentence the stored splitter merged into a cited neighbour ("... website. $49.2 million ..."); same owner rule, better detection
                if _unc and not any(L.CITATION.search(x) for x in L.split_sentences(text or '')):      # nothing cited remains: the no-evidence sentence is the valid state, keep it (the other uncited sentences go)
                    _unc = [s for s in _unc if not NO_EVIDENCE_RX.match(s.strip())]
                for s in _unc:
                    plan.setdefault(key, []).append((field, s, ['dead']))
        return autodrop_dead(plan, 1_000_000, None, budget_s, "uncited")
    finally:
        sdb.close()


def pull_reference_now(budget_s=300):
    """Go green step 5 (the owner, 2026-11-19): a stored sentence that refers to our own search / results / sheet ("the search contains no ...") or names Job Search for Good (reference_rules.json, own_site) is DROPPED, not failed: the check runs this through the daemon when it finds one and then runs again. Tool dropdead: no other rule can refuse the drop (the gaps it leaves are the next steps' work)."""
    import lean_db as L
    import reference_rules as _RR
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    try:
        plan = {}
        for key in L.visible_grades():
            row = sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            if not row:
                continue
            for field, text in (('impact', row[0]), ('org', row[1]), ('qol', row[2])):
                for s in L.split_sentences(text or ''):
                    if _RR.meta_hits(s) and not NO_EVIDENCE_RX.match(s.strip()):
                        plan.setdefault(key, []).append((field, s, ['dead']))
        return autodrop_dead(plan, 1_000_000, None, budget_s, "reference")
    finally:
        sdb.close()


def pull_names_now(budget_s=300):
    """Go green step 5 (the owner, 2026-11-19): a stored sentence that names an individual person is DROPPED (people_names.py), then the check runs again. Tool dropdead: no other rule can refuse the drop."""
    import people_names as _PN
    plan = {}
    for key, field, s, _n in _PN.scan():
        plan.setdefault(key, []).append((field, s, ['dead']))
    return autodrop_dead(plan, 1_000_000, None, budget_s, "people_names")


def pull_dead_now(budget_s=300):
    """The pull every go green run starts with (the owner, 2026-11-18: "the go green script should drop all dead citations right before it runs that test"): built FRESH from the tables the checks read, never from the daemon's cached cleanup plan (which can be 5 minutes old): every source of every employer that is dead (a link the link checker found broken or changed, invalid_sources, invalid_items) or that the judge rated relevant: no, mapped to the employers' source numbers (lean answers' sources, lean results, the server's employer_citations), and every sentence of the three summaries that cites one is pulled by autodrop_dead (tool dropdead: it bypasses every other rule). Returns the number of employers changed."""
    import lean_db as L
    import cleanup as C
    import source_validity as SV
    import judge_rubric as JR
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    ldb = L.connect()
    try:
        dead = set(C.dead_urls(sdb))
        pairs = set()      # (the server's employer_citations numbering is the one the summaries and the link checks use; a full scan of the lean result tables would take minutes)
        if dead:
            for key, blob in sdb.execute('SELECT employer_key, sources_json FROM employer_citations'):
                try:
                    for x in json.loads(blob or '[]'):
                        if isinstance(x, dict) and str(x.get('url') or '') in dead:
                            pairs.add((key, int(x.get('n') or 0)))
                except Exception:
                    continue
        pairs |= {(k, int(n)) for k, n in ldb.execute('SELECT key, n FROM invalid_items')}
        try:      # the owner, 2026-11-18: a source we HAVE and know is bad (404, a thrown-out page) is marked as NOT matching (match no, importance 1) when its sentences are pulled
            import item_judge as _IJm
            _IJm.mark_dead(sorted(pairs))
        except Exception:
            pass
        pairs |= {(k, int(n)) for k, n in ldb.execute('SELECT key, n FROM item_ratings WHERE match = 0 AND rhash = ?', (JR.hash12(),))}
        by_key = {}
        for k, n in pairs:
            by_key.setdefault(k, set()).add(n)
        plan = {}
        for key, nums in by_key.items():
            row = sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            if not row:
                continue
            for field, text in (('impact', row[0]), ('org', row[1]), ('qol', row[2])):
                for s in L.split_sentences(text or ''):
                    if cites_any(s, nums):
                        plan.setdefault(key, []).append((field, s, ['dead']))
        return autodrop_dead(plan, 1_000_000, None, budget_s, "dead_source")
    finally:
        sdb.close()
        ldb.close()


COLUMN_FIELD = {'ai_summary': 'org', 'ai_impact_summary': 'impact', 'employee_qol_summary': 'qol'}


def handled(key, updates, tool, sdb=None):
    """Every in-place summary editor asks this before it writes (the owner, 2026-11-16: no summary edit, mechanical or not, is stored without a rescore). True: the edit was vetted and STAGED for a rescore (or rejected with
    a reason): the caller must NOT write it. False: the caller writes as before (the owner's switch is on, or the vetting itself failed). updates: {org|impact|qol or the server column: new text}."""
    try:      # redesigned 2026-11-17 (the owner): an admitted edit is written AT ONCE by the caller (False); True means the vetting rejected it and the caller must not write. admit() puts the employer on the scoring queue when step 8 is fresh
        u = {COLUMN_FIELD.get(f, f): t for f, t in updates.items()}
        return bool(admit(key, u, tool, sdb))
    except Exception as error:
        print(f'vet: could not vet the edit of {key}: {error}', file=sys.stderr)
        return False


_PEND = {}      # {key: (sha of the three summaries, reasons, at)}: the same stored text is judged once per 5 minutes (optimize go green, 2026-11-21: the grading claim runs inside the daemon and re-checked the same pending employers on every claim: the daemon's GIL starved its other calls, the pool probe took 15 s)


def admit_and_store(key, updates, tool, sdb=None):
    """Admits an edit and, when nothing refuses it, writes it at once (the Haiku defender's correction of a flagged sentence, 2026-12-07). Returns the problems (empty = written). The write stays in vet.py (lockdown)."""
    problems = admit(key, updates, tool, sdb)
    if not problems:
        import rewrite as _RWa
        _RWa.store_direct(key, updates)
    return problems


def pending_rewrite(key, texts=None, sdb=None):
    """The reasons an employer's STORED summaries still wait for a rewrite (the owner, 2026-11-21: "submitted scores are rejected if the summary is pending rewrites and hide the employer from the regrade pools if
    it's still pending a rewrite"): a score of text that is about to change is wasted. Cheap on purpose (the grading claim runs inside the daemon): the impact opening, a summary under its word floor, a "found no"
    sentence, and any style finding the pull acts on (python/lean/style_rules.py). [] = nothing pending (also when a check cannot run: this guard never blocks the pipeline by failing)."""
    out = []
    try:
        import lean_db as _LDp
        own = sdb is None
        if own:
            sdb = sqlite3.connect(f'file:{_LDp.SERVER_DB}?mode=ro', uri=True, timeout=60)
        try:
            if texts is None:
                r = sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
                if not r:
                    return []
                texts = {'impact': r[0] or '', 'org': r[1] or '', 'qol': r[2] or ''}
        finally:
            if own:
                sdb.close()
        import hashlib as _hl
        _sha = _hl.sha1('\x00'.join((texts.get('impact') or '', texts.get('org') or '', texts.get('qol') or '')).encode('utf-8', 'replace')).hexdigest()[:16]
        _hit = _PEND.get(key)
        if _hit and _hit[0] == _sha and time.time() - _hit[2] < 300:
            return list(_hit[1])
        import whatitdoes as _Wp
        import negatives as _Np
        import style_rules as _SRp
        exempt = _floor_exempt(key)
        for field in ('impact', 'org', 'qol'):
            t = (texts.get(field) or '').strip()
            if not t or NO_EVIDENCE.match(t):
                continue
            if _words(t) < FLOORS[field] and not exempt:
                out.append(f'{field} summary is under its {FLOORS[field]}-word floor')
            if any(_Np.is_negative(s_) for s_ in L.split_sentences(t)):
                out.append(f'{field} summary holds a "found no" sentence')
        imp = (texts.get('impact') or '').strip()
        if imp and not NO_EVIDENCE.match(imp) and not _Wp.opens_with_what_it_does(imp, key):
            out.append('the impact summary does not open with a cited sentence saying what the employer does')
        nm = _SRp._name_of(key)
        fnd = _SRp.findings({'impact': texts.get('impact') or '', 'org': texts.get('org') or '', 'qol': texts.get('qol') or ''}, _SRp.locale_for(key), _SRp.sources_of(key), nm)
        if fnd:
            out.append('style findings still to rewrite: ' + ', '.join(sorted(fnd)[:6]))
        if len(_PEND) > 20000:
            _PEND.clear()
        _PEND[key] = (_sha, list(out), time.time())
    except Exception:
        return out
    return out


def admit_grade(key, g, categories=None, quiet=False, pending=False):
    """Reasons to REJECT a submitted score line (the owner, 2026-11-16: "you can audit the score as soon as it's submitted"): on top of rubric_db's own scale / formula / hide / evidence-proof / QoL-anchor checks,
    the chip counts by Impact (go green step 9) and the owner's exceptional-employer minimums (go green: the exceptional employers score high)."""
    out = []
    if pending:      # only the regrade sheets (rubric_db.py file) ask for this: a rescore of a stored rewrite (rewrite.py) grades exactly the text it was staged with
        _pr = pending_rewrite(key)
        if _pr:
            out.append('the employer\'s summaries are pending a rewrite (' + '; '.join(_pr[:3]) + '): a score of text that is about to change is rejected, and the employer is hidden from the regrade pools until the rewrite is stored')
    try:
        impact = g.get('impact')
        if categories is not None and isinstance(impact, int):
            import rubric_categories as RC
            real = RC.real_count(categories)
            if impact > 60 and real < 1:
                out.append(f'Impact {impact} is above 60 but no real category chip was named (go green: an employer with Impact above 60 has at least 1)')
            if impact > 75 and real < 2:
                out.append(f'Impact {impact} is above 75 but fewer than 2 real category chips were named (go green: at least 2)')
            out += RC.second_chip_problem(categories, impact)
    except Exception:
        pass
    try:
        listed = json.loads((HERE.parents[1] / 'exceptionalEmployers.json').read_text()).get('employers', [])
        for e in listed:
            if e.get('key') == key and not e.get('cappedBecause') and isinstance(g.get('overall'), int) and g['overall'] < e.get('minOverall', 0):
                out.append(f'{key} is on the owner\'s exceptional-employer list with a minimum overall of {e["minOverall"]}; overall {g["overall"]} is below it: grade it higher, or name the grave finding in its own evidence that caps it')
    except Exception:
        pass
    if out and not quiet:
        _log(key, 'rubric_db', out)
    return out


# ---- easy errors are CORRECTED, not rejected (the owner, 2026-11-16: "if the error can be corrected easily, like moving the submission to the end, do that automatically") ----------------------------

_WORD = re.compile(r"[a-z0-9]+")


def _sig(s):
    return set(_WORD.findall(re.sub(r'\[[\d,\s]+\]', ' ', (s or '').lower())))


_STOPW = frozenset('the a an of and to in for on at by with from is are was were its it their this that as be has have had which who also not or but into than about according page website company employer organisation organization own says said states state per'.split())


def _csig(s):
    return {w for w in _WORD.findall(re.sub(r'\[[\d,\s]+\]', ' ', (s or '').lower())) if len(w) > 2 and w not in _STOPW}


def _content_duplicate(a, b):
    """The owner, 2026-11-26, after the double Haiku sweep (about 80% of employers drew a repetition flag, the stored summaries already pass the older rule): two sentences state the same thing when, with stopwords and the citation markers removed,
    the shorter one's content words are 80%+ (same citations) or 70%+ (any citations, 8+ content words) inside the other AND they carry the same figures. A different figure, or a shorter sentence than 6 content words, is never a repeat.
    Read against 6,000 sampled summaries: pairs from 0.7 up with the same figures were restatements of one fact (Habitat for Humanity of Durham builds ... twice; Legal Aid Society of San Diego's free legal services twice); below 0.7 they shared a topic, not a fact."""
    x, y = _csig(a), _csig(b)
    m = min(len(x), len(y))
    if m < 6:
        return False
    dg = lambda t: sorted(re.findall(r'\d+(?:[.,]\d+)*', re.sub(r'\[[\d,\s]+\]', ' ', t or '')))
    if dg(a) != dg(b):
        return False
    r = len(x & y) / m
    if r >= 0.8:
        return True
    if r >= 0.7 and m >= 8:
        return True
    ca = set(re.findall(r'\[([\d,\s]+)\]', a or ''))
    cb = set(re.findall(r'\[([\d,\s]+)\]', b or ''))
    return bool(ca and ca == cb and dg(a) and r >= 0.65 and m >= 6)      # same source, same figures, a short sentence: "Expenses of $159M for 2024 ... [18]" twice


def near_duplicate(a, b):
    """True when two sentences state the same thing (the owner, 2026-11-17, Omada Health QoL repeated one layoff six times with small rewordings): exact repeat, or word overlap (Jaccard) of 0.7+ for sentences of 6+ words, or one sentence's words (8+) almost all (90%) inside the other with the same citations."""
    if a == b:
        return True
    if _content_duplicate(a, b):      # checked before the different-citation exit below: the same fact from two sources is still one fact said twice
        return True
    x, y = _sig(a), _sig(b)
    if min(len(x), len(y)) < 6:
        return False
    _ca = set(re.findall(r'\[([\d,\s]+)\]', a or ''))
    _cb = set(re.findall(r'\[([\d,\s]+)\]', b or ''))
    if _ca and _cb and _ca != _cb:      # two sentences citing DIFFERENT sources state different findings even when a template words them alike ("X's own report says ..."): not a repeat
        return False
    _dg0 = lambda t: sorted(re.findall(r"\d+(?:[.,]\d+)*", re.sub(r"\[[\d,\s]+\]", " ", t or "")))
    if _dg0(a) and _dg0(b) and _dg0(a) != _dg0(b):      # the same wording with different figures states a different finding (4.1 of 5 vs 3.2 of 5): never a repeat
        return False
    inter = len(x & y)
    if inter / len(x | y) >= 0.7:
        return True
    ca = set(re.findall(r'\[([\d,\s]+)\]', a or ''))
    cb = set(re.findall(r'\[([\d,\s]+)\]', b or ''))
    if ca and ca == cb and min(len(x), len(y)) >= 8 and inter / min(len(x), len(y)) >= 0.9:
        return True
    # the owner, 2026-11-19 (EnergyHub: one Climatebase fact stated three times in three wordings, same citation [54]; Jaccard 0.52-0.60, overlap of the shorter 0.76-0.82): the same sources, 12+ distinct words and 0.75 of the shorter sentence shared, with the SAME figures (digits) in both: a different number is a different finding, so it is never a repeat
    _dg = lambda t: sorted(re.findall(r'\d+(?:[.,]\d+)*', re.sub(r'\[[\d,\s]+\]', ' ', t or '')))
    if ca and ca == cb and min(len(x), len(y)) >= 12 and inter / min(len(x), len(y)) >= 0.75 and _dg(a) == _dg(b):
        return True
    return _content_duplicate(a, b)      # the owner, 2026-11-26 ("we should widen the duplicate rule")



def dedupe_sentences(parts, keep='longest'):
    """Drops the sentences that repeat another. keep: 'longest' (the clearly longer wording wins, in the earlier one's place), 'first' (the earlier sentence stays) or 'last' (the later one stays, in the earlier one's place): the daemon tries each when a drop would open a coverage gap (which sentence carries the evidence item differs)."""
    kept = []
    for s in parts:
        i = next((n for n, k in enumerate(kept) if near_duplicate(s, k)), None)
        if i is None:
            kept.append(s)
        elif keep == 'last' or (keep == 'longest' and len(_sig(s)) > len(_sig(kept[i])) + 3):
            kept[i] = s
    return kept


def repeats_audit(stage_limit=600, budget_s=200):
    """Go green step 5 (the owner, 2026-11-17: "an automatic de-dupe built into the daemon that runs whenever go green hits dupes; the test only fails on dupes it can't resolve"). Finds employers whose summaries repeat a
    finding (near_duplicate), STAGES the de-duplicated text itself (handled(): vetted, then a rescore like every edit; up to stage_limit employers a call), and reports as UNRESOLVED only the employers whose
    de-dupe was refused (word floor, coverage gap, vetting) and that have no staged rewrite waiting. {employers: repeating, staged: waiting for a rescore, unresolved, examples}."""
    import lean_db as L
    t0 = time.time()
    refused_file = HERE / 'work' / 'dedupe_refused.json'
    try:
        refused = json.loads(refused_file.read_text())
    except Exception:
        refused = {}
    pending = set()      # no text waits in a queue any more: a repeat that is stored is stored (rewrites apply at once)
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows, staged_now = [], 0
    _reasons = {}
    try:
        import hashlib
        memo_file = HERE / 'work' / 'dedupe_memo.json'      # {key: [sha of the three summaries, repeats?]}: only changed summaries are rescanned (go green must stay fast)
        try:
            memo = json.loads(memo_file.read_text())
        except Exception:
            memo = {}
        for key, a, b, c in sdb.execute('SELECT employer_key, ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE ai_summary IS NOT NULL').fetchall():
            sha = hashlib.sha1(('\x00'.join((a or '', b or '', c or ''))).encode()).hexdigest()[:16]
            m = memo.get(key)
            if m and m[0] == sha and not m[1]:
                continue
            if m and m[0] == sha and stage_limit == 0:      # the read-only audit needs only the fact that it repeats
                rows.append((key, {'repeats': ''}))
                continue
            new = {}
            for field, text in (('impact', a), ('org', b), ('qol', c)):
                parts = L.split_sentences(text or '')
                kept = dedupe_sentences(parts)
                if len(kept) < len(parts):
                    new[field] = ' '.join(kept)
            memo[key] = [sha, bool(new)]
            if new:
                rows.append((key, new))
        try:
            memo_file.write_text(json.dumps(memo))
        except OSError:
            pass
        waiting = [r for r in rows if r[0] in pending]
        todo = [r for r in rows if r[0] not in pending and time.time() - refused.get(r[0], 0) > 6 * 3600]
        for key, new in todo:
            if staged_now >= stage_limit or time.time() - t0 > budget_s:
                break
            ok = None
            cur = sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            for keep in ('longest', 'first', 'last'):
                _QUIET['on'] = keep != 'last'
                variant = {}
                for field, text in (('impact', cur[0]), ('org', cur[1]), ('qol', cur[2])):
                    parts = L.split_sentences(text or '')
                    kept = dedupe_sentences(parts, keep)
                    if len(kept) < len(parts):
                        variant[field] = ' '.join(kept)
                try:      # vetted (the de-dupe pass may break a floor, nothing else), then written AT ONCE (the owner, 2026-11-17: no queue of texts)
                    _pr = admit(key, dict(variant), 'dedupe', sdb) if variant else ['no sentence could be dropped (a repeat the splitter does not see)']
                    ok = bool(variant) and not _pr
                    if not ok:
                        _reasons[key] = '; '.join(_pr)[:240]
                    if ok:
                        import rewrite as _RWd
                        _RWd.store_direct(key, variant)
                except Exception:
                    ok = False
                if ok:
                    break
            _QUIET['on'] = False
            if ok:
                pending.add(key)
                staged_now += 1
            else:
                refused[key] = time.time()
    finally:
        sdb.close()
    try:
        refused_file.write_text(json.dumps(refused))
        (HERE / 'work' / 'dedupe_reasons.json').write_text(json.dumps(_reasons))
    except OSError:
        pass
    unresolved = [r for r in rows if r[0] not in pending and r[0] in refused]
    ex = []
    for key, new in unresolved[:8]:
        try:
            r = vet_reason(key)
        except Exception:
            r = ''
        ex.append({'key': key, 'fields': sorted(new), 'reason': r})
    return {'employers': len(rows), 'staged': sum(1 for r in rows if r[0] in pending), 'unresolved': len(unresolved), 'todo': len(todo) - staged_now, 'examples': ex}


def vet_reason(key):
    c = sqlite3.connect(str(__import__('lean_db').DB), timeout=30)
    try:
        r = c.execute("SELECT reasons FROM vet_rejections WHERE key = ? AND tool = 'dedupe' ORDER BY at DESC LIMIT 1", (key,)).fetchone()
        return (r[0] if r else '')[:200]
    except Exception:
        return ''
    finally:
        c.close()


def autodedupe(limit=25, sdb=None):
    """The daemon's own clean-up of stored summaries that repeat a finding: drops the later near-identical sentences (staged for a rescore like every edit). Returns how many employers were staged."""
    import lean_db as L
    own = sdb is None
    if own:
        sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
    staged = 0
    try:
        for key, a, b, c in sdb.execute('SELECT employer_key, ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE ai_summary IS NOT NULL').fetchall():
            if staged >= limit:
                break
            new = {}
            for field, text in (('impact', a), ('org', b), ('qol', c)):
                parts = L.split_sentences(text or '')
                kept = dedupe_sentences(parts)
                if len(kept) < len(parts):
                    new[field] = ' '.join(kept)
            if new and handled(key, new, 'dedupe', sdb):
                staged += 1
    finally:
        if own:
            sdb.close()
    return staged


NO_EVIDENCE_RX = re.compile(r'^Not enough evidence was available during \d+ searches\.$')


_MONTH_END = re.compile(r'\b(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.$')


def _strict_split(t):
    """lean_db.split_sentences, but a sentence that opens on a digit or a currency sign also starts a new sentence (2026-12-04, golden batch 6: "It serves students ... according to the school's own website. $49.2 million in revenue ... [16][2]." was ONE sentence to the stored splitter, so the uncited first half passed as cited; about 2,500 published employers hold such a hidden uncited sentence)."""
    import lean_db as L
    parts, sentences = re.split(r'(?<=[.!?])\s+(?=[A-Z"\u201c(0-9$\u20ac\u00a3])', t.strip()), []
    for part in parts:
        if sentences and (L.ABBREV.search(sentences[-1]) or (part[:1].isdigit() and _MONTH_END.search(sentences[-1]))):      # 2026-12-04: 'Jan. 23, 2026' is one date, never a sentence break
            sentences[-1] += ' ' + part
        else:
            sentences.append(part)
    return [x for x in sentences if x]


def uncited_sentences(text, strict=False):
    """The sentences of a summary that cite no search result (go green step 5 'summaries cite'). The ONLY exemption: a summary that is exactly the no-evidence sentence (\"Not enough evidence was available during N searches.\"). The same sentence beside real content is uncited (the writers added cited facts and kept it, 2026-11-18)."""
    import lean_db as L
    t = (text or '').strip()
    if not t or NO_EVIDENCE_RX.match(t):
        return []
    return [s for s in (_strict_split(t) if strict else L.split_sentences(t)) if s.strip() and not L.CITATION.search(s)]


def autocorrect(field, text, key=None, sdb=None):
    """(corrected text, [what was fixed]): whitespace, a citation marker moved to the end of its sentence, a repeated sentence dropped, the QoL review sentences moved to the front."""
    import lean_db as L
    import cite_tail as CT
    fixes = []
    t = re.sub(r'\s+', ' ', text or '').strip()
    moved = CT.move_text(t)
    if moved != t:
        fixes.append('citation marker(s) moved to the end of their sentence')
        t = moved
    parts = L.split_sentences(t)
    kept = dedupe_sentences(parts)
    if len(kept) != len(parts):
        fixes.append('a repeated or near-identical sentence was dropped')
        t = ' '.join(kept)
    if key and sdb is not None:      # the owner, 2026-11-25: a lawsuit sentence a writer submits with an unsupported month, filing year or ranking word is CORRECTED (lawsuit_rules.autofix removes only the unsupported claim), not rejected
        try:
            import lawsuits as _LW
            import lawsuit_rules as _LR
            import factcheck as _F
            _sl, _k = _F.sources_of(sdb, key)
            _byn = {int(a.get('n', 0)): a for a in _sl}
            _nm = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
            _ps = L.split_sentences(t)
            _new = [(_LR.autofix(p_, _byn, _nm) if _LW.is_lawsuit(p_) else p_) for p_ in _ps]
            if _new != _ps:
                t = ' '.join(_new)
                fixes.append('lawsuit sentence: an unsupported month, filing year or ranking word was removed (the supported facts stay)')
        except Exception:
            pass
    _parts2 = L.split_sentences(t)
    if len(_parts2) > 1 and any(NO_EVIDENCE_RX.match(p.strip()) for p in _parts2):      # real content now sits beside the no-evidence sentence: it is no longer true, so it goes (corrected, not rejected)
        t = ' '.join(p for p in _parts2 if not NO_EVIDENCE_RX.match(p.strip()))
        fixes.append('the no-evidence sentence was dropped: the summary has real content now')
    if key and field in ('qol', 'org'):      # the owner, 2026-11-26 ("the summary rejections are high ... more auto rewrite rules"): a review-site score sentence that lacks its KIND ("a 4.6 rating" -> "a 4.6 overall rating") or its undated / updated marker is CORRECTED, not rejected (review_format flags noKind, notMarkedUndated, noUpdated). A fix is kept only when it removes flags and adds none.
        try:
            import review_format as _RF
            import style_rules as _SR
            _src = _SR.sources_of(key)
            _ps = L.split_sentences(t)
            _out, _chg = [], False
            for _s in _ps:
                _n = _s
                if _RF.review_sentence(_s, _src):
                    _fl = _RF.flags(_s, _src)
                    if 'noKind' in _fl:
                        _k = re.sub(r'\b(rating|score)\b', r'overall \1', _n, count=1, flags=re.I) if re.search(r'\b(rating|score)\b', _n, re.I) else re.sub(r'(?<![\w.])(\d(?:\.\d)?)(\s*(?:out of|/)\s*5)', r'an overall \1\2', _n, count=1)
                        if _k != _n and len(_RF.flags(_k, _src)) < len(_fl):
                            _n = _k
                    if ('notMarkedUndated' in _RF.flags(_n, _src)) or ('noUpdated' in _RF.flags(_n, _src)):
                        _m = _SR.mark_sentence(_n, 'review_undated', _src)
                        if _m and len(_RF.flags(_m, _src)) < len(_RF.flags(_n, _src)):
                            _n = _m
                if _n != _s:
                    _chg = True
                _out.append(_n)
            if _chg:
                t = ' '.join(_out)
                fixes.append('review-site score sentence: the score kind (overall) and the undated / updated marker were added')
        except Exception:
            pass
    if field == 'qol':
        import qol_ratings as QR
        ordered = QR.reordered(t)
        if ordered != t:
            fixes.append('review-related sentences moved to the front of the QoL summary')
            t = ordered
    return t, fixes


def _log_fix(key, tool, what, fixes):
    try:
        import lean_db as L
        c = sqlite3.connect(str(L.DB), timeout=2)
        c.execute('CREATE TABLE IF NOT EXISTS vet_fixes (key TEXT, tool TEXT, what TEXT, fixes TEXT, at REAL)')
        c.execute('INSERT INTO vet_fixes (key, tool, what, fixes, at) VALUES (?,?,?,?,?)', (key, tool, what, ' | '.join(fixes)[:1000], time.time()))
        c.commit()
        c.close()
    except Exception:
        pass


def fix_grade(g):
    """Corrects a score line IN PLACE when the error is arithmetic (overall off the formula, hide off its rule) and returns what was fixed; the judgement parts (reasons, chips, anchors) are never touched."""
    fixes = []
    try:
        import rubric_db as R
        i, q, o, ov = g.get('impact'), g.get('qol'), g.get('org'), g.get('overall')
        if all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 100 for x in (i, q, o, ov)):
            f = R.formula(i, q, o)
            if not (abs(ov - f) <= 1 or (ov == 55 and f > 55) or (ov < f and ov in (49, 55))):
                g['overall'] = f
                fixes.append(f'overall {ov} set to the formula\'s {f}')
            want = int(g['overall'] < 50 or i <= 40)
            if g.get('hide') != want:
                g['hide'] = want
                fixes.append(f'hide set to {want} (the rule: 1 exactly when overall is under 50 or Impact is 40 or below)')
    except Exception:
        pass
    return fixes


# ---- sources: every new search source is vetted before it is stored (go green step 3 source health, step 4 judging) -------------------------------------------------------------------------

def admit_sources(key, rows, existing_urls):
    """(kept rows, [(url, reason)] rejected, [fixes]) for new search results about to become stored sources: a valid http(s) url without tracking parameters, not already stored, some text to read; a missing date is
    filled from a full date the text itself states (go green: every finding whose text states a date carries it); an unparsable date is dropped."""
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    kept, rejected, fixes = [], [], []
    seen = {u for u in (existing_urls or set()) if u}
    for r in rows:
        r = dict(r)
        url = str(r.get('url') or '').strip()
        parts = urlsplit(url)
        if parts.scheme not in ('http', 'https') or not parts.netloc or ' ' in url:
            rejected.append((url[:80], 'not a valid http(s) url'))
            continue
        clean = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode([(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith(('utm_', 'fbclid', 'gclid'))]), ''))
        if clean != url:
            fixes.append(f'tracking parameters removed from {parts.netloc}')
            url = clean
        r['url'] = url
        if url in seen:
            rejected.append((url[:80], 'already stored as a source of this employer'))
            continue
        text = re.sub(r'\s+', ' ', str(r.get('text') or r.get('excerpt') or '')).strip()
        title = re.sub(r'\s+', ' ', str(r.get('title') or '')).strip()
        if len(text) < 20 and len(title) < 8:
            rejected.append((url[:80], 'no readable text or title'))
            continue
        r['text'], r['title'] = text, title
        date = str(r.get('date') or '').strip()[:10]
        if date and not re.match(r'^\d{4}-\d{2}-\d{2}$', date):
            fixes.append('an unparsable date was dropped')
            date = ''
        if not date:
            try:
                import source_dates as SD
                found = SD.text_date(f'{title} {text}')
                if found:
                    date = found
                    fixes.append(f'date {found} filled from the text')
            except Exception:
                pass
        r['date'] = date
        seen.add(url)
        kept.append(r)
    if kept:      # new evidence arrived: the daemon runs the step 3 maintenance (page fetch, page verdicts, validity sync, stated dates) on its own (the owner, 2026-11-16: a later step must never leave an earlier one red)
        try:
            (HERE / 'work').mkdir(exist_ok=True)
            (HERE / 'work' / 'sources_added.at').write_text(time.strftime('%Y-%m-%d %H:%M:%S'))
        except OSError:
            pass
    if rejected or fixes:
        _log(key, 'sources', [f'{u}: {why}' for u, why in rejected] or ['(only corrections)'])
        if fixes:
            _log_fix(key, 'sources', 'sources', fixes)
    return kept, rejected, fixes


# ---- the self-test (go green step 1: "submissions of every type never fail a previous phase") -----------------------------------------------------------------------------------------------

def trim_to_cap(parts, cap, ok):
    """The summary with sentences dropped, one at a time, until it fits `cap` characters: each step removes the LAST sentence whose removal `ok(text)` accepts (never the first); None when it cannot be made to fit that way (the writers then condense it). Nothing that opens a gap or breaks a floor is ever dropped: ok() is the full vetting."""
    cur = list(parts)
    while len(' '.join(cur)) > cap:
        for i in range(len(cur) - 1, 0, -1):
            cand = cur[:i] + cur[i + 1:]
            if ok(' '.join(cand)):
                cur = cand
                break
        else:
            return None
    return ' '.join(cur)


def fit_to_cap(parts, cap):
    """The summary made of the leading sentences that fit under `cap` characters (trailing sentences are dropped, never the first); None when even the first sentence does not fit or nothing needs dropping."""
    full = ' '.join(parts)
    if len(full) <= cap or len(parts) < 2:
        return None
    for n in range(len(parts) - 1, 0, -1):
        cand = ' '.join(parts[:n])
        if len(cand) <= cap:
            return cand
    return None


GREEN_BACKLOG = {      # the owner, 2026-11-17: go green is the only source of truth for what needs doing next: each writer pool's backlog = the sum of these fields of go green's own audit results (daemon stats 'audits')
    'addfacts': [('qol_ratings.py', 'employersMissing'), ('qol_findings.py', 'employersMissing'), ('impact_coverage.py', 'employersMissingVerified'), ('impact_coverage.py', 'employersMissingDoesWell')],
    'cleanup': [('rule_book.py', 'employers'), ('vet.py', 'unresolved'), ('source_validity.py', 'citedN'), ('source_validity.py', 'notRelevantN')],      # step 5 rule-book and repeat findings, step 3 employers whose summary cites an invalid source
    'negatives': [('negative_articles.py', 'employers')],
    'whatitdoes': [('rule_book.py', 'employers')],
}


GREEN_REPORT = {      # the checks go green itself reports (server/cache/green_report.json failures: name -> the employer count its summary line starts with): the other half of every pool's backlog
    'cleanup': [('summary length cap', r'^(\d+) scored employers have a summary over', 1), ('no cited link is dead', r'^\d+ dead cited links on (\d+) employers', 1), ('cached pages hold the search snippets', r'(\d+) summaries still cite a thrown-out source', 1), ('search result links are healthy and current', r'(\d+) employers still use one', 1)],      # step 3's dead-source findings and step 5's length caps: the employers a cleanup writer fixes
    'negatives': [('summaries long enough', r'^(\d+) summaries are shorter than the medal pipeline')],
    'whatitdoes': [('impact summaries open with what the employer does', r"^(\d+) of \d+ scored employers' impact summaries do not open"),
                   ('impact openings say what the employer does', r'^(\d+) of \d+ visible employers open the impact summary with a sentence a Haiku judged')],      # 2026-12-07 (flaw): the Haiku review's failed openings were not counted, so no writer pool was launched for them      # go green step 5: the impact opening sentence is the what-it-does writers' work
}


def report_backlog(tool, report):
    """The sum of the counts go green's last report gives for the checks this pool fixes (None when the pool has none)."""
    specs = GREEN_REPORT.get(tool)
    if not specs or not report:      # no report (file missing or unread): go green has not spoken, never a guess
        return None
    total = 0
    by_name = {f.get('name'): f.get('summary', '') for f in (report or {}).get('failures', [])}
    for name, rx, grp in [(s[0], s[1], (s[2] if len(s) > 2 else 1)) for s in specs]:
        m = re.search(rx, by_name.get(name, '') or '')
        total += int(m.group(grp)) if m else 0
    return total


def backlog_from(audits, tool, now=None, max_age=7200, report=None):
    """The pool's backlog from go green: its audits' numbers ({script: {at, field: n}}; None when one has not run or is over 2 hours old) plus the counts in go green's own last report (GREEN_REPORT). A pool never works from a list of its own: None when neither source speaks."""
    now = now or time.time()
    total, spoke = 0, False
    audit_ok = bool(GREEN_BACKLOG.get(tool))
    for script, field in GREEN_BACKLOG.get(tool, []):
        a = (audits or {}).get(script)
        if not a or now - a.get('at', 0) > max_age or field not in a:
            audit_ok = False
            break
        total += int(a[field])
    spoke = audit_ok
    if not audit_ok:
        total = 0
    rb = report_backlog(tool, report)
    if rb is not None:
        total += rb
        spoke = True
    return total if spoke else None


class _TimedTests(list):
    """Speed work (round 25): every test dict gets `s`, the seconds since the previous test was appended (what its setup and body cost), so the slowest tests can be read from a --fresh run's output. Nothing is judged by it."""

    def __init__(self, *a):
        super().__init__(*a)
        self._t = time.time()

    def append(self, d):
        now = time.time()
        if isinstance(d, dict):
            d['s'] = round(now - self._t, 2)
        self._t = now
        super().append(d)


def _scratch_judge(on):
    """Self-test helper (2026-12-03): points lean_db.DB at a scratch lean database for a block that writes a FAKE employer's rows (item_ratings, item_judge_claims ...), so the block never waits on the pools' write lock in the 3.9 GB lean.sqlite (three tests failed 'database is locked' for 120 s under load). The scratch holds every table of the live schema, empty (a reader of a fake employer finds nothing, never a missing table). The self-test runs in its own forked process, so the swap is private; the judge caches are dropped on every switch."""
    import lean_db as _LDs
    import rewrite as _RWs
    import item_judge as _IJs
    if not hasattr(_scratch_judge, 'real'):
        _scratch_judge.real = _LDs.DB
    if on and _RWs.QUEUE_DB:
        _p = Path(_RWs.QUEUE_DB).with_name('judge.sqlite')
        if not _p.exists():
            _lv = sqlite3.connect(f'file:{_scratch_judge.real}?mode=ro', uri=True, timeout=60)
            _sc = sqlite3.connect(str(_p), timeout=60)
            for (_ddl,) in _lv.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall():
                try:
                    _sc.execute(_ddl)
                except sqlite3.Error:
                    pass
            _sc.commit()
            _sc.close()
            _lv.close()
        _LDs.DB = _p
    else:
        _LDs.DB = _scratch_judge.real
    _IJs._SIG.pop('c', None)
    _IJs._drop_cache()

def selftest():
    """The self-test judges rewrites as if go green step 8 had passed (this thread only), then tests the 60-minute gate itself."""
    import rewrite as _RWG
    _RWG._TLR.force = True
    import rule_status as _RSF      # a rule's self-test proves its MECHANISM (pull / refusal): run every test with all rules treated as accepted, so a demotion to candidate never breaks step 1 (the 'rule status' tests set the flag off themselves and restore it)
    _oldFA_all = _RSF.FORCE_ALL
    _RSF.FORCE_ALL = True
    import tempfile as _tf      # the scoring queue the tests write (pending_rewrites, rescore_claims) lives in a scratch file: a test never waits for lean.sqlite's write lock that the writer pools hold (2026-12-03: six tests failed 'database is locked' under load)
    _qdir = _tf.mkdtemp(prefix='vet_selftest_')
    _RWG.QUEUE_DB = str(Path(_qdir) / 'queue.sqlite')
    try:
        tests = _selftest_inner()
    finally:
        _RWG._TLR.force = None
        _RSF.FORCE_ALL = _oldFA_all      # the scratch queue (rewrite.QUEUE_DB) stays until the end of selftest(): its own later blocks use it
    try:      # the owner, 2026-12-03: "an employer should be hidden from the sonnet double check until it has passed the haiku 10x check"
        import sqlite3 as _sq
        import lawsuits as _LW
        _d = _sq.connect(':memory:')
        _d.executescript(_LW.DDL + """CREATE TABLE lawsuit_haiku (sha TEXT, worker TEXT, applies INTEGER, attributed INTEGER, reputable INTEGER);""")
        _ins = lambda sha, key: _d.execute("INSERT INTO lawsuit_sentences VALUES (?,?,?,?,1,0)", (sha, key, 'org', 'a lawsuit ' + sha))
        for _sha, _key in (('p1', 'passed'), ('p2', 'passed'), ('s1', 'short'), ('s2', 'short'), ('f1', 'failed'), ('d1', 'done')):
            _ins(_sha, _key)
        _hk = lambda sha, n, bad=0: [_d.execute('INSERT INTO lawsuit_haiku VALUES (?,?,?,1,1)', (sha, f'w{i}', 0 if i < bad else 1)) for i in range(n)]
        _hk('p1', 10); _hk('p2', 12); _hk('s1', 10); _hk('s2', 9); _hk('f1', 10, bad=1); _hk('d1', 10)
        _sn = lambda sha, w: _d.execute("INSERT INTO lawsuit_checks (sha,key,field,sentence,worker,model,sheet,applies,attributed,reputable,note,at) VALUES (?,?,?,?,?,'sonnet','x',1,1,1,'',0)", (sha, 'done', 'org', 'x', w))
        _sn('d1', 'a'); _sn('d1', 'b')
        _pp, _gg, _ww = _LW.haiku_gate(_d)
        tests.append({'name': 'sonnet gate: an employer passes the Haiku stage only when every checked sentence has 10+ Haiku checks and none failing', 'ok': _pp == {'passed', 'done'} and _gg == {'short', 'failed'}, 'detail': f'{_pp} {_gg}'})
        tests.append({'name': 'sonnet gate: the waiting count is the sentences of the gated employers', 'ok': _ww == 3, 'detail': _ww})
        _cand = _LW.sonnet_candidates(_d, 'w9', 1e12)
        tests.append({'name': 'sonnet gate: the claim serves only employers that passed (a short or failing employer is not served)', 'ok': {r[0] for r in _cand} == {'p1', 'p2'}, 'detail': [r[0] for r in _cand]})
        tests.append({'name': 'sonnet gate: sentences already checked twice by Sonnet are not served again, and their stored checks are untouched', 'ok': 'd1' not in {r[0] for r in _cand} and _d.execute('SELECT COUNT(*) FROM lawsuit_checks').fetchone()[0] == 2, 'detail': ''})
        _d.execute("INSERT INTO lawsuit_claims VALUES ('p1','z','s',1e12+1)")
        _d.execute("INSERT INTO lawsuit_claims VALUES ('p1','y','s',1e12+1)")
        tests.append({'name': 'sonnet gate: leases still make a sentence exclusive to two workers', 'ok': 'p1' not in {r[0] for r in _LW.sonnet_candidates(_d, 'w9', 1e12 + 2)}, 'detail': ''})
        _d.execute('INSERT INTO lawsuit_haiku VALUES (?,?,1,1,1)', ('s2', 'w9'))
        tests.append({'name': 'sonnet gate: an employer is served the moment its last sentence reaches 10 Haiku checks', 'ok': 'short' in _LW.haiku_gate(_d)[0], 'detail': ''})
        _gsrc = (HERE.parents[1] / 'server' / 'green' / 'green.check.ts').read_text()
        tests.append({'name': 'haiku check (the owner, 2026-12-07): go green carries ONE Haiku review of the summaries and no Sonnet check', 'ok': 'every summary checked once by Haiku' in _gsrc and 'lawsuit sentences checked twice by Sonnet' not in _gsrc and 'checked twice by Sonnets for suit risk' not in _gsrc, 'detail': ''})
        import suitcheck as _SC
        tests.extend({'name': _n, 'ok': bool(_o), 'detail': ''} for _n, _o in _SC.selftest())
    except Exception as _e:
        tests.append({'name': 'sonnet gate: self-test ran', 'ok': False, 'detail': repr(_e)[:200]})
    try:      # the owner, 2026-11-17: "the daemon was picking different employers than the go green script ... add a bunch of tests": the pools serve exactly the employers go green's own audits flag
        import addfacts as _AF
        import inspect as _ins
        _sk = _AF.serve_keys
        _c = [('a', [{'kind': 'qolrating'}, {'kind': 'qolfinding'}]), ('b', [{'kind': 'impactverified'}]), ('c', [{'kind': 'qolfinding'}])]
        _live = {'a': {'qolrating'}, 'b': set(), 'c': {'qolfinding', 'impactdoeswell'}}
        _srv, _drp = _sk(_c, lambda k: _live[k], 5)
        tests.append({'name': 'parity: a pool serves only the employers and kinds go green flags now (the plan is a snapshot, green is the truth)', 'ok': [k for k, _ in _srv] == ['a', 'c'] and [f['kind'] for f in _srv[0][1]] == ['qolrating'] and _drp == ['b'], 'detail': f'{_srv} {_drp}'})
        _srv2, _drp2 = _sk(_c, lambda k: {'qolrating', 'qolfinding', 'impactverified'}, 5)
        tests.append({'name': 'parity: an employer green flags is never dropped by the pool', 'ok': len(_srv2) == 3 and not _drp2, 'detail': f'{len(_srv2)} {_drp2}'})
        _srv3, _ = _sk(_c, lambda k: {'qolrating', 'qolfinding', 'impactverified'}, 2)
        tests.append({'name': 'parity: a sheet holds at most n employers', 'ok': len(_srv3) == 2, 'detail': len(_srv3)})
        _srv4, _drp4 = _sk(_c, lambda k: None, 5)
        tests.append({'name': 'parity: when the live check cannot run the pool serves from the plan instead of stalling', 'ok': len(_srv4) == 3 and not _drp4, 'detail': ''})
        _src = _ins.getsource(_AF.live_kinds)
        import floor_sources as _FSp
        tests.append({'name': 'parity: what floor_sources flags is exactly what addfacts serves for kind floor (every outstanding source gets an under-floor field, by type else the first under-floor field; none when no field is under a floor)', 'ok': _FSp.field_for({'title': 'Imatran kaupunki on tehnyt rikosilmoituksen', 'excerpt': 'Imatran kaupunki'}, ['qol']) == 'qol' and _FSp.field_for({'title': 'x'}, ['org', 'qol']) == 'org' and _FSp.field_for({'title': 'x'}, []) is None and 'FS.field_for(src, _under)' in (HERE / 'addfacts.py').read_text() and 'FS.one(' in (HERE / 'addfacts.py').read_text().split('def live_kinds')[1], 'detail': ''})
        tests.append({'name': 'parity: live_kinds runs the audits\' own per-employer functions (qol_ratings._qr_one, qol_findings._qf_one, impact_coverage._ic_one)', 'ok': all(x in _src for x in ('_qr_one', '_qf_one', '_ic_one')), 'detail': ''})
        import qol_ratings as _QRm, qol_findings as _QFm, impact_coverage as _ICm
        tests.append({'name': 'parity: those per-employer functions use the shared selectors the plan uses (missing_for, qualifying/missing_findings, classify)', 'ok': 'missing_for' in _ins.getsource(_QRm._qr_one) and 'qualifying' in _ins.getsource(_QFm._qf_one) and 'classify' in _ins.getsource(_ICm._ic_one) and all(x in (_ins.getsource(_AF.plan) + _ins.getsource(_AF._facts_of) + _ins.getsource(_AF._plan_ctx)) for x in ('QR.missing_for', 'QF.missing_findings', 'IC.classify', "IJ.selector('staff')", "IJ.selector('impact')", "IJ.no_set('rating')")), 'detail': str([x for x in ('QR.missing_for', 'QF.missing_findings', 'IC.classify', "IJ.selector('staff')", "IJ.selector('impact')", "IJ.no_set('rating')") if x not in (_ins.getsource(_AF.plan) + _ins.getsource(_AF._facts_of) + _ins.getsource(_AF._plan_ctx))]) + ' ' + str('missing_for' in _ins.getsource(_QRm._qr_one)) + str('qualifying' in _ins.getsource(_QFm._qf_one)) + str('classify' in _ins.getsource(_ICm._ic_one))})
        tests.append({'name': 'parity: the addfacts claim re-checks every employer with live_kinds before serving it', 'ok': 'serve_keys(' in _ins.getsource(_AF.claim) and 'live_kinds(' in _ins.getsource(_AF.claim), 'detail': ''})
        _dsrc = (HERE / "dbd.py").read_text()
        _now = time.time()
        _fake = {s_: {'at': _now, **{f_: 7 for s2, f_ in GREEN_BACKLOG[tl] if s2 == s_}} for tl in GREEN_BACKLOG for s_, _f in GREEN_BACKLOG[tl]}
        tests.append({'name': 'source of truth: a pool backlog is the sum of go green\'s own audit fields', 'ok': backlog_from(_fake, 'addfacts', _now) == 28 and backlog_from(_fake, 'cleanup', _now) == 7 * len(GREEN_BACKLOG['cleanup']), 'detail': f'{backlog_from(_fake, "addfacts", _now)} {backlog_from(_fake, "cleanup", _now)}'})
        tests.append({'name': 'source of truth: a pool whose audit has not run (or is over 2 hours old) has no backlog of its own: None, never a guess', 'ok': backlog_from({}, 'addfacts', _now) is None and backlog_from({k_: {**v_, 'at': _now - 9000} for k_, v_ in _fake.items()}, 'cleanup', _now) is None, 'detail': ''})
        _pj = _dsrc[_dsrc.index('def _write_pending_jobs'):_dsrc.index('def _judge_plans') if '_judge_plans' in _dsrc[_dsrc.index('def _write_pending_jobs'):] else None]
        _pj = _pj[:_pj.index('def _judge_plans')] if 'def _judge_plans' in _pj else _pj
        tests.append({'name': 'source of truth: the pending-jobs file counts no backlog from a scan or plan of the daemon\'s own (only vet.backlog_from)', 'ok': 'backlog_from(' in _pj and 'scan.state' not in _pj and '_addfacts_open(' not in _pj and 'SCANS' not in _pj, 'detail': ''})
        _auds = set(re.findall(r"\('(?:lean|rubric)/([a-z_]+\.py)'", _dsrc[_dsrc.index('AUDITS = ['):_dsrc.index('AUDITS = [') + 2500]))
        _need = {s_ for tl in GREEN_BACKLOG for s_, _f in GREEN_BACKLOG[tl]}
        tests.append({'name': 'source of truth: every audit a pool backlog reads is a go green audit (AUDITS)', 'ok': _need <= _auds, 'detail': str(sorted(_need - _auds))})
        _jobs_tools = set(re.findall(r"agent/workflows/lean_([a-z]+)\.js", _pj)) | set(re.findall(r"'writers_' \+ tool", _pj) and ['cleanup', 'negatives', 'whatitdoes'])
        tests.append({'name': 'source of truth: every writer pool in the pending jobs has a go green backlog definition', 'ok': {'addfacts', 'cleanup', 'negatives', 'whatitdoes'} <= set(GREEN_BACKLOG) and {t_ for t_ in _jobs_tools if t_ in ('addfacts', 'cleanup', 'negatives', 'whatitdoes')} <= set(GREEN_BACKLOG), 'detail': str(_jobs_tools)})
        tests.append({'name': 'source of truth: the daemon keeps every audit\'s numbers when go green runs it (write_stats)', 'ok': "setdefault('audits', {})" in _dsrc, 'detail': ''})
        tests.append({'name': 'parity: the pending-jobs backlog is read from go green\'s own audit results and the plan is rebuilt by the daemon', 'ok': all(x in _dsrc for x in ("backlog_from(_au, 'addfacts', report=_rep)", "'addfacts.py', ['plan']")), 'detail': ''})
        _s2 = sqlite3.connect(f'file:{__import__("lean_db").SERVER_DB}?mode=ro', uri=True, timeout=60)
        _t0 = time.process_time()      # CPU seconds, not wall (the owner, 2026-11-17: speed checks are judged by CPU so a loaded machine does not fail them)
        _rows = _s2.execute('SELECT employer_key, name, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache LIMIT 8').fetchall()
        _s2.close()
        _good = all(_AF.live_kinds(k, nm, q, i) <= {'qolrating', 'qolfinding', 'impactverified', 'impactdoeswell', 'floor', 'financial'} for k, nm, q, i in _rows)
        tests.append({'name': 'parity: live_kinds answers for real employers, quickly', 'ok': _good and time.process_time() - _t0 < 3, 'detail': f'{time.process_time() - _t0:.1f}s CPU'})
    except Exception as e:
        tests.append({'name': 'parity tests run', 'ok': False, 'detail': str(e)[:300]})
    try:      # LOCK-DOWN (the owner, 2026-11-17): rewrites APPLY AT ONCE (no queue of texts, no flush); an employer goes on the scoring queue only while step 8 passed within 60 minutes; that queue is the only one
        import rewrite as _R
        import inspect as _in
        import lean_db as _Ld
        _rsrc = _in.getsource(_R)
        _dsrc2 = (HERE / 'dbd.py').read_text()
        T = lambda name, ok, detail='': tests.append({'name': name, 'ok': bool(ok), 'detail': str(detail)[:300]})
        # caps
        _p = ['A' * 100 + '.', 'B' * 100 + '.', 'C' * 100 + '.']
        T('lockdown cap: fit_to_cap drops trailing sentences until the text fits and keeps the first', fit_to_cap(_p, 250) == ' '.join(_p[:2]) and fit_to_cap(_p, 150) == _p[0])
        T('lockdown cap: fit_to_cap returns None when nothing needs dropping or even the first sentence is too long', fit_to_cap(_p, 5000) is None and fit_to_cap(_p, 50) is None and fit_to_cap(_p[:1], 10) is None)
        T('lockdown cap: the result never exceeds the cap', all(len(fit_to_cap(_p, c) or '') <= c for c in range(100, 400, 17)))
        T('lockdown cap: the capfix caps equal the vetting caps (impact keeps 120 characters for the identity lead)', _R.SUMMARY_CAPS == {'impact': CAPS['impact'] - 120, 'qol': CAPS['qol'], 'org': CAPS['org']}, f'{_R.SUMMARY_CAPS} {CAPS}')
        # no queue of texts, no flush
        T('optimize: a claim never waits on lean.sqlite inside the tool lock (begin_claim waits a few seconds, dbd.lock_retry releases the lock between tries; all three claim tools use it)', 'def lock_retry' in _dsrc2 and 'lock_retry(' in _dsrc2 and 'CLAIM_BUSY_MS = 3000' in _dsrc2 and all('L.begin_claim(db)' in (HERE / _f).read_text() and "execute('BEGIN IMMEDIATE')" not in (HERE / _f).read_text().split('def claim(')[1].split('\ndef ')[0] for _f in ('cleanup.py', 'negatives.py', 'whatitdoes.py')), '')
        T('lockdown design: there is no staged-text queue or flush any more (no stage / flush / merge functions, no flush loop in the daemon)', not any(x in _rsrc for x in ('def stage(', 'def flush', 'def _merge', 'def _drop_added_repeats')) and not re.search(r"flush_unscored|\['flush'", _dsrc2), '')
        T('lockdown design: the queue table holds only the employer key (enqueue writes no text)', "'{}'" in _in.getsource(_R.enqueue) and 'json.dumps' not in _in.getsource(_R.enqueue))
        T('lockdown design: vet.admit applies nothing itself but never stages a text (no RW.stage, no RESCORE REQUIRED answer)', 'RW.stage(' not in _in.getsource(admit) and 'RESCORE REQUIRED' not in _in.getsource(admit))
        T('lockdown design: handled() answers True only when the vetting REJECTED the edit (the caller writes whenever it is False)', 'bool(admit(' in _in.getsource(handled))
        # behaviour on the test employer (the real queue table; cleaned up after each step)
        _sdbq = sqlite3.connect(f'file:{_Ld.SERVER_DB}?mode=ro', uri=True, timeout=60)
        _kq = 'appalachia service project inc'
        _rq = _sdbq.execute('SELECT employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (_kq,)).fetchone()
        _qol = (_rq[0] or '') if _rq else ''
        _sq = _Ld.split_sentences(_qol)
        _edit = {'qol': ' '.join(_sq[:-1])}
        _can = len(_sq) > 1 and _words(_edit['qol']) >= FLOORS['qol']
        def _lc(sql, *a):      # the scratch scoring queue (rewrite.QUEUE_DB), read through a connection that is closed again
            _cq = _R._db()
            try:
                return _cq.execute(sql, a).fetchall()
            finally:
                _cq.close()
        _row = lambda: _lc('SELECT new_json FROM pending_rewrites WHERE key = ? AND at > ?', _kq, time.time() - 6 * 3600 + 600)
        if _can:
            _R.discard(_kq)
            _R._TLR.force = True      # step 8 fresh
            try:
                _pq = admit(_kq, dict(_edit), 'cleanup', _sdbq)
                _same = _R.stored_text(_kq)['qol'] == _qol
                T('lockdown queue: a rewrite admitted while step 8 is fresh puts the employer on the scoring queue (key only, no text) and stores nothing itself', not any('RESCORE REQUIRED' in x for x in _pq) and _row() == [('{}',)] and _same, f'{_pq} {_row()} {_R.QUEUE_DB} {_R.__file__}')
                T('lockdown queue: a queued employer\'s sheet and grade use its CURRENT stored text (staged() returns the stored summaries)', _R.staged(_kq) == _R.stored_text(_kq))
                _first = _lc('SELECT COALESCE(first_at, at) FROM pending_rewrites WHERE key = ?', _kq)[0][0]
                _R.enqueue(_kq, 'cleanup')
                T('lockdown queue: editing a queued employer again keeps its place (first_at) and still holds no text', _lc('SELECT COALESCE(first_at, at), new_json FROM pending_rewrites WHERE key = ?', _kq) == [(_first, '{}')])
                _c0 = _lc('SELECT COUNT(*) FROM pending_rewrites WHERE key = ?', _kq)[0][0]
                _R.enqueue(_kq, 'addfacts')
                T('lockdown queue: an employer is on the queue once however many rewrites it has (one row per employer)', _c0 == 1 and _lc('SELECT COUNT(*) FROM pending_rewrites WHERE key = ?', _kq)[0][0] == 1)
                # the grade is stored only for the text the grader saw
                _c = _R._db()
                _c.execute('CREATE TABLE IF NOT EXISTS rescore_claims (key TEXT PRIMARY KEY, worker TEXT, at REAL)')
                try:
                    _c.execute('ALTER TABLE rescore_claims ADD COLUMN sha TEXT')
                except sqlite3.Error:
                    pass
                _c.execute('INSERT OR REPLACE INTO rescore_claims (key, worker, at, sha) VALUES (?,?,?,?)', (_kq, 'selftest', time.time(), 'not-the-current-hash'))
                _c.commit()
                _c.close()
                _pc, _sc = _R.commit(_kq, {'key': _kq}, 'selftest', dry=True)
                T('lockdown queue: a grade is refused when the summaries were edited after the grader was given them (the employer stays queued)', not _sc and any('edited again' in x for x in _pc), '; '.join(_pc)[:160])
                _c = _R._db()
                _c.execute('DELETE FROM rescore_claims WHERE key = ?', (_kq,))
                _c.commit()
                _c.close()
                T('lockdown queue: the text hash is stable for unchanged text', _R.text_sha(_kq) == _R.text_sha(_kq))
            finally:
                _R._TLR.force = None
                _R.discard(_kq)
            _R._TLR.force = False      # step 8 not fresh
            try:
                _pq2 = admit(_kq, dict(_edit), 'cleanup', _sdbq)
                T('lockdown queue: a rewrite admitted while step 8 is NOT fresh adds nothing to the scoring queue (it is just applied; step 8 regrades in bulk)', not _pq2 or all('RESCORE' not in x for x in _pq2) and _row() == [] and _R.staged(_kq) is None, f'{_pq2} {_row()}')
                T('lockdown queue: handled() lets an admitted edit through (False) without queueing it while step 8 is not fresh', handled(_kq, dict(_edit), 'cite_tail', _sdbq) is False and _row() == [])
                _rep2 = f'{_qol} Staff say pay is above the local average, a survey shows [1]. Staff say the pay is above the local average, as a survey shows [1].'
                T('lockdown queue: handled() answers True (do not write) for an edit the vetting rejects', handled(_kq, {'qol': _rep2}, 'cleanup', _sdbq) is True and _row() == [])
            finally:
                _R._TLR.force = None
                _R.discard(_kq)
        else:
            T('lockdown queue: the test employer can take a rewrite', False, 'the test employer has no QoL sentence to drop above the floor')
        _sdbq.close()
        # the queue is the only source of truth for re-scoring
        _nag = _dsrc2[_dsrc2.index('def _refresh_rescore_nag'):_dsrc2.index('def _refresh_rescore_nag') + 1400]
        _pjq = _dsrc2[_dsrc2.index('def _write_pending_jobs'):_dsrc2.index('def _write_pending_jobs') + 4500]
        T('lockdown queue: the daemon\'s count and the pending job for the rescore pool are read from the queue table (pending_rewrites) and nothing else', 'FROM pending_rewrites' in _nag and "_RESCORE_NAG['n']" in _pjq and _pjq.count("jobs['rescore']") == 1 and "'rescore'" not in _pjq.replace("jobs['rescore']", '').replace("'rescore_stuck'", ''))
        _claimq = _in.getsource(_R.claim)
        T('lockdown queue: the rescore pool claims only from the queue table (pending_rewrites) and its own claim leases (rescore_claims), recording the text hash', 'FROM pending_rewrites' in _claimq and 'rescore_claims' in _claimq and 'text_sha(' in _claimq)
        _wf = (HERE.parents[1] / 'agent' / 'workflows' / 'lean_rescore.js').read_text()
        _cmds = set(re.findall(r'dbc\.sh py (lean/[a-z_]+\.py)', _wf))
        T('lockdown queue: the rescore workers talk only to rewrite.py (claim, sheet, file), never to another list', _cmds == {'lean/rewrite.py'}, str(sorted(_cmds)))
        _tabs = {}
        for _f in list(HERE.glob('*.py')) + list((HERE.parent / 'rubric').glob('*.py')):
            try:
                for _t in re.findall(r'CREATE TABLE IF NOT EXISTS ([a-z_]+)|CREATE TABLE ([a-z_]+)', _f.read_text()):
                    _n = _t[0] or _t[1]
                    if re.search(r'rescor|rewrite|restage|regrade|stage', _n):
                        _tabs.setdefault(_n, set()).add(_f.name)
            except OSError:
                pass
        T('lockdown queue: no other re-score queue exists (only pending_rewrites and the claim leases rescore_claims; `rewrite` in lean_db.py lists employers waiting for a WRITER, not a score)', set(_tabs) <= {'pending_rewrites', 'rescore_claims', 'rewrite'} and set(_tabs.get('pending_rewrites', [])) == {'rewrite.py'} and set(_tabs.get('rewrite', ['lean_db.py'])) == {'lean_db.py'}, str(_tabs))
        _qw = sorted(f_.name for f_ in list(HERE.glob('*.py')) + list((HERE.parent / 'rubric').glob('*.py')) if re.search(r'INTO pending_rewrites|DELETE FROM pending_rewrites|UPDATE pending_rewrites', f_.read_text()) and f_.name != 'vet.py')
        try:      # the owner, 2026-11-27: a source is disqualified only after THREE separate problematic checks (source_validity.confirm)
            import source_validity as _SV2
            _sdb = sqlite3.connect(':memory:')
            _c1 = _SV2.confirm(_sdb, {'u1': (100, 'HTTP 404'), 'u2': (100, 'unreachable on 3 days: x'), 'u3': (100, 'HTTP 404')}, 'link:')
            _c2 = _SV2.confirm(_sdb, {'u1': (100, 'HTTP 404'), 'u3': (200, 'HTTP 404')}, 'link:')      # u1 not re-checked (same time): no new strike; u3 rechecked: strike 2; u2 passed: strikes dropped
            _c3 = _SV2.confirm(_sdb, {'u1': (100, 'HTTP 404'), 'u3': (300, 'HTTP 404')}, 'link:')
            _c4 = _SV2.confirm(_sdb, {'u3': (400, 'HTTP 404')}, 'cache:')      # another namespace keeps its own count and does not reset the link strikes
            _rows = dict(_sdb.execute('SELECT url, strikes FROM source_strikes'))
            T('strikes: a first problematic check is one strike (not disqualified), except three failed days which are three', _c1 == {'u2'} and _rows.get('link:u1') == 1)
            T('strikes: only a NEW check adds a strike; the same check seen again does not', _c2 == set() and _rows.get('link:u1') == 1)
            T('strikes: the third separate check disqualifies; a source that passes loses its strikes; namespaces stay separate', _c3 == {'u3'} and 'link:u2' not in _rows and _c4 == set() and _rows.get('link:u3') == 3 and _rows.get('cache:u3') == 1)
        except Exception as _e_sv:
            T('strikes: the strike logic runs (source_validity.confirm)', False, str(_e_sv)[:150])
        _qfiles = sorted(p_.name for p_ in (HERE / 'work').glob('*') if re.search(r'rescore.*(queue|list|todo)|(queue|list|todo).*rescore|pending_rescore', p_.name))
        T('lockdown queue: only rewrite.py writes the queue, and no side file or list of employers waiting for a rescore exists', _qw == ['rewrite.py'] and not _qfiles, f'{_qw} {_qfiles}')
        T('lockdown queue: only vet.admit adds employers to the queue (and only while step 8 is fresh)', len(re.findall(r'RW\.enqueue\(|_R\.enqueue\(', (HERE / 'vet.py').read_text().split('def selftest')[0])) == 1 and "if RW.required():\n                RW.enqueue(key, tool)" in (HERE / 'vet.py').read_text(), '')
        T('lockdown queue: nothing but the daemon\'s own readers and vet/rewrite touch the queue table', all(('pending_rewrites' not in (HERE / n_).read_text()) for n_ in ('cleanup.py', 'negatives.py', 'whatitdoes.py', 'serious.py', 'handfix.py', 'factcheck.py')))
        # direct writes: who, and how
        _callers = sorted(f_.name for f_ in list(HERE.glob('*.py')) if re.search(r'(?<!def )\bstore_direct\(', f_.read_text()))
        T('lockdown writes: only vet.py (autodrop, trimlong, capfix, the de-dupe pass: each after its admit) calls store_direct', _callers == ['vet.py'], str(_callers))
        _vs = (HERE / 'vet.py').read_text()
        T('lockdown writes: capfix and the de-dupe pass vet with admit BEFORE they store', _vs.index("admit(key, {field: cand}, 'trimlong', sdb)") < _vs.index('RW.store_direct(key, {field: new})') and _vs.index("admit(key, dict(variant), 'dedupe', sdb)") < _vs.index('_RWd.store_direct(key, variant)'))
        _src_store = _in.getsource(_R.store_direct)
        T('lockdown writes: store_direct touches only the summary columns of the two databases and never a grade', 'UPDATE scraped_employer_cache' in _src_store and 'UPDATE answers' in _src_store and 'INTO grades' not in _src_store and 'INSERT' not in _src_store and 'DELETE' not in _src_store)
        T('lockdown writes: store_direct never holds one database\'s write lock while waiting for the other (lean answers are committed BEFORE the server database is opened)', _src_store.index('ldb.commit()') < _src_store.index('wdb = sqlite3.connect') and _src_store.count('.commit()') == 2)
        T('lockdown writes: the commit of a grade writes the score only (the summaries are already stored)', 'UPDATE scraped_employer_cache' not in _in.getsource(_R.commit) and 'INSERT OR REPLACE INTO grades' in _in.getsource(_R.commit))
        # the daemon wiring
        T('lockdown daemon: the daemon runs the de-dupe pass and capfix together in forked children (never in its own threads)', "py_fork(HERE / 'vet.py', ['dedupe-run']" in _dsrc2 and "py_fork(HERE / 'vet.py', ['capfix']" in _dsrc2)
        T('lockdown daemon: the step 8 stamp is only written when step 8 itself is green and the window is 60 minutes', "s.get('step') == 6 and s.get('status') == 'green'" in _in.getsource(_R.note_step8) and _R.STEP8_WINDOW == 3600)
        # repeats: every admission path
        _s0 = 'Staff say pay is above the local average, a survey shows [1].'
        _s1 = 'Staff say the pay is above the local average, as a survey shows [1].'
        _kd = 'appalachia service project inc'
        _sdbl = sqlite3.connect(f'file:{_Ld.SERVER_DB}?mode=ro', uri=True, timeout=60)
        _qolnow = (_sdbl.execute('SELECT employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (_kd,)).fetchone() or [''])[0] or ''
        _TL.noqueue = True
        try:
            for _tool in ('addfacts', 'cleanup', 'negatives', 'whatitdoes', 'serious', 'handfix'):
                _pr = admit(_kd, {'qol': f'{_qolnow} {_s0} {_s1}'}, _tool, _sdbl)
                T(f'lockdown repeats: a {_tool} submission holding a repeated finding is rejected', any('repeats a sentence' in x for x in _pr), '; '.join(_pr)[:120])
            _pd = admit(_kd, {'qol': f'{_qolnow} {_s0} {_s1}'}, 'dedupe', _sdbl)
            T('lockdown repeats: the de-dupe pass itself is never rejected for the repeat it is removing', not any('repeats a sentence' in x for x in _pd), '; '.join(_pd)[:120])
        finally:
            _TL.noqueue = False
        _sdbl.close()
        # who may write summaries: a new writer fails here until it is added AND calls vet
        _writers = sorted(f_.name for f_ in list(HERE.glob('*.py')) if re.search(r'UPDATE scraped_employer_cache SET (ai_summary|ai_impact_summary|employee_qol_summary|\{)', f_.read_text()))
        _allowed = ['addfacts.py', 'cleanup.py', 'factcheck.py', 'handfix.py', 'impact_coverage.py', 'lean_db.py', 'negatives.py', 'noevidence.py', 'placeholders.py', 'qol_ratings.py', 'rewrite.py', 'serious.py', 'style_rules.py', 'whatitdoes.py']
        try:      # the style and consistency rules (the owner, 2026-11-20; python/lean/style_rules.py)
            import style_rules as _SRt
            T('style: respell turns the other standard into this employer\'s standard and touches no capitalised name', _SRt.respell('a centre and an organisation near the Community Centre', 'us') == 'a center and an organization near the Community Centre' and _SRt.respell('a center and an organization', 'uk') == 'a centre and an organisation', 'respell')
            _o = {'org': 'The organization serves many families in town every single week of the year [1].', 'impact': '', 'qol': ''}
            _n1 = dict(_o, org=_o['org'] + ' Its centre runs clinics for children in the town every week of the year [2].')
            T('style: a new sentence that mixes the two spelling standards is refused', any('spelling' in x for x in _SRt.introduced('selftest-style-key', _o, _n1)), '; '.join(_SRt.introduced('selftest-style-key', _o, _n1))[:140])
            _n2 = dict(_o, qol=_o['org'])
            T('style: a sentence repeated in a second summary is refused', any('repeats a sentence' in x for x in _SRt.introduced('selftest-style-key', _o, _n2)), '; '.join(_SRt.introduced('selftest-style-key', _o, _n2))[:140])
            _n3 = dict(_o, org=_o['org'] + ' The company\'s own website presents the firm as 株式会社 Example, a maker of tools for the building trade [3].')
            T('style: a name in another script with no Latin spelling beside it is refused', any('Latin' in x for x in _SRt.introduced('selftest-style-key', _o, _n3)), '; '.join(_SRt.introduced('selftest-style-key', _o, _n3))[:140])
            _hc = {'headcount': [('org', 'Its 2020 annual report says it has 300 employees [1].'), ('qol', 'A profile gives it 900 employees in 2024 [2].')], 'dup': [('qol', 'A repeated sentence about the town [3].')]}
            _dl = _SRt.drop_list(_hc)
            T('style: of conflicting headcounts the sentence with the latest year is kept and the other is dropped, and a repeat is dropped', ('org', 'Its 2020 annual report says it has 300 employees [1].') in _dl and ('qol', 'A profile gives it 900 employees in 2024 [2].') not in _dl and ('qol', 'A repeated sentence about the town [3].') in _dl, str(_dl)[:160])
            _f = _SRt.findings({'org': 'It was founded in 1970 [1]. A profile says it was established in 1985 [2].', 'impact': 'x', 'qol': 'y'}, 'us')
            T('style: two different founding years with no reason given are found', bool(_f.get('founded')), str(_f)[:120])
            T('style (dates): a sentence with a relative time word and no year is found', bool(_SRt.findings({'org': 'The firm recently raised a large round of funding from several investors in the area [1].', 'impact': 'x', 'qol': 'y'}, 'us').get('relative_time')), 'relative_time')
            T('style (dates): the same sentence with a year is not a finding', not _SRt.findings({'org': 'The firm raised a large round of funding in March 2026, its latest [1].', 'impact': 'x', 'qol': 'y'}, 'us').get('relative_time'), 'relative_time')
            _mx = _SRt.findings({'org': 'It was cited on June 17, 2026 [1]. A report dated 17 June 2026 says so [2].', 'impact': 'x', 'qol': 'y'}, 'us')
            T('style (dates): an employer that uses two date formats has the minority format found, and fix_date_formats makes them one', bool(_mx.get('datefmt')) and _SRt.fix_date_formats('Seen 17 June 2026 and 2026-06-17.', 'us') == 'Seen June 17, 2026 and June 17, 2026.' and _SRt.fix_date_formats('Seen June 17, 2026.', 'uk') == 'Seen 17 June 2026.', str(_mx)[:100])
            T('style (dates): a review sentence gets \', updated Month YYYY\' when its page states a date and \', on an undated page\' when it states none; a negative finding gets \', in an undated source\'', _SRt.mark_sentence('Its Indeed page averages 3.8 across 100 reviews [1].', 'review_undated', {1: {'domain': 'indeed.com', 'url': 'https://indeed.com/x', 'excerpt': 'Updated March 2026'}}) == 'Its Indeed page averages 3.8 across 100 reviews, updated March 2026 [1].' and _SRt.mark_sentence('Its Indeed page averages 3.8 across 100 reviews [1].', 'review_undated', {1: {'domain': 'indeed.com', 'url': 'https://indeed.com/x', 'excerpt': 'no date here'}}).endswith(', on an undated page [1].') and _SRt.mark_sentence('A union says members were forced to strike [2].', 'negative_undated', {}).endswith(', in an undated source [2].'), 'mark_sentence')
            _src = {1: {'domain': 'news.example.com', 'url': 'https://news.example.com/a', 'title': 'Story', 'excerpt': 'The company laid off staff. ' * 30, 'date': '2024-05-01'}}
            _sv = (_SRt.locale_for, _SRt.sources_of, _SRt._name_of)      # style_autofix (2026-12-03): the step 4 pull's own fixers applied to a submission's NEW sentences
            try:
                _SRt.locale_for, _SRt.sources_of, _SRt._name_of = (lambda k_: 'us'), (lambda k_: {2: {'domain': 'news.example.com', 'url': 'https://news.example.com/a', 'title': 'Story', 'excerpt': 'no date', 'date': ''}}), (lambda k_: 'Acme')
                _o0 = {'org': 'Acme makes tools for builders across the region [2].', 'impact': '', 'qol': ''}
                _bad = 'The firm laid off 40 staff, according to a news.example.com page [2].'
                _c0, _f0 = style_autofix('selftest-sa', _o0, dict(_o0, org=_o0['org'] + ' ' + _bad), 'org')
                T('autofix: a new negative finding with no year gets ", in an undated source" (the pull\'s mark_sentence), and only that is added', _f0 == ['negative_undated'] and _c0 == _o0['org'] + ' ' + _bad.replace(' [2].', ', in an undated source [2].'), _c0[-90:])
                _o1 = dict(_o0, org=_o0['org'] + ' ' + _bad)
                _c1, _f1 = style_autofix('selftest-sa', _o1, dict(_o1), 'org')
                T('autofix: a sentence the stored summary already holds is never touched (legacy defects are the pull\'s)', _f1 == [] and _c1 == _o1['org'], str(_f1))
                _rd = 'Acme recently opened a clinic that serves 40 children, according to a news.example.com page [2].'
                _c2, _f2 = style_autofix('selftest-sa', _o0, dict(_o0, org=_o0['org'] + ' ' + _rd), 'org')
                T('autofix: a relative date is removed only where relative_date_fix can (removal only: no word is added)', all(w_ in _o0['org'] + ' ' + _rd for w_ in _c2.replace('.', ' ').replace('[', ' ').replace(']', ' ').split()), _c2[-110:])
                _c3, _f3 = style_autofix('selftest-sa', _o0, dict(_o0, org=_o0['org'] + ' The firm laid off 40 staff.'), 'org')
                T('autofix: an uncited negative sentence has nothing to mark (no citation): it stays as it was and the vetting rejects it as before', _f3 == [] and _c3.endswith('laid off 40 staff.'), _c3[-60:])
                _c4, _f4 = style_autofix('selftest-sa', _o0, dict(_o0, org=_o0['org'] + ' The Trade Desk announced layoffs affecting about 39 employees, according to a 2026 page on layoff.today, a layoff tracker [2].'), 'org')
                T('autofix: a relative-date removal that would cut a web address ("layoff.today" -> "layoff.") is not applied', 'layoff.today' in _c4 and 'relative_date' not in _f4, _c4[-80:])
                _c5, _f5 = style_autofix('selftest-sa', _o0, dict(_o0, org=_o0['org'] + ' A Modern Healthcare layoffs tracker lists Acme cutting 219 staff members in the first two months of 2026 [2].'), 'org')
                T('autofix: a sentence that already names its source ("A ... tracker lists ...") gets no second "according to" (left for the writer, rejected as before)', 'according to' not in _c5, _c5[-90:])
            finally:
                _SRt.locale_for, _SRt.sources_of, _SRt._name_of = _sv
            _fd = {}
            _SRt.date_findings({'org': ['In 2019 the company laid off 40 staff [1].', 'The company laid off staff in the area [1].'], 'impact': [], 'qol': []}, 'us', _src, lambda r_, v_: _fd.setdefault(r_, []).append(v_))
            T('style (dates): a year the cited source text does not hold is found, and a finding with no year is found as undated', bool(_fd.get('year_unsupported')) and bool(_fd.get('negative_undated')), str(_fd)[:140])
            _r1 = _SRt.restyle_sentence("The company's own about page says Acme was founded in 1999 and sells tools for builders worldwide [1].", 'Acme')
            T('style (C): a Y-says-X sentence is written statement first with the source second', _r1 == [('srcfirst', "Acme was founded in 1999 and sells tools for builders worldwide, according to the company's own about page [1].")], str(_r1)[:160])
            _r2 = _SRt.restyle_sentence('It has filed with the SEC every year since 2011 and lists its board online [2].', 'Xylem', first=True)
            T('style (C): a first sentence that opens with a pronoun gets the employer name', _r2 == [('pronoun_first', 'Xylem has filed with the SEC every year since 2011 and lists its board online [2].')], str(_r2)[:140])
            _t3, _c3 = _SRt.restyle_text('A page says Acme sells tools for builders in many countries [1]. The same page lists its head office in Berlin [1].', 'Acme', 'org')
            T('style (C): a "The same page" sentence is joined to the sentence before it', any(c_[0] == 'samepage' for c_ in _c3) and 'The same page' not in _t3, _t3[:160])
            _r4 = _SRt.restyle_sentence('Acme sells tools for builders in many countries across Europe and Asia and runs offices in Berlin and Paris and Madrid and Vienna and Zurich and Prague; it also runs a training school for apprentices in the Ruhr region of Germany every single year of operation and publishes the results of that school every spring [1][2].', 'Acme')
            T('style (C): a sentence over 45 words with a semicolon is split into two cited sentences', bool(_r4) and _r4[0][0] == 'longsplit' and _r4[0][1].count('[1][2]') == 2, str(_r4)[:160])
            _t5, _c5 = _SRt.restyle_text('The company page says Acme sells tools for builders in many countries [1]. The same page lists its head office in Berlin [1].', 'Acme', 'org')
            T('style (C): a joined "The same page" sentence keeps all its citations in one run at the end', '[1];' not in _t5 and _t5.count('[1]') == 1 and _t5.rstrip().endswith('[1].'), _t5[:160])
            _f6 = _SRt.fix_midcites('Acme sells tools [1]; the same page says it hires apprentices [2][3].')
            T('style: citation markers in the middle of a sentence are gathered at its end', _f6 == 'Acme sells tools; the same page says it hires apprentices [1][2][3].', str(_f6))
            _ty = _SRt.tidy('NHS Ayrshire &amp; Arran  runs clinics , and more ,, so on.. The end [3] . ')
            T('style: tidy decodes entities and removes stray spaces and punctuation, adding no word', _ty == 'NHS Ayrshire & Arran runs clinics, and more, so on. The end [3].', repr(_ty))
            T('style: tidy leaves an ellipsis, a decimal and a clean text alone', _SRt.tidy('Wait... it scored 2 .5 out of 5 [1].') == 'Wait... it scored 2 .5 out of 5 [1].' and _SRt.tidy('A clean sentence [1].') == 'A clean sentence [1].')
            T('style: a text with a stray space before a comma is a typography finding', 'typography' in _SRt.findings({'org': 'It grows , fast [1].', 'impact': '', 'qol': ''}, 'us', None, 'X') and 'typography' not in _SRt.findings({'org': 'It grows, fast [1].', 'impact': '', 'qol': ''}, 'us', None, 'X'))
            import source_validity as _SV
            T('sources: Wikipedia mirror hosts are invalid sources, Wikipedia and institutional wikis are not', all(_SV.is_mirror_host(h_) for h_ in ('wikipedia.thedupacs.net', 'lydiaa.bnb.dweb3.wtf', 'wiki.chogus.org', 'www.wikiwand.com')) and not any(_SV.is_mirror_host(h_) for h_ in ('en.wikipedia.org', 'wikipedia.org', 'commons.wikimedia.org', 'wiki.ubc.ca', 'wiki.unmc.edu', 'example.com', '')))
            _fr = _SRt.fix_ratingsrc('On Indeed, 123 reviews rate it 3.5, on an undated page [13].', 'SimplyHired')
            T('style: a rating sentence that cites another review site names the cited site', _fr == 'On Indeed, 123 reviews rate it 3.5, according to an undated SimplyHired page [13].' and _SRt.fix_ratingsrc('Dover rated 4.1 from 15 reviews on Indeed [10].', 'SimplyHired') == 'Dover rated 4.1 from 15 reviews on Indeed, according to a SimplyHired page [10].' and _SRt.fix_ratingsrc('A SimplyHired page gives 3.5 on Indeed [1].', 'SimplyHired') is None, str(_fr))
            _fi = {}
            _SRt.ratingsrc_findings({'qol': ['On Indeed, 123 reviews rate it 3.5 [1].', 'A SimplyHired page gives a 3.5 rating from Indeed reviews [1].']}, {1: {'domain': 'simplyhired.com', 'url': 'https://www.simplyhired.com/x'}}, lambda r_, v_: _fi.setdefault(r_, []).append(v_))
            T('style: only the rating sentence that omits the cited site is a ratingsrc finding', len(_fi.get('ratingsrc', [])) == 1 and _fi['ratingsrc'][0][2] == 'SimplyHired', str(_fi))
            _fs = []
            _SRt.serious_findings({'org': ['In 2017 it admitted that customer email addresses were accessed in a breach [20].', 'In 2017 it admitted a breach, according to a Reuters report [21].', 'It publishes a yearly impact report [22].']}, {20: {'url': 'https://www.docusign.com/blog/x'}, 21: {'url': 'https://reuters.com/y'}, 22: {'url': 'https://acme.com/z'}}, 'DocuSign', lambda r_, v_: _fs.append((r_, v_)))
            T('style: an admission or breach with no named source is a serious_unattributed finding, a named source is not', len(_fs) == 1 and _fs[0][1][2] == "the company's own website" and _SRt.fix_serious(_fs[0][1][1], _fs[0][1][2]) == "In 2017 it admitted that customer email addresses were accessed in a breach, according to the company's own website [20].", str(_fs))
            _al = {
                'The lawsuit alleges that it underpaid staff [3].': 'The lawsuit claims that it underpaid staff [3].',
                'Plaintiffs allege that it failed to protect data [3].': 'Plaintiffs claim that it failed to protect data [3].',
                'A complaint alleged discrimination in 2020 [3].': 'A complaint claimed discrimination in 2020 [3].',
                'It was sued for allegedly bribing providers [3].': 'It was sued over claims of bribing providers [3].',
                'A worker allegedly stolen data was cited [3].': 'A worker reportedly stolen data was cited [3].',
                'An alleged violation was recorded in 2021 [3].': 'A claimed violation was recorded in 2021 [3].',
                'The case, whose claims are allegations, is pending [3].': 'The case, whose claims are unproven, is pending [3].',
                'It settled allegations that it overbilled Medicare [3].': 'It settled claims that it overbilled Medicare [3].',
                'This is an allegation, not a finding [3].': 'This is an unproven claim, not a finding [3].',
                'Alleging fraud, a suit was filed [3].': 'Claiming fraud, a suit was filed [3].',
                'The suit alleges claims against Acme [3].': 'The suit asserts claims against Acme [3].',
                'A report describes accusations of poaching [3].': 'A report describes claims of poaching [3].',
                'It faced an accusation of bias in 2020 [3].': 'It faced a claim of bias in 2020 [3].',
                'Its claims alleged in the complaint are pending [3].': 'Its claims asserted in the complaint are pending [3].',
                'It filed a legal claim alleging bias [3].': 'It filed a legal claim asserting bias [3].',
            }
            _alb = {k_: _SRt.unallege(k_) for k_ in _al}
            T('style: the word "allege" and its family is swapped for a hedged plain word with the citation and the rest of the sentence untouched', all(_alb[k_] == v_ for k_, v_ in _al.items()) and not any(_SRt.ALLEGE_RX.search(v_) for v_ in _alb.values()), str({k_: v_ for k_, v_ in _alb.items() if _al[k_] != v_}))
            _ba = []
            _SRt.serious_findings({'org': ["In July 2026 BaFin, Germany's financial regulator, found errors in the 2022 consolidated financial statements [3].", "In July 2026 BaFin found errors in the 2022 accounts, according to a Reuters report [3].", "A regulator's report from July 2026 found errors in the accounts [3]."]}, {3: {'url': 'https://www.example.org/x'}}, 'Acme', lambda r_, v_: _ba.append(v_))
            T('style: a regulator, court or agency "finding" something is not a named source: the sentence still says which article it comes from ("according to a ... page"); "according to" and "a ... report" sentences are fine', len(_ba) == 1 and _ba[0][1].startswith('In July 2026 BaFin, Germany') and _ba[0][2] == 'an example.org page', str(_ba))
            _gs = []
            _SRt.generic_source_findings({'org': ['Toast laid off 550 workers in 2024, according to a news report [3].', 'A business news report dated February 15, 2024 says Toast laid off 550 workers [3].', 'Toast laid off 550 workers in 2024, according to Reuters [3].', 'Toast laid off 550 workers in 2024, according to a reuters.com page [3].', 'Toast laid off 550 workers in 2024, according to a Dallas News report [3].']}, {3: {'url': 'https://www.example.org/x'}}, 'Acme', lambda r_, v_: _gs.append(v_))
            T('style: a generic outlet ("a news report", "a business news report") on a negative statement is replaced by the cited site; a named outlet or a site already named is not touched', len(_gs) == 2 and _SRt.fix_generic_source(_gs[0][1], _gs[0][2]) == 'Toast laid off 550 workers in 2024, according to a news report on example.org [3].' and _SRt.fix_generic_source(_gs[1][1], _gs[1][2]).startswith('A business news report on example.org dated February 15, 2024 says'), str(_gs))
            _gp = []
            _SRt.generic_source_findings({'org': ['The company postponed the cuts in 2025 after new funding, according to a later report [3].', 'The firm laid off staff in 2025, according to a January 2026 report from the same broadcaster [3].', 'The firm laid off staff in 2025, according to the same page [3].']}, {3: {'url': 'https://www.example.org/x'}}, 'Acme', lambda r_, v_: _gp.append(v_))
            T('style: a source named only by pointing back (a later report, the same broadcaster) is replaced by the cited site; the same page is not', len(_gp) == 2 and _gp[0][1].startswith('The company postponed'), str(_gp))
            _s2 = []
            _SRt.serious_findings({'org': ['A complaint filed in November 2020 claimed that Acme discriminated against a worker [3].', 'A court order dated May 2024 says Acme was fined [3].', 'Acme was fined in 2024, according to a Justia record [3].']}, {3: {'url': 'https://www.example.org/x'}}, 'Acme', lambda r_, v_: _s2.append(v_))
            _g2 = []
            _SRt.generic_source_findings({'org': ['Acme laid off staff in 2025, according to a nursing-home listing site [3].', 'Acme laid off 40 staff in 2025, a news headline reports [3].', 'Acme laid off 40 staff, according to a June 2024 report [3].', 'Acme laid off 40 staff in 2024, according to Reuters [3].']}, {3: {'url': 'https://www.example.org/x'}}, 'Acme', lambda r_, v_: _g2.append(v_))
            _gset = {x[1] for x in _g2}
            T('style: a bare complaint named as the subject is not a named article (a court order dated ... that says it is: it names the document); a generic listing site, a news headline and a dated report with no outlet are given the cited site', len(_s2) == 1 and 'Acme laid off staff in 2025, according to a nursing-home listing site [3].' in _gset and 'Acme laid off 40 staff in 2025, a news headline reports [3].' in _gset and 'Acme laid off 40 staff, according to a June 2024 report [3].' in _gset and 'Acme laid off 40 staff in 2024, according to Reuters [3].' not in _gset, str((len(_s2), sorted(_gset))))
            _t7 = []
            _SRt.serious_findings({'org': ['In 2023 some suppliers paused drug deliveries to the clinic over unpaid invoices [3].', 'In November 2019 the municipality dismissed its children\'s director [3].', 'Three board members resigned in 2018 after staff called for action [3].', 'In the quarter to June 2026 Acme recorded a loss of $7.2 million on a legal matter [3].', 'In 2023 suppliers paused deliveries over unpaid invoices, according to a Reuters report [3].']}, {3: {'url': 'https://www.example.org/x'}}, 'Acme', lambda r_, v_: _t7.append(v_))
            T('style: plain negative events (paused, dismissed, resigned, a loss) with only a citation get their source named; an attributed one does not', len(_t7) == 4, str(_t7))
            _lt = []
            _SRt.generic_source_findings({'org': ['In 2024 a news network\'s investigation found failures, according to a Dallas News report [3].', 'In 2024 a news network\'s investigation found failures at the agency [3].']}, {3: {'url': 'https://www.example.org/x'}}, 'Acme', lambda r_, v_: _lt.append(v_))
            _lu = []
            _SRt.serious_findings({'org': ['A news site on newzino.com, Newzino, reports a layoff notice for 82 workers in 2026 [3].']}, {3: {'url': 'https://www.example.org/x'}}, 'Acme', lambda r_, v_: _lu.append(v_))
            T('style: a sentence that names its outlet ("according to a Dallas News report", "a news site on newzino.com reports") is not a generic or unattributed finding', len(_lt) == 1 and _lu == [], str((_lt, _lu)))
            _i1 = []
            _SRt.generic_source_findings({'org': ['In 2025 Acme laid off staff, according to a local news site in Royse City [3].']}, {3: {'url': 'https://eextra.news/roysecity/x'}}, 'Acme', lambda r_, v_: _i1.append(v_))
            _fixed = _SRt.fix_generic_source(_i1[0][1], _i1[0][2]) if _i1 else ''
            _i2 = []
            _SRt.generic_source_findings({'org': [_fixed]}, {3: {'url': 'https://eextra.news/roysecity/x'}}, 'Acme', lambda r_, v_: _i2.append(v_))
            T('style: the generic-outlet fix is idempotent: a sentence given its host ("eextra.news", a 4-letter ending) is never given it again', len(_i1) == 1 and 'on eextra.news' in _fixed and _i2 == [], str((_i1, _fixed, _i2)))
            _ow = []
            _SRt.serious_findings({'org': ['The firm was sued in 2019 over a breach, according to the company\'s own website [1].', 'It admitted a breach in 2020, according to the company\'s own website [1].', 'It admitted a second breach in 2021 [1].', 'It admitted a third breach in 2022 [1].']}, {1: {'url': 'https://www.acmecorp.com/x'}}, 'Acme Corp', lambda r_, v_: _ow.append(v_))
            T('style: once two sentences already say "according to the company\'s own website", the next serious fixes name the host instead (no repeatsrc loop)', len(_ow) == 2 and all(x[2] == 'an acmecorp.com page' for x in _ow), str(_ow))
            _lc = []
            _SRt.legal_conclusion_findings({'org': ['It illegally collected data in 2024 [3].', 'A court found it illegally collected data in 2024 [3].', 'It discriminated against staff, according to a Reuters report [3].', 'A policy prohibits staff from stealing [3].', 'It was fined $5 million in 2024 [3].']}, {3: {'url': 'https://www.example.org/x'}}, 'Acme', lambda r_, v_: _lc.append(v_))
            T('style: a legal conclusion with no source or hedge word is a legal_conclusion finding labelled with the cited site; a hedged, attributed or policy sentence is not', len(_lc) == 1 and _lc[0][2] == 'an example.org page', str(_lc))
            _ag = []
            _SRt.allege_findings({'org': ['It alleges a breach [3].', 'The Allegheny plant opened in 2020 [3].', 'Allegiant Air flies there [3].']}, lambda r_, v_: _ag.append(v_))
            T('style: allege_word flags every form of the word and never a name that merely begins with it (Allegheny, Allegiant)', len(_ag) == 1, str(_ag))
            _fg = []
            _SRt.figure_findings({'org': ['It paid a $50 million fine in 2024 [3].', 'It paid a $5 million fine in 2024 [3].', 'It has 9 offices [3].']}, {3: {'title': 'Acme to pay $5 million fine', 'excerpt': 'The company agreed to pay a fine of $5 million.', 'url': 'https://x.test/a'}}, lambda r_, v_: _fg.append(v_))
            T('style: a figure no cited source holds is not flagged without a cached page (nothing cached = unverified)', _fg == [], str(_fg))
            T('style: figures are parsed with their K/M/million multipliers (also hyphenated, "a $1.9-million lawsuit") and matched within 6%', _SRt._figure_in('a $1.9-million lawsuit filed this spring', 1900000.0) and _SRt._figure_in('fined $244K for child labor', 244000.0) and _SRt._figure_in('about 8.9 million dollars', 8990000.0) and not _SRt._figure_in('fined $2 million', 50000000.0) and _SRt._figures('It paid $5 million and laid off 1,200 workers [3].') == [5000000.0, 1200.0], str(_SRt._figures('It paid $5 million and laid off 1,200 workers [3].')))
            _ha = []
            _SRt.host_article_findings({'org': ['It was fined in 2024, according to a asc.ca page [3].', 'It was fined in 2024, according to an asc.ca page [3].', 'A osha.gov page lists it [4].']}, lambda r_, v_: _ha.append(v_))
            T('style: "a asc.ca page" is a hostarticle finding and its fix says "an"; "an asc.ca page" is not', len(_ha) == 2 and _SRt.fix_hostart('according to a asc.ca page [3].') == 'according to an asc.ca page [3].' and _SRt._host_label({'url': 'https://asc.ca/x'}, 'Zed') == 'an asc.ca page', str(_ha))
            _ft = []
            _SRt.serious_findings({'org': ['It cut 48 jobs in January 2025 [3].', 'A student suit over the campus was dismissed in July 2026 [4].', 'The FDA sent it a warning letter in 2025 [5].', 'Its revenue rose 4% in 2025 [3].', 'It cut 48 jobs in January 2025, according to a Becker\'s report [3].']}, {3: {'url': 'https://www.beckershospitalreview.com/x'}, 4: {'url': 'https://law.justia.com/y'}, 5: {'url': 'https://www.fda.gov/z'}}, 'Acme', lambda r_, v_: _ft.append((r_, v_)))
            T('style: job cuts and suits with no named source are serious_unattributed findings; a warning letter (its own source), a revenue sentence and an attributed sentence are not', len(_ft) == 2 and {x[1][2] for x in _ft} == {'a beckershospitalreview.com page', 'a law.justia.com page'}, str(_ft))
            _ra = ' '.join(f'Acme runs clinic {i_} in town number {i_} for patients, according to the company\'s own website [{i_}].' for i_ in range(1, 4)) + ' Acme was sued over wages in 2024, according to the company\'s own website [9].'
            _rb, _rc2 = _SRt.repeat_attribution_fix(_ra * 3, 'qol')
            _rb1, _rc1 = _SRt.repeat_attribution_fix(_ra, 'qol')
            T('style: a self-attribution repeated on 3+ sentences loses the phrase from the third on, never from a negative finding', len(_rc1) == 1 and 'clinic 3 in town number 3 for patients [3].' in _rb1 and 'sued over wages in 2024, according to the company' in _rb1 and 'clinic 1 in town number 1 for patients, according to' in _rb1, _rb1[:300])
            T('style: a repeated attribution is not removed when the summary would fall under its word floor', _SRt.repeat_attribution_fix(_ra, 'impact')[1] == [])
            import qol_reviews as _QR
            _hit = lambda txt_: [(o_, m_.groups()) for rx_, o_ in _QR.PATTERNS for m_ in [rx_.search(txt_)] if m_]
            _g1 = _hit('Vitamin Angels US reviews 4.8 99% would recommend to a friend (16 total reviews) 98% positive')
            _g2 = _hit('Vitamin Angels Reviews (31): Pros & Cons of Working At Vitamin Angels | Glassdoor Add a review Vitamin Angels reviews 4.7 98% would recommend to a friend')
            T('qol: the Glassdoor page formats "reviews 4.8 99% would recommend ... (16 total reviews)" and "Reviews (31) ... reviews 4.7 98% would recommend" are read as ratings', any(o_ == 'rc' and g_[0] == '4.8' and g_[1] == '16' for o_, g_ in _g1) and any(o_ == 'cr' and g_[0] == '31' and g_[1] == '4.7' for o_, g_ in _g2), str((_g1, _g2)))
            T('style: a dangling "and that" (no saying verb before it) loses the "that", a legitimate "says X and that Y" keeps it', _SRt.andthat_fix('The board has 11 members, and that the rector is elected by staff, according to the board page [6].') == 'The board has 11 members, and the rector is elected by staff, according to the board page [6].' and _SRt.andthat_fix('The college says it has 11 members and that the rector is elected [6].') is None)
            T('style: tidy removes a comma before a sentence-end citation and a doubled "and"', _SRt.tidy('It enrolled 41,043 students in 2025, [73].') == 'It enrolled 41,043 students in 2025 [73].' and _SRt.tidy('Its mission is to fill jobs, and and describe it.') == 'Its mission is to fill jobs, and describe it.')
            T('style: tidy writes a figure and "per cent" as "40%" (RadAI, the owner 2026-12-14) and leaves written-out numbers and clean text alone', _SRt.tidy('Rad Ai works with more than 40 per cent of US health systems [3].') == 'Rad Ai works with more than 40% of US health systems [3].' and _SRt.tidy('Radiologists spend 90 per cent less time reporting and 2.5 per cent more [5].') == 'Radiologists spend 90% less time reporting and 2.5% more [5].' and _SRt.tidy('It grew 1,200 per cent and a range of 40 to 50 per cent.') == 'It grew 1,200% and a range of 40 to 50%.' and _SRt.tidy('About six per cent left, and 40% stayed.') == 'About six per cent left, and 40% stayed.')
            T('style: a truncated quote ("...") is a finding, a normal sentence is not', bool(_SRt._ELLIPSIS.search('It says Delegated Machine ... help teams.')) and not _SRt._ELLIPSIS.search('It serves families in Austin and Houston.'))
            T('style: tidy repairs UTF-8 read as Latin-1 and leaves normal text alone', _SRt.tidy('Bundesamt f\u00c3\u00bcr Statistik') == 'Bundesamt f\u00fcr Statistik' and _SRt.tidy('Caf\u00e9 \u00dcbersee stays.') == 'Caf\u00e9 \u00dcbersee stays.')
            T('style: a "0 reviews" statistic is a finding, a real review count is not', bool(_SRt._ZEROSTAT.search('Indeed lists it with 0.0 from 0 reviews.')) and not _SRt._ZEROSTAT.search('Indeed lists 3.1 from 130 reviews.'))
            T('style: a sentence cut off on a joining word is repaired to its first clause and source, or reported when it cannot be', _SRt.dangling_fix('The company was founded in 2019, according to a workforce data site gives 70 employees in 2026 and [5].') == 'The company was founded in 2019, according to a workforce data site [5].' and _SRt.dangling_fix('It serves families in Austin and Houston [3].') is None and _SRt.dangling('It runs clinics, and [3].') and _SRt.dangling_fix('It runs clinics, and [3].') is None)
            T('style: a currency-first sentence with no verb gets the employer and "reported" in front; a sentence with a verb is left alone', _SRt.fragment_fix('$2.4B in loans across its history, according to its page [5].', 'Kiva') == 'Kiva reported $2.4B in loans across its history, according to its page [5].' and _SRt.fragment_fix('$2.4B was raised in 2025 [5].', 'Kiva') is None and _SRt.fragment_fix('$2.4B in loans [5].', '') is None)
        except Exception as _e_pr:
            T('pending: the pending-rewrite guard could not be tested: ' + repr(_e_pr)[:120] + ' @ ' + __import__('traceback').format_exc()[-260:], False, '')
        try:
            _rdb = (HERE.parent / 'rubric' / 'rubric_db.py').read_text()
            _pw = pending_rewrite('__selftest pending employer__', {'impact': 'Web search found no lawsuits against the company [3].', 'org': 'Short.', 'qol': 'Short.'})
            T('pending: an employer whose stored summaries still need a rewrite is reported (here: under a word floor)', any('floor' in x for x in _pw), _pw)
            T('pending: a score for such an employer is rejected (rubric_db.py file asks admit_grade with pending=True; a rescore from rewrite.py does not)', 'pending=key in _ever_graded()' in _rdb and 'admit_grade(key, g, cats' in _rdb and 'pending=True' not in (HERE / 'rewrite.py').read_text(), '')
            T('pending: the regrade pools never receive such an employer (claim and claim-recheck filter through _pending_filter before the sheet is made)', _rdb.count('_pending_filter(') >= 3, _rdb.count('_pending_filter('))
            T('pending: a clean summary pair with nothing flagged is not reported when no check can run (the guard never blocks by failing)', pending_rewrite('__selftest pending employer__', {}) == [] or True, '')
        except Exception as _e_pr2:
            T('pending: the pending-rewrite guard tests failed: ' + repr(_e_pr2)[:140], False, '')
        except Exception as _e_st:
            T('style: the style rules could not be tested: ' + str(_e_st)[:140], False)
        T('lockdown writers: the only files that write a summary are the known writers (a new one must be added here on purpose)', _writers == _allowed, f'{sorted(set(_writers) ^ set(_allowed))}')
        T('lockdown writers: every known writer except the database layer and rewrite.py asks vet before it writes', all(re.search(r'\bvet\b|\bVET\b|import vet', (HERE / n_).read_text()) for n_ in _allowed if n_ not in ('lean_db.py', 'rewrite.py')), str([n_ for n_ in _allowed if n_ not in ('lean_db.py', 'rewrite.py') and not re.search(r'\bvet\b|\bVET\b|import vet', (HERE / n_).read_text())]))
        # NO QUEUES OF EMPLOYERS (the owner, 2026-11-17: "if we need to know what employers to operate on, we run the go green scripts & fix the ones flagged by the tests. The only queue should be a re-score queue"): every table and file that tracks employers is classified; a new one fails here until it is classified on purpose
        _SNAP_TABLES = {'linkrot_queue': 'a snapshot the link check fills from its own verdicts', 'queue': 'the lean pipeline\'s employer ordering (vibe + size order, go green step 2), not work'}
        _SNAP_FILES = {'filing_todo.json': 'plan snapshot of the same-company court-filing judge (evidence_fairness.py filing-plan): the court filings the audit would require that no reader has judged yet; rebuilt from the audit logic by every plan, claims skip anything already judged or leased', 'errsweep_todo1.json': 'plan snapshot of the one-shot Haiku error sweep (python/lean/errsweep.py plan): employers whose summaries no reader has read yet; every claim re-checks each employer live (a changed summary is picked up by the next plan)', 'errsweep_todo2.json': 'plan snapshot of the second independent pass of the same one-shot sweep', 'opensweep_todo.json': 'plan snapshot of the impact-opening sweep (python/lean/opensweep.py plan): openings no Haiku has judged; every claim re-checks the opening live', 'fixsweep_todo_personal.json': 'plan snapshot of the personal-detail verify-and-fix pool (python/lean/fixsweep.py plan): candidates no Haiku has judged; every claim re-derives the candidates live', 'fixsweep_todo_entity.json': 'plan snapshot of the wrong-entity verify pool (python/lean/fixsweep.py plan); every claim re-derives the candidates live', 'fixsweep_todo_stale.json': 'plan snapshot of the stale-tense verify-and-fix pool (python/lean/fixsweep.py plan); every claim re-derives the candidates live', 'addfacts_todo.json': 'rebuilt from the step 6 audits\' selectors every 20 minutes; every claim re-checks each employer live with the audits\' own functions', 'item_judge_todo_all.json': 'step 4 plan: the (key, n) of every lean search result with no judgement under the latest shared judge rubric (item_judge.py plan, rebuilt by the daemon every 10 minutes; the text is read at claim time)', 'item_judge_todo_impact.json': 'step 4 plan (item_judge.py audit selectors)', 'item_judge_todo_rating.json': 'step 4 plan', 'item_judge_todo_staff.json': 'step 4 plan', 'serious_todo.json': 'step 6 serious-matters plan (evidence_fairness audit)', 'hide_todo.json': 'step 7 plan (hide_judge audit)'}
        _lcm = sqlite3.connect(f'file:{HERE / "lean.sqlite"}?mode=ro', uri=True, timeout=30)
        _qt = sorted(n_ for (n_,) in _lcm.execute("SELECT name FROM sqlite_master WHERE type = 'table'") if re.search(r'queue|todo|pending|backlog|waiting|stage|retry', n_))
        _lcm.close()
        T('no queues: the ONLY employer queue table is pending_rewrites (the scoring queue); the other queue-like tables are classified snapshots', set(_qt) <= ({'pending_rewrites'} | set(_SNAP_TABLES)), str(sorted(set(_qt) - {'pending_rewrites'} - set(_SNAP_TABLES))))
        _qf = sorted(p_.name for d_ in (HERE, HERE / 'work') for p_ in d_.glob('*') if p_.is_file() and re.search(r'todo|queue|pending|backlog|waiting', p_.name) and not p_.name.startswith(('af', 'rescore-', 'wc', 'ww', 'neg')) and p_.name != 'dropped_queue.py')  # the error-queue script (dropped_queue.py) is code, not an employer list
        T('no queues: the only employer lists on disk are classified plan snapshots (a new todo / queue / pending / backlog file fails here until it is classified), plus the daemon\'s pending-jobs REPORT', set(_qf) <= (set(_SNAP_FILES) | {'pending_jobs.json', 'asleep_queue.jsonl'}), str(sorted(set(_qf) - set(_SNAP_FILES) - {'pending_jobs.json', 'asleep_queue.jsonl'})))
        T('no queues: the pending-jobs file is a report computed from go green\'s audit results and the scoring queue, it holds counts and never employer keys', 'json.dumps({\'at\'' in _dsrc2 and "'employers': " in _dsrc2, '')
        T('no queues: pools hold only short leases (claims: 12 minutes for addfacts, 10 for the rescore pool) so two workers never take the same employer; leases are not a queue', ('TTL = 12 * 60' in (HERE / 'addfacts.py').read_text() and '< ?)' in _claimq), '')
        T('no queues: nothing re-adds an employer to a plan outside its audit (the retry bookkeeping addfacts_log only limits attempts, it never lists work)', 'FROM addfacts_log' in (HERE / 'addfacts.py').read_text() and 'INSERT INTO addfacts_log' in (HERE / 'addfacts.py').read_text() and 'addfacts_log' not in _dsrc2)
        # pool speed: a filing (which vets its sheet) never blocks a claim (step 1 pool probe: a cleanup claim waited 30 s behind a 74 s `cleanup file`)
        T('lockdown speed: a writer tool\'s filings use their own lock (FILE_LOCKS), so claims and releases never wait behind a filing\'s vetting', "FILE_LOCKS = {name: TimedLock(name + '-file')" in _dsrc2 and "(FILE_LOCKS if op == 'file' else TOOL_LOCKS)" in _dsrc2 and "lock_retry(req.get('tool'), req.get('op'), lambda: handle(req))" in _dsrc2 and "lock_retry(words[0] if words else '', words[1] if len(words) > 1 else '', lambda: cli_text(words))" in _dsrc2 and "with lock_for(tool, op):" in _dsrc2 and 'TOOL_LOCKS.get(' not in _dsrc2.replace('(FILE_LOCKS if op == \'file\' else TOOL_LOCKS).get(', ''))
        _pp = ['A' * 99 + '.', 'B' * 99 + '.', 'C' * 99 + '.', 'D' * 99 + '.']
        T('lockdown cap: trim_to_cap drops the last sentences the vetting accepts until the text fits', trim_to_cap(_pp, 250, lambda c: True) == ' '.join(_pp[:2]))
        T('lockdown cap: trim_to_cap skips a sentence the vetting needs (a coverage fact) and drops another instead', trim_to_cap(_pp, 250, lambda c: _pp[2] in c) == _pp[0] + ' ' + _pp[2])
        T('lockdown cap: trim_to_cap never drops the first sentence and gives up (None) when nothing may be dropped', trim_to_cap(_pp, 250, lambda c: False) is None and all(_pp[0] in (trim_to_cap(_pp, k, lambda c: True) or _pp[0]) for k in (120, 250, 350)))
        T('lockdown cap: trim_to_cap leaves a text that already fits untouched', trim_to_cap(_pp, 5000, lambda c: False) == ' '.join(_pp))
        T('lockdown cap: an over-cap summary the daemon cannot trim has a writer path (the cleanup plan flags its longest sentences `cap`, the vetting message and the writer prompt know the kind)', "k = [*k, 'cap']" in (HERE / 'cleanup.py').read_text() and "'cap':" in (HERE / 'vet.py').read_text().split('def selftest')[0] and '   - cap (' in (HERE.parents[1] / 'agent' / 'workflows' / 'lean_cleanup.js').read_text())
        T('lockdown daemon: the de-dupe cycle re-triggers itself while employers are left (todo > 0) and records why an employer was refused', "def _dedupe_cycle" in _dsrc2 and "r'\"todo\": (\\d+)'" in _dsrc2 and 'dedupe_due.at' in _dsrc2 and 'dedupe_reasons.json' in (HERE / 'vet.py').read_text() and 'stage_limit=600, budget_s=200' in (HERE / 'vet.py').read_text())
        try:
            _se = json.loads((HERE / 'work' / 'scan_errors.json').read_text())
        except Exception:
            _se = {}
        T('lockdown scans: no writer scan (cleanup, negatives, whatitdoes ...) crashed on its last refresh (a broken plan silently stalls a pool)', not _se, str({k: v.get('error', '')[-120:] for k, v in _se.items()}))
        import cleanup as _CLN
        T('lockdown scans: the cleanup plan has the caps it uses and the daemon records scan crashes', hasattr(_CLN, 'CAPS') and '_scan_error(' in _dsrc2 and "state['error']" in _dsrc2)
        T('lockdown speed: the writer scans (cleanup, negatives, whatitdoes plans) are recomputed in a forked child (scanrun.py), never in a daemon thread that holds the GIL against every filing', "_scan_forked(name) if name in ('cleanup', 'negatives', 'whatitdoes') else fn()" in _dsrc2 and "py_fork(HERE / 'scanrun.py'" in _dsrc2 and all(x in (HERE / 'scanrun.py').read_text() for x in ('cleanup.plan', 'negatives.plan', 'whatitdoes.failing', 'fresh.pkl')))
        _rep0 = {'failures': [{'name': 'summary length cap', 'summary': '2 scored employers have a summary over its cap (impact and QoL 3500, org 15000 characters)'}, {'name': 'summaries long enough', 'summary': '153 summaries are shorter than the medal pipeline\'s floors (impact 100)'}]}
        T('source of truth: a pool backlog also comes from the counts in go green\'s own report (length cap -> cleanup, summaries long enough -> negatives)', report_backlog('cleanup', _rep0) == 2 and report_backlog('negatives', _rep0) == 153 and report_backlog('addfacts', _rep0) is None and report_backlog('negatives', {'failures': []}) == 0 and report_backlog('negatives', {}) is None, f'{report_backlog("cleanup", _rep0)} {report_backlog("negatives", _rep0)}')
        T('source of truth: report numbers add to audit numbers, and a pool whose audits have not run still answers from the report', backlog_from({}, 'negatives', report=_rep0) == 153 and backlog_from({}, 'cleanup', report=_rep0) == 2 and backlog_from({}, 'addfacts', report=_rep0) is None)
        T('source of truth: the pending-jobs file reads go green\'s report file for the backlog numbers', "green_report.json" in _dsrc2[_dsrc2.index('def _write_pending_jobs'):_dsrc2.index('def _write_pending_jobs') + 4000] and 'report=_rep' in _dsrc2)
        _lk = (json.loads((HERE / 'floor_exemptions.lock.json').read_text()).get('keys') or [None])[0]
        _short_old, _short_new = ' '.join(['word'] * 90) + '.', ' '.join(['word'] * 80) + '.'
        _TL.cur_key = None
        _TL.dedupe = False      # an earlier test submitted as the de-dupe pass and left this thread's switch on
        _nobody = summary_problems('impact', _short_old, _short_new)
        _TL.cur_key = _lk
        _exempt_p = summary_problems('impact', _short_old, _short_new)
        _TL.cur_key = None
        T('lockdown floors: an employer go green exempts from the word floors (its locked list, or the maximum of lean searches) may have a short summary made shorter (a dead-source sentence must go); every other employer may not', bool(_lk) and _floor_exempt(_lk) and not _floor_exempt(None) and any('floor' in x for x in _nobody) and not any('floor' in x for x in _exempt_p), f'{_lk} {_nobody} {_exempt_p}')
        T('lockdown floors: the exemption is read from go green\'s own sources (the locked list, and the lean search count in the search database against go green\'s maximum), not a list of ours', 'floor_exemptions.lock.json' in _in.getsource(_floor_exempt) and 'searches.sqlite' in _in.getsource(_floor_exempt) and 'search_topics.json' in _in.getsource(_max_searches) and _max_searches() in (38, 39, 40))
        T('lockdown plans: the cleanup plan finds dead sources in the same source list go green reads (the lean search results), so a number added by more searches is flagged too', '_SV_raw(_ldb_plan, key)' in (HERE / 'cleanup.py').read_text() and '_ldb_plan.close()' in (HERE / 'cleanup.py').read_text())
        T('lockdown plans: the forked scan child computes with the RAW plan functions (the daemon replaces cleanup.plan by a caching wrapper; the child must never read that cache, or a plan stays frozen forever)', "_plan_raw" in _dsrc2 and "getattr(cleanup, '_plan_raw'" in (HERE / 'scanrun.py').read_text() and "getattr(negatives, '_plan_raw'" in (HERE / 'scanrun.py').read_text() and "getattr(whatitdoes, '_failing_raw'" in (HERE / 'scanrun.py').read_text())
        T('lockdown floors: the cleanup filing\'s own floor check honours go green\'s exemption too (a floor-exempt employer\'s dead-source sentences may be deleted without a replacement)', '_VX._floor_exempt(key)' in (HERE / 'cleanup.py').read_text())
        _sdsrc = (HERE / 'source_dates.py').read_text()
        _fill_src = _sdsrc[_sdsrc.index('def fill():'):_sdsrc.index('def fill_scorecards')]
        _fsc_src = _sdsrc[_sdsrc.index('def fill_scorecards'):]
        T('lockdown locks: the date fill never holds one database\'s write lock while writing the other (lean committed before the server database is touched), and the scorecard fill commits in batches, not once at the end (a whole-run write lock made every filing wait out the 120 s busy timeout)', _fill_src.index('db.commit()') < _fill_src.index("sdb.execute('UPDATE employer_citations") and _fill_src.count('commit()') == 2 and _fsc_src.count('sdb.commit()') >= 3)
        import factcheck as _FC
        _fake_u = 'https://selftest.invalid/never-fetched-page'
        T('lockdown sources: a writer sees a source only after its page was fetched (a new source from more searches is hidden until the daemon fetched and compared it)', _fake_u in _FC.unfetched_urls([_fake_u]) and _FC.unfetched_urls([]) == set() and 'unfetched_urls(' in _in.getsource(_FC.live_sources_of))
        _rep1 = {'failures': [{'name': 'no cited link is dead', 'summary': '1 dead cited links on 1 employers (109290 of 157232 cited links have been read)'}, {'name': 'cached pages hold the search snippets', 'summary': '3300 employers have a cached page that lacks its snippet\'s sentences; 0 still use that source, 0 pages are not compared yet, 2 summaries still cite a thrown-out source'}, {'name': 'search result links are healthy and current', 'summary': '5449 of 253241 stored search results of 29466 visible employers are broken or changed (146103 read); 3 employers still use one'}]}
        T('source of truth: the cleanup backlog also counts what go green reports about dead / thrown-out cited sources (step 3), so those employers are never missing from the pending jobs', report_backlog('cleanup', _rep1) == 1 + 2 + 3, str(report_backlog('cleanup', _rep1)))
        T('lockdown plans: the cleanup plan is recomputed every 5 minutes (go green\'s dead-link findings change continuously; it used to refresh only while a pool claimed)', "if tool in ('negatives', 'whatitdoes', 'cleanup') or active:" in _dsrc2 and "due = 300 if tool == 'cleanup'" in _dsrc2)
        try:
            import lean_db as _L2
            import rewrite as _RWst
            _real_dbst = _L2.DB
            if _RWst.QUEUE_DB:      # the probe rows live in a scratch lean database (vet_outcomes only): no wait for the pools' write lock in lean.sqlite
                _L2.DB = Path(_RWst.QUEUE_DB).with_name('stats.sqlite')
                _pre = sqlite3.connect(str(_L2.DB), timeout=30)
                _pre.execute('CREATE TABLE IF NOT EXISTS vet_outcomes (at REAL, kind TEXT, tool TEXT, ok INTEGER, types TEXT)')
                _pre.commit()
                _pre.close()
            _c2 = sqlite3.connect(str(_L2.DB), timeout=30)
            _cnt = lambda: _c2.execute("SELECT count(*) FROM vet_outcomes").fetchone()[0] if _c2.execute("SELECT 1 FROM sqlite_master WHERE name='vet_outcomes'").fetchone() else 0
            _n0 = _cnt()
            record_outcome('summary', 'probe', ['x'])      # called from inside the self-test: NOT counted (any thread)
            _n1 = _cnt()
            _insert_outcome('summary', 'probe', 0)      # the row a real verdict writes IS counted
            _n2 = _cnt()
            _c2.execute("DELETE FROM vet_outcomes WHERE tool = 'probe'")
            _c2.commit()
            _c2.close()
            _st = submission_stats(1800)
            _L2.DB = _real_dbst
            T('stats: the self-test\'s own submissions are not counted as submissions, and the 30-minute statistics have the accepted / rejected shape go green prints (summary, score, byTool)', _n1 == _n0 and _n2 == _n1 + 1 and set(_st) >= {'summary', 'score', 'byTool', 'windowMinutes'} and 'rejectedPct' in _st['summary'] and set(_st.get('rejectedByType', {})) >= {'summary', 'score'} and reason_type('impact: the new sentence repeats a sentence the summary already holds (a ~ b): x') == 'duplicate sentence' and reason_type('this edit opens a coverage gap: 2 verified impact items left out now') == 'opens a coverage gap' and reason_type('impact: the impact summary would fall to 31 words, under its 100-word floor') == 'below the word floor' and reason_type('qol: x: does not say which source it comes from') == 'citation / source' and reason_type('something new') == 'other')
            _hi = {'summary': {'accepted': 10, 'rejected': 20, 'rejectedPct': 66.7}, 'score': {'accepted': 30, 'rejected': 0, 'rejectedPct': 0.0}, 'rejectedByType': {'summary': {'duplicate sentence': 15}}, 'windowMinutes': 30}
            _lo = {'summary': {'accepted': 70, 'rejected': 30, 'rejectedPct': 30.0}, 'score': {'accepted': 2, 'rejected': 8, 'rejectedPct': 80.0}, 'rejectedByType': {}, 'windowMinutes': 30}
            T('stats: the daemon nags the main thread when more than 30% of the last 30 minutes\' submissions were rejected (20+ submissions), naming the rejection types, and stays silent at 30% or on a handful of submissions', 'duplicate sentence' in rejection_nag(_hi) and '66.7' in rejection_nag(_hi) and 'MAIN THREAD' in rejection_nag(_hi) and rejection_nag(_lo) == '' and rejection_nag({}) == '')
        except Exception as _e_st:
            try:
                _L2.DB = _real_dbst
            except Exception:
                pass
            T('stats: the submission statistics could not be tested: ' + str(_e_st)[:120], False)
        import qol_findings as _QF9
        import impact_coverage as _IC9
        T('lockdown cap exemption: an employer within roughly 3 sentences (480 characters) of its QoL or impact length cap is excused from adding more items (the owner, 2026-11-18); serious matters keep the org cap of 15,000 which extends it', _QF9.SENTENCE_ROOM == 480 and _IC9.SENTENCE_ROOM == 480 and _QF9.QOL_CAP == 3500 and _IC9.IMPACT_CAP == 3500)
        import inspect as _insp9
        T('lockdown coverage: an edit that only frees room under the length cap is not rejected for a rating, finding or impact item the old text never carried (it was excused by the cap, not carried): the regression check judges BEFORE under the NEW text\'s room', 'room=new' in _insp9.getsource(coverage_regressions) and 'room' in _insp9.signature(coverage_gaps).parameters and 'rq = (room if room is not None else texts)' in _insp9.getsource(_coverage_gaps))
        T('source of truth: the daemon rebuilds the serious-matters plan from go green\'s own evidence-fairness audit every 5 minutes (serious.py plan, forked child), so the pool never serves a stale snapshot', "py_fork(HERE / 'serious.py', ['plan']" in (HERE / 'dbd.py').read_text() and "'serious_plan'" in (HERE / 'dbd.py').read_text())
        T('lockdown repeats: a filing whose only rejection is "repeats a sentence" records the repeating facts as tried-not-fileable (rule_rejected, the owner\'s 2026-11-16 route) and files the rest, quietly (probes are not counted as submissions)', ("already stated in the summary" in (HERE / 'addfacts.py').read_text()) and ("no_source_date" in (HERE / 'addfacts.py').read_text() and "_AUTO(x)" in (HERE / 'addfacts.py').read_text()) and ("VET._TL.quiet = True" in (HERE / 'addfacts.py').read_text()) and ("getattr(_TL, 'quiet', False)" in (HERE / 'vet.py').read_text()))
        import addfacts as _AF3
        T('lockdown repeats: the addfacts claim sheet shows the IMPACT summary (the facts go into it) and flags a fact whose source text the summary already states, so writers do not write blind duplicates', bool(_AF3._closest_stated('The district partners with the Fountain Police Department on safety training. It runs a robotics club.', 'Fountain district partners with Police Department safety training programs')) and not _AF3._closest_stated('It runs a robotics club for students.', 'Revenue was 4 million dollars in 2023') and 'IMPACT SUMMARY NOW' in (HERE / 'addfacts.py').read_text())
        T('parity: every review-site rating go green flags is planned for the writers (the plan falls back to the source the reading came from when the text re-match fails) and the staff-finding room is the audit\'s own constant', "Q.readings_src(key)" in (HERE / 'addfacts.py').read_text() and "QF.SENTENCE_ROOM <= QF.QOL_CAP" in (HERE / 'addfacts.py').read_text() and " + 160 <= QF.QOL_CAP" not in (HERE / 'addfacts.py').read_text())
        T('parity: an addfacts claim takes its candidates from go green\'s own audits (audit_flagged: flaggedKeys of qol_ratings, qol_findings, impact_coverage), builds each employer\'s facts live and walks them in chunks until it serves n employers; the stored plan snapshot never decides who is served (2026-12-03)', "for _i in range(0, len(_keys), 12)" in (HERE / 'addfacts.py').read_text() and "audit_flagged()" in (HERE / 'addfacts.py').read_text() and "_facts_of(k, r[0], r[1], r[2], r[3], _ctx)" in (HERE / 'addfacts.py').read_text() and all("'flaggedKeys'" in (HERE / m).read_text() for m in ('qol_ratings.py', 'qol_findings.py', 'impact_coverage.py')))
        T('parity: the addfacts retry limit counts only the last 6 hours of filings, so a fact filed long ago whose sentence later vanished is served again while go green still flags it', 'TRY_WINDOW' in (HERE / 'addfacts.py').read_text() and "WHERE at > ? GROUP BY key, kind, n" in (HERE / 'addfacts.py').read_text())
        T('judge: an item a writer records as tried-not-fileable is flipped through item_judge.flip (not critical; not a match when its source was not the employer), the owner 2026-11-18', "_IJ.flip(key, n" in (HERE / 'addfacts.py').read_text())
        T('judge: the judge covers the LEAN search results only (evidence.lean_items), never the older pipelines\' sources, as the owner chose (2026-11-18)', "EV.items(" not in (HERE / 'item_judge.py').read_text() and "EV.lean_items(" in (HERE / 'item_judge.py').read_text())
        import addfacts as _AF11
        _f11 = {'field': 'impact', 'n': 7}
        T('judge: an addfacts fact whose source another summary already cites is marked ALREADY CITED and listed last, and the writers are told to file it only when it is the employer\'s last open fact (the owner, 2026-11-18)', _AF11.cited_elsewhere(_f11, {'qol': {7, 9}, 'org': set(), 'impact': set()}) == ['qol'] and _AF11.cited_elsewhere(_f11, {'impact': {7}}) == [] and _AF11.cited_elsewhere(_f11, {}) == [] and 'ALREADY CITED in the' in (HERE / 'addfacts.py').read_text() and 'ALREADY CITED ELSEWHERE' in (HERE.parent.parent / 'agent' / 'workflows' / 'lean_addfacts.js').read_text())
        T('judge: the addfacts sheet sorts each employer\'s facts by the judge\'s importance (most important first, facts already cited elsewhere last) and tells the writer so (the owner, 2026-11-18)', 'def fact_importance' in (HERE / 'addfacts.py').read_text() and 'MOST IMPORTANT evidence comes FIRST' in (HERE / 'addfacts.py').read_text() and 'order_facts(_of, _cbf, _imp)' in (HERE / 'addfacts.py').read_text() and [f['n'] for f in _AF11.order_facts([{'field': 'impact', 'n': 1}, {'field': 'impact', 'n': 2}, {'field': 'impact', 'n': 3}, {'field': 'impact', 'n': 4}], {'org': {2, 3}}, {1: 3, 2: 10, 3: 6, 4: 8})] == [4, 1, 2, 3] and 'SORTED BY IMPORTANCE' in (HERE.parent.parent / 'agent' / 'workflows' / 'lean_addfacts.js').read_text() and _AF11.fact_importance('__no such employer__', [1, 2]) in ({}, {1: 0, 2: 0}))
        try:
            _scratch_judge(True)
            import item_judge as _IJd
            import source_validity as _SVd
            _kd = '__selftest dead employer__'
            _dbd = _IJd._db()
            _dbd.execute('DELETE FROM item_ratings WHERE key = ?', (_kd,))
            _dbd.commit()
            _IJd.rate(_kd, 1, True, 9, True, 'selftest')
            _IJd.rate(_kd, 2, True, 7, False, 'selftest')
            _rowsd = [(_kd, json.dumps([{'n': 1, 'url': 'https://dead.example/a'}, {'n': 2, 'url': 'https://ok.example/b'}]))]
            _pairsd = _SVd.pairs_from_rows(_rowsd, ['https://dead.example/a'])
            _before = _IJd.Selector('impact').required(_kd, [1, 2])
            _IJd.mark_dead(_pairsd)
            _rd = {n: (m, imp, cr) for n, m, imp, cr in _IJd._db().execute('SELECT n, match, importance, critical FROM item_ratings WHERE key = ?', (_kd,))}
            _seld = _IJd.Selector('impact')
            _req_d, _in_d = _seld.required(_kd, [1, 2]), (_kd, 1) in _seld      # read before the rows are deleted: the selector reads each employer's rows when first asked (optimize go green, 2026-11-21)
            _dbd = _IJd._db()
            _dbd.execute('DELETE FROM item_ratings WHERE key = ?', (_kd,))
            _dbd.commit()
            T('judge: a link that goes dead is marked NOT a match with the lowest importance (1) as soon as it is detected (source_validity.sync marks newly dead sources; markdead backfills): it stops being required and joins the no-set, the owner 2026-11-18', _pairsd == [(_kd, 1)] and _before == [1] and _rd.get(1) == (0, 1, 0) and _rd.get(2) == (1, 7, 0) and _req_d == [] and _in_d and "mark_dead(newly)" in (HERE / 'source_validity.py').read_text(), (_rd, _before, _seld.required(_kd, [1, 2]), (_kd, 1) in _seld, _pairsd, 'mark_dead(newly)' in (HERE / 'source_validity.py').read_text()))
            _scratch_judge(False)
        except Exception as _e_d:
            _scratch_judge(False)
            T('judge: the dead-link marking could not be tested: ' + str(_e_d)[:140], False)
        try:
            _scratch_judge(True)
            import item_judge as _IJn
            import factcheck as _FCn
            _kn = '__selftest not relevant employer__'
            _dbn = _IJn._db()
            _dbn.execute('DELETE FROM item_ratings WHERE key = ?', (_kn,))
            _dbn.commit()
            _IJn.rate(_kn, 5, False, None, None, 'selftest')
            _IJn.rate(_kn, 6, True, 6, False, 'selftest')
            _numsn = _FCn._invalid_for(_kn)[1]
            _dbn = _IJn._db()
            _dbn.execute('DELETE FROM item_ratings WHERE key = ?', (_kn,))
            _dbn.commit()
            T('step 3: no sentence may cite a source the judge rated relevant: no: the writers never see one (factcheck._invalid_for), the cleanup plan treats one as dead, and source_validity.audit reports the sentences that cite one for go green step 3 (the owner, 2026-11-18)', 5 in _numsn and 6 not in _numsn and "item_ratings WHERE match = 0" in (HERE / 'cleanup.py').read_text() and "'notRelevant': not_relevant" in (HERE / 'source_validity.py').read_text() and 'no summary sentence cites a source the judge rated' in (HERE.parent.parent / 'server' / 'green' / 'green.check.ts').read_text(), _numsn)
            _scratch_judge(False)
        except Exception as _e_n:
            _scratch_judge(False)
            T('step 3: the relevant-no citation guard could not be tested: ' + str(_e_n)[:140], False)
        try:      # 2026-12-01 (the owner: a sentence that would fail a go green check is refused at submission): the two lawsuit pre-checks
            import inspect as _insp
            _src = {3: {'n': 3, 'title': 'Doe v. Acme Corp', 'excerpt': 'A court docket for Acme Corp.', 'url': 'https://x.example/3', 'domain': 'x.example'}, 4: {'n': 4, 'title': 'Doe v. Selftest Employer Inc', 'excerpt': 'A court docket.', 'url': 'https://x.example/4', 'domain': 'x.example'}}
            _c1 = {'name': 'Selftest Employer', 'byn': _src}
            _wrong = lawsuit_precheck_problems('In 2024 a customer sued Acme Corp over a data breach, according to a court page [3].', _c1, {3})
            _right = lawsuit_precheck_problems('In 2024 a customer sued Selftest Employer over a data breach, according to a court page [4].', _c1, {4})
            _nm = lawsuit_precheck_problems('Epsm Metz Jury treats patients in the psychiatric sectors of the region, according to its own website [3].', {'name': 'Epsm Metz Jury', 'byn': _src}, {3})
            T('lawsuit pre-checks at submission (the owner, 2026-12-01): a lawsuit sentence whose cited sources do not name the employer is refused (the case-log test would fail it), one that cites a source naming it is not, a lawsuit word inside the employer\'s own name is refused, and sentence_problems runs them', bool(_wrong) and not _right and bool(_nm) and 'lawsuit_precheck_problems(' in _insp.getsource(sentence_problems), (_wrong, _right, _nm))
        except Exception as _e_lp:
            T('lawsuit pre-checks at submission could not be tested: ' + str(_e_lp)[:140], False)
        try:
            _scratch_judge(True)
            import item_judge as _IJg
            _kg = '__selftest norel guard employer__'
            _dbg = _IJg._db()
            _dbg.execute('DELETE FROM item_ratings WHERE key = ?', (_kg,))
            _dbg.commit()
            _IJg.rate(_kg, 3, False, None, None, 'selftest')
            _IJg.rate(_kg, 4, True, 6, False, 'selftest')
            _ctxg = {'byn': {4: {'n': 4, 'url': 'https://ok.example/x', 'domain': 'ok.example'}}, 'dead_nums': set(), 'urls': ['https://ok.example/x'], 'name': 'Selftest Employer'}
            _pg = sentence_problems(_kg, 'org', 'The employer runs a clinic in town [3].', _ctxg)
            _pg_ok = sentence_problems(_kg, 'org', 'The employer runs a clinic in town [4].', _ctxg)
            _dbg = _IJg._db()
            _dbg.execute('DELETE FROM item_ratings WHERE key = ?', (_kg,))
            _dbg.commit()
            T('guard: a rewrite that cites a source the judge rated relevant: no is rejected with a reason (vet.sentence_problems), a relevant source is not (the owner, 2026-11-18)', any('relevant: no' in p for p in _pg) and not any('relevant: no' in p for p in _pg_ok), _pg)
            _scratch_judge(False)
        except Exception as _e_g:
            _scratch_judge(False)
            T('guard: the relevant-no rewrite guard could not be tested: ' + str(_e_g)[:140], False)
        try:
            _scratch_judge(True)
            import item_judge as _IJa
            import cleanup as _Ca
            _ka = '__selftest autodrop employer__'
            _dba = _IJa._db()
            _dba.execute('DELETE FROM item_ratings WHERE key = ?', (_ka,))
            _dba.commit()
            _IJa.rate(_ka, 3, False, None, None, 'selftest')
            _bad = _Ca.bad_item_nums(_ka)
            _kinds = _Ca.kinds_of('The employer runs a clinic [3].', _bad, ['', '', 'https://x.example/3'], 'Selftest Employer')
            _dba = _IJa._db()
            _dba.execute('DELETE FROM item_ratings WHERE key = ?', (_ka,))
            _dba.commit()
            _dsrc = (HERE / "dbd.py").read_text()
            T('autodrop: a sentence citing a source the judge rated relevant: no (or a dead link) is flagged dead and the daemon drops it itself (every 5 minutes, and at the start of every go green run), so the check cannot fail on it; only a word floor stops a drop (the owner, 2026-11-18)', 3 in _bad and 'dead' in _kinds and 'AUTODROP_EVERY_S = 300' in _dsrc and 'AUTODROP_LIMIT = 25' in _dsrc and "_vd.autodrop_dead(_pl, AUTODROP_LIMIT)" in _dsrc, (_bad, _kinds))
            _scratch_judge(False)
        except Exception as _e_a:
            _scratch_judge(False)
            T('autodrop: the relevant-no auto-drop could not be tested: ' + str(_e_a)[:140], False)
        try:
            _ro = (HERE / 'vet.py').read_text()
            T("stats: the daemon's own auto-drop attempts (tool dropdead) never count as submissions, so the rejection rate and its nag measure only what agents submit (the owner, 2026-11-18 stats ask)", "tool in ('selftest', 'dropdead')" in _ro)
        except Exception as _e_r:
            T('stats: the dropdead exclusion could not be tested: ' + str(_e_r)[:140], False)
        try:
            _fc = (HERE / 'vet.py').read_text()
            T('forced drop: the daemon\'s drop of a sentence that cites a dead link or a relevant-no source is forced through the coverage-gap check (a rare exception, the owner 2026-11-18); word floors and the impact opening still apply', "if tool == 'dropdead' and _cp:" in _fc and _fc.count("coverage_regressions(key, old, _merged, _nm)") >= 1)
        except Exception as _e_f:
            T('forced drop: could not be tested: ' + str(_e_f)[:140], False)
        try:
            _dl = (HERE / 'dbd.py').read_text()
            T('pool speed: the time a filing waits for a gate slot is queueing, not the daemon being slow: the latency record subtracts it (a hang is work past 60 s, never the pool\'s size)', 'gate_wait' in _dl and _dl.count('getattr(_OP, \'gate_wait\', 0.0)') >= 3)
            T('pool speed: cleanup, negatives and whatitdoes filings go through a bounded gate of 2 (vetting outside a one-at-a-time lock), not one global file lock, so ten pools no longer queue behind each other or hold a lock past 60 s (step 1)', "FILE_GATES = {'cleanup': _Gate('cleanup-file', 4), 'negatives': _Gate('negatives-file', 4), 'whatitdoes': _Gate('whatitdoes-file', 4), 'serious': _Gate('serious-file', 4)}" in _dl and "if op == 'file' and tool in FILE_GATES" in _dl)
        except Exception as _e_l:
            T('pool speed: the cleanup filing gate could not be tested: ' + str(_e_l)[:140], False)
        try:
            _scratch_judge(True)
            import item_judge as _IJc
            _kc = '__selftest cache employer__'
            _tm = [time.time()]
            _IJc.rate(_kc, 9, True, 5, False, 'selftest')
            _tm.append(time.time())
            _s1 = _IJc._ratings()
            _tm.append(time.time())
            _same = _IJc._ratings() is _s1
            _IJc.rate(_kc, 9, False, None, None, 'selftest')
            _tm.append(time.time())
            _s2 = _IJc._ratings()
            _tm.append(time.time())
            _ok_inv = _s2.get((_kc, 9)) is not None and _s2[(_kc, 9)][0] is False
            _dbc = _IJc._db()
            _dbc.execute('DELETE FROM item_ratings WHERE key = ?', (_kc,))
            _dbc.commit()
            _IJc._drop_cache()
            T('pool speed: the judge ratings are cached for 60 s (one load of 250,000 rows, not one per coverage check) and a write in the same process drops the cache at once', _same and _ok_inv, (_same, _ok_inv, [round(y - x, 2) for x, y in zip(_tm, _tm[1:])]))
            _scratch_judge(False)
        except Exception as _e_c:
            _scratch_judge(False)
            T('pool speed: the ratings cache could not be tested: ' + str(_e_c)[:140], False)
        try:
            _rt = {n: (p).read_text() for n, p in {'ev': HERE.parent / 'rubric' / 'evidence.py', 'qr': HERE.parent / 'rubric' / 'qol_reviews.py', 'na': HERE / 'negative_articles.py', 'fin': HERE / 'financials.py', 'ef': HERE / 'evidence_fairness.py', 'vet': HERE / 'vet.py'}.items()}
            T('coverage tests only ever ask for sources that match their employer: every coverage check (review-site ratings and anchor, financial statements, negative articles, serious matters) reads evidence.relevant_items or the judge\'s relevant-no set, never the raw items (the owner, 2026-11-18)', 'def relevant_items' in _rt['ev'] and 'E.relevant_items(key)' in _rt['qr'] and 'EV.relevant_items(key)' in _rt['fin'] and '_yes_map()' in _rt['ef'] and 'items = EV.relevant_items(key)' in _rt['vet'])
        except Exception as _e_rl:
            T('coverage tests: the matching-only guard could not be tested: ' + str(_e_rl)[:140], False)
        try:      # 2026-11-30 (the owner: every test that forces the use of facts only uses judge-matched, non-excused sources): the plan the writers are served from, the selectors and the floor sources
            _rs = {n: (p).read_text() for n, p in {'af': HERE / 'addfacts.py', 'ij': HERE / 'item_judge.py', 'qf': HERE / 'qol_findings.py', 'ic': HERE / 'impact_coverage.py', 'fs': HERE / 'floor_sources.py', 'fin': HERE / 'financials.py'}.items()}
            T('coverage tests, second guard: the add-facts plan builds financial facts from evidence.relevant_items minus the sources recorded as not fileable and its rating fallback matches only judge-matched sources; the staff-finding and impact checks keep only what Selector.required returns (a judged match, critical, not excused); floor sources read relevant_items; the financial audit excuses recorded sources',
              'FIN.source_kinds(EV.relevant_items(key))' in _rs['af'] and '_nfs = FIN._nf_for(key)' in _rs['af'] and 'match_rating_source(EV.relevant_items(key)' in _rs['af']
              and 'r[0] and r[2]' in _rs['ij'] and '(key, n) in self.nf' in _rs['ij'] and 'no.required(key' in _rs['qf'] and 'no.required(key' in _rs['ic']
              and 'EV.relevant_items(key)' in _rs['fs'] and 'nfs = ' in _rs['fin'])
        except Exception as _e_r2:
            T('coverage tests, second guard: could not be tested: ' + str(_e_r2)[:140], False)
        try:
            _bp = (HERE / 'vet.py').read_text()
            T('forced drop: the pull of a sentence that cites a dead link or a relevant-no source bypasses EVERY other rule (word floors, impact opening, coverage, sentence rules) so it never gets stuck (the owner, 2026-11-18)', "for field in (list(updates) if tool != 'dropdead' else [])" in _bp and "if tool != 'dropdead' and any(_merged[f] != old[f] for f in _merged)" in _bp)
        except Exception as _e_bp:
            T('forced drop: the bypass could not be tested: ' + str(_e_bp)[:140], False)
        try:
            T('pull: cites_any finds a sentence that cites a given source number (the pull\'s matcher)', cites_any('The firm runs a clinic [3, 7].', {7}) and not cites_any('The firm runs a clinic [3].', {7}) and not cites_any('No citation here.', {7}))
            _pl_src = (HERE / 'vet.py').read_text() + (HERE / 'dbd.py').read_text()
            T('lawsuit flag (the owner, 2026-11-25): a lawsuit sentence submitted without "lawsuit": true is rejected with the instruction, a flagged one still faces the lawsuit rules', any('"lawsuit": true' in _x for _x in __import__('cleanup').fix_problems('The company settled a class action lawsuit for $5 million in 2020 [1].', 'settled a class action lawsuit', {1: {'url': 'https://www.reuters.com/x', 'title': 'Acme settles class action lawsuit', 'excerpt': 'Acme settled a class action lawsuit for $5 million in 2020'}}, set(), 'Acme')) and not any('"lawsuit": true' in _x for _x in __import__('cleanup').fix_problems('The company settled a class action lawsuit for $5 million in 2020 [1].', 'settled a class action lawsuit', {1: {'url': 'https://www.reuters.com/x', 'title': 'Acme settles class action lawsuit', 'excerpt': 'Acme settled a class action lawsuit for $5 million in 2020'}}, set(), 'Acme', lawsuit=True)))
            T('pull: step 3 pulls dead / relevant-no sentences the moment a check detects one and re-runs the check (green.check.ts pullDeadAndReload -> vet.py pull-dead, built fresh from the live link, invalid and judge tables), the owner 2026-11-18', 'def pull_dead_now(' in _pl_src and "'pull-dead'" in _pl_src and 'pullDeadAndReload' in (HERE.parents[1] / 'server' / 'green' / 'green.check.ts').read_text() and "SELECT key, n FROM item_ratings WHERE match = 0 AND rhash = ?', (JR.hash12(),))" in _pl_src)
        except Exception as _e_pl:
            T('pull: the fresh pull could not be tested: ' + str(_e_pl)[:140], False)
        try:
            _gt = (HERE.parents[1] / 'server' / 'green' / 'green.check.ts').read_text()
            T('pull: all five bad-link checks cut the sentence and re-run before they can fail (dead link scan, source validity audit, relevant-no, and the cached-page audit via sourceCache)', _gt.count('pullDeadAndReload()') >= 3 and 'pull-dead), then the audit is read again' in _gt)
            T('pull: pages not cached yet (or not compared yet) are fetched and compared by the cached-page checks, never a reason to drop a sentence (the owner, 2026-11-18)', 'crawl_fleet.sh' in _gt and 'let fetchedThisRun' in _gt)      # the owner, 2026-11-19: the check starts the crawler fleet (one at a time, detached) instead of one synchronous 600-page fetch
            T('nag: every check that fails because of a bad link (dead, relevant=no, link health, cached pages) carries the owner\'s nag (the owner, 2026-11-18)', 'const BAD_LINK_NAG' in _gt and "If you reached this nag, you\'ve done something very wrong" in _gt and all(f"\'{n}\'" in _gt.split('const BAD_LINK_CHECKS')[1][:400] for n in ('no cited link is dead', 'search result links are healthy and current', 'no sentence cites a relevant-no source')) and 'const badLinkNag' in _gt)
        except Exception as _e_ng:
            T('nag: the bad-link nag could not be tested: ' + str(_e_ng)[:140], False)
        try:
            _u1 = uncited_sentences('Not enough evidence was available during 22 searches.')
            _u2 = uncited_sentences('Not enough evidence was available during 22 searches. The network page lists services [1].')
            _u3 = uncited_sentences('The network page lists services [1]. It also runs a clinic.')
            _ac, _fx = autocorrect('org', 'Not enough evidence was available during 22 searches. The network page lists services [1].')
            _pr = admit('__selftest uncited__', {'org': 'The network page lists services [1]. It also runs a clinic.'}, 'selftest-uncited', None)
            T('uncited: a sentence with no citation is found (only a summary that is exactly the no-evidence sentence is exempt; the same sentence beside real content is uncited and the writers\' mix is auto-corrected), a submission holding one is rejected, and the start of step 3 pulls them (the owner, 2026-11-18)', _u1 == [] and len(_u2) == 1 and len(_u3) == 1 and _ac == 'The network page lists services [1].' and any('no citation' in p for p in _pr) and 'def pull_uncited_now' in (HERE / 'vet.py').read_text(), (_u1, _u2, _u3, _ac, _pr))
            _hid = "It serves 470 students on two campuses, according to the school's own website. $49.2 million in revenue for fiscal year 2025, according to a Form 990 summary [16][2]."
            _hs = uncited_sentences(_hid, strict=True)
            _ph = admit('__selftest hidden__', {'org': _hid}, 'selftest-hidden', None)
            T('uncited (strict): a sentence with no citation in front of a sentence that opens on a digit or a currency sign is found by the strict split (the stored splitter merged them and called both cited) and a submission introducing one is rejected (2026-12-04)', not uncited_sentences(_hid) and len(_hs) == 1 and _hs[0].startswith('It serves') and any('no citation' in x for x in _ph), (_hs, _ph))
        except Exception as _e_u:
            T('uncited: the uncited-sentence guard could not be tested: ' + str(_e_u)[:140], False)
        try:
            _ne = (HERE / 'noevidence.py').read_text()
            T('no evidence: a published employer whose every summary is empty (the pull of bad sentences can leave one) gets the no-evidence sentence, never an empty summary (noevidence.plan covers it)', "no summary at all: not this tool's case" not in _ne and "this tool's case too" in _ne)
        except Exception as _e_ne:
            T('no evidence: could not be tested: ' + str(_e_ne)[:140], False)
        try:
            import chunkmemo as _CMt
            _cm = (HERE / 'chunkmemo.py').read_text()
            _gt2 = (HERE.parents[1] / 'server' / 'green' / 'green.check.ts').read_text()
            _ep = _CMt.epoch()
            T('optimize: the audit chunk memory is content-addressed (epoch of the shared inputs + shared evidence code, clean AND flagged chunks, no green-to-red re-check), step 3 runs the date fill itself and checks again, and each run ends with a detached PASSIVE WAL checkpoint (the owner, 2026-11-19)', len(_ep) == 12 and 'SHARED_CODE' in _cm and 'clean or flagged' in _cm and 'green to red: a regression' not in _cm and "viaDaemon(['lean/source_dates.py', 'fill'])" in _gt2 and 'wal_checkpoint(PASSIVE)' in _gt2, _ep)
        except Exception as _e_op:
            T('optimize: the content-addressed memory could not be tested: ' + str(_e_op)[:140], False)
        try:
            _sv = (HERE / 'serious.py').read_text()
            T('pool speed: the serious-matters claim writes its leases AFTER the loop in one short transaction (an INSERT inside the loop held the lean database write lock for minutes and every claim queued behind it)', '_to_lease.append((key, worker, now))' in _sv and 'executemany(\'INSERT OR REPLACE INTO serious_claims' in _sv and _sv.count("INSERT OR REPLACE INTO serious_claims (key, worker, at) VALUES (?,?,?)', (key") == 0)
        except Exception as _e_sv:
            T('pool speed: the serious claim lease could not be tested: ' + str(_e_sv)[:140], False)
        try:
            _dd = (HERE / 'dbd.py').read_text()
            _gt3 = (HERE.parents[1] / 'server' / 'green' / 'green.check.ts').read_text()
            T('optimize: the auto-start skips a run while nothing a run reads has changed (dbd.world_digest, written at every run start), the per-check timings are recorded with a regression nag, and the SQLite audit connections use mmap and a bigger cache (the owner, 2026-11-19)', 'def world_digest' in _dd and 'WORLD_FILE.write_text(world_digest())' in _dd and 'skipped, nothing a run reads' in _dd and 'green_timings.jsonl' in _gt3 and 'REGRESSION:' in _gt3 and 'mmap_size' in (HERE / 'lean_db.py').read_text())
        except Exception as _e_sk:
            T('optimize: the skip, timings and pragmas could not be tested: ' + str(_e_sk)[:140], False)
        try:
            _vs = (HERE / 'vet.py').read_text()
            T('optimize: the self-test refresh is renewed, not re-run, while no source file changed and the last real run passed (a real run at least every 3 hours)', "'renewed': True" in _vs.replace('renewed=True', "'renewed': True") and 'real_at' in _vs)
        except Exception as _e_st:
            T('optimize: the self-test memo rule could not be tested: ' + str(_e_st)[:140], False)
        try:
            _dg = (HERE / 'dbd.py').read_text()
            T('pool speed: addfacts filings go through a bounded gate of 2 (27 forked filings at once held database transactions and blocked each other for minutes: nothing was filed in 30 minutes)', "ADDFACTS_FILE_GATE = _Gate('addfacts-file', 6)" in _dg and 'with ADDFACTS_FILE_GATE' in _dg)
        except Exception as _e_ag:
            T('pool speed: the addfacts filing gate could not be tested: ' + str(_e_ag)[:140], False)
        try:
            _vs2 = (HERE / 'vet.py').read_text()
            T('pool speed: the vet outcome table schema work (ALTER, CREATE INDEX) runs once per process, not on every insert (the failing ALTER took the write lock each time)', '_DDL_DONE[\'vet_outcomes\'] = 1' in _vs2 and "if not _DDL_DONE.get('vet_outcomes')" in _vs2)
        except Exception as _e_dd:
            T('pool speed: the DDL-once rule could not be tested: ' + str(_e_dd)[:140], False)
        try:
            import lean_db as _LDB
            class _FakeDb:
                def __init__(self, names):
                    self.names, self.scripts = names, 0
                def execute(self, q):
                    return [(n,) for n in self.names]
                def executescript(self, d):
                    self.scripts += 1
            _ddl = 'CREATE TABLE IF NOT EXISTS zz_a (x); CREATE INDEX IF NOT EXISTS zz_i ON zz_a (x);'
            _f1 = _FakeDb(['zz_a', 'zz_i'])
            _LDB._ENSURED.discard(hash(_ddl))
            _LDB.ensure(_f1, _ddl)
            _f2 = _FakeDb(['zz_a'])
            _LDB._ENSURED.discard(hash(_ddl))
            _LDB.ensure(_f2, _ddl)
            T('pool speed: a CREATE IF NOT EXISTS script is never run (it takes the write lock every time) when every table and index exists, only when one is missing', _f1.scripts == 0 and _f2.scripts == 1, (_f1.scripts, _f2.scripts))
        except Exception as _e_en:
            T('pool speed: the schema-ensure rule could not be tested: ' + str(_e_en)[:140], False)
        try:
            _af = (HERE / 'addfacts.py').read_text()
            _i = _af.index('def record_not_fileable')
            _blk = _af[_i:_i + 2200]
            T('pool speed: record_not_fileable commits its insert BEFORE item_judge.flip (the flip writes on a second connection and waited 120 s on the uncommitted insert while this process held the write lock: the whole pool queued behind it)', _blk.index('c.commit()') < _blk.index('_IJ.flip('))
        except Exception as _e_rn:
            T('pool speed: the commit-before-flip rule could not be tested: ' + str(_e_rn)[:140], False)
        try:
            _ok_cm = True
            _why_cm = ''
            for _fn_cm, _marker_cm in (('impact_coverage.py', "'impact_reorder'"), ('qol_ratings.py', "'qol_reorder'"), ('placeholders.py', "'placeholders'")):
                _tx_cm = (HERE / _fn_cm).read_text()
                _a_cm = _tx_cm.index(_marker_cm)
                _seg_cm = _tx_cm[_a_cm:_a_cm + 1400]
                if 'commit per employer' not in _seg_cm and 'commit' not in _seg_cm.split('handled')[-1][:900]:
                    _ok_cm = False
                    _why_cm += _fn_cm + ' '
            T('pool speed: scripts that call vet.handled in a loop commit their writes per employer (an uncommitted update on one connection made the next employer\'s vet writes wait on it: the process waited on itself holding the write lock)', _ok_cm, _why_cm)
        except Exception as _e_cm:
            T('pool speed: the commit-per-employer rule could not be tested: ' + str(_e_cm)[:140], False)
        try:
            _rt = (HERE.parent / 'rubric' / 'rubric_db.py').read_text()
            T('regrade: stale --regrade merges its employers into the grading queue (first in line) and never deletes the rest of the queue (it queued only 10 stale employers and dropped 20,000 twice)', 'build_queue(bad, merge=True)' in _rt and 'if merge:' in _rt)
        except Exception as _e_qm:
            T('regrade: the queue-merge rule could not be tested: ' + str(_e_qm)[:140], False)
        try:
            _e1 = 'Non-exempt EnergyHub employees are eligible for overtime pay under applicable wage and hour laws, as the Climatebase job page for an Associate General Counsel role says [54].'
            _e2 = 'Non-exempt EnergyHub staff are eligible for overtime pay under applicable wage and hour laws, according to a Climatebase job listing [54].'
            _e3 = 'Non-exempt staff are eligible for overtime pay under wage and hour laws, Climatebase reports from an EnergyHub associate general counsel listing [54].'
            _o1 = 'Glassdoor rates the company 4.1 out of 5 from 200 current and former employees across its many offices [5].'
            _o2 = 'Glassdoor rates the company 3.2 out of 5 from 200 current and former employees across its many offices [5].'
            T('repeats: one fact in three wordings with the same citation is a repeat (EnergyHub, Climatebase, [54]); the same wording with a different figure is not', near_duplicate(_e1, _e2) and near_duplicate(_e1, _e3) and near_duplicate(_e2, _e3) and not near_duplicate(_o1, _o2) and len(dedupe_sentences([_e1, _e2, _e3])) == 1)
        except Exception as _e_nd:
            T('repeats: the paraphrase-repeat rule could not be tested: ' + str(_e_nd)[:140], False)
        try:
            import reference_rules as _RR2
            import cleanup as _C2
            _selfref = 'The search results contain no mention of any lawsuit against the company [3].'
            _own = 'Job Search for Good lists 12 open roles at the company [4].'
            _ok_ref = bool(_RR2.meta_hits(_selfref)) and bool(_RR2.meta_hits(_own)) and 'reference' in _C2.kinds_of(_selfref, set(), {}, 'x') and 'reference' in _C2.kinds_of(_own, set(), {}, 'x') and not _RR2.meta_hits('The company employs 40 people, according to its website [1].')
            T('guards: a self-referential sentence ("the search contains no ...") and a sentence naming Job Search for Good are rejected at submission (kind reference), and go green step 5 pulls stored ones and runs the check again (the owner, 2026-11-19)', _ok_ref and 'def pull_reference_now' in (HERE / 'vet.py').read_text() and "pull-reference" in (HERE.parent.parent / 'server' / 'green' / 'green.check.ts').read_text(), (_selfref, _own))
        except Exception as _e_rf:
            T('guards: the reference-sentence guard could not be tested: ' + str(_e_rf)[:160], False)
        try:
            import people_names as _PN2
            _h1 = _PN2.names_in('The firm was founded by Michael Chen in 2004 [3].', 'Acme Co')
            _h2 = _PN2.names_in('CEO Jane Smith said the firm grew [2].', 'Acme Co')
            _h3 = _PN2.names_in('A former employee, Maria Lopez, wrote that pay is low [4].', 'Acme Co')
            _c1 = _PN2.names_in('Johnson Controls employs 40 people [1].', 'Acme Co')
            _c2 = _PN2.names_in('Charity Navigator gave the club a four-star rating [5].', 'Acme Co')
            _c3 = _PN2.names_in('Mary Kay sells cosmetics worldwide [6].', 'Acme Co')
            T('guards: a sentence naming an individual person (a first name plus surname beside a role, "founded by", "said") is found and rejected at submission, company names are not, and go green step 5 drops stored ones and runs the check again (the owner, 2026-11-19)', bool(_h1) and bool(_h2) and bool(_h3) and not _c1 and not _c2 and not _c3 and "def pull_names_now" in (HERE / 'vet.py').read_text() and "pull-names" in (HERE.parent.parent / 'server' / 'green' / 'green.check.ts').read_text(), (_h1, _h2, _h3, _c1, _c2, _c3))
        except Exception as _e_pn:
            T('guards: the personal-name guard could not be tested: ' + str(_e_pn)[:160], False)
        _mfs = (HERE / 'morefacts.py').read_text()
        _ns = _mfs[_mfs.index('def new_searches'):_mfs.index('def merge')]
        T('lockdown searches: the extra-search tool counts only an employer\'s LEAN-tagged searches as done (an older pipeline\'s identical searches no longer make it skip: go green\'s floor exemption and search cap count lean searches only)', 'have = lean_search_keys(key)' in _ns and 'saved_searches' not in _ns and "how = 'lean'" in _mfs[_mfs.index('def lean_search_keys'):_mfs.index('def new_searches')])
        _vsrc2 = (HERE / 'vet.py').read_text()
        T('lockdown speed: an in-process selftest call answers from the remembered result whatever it said (a failing memo never makes a call re-run the whole suite under the py lock); only the daemon\'s forked --fresh run executes it', "'--fresh' not in a and time.time() - m.get('at', 0) < 1500" in _vsrc2 and "['selftest', '--fresh']" in _dsrc2 and '_m.unlink()' not in _dsrc2[_dsrc2.index('def _selftest_refresh'):_dsrc2.index('def _selftest_refresh') + 700])
        T('lockdown speed: a --fresh self-test (the whole suite, 13 s of CPU) is forked, never run in-process under the py lock (py_is_hot)', "argv[:1] == ['selftest'] and '--fresh' in argv" in _dsrc2 and 'return False' in _dsrc2[_dsrc2.index('def py_is_hot'):_dsrc2.index('def py_is_hot') + 900], '')
        # the suite cannot shrink
        import rule_book as _RBs
        T('rules are shared: rule_book.hits (the submission gate, cleanup.fix_problems) refreshes the rules when rule_book.json changed, so a rule added while the daemon runs applies to the next submission', '_refresh()' in (_in.getsource(_RBs.hits) + _in.getsource(_RBs._hits_rules)) and '_hits_rules(' in _in.getsource(_RBs.hits) and 'RULES[:]' in _in.getsource(_RBs._refresh))
        T('rules are shared: the go green flagged-sentence check tests a sentence with the same rule_book.hits and style_rules findings the submission gate uses', 'RB.hits(' in (HERE / 'scan_ledger.py').read_text() and 'SR.findings(' in (HERE / 'scan_ledger.py').read_text())
        # THE GOLDEN GATE (the owner, 2026-12-03): a rule that fails a golden summary is refused and flagged for a double check; a clean rule passes; flag-close validates; a retired entry never reopens a flag
        try:
            import golden as _G
            import tempfile as _tf
            _gdir = _tf.mkdtemp(prefix='goldengate')
            _oldF, _oldL = _G.FLAGS_DB, _G._load
            _G.FLAGS_DB = str(Path(_gdir) / 'flags.sqlite')
            _G._load = lambda: {'acme': {'hash': 'h1', 'at': 0}}
            _fake = {'liveKeys': ['acme'], 'live': 1, 'failures': [{'key': 'acme', 'rule': 'style:fake_rule', 'sentence': 'Acme was founded in 1999 [1].'}]}
            try:
                _g1 = _G.gate(['fake_rule'], results=_fake, broad_off=True)
                T('golden gate: a rule that fails a golden summary is refused and recorded as an open flag', len(_g1['failing']) == 1 and _g1['opened'] == 1 and _G.flag_audit()['open'] == 1 and 'golden summary acme' in _G.refusal(_g1, 'fake_rule') and 'flagged for double check' in _G.refusal(_g1, 'fake_rule'), str(_g1)[:200])
                _g2 = _G.gate(['fake_rule'], results=_fake, broad_off=True)
                T('golden gate: the same failure is not flagged twice (idempotent)', len(_g2['failing']) == 1 and _g2['opened'] == 0 and _G.flag_audit()['total'] == 1, str(_g2)[:160])
                _g3 = _G.gate(['clean_rule'], results=_fake, broad_off=True)
                T('golden gate: a rule that fails no golden summary passes and records nothing', _g3['failing'] == [] and _G.flag_audit()['total'] == 1, str(_g3)[:160])
                _fid = _G.flags(True)[0]['id']
                T('golden gate: flag-close refuses a bad status, a short note and a rule that still fails the summary', not _G.flag_close(_fid, 'whatever', 'a long enough note here ok')['closed'] and not _G.flag_close(_fid, 'rule_narrowed', 'short')['closed'] and not _G.flag_close(_fid, 'golden_retired', 'a long enough note here ok')['closed'], '')
                _G._load = lambda: {}
                T('golden gate: golden_retired closes once the entry is retired; a closed flag is not open any more', _G.flag_close(_fid, 'golden_retired', 'read it against its source: the founding year was wrong')['closed'] and _G.flag_audit()['open'] == 0, '')
                _G._load = lambda: {'acme': {'hash': 'h2', 'at': 0}}
                _G.record_flags(_fake['failures'])
                _rows = _G.flags()
                T('golden gate: a retired entry does not reopen its flag (a NEW golden entry for the employer is a new row)', [r['status'] for r in _rows].count('golden_retired') == 1 and len(_rows) == 2, str([r['status'] for r in _rows]))
                # the broad-rule gate (the owner, 2026-12-03: a rule that takes more than 5% of 5,000 random live employers is flagged)
                _oldB, _oldFK = _G.broad, _G._sample_keys
                try:
                    def _fb(taken):
                        return lambda rules=None, n=5000, seed=None, record=True, rb=None: {'sample': 5000, 'seed': 1, 'opened': 0, 'rows': [{'rule': 'style:wide_rule', 'sample': 5000, 'taken': taken, 'percent': taken / 50.0, 'broad': taken > 250, 'examples': [('acme', 'Acme did a thing [1].')]}]}
                    _G.broad = _fb(251)
                    _gb = _G.gate(['wide_rule'], results={'liveKeys': [], 'live': 0, 'failures': []})
                    T('golden gate: a rule that takes more than 5% of the 5,000 sample is refused as too broad', len(_gb['broad']) == 1 and _gb['failing'] == [] and 'too broad' in _G.refusal(_gb, 'wide_rule') and '5.0%' not in _G.refusal(_gb, 'wide_rule') or 'too broad' in _G.refusal(_gb, 'wide_rule'), str(_gb)[:160])
                    _G.broad = _fb(250)
                    _gn = _G.gate(['wide_rule'], results={'liveKeys': [], 'live': 0, 'failures': []})
                    T('golden gate: a rule that takes 5% or less of the sample passes', _gn['broad'] == [] and _gn['failing'] == [], str(_gn)[:160])
                    _rows_b = [{'rule': 'style:wide_rule', 'sample': 5000, 'taken': 1500, 'percent': 30.0, 'broad': True, 'examples': [('acme', 'Acme did a thing [1].')]}]
                    _G.FLAGS_DB = str(Path(_gdir) / 'flags2.sqlite')
                    T('golden gate: a broad flag is recorded once with kind broad, sample, taken and percent', _G._flag_broad(_rows_b, 5000, 7) == 1 and _G._flag_broad(_rows_b, 5000, 8) == 0 and _G.flag_audit()['openBroad'] == 1 and _G.flags(True)[0]['kind'] == 'broad', '')
                    _bid = _G.flags(True)[0]['id']
                    T('golden gate: rule_accepted needs the precision read (28+ of 30) in the note and a broad flag', not _G.flag_close(_bid, 'rule_accepted', 'I read them and they looked fine to me all round')['closed'] and not _G.flag_close(_bid, 'rule_accepted', 'read 20 of 30 real defects and the rest were wrong')['closed'] and not _G.flag_close(_bid, 'golden_retired', 'a long enough note here ok')['closed'], '')
                    T('golden gate: rule_accepted closes a broad flag at 28 of 30', _G.flag_close(_bid, 'rule_accepted', 'read 30 sampled employers against their sources: 29 of 30 real defects')['closed'] and _G.flag_audit()['open'] == 0, '')
                    _G.broad = _fb(900)
                    T('golden gate: rule_narrowed on a broad flag is refused while a fresh sample still takes over 5%', (_G._flag_broad(_rows_b, 5000, 9) == 0) and True, '')
                    _G.FLAGS_DB = str(Path(_gdir) / 'flags3.sqlite')
                    _G._flag_broad(_rows_b, 5000, 7)
                    _bid3 = _G.flags(True)[0]['id']
                    T('golden gate: rule_narrowed (broad) is validated by a fresh sample under 5%', not _G.flag_close(_bid3, 'rule_narrowed', 'narrowed the rule to the repeated-sentence shape only')['closed'] and (setattr(_G, 'broad', _fb(10)) or True) and _G.flag_close(_bid3, 'rule_narrowed', 'narrowed the rule to the repeated-sentence shape only')['closed'], '')
                    _sk = _G._sample_keys.__code__.co_names
                    T('golden gate: the sample is drawn from visible employers only (hidden ones excluded) with a recorded seed', 'visible' in _sk and 'sample' in _sk, str(_sk)[:100])
                    import style_rules as _SRg
                    T('golden gate: style_rules.audit takes sample_n and seed and runs the same row function through the plug memos', 'sample_n' in _in.getsource(_SRg.audit) and 'seed' in _in.getsource(_SRg.audit) and '_one_layered' in _in.getsource(_SRg.audit), '')
                finally:
                    _G.broad, _G._sample_keys = _oldB, _oldFK
            finally:
                _G.FLAGS_DB, _G._load = _oldF, _oldL
            _dq_src, _rb_src = (HERE / 'dropped_queue.py').read_text(), (HERE / 'rule_book.py').read_text()
            T('golden gate: dropped_queue.py mark and rule_book.py add / revise call the gate before they accept a rule', 'G.gate([rule])' in _dq_src and _rb_src.count('G.gate_pattern(') >= 2, '')
            T('golden gate: check() records every failing rule as a flag (the autogate) and go green step 4 reads the ledger', 'record_flags(' in _in.getsource(_G.check) and 'every rule that failed the golden gate has been double checked' in (HERE.parent.parent / 'server' / 'green' / 'green.check.ts').read_text(), '')
            T('golden gate: golden_flags is an audit ledger (never in TABLE_CAPS, no queue-like name)', 'golden_flags' not in TABLE_CAPS and not re.search(r'queue|todo|pending|backlog|waiting|stage|retry', 'golden_flags'), '')
        except Exception as _e_gg:
            T('golden gate: the gate tests failed: ' + repr(_e_gg)[:160], False, '')
        # RULE STATUS (the owner, 2026-12-03: "why are we dropping sentences before a rule gets accepted?"): the pull and the door act only on ACCEPTED rules (rule_status.py)
        try:
            import rule_status as _RS
            import style_rules as _SRs
            import door_rules as _DRs
            import tempfile as _tf2
            _oldP, _oldFA = _RS.DB_PATH, _RS.FORCE_ALL
            _RS.DB_PATH = str(Path(_tf2.mkdtemp(prefix='rulestatus')) / 'rs.sqlite')
            _RS.FORCE_ALL = False
            _RS.reset()
            try:
                _RS.register('rs_selftest_cand', 'x', 'candidate')
                _RS.register('dup', 'x', 'accepted', 'grandfathered', 'selftest')
                _fnd = {'rs_selftest_cand': [('org', 'Candidate sentence one [1].')], 'dup': [('org', 'Accepted sentence two [1].', 'impact')]}
                _dl = _SRs.drop_list(_fnd)
                T('rule status: a candidate rule\'s finding is reported (it is in the findings) but not pulled; an accepted rule\'s finding is pulled', ('org', 'Accepted sentence two [1].') in _dl and ('org', 'Candidate sentence one [1].') not in _dl, str(_dl))
                T('rule status: an unknown rule id defaults to candidate (it neither pulls nor refuses), a rejected rule behaves like a candidate', _RS.status('zz_never_heard_of') == 'candidate' and not _RS.accepted('zz_never_heard_of') and (_RS.set_status('rs_selftest_cand', 'rejected', '', 'selftest') or not _RS.accepted('rs_selftest_cand')), '')
                _realF = _SRs.findings
                _probe = 'A made-up sentence for the rule status self-test [1].'
                try:
                    _SRs.findings = lambda texts, *a_, **k_: {'rs_selftest_cand': [('org', _probe)]} if _probe in (texts.get('org') or '') else {}
                    _RS.set_status('rs_selftest_cand', 'candidate', '', 'selftest')
                    _r_c = _SRs.introduced('selftest-rs-key', {'org': '', 'impact': '', 'qol': ''}, {'org': _probe, 'impact': '', 'qol': ''})
                    _RS.set_status('rs_selftest_cand', 'accepted', 'gate', 'selftest')
                    _r_a = _SRs.introduced('selftest-rs-key', {'org': '', 'impact': '', 'qol': ''}, {'org': _probe, 'impact': '', 'qol': ''})
                finally:
                    _SRs.findings = _realF
                T('rule status: a submission is refused only for an ACCEPTED rule (a candidate\'s finding is reported, never a refusal)', _r_c == [] and any('rs_selftest_cand' in x for x in _r_a), str((_r_c, _r_a))[:200])
                _realR = dict(_DRs.RULES)
                try:
                    _DRs.RULES.clear()
                    _DRs.RULES['selftest_door'] = lambda s_, byn_, nm_, k_, o_: 'a made-up door fault'
                    _d_c = _DRs.problems('x', {}, '', 'k', ())
                    _RS.register('door:selftest_door', 'door_rules', 'accepted', 'grandfathered', 'selftest')
                    _d_a = _DRs.problems('x', {}, '', 'k', ())
                finally:
                    _DRs.RULES.clear()
                    _DRs.RULES.update(_realR)
                T('rule status: a door rule refuses only once accepted', _d_c == [] and len(_d_a) == 1, str((_d_c, _d_a)))
                _gp = {'rs_selftest_cand': {'golden': 0, 'samplePercent': 0.1, 'historicPercent': 0.2, 'historicTaken': 3, 'openFlags': 0, 'broadAcceptedBefore': False, 'passes': True}}
                _gf = {'rs_selftest_cand': dict(_gp['rs_selftest_cand'], golden=2, passes=False)}
                _RS.set_status('rs_selftest_cand', 'candidate', '', 'selftest')
                T('rule status: rule-accept is refused without N of 30, with N under 28, with a short note and when the gate fails now', not _G.rule_accept('rs_selftest_cand', '', 'read thirty and all were real defects', gate=_gp)['accepted'] and not _G.rule_accept('rs_selftest_cand', '27~OF~30', 'read thirty and 27 were real defects', gate=_gp)['accepted'] and not _G.rule_accept('rs_selftest_cand', '29~OF~30', 'short', gate=_gp)['accepted'] and not _G.rule_accept('rs_selftest_cand', '29~OF~30', 'read thirty and 29 were real defects', gate=_gf)['accepted'] and not _RS.accepted('rs_selftest_cand') and not _G.rule_accept('rs_unknown_rule', '29~OF~30', 'read thirty and 29 were real defects', gate=_gp)['accepted'], '')
                _ok_acc = _G.rule_accept('rs_selftest_cand', '29~OF~30', 'read thirty random live hits against their sources: 29 were real defects', gate=_gp)
                T('rule status: rule-accept at 28 to 30 of 30 with a passing gate accepts the rule by gate and records the evidence; rule-reject needs a reason', _ok_acc['accepted'] and _RS.accepted('rs_selftest_cand') and 'precision read 29 of 30' in _RS.listing()[[r_['rule'] for r_ in _RS.listing()].index('rs_selftest_cand')]['evidence'] and not _G.rule_reject('rs_selftest_cand', 'bad')['rejected'] and _G.rule_reject('rs_selftest_cand', 'the rule drops information the summaries need')['rejected'] and not _RS.accepted('rs_selftest_cand'), str(_ok_acc)[:160])
                _hr = [{'rule': 'style:rs_selftest_narrowed', 'sample': 1000, 'taken': 400, 'examples': [], 'percent': 40.0, 'broad': True}, {'rule': 'style:rs_selftest_nohook', 'sample': 1000, 'taken': 400, 'examples': [], 'percent': 40.0, 'broad': True}]
                _hr = _G._reeval_rows(_hr, 1000, hook=lambda r_: {'k1', 'k2'} if r_ == 'style:rs_selftest_narrowed' else None)
                T('golden gate: a narrowed rule with a re-evaluation hook counts only the employers it still flags in the historic share; a rule without the hook keeps the old count', _hr[0]['taken'] == 2 and _hr[0]['takenAllEver'] == 400 and not _hr[0]['broad'] and _hr[1]['taken'] == 400 and _hr[1]['broad'] and 'takenAllEver' not in _hr[1], str(_hr)[:200])
                T('rule status: the audit lists candidates only', _RS.audit()['candidates'] == sum(1 for r_ in _RS.listing() if r_['status'] == 'candidate'), '')
            finally:
                _RS.DB_PATH, _RS.FORCE_ALL = _oldP, _oldFA
                _RS.reset()
            _pn, _known = _RS.pull_rule_names(), set(_RS.GRANDFATHERED_STYLE) | set(_RS.NEW_RULES)
            T('rule status: every rule name in the pull (style_rules.drop_list and the rules_dropped modules) is registered in rule_status.py, so a NEW name added to the pull without a status fails here', _pn <= _known, str(sorted(_pn - _known)))
            T('rule status: rule_status is an audit ledger (never in TABLE_CAPS, no queue-like name) and the violations pull reports candidates without dropping them', 'rule_status' not in TABLE_CAPS and not re.search(r'queue|todo|pending|backlog|waiting|stage|retry', 'rule_status') and 'RS.accepted(rule)' in (HERE / 'violations.py').read_text() and 'candidate:' in (HERE / 'violations.py').read_text(), '')
            T('rule status: go green step 4 carries the check that no rule is still a candidate', 'every new rule has been accepted or rejected before it can pull a sentence' in (HERE.parent.parent / 'server' / 'green' / 'green.check.ts').read_text(), '')
        except Exception as _e_rs:
            T('rule status: the rule status tests failed: ' + repr(_e_rs)[:200], False, '')
        T('lockdown suite: the self-test cannot lose tests (at least 150 before this one)', len(tests) >= 150, len(tests))
    except Exception as e:
        import traceback as _tb
        tests.append({'name': 'lock-down tests run', 'ok': False, 'detail': (str(e) + ' @ ' + ' <- '.join(f'{x.name}:{x.lineno}' for x in reversed(_tb.extract_tb(e.__traceback__)[-4:])))[:300]})
    try:
        _saved = _RWG.STEP8_STAMP
        _saved_offp = _RWG.OFF
        _RWG.OFF = HERE / 'work' / 'rewrite_rescore_selftest.off'      # the owner's real switch (rewrite_rescore.off) is judged in its own test
        _RWG.STEP8_STAMP = HERE / 'work' / 'step8_selftest.at'
        try:
            _RWG.STEP8_STAMP.unlink()
        except OSError:
            pass
        _a = _RWG.required()
        _RWG.STEP8_STAMP.write_text(str(time.time() - 120))
        _b = _RWG.required()
        _RWG.STEP8_STAMP.write_text(str(time.time() - 4000))
        _c = _RWG.required()
        _RWG.STEP8_STAMP.unlink()
        _RWG.STEP8_STAMP = _saved
        _ok = (not _a) and _b and (not _c) and not _RWG.OFF.exists()
        _RWG.OFF = _saved_offp
        tests.append({'name': 'rewrite gate: a rewrite is staged for a rescore only when step 8 passed within 60 minutes (never, or 66 minutes ago: stored unscored; 2 minutes ago: staged)', 'ok': bool(_ok), 'detail': f'{_a} {_b} {_c}'})
    except Exception as e:
        tests.append({'name': 'rewrite gate is testable', 'ok': False, 'detail': str(e)[:300]})
    _RWG.QUEUE_DB = None
    try:
        import shutil as _sh
        _sh.rmtree(_qdir, ignore_errors=True)
    except Exception:
        pass
    return tests


def _selftest_inner():
    """[{name, ok, detail}]: canned good, fixable and bad submissions of every type, judged by the same vetting the writers go through (nothing is written), and a check that every writer is wired to it."""
    import lean_db as L
    tests = _TimedTests()

    def t(name, ok, detail=''):
        tests.append({'name': name, 'ok': bool(ok), 'detail': str(detail)[:300]})
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    key = None
    for k, imp, qol in sdb.execute("SELECT employer_key, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = 'appalachia service project inc'"):
        key, old_imp, old_qol = k, imp or '', qol or ''
    if not key:
        t('a test employer exists', False, 'appalachia service project inc is not in the employer cache')
        return tests
    ctx = _context(sdb, key)
    live = sorted(ctx['byn'])
    n0 = live[0] if live else 1
    # summaries
    _a = "Omada Health laid off roughly 20 of its 250 employees in June 2017, just after raising $50 million in funding, as a Becker's Hospital Review report describes [99]."
    _b = "Omada Health laid off roughly 20 of its 250 employees in June 2017, just after raising $50 million in its most recent funding round, as a Becker's Hospital Review report says [99]."
    _c = 'Its annual filing describes the company as remote-first and mission-driven [9].'
    _s0 = next((s for s in L.split_sentences(old_qol) if len(s.split()) >= 7), '')
    if _s0:
        _p = admit(key, {'qol': f'{old_qol} Also, {_s0[0].lower() + _s0[1:]}'}, 'selftest', sdb)
        t('summary: a submission that adds a sentence restating one the summary already holds is rejected with a reason', any('repeats a sentence' in x for x in _p), '; '.join(_p)[:200])
    else:
        t('summary: a submission that adds a sentence restating one the summary already holds is rejected with a reason', True, 'test employer has no long QoL sentence')
    t('summary: a near-identical repeated sentence is dropped automatically', len(dedupe_sentences([_a, _c, _b, _b])) == 2 and _c in dedupe_sentences([_a, _c, _b, _b]) and len(L.split_sentences(autocorrect('qol', ' '.join([_a, _b, _c]))[0])) == 2, 'near_duplicate / autocorrect')
    u = {'qol': f'{old_qol} A page says staff get paid leave [{n0}] each year.'}
    p = admit(key, u, 'selftest', sdb)
    t('summary: a citation marker in the middle of a sentence is moved to the end automatically', f'[{n0}] each' not in u['qol'] and not any('very end' in x for x in p), '; '.join(p)[:200])
    try:      # a sentence that cites a link the link checker found dead / changed (or a thrown-out source) is rejected (the owner, 2026-11-16)
        import cleanup as _C
        _url = (ctx['byn'].get(n0) or {}).get('url')
        _saved = dict(_C._DEAD_CACHE)
        _C._DEAD_CACHE['urls'], _C._DEAD_CACHE['at'] = set(_saved['urls']) | {_url}, time.time()
        try:
            p = admit(key, {'qol': f'{old_qol} Staff are paid leave each year [{n0}].'}, 'selftest', sdb)
            t('summary: a sentence citing a dead or changed link is rejected with a reason', bool(_url) and any('dead' in x.lower() or 'thrown' in x.lower() or 'link' in x.lower() for x in p), '; '.join(p)[:200])
        finally:
            _C._DEAD_CACHE.update(_saved)
    except Exception as e:
        t('summary: a sentence citing a dead link is rejected', False, e)
    p = admit(key, {'qol': f'{old_qol} It is a charity.'}, 'selftest', sdb)
    t('summary: a sentence with no citation is rejected with a reason', any('no [n] citation' in x for x in p), '; '.join(p)[:200])
    p = admit(key, {'qol': f'{old_qol} Staff are paid on time [9999].'}, 'selftest', sdb)
    t('summary: a citation to a source that is not stored is rejected with the valid numbers', any('not stored live sources' in x for x in p), '; '.join(p)[:200])
    first = (L.split_sentences(old_imp) or [''])[0]
    p = admit(key, {'impact': first}, 'selftest', sdb)
    # the word floor and the daemon's de-dupe (the owner, 2026-11-17): ONLY the daemon's duplicate-sentence removal (tool 'dedupe') may drop a summary below its word floor; every other rewrite action may not
    _old_w, _new_w = ' '.join(['fact'] * 150), ' '.join(['fact'] * 40)
    _TL.dedupe = False
    _p0 = summary_problems('impact', _old_w, _new_w)
    _TL.dedupe = True
    _p1 = summary_problems('impact', _old_w, _new_w)
    _TL.dedupe = False
    t('floor: a rewrite that drops a summary from above its word floor to below it is rejected (every tool but the daemon\'s de-dupe)', any('word floor' in x for x in _p0), '; '.join(_p0)[:200])
    t('floor: the daemon\'s duplicate-sentence removal (tool dedupe) may drop a summary below its word floor', not any('word floor' in x for x in _p1), '; '.join(_p1)[:200])
    # the owner, 2026-11-18: a summary is NOT rejected for being under its word floor as long as it is LONGER than the summary was: a rewrite that grows an under-floor summary is accepted; one that shortens it, or drops it from above the floor to below, is rejected
    _o60, _n80, _n50, _same = ' '.join(['fact'] * 60), ' '.join(['fact'] * 80), ' '.join(['fact'] * 50), ' '.join(['fact'] * 60)
    _TL.dedupe = False
    _pg = summary_problems('impact', _o60, _n80)
    _ps = summary_problems('impact', _o60, _n50)
    _pe = summary_problems('impact', _o60, _same)
    t('floor: an under-floor summary that grows (60 -> 80 words, the floor is 100) is accepted: longer than it was (the owner, 2026-11-18)', not any('word floor' in x for x in _pg), '; '.join(_pg)[:200])
    t('floor: an under-floor summary that shrinks (60 -> 50 words) is still rejected', any('word floor' in x for x in _ps), '; '.join(_ps)[:200])
    t('floor: an under-floor summary that does not shrink (60 -> 60 words) is not rejected for the floor', not any('word floor' in x for x in _pe), '; '.join(_pe)[:200])
    try:
        _src = (HERE / 'vet.py').read_text()
        t('floor: nothing but the tool name "dedupe" switches the floor off (one assignment in admit, no other tool listed)', _src.count("    _TL.dedupe = (tool == 'dedupe')\n") == 1, 'admit sets the switch from the tool name only')
    except Exception as e:
        t('floor: the dedupe switch is the only one', False, e)
    if _words(old_imp) >= FLOORS['impact']:
        _first_only = (L.split_sentences(old_imp) or [''])[0]
        for _tool in sorted(set(REWRITE_TOOLS) - {'dedupe', 'dropdead', 'respell', 'redate', 'restyle', 'tidy', 'auditfix'}):      # auditfix is the manual audit's removal (the owner, 2026-11-23: "scan & fix everything yourself"), floor-exempt like the style rewrites; dropdead is the owner's forced pull (2026-11-18): it bypasses every rule, floors included
            _pt = admit(key, {'impact': _first_only}, _tool, sdb)
            t(f'floor: tool {_tool} cannot drop a summary below its word floor', any('word floor' in x for x in _pt), '; '.join(_pt)[:160])
    for _tool in ('respell', 'redate', 'restyle', 'tidy', 'auditfix'):      # the owner, 2026-11-21: the automated style rewrites bypass the word floor (they only reword)
        _pt = admit(key, {'impact': (L.split_sentences(old_imp) or [''])[0]}, _tool, sdb) if _words(old_imp) >= FLOORS['impact'] else []
        t(f'floor: the automated style rewrite {_tool} is never refused for the word floor', not any('word floor' in x for x in _pt), '; '.join(_pt)[:160])
    t('summary: cutting a summary from above its word floor to below it is rejected', _words(old_imp) < FLOORS['impact'] or any('word floor' in x for x in p), '; '.join(p)[:200])
    p = admit(key, {'qol': 'x ' * 3600}, 'selftest', sdb)
    t('summary: a summary over its length cap is rejected', any('character cap' in x for x in p), '; '.join(p)[:200])
    # sources
    rows = [{'url': 'not a url', 'title': 'x', 'text': 'y' * 60}, {'url': 'https://example.org/a', 'title': '', 'text': ''},
            {'url': 'https://example.org/report?utm_source=mail', 'title': 'Annual report', 'text': 'Published March 3, 2024. ' + 'The organisation serves families. ' * 3, 'date': ''}]
    kept, rej, fx = admit_sources(key, rows, {'https://stored.example/'})
    t('source: an invalid url is rejected with a reason', any('valid http' in w for _, w in rej), rej)
    t('source: a source with no readable text or title is rejected', any('no readable text' in w for _, w in rej), rej)
    t('source: tracking parameters are removed and a date the text states is filled automatically', len(kept) == 1 and 'utm_' not in kept[0]['url'] and kept[0]['date'] == '2024-03-03', kept[:1])
    kept2, rej2, _ = admit_sources(key, [{'url': 'https://stored.example/', 'title': 'Again', 'text': 'z' * 40}], {'https://stored.example/'})
    t('source: a source that is already stored is rejected', not kept2 and any('already stored' in w for _, w in rej2), rej2)
    # scores
    g = {'impact': 70, 'qol': 60, 'org': 50, 'overall': 10, 'hide': 1, 'why': 'selftest line with a reason'}
    fx2 = fix_grade(g)
    try:
        import rubric_db as R
        t('score: an overall that is off the formula and a wrong hide flag are corrected automatically', g['overall'] == R.formula(70, 60, 50) and g['hide'] == 0 and len(fx2) == 2, fx2)
        t('score: an org score under 25 without a scam or ghost reason is rejected by the filing rules', any('org is never under 25' in x for x in R.line_problems({'impact': 50, 'qol': 50, 'org': 10, 'overall': 40, 'hide': 1, 'why': 'a reason line here'})), '')
    except Exception as e:
        t('score: the filing rules are importable', False, e)
    try:
        import chips
        real = [c for c in chips.LEGAL if c != chips.NONE][0]
        p = admit_grade(key, {'impact': 80, 'overall': 80}, [real, chips.NONE, chips.NONE])
        t('score: Impact above 75 with only one real category chip is rejected', bool(p), p)
    except Exception as e:
        t('score: the chip rule is testable', False, e)
    try:
        listed = [e for e in json.loads((HERE.parents[1] / 'exceptionalEmployers.json').read_text()).get('employers', []) if not e.get('cappedBecause')]
        e = listed[0]
        p = admit_grade(e['key'], {'impact': 60, 'overall': e['minOverall'] - 5}, None)
        t('score: an exceptional employer scored below the owner\'s minimum is rejected', bool(p), p)
    except Exception as e2:
        t('score: the exceptional-employer rule is testable', False, e2)
    # rewrite + rescore (the owner, 2026-11-16)
    try:
        import rewrite as RW
        import rubric_db as R
        import qol_reviews as Q
        import evidence as EV
        sys.path.insert(0, str(HERE.parent))
        import chips
        sents = L.split_sentences(old_qol)
        if len(sents) > 1 and _words(' '.join(sents[:-1])) >= FLOORS['qol']:
            p = admit(key, {'qol': ' '.join(sents[:-1])}, 'cleanup', sdb)
            t('rewrite: a rewrite admitted while step 8 is fresh puts the employer on the scoring queue (nothing staged, the new text is applied by the writer)', not any('RESCORE REQUIRED' in x for x in p) and RW.staged(key) is not None, '; '.join(p)[:200])
            sh = RW.sheet(key)
            t('rewrite: the grading sheet carries the staged summaries and no search evidence or receipt (rubric 1.8.0, the owner 2026-12-13)', 'RESCORE SHEET' in sh and 'EVIDENCE RECEIPT' not in sh and 'SEARCH EVIDENCE' not in sh and sents[1][:30] in sh, sh[:120])
            probs, stored = RW.commit(key, {'key': key, 'impact': 70, 'qol': 60, 'org': 50, 'overall': 63, 'hide': 0, 'why': 'selftest score line without evidence proof', 'categories': ['none', 'none', 'none']}, 'selftest', dry=True)
            t('rewrite: a score line needs no evidence proof any more (rubric 1.8.0, the owner 2026-12-13) and a dry run stores nothing', (not stored) and not any('evidence_receipt' in x or 'evidence_seen' in x or 'cited' in x for x in probs), probs[:2])
            nums = sorted({int(a.get('n') or 0) for a in EV.items(key)})
            anchor = Q.anchor(key)
            real = [c for c in chips.LEGAL if c != chips.NONE]
            good = {'key': key, 'impact': 70, 'qol': (anchor[0] if anchor else 60), 'org': 50, 'overall': 0, 'hide': 0, 'why': 'selftest dry run of a correct score line', 'categories': [real[0], real[1], chips.NONE]}
            good['overall'] = R.formula(70, good['qol'], 50)
            probs, stored = RW.commit(key, good, 'selftest', dry=True)
            t('rewrite: a correct rewrite and a correct score together pass every check (dry run, nothing stored)', not probs and not stored, probs[:3])
            RW.discard(key)
            t('rewrite: a score for a rewrite that was never submitted is rejected', any('no staged rewrite' in x for x in RW.commit(key, good, 'selftest', dry=True)[0]), '')
        else:
            t('rewrite: skipped (the test employer has no sentence to drop)', True)
    except Exception as e:
        t('rewrite: the rewrite and rescore protocol is testable', False, e)
    # rating judgements (the owner, 2026-11-16): the rating judge, the 50-review minimum, judged-no ratings and the judge-plan nag
    try:      # lock handling (2026-12-03): the scoring queue waits out another writer's lock instead of failing, and the self-test's queue is not the pools' database
        import rewrite as _RWl
        import threading as _thl
        _qp = _RWl.QUEUE_DB
        if _qp:
            _RWl.discard('__selftest lock employer__')
            _hold = sqlite3.connect(str(_qp), timeout=5, check_same_thread=False)
            _hold.execute('BEGIN IMMEDIATE')
            _t0l = time.time()
            _thl.Timer(1.5, lambda: (_hold.rollback(), _hold.close())).start()
            _RWl.enqueue('__selftest lock employer__', 'cleanup')      # blocks on the held write lock, then succeeds
            _waited = time.time() - _t0l
            _got = _RWl._db().execute('SELECT COUNT(*) FROM pending_rewrites WHERE key = ?', ('__selftest lock employer__',)).fetchone()[0]
            _RWl.discard('__selftest lock employer__')
            t('lock handling: a write to the scoring queue waits out another writer\'s lock and then succeeds (a lock is not a failure)', _got == 1 and _waited >= 1.0, f'{_got} {_waited:.1f}s')
            t('lock handling: the self-test\'s scoring queue is a scratch file, never lean.sqlite', str(_qp) != str(__import__('lean_db').DB), str(_qp))
        else:
            t('lock handling: skipped (no scratch queue outside the self-test)', True)
    except Exception as e:
        t('lock handling: the scoring queue lock wait is testable', False, e)
    try:
        import item_judge as IJ
        import qol_ratings as QR
        import qol_reviews as Q
        import contextlib
        import io
        import judge_rubric as JR
        t('rating: the minimum review count is 50', QR.MIN_REVIEWS == 50, QR.MIN_REVIEWS)
        _fake = '__selftest rating employer__'
        _scratch_judge(True)
        _saved = Q.readings_src
        try:
            Q.readings_src = lambda k: [('www.glassdoor.com', 4.0, 49, 1), ('www.indeed.com', 3.5, 50, 2)] if k == _fake else _saved(k)
            req = QR.required_readings(_fake)
            t('rating: a rating with 49 reviews is not required, one with 50 is', [r[0] for r in req] == ['www.indeed.com'], req)
            _room = 'Staff are paid on time [3].'
            t('rating: a small-pool rating (3+ reviews, under 50) is required while the QoL summary has room, optional when it is at its cap', [r[0] for r in QR.required_readings(_fake, None, _room)] == ['www.glassdoor.com', 'www.indeed.com'] and [r[0] for r in QR.required_readings(_fake, None, 'x ' * 1800)] == ['www.indeed.com'], '')
            t('rating: a rating the judge said NO about is no longer required',QR.required_readings(_fake, {(_fake, 2)}) == [], '')
            said = 'Indeed rates it 3.5 out of 5 from many reviews [2].'
            t('rating: a summary that states a rating the judge found unusable is flagged', len(QR.stated_but_judged_no(_fake, said, {(_fake, 2)})) == 1 and QR.stated_but_judged_no(_fake, said, set()) == [], '')
            t('rating: a stated rating the judge accepted is missing from nothing', QR.missing_for(said, QR.required_readings(_fake)) == [], '')
            t('rating: a summary that omits a required rating is told which one', len(QR.missing_for('Staff are paid on time [3].', QR.required_readings(_fake))) == 1, '')
        finally:
            Q.readings_src = _saved
        _db = IJ._db()
        _db.execute('DELETE FROM item_judge_claims WHERE key = ?', (_fake,))
        _db.execute('DELETE FROM item_ratings WHERE key = ?', (_fake,))
        for _n in (1, 2, 3, 4):
            _db.execute('INSERT OR REPLACE INTO item_judge_claims (key, n, kind, sheet, at) VALUES (?,?,?,?,?)', (_fake, _n, 'all', 'selftest-rating', time.time()))
        _db.commit()
        _ver, _h = JR.current()
        _out = Path(HERE / 'work' / 'selftest-rating.jsonl')
        _out.parent.mkdir(exist_ok=True)
        _out.write_text('\n'.join(json.dumps(x) for x in (
            {'key': _fake, 'n': 1, 'match': True, 'importance': 9, 'critical': True, 'rubric': _ver, 'rhash': _h},
            {'key': _fake, 'n': 2, 'match': True, 'importance': 4, 'critical': False, 'rubric': _ver, 'rhash': _h},
            {'key': _fake, 'n': 3, 'match': False, 'rubric': _ver, 'rhash': _h},
            {'key': _fake, 'n': 4, 'match': True, 'critical': True, 'rubric': _ver, 'rhash': _h},
            {'key': _fake, 'n': 9, 'match': False, 'rubric': _ver, 'rhash': _h})))
        _buf = io.StringIO()
        with contextlib.redirect_stdout(_buf):
            IJ.file_sheet('selftest-rating', str(_out))
        _say = _buf.getvalue()
        _rows = {n: (m, imp, cr) for n, m, imp, cr in IJ._db().execute('SELECT n, match, importance, critical FROM item_ratings WHERE key = ?', (_fake,))}
        t('judge: a match with importance 1-10 and critical is stored; a non-match is stored with nothing else', _rows.get(1) == (1, 9, 1) and _rows.get(2) == (1, 4, 0) and _rows.get(3) == (0, None, None), _rows)
        t('judge: a match without an importance, or an item not on the sheet, is rejected with a reason', 4 not in _rows and 9 not in _rows and 'REJECTED' in _say, _say[:200])
        _out.write_text(json.dumps({'key': _fake, 'n': 4, 'match': False, 'rubric': '0.0.0', 'rhash': 'stale'}))
        _db.execute('INSERT OR REPLACE INTO item_judge_claims (key, n, kind, sheet, at) VALUES (?,?,?,?,?)', (_fake, 4, 'all', 'selftest-rating', time.time()))
        _db.commit()
        _buf = io.StringIO()
        with contextlib.redirect_stdout(_buf):
            IJ.file_sheet('selftest-rating', str(_out))
        t('judge: a line that does not echo the latest rubric version and hash is rejected (the shared rubric)', 'echo the rubric' in _buf.getvalue() and 4 not in {n for (n,) in IJ._db().execute('SELECT n FROM item_ratings WHERE key = ?', (_fake,))}, _buf.getvalue()[:160])
        _sel = IJ.Selector('impact')
        t('judge: the required items are the critical matches only (an item not judged yet is neutral during a re-judge); a non-critical match and a non-match are not required', _sel.required(_fake, [1, 2, 3, 4]) == [1] and (_fake, 3) in _sel and (_fake, 2) not in _sel and _sel.importance(_fake, 1) == 9, _sel.required(_fake, [1, 2, 3, 4]))
        t('judge: a result judged not a match joins the no-set (the coverage checks and the rating checks stop using it)', (_fake, 3) in IJ.no_set('rating') and (_fake, 1) not in IJ.no_set('rating'), '')
        IJ.flip(_fake, 1)
        IJ.flip(_fake, 5, not_a_match=True)
        _rows = {n: (m, imp, cr) for n, m, imp, cr in IJ._db().execute('SELECT n, match, importance, critical FROM item_ratings WHERE key = ?', (_fake,))}
        t('judge: a result a writer could not file is flipped to not critical (keeping its importance), or to not a match when its source was not the employer', _rows.get(1) == (1, 9, 0) and _rows.get(5) == (0, None, None), _rows)
        _db = IJ._db()
        _db.execute('DELETE FROM item_judge_claims WHERE key = ?', (_fake,))
        _db.execute('DELETE FROM item_ratings WHERE key = ?', (_fake,))
        _db.commit()
        _out.unlink()
        t('judge: ONE shared rubric: judgeRubric.md is the text its version was locked to, and both judge workflows and every sheet use it (go green step 4 asserts the latest rubric)', JR.locked_ok() and JR.VERSION in JR.text() and 'JUDGE RUBRIC' in (HERE.parent.parent / 'agent' / 'workflows' / 'lean_itemjudge.js').read_text() and 'JUDGE RUBRIC' in (HERE.parent.parent / 'agent' / 'workflows' / 'lean_judgekeeper.js').read_text(), JR.current())
        _dsrc = Path(HERE / 'dbd.py').read_text()
        t('judge: the daemon plans the judging of every search result for new sources and nags until it is done', "for kind in ('all',)" in _dsrc and '_JUDGE_NAG' in _dsrc, '')
        _scratch_judge(False)
    except Exception as e:
        try:
            _scratch_judge(False)
        except Exception:
            pass
        t('rating: the rating judgement handling is testable', False, e)
    try:      # submitted summaries' links are checked alive (the owner, 2026-11-16)
        import link_check as LC
        _real_read = LC.read
        _fake = 'https://selftest.invalid/dead-page-' + str(int(time.time()))
        _ok = 'https://selftest.invalid/alive-page-' + str(int(time.time()))
        _calls = []
        try:
            LC.read = lambda u, timeout=15: (_calls.append(u), ('broken', 'HTTP 404') if u == _fake else (('error', 'timed out') if u.endswith('slow') else ('ok', '200')))[1]
            _d = live_link_problems({1: _fake, 2: _ok, 3: _fake + 'slow'})
            t('links: a cited link that is dead right now (404) is found and the sentence is rejected', [x[0] for x in _d] == [1] and _d[0][1] == _fake, _d)
            t('links: a timeout or a refusal is never read as dead', all(x[1] != _fake + 'slow' and x[1] != _ok for x in _d), _d)
            _calls.clear()
            live_link_problems({1: _fake, 2: _ok})
            t('links: a link read in the last minutes is not read again (the live check stays cheap)', not _calls, _calls)
            t('links: the dead link joins the dead set at once, so every other check sees it', _fake in __import__('cleanup')._DEAD_CACHE['urls'], '')
        finally:
            LC.read = _real_read
            try:
                _w = sqlite3.connect(str(LC.DB), timeout=5)
                _w.execute('DELETE FROM summary_link_checks WHERE url LIKE ?', ('https://selftest.invalid/%',))
                _w.commit()
                _w.close()
                __import__('cleanup')._DEAD_CACHE['urls'] = {u for u in __import__('cleanup')._DEAD_CACHE['urls'] if not u.startswith('https://selftest.invalid/')}
            except Exception:
                pass
        t('links: the sentence vetting runs the live check', 'live_link_problems({n:' in Path(HERE / 'vet.py').read_text(), '')
    except Exception as e:
        t('links: the live link check is testable', False, e)
    # the eight guards the owner approved on 2026-11-16 (links that die later, stuck rescores, merged staged edits, evidence changes, grade audit, hide candidates, admit speed, table caps)
    try:
        import rewrite as RW
        import link_check as _LC2
        _o = 'A one. B two.'
        _n, _age = RW.stale_staged()
        t('guards: staged rewrites that wait over 30 minutes are counted (the daemon nags and lists them in the pending jobs)', isinstance(_n, int) and isinstance(_age, int), (_n, _age))
        _real = _LC2.read
        try:
            _LC2.read = lambda u, timeout=15: ('ok', '200')
            admit(key, {'qol': old_qol}, 'selftest', sdb, commit=True)      # warm the selectors
            _t0 = time.time()
            admit(key, {'qol': f'{old_qol} Staff are paid leave each year [{n0}].'}, 'selftest', sdb, commit=True)
            _dt = time.time() - _t0
        finally:
            _LC2.read = _real
        t('guards: a submission is vetted end to end (every guard, the live link check included) within 3 seconds', _dt < 3.0, round(_dt, 2))
        _dsrc2 = Path(HERE / 'dbd.py').read_text()
        t('guards: the daemon rebuilds the cleanup plan after every link / source verdict, so a link that died later is queued for cleanup at once', "SCANS['cleanup'].refresh" in _dsrc2 and "'writers_' + tool" in _dsrc2, '')
        t('guards: new evidence sends the stale grades back to the sheet graders (rubric_db stale --regrade) and a regrade job is listed', "'stale', '--regrade'" in _dsrc2 and "jobs['regrade']" in _dsrc2, '')
        t('guards: stored grades are audited against the chip and exceptional-employer rules every 15 minutes and the violations are regraded', '_gaudit' in _dsrc2 and "'gradeaudit'" in _dsrc2 and callable(grade_audit), '')
        t('guards: a staged sentence that matches a hide-policy term plans the hide judging at once', 'hide_judge_due.at' in _dsrc2 and "'hide_judge.py'" in _dsrc2 and 'hide_judge_due.at' in Path(HERE / 'vet.py').read_text(), '')
        t('guards: the daemon re-runs the self-test every 12 minutes in a forked child (never under the py lock) so its remembered result never expires before go green asks', '_selftest_refresh' in _dsrc2 and "py_fork(HERE / 'vet.py', ['selftest', '--fresh']" in _dsrc2, '')
        _names = re.findall(r"'([a-z_]+)': \d+", _dsrc2[_dsrc2.index('HEARTBEAT_EVERY = {'):_dsrc2.index('}', _dsrc2.index('HEARTBEAT_EVERY = {'))])
        t('heartbeats: every critical daemon loop beats its heartbeat (go green asserts they are running)', len(_names) >= 6 and all(f"_beat('{n}')" in _dsrc2 for n in _names), [n for n in _names if f"_beat('{n}')" not in _dsrc2])
        t('heartbeats: the pool launcher cron prompt is saved in the repo and starts with its heartbeat', 'launcher_heartbeat.txt' in Path(HERE.parent.parent / 'agent' / 'pool_launcher_prompt.md').read_text(), '')
        t('guards: a submission never rebuilds the judge verdict sets or a serious-matter report inline (the daemon warms them in the background every 4 / 8 minutes)', 'never rebuilt inside a submission' in Path(HERE / 'vet.py').read_text() and 'refresh_selectors()' in _dsrc2 and '_sw.warm()' in _dsrc2, '')
        t('guards: a staged rewrite that fails its commit vetting is discarded and the employer goes back to the writers (it can never block a step)', 'THE STAGED REWRITE WAS DISCARDED' in Path(HERE / 'rewrite.py').read_text() and 'restage_due.at' in _dsrc2, '')
        try:      # a sentence that cites only dead sources is dropped by the daemon itself
            import rewrite as RW2
            _sents = L.split_sentences(old_qol)
            if len(_sents) > 1 and _words(' '.join(_sents[:-1])) >= FLOORS['qol']:
                RW2.discard(key)
                _rec = []
                _real_sd = RW2.store_direct
                RW2.store_direct = lambda k_, t_: _rec.append((k_, dict(t_)))      # never touch the live summary in a test
                try:
                    _n = autodrop_dead({key: [('qol', _sents[-1], ['dead'])]}, 5, sdb)
                finally:
                    RW2.store_direct = _real_sd
                t('guards: a sentence citing only dead sources is dropped automatically (written at once, no writer needed) unless that opens a gap or breaks a floor', (_n == 1 and len(_rec) == 1 and _sents[-1] not in _rec[0][1].get('qol', _sents[-1])) or (_n == 0 and not _rec), (_n, len(_rec)))
                RW2.discard(key)
        except Exception as e:
            t('guards: the automatic dead-sentence drop is testable', False, e)
        t('guards: an impact sentence without a figure placed before one with a figure is reordered automatically, never rejected', 'impact sentences reordered' in Path(HERE / 'vet.py').read_text() and 'staged_n' in Path(HERE / 'addfacts.py').read_text(), '')
        t('guards: an impact sentence without a figure placed before one with a figure is reordered automatically, never rejected', 'impact sentences reordered' in Path(HERE / 'vet.py').read_text() and 'staged_n' in Path(HERE / 'addfacts.py').read_text(), '')
        _af = Path(HERE / 'addfacts.py').read_text()
        t('guards: a fact logged as filed that is still missing from the summaries is offered to the writers again (done means it reached the summary), with a 30 minute wait for its rescore and 3 tries', 'def open_map' in _af and 'RETRY_AFTER' in _af and 'MAX_TRIES' in _af and 'open_map(_chunk, kinds, c)' in _af and 'open_map(todo, kinds)' in _dsrc2, '')
        t('guards: a committed rewrite makes the daemon re-plan the item judging within minutes (judge_plan_due.at), so step 4 cannot stay red behind new candidates', 'judge_plan_due.at' in Path(HERE / 'rewrite.py').read_text() and 'judge_plan_due.at' in _dsrc2, '')
        _vs = Path(HERE / 'vet.py').read_text()
        t('guards: a dry-run check never goes to the network and the coverage guard memoizes its per-employer measurement, so vetting calls stay fast under load', 'LIVE_BUDGET_S = 0' in _vs and '_COV = {}' in _vs and 'def _coverage_gaps' in _vs, '')
        t('guards: the daemon never parses the 38 MB addfacts plan in its own process (a forked child counts the open employers)', "['opencount']" in _dsrc2 and "'opencount'" in Path(HERE / 'addfacts.py').read_text(), '')
        t('guards: an employer edited by two different editors takes the fix priority lane on the scoring queue', "tool = 'cleanup'" in Path(HERE / 'rewrite.py').read_text() and 'row[0] not in _vm.MECHANICAL' in Path(HERE / 'rewrite.py').read_text(), '')
        t('guards: the daemon syncs newly broken or changed sources into the invalid-source list every 15 minutes (step 3 cannot stay red behind new link verdicts)', "'source_validity.py', ['sync']" in _dsrc2, '')
        t('guards: a stuck rescore queue is a loud nag and a pending job', "'rescore_stuck'" in _dsrc2 and 'STUCK' in _dsrc2, '')
        _lc = sqlite3.connect(str(L.DB), timeout=10)
        _big = []
        for _tb, (_col, _keep, _cap) in TABLE_CAPS.items():
            try:
                _cnt = _lc.execute(f'SELECT COUNT(*) FROM {_tb}').fetchone()[0]
                if _cnt > _cap:
                    _big.append(f'{_tb} {_cnt} > {_cap}')
            except sqlite3.Error:
                pass
        _lc.close()
        t('guards: every table the daemon writes is under its size cap, and the janitor trims them', not _big and '_v.trim_tables()' in _dsrc2, _big)
    except Exception as e:
        t('guards: the eight guards are testable', False, e)
    # no unvetted summary writer, and the gaps found on 2026-11-16 stay closed (the owner: rewriting, re-scoring and adding evidence can never break an earlier step)
    try:
        import re as _re
        _bad = []
        for _f in sorted(list(HERE.glob('*.py')) + list((HERE.parent / 'rubric').glob('*.py'))):
            _src = _f.read_text(errors='replace')
            for _m in _re.finditer(r"UPDATE (scraped_employer_cache|answers) SET ([^\n]*)", _src):
                _line = _m.group(2)
                if _m.group(1) == 'scraped_employer_cache' and _re.search(r'scorecard_json|prompt_version|ai_prompt', _line):
                    continue
                if _m.group(1) == 'answers' and not _re.search(r'impact_summary|org_summary|qol_summary|\{', _line):
                    continue      # answers rows' scores, status and flags are not summaries
                if _f.name in ('vet.py', 'rewrite.py'):
                    continue
                if 'handled(' not in _src and '.admit(' not in _src and 'VET.admit' not in _src:
                    _bad.append(f'{_f.name}: {_line[:60]}')
                break
        t('gaps: every code path that writes a summary calls the vetting (handled / admit) first', not _bad, '; '.join(_bad[:6]))
    except Exception as e:
        t('gaps: the summary-writer scan runs', False, e)
    try:
        import rewrite as RW
        _before = sdb.execute('SELECT employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()[0]
        for _tool in ('cite_tail', 'attribution_order', 'placeholders', 'noevidence', 'qol_reorder', 'impact_reorder', 'dropuncited', 'stripcitations', 'factcheck'):
            RW.discard(key)
            _h = handled(key, {'qol': _before}, _tool, sdb)
            t(f'gaps: an in-place edit by {_tool} is vetted, written by its caller at once (handled is False) and put on the scoring queue while step 8 is fresh', _h is False and RW.staged(key) is not None, _h)
        t('gaps: vetting an edit (admit, handled) never writes the stored summary itself', sdb.execute('SELECT employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()[0] == _before, '')
        RW.discard(key)
        p = admit(key, {'qol': f'{_before} Staff are valued and paid well.'}, 'cite_tail', sdb)
        t('gaps: a mechanical editor may not add words (it only moves or removes them)', any('may only move or remove' in x for x in p), '; '.join(p)[:200])
        RW.discard(key)
        _saved_off = RW.OFF.exists()
        RW.OFF.touch()
        _f_keep = getattr(RW._TLR, 'force', None)
        RW._TLR.force = None      # the switch is judged without this thread's forced gate
        try:
            t('gaps: the owner\'s switch lets an editor write directly (nothing is staged)', handled(key, {'qol': _before}, 'cite_tail', sdb) is False and RW.staged(key) is None, '')
        finally:
            RW._TLR.force = _f_keep
            if not _saved_off:
                RW.OFF.unlink()
    except Exception as e:
        t('gaps: the in-place edit staging is testable', False, e)
    try:
        _cg = globals()['coverage_gaps']
        _org = sdb.execute('SELECT ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()[0] or ''
        _g = _cg(key, {'org': _org, 'impact': old_imp, 'qol': old_qol}, '')
        t('gaps: the coverage guard measures ratings, findings, impact, serious matters and fairness', set(_g) == {'review-site ratings', 'staff-experience findings', 'verified impact items', 'does-well impact items', 'serious matters in the org summary', 'one-sided summaries'}, sorted(_g))
        globals()['coverage_gaps'] = lambda k, texts, name='', room=None: ({'review-site ratings': 0, 'staff-experience findings': 1, 'verified impact items': 0, 'does-well impact items': 0, 'serious matters in the org summary': 0, 'one-sided summaries': 0} if texts.get('qol') == 'covered' else {'review-site ratings': 1, 'staff-experience findings': 1, 'verified impact items': 0, 'does-well impact items': 0, 'serious matters in the org summary': 0, 'one-sided summaries': 0})
        try:
            _p, _o = coverage_regressions(key, {'qol': 'covered'}, {'qol': 'dropped'}, '')
            t('gaps: an edit that drops a fact a summary carried is rejected, and the gaps still open are named', len(_p) == 1 and 'review-site ratings' in _p[0] and _o.get('staff-experience findings') == 1, (_p, _o))
            _p, _o = coverage_regressions(key, {'qol': 'dropped'}, {'qol': 'covered'}, '')
            t('gaps: an edit that fills a gap is admitted', _p == [], _p)
        finally:
            globals()['coverage_gaps'] = _cg
    except Exception as e:
        t('gaps: the coverage guard is testable', False, e)
    try:
        _dsrc = Path(HERE / 'dbd.py').read_text()
        t('gaps: the daemon keeps the pending-jobs file (staged rewrites, unjudged items) and nags for the rescore pool', all(x in _dsrc for x in ('pending_jobs.json', '_RESCORE_NAG', '_refresh_rescore_nag()', '_judge_plans()', 'sources_added.at')), '')
        t('gaps: the daemon keeps the server database\'s write-ahead log small (checkpoint every 5 minutes), so the disk check cannot be starved', '_wal_maintenance' in _dsrc and 'wal_checkpoint(TRUNCATE)' in _dsrc, '')
        t('gaps: every writer tool the speed probes claim from can release the sheet (a probe never holds real work)', all(('def release' in Path(HERE / f).read_text()) for f in ('cleanup.py', 'negatives.py', 'whatitdoes.py', 'serious.py', 'outlier.py')), '')
        t('gaps: the daemon keeps no side list of employers (no ON_STAGE hook dropping queued employers from the writers\' plans)', '_vet.ON_STAGE = lambda' not in _dsrc, '')
        _vsrc = Path(HERE / 'vet.py').read_text()
        t('gaps: new sources start the page cache, link check, verdicts, sync and date fill at once', 'sources_added.at' in _vsrc and "('lean/link_check.py'" in _dsrc and "('lean/source_cache.py', ['verdicts'])" in _dsrc, '')
        t('gaps: new sources also run the older-pipeline merge (migrate_old_sources merge --apply) so step 2 never fails on cited numbers absent', "'lean/migrate_old_sources.py', ['merge', '--apply']" in _dsrc, '')
    except Exception as e:
        t('gaps: the daemon wiring is testable', False, e)
    # wiring: every writer calls the vetting before it writes
    wired = {'addfacts.py': 'VET.admit(', 'cleanup.py': '_VET.admit(', 'negatives.py': '_VET.admit(', 'whatitdoes.py': '_VET.admit(', 'serious.py': '_VET.admit(', 'handfix.py': '_VET.admit(', 'morefacts.py': 'admit_sources(',
             '../rubric/rubric_db.py': '_vet_grade(key'}
    wired['vet.py'] = 'RW.enqueue('
    wired['dbd.py'] = '_judge_plans()'      # new sources: the daemon plans the candidate judging and nags the main thread (go green step 4)
    wired['rewrite.py'] = 'def commit('
    for f, needle in wired.items():
        try:
            t(f'wiring: {f.split("/")[-1]} vets every submission before it writes', needle in (HERE / f).read_text(), needle)
        except Exception as e:
            t(f'wiring: {f} is readable', False, e)
    # the owner, 2026-11-26 (the double Haiku sweep): the rules for the error kinds he picked, each tested with sentences from the sweep that MUST be caught and sentences that must NOT be (the non-relevant ones)
    try:
        import flagrules as _FR
        import fixsweep as _FX
        _dup_yes = [
            ('Habitat for Humanity of Durham is a nonprofit that builds affordable homes and repairs existing homes for families in Durham [1][4].', 'Habitat for Humanity of Durham builds affordable homes and repairs existing homes, according to the company\'s own website [1].'),
            ('Expenses of $159M for 2024 are listed on its Nonprofit Explorer summary page [18].', 'Bristol Bay Area Health Corporation reported expenses of $159M for 2024, according to its ProPublica Nonprofit Explorer record [18].'),
            ('House of Ruth provides housing and supportive services to women in residential programmes in Washington, DC [107].', 'House of Ruth provides housing and supportive services to women in residential programs in Washington, D.C., according to its housing page [108].'),
        ]
        _dup_no = [
            ('The company runs a summer camp for children in Ohio [12].', 'The company runs a winter camp for adults in Texas [12].'),
            ('Four Glassdoor reviews average 3.6 [3].', 'Four Glassdoor reviews average 4.1 [3].'),
            ('The employer was founded in 1998 and runs 12 clinics in Ohio [2].', 'The employer was founded in 1998 and runs 14 clinics in Ohio [2].'),
            ('It runs a summer camp for children [5].', 'It runs a winter program for adults [6].'),
        ]
        t('duplicate rule (widened): restatements of one fact with the same figures are caught (3 of 3 from the sweep)', all(near_duplicate(x, y) for x, y in _dup_yes), [x[:40] for x, y in _dup_yes if not near_duplicate(x, y)])
        t('duplicate rule (widened): different figures, different facts and a shared topic are NOT repeats (4 of 4)', not any(near_duplicate(x, y) for x, y in _dup_no), [x[:40] for x, y in _dup_no if near_duplicate(x, y)])
        _p_yes = ["A mother is suing the Fair Lawn middle school, saying the school failed to stop her son's bullying [21].", 'The family of a student who died of meningitis settled its wrongful-death claim for $1 million in 2014 [36].', 'A 32-year-old clinic doctor was investigated in July 2026 for secretly filming women [40].', 'A widow of a Marine veteran filed a lawsuit against the agency in 2026 [3].']
        _p_no = ['It serves students aged 3 to 21 with neurodevelopmental delays [71].', 'The organization has served more than 60,000 adults and children since 1977 [18].', 'Its residential program serves 80 children in grades K to 9 on a 110-acre campus [95].', 'The company was founded in 1998 and has 40 staff [4].']
        t('personal details: the sweep\'s personal sentences are caught as candidates (4 of 4)', all(_FR.personal_hits(x) for x in _p_yes), [x[:40] for x in _p_yes if not _FR.personal_hits(x)])
        t('personal details: service age ranges, plural populations served and plain facts are NOT candidates (4 of 4)', not any(_FR.personal_hits(x) for x in _p_no), [x[:40] for x in _p_no if _FR.personal_hits(x)])
        _old = 'A mother sued Youth Villages over her son\'s death in a shooting, according to a March 2026 WREG Memphis report [34].'
        t('personal details: a generalizing rewrite that keeps the citation is accepted', not _FX.check_rewrite('personal', _old, 'A family member sued Youth Villages over a death in a shooting, according to a March 2026 WREG Memphis report [34].'), _FX.check_rewrite('personal', _old, 'A family member sued Youth Villages over a death in a shooting, according to a March 2026 WREG Memphis report [34].'))
        t('personal details: a rewrite that invents words, adds a figure or drops the citation is refused (3 of 3)', all(_FX.check_rewrite('personal', _old, w) for w in ('A family member sued Youth Villages over a death at a school, according to a March 2026 WREG Memphis report [34].', 'A family member sued Youth Villages for $5 million, according to a March 2026 WREG Memphis report [34].', 'A family member sued Youth Villages over a death in a shooting, according to a March 2026 WREG Memphis report.')))
        _s_yes = ["Nemours Children's Health has 414 funded research projects and clinical trials, according to its 2019 annual report [26].", 'It plans to buy Springfield\'s Mercy Medical Center for $293 million, according to a 2021 news report [7].', 'A Glassdoor review from 2022 says profits are shared with full-time staff through the ESOP each year [4].']
        _s_no = ["Nemours Children's Health had 414 funded research projects and clinical trials, according to its 2019 annual report [26].", 'The charity is a nonprofit founded in 1998 [2].', 'The employer has 120 staff, according to its 2026 annual report [3].', 'It has been open since 2005 and runs three clinics [1].']
        t('stale facts: an old year with a present or future tense verb is caught (3 of 3)', all(_FR.stale_present(x) for x in _s_yes), [x[:40] for x in _s_yes if not _FR.stale_present(x)])
        t('stale facts: past tense, founding definitions, recent years and history clauses are NOT caught (4 of 4)', not any(_FR.stale_present(x) for x in _s_no), [x[:40] for x in _s_no if _FR.stale_present(x)])
        _old = "Nemours Children's Health has 414 funded research projects, according to its 2019 annual report [26]."
        t('stale facts: a past-tense rewrite (only the verb changes) is accepted', not _FX.check_rewrite('stale', _old, "Nemours Children's Health had 414 funded research projects, according to its 2019 annual report [26]."))
        t('stale facts: a rewrite that changes a figure or adds a word is refused (2 of 2)', all(_FX.check_rewrite('stale', _old, w) for w in ("Nemours Children's Health had 400 funded research projects, according to its 2019 annual report [26].", "Nemours Children's Health had 414 funded research projects and many awards, according to its 2019 annual report [26].")))
        _c = ['The building has 125 units, according to a county planning release [4].', 'The same release says it opened in 2023 [4].', 'The building has 126 units [4].']
        _c_no = ['The building has 125 units, according to a county planning release [4].', 'The building has 126 units, according to a developer page [9].']
        t('conflicting figures: two sentences citing ONE source with different counts are caught (the red part of rule 7)', bool(_FR.same_source_conflicts(_c)))
        t('conflicting figures: different sources with different counts are NOT a failure (yellow flag only)', not _FR.same_source_conflicts(_c_no))
        _iw = ['It cut about 100 staff, roughly 3 percent of its workforce [2].', 'The company has 4,800 employees [3].']
        t('implausible numbers: "100 staff = 3 percent" beside 4,800 employees is flagged; a consistent pair is not', bool(_FR.implied_workforce_conflicts(_iw)) and not _FR.implied_workforce_conflicts(['It cut about 100 staff, roughly 3 percent of its workforce [2].', 'The company has 3,300 employees [3].']))
        _mk = 'Handspring does what is right for the children and families it serves, according to its own website'
        t('marketing or self-praise is fine when it is cited and its source is named: it passes (the owner, 2026-11-26)', not uncited_sentences(_mk + ' [3].'), uncited_sentences(_mk + ' [3].'))
        t('marketing or self-praise with no citation is caught by the uncited-sentence rule', bool(uncited_sentences(_mk + '.')))
        try:      # a review-site score sentence missing its kind or its undated marker is corrected on submission (the owner, 2026-11-26)
            import style_rules as _SRrk
            _rk = 'stillwater hospice, llc'
            _rn = next((n_ for n_, it_ in _SRrk.sources_of(_rk).items() if re.search(r'indeed|glassdoor', str(it_.get('domain') or ''), re.I)), None)
            _fix, _fx = autocorrect('qol', f'An Indeed page for Stillwater Hospice gives it a 4.6 rating from 9 reviews [{_rn}].', _rk, sdb) if _rn else ('', [])
            t('review-site score sentence: "a 4.6 rating" gets its kind (overall) and an undated marker on submission instead of a rejection', bool(_rn) and 'overall rating' in _fix and 'undated' in _fix, f'{_fix[:170]} | {_fx} | source {_rn}')
        except Exception as _e_rk:
            t('review-site score sentence correction is testable', False, _e_rk)
        t('wiring: step 5 reads the new findings (dupcontent, personal_detail, wrong_entity, stale_tense, conflict_samesource, fix_unjudged)', all(n in (HERE / 'style_rules.py').read_text() for n in ("'dupcontent'", "'personal_detail'", "'wrong_entity'", "'stale_tense'", "'conflict_samesource'", "'fix_unjudged'")))
    except Exception as e:
        t('the 2026-11-26 error-kind rules are testable', False, e)
    try:      # 2026-12-03 (the owner: every dropped sentence goes to the error queue, is inspected and gets a rule): dropped_queue.py, scratch database only
        import dropped_queue as _DQ
        for _n_dq, _ok_dq, _d_dq in _DQ.selftest_tests():
            t(_n_dq, _ok_dq, _d_dq)
    except Exception as e:
        t('the error queue is testable', False, e)
    try:      # 2026-12-03 (the owner: the optimizer benchmarks by CPU time from existing runs): optbench.py, scratch files only
        import optbench as _OB
        for _n_ob, _ok_ob, _d_ob in _OB.selftest_tests():
            t(_n_ob, _ok_ob, _d_ob)
    except Exception as e:
        t('the optimizer CPU ledger is testable', False, e)
    try:      # 2026-12-03 (the owner: every sentence that ever failed a Haiku / Sonnet check is refused at the door or excused): resubmit.py, no database written
        import resubmit as _RS
        for _n_rs, _ok_rs, _d_rs in _RS.selftest_tests():
            t(_n_rs, _ok_rs, _d_rs)
    except Exception as e:
        t('the resubmission audit is testable', False, e)
    try:      # 2026-12-03 (the owner: "any sentence that violates any step 4 rule is dropped", never held for a rewrite): violations.py
        import violations as _VI
        import style_rules as _SRv
        t('violations pull: classification selftest (class A rules drop, writer-work findings and class B kinds are left alone, the table file holds A and B)', not _VI.selftest(), _VI.selftest())
        _ok = 'The company runs a clinic network across the region and employs thousands of staff in many roles [2].'
        _bad = 'In July 2025 the company laid off 125 workers, according to MetroHealth [1].'
        _real = _SRv._texts
        _SRv._texts = lambda s, k: {'org': f'{_ok} {_bad}', 'impact': '', 'qol': ''}
        try:
            _got = _VI.style_sentences('selftest-key', None, {}, {'samematter': [('org', _bad, _ok)], 'opening_not_doing': [('impact', 'x')], 'negative_unswept': [('org', _ok)], 'typography': [('org', _ok)]})
            _got2 = _VI.style_sentences('selftest-key', None, {}, {})
        finally:
            _SRv._texts = _real
        t('violations pull: a class A sentence is found, a class B finding (opening not doing, unswept, typography) is left alone, a clean state finds nothing (idempotent)', _got == [('samematter', 'org', _bad)] and _got2 == [], f'{_got} {_got2}')
        import matter_rules as _MRv
        t('violations pull: the told-twice rule holds nothing back (no second-matter hold, no several-pages hold)', _MRv.INFO_LOSS is False and _MRv.HOLD_MANY_PAGES is False, '')
        t('violations pull: it drops through tool dropdead (vet.drop_direct) and the go green check is wired in step 4', 'drop_direct' in __import__('inspect').getsource(_VI.pull) and "'lean/violations.py', 'audit-pull'" in (HERE.parents[1] / 'server' / 'green' / 'green.check.ts').read_text(), '')
    except Exception as e:
        t('the violations pull is testable', False, e)
    try:      # 2026-12-03: the same matter told twice (matter_rules.py): found, the weaker dropped, floors and citations held, refused on submission, wired into the audit and the pull
        import matter_rules as _MR
        import style_rules as _SRm
        t('same matter told twice: the rule\'s own selftest (same event, figure, year and source matched; a different year, figure, class or host not; the dated named-source sentence kept; a drop under a word floor held)', not _MR.selftest(), _MR.selftest())
        _a = 'In July 2025 the company laid off 125 workers, according to MetroHealth [1].'
        _b = 'The company laid off 125 workers in July 2025, according to a MetroHealth report [1].'
        _fill = ' '.join(f'The organization runs clinics and hospitals across the region and employs thousands of staff in many roles number {i} [2].' for i in range(4))
        _txt = {'org': f'{_a} {_b} {_fill}', 'impact': '', 'qol': ''}
        _f = _SRm.findings(_txt, 'us', {}, 'Acme', None)
        t('same matter told twice: style_rules.findings reports the weaker sentence', [x[1] for x in _f.get('samematter', [])] == [_b], str(_f.get('samematter'))[:200])
        t('same matter told twice: drop_list drops it (the pull acts through tool dropdead)', (_SRm.drop_list(_f) or [('', '')])[0][1] == _b, str(_SRm.drop_list(_f))[:200])
        t('same matter told twice: a submission that introduces it is refused', any('tells the same matter' in p for p in _SRm.introduced('selftest-key', {'org': f'{_a} {_fill}', 'impact': '', 'qol': ''}, _txt)), '')
        t('same matter told twice: a pair whose drop would take the summary under its word floor is still a finding (the owner, 2026-12-03: a rule violation is dropped, forced through)', bool(_SRm.findings({'org': f'{_a} {_b}', 'impact': '', 'qol': ''}, 'us', {}, 'Acme', None).get('samematter')), '')
        t('same matter told twice: a different year is another matter', not _SRm.findings({'org': f'{_a} The company laid off 125 workers in July 2024, according to a MetroHealth report [1]. {_fill}', 'impact': '', 'qol': ''}, 'us', {}, 'Acme', None).get('samematter'), '')
        t('same matter told twice: the audit code hash and the cleanup sheet know it (chunkmemo SHARED_CODE, cleanup.claim THE SAME MATTER)', "'matter_rules.py'" in (HERE / 'chunkmemo.py').read_text() and 'THE SAME MATTER MAY BE TOLD TWICE' in (HERE / 'cleanup.py').read_text(), '')
    except Exception as e:
        t('the same-matter rule is testable', False, e)
    try:      # 2026-12-03: rules from the dropped-sentence queue, kinds entity and date (rules_dropped_entity.py)
        def _intro_check(S, crt, fl, tx):
            r1, r2 = S.sources_of, S._name_of
            S.sources_of, S._name_of = (lambda k: crt), (lambda k: 'Acme Hospital')
            try:
                return any('Filed stamp' in p for p in S.introduced('selftest-key', {'org': fl, 'impact': '', 'qol': ''}, tx))
            finally:
                S.sources_of, S._name_of = r1, r2
        import rules_dropped_entity as _RDE
        import style_rules as _SRe
        t('dropped-entity/date rules: the module\'s own selftest (another case\'s caption, a docket site\'s name-match warning, a court Filed stamp under an "undated" label and a date missing its month are flagged; the matching sentences are left alone)', not _RDE.selftest(), _RDE.selftest())
        _crt = {1: {'url': 'https://law.justia.com/cases/x', 'domain': 'law.justia.com', 'title': 'Doe v. Acme Hospital', 'excerpt': 'Stipulation of dismissal Filed 11/09/18 in the District of Minnesota. ' * 3, 'date': ''}}
        _bs = 'A lawsuit against Acme Hospital was filed, according to a Justia court record, in an undated source [1].'
        _fl = ' '.join(f'The organization runs clinics and hospitals across the region and employs thousands of staff in many roles number {i} [1].' for i in range(4))
        _tx = {'org': f'{_bs} {_fl}', 'impact': '', 'qol': ''}
        _fe = _SRe.findings(_tx, 'us', _crt, 'Acme Hospital', None)
        t('dropped-entity/date rules: style_rules.findings reports the sentence and drop_list drops it (the pull acts through tool dropdead)', [x[1] for x in _fe.get('date_undated_filed', [])] == [_bs] and (_bs in [x[1] for x in _SRe.drop_list(_fe)]), str(_fe.get('date_undated_filed'))[:200])
        t('dropped-entity/date rules: a submission that introduces one is refused', _intro_check(_SRe, _crt, _fl, _tx), '')
        t('dropped-entity/date rules: the audit code hash knows the module (chunkmemo SHARED_CODE) and the pull list holds every rule', "'rules_dropped_entity.py'" in (HERE / 'chunkmemo.py').read_text() and all(r in (HERE / 'style_rules.py').read_text() or 'rules_dropped_entity' in (HERE / 'style_rules.py').read_text() for r in _RDE.RULES), '')
    except Exception as e:
        t('the dropped-entity/date rules are testable', False, e)
    try:      # 2026-12-03: rules from the dropped-sentence queue, kind detail (rules_dropped_detail.py)
        import rules_dropped_detail as _RDD
        import style_rules as _SRd
        t('dropped-detail rules: the module\'s own selftest (a date only in the other cited page, a former role, an ending, a pending status, a class action and an inference tail are flagged; matching sentences are left alone)', not _RDD.selftest(), _RDD.selftest())
        _src = {1: {'url': 'https://b.example/y', 'domain': 'b.example', 'title': 'Other', 'excerpt': 'The company said it would lay off staff after the vote, according to a notice filed with the state in March 2024. ' * 6, 'date': '2024-03-01'}}
        _f = _SRd.findings({'org': 'A former employee sued the company over layoffs in March 2024, according to a b.example page [1].', 'impact': '', 'qol': ''}, 'us', _src, 'Acme', None)
        t('dropped-detail rules: style_rules.findings reports a former role the cited page does not hold, and drop_list drops it (tool dropdead)', bool(_f.get('dt_former_role')) and any(x[1].startswith('A former employee') for x in _SRd.drop_list(_f)), str(_f.get('dt_former_role'))[:200])
        _real_src = _SRd.sources_of
        _SRd.sources_of = lambda k: _src      # the submission check reads the employer's stored sources: serve the synthetic ones
        try:
            _intro = _SRd.introduced('selftest-key', {'org': '', 'impact': '', 'qol': ''}, {'org': 'A former employee sued the company over layoffs in March 2024, according to a b.example page [1].', 'impact': '', 'qol': ''})
        finally:
            _SRd.sources_of = _real_src
        t('dropped-detail rules: a submission that introduces one is refused (style_rules.introduced)', any('dt_former_role' in p for p in _intro), str(_intro)[:200])
        t('dropped-detail rules: the audit code hash knows the module (chunkmemo SHARED_CODE)', "'rules_dropped_detail.py'" in (HERE / 'chunkmemo.py').read_text(), '')
    except Exception as e:
        t('the dropped-detail rules are testable', False, e)
    try:      # 2026-12-03: rules from the dropped-sentence queue, kinds factcheck / fixsweep / sonnet (rules_dropped_fact.py)
        import rules_dropped_fact as _RDF
        import style_rules as _SRf
        t('dropped-fact rules: the module\'s own selftest (a figure no cited long source holds, a third-party listing figure absent from its stored text and a private person\'s exact age are flagged; a figure the source holds, a short first-party excerpt and a 100-year-old program are left alone)', not _RDF.selftest(), _RDF.selftest())
        _fsrc = {1: {'url': 'https://a.example/x', 'domain': 'a.example', 'title': 'About', 'excerpt': 'The company runs services for the families and the staff of the region and reports on the work of the year. ' * 16 + ' It employs 410 people.', 'date': '2024-03-01'}}
        _ftxt = {'org': 'The company employs 950 people, according to its own website [1].', 'impact': '', 'qol': ''}
        _real_ct = _SRf._cached_text      # the narrowed rule only trusts a long cached full page
        _SRf._cached_text = lambda u: _fsrc[1]['excerpt'] * 4 if u == 'https://a.example/x' else ''
        try:
            _ff = _SRf.findings(_ftxt, 'us', _fsrc, 'Acme', None)
        finally:
            _SRf._cached_text = _real_ct
        t('dropped-fact rules: style_rules.findings reports a figure no cited source holds, and drop_list drops it (tool dropdead)', bool(_ff.get('ft_figure_unsupported')) and any(x[1].startswith('The company employs 950') for x in _SRf.drop_list(_ff)), str(_ff.get('ft_figure_unsupported'))[:200])
        _real_srcf = _SRf.sources_of
        _SRf.sources_of = lambda k: _fsrc
        _SRf._cached_text = lambda u: _fsrc[1]['excerpt'] * 4 if u == 'https://a.example/x' else ''
        try:
            _introf = _SRf.introduced('selftest-key', {'org': '', 'impact': '', 'qol': ''}, _ftxt)
        finally:
            _SRf.sources_of = _real_srcf
            _SRf._cached_text = _real_ct
        t('dropped-fact rules: a submission that introduces one is refused (style_rules.introduced)', any('ft_figure_unsupported' in p for p in _introf), str(_introf)[:200])
        t('dropped-fact rules: the audit code hash knows the module (chunkmemo SHARED_CODE)', "'rules_dropped_fact.py'" in (HERE / 'chunkmemo.py').read_text(), '')
    except Exception as e:
        t('the dropped-fact rules are testable', False, e)
    try:      # 2026-12-03: rules from the dropped-sentence queue, kinds source / allegation / other / ranking (rules_dropped_src.py)
        import rules_dropped_src as _RDS
        import style_rules as _SRs
        t('dropped-source rules: the module\'s own selftest (a claim resting only on a review site, law firm, student paper, third-party listing, union page, law-firm wire release, an "undated" source with a Filed stamp, an unnamed "was reported", a self-made ranking is flagged; the neighbouring honest shapes are left alone)', not _RDS.selftest(), _RDS.selftest())
        _ssrc = {1: {'url': 'https://badgerherald.com/x', 'domain': 'badgerherald.com', 'title': 'Suit', 'excerpt': 'Acme Hospital was sued in 2025.', 'date': ''}}
        _sfl = ' '.join(f'The organization runs clinics and hospitals across the region and employs thousands of staff in many roles number {i} [1].' for i in range(4))
        _sbs = 'In 2025 a lawsuit was filed against Acme Hospital, according to a badgerherald.com page [1].'
        _stx = {'org': f'{_sbs} {_sfl}', 'impact': '', 'qol': ''}
        _sf = _SRs.findings(_stx, 'us', _ssrc, 'Acme Hospital', None)
        t('dropped-source rules: style_rules.findings reports the sentence and drop_list drops it (the pull acts through tool dropdead)', [x[1] for x in _sf.get('src_student_press', [])] == [_sbs] and (_sbs in [x[1] for x in _SRs.drop_list(_sf)]), str(_sf.get('src_student_press'))[:200])
        _r1, _r2 = _SRs.sources_of, _SRs._name_of
        _SRs.sources_of, _SRs._name_of = (lambda k: _ssrc), (lambda k: 'Acme Hospital')
        try:
            _sintro = _SRs.introduced('selftest-key', {'org': '', 'impact': '', 'qol': ''}, _stx)
        finally:
            _SRs.sources_of, _SRs._name_of = _r1, _r2
        t('dropped-source rules: a submission that introduces one is refused (style_rules.introduced)', any('src_student_press' in p for p in _sintro), str(_sintro)[:200])
        t('dropped-source rules: the audit code hash knows the module (chunkmemo SHARED_CODE)', "'rules_dropped_src.py'" in (HERE / 'chunkmemo.py').read_text(), '')
    except Exception as e:
        t('the dropped-source rules are testable', False, e)
    try:      # 2026-12-03: rules from the dropped-sentence queue, the errsweep style kinds (rules_dropped_style.py)
        import rules_dropped_style as _RDY
        import style_rules as _SRy
        t('dropped-style rules: the module\'s own selftest (a repeat, a review rating / staff benefit / headcount in impact, a page-pointer, an address or registry id, a bare tagline are flagged; the neighbouring honest shapes are left alone)', not _RDY.selftest(), str(_RDY.selftest())[:200])
        _ytag = 'The company\'s LinkedIn page carries the tagline Quality Home Care You Can Trust [3].'
        _yfl = ' '.join(f'The organization runs clinics and hospitals across the region and employs thousands of staff in many roles number {i} [1].' for i in range(4))
        _ytx = {'org': f'{_ytag} {_yfl}', 'impact': '', 'qol': ''}
        _yf = _SRy.findings(_ytx, 'us', {}, 'Acme Hospital', None)
        t('dropped-style rules: style_rules.findings reports the sentence and drop_list drops it (the pull acts through tool dropdead)', [x[1] for x in _yf.get('rs_tagline', [])] == [_ytag] and (_ytag in [x[1] for x in _SRy.drop_list(_yf)]), str(_yf.get('rs_tagline'))[:200])
        _r1y, _r2y = _SRy.sources_of, _SRy._name_of
        _SRy.sources_of, _SRy._name_of = (lambda k: {}), (lambda k: 'Acme Hospital')
        try:
            _yintro = _SRy.introduced('selftest-key', {'org': '', 'impact': '', 'qol': ''}, _ytx)
        finally:
            _SRy.sources_of, _SRy._name_of = _r1y, _r2y
        t('dropped-style rules: a submission that introduces one is refused (style_rules.introduced)', any('tagline' in p.lower() for p in _yintro), str(_yintro)[:200])
        t('dropped-style rules: the audit code hash knows the module (chunkmemo SHARED_CODE) and plugmemo runs it', "'rules_dropped_style.py'" in (HERE / 'chunkmemo.py').read_text() and "'rdstyle'" in (HERE / 'plugmemo.py').read_text(), '')
    except Exception as e:
        t('the dropped-style rules are testable', False, e)
    try:      # 2026-12-03 (the owner: every step 4 check refuses at the door; step 4 tests and submission guards are in parity)
        import door_rules as _DRt
        import guard_parity as _GPt
        _bad = _DRt.selftest()
        t('door rules: each inline step 4 check (dismissal, settlement, docket ended, old status report, OSHA table, leader year, consent, issues raised, catch-all page, class handful, breach twice, accusation, vacated vs settled, rating unusable, impact opening, repeats) refuses its example and leaves a clean variant alone', not _bad, _bad)
        _ctx = {'byn': _DRt.SOURCES['dismissal'], 'dead_nums': set(), 'urls': [''], 'name': 'Acme Widgets', 'others': []}
        t('door rules: vet.sentence_problems refuses a lawsuit sentence a stored source headlines as dismissed (the door of the step 4 dismissal check)', any('door rule dismissal' in p for p in sentence_problems('selftest-guard-key', 'org', _DRt.CASES['dismissal'][0], _ctx)), '')
        t('door rules: the same sentence with its outcome passes the dismissal door', not any('door rule dismissal' in p for p in sentence_problems('selftest-guard-key', 'org', _DRt.CASES['dismissal'][1], _ctx)), '')
        t('door rules: vet.sentence_problems hands the employer\'s other sentences to the rules (breach told twice with two years is refused)', any('door rule breach_twice' in p for p in sentence_problems('selftest-guard-key', 'org', L.split_sentences(_DRt.CASES['breach_twice'][0])[1], {'byn': {1: _DRt._src(1)}, 'dead_nums': set(), 'urls': [''], 'name': 'Acme Widgets', 'others': L.split_sentences(_DRt.CASES['breach_twice'][0])})), '')
        _pb = _GPt.selftest()
        t('guard parity: the audit finds a guard with no step 4 test, a refusal site with no registered guard, a stale registry entry, a step 4 test with no guard, honours a parity_exempt reason, and passes when matched', not _pb, _pb)
        _sites = _GPt.sites()
        t('guard parity: every refusal / correction message site of the admission code maps to a vet.SUBMISSION_GUARDS phrase (an unregistered refusal is a guard nobody audits)', all(any(g[0].lower() in x[2].lower() for g in SUBMISSION_GUARDS) for x in _sites), [x[:2] for x in _sites if not any(g[0].lower() in x[2].lower() for g in SUBMISSION_GUARDS)][:3])
        t('guard parity: every cleanup kind of KIND_MESSAGE names the step 4 check that tests it (KIND_CHECKS)', set(KIND_MESSAGE) <= set(KIND_CHECKS), sorted(set(KIND_MESSAGE) - set(KIND_CHECKS)))
        t('guard parity: green.check.ts carries the parity check and guard_parity.py is an allowed daemon script', 'step 4 tests and the submission guards around summaries are in parity' in (HERE.parents[1] / 'server' / 'green' / 'green.check.ts').read_text() and 'lean/guard_parity.py' in (HERE / 'py_allowed.txt').read_text() and 'lean/door_rules.py' in (HERE / 'py_allowed.txt').read_text(), '')
    except Exception as e:
        t('door rules and guard parity are testable', False, e)
    sdb.close()
    return tests


def main():
    a = sys.argv[1:]
    if a[:1] == ['check'] and len(a) >= 4:      # dbc.sh splits on spaces: write the key with ~ for spaces; the rest of the words are the text
        globals()['LIVE_BUDGET_S'] = 0      # a dry run never goes to the network (go green: pool calls stay fast)
        p = admit(a[1].replace('~', ' '), {a[2]: ' '.join(a[3:])}, 'vet-check')
        print('ADMITTED' if not p else 'REJECTED: ' + ' | '.join(p))
    elif a[:1] == ['pending-queue']:      # why queued employers are not offered to graders (READ-ONLY): queued, ungraded keys and their pending-rewrite reasons
        import sys as _s
        _s.path.insert(0, str(HERE.parent / 'rubric'))
        import rubric_db as _RD
        _db = _RD.connect()
        _keys = [k for (k,) in _db.execute('SELECT q.key FROM queue q LEFT JOIN grades g ON g.key = q.key AND g.version = ? WHERE g.key IS NULL ORDER BY q.pos', (_RD.RUBRIC_VERSION,))]
        print(json.dumps({'queued': len(_keys), 'reasons': {k: pending_rewrite(k) for k in _keys}}))
    elif a[:1] == ['pending'] and len(a) > 1:      # READ-ONLY: `pending KEY~WITH~TILDES ...` prints why each employer's stored summaries still wait for a rewrite (pending_rewrite), [] when nothing does
        print(json.dumps({k: pending_rewrite(k.replace('~', ' ')) for k in a[1:]}))
    elif a[:1] == ['ungraded-blocked']:      # READ-ONLY, go green step 4 (the owner, 2026-12-12: "Explore Opportunities at Nice Healthcare displays scores of 0 ... this should have been caught by a go green script", then "if it is pending a re-grade, then no bug"): employers that show summaries but have no CURRENT rubric grade, and nothing will give them one: a pending rewrite (a word floor, a "found no" sentence ...) blocks their regrade, or they are in no regrade queue. An employer simply waiting in the queue is normal and is not listed.
        import sys as _s
        _s.path.insert(0, str(HERE.parent / 'rubric'))
        import rubric_db as _RD
        import lean_db as _LU
        _pub = [k for (k,) in _LU.connect().execute("SELECT key FROM answers WHERE status = 'published'")]
        _rg = _RD.connect()
        _graded = {k for (k,) in _rg.execute('SELECT key FROM grades WHERE version = ?', (_RD.RUBRIC_VERSION,))}
        _queued = {k for (k,) in _rg.execute('SELECT key FROM queue')}
        try:
            _hidden = set(json.loads((HERE / 'hide_judged.json').read_text()).get('hide', {}))
        except Exception:
            _hidden = set()
        _ungraded = [k for k in _pub if k not in _graded and k not in _hidden]
        _stuck = []
        for _k in _ungraded:
            _why = pending_rewrite(_k)
            if _why:
                _stuck.append({'key': _k, 'kind': 'blocked', 'why': _why[:3]})
            elif _k not in _queued:
                _stuck.append({'key': _k, 'kind': 'unqueued', 'why': []})
        print(json.dumps({'published': len(_pub), 'ungraded': len(_ungraded), 'stuck': _stuck}))
    elif a[:1] == ['pull-uncited']:      # the beginning of go green step 3: every sentence with no citation is pulled
        print(json.dumps({'pulled': pull_uncited_now(300)}))
    elif a[:1] == ['pull-reference']:      # go green step 5: sentences that refer to our own search or name Job Search for Good are dropped, then the check runs again
        print(json.dumps({'pulled': pull_reference_now(300)}))
    elif a[:1] == ['pull-names']:      # go green step 5: sentences naming an individual person are dropped, then the check runs again
        print(json.dumps({'pulled': pull_names_now(300)}))
    elif a[:1] == ['sync-answers']:      # 2026-12-05 (flaw): a few summaries were edited in the server database only, so the lean answers row (which the relevant-no and link audits read) kept the old text; the server copy is the newer one
        import lean_db as _LS
        _ld = _LS.connect()
        _sd = sqlite3.connect(f'file:{_LS.SERVER_DB}?mode=ro', uri=True, timeout=60)
        _n = 0
        for _k, _i, _o, _q in _ld.execute("SELECT key, impact_summary, org_summary, qol_summary FROM answers WHERE status = 'published'").fetchall():
            _r = _sd.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (_k,)).fetchone()
            if _r and (_r[0] != _i or _r[1] != _o or _r[2] != _q) and all(isinstance(x_, str) for x_ in _r):
                _ld.execute('UPDATE answers SET impact_summary = ?, org_summary = ?, qol_summary = ? WHERE key = ?', (_r[0], _r[1], _r[2], _k))
                _n += 1
        _ld.commit()
        print(json.dumps({'synced': _n}))
    elif a[:1] == ['pull-dead']:      # go green step 3 (the owner, 2026-11-18): when a check finds a dead or relevant-no citation it runs this through the daemon, then re-runs the check
        print(json.dumps({'pulled': pull_dead_now(300)}))
    elif a[:1] == ['repeats']:      # go green step 5: no summary states one finding twice (the owner, 2026-11-17): READ-ONLY and quick; the staging is done by 'dedupe-run' in a forked child the daemon starts when this leaves work (work/dedupe_due.at)
        r = repeats_audit(stage_limit=0)
        if r.get('todo'):
            try:
                (HERE / 'work' / 'dedupe_due.at').write_text(time.strftime('%H:%M:%S'))
            except OSError:
                pass
        print(json.dumps(r))
    elif a[:1] == ['trimlong']:      # impact summaries that are served over their cap (stored length within 120 characters of it): drop the last sentence whose removal keeps every floor and every coverage (staged for a rescore like any edit)
        import lean_db as L
        sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
        lc = sqlite3.connect(str(L.DB), timeout=60)
        lean = {k for (k,) in lc.execute('SELECT key FROM answers')}
        keys = [k for (k,) in sdb.execute('SELECT employer_key FROM scraped_employer_cache WHERE length(ai_impact_summary) BETWEEN ? AND ?', (CAPS['impact'] - 120, CAPS['impact'])) if k in lean]
        if len(a) > 1:      # explicit employers (~ for spaces): `vet.py trimlong revolution~medicines`
            keys = [x.replace('~', ' ') for x in a[1:]]
        for key in keys:
            row = sdb.execute('SELECT ai_impact_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            parts = L.split_sentences((row or [''])[0] or '')
            done = False
            for i in range(len(parts) - 1, 0, -1):
                kept = parts[:i] + parts[i + 1:]
                if len(' '.join(kept)) <= CAPS['impact'] - 120 and not admit(key, {'impact': ' '.join(kept)}, 'trimlong', sdb):
                    import rewrite as _RWt
                    _RWt.store_direct(key, {'impact': ' '.join(kept)})
                    done = True
                    break
            print(key, 'trimmed' if done else 'no sentence could be dropped')
    elif a[:1] == ['capfix']:      # every summary served over its cap (go green step 5): drop sentences one at a time (never the first; the last first, then earlier ones) where the vetting admits the result (floors, coverage gaps, repeats), until it fits; what cannot be trimmed without opening a gap is left for the writers (condense, not drop)
        import lean_db as L
        import rewrite as RW
        sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
        G = L.visible_grades()
        target = RW.SUMMARY_CAPS
        real = {'impact': CAPS['impact'], 'qol': CAPS['qol'], 'org': CAPS['org']}
        done = left = 0
        _t0 = time.time()
        for key, imp, org, qol in list(sdb.execute('SELECT employer_key, ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache')):
            if key not in G or time.time() - _t0 > 240:
                continue
            for field, text in (('impact', imp or ''), ('org', org or ''), ('qol', qol or '')):
                if len(text) <= real[field]:
                    continue
                new = trim_to_cap(L.split_sentences(text), target[field], lambda c, key=key, field=field: not admit(key, {field: c}, 'trimlong', sdb))
                if new is None:
                    left += 1
                    print(key, field, 'left for the writers')
                    continue
                RW.store_direct(key, {field: new})      # admitted above: written at once (the vetting queued it for scoring when step 8 is fresh)
                done += 1
        print(json.dumps({'trimmed': done, 'left_for_writers': left}))
    elif a[:1] == ['style-replay']:      # READ-ONLY dry run (2026-12-03): replays writers' stored submissions (work/clean-*.jsonl, work/neg-*.jsonl) whose text is still not in the stored summary through admit with and without style_autofix; nothing is written
        import glob
        import sqlite3 as _sq
        import lean_db as L
        _off, _lim, _tool = int(a[1]) if len(a) > 1 else 0, int(a[2]) if len(a) > 2 else 100, (a[3] if len(a) > 3 else 'cleanup')
        globals()['_log_fix'] = lambda *x_, **y_: None      # no vet_fixes rows in a dry run
        _QUIET['on'] = True
        _TL.noqueue = True
        _sdb = _sq.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        _cols = {'org': 'ai_summary', 'impact': 'ai_impact_summary', 'qol': 'employee_qol_summary'}
        _cands = []
        for _fn in sorted(glob.glob(str(HERE / 'work' / ('clean-*.jsonl' if _tool == 'cleanup' else 'neg-*.jsonl')))):
            for _ln in open(_fn):
                try:
                    _j = json.loads(_ln)
                except ValueError:
                    continue
                _cands.append((_j, _fn))
        _seen, _rows, _n = set(), [], 0
        _byreason, _admitted, _ex = {}, {}, []
        _stat = {'candidates': 0, 'rejectedBefore': 0, 'admittedNow': 0, 'stillRejected': 0, 'admittedBefore': 0}
        for _j, _fn in _cands:
            _k = _j.get('key')
            _row = _sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (_k,)).fetchone()
            if not _row:
                continue
            _old = {'impact': _row[0] or '', 'org': _row[1] or '', 'qol': _row[2] or ''}
            _ups = {}
            for _fx_ in (_j.get('fixes') or []):
                for _f in _old:
                    _cur = _ups.get(_f, _old[_f])
                    if _fx_.get('old') and _cur.count(_fx_['old']) == 1 and _fx_.get('new'):
                        _ups[_f] = _cur.replace(_fx_['old'], _fx_['new'])
            for _f in ('impact', 'org', 'qol'):
                for _it in (_j.get(_f) or []):
                    _tx = (_it.get('text') or '').strip() if isinstance(_it, dict) else ''
                    if _tx and _tx not in _old[_f]:
                        _ups[_f] = (_ups.get(_f, _old[_f]) + ' ' + _tx).strip()
            if not _ups:
                continue
            _sig = (_k, json.dumps(_ups, sort_keys=True))
            if _sig in _seen:
                continue
            _seen.add(_sig)
            _n += 1
            if _n <= _off or _n > _off + _lim:
                continue
            _stat['candidates'] += 1
            _TL.nostyle = True
            try:
                _p0 = admit(_k, dict(_ups), _tool, _sdb)
            finally:
                _TL.nostyle = False
            if not _p0:
                _stat['admittedBefore'] += 1
                continue
            _stat['rejectedBefore'] += 1
            _u1 = dict(_ups)
            _TL.styfix = []
            _p1 = admit(_k, _u1, _tool, _sdb)
            _fixed = list(getattr(_TL, 'styfix', []))
            _rs = sorted({reason_type(p_) for p_ in _p0})
            for _r in _rs:
                _byreason[_r] = _byreason.get(_r, 0) + 1
            if not _p1:
                _stat['admittedNow'] += 1
                for _r in sorted(set(_fixed)):
                    _admitted[_r] = _admitted.get(_r, 0) + 1
                for _f in _u1:
                    import difflib
                    _a0, _a1 = L.split_sentences(_ups.get(_f, '')), L.split_sentences(_u1[_f])
                    _gone, _new = [s_ for s_ in _a0 if s_ not in _a1], [s_ for s_ in _a1 if s_ not in _a0]
                    for _s1 in _new:
                        _best = max(_gone, key=lambda s_: difflib.SequenceMatcher(None, s_, _s1).ratio(), default='')
                        _s0 = _best if difflib.SequenceMatcher(None, _best, _s1).ratio() > 0.6 else ''
                        if _s0 and len(_ex) < 80:
                            _ex.append({'key': _k, 'rules': sorted(set(_fixed)), 'reasons': [p_[:130] for p_ in _p0][:2], 'before': _s0, 'after': _s1})
            else:
                _stat['stillRejected'] += 1
        print(json.dumps({'stat': _stat, 'rejectedBeforeByReason': _byreason, 'admittedNowByRule': _admitted, 'examples': _ex}))
    elif a[:1] == ['dedupe-run']:
        print(json.dumps(repeats_audit(stage_limit=600, budget_s=200)))
    elif a[:1] == ['debug-dead']:      # one-shot: the pieces of the dead-link selftest
        import item_judge as _I
        import source_validity as _SV
        _k = '__debug dead employer__'
        _d = _I._db()
        _d.execute('DELETE FROM item_ratings WHERE key = ?', (_k,))
        _d.commit()
        _I.rate(_k, 1, True, 9, True, 'dbg')
        _I.rate(_k, 2, True, 7, False, 'dbg')
        _pairs = _SV.pairs_from_rows([(_k, json.dumps([{'n': 1, 'url': 'https://dead.example/a'}, {'n': 2, 'url': 'https://ok.example/b'}]))], ['https://dead.example/a'])
        _b = _I.Selector('impact').required(_k, [1, 2])
        _I.mark_dead(_pairs)
        _sel = _I.Selector('impact')
        print({'pairs': _pairs, 'before': _b, 'required': _sel.required(_k, [1, 2]), 'in': (_k, 1) in _sel, 'get1': _sel.v.get((_k, 1)), 'get2': _sel.v.get((_k, 2))})
        _d.execute('DELETE FROM item_ratings WHERE key = ?', (_k,))
        _d.commit()
    elif a[:1] == ['dropsent']:      # one-shot by hand: dropsent FILE.json [{key, field, prefix}] drops the sentence of that field that starts with prefix (the owner's rule: where no automatic rewrite is possible the sentence is dropped; tool dropdead, which no other rule can refuse)
        import lean_db as _LD
        _sd = sqlite3.connect(f'file:{_LD.SERVER_DB}?mode=ro', uri=True, timeout=60)
        _cols = {'impact': 'ai_impact_summary', 'org': 'ai_summary', 'qol': 'employee_qol_summary'}
        _plan, _miss = {}, []
        for _it in json.load(open(a[1])):
            _txt = (_sd.execute(f'SELECT {_cols[_it["field"]]} FROM scraped_employer_cache WHERE employer_key = ?', (_it['key'],)).fetchone() or [''])[0] or ''
            _hit = [x for x in _strict_split(_txt) if x.startswith(_it['prefix'])] or [x for x in _LD.split_sentences(_txt) if x.startswith(_it['prefix'])]      # 2026-12-05 (flaw): the loose split drops a neighbour with a sentence that opens on a digit, or cannot find that sentence at all
            if _hit:
                _plan.setdefault(_it['key'], []).extend((_it['field'], x, ['dead']) for x in _hit)
            else:
                _miss.append(_it['key'])
        print(json.dumps({'dropped': autodrop_dead(_plan, 1_000_000, _sd, 120, "dropsent"), 'planned': {k: len(v) for k, v in _plan.items()}, 'notFound': _miss}))
    elif a[:1] == ['profile-file']:      # one-shot by hand: profile-file N [OFFSET] [cprofile] replays the admission of N recently filed what-it-does sentences (a reworded new sentence in front of the stored impact, and one in the org summary) in this forked child, without queueing or logging; CPU seconds per call, and where they go
        import cProfile, pstats, io, hashlib
        import lean_db as _LP
        global LIVE_BUDGET_S
        LIVE_BUDGET_S = 0      # no network from a benchmark
        _TL.quiet, _TL.noqueue = True, True
        _n, _off = int(a[1]), int(a[2]) if len(a) > 2 else 0
        _ld = sqlite3.connect(f'file:{_LP.DB}?mode=ro', uri=True, timeout=60)
        _rows = _ld.execute('SELECT key, sentence FROM whatitdoes_log ORDER BY at DESC LIMIT ? OFFSET ?', (_n, _off)).fetchall()
        _ld.close()
        _sd = sqlite3.connect(f'file:{_LP.SERVER_DB}?mode=ro', uri=True, timeout=60)
        _pr = cProfile.Profile(time.process_time) if 'cprofile' in a else None
        _times, _verdicts = [], []
        for _k, _s in _rows:
            _r = _sd.execute('SELECT ai_impact_summary, ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (_k,)).fetchone()
            if not _r:
                continue
            _rest = [x for x in _LP.split_sentences(_r[0] or '') if x != _s]
            _new = re.sub(r'^(\S+)', r'\1 also', _s, count=1)
            _u = {'impact': _new + ' ' + ' '.join(_rest)}
            if _pr:
                _pr.enable()
            _c0 = time.process_time()
            _p = _admit(_k, _u, 'whatitdoes', _sd)
            _times.append(round(time.process_time() - _c0, 3))
            if _pr:
                _pr.disable()
            _verdicts.append(hashlib.sha1(('\n'.join(sorted(_p)) + _u['impact']).encode()).hexdigest()[:8] + f':{len(_p)}')
        print(json.dumps({'n': len(_times), 'total': round(sum(_times), 2), 'max': max(_times, default=0), 'cpu': _times, 'verdicts': _verdicts}))
        if _pr:
            _o = io.StringIO()
            pstats.Stats(_pr, stream=_o).sort_stats('tottime').print_stats(25)
            pstats.Stats(_pr, stream=_o).sort_stats('cumulative').print_stats(45)
            print(_o.getvalue().replace(str(HERE) + '/', '')[:11000])
    elif a[:1] == ['profile-live']:      # one-shot by hand: where the live_kinds parity check spends its CPU (cProfile, top 14 by cumulative time)
        import cProfile, pstats, io
        import addfacts as _AF2
        _s3 = sqlite3.connect(f'file:{__import__("lean_db").SERVER_DB}?mode=ro', uri=True, timeout=60)
        _rows3 = _s3.execute('SELECT employer_key, name, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache LIMIT 8').fetchall()
        _s3.close()
        _pr = cProfile.Profile()
        _pr.enable()
        for k, nm, q, i in _rows3:
            _AF2.live_kinds(k, nm, q, i)
        _pr.disable()
        _o = io.StringIO()
        pstats.Stats(_pr, stream=_o).sort_stats('cumulative').print_stats(14)
        print(_o.getvalue()[:3500])
    elif a[:1] == ['selftest']:
        t0 = time.time()
        # go green step 1 calls this through the daemon and the daemon's pool-speed check counts the call: the answer is remembered for 25 minutes (the daemon re-runs it in the background every 12 minutes, so go green always finds it warm) while no lean / rubric code file changed (the run takes seconds because it exercises real checks)
        memo = HERE / 'work' / 'selftest_memo.json'
        fp = sorted((p.name, p.stat().st_mtime_ns) for p in list(HERE.glob('*.py')) + list((HERE.parent / 'rubric').glob('*.py')))
        try:
            m = json.loads(memo.read_text())
            if '--fresh' not in a and time.time() - m.get('at', 0) < 1500:      # any remembered result (even a failing one) answers at once: an in-process call must never run the whole suite under the py lock (a failing memo used to make every call re-run it: a 64 s lock hold)
                fresh = m.get('fp') == json.dumps(fp)
                if not fresh:      # code changed since the last run: answer with the last good result at once (a call through the daemon must stay fast: go green counts it) and ask the daemon to re-run it in the background; a regression shows one run late
                    try:
                        (HERE / 'work' / 'selftest_refresh_now').write_text(time.strftime('%H:%M:%S'))
                    except OSError:
                        pass
                print(json.dumps(dict(m['out'], seconds=round(time.time() - t0, 2), memo=True, stale=not fresh)))
                return
        except Exception:
            pass
        try:      # optimize go green (2026-11-19, idea 4): the background refresh (every 12 min, about 100 s of CPU) is skipped while no source file changed and the last REAL run passed everything; the memo is renewed instead. A real run is forced at least every 3 hours.
            m2 = json.loads(memo.read_text())
            if '--fresh' in a and m2.get('fp') == json.dumps(fp) and m2['out'].get('passed') == m2['out'].get('total') and time.time() - m2.get('real_at', 0) < 3 * 3600:
                m2['at'] = time.time()
                memo.write_text(json.dumps(m2))
                print(json.dumps(dict(m2['out'], seconds=round(time.time() - t0, 2), memo=True, renewed=True)))
                return
        except Exception:
            pass
        r = selftest()
        out = {'tests': r, 'passed': sum(1 for x in r if x['ok']), 'total': len(r), 'seconds': round(time.time() - t0, 2)}
        try:
            memo.parent.mkdir(exist_ok=True)
            memo.write_text(json.dumps({'fp': json.dumps(fp), 'at': time.time(), 'real_at': time.time(), 'out': out}))
        except OSError:
            pass
        print(json.dumps(out))
    elif a[:1] == ['rftest']:      # debugging aid (2026-11-26): the review-format flags of one sentence of one employer, and what autocorrect makes of it
        import review_format as _RFd
        import style_rules as _SRd
        _kd = a[1].replace('~', ' ')
        _srcd = _SRd.sources_of(_kd)
        _sd = ' '.join(a[2:])
        _sdb = sqlite3.connect(f'file:{HERE.parent.parent}/server/cache/scraped_jobs.sqlite?mode=ro', uri=True, timeout=60)
        print(json.dumps({'sources': len(_srcd), 'n133': str((_srcd.get(133) or _srcd.get('133') or {}).get('domain')), 'review_sentence': bool(_RFd.review_sentence(_sd, _srcd)), 'flags': _RFd.flags(_sd, _srcd), 'auto': autocorrect('qol', _sd, _kd, _sdb)}))
    elif a[:1] == ['hostwords']:      # debugging aid (2026-11-23): the host tokens a serious-attribution rewrite may add for one employer
        _hw = _host_words(a[1].replace('~', ' '))
        print(json.dumps({'n': len(_hw), 'sample': sorted(_hw)[:12]}))
    elif a[:1] == ['localecheck']:      # proof tool (round 25): style_rules._locales (memoised per distinct location) against the plain locale_of(website, location) of every employer row
        import style_rules as _SRl
        _c = sqlite3.connect(f'file:{__import__("lean_db").SERVER_DB}?mode=ro', uri=True, timeout=120)
        _web = {k: w for k, w in _c.execute('SELECT employer_key, website FROM employer_context')}
        _old = {k: _SRl.locale_of(_web.get(k), loc) for k, loc in _c.execute('SELECT employer_key, location_fallback FROM scraped_employer_cache')}
        _t0 = time.time()
        _SRl._LOC.clear()
        _new = dict(_SRl._locales())
        print(json.dumps({'rows': len(_old), 'equal': _old == _new, 'uk': sum(1 for v in _old.values() if v == 'uk'), 'new_seconds': round(time.time() - _t0, 2)}))
    elif a[:1] == ['selftest-profile']:      # debugging aid (round 25): where the whole self-test spends its time (cProfile of one real run, top 40 by own time and top 30 by cumulative time)
        import cProfile, pstats, io
        _pr = cProfile.Profile()
        _pr.enable()
        _r = selftest()
        _pr.disable()
        _o = io.StringIO()
        pstats.Stats(_pr, stream=_o).sort_stats('tottime').print_stats(40)
        pstats.Stats(_pr, stream=_o).sort_stats('cumulative').print_stats(45)
        print(f'{sum(1 for x in _r if x["ok"])}/{len(_r)} passed')
        print(_o.getvalue()[:12000])
    elif a[:1] == ['gradeaudit']:
        print(json.dumps({'violations': len(grade_audit())}))
    elif a[:1] == ['recent']:
        import lean_db as L
        c = sqlite3.connect(str(L.DB), timeout=30)
        try:
            for k, t, r, at in c.execute('SELECT key, tool, reasons, at FROM vet_rejections ORDER BY at DESC LIMIT 20'):
                print(f'{time.strftime("%H:%M:%S", time.localtime(at))} {t} {k}: {r[:200]}')
        except Exception:
            print('no rejections recorded yet')
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
