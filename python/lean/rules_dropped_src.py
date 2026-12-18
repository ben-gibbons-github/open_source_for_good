"""Rules mined from the error queue (the owner, 2026-12-03), kinds source / allegation / other / ranking. Triage tools live here too.
  python/lean/rules_dropped_src.py triage OUT.json   every unreviewed row of those kinds: which existing rules (style_rules findings, lawsuit_rules, rule_book) flag its stored sentence
  python/lean/rules_dropped_src.py selftest"""
import json
import re
import sys
import sqlite3
KINDS = ('source', 'allegation', 'other', 'ranking')


def existing_hits(key, field, sentence):
    """Names of every existing rule that flags the sentence when it stands alone in a scratch summary."""
    import style_rules as SR
    import lawsuit_rules as LR
    out = set()
    try:
        src = SR.sources_of(key)
        out |= set(LR.rules_for(sentence, src, SR._name_of(key) or None))
    except Exception:
        pass
    try:
        import rule_book as RB
        out |= set(RB.hits(sentence))
    except Exception:
        pass
    try:
        texts = {'org': '', 'impact': '', 'qol': ''}
        texts[field if field in texts else 'org'] = sentence
        try:
            loc = SR._locales().get(key, 'us')
        except Exception:
            loc = 'us'
        f = SR.findings(texts, loc, SR.sources_of(key), SR._name_of(key), key)
        for r, items in f.items():
            if any(isinstance(x, (tuple, list)) and len(x) >= 2 and x[1] == sentence for x in items):
                out.add(r)
    except Exception:
        pass
    return sorted(out)


def triage(out_path):
    import dropped_queue as Q
    c = Q.conn()
    rows = c.execute('SELECT rowid, key, field, sentence, failure_kind, failure_note FROM dropped_sentences WHERE reviewed = 0 AND failure_kind IN (%s)' % ','.join('?' * len(KINDS)), KINDS).fetchall()
    c.close()
    res = {}
    for i, key, field, s, kind, note in rows:
        res[i] = existing_hits(key, field, s)
    json.dump(res, open(out_path, 'w'))
    from collections import Counter
    cnt = Counter(r for v in res.values() for r in v)
    print(json.dumps({'rows': len(rows), 'withHit': sum(1 for v in res.values() if v), 'rules': cnt.most_common(60)}))


