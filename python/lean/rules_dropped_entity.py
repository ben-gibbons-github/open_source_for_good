"""Rules from the dropped-sentence error queue, kinds entity and date (the owner's flow, 2026-12-03: flagged by a Haiku -> dropped -> inspected -> a NEW RULE refuses the same error). Pure functions of a sentence and the
stored sources it cites; style_rules.findings calls entity_findings3 (one hook line); the pull drops the sentence (tool dropdead).
  entity_caption_other        a lawsuit sentence whose every cited source is a court record captioned "A v. B" and none of them (title, excerpt, cached page) holds any distinctive word of the employer's name: another case.
                              Government bodies (sued under an officer's name) are never judged.
  entity_aggregator_warning   a cited docket aggregator prints that it groups records by name and the parties may be different: the source cannot show the case is the employer's.
Tools:
  analyze KIND [OUT]    read-only: which EXISTING rules flag each unreviewed queue row of that failure kind (writes {id: [rules]})
  markall KIND R1,R2    marks the queue rows the analysis says each rule flags (dropped_queue.mark validates)
  probe                 which queue rows (any kind) and which live sentences the new rules flag
  selftest
"""
import json
import re
import sqlite3
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import entity_rules as ER

COURT_HOSTS = ('justia.com', 'courtlistener.com', 'casetext.com', 'pacermonitor.com', 'govinfo.gov', 'casemine.com', 'vlex', 'leagle.com', 'findlaw.com', 'anylaw.com', 'docketbird.com', 'unicourt.com', 'midpage.ai', 'trellis.law', 'docketalarm.com', 'docketnexus.com', 'casebriefs', 'courtwatch', 'law360.com/cases')
CAPTION = re.compile(r"^\s*(?P<a>[^|]{3,140}?)\s+(?:v\.?|vs\.?)\s+(?P<b>[^|,:(–—-]{3,140}?)\s*(?:[,|:(–—]|\s-\s|$)", re.I)
WARNING = re.compile(r"\b(?:may|might|could)\s+(?:be\s+)?(?:different|other|unrelated)\s+(?:parties|entities|companies|organi[sz]ations|people)\b|\b(?:share|shares|sharing)\s+(?:the\s+)?same\s+name\b|\bsame\s+name\s+(?:but|may|might|could)\b|\bgroups?\s+(?:records|cases|filings|dockets)\s+by\s+name\b|\bnot\s+necessarily\s+(?:the\s+)?same\s+(?:party|parties|person|entity|company)\b", re.I)
_GEN = None
PARTYWORDS = {'inc', 'llc', 'ltd', 'corp', 'corporation', 'co', 'company', 'the', 'of', 'and', 'et', 'al', 'plc', 'lp', 'llp', 'pllc', 'na', 'usa', 'us', 'united', 'states', 'america', 'american'}


def _host(c):
    return (str(c.get('url') or '') + ' ' + str(c.get('domain') or '')).lower()


def _distinct(name):
    """The employer's distinctive name stems (first 5 letters of each word that is not a generic word), over every '|' alternative."""
    out = []
    for alt in [a for a in re.split(r'\s*\|\s*', name or '') if a.strip()]:
        ds = {t[:5] for t in ER._tokens(re.sub(r'\([^)]*\)', ' ', alt)) if len(t) > 2 and t not in ER.GENERIC and t not in PARTYWORDS}
        if not ds:
            return []
        out.append(ds)
    return out


def caption_other(cited, name, cached_text):
    """The caption of a cited court record when EVERY cited source is a captioned court record ('A v. B' title) and none of them (title, excerpt, cached text) holds any distinctive word of the employer's name: the record is another case.
    '' otherwise. Federal agencies and other employers whose cases are captioned by an official's name carry no distinctive words in common with it, so a name with fewer than 1 distinctive stem or an agency / government name is not judged."""
    alts = _distinct(name)
    if not alts or not cited:
        return ''
    if re.search(r'\b(?:department|agency|state of|city of|county|commonwealth|government|ministry|bureau|office of|secretary|commissioner|authority|board of)\b', name or '', re.I):
        return ''      # a government body is sued under its officer's name (Powers v. McDonough): the caption does not carry its name
    cap = ''
    for c in cited:
        if not any(h in _host(c) for h in COURT_HOSTS):
            return ''
        m = CAPTION.match(str(c.get('title') or ''))
        if not m:
            return ''
        blob = (' '.join(str(c.get(f) or '') for f in ('title', 'excerpt', 'passage')) + ' ' + (cached_text(c.get('url') or '') if cached_text else '')).lower()
        for ds in alts:
            if any(d in blob or d in re.sub(r'[^a-z0-9]', '', blob) for d in ds):
                return ''
        cap = cap or (m.group('a').strip() + ' v. ' + m.group('b').strip())
    return cap


