"""Positive impact in the impact summary (the owner, 2026-11-15, popups): "every positive impact related thing the employer does is covered in the impact report", measured and verified good prioritized above
everything else it does well, the "does well" category the first thing cut at the length cap, and sentences with numbers / impact measurements / years / dates placed after the first sentence.

    python3 python/lean/impact_coverage.py audit [--json]
    python3 python/lean/impact_coverage.py reorder        # moves figure-and-date sentences up behind the first sentence, verified above does-well (a move, not a rewrite)

Evidence items (valid ones: evidence.items() throws out broken, changed and error-page sources) about the employer's good work are of two classes:
  VERIFIED  states an outcome or programme WITH a figure (people served, emissions avoided, funds given ...) or an independent mark (accreditation, certification, award, rating by a charity evaluator);
  DOES_WELL every other item that describes work serving the public (a programme, an initiative, a mission statement).
An item is COVERED when the impact summary cites its source number [n]. An employer whose impact summary has no room for another sentence (3,500 characters) is excused from missing items, but must not
omit a VERIFIED item while it cites a DOES_WELL one (the does-well category is the first thing cut), and its VERIFIED sentences must stand above its DOES_WELL sentences.
After the first sentence (the lead), every sentence with a figure, an impact measurement, a year or a date comes before the sentences with none.
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))

IMPACT_CAP = 3500
MAX_VERIFIED = 3
MAX_DOES_WELL = 2
SENTENCE_ROOM = 480      # the owner, 2026-11-18: "employers near their length cap should be exempted from needing to add more items (except serious matters, which extend the cap). Near should mean roughly 3 sentences": an employer with less than 3 x 160 characters of room under its cap is excused (was one sentence, 160)
CITE = re.compile(r'\[(\d+)\]')
YEAR = re.compile(r'\b(?:19[89]\d|20[0-3]\d)\b')
FIGURE = re.compile(r'(?:[$€£]\s?\d|\b\d[\d,.]*\s?(?:%|(?:percent|million|billion|thousand|k\b|m\b|tons?|tonnes|mw|gw|kwh|people|children|patients|students|families|households|meals|jobs|homes|transplants|units|apartments?|lives|pantries)\b)|\b\d{1,3}(?:,\d{3})+\b)', re.I)
MARK = re.compile(r'\b(accredit\w*|certif\w*|b corp|award\w*|charity navigator|candid|guidestar|platinum|four[- ]star|gold seal|iso \d+|joint commission|great place to work|top rated|rated by|recognised by|recognized by|verified by|audited|leapfrog|ofsted|cqc|ncqa|magnet recognition|newsweek|ranked|designation|recogni[sz]ed|safety grade|five-star|star rating|inspection|forbes|named to|ranking|rankings|ranked|billionth|half a million|record number)\b', re.I)
GOOD = re.compile(r'\b(serv(?:es|ing|ed)|provid(?:es|ing|ed)|help(?:s|ed|ing)?|support(?:s|ed|ing)?|program(?:me)?s?|initiative\w*|mission|works? to|aims? to|fund(?:s|ed|ing)?|donat\w+|volunteer\w*|clean energy|renewable|sustainab\w+|emissions?|recycl\w+|affordable|free (?:care|food|clinic)|outreach|scholarship\w*|training|education|safety|protect\w*|rescue\w*|shelter\w*|care for|treat(?:s|ed|ment)|research)\b', re.I)
BAD = re.compile(r'\b(lawsuit|sued|fine[ds]?|violation|penalt\w+|allegation\w*|alleged|fraud\w*|scandal|investigat\w+|recall|breach|complain\w*|toxic|layoffs?|resolution agreement|settle\w*|wrongful termination|child abuse|whistleblower|mixed up)\b', re.I)
REVIEW_SITE = re.compile(r'glassdoor|indeed\.|trustpilot|comparably|kununu|ambitionbox|jobstreet|seek\.|careerbliss|jobplanet|ratemyemployer|linkedin|facebook|zoominfo|leadiq|rocketreach', re.I)


def classify(items, name='', key='', no=None, pool=False):
    """{n: 'verified' | 'does_well'} for the evidence items that describe good work (2026-11-16: the source names the employer, at most MAX_VERIFIED verified and MAX_DOES_WELL does-well items per employer: the ones a summary of this size can carry and a writer can file)."""
    import negative_articles as NA
    nm = NA.tokens(name)
    out = {}
    seen = set()
    for x in items:
        hay = ' '.join(str(x.get(f) or '') for f in ('domain', 'url'))
        if REVIEW_SITE.search(hay):
            continue
        text = ' '.join(str(x.get(f) or '') for f in ('title', 'excerpt', 'passage'))
        if len(text) < 60 or not GOOD.search(text) or BAD.search(text[:700]):
            continue
        if nm and not any(t in (text + ' ' + hay).lower() for t in nm):
            continue
        dedupe = (x.get('domain') or '', (x.get('title') or '')[:40])
        if dedupe in seen:
            continue
        seen.add(dedupe)
        out[int(x.get('n') or 0)] = 'verified' if (FIGURE.search(text) or MARK.search(text)) else 'does_well'
    if no:
        out = {n: c for n, c in out.items() if (key, n) not in no}      # items a judge read and said are not accomplishments (item_judge.py) are not 'things the employer does'
    if pool:
        return out      # every candidate (the owner, 2026-11-18: every search result is judged now; there is no pool of 12)
    if hasattr(no, "required"):      # the shared judge (item_judge.Selector): the critical matching items are required
        return {n: out[n] for n in no.required(key, sorted(out))}
    nv = ng = 0
    kept = {}
    for n in sorted(out):
        if out[n] == 'verified' and nv < MAX_VERIFIED:
            kept[n] = 'verified'; nv += 1
        elif out[n] == 'does_well' and ng < MAX_DOES_WELL:
            kept[n] = 'does_well'; ng += 1
    return kept


def has_number(sentence):
    return bool(re.search(r'\d', CITE.sub('', sentence or ''))) or bool(YEAR.search(sentence or ''))


def number_order_violation(summary, cls=None):
    """After the first sentence, a sentence with no figure or year comes before one that has a figure or a year.
    With the evidence classification `cls` (the owner's popup, 2026-11-22: "verified first wins"), sentences that cite a verified item form their own group that always comes first, and the figure-first rule applies separately inside the verified group and inside the rest."""
    import lean_db as L
    sents = L.split_sentences(summary or '')[1:]
    if cls is None:
        groups = [sents]
    else:
        groups = [[x for x in sents if 'verified' in ({cls.get(int(n)) for n in CITE.findall(x)} - {None})], [x for x in sents if 'verified' not in ({cls.get(int(n)) for n in CITE.findall(x)} - {None})]]
    for grp in groups:
        seen_plain = False
        for s in grp:
            if has_number(s):
                if seen_plain:
                    return True
            else:
                seen_plain = True
    return False


def class_order_violation(summary, cls):
    """A sentence citing a does-well item stands above a sentence citing a verified item."""
    import lean_db as L
    seen_does_well = False
    for s in L.split_sentences(summary or '')[1:]:      # the opening what-it-does sentence is fixed first whatever it cites (2026-11-19)
        kinds = {cls.get(int(n)) for n in CITE.findall(s)} - {None}
        if 'verified' in kinds:
            if seen_does_well:
                return True
        elif 'does_well' in kinds:
            seen_does_well = True
    return False


def reordered(summary, cls):
    """First sentence stays; then verified-or-numbered sentences, then the rest, each group in its own order (a move, not a rewrite)."""
    import lean_db as L
    sents = L.split_sentences(summary or '')
    if len(sents) < 3:
        return summary
    head, rest = sents[0], sents[1:]

    def rank(s):
        kinds = {cls.get(int(n)) for n in CITE.findall(s)} - {None}
        num = has_number(s)
        if 'verified' in kinds and num:      # the owner's popup, 2026-11-22: verified first wins: every verified sentence comes before the rest; figure-first applies inside each group
            return 0
        if 'verified' in kinds:
            return 1
        if num:
            return 2
        return 3 if 'does_well' not in kinds else 4
    return ' '.join([head] + [s for _, _, s in sorted((rank(s), i, s) for i, s in enumerate(rest))])


_NO = {}


def _ic_one(row):
    """One employer's contribution to the audit (a tuple of counters and an optional example). Runs in a worker process."""
    import evidence as EV
    key, imp, name = row
    cls = classify(EV.items(key), name, key, _NO['sel'])
    no = 1 if number_order_violation(imp, cls or None) else 0
    if not cls:
        return (no, 0, 0, 0, 0, 0, 0, 0, 0, None)
    cited = {int(n) for n in CITE.findall(imp or '')}
    mv = [n for n, c in cls.items() if c == 'verified' and n not in cited]
    mg = [n for n, c in cls.items() if c == 'does_well' and n not in cited]
    cited_g = any(cls.get(n) == 'does_well' for n in cited)
    prio = 1 if (mv and cited_g) else 0      # a verified item is omitted while a does-well one is kept: the does-well category must be cut first
    cls_order = 1 if class_order_violation(imp, cls) else 0
    full = len(imp or '') + SENTENCE_ROOM > IMPACT_CAP
    capped = 1 if full else 0
    emp_v = miss_v = emp_g = miss_g = 0
    if not full:
        if mv:
            emp_v, miss_v = 1, len(mv)
        if mg:
            emp_g, miss_g = 1, len(mg)
    ex = {'key': key, 'verifiedMissing': mv[:3], 'doesWellMissing': mg[:3], 'impactChars': len(imp or '')} if ((mv or mg) and not full) else None
    return (no, 1, prio, cls_order, capped, emp_v, miss_v, emp_g, miss_g, ex)


def audit():
    """Chunks of 100 employers, in worker processes, with a 15-minute memory of the clean chunks (chunkmemo.py); the totals are the single-pass ones."""
    import lean_db as L
    import item_judge as IJ
    import chunkmemo as CM
    import os
    _NO['sel'] = IJ.selector('impact')
    vd = IJ.verdict_digests('impact')
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows = [(key, imp, name) for key, imp, name in s.execute('SELECT employer_key, ai_impact_summary, name FROM scraped_employer_cache') if key in G]
    s.close()
    res, st = CM.run('impact_coverage', rows, _ic_one, lambda r: f'{r[0]}|{r[1]}|{r[2]}|{vd.get(r[0], "")}', lambda x: x[0] == 0 and x[2] == 0 and x[3] == 0 and x[5] == 0 and x[7] == 0, max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], per_key=True, reach=(__file__, ['_ic_one'], 'impact_coverage'))
    with_items = 0
    miss_v = miss_g = emp_v = emp_g = capped = prio = num_order = cls_order = 0
    examples = []
    flagged_keys = []
    for no, wi, pr, co, cap, ev, mvn, eg, mgn, ex in res:
        num_order += no
        with_items += wi
        prio += pr
        cls_order += co
        capped += cap
        emp_v += ev
        miss_v += mvn
        emp_g += eg
        miss_g += mgn
        if ex:
            flagged_keys.append(ex['key'])
        if ex and len(examples) < 40:
            examples.append(ex)
    import flagged_out; flagged_out.write('impact', flagged_keys)
    return {'employersWithGoodWork': with_items, 'employersMissingVerified': emp_v, 'verifiedMissing': miss_v, 'employersMissingDoesWell': emp_g, 'doesWellMissing': miss_g, 'excusedByCap': capped,
            'verifiedOmittedForDoesWell': prio, 'doesWellAboveVerified': cls_order, 'numberOrderViolations': num_order, 'notFileableExempt': IJ.not_fileable_counts()['impact'], 'examples': examples, 'flaggedKeys': flagged_keys, 'chunks': st}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        r = audit()
        print(json.dumps(r) if '--json' in a else json.dumps({k: v for k, v in r.items() if k != 'examples'}, indent=1))
    elif a[:1] == ['numberorder']:      # lists the employers whose impact summary breaks the figure-and-date order (no evidence lookups: seconds, not minutes)
        import lean_db as L
        s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        G = L.visible_grades()
        for key, imp in s.execute('SELECT employer_key, ai_impact_summary FROM scraped_employer_cache'):
            if key in G and imp and number_order_violation(imp):
                print(key)
    elif a[:1] == ['fixorder']:      # fixorder [--apply]: for every impact summary with a does-well sentence ABOVE a verified one that a move cannot fix (the figure-first rule and the verified-first rule conflict), drops those does-well sentences (verified is cut last) and records the does-well items they carried as tried, not fileable (rule_rejected, reversible with addfacts.py reopen). Dry run unless --apply.
        import lean_db as L
        import evidence as EV
        import item_judge as _IJ
        import addfacts as _AF
        import vet as _VET
        s = sqlite3.connect(str(L.SERVER_DB), timeout=120)
        s.execute('PRAGMA busy_timeout=120000')
        _NO['sel'] = _IJ.selector('impact')
        G = L.visible_grades()
        plan, nmark, ndrop = [], 0, 0
        for key, imp, _nm in list(s.execute('SELECT employer_key, ai_impact_summary, name FROM scraped_employer_cache')):
            if key not in G or not imp:
                continue
            cls = classify(EV.items(key), _nm, key, _NO['sel'])
            if not cls or not class_order_violation(imp, cls):
                continue
            if reordered(imp, cls) != imp and sorted(reordered(imp, cls).split()) == sorted(imp.split()) and not class_order_violation(reordered(imp, cls), cls):
                continue      # a plain move fixes it (the reorder command does it)
            sents = L.split_sentences(imp)
            kinds = [{cls.get(int(n)) for n in CITE.findall(x)} - {None} for x in sents]
            last_v = max((i for i, k in enumerate(kinds) if 'verified' in k), default=-1)
            drop = [i for i in range(1, last_v) if 'does_well' in kinds[i] and 'verified' not in kinds[i]]
            if not drop:
                continue
            kept_cites = {int(n) for i, x in enumerate(sents) if i not in drop for n in CITE.findall(x)}
            marks = sorted({int(n) for i in drop for n in CITE.findall(sents[i]) if cls.get(int(n)) == 'does_well' and int(n) not in kept_cites})
            plan.append({'key': key, 'drop': [sents[i][:90] for i in drop], 'mark': marks})
            if '--apply' in a:
                for n_ in marks:
                    _AF.record_not_fileable(key, 'impactdoeswell', n_, 'rule_rejected', 'dropped: a does-well sentence with a figure above a verified one conflicts with the order rules (2026-11-22)', worker='fixorder')
                nmark += len(marks)
                ndrop += len(drop)
        print(json.dumps({'employers': len(plan), 'sentences': sum(len(x['drop']) for x in plan), 'items': sum(len(x['mark']) for x in plan), 'examples': plan[:3], 'applied': '--apply' in a}))
        (HERE / 'work' / 'fixorder_drops.json').write_text(json.dumps([{'key': x['key'], 'field': 'impact', 'prefix': d_} for x in plan for d_ in x['drop']]))
    elif a[:1] == ['orderdump']:      # orderdump KEY~A,KEY~B: per employer the impact sentences with the class of what they cite, and the omitted verified items' source text (read-only)
        import lean_db as L
        import evidence as EV
        import item_judge as _IJ
        s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        _NO['sel'] = _IJ.selector('impact')
        out = {}
        for key in [x.replace('~', ' ') for x in a[1].split(',')]:
            r = s.execute('SELECT ai_impact_summary, name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            items = EV.items(key)
            cls = classify(items, r[1], key, _NO['sel'])
            byn = {int(x.get('n') or 0): x for x in items}
            cited = {int(n) for n in CITE.findall(r[0] or '')}
            sents = L.split_sentences(r[0] or '')
            out[key] = {'chars': len(r[0] or ''), 'sentences': [{'i': i, 'text': x, 'kinds': sorted({cls.get(int(n)) or '?' for n in CITE.findall(x)})} for i, x in enumerate(sents)], 'verifiedOmitted': [{'n': n, 'title': str(byn[n].get('title') or '')[:100], 'url': str(byn[n].get('url') or '')[:120], 'date': str(byn[n].get('date') or ''), 'excerpt': str(byn[n].get('excerpt') or byn[n].get('passage') or '')[:420]} for n, c in cls.items() if c == 'verified' and n not in cited][:4]}
        print(json.dumps(out))
    elif a[:1] == ['orderlist']:      # orderlist: names the employers behind the class-order audit counts (read-only): prio = a verified item omitted while a does-well one is cited, order = a does-well sentence above a verified one
        import lean_db as L
        import evidence as EV
        import item_judge as _IJ
        s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        _NO['sel'] = _IJ.selector('impact')
        G = L.visible_grades()
        out = []
        for key, imp, _nm in list(s.execute('SELECT employer_key, ai_impact_summary, name FROM scraped_employer_cache')):
            if key not in G or not imp:
                continue
            cls = classify(EV.items(key), _nm, key, _NO['sel'])
            if not cls:
                continue
            cited = {int(n) for n in CITE.findall(imp)}
            mv = [n for n, c in cls.items() if c == 'verified' and n not in cited]
            cg = any(cls.get(n) == 'does_well' for n in cited)
            prio = bool(mv and cg)
            order = class_order_violation(imp, cls)
            if prio or order:
                out.append({'key': key, 'prio': prio, 'order': order, 'verifiedOmitted': mv[:4], 'chars': len(imp)})
        print(json.dumps(out))
    elif a[:1] == ['reorder']:
        import lean_db as L
        import evidence as EV
        s = sqlite3.connect(str(L.SERVER_DB), timeout=120)
        s.execute('PRAGMA busy_timeout=120000')
        d = sqlite3.connect(str(L.DB), timeout=120)
        import item_judge as _IJ
        _NO["sel"] = _IJ.selector("impact")
        only = {k.replace('~', ' ') for k in a[1:]}      # optional: restrict to named employers (~ for spaces): seconds instead of a scan of every employer's evidence
        G = L.visible_grades()
        n = 0
        for key, imp, _nm in list(s.execute("SELECT employer_key, ai_impact_summary, name FROM scraped_employer_cache")):
            if key not in G or not imp or (only and key not in only):
                continue
            cls = classify(EV.items(key), _nm, key, _NO["sel"])
            if number_order_violation(imp, cls) or class_order_violation(imp, cls):
                new = reordered(imp, cls)
                if new == imp or sorted(new.split()) != sorted(imp.split()):
                    print('SKIP', key, 'unchanged by the move' if new == imp else 'the move changed the words', flush=True)      # diagnostic (2026-11-19): why a violating summary is not fixed by a move
                if new != imp and sorted(new.split()) == sorted(imp.split()):
                    import vet as _VET
                    if _VET.handled(key, {'impact': new}, 'impact_reorder', s):      # staged for a rescore (the owner, 2026-11-16)
                        continue
                    s.execute('UPDATE scraped_employer_cache SET ai_impact_summary = ? WHERE employer_key = ?', (new, key))
                    d.execute('UPDATE answers SET impact_summary = ? WHERE key = ?', (new, key))
                    n += 1
                    s.commit()      # optimize go green (2026-11-19): commit per employer: the next employer's vet.handled writes on its own connections and waited on these uncommitted updates (a self-deadlock holding the write lock)
                    d.commit()
        s.commit(); d.commit()
        print(f'reordered {n} impact summaries')
    else:
        print(__doc__)