# ---- the rules (read by style_rules.findings through findings(); the pull drops each sentence, tool dropdead) -------------------------------------------------------------------------------------------
# Each rule: a lawsuit / layoff / breach / death claim whose EVERY cited stored source is on a host the Haiku reputable check failed again and again (error-queue rows, 2026-12-03) and that no live sentence rests on
# and passed its checks. A pure function of the sentence and its cited stored sources.
RULES = ('claim_source_unnamed', 'ranking_self','undated_filedstamp','src_reviewsite','src_lawfirm_site', 'src_student_press', 'src_aggregator_vendor', 'src_union_only', 'src_newswire_lawfirm')
REVIEW_SITES = set('glassdoor.com glassdoor.co.in glassdoor.co.uk glassdoor.ca thelayoff.com indeed.com indeed.co.uk comparably.com kununu.com ambitionbox.com'.split())      # a workplace-review page is no source for a lawsuit, layoff or breach
LAWFIRM_LABEL = re.compile(r'(?:lawfirm|lawgroup|lawyers?|legalgroup|attorneys?|[a-z]{3,}law)$')
LAWFIRM_NOT = {'findlaw', 'caselaw', 'bloomberglaw', 'courtlistener', 'casetext', 'lexislaw'}
LAWFIRM_HOSTS = set('emeryreddy.com eghbalilawfirm.com blbglaw.com lawbrandmeyer.com almeidalawgroup.com morelaw.com stlawyers.ca bfalaw.com bamlawca.com rplegalgroup.com databreachlegalcenter.com lawfold.com justice.org outtengolden.com atlantictitlefirm.com'.split())
STUDENT_PRESS = set('''badgerherald.com sjuhawknews.com comenian.org bvnwnews.com quchronicle.com trinitytripod.com uwmpost.com thepolypost.com theithacan.org montanakaimin.com lvcampustimes.org willamettecollegian.com
cornellsun.com browndailyherald.com redwoodbark.org thedp.com temple-news.com northernstar.info collegiatetimes.com usforacle.com tsl.news thepirateer.com miscellanynews.org mainecampus.com huntnewsnu.com dbknews.com
dailyutahchronicle.com csulauniversitytimes.com commonwealthtimes.org columbiaspectator.com uwire.com southkernsol.org tech.caltech.edu'''.split())      # student-run campus papers (dailycal.org, stanforddaily.com, dailybruin.com are left out: a live sentence on each passed its checks)
VENDOR_LISTINGS = set('''cabia.org accessibility.com medicalrecords.com docketnexus.com patsnap.com stratrix.com teardown.ai citizenportal.ai databreachcost.com courtdocket.org ground.news newsbeep.com moneytrackerdaily.com
bitdefender.com blog.cloudticity.com layoffhedge.com thelayoffclub.com sounderdata.com usaherald.com usaartnews.com cetient.com hallapproved.com eosguidehub.com ncbclastmonth.com ipverse.greyb.com netsec.news cyberpress.org violationtracker.goodjobsfirst.org
en.wikipedia.org'''.split())      # settlement / docket / breach / layoff listings and vendor blogs compiled by a third party that is no court, regulator or recognised outlet
UNION_SITES = set('unitetheunion.org newsguild.org nwlaborpress.org laborcurrent.com seiu-uhw.org cupe.ca nteu.au gmb.org.uk educationminnesota.org'.split())      # a union's own account of its dispute (cwa-union.org and nationalnursesunited.org are left out: a live sentence on each passed)
NEWSWIRES = set('prnewswire.com globenewswire.com newswire.ca accessnewswire.com businesswire.com einpresswire.com'.split())
LAWFIRM_RELEASE = re.compile(r'\bLLP\b|\bLaw (?:Group|Firm|Offices?)\b|\bP\.?C\.?\b[^.]{0,40}\battorneys?\b|\battorneys? at law\b|\bshareholder (?:alert|rights)\b|\binvestors? (?:who|that) (?:suffered|lost|purchased|bought)\b|\bhas opened an investigation\b|\bclass period\b|\bPomerantz\b|\bRosen Law\b|\bLevi & Korsinsky\b|\bFaruqi\b|\bBragar Eagel\b|\bSchubert Jonckheer\b|\bClaimsFiler\b|\bKahn Swick\b|\bJohnson Fistel\b', re.I)


SELF_RANK = re.compile(r"\b(?:its|the|their)\s+(?:single\s+)?(?:most (?:serious|significant|severe|notable|important|damaging)|largest|biggest|gravest|worst|main|top)\b[^.\[]{0,40}\b(?:matters?|records?|events?|incidents?|breach|layoffs?|cases?|findings?|workforce cut|recorded|reported|news|lawsuit|settlement|fine|penalty)\b|\brecords? that matters? most\b|\bmost serious (?:event|matter|record)\b", re.I)
RANK_WORD = re.compile(r'\b(?:most serious|most significant|most severe|largest|biggest|gravest|worst|main|top|most important|matters most)\b', re.I)
NAMES_SOURCE = re.compile(r"according to\b|\b[a-z0-9-]+\.(?:com|org|net|gov|edu|co|io|ca|uk|news|law|info)\b|\b(?:[Aa]n?|[Tt]he|[Ii]ts|[Tt]heir|[Oo]ur)\b[^.\[]{0,40}\b(?:page|report|article|record|listing|release|notice|filing|opinion|alert|order|docket|statement|complaint|website|brochure|newsletter|bulletin|journal|survey|tracker|register|database|decision|judgment|ruling|letter|petition|announcement|post|newspaper|outlet|press)\b|\b[A-Z][\w.&'’-]*(?:\s+[A-Z][\w.&'’-]*){0,4}\s+(?:says|said|reports|reported|notes|noted|states|stated|lists|listed|shows|showed|found|finds|describes|described|records|recorded|published|announced|alleges|alleged|claims|claimed|wrote|writes|quotes|identified)\b")
UNNAMED_REPORT = re.compile(r"^\W*(?:reports|press reports|local press|media reports|news reports|local media)\b[^.]{0,30}\b(?:say|said|report|reports|reported)\b|\b(?:was|were|is|are|has been|have been) (?:widely |publicly )?reported\b(?! (?:by|in|on)\b)|^\W*[^.]{0,80}\b(?:local press|the local press|local media|the press)\b[^.]{0,20}\b(?:reports?|reported)\b", re.I)
FILED_STAMP =re.compile(r'\b(?:Date )?Filed:?\s*(?:on\s*)?(?:\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2}|[A-Z][a-z]{2,8}\.? \d{1,2}, ?\d{4})')