def aggregator_warning(cited):
    """The warning a cited docket aggregator prints about its own name matching ('records are grouped by name and may be different parties'); '' when none."""
    for c in cited:
        if any(h in _host(c) for h in ('docketnexus', 'unicourt', 'pacermonitor', 'trellis', 'docketbird', 'docketalarm', 'courtlistener', 'justia')):
            m = WARNING.search(' '.join(str(c.get(f) or '') for f in ('title', 'excerpt', 'passage')))
            if m:
                return m.group(0)
    return ''


PLACES = {t for s in ER.US_STATES for t in re.findall(r'[a-z]+', s.lower())} | {'canada', 'ontario', 'texas', 'london', 'england', 'scotland', 'wales', 'ireland', 'australia', 'europe', 'asia'}
LEGAL = {'inc', 'llc', 'ltd', 'limited', 'corp', 'corporation', 'co', 'company', 'plc', 'lp', 'llp', 'pllc', 'pc', 'pa', 'na', 'gmbh', 'ag', 'sa', 'bv', 'incorporated', 'the', 'of', 'and', 'dba'}
EXT_SKIP = {'services', 'service', 'group', 'holdings', 'international', 'global', 'enterprises', 'systems', 'solutions', 'industries', 'operations', 'management', 'partners', 'associates', 'foundation', 'usa', 'america', 'north', 'south', 'east', 'west', 'central', 'national', 'regional', 'american', 'united', 'states', 'department', 'authority'}


def defendant_extended(sentence, name, cited_blob):
    """The defendant phrase of a lawsuit sentence ("against X", "sued X") when it holds every distinctive word of the employer's name AND a distinctive word of its own (APTIM Federal Services for APTIM, Danville Services of Nevada for
    Danville Services, UW Health Transformations for UW Health): a named subsidiary / unit, not the employer. '' when the sentence or a cited source states a relation or the cited text holds the employer's bare name beside it."""
    import lawsuit_rules as LR
    import lawsuit_haiku as LH
    bare = re.sub(r'\[[\d,\s\]\[]+\]', '', sentence)
    dm = LR.DEFENDANT.search(bare)
    if not dm or ER.RELATION.search(bare):
        return ''
    ph = dm.group(1)
    pre = bare[:dm.start()].lower()
    emp = [t for t in LH._tokens(name)]
    if not emp or any(t in pre for t in emp):
        return ''
    pt = [w for w in re.findall(r"[a-z0-9]+", ph.lower().replace('’', "'").replace("'s", ''))]
    pset = set(pt)
    if not all(t in pset for t in emp):
        return ''
    extra = [t for t in pt if len(t) >= 3 and t not in emp and t not in LEGAL and t not in EXT_SKIP and t not in ER.GENERIC and t not in ER.LEVEL_WORDS and not t.isdigit()]
    if not extra or ER.RELATION.search(cited_blob):
        return ''
    if not all(t in PLACES for t in extra):
        return ''
    return ph


REL_CUE = re.compile(r"\b(?:this week|last week|this month|last month|earlier this (?:week|month|year)|yesterday|today|on (?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)|(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday) (?:morning|afternoon|night)|last (?:Monday|Tuesday|Wednesday|Thursday|Friday|year|spring|summer|fall|winter)|this year|recently|just announced)\b", re.I)
_Y = re.compile(r'(?<![\d$,.\-/])((?:19|20)\d\d)(?![\d,%]|\s?(?:employees|workers|jobs|people|patients|staff|cases))')
_MONS = 'January February March April May June July August September October November December'.split()
GARBLED = re.compile(r"\b(?:on|dated|reported on|filed on)\s+\d{1,2}\s+(?:19|20)\d\d\b(?!\s+(?:employees|workers|jobs))|\bin\s+(?:" + '|'.join(_MONS) + r")\s+and\s+(?:19|20)\d\d\b")


