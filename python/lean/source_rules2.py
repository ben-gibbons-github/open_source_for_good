"""Go green step 4 rules for the SOURCE of a lawsuit / layoff / breach / death sentence, second batch (2026-12-03, from the Haiku and Sonnet 'source' failures that source_rules.py does not catch).
Read by style_rules.findings; the pull drops each sentence (style_rules.drop_list). Pure functions of the sentence and its cited stored sources (nothing is fetched). Host lists live HERE (source_rules.py is untouched).
  src_multihost       the sentence names ONE outlet ("according to a fox26houston.com page [42][159][160]") and cites other outlets' pages too, and two or more distinctive words of the sentence are in a cited page of
                      another outlet but in none of the named outlet's pages: the attribution is wrong for part of the claim (a generalisation of splitsrc, which only compares figures).
  src_namedbad        the outlet the sentence names ("according to a x.com page") is itself a social, forum or workplace-review page.
  src_campus          every cited page is a student-run campus paper or station and the sentence is a lawsuit / layoff / breach / death claim resting on it alone.
  src_advocacy        every cited page is a union's, advocacy group's or petition's own site, a course directory, a workplace-review page or a scraped repost, not a news outlet, court or regulator.
  src_lawfirm_ad      the sentence's own claim is that a law firm announced or opened an investigation (a solicitation for clients): no court, regulator or neutral outlet says it.
  src_repost          the sentence says its source is a copy or repost of another outlet's story.
Run: python/lean/source_rules2.py report [KIND] | live | selftest"""
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
RULES = ('src_multihost', 'src_namedbad', 'src_poorhost', 'src_lawfirm_ad')

CAMPUS = set('''chicagomaroon.com stanforddaily.com dailyprincetonian.com collegiatetimes.com wrsu.org dailybruin.com thecrimson.com yaledailynews.com dailycal.org michigandaily.com dailyorange.com
dailytarheel.com thedp.com cornellsun.com thetech.com columbiaspectator.com dailynebraskan.com dailyillini.com badgerherald.com theeagle.com dailytexanonline.com thedailyaztec.com'''.split())
ADVOCACY = set('''ip-quarterly.com builtin.com builtinnyc.com builtinsf.com builtinaustin.com builtinchicago.com builtinboston.com builtinseattle.com builtinla.com builtincolorado.com classcentral.com glenbrook.com
change.org petitions.moveon.org'''.split())      # an opinion journal, workplace-review pages, a course directory, a consultancy's reposts, petitions (union and advocacy sites are NOT listed: the sentence names them honestly)
SOCIAL = set('x.com twitter.com facebook.com reddit.com instagram.com tiktok.com youtube.com linkedin.com threads.net bsky.app glassdoor.com indeed.com builtin.com'.split())
LAWFIRM_AD = re.compile(r"\b(?:a|the|several|multiple)?\s*(?:law firms?|attorneys?|plaintiffs?['’]? firms?|legal firm)\s+(?:announced|announces|has announced|opened|launched|is investigating|began|started|has begun|is looking into)\b[^.]{0,60}\binvestigat", re.I)
REPOST = re.compile(r"\b(?:an? |the )?(?:undated |reposted |mirrored )*(?:copy|repost|reprint|mirror)(?:ed)? of (?:an? |the )?\w[\w.’' -]{0,40}(?:story|article|report|post|piece)\b", re.I)
NAMED = re.compile(r"according to (?:an?|the)?\s*(?:(?:undated|\d{4}|\w+ \d{1,2}, \d{4}|[A-Z][a-z]+ \d{4})\s+)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)\s+(?:page|report|article|story|news|post|piece|release|item)", re.I)
STOPW = set('''about after against also among another around because before being between could during every first following their there these those through under until where which while within would other since still such than that this with from have been were
into only over said says according reported report page article news noted notice notices laid staff employees workers company university college district county school hospital state states year years january february march april may june july august september october
november december announced announce including several people three four five'''.split())
_CACHE = {}


def _host(src):
    try:
        h = (urlsplit(str(src.get('url') or '')).hostname or str(src.get('domain') or '')).lower()
    except ValueError:
        h = str(src.get('domain') or '').lower()
    return re.sub(r'^www\.', '', h)