def _in_set(host, hosts):
    return any(host == h or host.endswith('.' + h) for h in hosts)


def _lawfirm_host(host):
    return _in_set(host, LAWFIRM_HOSTS)      # the explicit list only: a label pattern flagged Westlaw, The Lawyer and Above the Law pages that passed every check


def findings(sents, sources, add, cites, strip_cites, is_claim):
    """Same arguments as source_rules.findings."""
    if not sources:
        return
    for f, ss in sents.items():
        for s in ss:
            nums = cites(s)
            cited = [sources[n] for n in nums if n in sources]
            if not cited or len(cited) != len(nums) or not is_claim(f, s):
                continue
            hosts = [_host(c) for c in cited]
            if SELF_RANK.search(strip_cites(s)) and not any(RANK_WORD.search(' '.join(str(c.get(k) or '') for k in ('title', 'excerpt', 'passage'))) for c in cited):
                add('ranking_self', (f, s))      # the sentence ranks the employer's own matters ("its most serious matter", "its largest record") and no cited source makes that ranking: the writer's own judgement
                continue
            if UNNAMED_REPORT.search(strip_cites(s)) and not NAMES_SOURCE.search(strip_cites(s)):
                add('claim_source_unnamed', (f, s))      # a lawsuit / layoff / breach / death claim that says nothing about where it comes from ("was reported", "Reports say"): the attribution rule wants the source named
                continue
            if re.search(r'\bundated (?:source|page)\b|\ban undated\b', strip_cites(s), re.I) and all(FILED_STAMP.search(' '.join(str(c.get(k) or '') for k in ('title', 'excerpt', 'passage'))) for c in cited):
                add('undated_filedstamp', (f, s))      # the sentence calls its source undated and the cited court page shows "Filed 11/09/23": the date was there to give
                continue
            if all(_in_set(h, REVIEW_SITES) for h in hosts):
                if re.search(r'\b(?:replies|reply|responded|responds)\b', strip_cites(s), re.I):      # the employer's own reply on a review page is a statement of the employer's, not a claim resting on a review
                    continue
                add('src_reviewsite', (f, s))
            elif all(_lawfirm_host(h) for h in hosts):
                if not re.search(r'\b(?:court (?:filing|record|document)|complaint|docket|opinion|ruling|filing)\b', strip_cites(s), re.I):      # a law firm hosting the court's own document, named as such, is a copy of that record
                    add('src_lawfirm_site', (f, s))
            elif all(_in_set(h, STUDENT_PRESS) for h in hosts):
                add('src_student_press', (f, s))
            elif all(_in_set(h, VENDOR_LISTINGS) for h in hosts):
                add('src_aggregator_vendor', (f, s))
            elif all(_in_set(h, UNION_SITES) for h in hosts):
                add('src_union_only', (f, s))
            elif all(_in_set(h, NEWSWIRES) for h in hosts) and all(LAWFIRM_RELEASE.search(' '.join(str(c.get(k) or '') for k in ('title', 'excerpt', 'passage'))) for c in cited):
                add('src_newswire_lawfirm', (f, s))


def _cites(s):
    import lean_db as L
    return [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]


def _host(src):
    import source_rules as S
    return S._host(src)