def relative_only_year(sentence, cited, cached_text):
    """The year an event sentence states when no cited source's own text (title, excerpt, passage, cached page) holds it and a cited excerpt dates its event only relatively ("this week", "last week", "on Monday"): the year came
    from the stored page date, which dates the article, not the event. '' otherwise."""
    bare = re.sub(r'\[[\d,\s\]\[]+\]', '', sentence)
    if re.search(r'\b(?:dated|updated|published|posted|article from|report from|page from|reported (?:on|in)|news report (?:on|from)|according to [^.]{0,80}\b(?:19|20)\d\d)\b', bare, re.I) or re.search(r'\b(?:19|20)\d\d (?:report|page|article|notice|news)\b', bare, re.I):
        return ''      # the sentence dates the PAGE (its marker), not the event: allowed
    years = set(_Y.findall(bare))
    if len(years) != 1 or not cited:
        return ''
    y = next(iter(years))
    cue = False
    for c in cited:
        txt = ' '.join(str(c.get(f) or '') for f in ('title', 'excerpt', 'passage'))
        if len(txt) < 120:
            return ''      # a stub: nothing is compared
        full = txt + ' ' + (cached_text(c.get('url') or '') if cached_text else '')
        if y in full:
            return ''
        if REL_CUE.search(txt):
            cue = True
    return y if cue else ''


def garbled_date(sentence):
    m = GARBLED.search(re.sub(r'\[[\d,\s\]\[]+\]', '', sentence))
    return m.group(0) if m else ''


def entity_findings3(sents, sources, name, add, W, strip_cites, cached_text=None):
    if not sources or not name:
        return
    for f, ss in sents.items():
        for s in ss:
            cited = ER._cited(s, sources, strip_cites)
            if not cited or not (W.is_lawsuit(s) or W.is_event(f, s)):
                continue
            cap = caption_other(cited, name, cached_text) if W.is_lawsuit(s) else ''
            if cap:
                add('entity_caption_other', (f, s, cap))
            if W.is_lawsuit(s):
                de = defendant_extended(s, name, " ".join(str(c.get(f_) or "") for c in cited for f_ in ("title", "excerpt", "passage")))
                if de and os.environ.get("RDE_EXTENDED"):
                    add("entity_defendant_extended", (f, s, de))
            w = aggregator_warning(cited)
            if w:
                add('entity_aggregator_warning', (f, s, w))


FILED = re.compile(r"\b(?:Filed|Date Filed|Entered|Signed)[:\s]+(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])/(?:\d{2}|(?:19|20)\d\d)\b", re.I)


def undated_but_filed(sentence, cited):
    """The 'Filed MM/DD/YY' stamp of a cited court record when the sentence calls its source undated (the record dates itself)."""
    if not re.search(r'\bundated\b', sentence, re.I):
        return ''
    for c in cited:
        if not any(h in _host(c) for h in COURT_HOSTS):
            continue
        m = FILED.search(' '.join(str(c.get(f) or '') for f in ('title', 'excerpt', 'passage')))
        if m:
            return m.group(0)
    return ''


def date_findings3(sents, sources, name, add, W, strip_cites, cached_text=None):
    """date_relative_only_year, date_garbled_text (see relative_only_year, garbled_date)."""
    for f, ss in sents.items():
        for s in ss:
            if sources:
                uf = undated_but_filed(s, ER._cited(s, sources, strip_cites))
                if uf:
                    add('date_undated_filed', (f, s, uf))
            g = garbled_date(s)
            if g:
                add('date_garbled_text', (f, s, g))
            if not sources:
                continue
            cited = ER._cited(s, sources, strip_cites)
            if cited and (W.is_lawsuit(s) or W.is_event(f, s) or re.search(r'layoff|laid off|breach|ransomware|settle', s, re.I)):
                y = relative_only_year(s, cited, cached_text)
                if y and os.environ.get('RDE_RELATIVE'):
                    add('date_relative_only_year', (f, s, y))


RULES = ('entity_caption_other', 'entity_aggregator_warning', 'date_garbled_text', 'date_undated_filed')      # the rules of this module that the pull drops (style_rules.drop_list)