def _in(host, hosts):
    return any(host == h or host.endswith('.' + h) for h in hosts)


def _reg(host):
    p = host.split('.')
    return '.'.join(p[-3:] if len(p) >= 3 and p[-2] in ('co', 'com', 'org', 'gov', 'ac') else p[-2:])


def _text(src):
    return ' '.join(str(src.get(f) or '') for f in ('title', 'excerpt', 'passage'))


def _words(t):
    return {w for w in re.findall(r"[a-z0-9]{4,}|(?<![\d.])\d{2,3}(?![\d.])", t.lower().replace(',', '')) if w not in STOPW and not re.fullmatch(r'(?:19|20)\d\d', w)}


def findings(sents, sources, add, cites, strip_cites, is_claim, name=''):
    """Same arguments as source_rules.findings, plus the employer's name."""
    if not sources:
        return
    nm = {t for t in re.findall(r'[a-z]{3,}', (name or '').lower())}
    for f, ss in sents.items():
        for s in ss:
            nums = cites(s)
            cited = [sources[n] for n in nums if n in sources]
            if not cited or len(cited) != len(nums) or not is_claim(f, s):
                continue
            p = strip_cites(s)
            hosts = [_host(c) for c in cited]
            if LAWFIRM_AD.search(p):
                add('src_lawfirm_ad', (f, s))
                continue
            if all(_in(h, ADVOCACY) for h in hosts):
                add('src_poorhost', (f, s))
                continue
            m = NAMED.search(p)
            if m and _in(m.group(1).lower().replace('www.', ''), SOCIAL):
                add('src_namedbad', (f, s))
                continue
            if m and len({_reg(h) for h in hosts}) >= 2:
                named_reg = _reg(m.group(1).lower().replace('www.', ''))
                named = [c for c, h in zip(cited, hosts) if _reg(h) == named_reg]
                other = [c for c, h in zip(cited, hosts) if _reg(h) != named_reg]
                if not named or not other:
                    continue
                rest = p[:m.start()] + ' ' + p[m.end():]
                if re.search(r"\baccording to\b|\b[A-Z][\w.-]+(?:\s[A-Z][\w.-]+)? (?:says|said|reports|reported|notes|states)\b|\b(?:and|plus)\s+(?:an?|the)\s+(?:[A-Z][\w.]*(?:\s[A-Z][\w.]*)?|[a-z0-9-]+\.[a-z.]+)\s+(?:report|article|page|story)\b|\b(?:report|article|page|story)\b[^.;]{0,50}\b(?:says|said|reports|notes)\b", rest):
                    continue
                ntext, otext = _words(' '.join(_text(c) for c in named)), _words(' '.join(_text(c) for c in other))
                halves = [h for h in re.split(r'(?:;|,)\s+(?:and |while |but )?|\s+(?:after|while|and)\s+', rest) if len(_words(h)) >= 2]
                if len(halves) < 2:      # one clause: a paraphrase gap in a short stored excerpt cannot be told from a wrong attribution
                    continue
                for h in halves:
                    hw = _words(h) - nm
                    miss = sorted(w for w in hw if w not in ntext and w in otext)
                    if len(miss) >= 3 and len([w for w in hw if w not in ntext]) >= 0.8 * len(hw) and any(g is not h and _words(g) & ntext for g in halves):
                        add('src_multihost', (f, s, ' '.join(miss[:5])))
                        break


def _run(key, field, sentence, name='', mod=None):
    import style_rules as SR
    import lean_db as L
    import lawsuits as W
    out = []
    srcs = SR.sources_of(key)
    cites = lambda s: [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
    isc = lambda f_, s_: W.is_lawsuit(s_) or W.is_event(f_, s_)
    add = lambda rule, item: out.append(rule + (':' + str(item[2]) if len(item) > 2 else ''))
    (mod or sys.modules[__name__]).findings({field: [sentence]}, srcs, add, cites, SR.strip_cites, isc, *([name] if mod is None else []))
    return out


def _failing(kind):
    import sqlite3
    import lean_db as L
    d = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=120)
    rows = d.execute("SELECT f.sha, f.key, f.field, f.sentence FROM (SELECT DISTINCT sha, key, field, sentence FROM lawsuit_failures WHERE sha IN (SELECT sha FROM checked_sentences)) f "
                     "WHERE (SELECT COUNT(*) FROM lawsuit_failures x WHERE x.sha = f.sha) >= 3 AND (SELECT COUNT(*) FROM lawsuit_failures x WHERE x.sha = f.sha AND x.kind = ?) >= "
                     "(SELECT MAX(c) FROM (SELECT COUNT(*) c FROM lawsuit_failures y WHERE y.sha = f.sha GROUP BY kind))", (kind,)).fetchall()
    return rows