def live_sentences():
    import lean_db as L
    import lawsuits as W
    d = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    vis = set(L.visible_grades())
    for key, a1, i1, q1, nm in d.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary, name FROM scraped_employer_cache').fetchall():
        if key not in vis:
            continue
        for f, t in (('org', a1), ('impact', i1), ('qol', q1)):
            for s in W.ts_split(t or ''):
                yield key, nm or '', f, s


def hostreport(out_path):
    """Aggregate the all-cited host sets of the remaining failing rows against the live claim sentences."""
    import dropped_queue as Q
    import style_rules as SR
    import lawsuits as W
    from collections import Counter
    c = Q.conn()
    rows = c.execute('SELECT rowid, key, field, sentence FROM dropped_sentences WHERE reviewed = 0 AND failure_kind IN (%s)' % ','.join('?' * len(KINDS)), KINDS).fetchall()
    c.close()
    fail = Counter()
    for i, key, f, s in rows:
        srcs = SR.sources_of(key)
        hs = tuple(sorted({_host(srcs[n]) for n in _cites(s) if n in srcs}))
        fail[hs] += 1
    live = Counter()
    for key, nm, f, s in live_sentences():
        if not (W.is_lawsuit(s) or W.is_event(f, s)):
            continue
        srcs = SR.sources_of(key)
        hs = tuple(sorted({_host(srcs[n]) for n in _cites(s) if n in srcs}))
        live[hs] += 1
    res = [[list(h), n, live.get(h, 0)] for h, n in fail.most_common(150)]
    json.dump(res, open(out_path, 'w'))
    for r in res[:70]:
        print(r)


def livestat(hosts_json):
    """Per single-host set of the failing rows: live claim sentences resting on that host alone, how many a majority of their Haiku checks called not reputable, how many every check passed."""
    import style_rules as SR
    import lean_db as L
    import lawsuits as W
    want = {h[0] for h, n, l in json.load(open(hosts_json)) if len(h) == 1}
    ld = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=120)
    stat = {}
    for key, nm, f, s in live_sentences():
        if not (W.is_lawsuit(s) or W.is_event(f, s)):
            continue
        srcs = SR.sources_of(key)
        hs = {_host(srcs[n]) for n in _cites(s) if n in srcs}
        if len(hs) != 1 or next(iter(hs)) not in want:
            continue
        h = next(iter(hs))
        r = ld.execute('SELECT COUNT(*), SUM(reputable = 0) FROM lawsuit_haiku WHERE sha IN (SELECT sha FROM checked_sentences WHERE key = ? AND sentence = ?)', (key, s)).fetchone()
        n, bad = r[0] or 0, r[1] or 0
        st = stat.setdefault(h, [0, 0, 0, 0])
        st[0] += 1
        if n:
            st[1] += 1
            st[2] += bad * 2 >= n
            st[3] += bad == 0
    for h, st in sorted(stat.items(), key=lambda x: -x[1][0]):
        print(h, 'live', st[0], 'checked', st[1], 'majority-not-reputable', st[2], 'all-pass', st[3])


def dump(out_path):
    """One TSV line per unreviewed row of the kinds: id, kind, key, cited hosts (comma, '+' when a cited number has no stored source), sentence, note."""
    import dropped_queue as Q
    import style_rules as SR
    c = Q.conn()
    rows = c.execute('SELECT rowid, failure_kind, key, field, sentence, failure_note FROM dropped_sentences WHERE reviewed = 0 AND failure_kind IN (%s)' % ','.join('?' * len(KINDS)), KINDS).fetchall()
    c.close()
    with open(out_path, 'w') as fh:
        for i, kind, key, f, s, note in rows:
            srcs = SR.sources_of(key)
            nums = _cites(s)
            hs = sorted({_host(srcs[n]) for n in nums if n in srcs})
            miss = '+' if any(n not in srcs for n in nums) else ''
            fh.write('\t'.join([str(i), kind, key, ','.join(hs) + miss, s.replace('\n', ' '), note.replace('\n', ' ').replace('\t', ' ')]) + '\n')
    print(len(rows))