def findings(sents, sources, name, add, W, strip_cites, cached_text=None):
    """The hook style_rules.findings calls: every rule of this module."""
    entity_findings3(sents, sources, name, add, W, strip_cites, cached_text)
    date_findings3(sents, sources, name, add, W, strip_cites, cached_text)
def _run3(key, texts, W, SR, src, name):
    out = {}
    add = lambda r, v: out.setdefault(r, []).append(v)
    import lean_db as L
    sents = {f: L.split_sentences(texts.get(f) or '') for f in ('org', 'impact', 'qol')}
    entity_findings3(sents, src, name, add, W, SR.strip_cites, SR._cached_text)
    date_findings3(sents, src, name, add, W, SR.strip_cites, SR._cached_text)
    return out


def probe():
    import dropped_queue as DQ
    import style_rules as SR
    import lawsuits as W
    import lean_db as L
    c = DQ.conn()
    rows = c.execute('SELECT rowid, key, field, sentence, failure_kind, reviewed, rule FROM dropped_sentences').fetchall()
    c.close()
    by = {}
    srcs = {}
    for i, key, field, s, kind, rev, rule in rows:
        if key not in srcs:
            srcs[key] = (SR.sources_of(key), SR._name_of(key))
        r = _run3(key, {field if field in ('org', 'impact', 'qol') else 'org': s}, W, SR, *srcs[key])
        for rule_, v in r.items():
            by.setdefault(rule_, []).append((i, kind, rev, rule, s[:110]))
    for rule_, v in by.items():
        kinds = {}
        for x in v:
            kinds[x[1]] = kinds.get(x[1], 0) + 1
        print('QUEUE', rule_, len(v), 'rows', kinds, 'ids', [x[0] for x in v][:400])
        for x in v[:4]:
            print('   ', x)
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    vis = L.visible_grades()
    live = {}
    for k, a, i, q in s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if k in vis and (a or i or q):
            src = SR.sources_of(k)
            r = _run3(k, {'org': a or '', 'impact': i or '', 'qol': q or ''}, W, SR, src, SR._name_of(k))
            for rule_, v in r.items():
                live.setdefault(rule_, []).extend((k, x[1][:140]) for x in v)
    for rule_, v in live.items():
        print('LIVE', rule_, len(v))
        for x in v[:12]:
            print('   ', x)


def analyze(kind, out):
    import dropped_queue as DQ
    import style_rules as SR
    import lawsuit_rules as LR
    import rule_book as RB
    c = DQ.conn()
    rows = c.execute('SELECT rowid, key, field, sentence FROM dropped_sentences WHERE reviewed = 0 AND failure_kind = ? ORDER BY rowid', (kind,)).fetchall()
    c.close()
    res = {}
    srcs = {}
    for i, key, field, s in rows:
        hit = set()
        try:
            if key not in srcs:
                srcs[key] = (SR.sources_of(key), SR._name_of(key), SR._locales().get(key, 'us'))
            src, name, loc = srcs[key]
            texts = {'org': '', 'impact': '', 'qol': ''}
            texts[field if field in texts else 'org'] = s
            f = SR.findings(texts, loc, src, name, key)
            for r, v in f.items():
                if any(isinstance(x, (tuple, list)) and len(x) >= 2 and x[1] == s for x in v):
                    hit.add(r)
            hit |= set(LR.rules_for(s, src, name or None))
            hit |= set(RB.hits(s))
        except Exception as e:
            hit.add('ERR:' + str(e)[:40])
        res[i] = sorted(hit)
    Path(out).write_text(json.dumps(res))
    cnt = {}
    for v in res.values():
        for r in v:
            cnt[r] = cnt.get(r, 0) + 1
    print(len(rows), 'rows;', sum(1 for v in res.values() if v), 'flagged;', sorted(cnt.items(), key=lambda x: -x[1])[:40])


def marknew():
    import dropped_queue as DQ
    import style_rules as SR
    import lawsuits as W
    c = DQ.conn()
    rows = c.execute("SELECT rowid, key, field, sentence FROM dropped_sentences WHERE reviewed = 0 AND failure_kind IN ('entity', 'date')").fetchall()
    c.close()
    srcs = {}
    n = {}
    for i, key, field, s in rows:
        if key not in srcs:
            srcs[key] = (SR.sources_of(key), SR._name_of(key))
        r = _run3(key, {field if field in ('org', 'impact', 'qol') else 'org': s}, W, SR, *srcs[key])
        for rule in RULES:
            if rule in r:
                res = DQ.mark([i], rule, 'new rule from the entity/date error queue (rules_dropped_entity.py)')
                n[rule] = n.get(rule, 0) + res['marked']
                break
    print('marked by new rules', n)