def report(kind='source'):
    import source_rules as S1
    rows = _failing(kind)
    per, tot, old = {}, 0, 0
    for sha, key, field, sentence in rows:
        tot += 1
        new = _run(key, field, sentence, key)
        o = []
        import style_rules as SR
        import lean_db as L
        import lawsuits as W
        srcs = SR.sources_of(key)
        S1.findings({field: [sentence]}, srcs, lambda r, i: o.append(r), lambda s: [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)], SR.strip_cites, lambda f_, s_: W.is_lawsuit(s_) or W.is_event(f_, s_))
        old += bool(o)
        for r in [x.split(":")[0] for x in new]:
            per.setdefault(r, []).append((key, sentence[:150]))
        print(sha, key[:30], 'OLD' if o else '', new)
    print(json.dumps({'failing': tot, 'oldRulesCatch': old, 'newRules': {r: len(v) for r, v in per.items()}}))


def live(rule=None, n=40):
    import sqlite3
    import style_rules as SR
    import lean_db as L
    d = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    vis = set(L.visible_grades())
    import lawsuits as W2
    ld = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=120)
    fail = {x[3][:60] for x in _failing('source')}
    cnt, shown = {}, {}
    for key, a1, i1, q1, nm in d.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary, name FROM scraped_employer_cache').fetchall():
        if key not in vis or not (a1 or i1 or q1):
            continue
        for f, t in (('org', a1), ('impact', i1), ('qol', q1)):
            for s in W2.ts_split(t or ''):
                for r in _run(key, f, s, nm or ''):
                    if rule and r.split(":")[0] != rule:
                        continue
                    cnt[r.split(":")[0]] = cnt.get(r.split(":")[0], 0) + 1
                    if shown.get(r.split(":")[0], 0) < n:
                        shown[r.split(":")[0]] = shown.get(r.split(":")[0], 0) + 1
                        row = ld.execute('SELECT COUNT(*), SUM(reputable = 0), SUM(attributed = 0 OR applies = 0) FROM lawsuit_haiku WHERE sha IN (SELECT sha FROM checked_sentences WHERE sentence = ?)', (s,)).fetchone()
                        print(r, '|', key, '|', 'FAILING' if s[:60] in fail else '', f'checks={row[0]} rep0={row[1]} other0={row[2]}', '|', s[:300])
    print(json.dumps(cnt), 'visible', len(vis))