def live(n=8):
    """Every live claim sentence one of the rules flags, with its Haiku outcome (all must be few: a live sentence is one that survived)."""
    import style_rules as SR
    import lean_db as L
    import lawsuits as W
    ld = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=120)
    cnt, shown = {}, {}
    isc = lambda f_, s_: W.is_lawsuit(s_) or W.is_event(f_, s_)
    for key, nm, f, s in live_sentences():
        out = []
        findings({f: [s]}, SR.sources_of(key), lambda r, i: out.append(r), _cites, SR.strip_cites, isc)
        for r in out:
            cnt[r] = cnt.get(r, 0) + 1
            if shown.get(r, 0) < n:
                shown[r] = shown.get(r, 0) + 1
                row = ld.execute('SELECT COUNT(*), SUM(reputable = 0) FROM lawsuit_haiku WHERE sha IN (SELECT sha FROM checked_sentences WHERE key = ? AND sentence = ?)', (key, s)).fetchone()
                print(r, '|', key, f'checks={row[0]} rep0={row[1]}', '|', s[:260])
    print(json.dumps(cnt))


def mark_own(extra_kinds=()):
    """Mark every unreviewed row of the kinds that one of THIS module's rules flags, with that rule (dropped_queue.mark re-runs it on the stored sentence and refuses a row it does not flag)."""
    import dropped_queue as Q
    import style_rules as SR
    import lawsuits as W
    c = Q.conn()
    rows = c.execute('SELECT rowid, key, field, sentence FROM dropped_sentences WHERE reviewed = 0 AND failure_kind IN (%s)' % ','.join('?' * len(KINDS)), KINDS).fetchall()
    c.close()
    isc = lambda f_, s_: W.is_lawsuit(s_) or W.is_event(f_, s_)
    by = {}
    for i, key, f, s in rows:
        out = []
        findings({f: [s]}, SR.sources_of(key), lambda r, it: out.append(r), _cites, SR.strip_cites, isc)
        if out:
            by.setdefault(out[0], []).append(i)
    for r, ids in by.items():
        print(r, json.dumps(Q.mark(ids, r, 'rules_dropped_src.py: every cited source is on the rule\'s host list (error queue, 2026-12-03)')))