def markall(kind, rules, an=None):
    import dropped_queue as DQ
    an = json.loads(Path(an or '/private/tmp/claude-501/s/582260105985/scratchpad/an_' + kind + '.json').read_text())
    for rule in rules:
        ids = [int(i) for i, v in an.items() if rule in v]
        done = 0
        for i in ids:
            c = DQ.conn()
            still = c.execute('SELECT reviewed FROM dropped_sentences WHERE rowid=?', (i,)).fetchone()
            c.close()
            if still and not still[0]:
                done += DQ.mark([i], rule, 'existing rule, matched by queue analysis')['marked']
        print(rule, len(ids), 'candidates;', done, 'marked', flush=True)


def selftest():
    """[] when every rule flags its bad shape and leaves its good shape alone."""
    sys.path.insert(0, str(HERE))
    import lawsuits as W
    import style_rules as SR
    bad = []
    court = {1: {'url': 'https://law.justia.com/cases/x', 'domain': 'law.justia.com', 'title': 'Powers v. Brentwood School, No. 24-6888', 'excerpt': 'ORDER granting a motion to dismiss in a school discrimination case in California. ' * 3, 'date': '2025-01-01'}}
    stamp = {1: {'url': 'https://www.courtlistener.com/docket/1/doe-v-x/', 'domain': 'courtlistener.com', 'title': 'Doe v. Acme Hospital', 'excerpt': 'Stipulation of dismissal Filed 11/09/18 in the District of Minnesota. ' * 3, 'date': ''}}
    docket = {1: {'url': 'https://docketnexus.com/x', 'domain': 'docketnexus.com', 'title': 'Acme Corp case list', 'excerpt': 'Records are grouped by name and may be different parties who share the same name. ' * 2, 'date': ''}}

    def run(sentence, srcs, name='Acme Hospital'):
        out = {}
        add = lambda r, v: out.setdefault(r, []).append(v)
        sents = {'org': [sentence], 'impact': [], 'qol': []}
        findings(sents, srcs, name, add, W, SR.strip_cites, None)
        return out
    cases = [
        ('A federal lawsuit against Acme Hospital was dismissed in 2024, according to a Justia court record [1].', court, 'entity_caption_other', True),
        ('A federal lawsuit against Acme Hospital was dismissed in 2024, according to a Justia court record [1].', stamp, 'entity_caption_other', False),
        ('A lawsuit against Acme Hospital was filed, according to a CourtListener record, in an undated source [1].', stamp, 'date_undated_filed', True),
        ('A lawsuit against Acme Hospital was filed in 2018, according to a CourtListener record [1].', stamp, 'date_undated_filed', False),
        ('A lawsuit against Acme Hospital was filed, according to a docket page [1].', docket, 'entity_aggregator_warning', True),
        ('A lawsuit against Acme Hospital was filed, according to a Justia record [1].', court, 'entity_aggregator_warning', False),
        ('GovTech reported on 23 2025 that the company was sued [1].', court, 'date_garbled_text', True),
        ('GovTech reported on May 23, 2025 that the company was sued [1].', court, 'date_garbled_text', False),
        ('The OSHA citation was issued on 21 2025 [1].', court, 'date_garbled_text', True),
        ('The company cut 15 2025 jobs [1].', court, 'date_garbled_text', False),
    ]
    for s, srcs, rule, want in cases:
        got = rule in run(s, srcs)
        if got != want:
            bad.append(f'{rule} on {s[:60]!r}: got {got}, want {want}')
    return bad


if __name__ == '__main__':
    a = sys.argv[1:]
    if a and a[0] == 'analyze':
        analyze(a[1], a[2] if len(a) > 2 else '/private/tmp/claude-501/s/582260105985/scratchpad/an_' + a[1] + '.json')
    elif a and a[0] == 'markall':
        markall(a[1], a[2].split(','))
    elif a and a[0] == 'marknew':
        marknew()
    elif a and a[0] == 'probe':
        probe()
    elif a and a[0] == 'selftest':
        print(selftest() or 'ok')