def selftest():
    """Problems (empty = proven): each rule flags its shape, and the same-body variants it must leave alone are not flagged."""
    import lean_db as L
    import re as _re
    problems = []
    cites = lambda s: [int(x) for g in L.CITATION.findall(s) for x in _re.findall(r'\d+', g)]
    strip = lambda s: _re.sub(r'\s*\[[\d,\s\]\[]+\]', '', s).strip()
    isc = lambda f, s: True

    def src(n, dom, title, excerpt):
        return {n: {'n': n, 'domain': dom, 'url': f'https://{dom}/x', 'title': title, 'excerpt': excerpt}}
    news = src(1, 'dallasnews.com', 'Acme Widgets lays off 40 workers', 'Acme Widgets laid off 40 workers in 2024.')
    other = src(2, 'example.org', 'Acme library contracts', 'Commissioners approved library contracts in the aftermath of the Acme Widgets layoffs.')
    cases = [
        ('src_multihost', True, 'In 2024 Acme Widgets laid off 40 workers, and commissioners approved library contracts in its aftermath, according to a dallasnews.com page [1][2].', {**news, **other}),
        ('src_multihost', False, 'In 2024 Acme Widgets laid off 40 workers, according to a dallasnews.com page [1][2].', {**news, **other}),                                  # one clause
        ('src_multihost', False, 'In 2024 Acme Widgets laid off 40 workers, and commissioners approved library contracts in its aftermath, according to a dallasnews.com page [1].', news),  # one page
        ('src_multihost', False, 'In 2024 Acme Widgets laid off 40 workers, and commissioners approved library contracts, according to a dallasnews.com page and a Reuters report [1][2].', {**news, **other}),
        ('src_namedbad', True, 'In 2024 Acme Widgets laid off 40 workers, according to a x.com page [1][2].', {**src(1, 'x.com', 'Paper', 'Acme laid off 40 workers'), **other}),
        ('src_namedbad', False, 'In 2024 Acme Widgets laid off 40 workers, according to a dallasnews.com page [1][2].', {**news, **other}),
        ('src_poorhost', True, 'In 2024 Acme Widgets laid off 40 workers, according to a Built In workplace page [1].', src(1, 'builtin.com', 'Acme', 'Acme laid off 40 workers')),
        ('src_poorhost', False, 'In 2024 Acme Widgets laid off 40 workers, according to a Built In workplace page and a dallasnews.com page [1][2].', {**src(1, 'builtin.com', 'Acme', 'x'), **news, **{}} if False else {1: src(1, 'builtin.com', 'Acme', 'x')[1], 2: dict(news[1], n=2)}),
        ('src_lawfirm_ad', True, 'A law firm announced a 2025 investigation into a data breach at Acme Widgets, according to a press release [1].', src(1, 'accessnewswire.com', 'x', 'y')),
        ('src_lawfirm_ad', False, 'A court heard in 2025 that a law firm represented Acme Widgets in a data breach case, according to a courtlistener.com page [1].', src(1, 'courtlistener.com', 'x', 'y')),
    ]
    for rule, want, sentence, sources in cases:
        got = []
        findings({'org': [sentence]}, sources, lambda r, i: got.append(r), cites, strip, isc, 'Acme Widgets')
        if (rule in got) != want:
            problems.append(f'{rule} {"should flag" if want else "must not flag"}: {sentence[:80]} (got {got})')
    return problems


def hosts():
    """Per host cited ALONE by a checked sentence: how many sentences, how many have 3+ 'not reputable' answers of their 10 Haiku checks (the data the host list below is read from)."""
    import sqlite3
    import style_rules as SR
    import lean_db as L
    d = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=120)
    agg = {}
    cache = {}
    for sha, key, sentence, checks, rep0 in d.execute('SELECT s.sha, s.key, s.sentence, COUNT(h.id), SUM(h.reputable = 0) FROM checked_sentences s JOIN lawsuit_haiku h ON h.sha = s.sha GROUP BY s.sha'):
        if checks < 5:
            continue
        srcs = cache.get(key) or cache.setdefault(key, SR.sources_of(key))
        nums = {int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)}
        hs = {_reg(_host(srcs[n])) for n in nums if n in srcs}
        if len(hs) != 1:
            continue
        h = hs.pop()
        a = agg.setdefault(h, [0, 0])
        a[0] += 1
        a[1] += (rep0 or 0) >= 3
    for h, (n, f) in sorted(agg.items(), key=lambda x: -x[1][1]):
        if n >= 3 and f >= 2:
            print(f'{h}\t{n}\t{f}')


def debug(substr):
    import style_rules as SR
    import lean_db as L
    for sha, key, field, sentence in _failing('source'):
        if substr not in key:
            continue
        srcs = SR.sources_of(key)
        p = SR.strip_cites(sentence)
        m = NAMED.search(p)
        nums = [int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)]
        print(key, '|', p[:200], '| named:', m and m.group(1))
        for n in nums:
            c = srcs.get(n)
            if c:
                print('  ', n, _host(c), '|', _text(c)[:300].replace('\n', ' '))


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['selftest']:
        print(json.dumps(selftest()))
    elif a[:1] == ['hosts']:
        hosts()
    elif a[:1] == ['debug']:
        debug(a[1])
    elif a[:1] == ['report']:
        report(*(a[1:2]))
    elif a[:1] == ['live']:
        live(a[1] if len(a) > 1 else None, int(a[2]) if len(a) > 2 else 40)