def selftest():
    """Problems (empty = proven): each rule flags its shape; the neighbouring shapes it must leave alone are not flagged."""
    problems = []
    strip = lambda s: re.sub(r'\s*\[[\d,\s\]\[]+\]', '', s).strip()
    cites = lambda s: [int(x) for x in re.findall(r'\[(\d+)\]', s)]

    def src(n, dom, title='t', excerpt='e'):
        return {n: {'n': n, 'domain': dom, 'url': f'https://{dom}/x', 'title': title, 'excerpt': excerpt}}
    base = 'In 2025 a class action lawsuit was filed against Acme Widgets, according to a {} page [1].'
    cases = [
        ('src_reviewsite', True, base.format('glassdoor.com'), src(1, 'glassdoor.com')),
        ('src_reviewsite', False, base.format('reuters.com'), src(1, 'reuters.com')),
        ('src_lawfirm_site', True, base.format('eghbalilawfirm.com'), src(1, 'eghbalilawfirm.com')),
        ('src_lawfirm_site', False, base.format('law.justia.com'), src(1, 'law.justia.com')),
        ('src_lawfirm_site', False, base.format('caselaw.findlaw.com'), src(1, 'caselaw.findlaw.com')),
        ('src_student_press', True, base.format('badgerherald.com'), src(1, 'badgerherald.com')),
        ('src_student_press', False, base.format('dailycal.org'), src(1, 'dailycal.org')),
        ('src_aggregator_vendor', True, base.format('cabia.org'), src(1, 'cabia.org')),
        ('src_aggregator_vendor', False, base.format('pacermonitor.com'), src(1, 'pacermonitor.com')),
        ('src_union_only', True, base.format('unitetheunion.org'), src(1, 'unitetheunion.org')),
        ('src_union_only', False, base.format('cwa-union.org'), src(1, 'cwa-union.org')),
        ('src_newswire_lawfirm', True, base.format('prnewswire.com'), src(1, 'prnewswire.com', 'Rosen Law Firm announces', 'Rosen Law Firm, P.A. reminds investors')),
        ('src_newswire_lawfirm', False, base.format('prnewswire.com'), src(1, 'prnewswire.com', 'Acme Widgets announces results', 'Acme Widgets today announced results')),
    ]
    for rule, want, sentence, sources in cases:
        got = []
        findings({'org': [sentence]}, sources, lambda r, i: got.append(r), cites, strip, lambda f, s: True)
        if (rule in got) != want:
            problems.append(f'{rule} {"should flag" if want else "must not flag"}: {sentence[:80]} (got {got})')
    for want, ex in ((True, 'Order. Filed 11/09/23. Case dismissed.'), (False, 'Order. Case dismissed.')):
        got = []
        findings({'org': ['A federal order names Acme Widgets as defendant, in an undated source [1].']}, src(1, 'courtlistener.com', 't', ex), lambda r, i: got.append(r), cites, strip, lambda f, s: True)
        if ('undated_filedstamp' in got) != want:
            problems.append(f'undated_filedstamp want {want} for {ex!r}, got {got}')
    for want, ex, sent in ((True, 'Acme laid off 40 workers in 2024.', 'Its largest record is a 2024 layoff of 40 workers at Acme Widgets, according to a dallasnews.com page [1].'),
                           (False, 'Acme made its largest layoff in company history, 40 workers, in 2024.', 'Its largest record is a 2024 layoff of 40 workers at Acme Widgets, according to a dallasnews.com page [1].'),
                           (False, 'Acme laid off 40 workers in 2024.', 'A 2024 layoff of 40 workers at Acme Widgets is on record, according to a dallasnews.com page [1].')):
        got = []
        findings({'org': [sent]}, src(1, 'dallasnews.com', 't', ex), lambda r, i: got.append(r), cites, strip, lambda f, s: True)
        if ('ranking_self' in got) != want:
            problems.append(f'ranking_self want {want} for {sent[:50]!r} / {ex!r}, got {got}')
    for want, sent in ((True, 'A 2008 card-data breach at a dining vendor of Acme Widgets was reported [1].'), (True, 'Local press in 2026 reports layoffs at Acme Widgets [1].'),
                       (False, 'A 2008 card-data breach at a dining vendor of Acme Widgets was reported by the Dallas Morning News [1].'), (False, 'A Reuters report says Acme Widgets laid off 40 workers [1].')):
        got = []
        findings({'org': [sent]}, src(1, 'example.com'), lambda r, i: got.append(r), cites, strip, lambda f, s: True)
        if ('claim_source_unnamed' in got) != want:
            problems.append(f'claim_source_unnamed want {want} for {sent[:60]!r}, got {got}')
    got = []      # a claim that also cites a court page is not flagged; a non-claim sentence is not flagged
    findings({'org': ['In 2025 a class action lawsuit was filed against Acme Widgets, according to a glassdoor.com page [1][2].']}, {**src(1, 'glassdoor.com'), **src(2, 'courtlistener.com')}, lambda r, i: got.append(r), cites, strip, lambda f, s: True)
    findings({'org': [base.format('glassdoor.com')]}, src(1, 'glassdoor.com'), lambda r, i: got.append(r), cites, strip, lambda f, s: False)
    if got:
        problems.append(f'mixed-source or non-claim sentence flagged: {got}')
    return problems


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['triage']:
        triage(a[1])
    elif a[:1] == ['hostreport']:
        hostreport(a[1])
    elif a[:1] == ['mark-own']:
        mark_own()
    elif a[:1] == ['live']:
        live()
    elif a[:1] == ['dump']:
        dump(a[1])
    elif a[:1] == ['livestat']:
        livestat(a[1])
    elif a[:1] == ['selftest']:
        print(json.dumps(selftest()))
    else:
        print(__doc__)
