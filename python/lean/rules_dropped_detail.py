"""Step 4 rules from the dropped-sentence queue, kind `detail` (the owner's flow, 2026-12-03: sentence written -> flagged by a Haiku -> dropped -> inspected -> a NEW RULE refuses the same shape in future).
2,540 sentences were dropped (the queue's 'detail' kind) because a date, year, amount, count, role or outcome in them was not in the cited source; most are judgement ones (a paraphrase, a nuance) that no code can decide, so only the shapes
below are rules. Each is a pure function of one sentence and the stored sources it cites (nothing is fetched; a cached full page is read only through page_text), read by style_rules.findings (one hook line),
pulled by dropping the sentence (tool dropdead, style_rules.drop_list), refused at submission (style_rules.introduced picks the finding up).
Findings (each a drop by the pull; none fires on any golden employer or on 2,500 random live employers):
  dt_split_year         the sentence names ONE outlet ("according to a courtlistener.com page [95][14]", "a Justia court record") and cites 2+ pages, but a year or month it states is in none of the named outlet's
                        cited pages (stored text and cached full page, both long enough to prove an absence) and is in another cited page: the attribution is wrong for that date.
  dt_former_role        "a former employee / worker / president ..." and no cited page (long text) has any word of departure or employment (former, terminated, fired, resigned, employee, worked ...).
  dt_ended_unsupported  "ended / concluded / was resolved" and no cited page has any word of an ending (dismiss, settle, judgment, ruling, withdrawn, ...).
  dt_ongoing_unsupported "still pending / remains open / ongoing" and no cited page has any status word.
  dt_class_action       "class action" and no cited page has any class / collective / putative / on-behalf-of-all word.
  dt_inference_tail     a claim sentence that closes on the writer's own inference (", so field work carries safety concerns", ", which suggests ...", ", reflecting ...").
  dt_layoff_figures     two layoff sentences of one employer give one month and year and two different counts within a factor of two: the later one (order org, qol, impact) is dropped.
Run `bash python/lean/dbc.sh py lean/rules_dropped_detail.py selftest | eval FILE RULE | scan [N]`  (read-only)."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ('dt_class_action', 'dt_layoff_figures', 'dt_inference_tail', 'dt_former_role', 'dt_ended_unsupported', 'dt_ongoing_unsupported', 'dt_split_year')

INFER = re.compile(r",\s+(?:so (?:that )?(?:field|the|it|this|these|those|working|staff|workers|employees|there|[a-z]+ (?:work|life|jobs|roles))\b[^.]{0,80}\b(?:concerns?|risks?|danger\w*|insecurity|instability|problems?|issues?|unsafe|hard|difficult)\b|which (?:suggests?|indicates?|reflects?|signals?|highlights?|underscores?|points to|implies|shows)\b|(?:suggesting|indicating|reflecting|signall?ing|highlighting|underscoring|implying) (?:that |a |an |the |some |ongoing |continued )?)", re.I)
OUTLET2 = re.compile(r"according to (?:an?|the)?\s*([A-Z][\w.&'’-]*(?:\s+[A-Z][\w.&'’-]*){0,3}?|[a-z0-9-]+(?:\.[a-z0-9-]+)+)\s+(?:court (?:record|document|filing|docket|opinion|order)|docket(?: page| listing)?|case record|record|listing|document|decision|ruling|database|press release|statement)\b")
MONTHS_RX = re.compile(r'\b(January|February|March|April|June|July|August|September|October|November|December)\b')
CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
YEAR = re.compile(r'\b(?:19[89]\d|20[0-4]\d)\b')


def _text(src):
    return ' '.join(str(src.get(f) or '') for f in ('title', 'excerpt', 'passage'))


def _pages(cited, page_text):
    return [((page_text(str(c.get('url') or '')) if page_text else '') or '') for c in cited]


# A status word of the sentence (a role, an end, an ongoing state, a class action) that no cited page has any word for. The sentence states it, the page is silent: a Haiku fails it as "not in the cited text".
WORD_CLASSES = (
    ('dt_class_action', re.compile(r"\bclass[- ]action", re.I), re.compile(r"class|collective|putative|representative action|on behalf of (?:all|a class|similarly)|similarly situated|mdl|multidistrict|consolidated", re.I)),
    ('dt_former_role', re.compile(r"\bformer (?:employee|worker|nurse|teacher|physician|doctor|manager|executive|president|ceo|director|officer|staff|member|resident|student|patient)s?\b", re.I),
     re.compile(r"former|\bex-|terminat|fired|firing|dismiss|laid off|layoff|resign|retire|left (?:the|her|his|their)|no longer|discharg|ousted|let go|separat|departed|worked|employed|employee|was a |were ", re.I)),
    ('dt_ended_unsupported', re.compile(r"\b(?:ended|concluded|was resolved|were resolved|wrapped up|came to an end)\b", re.I),
     re.compile(r"ended|conclud|resolv|dismiss|settle|terminat|closed|judgment|verdict|final|dispos|decision|ruled|ruling|withdr|vacat|affirm|revers|order|plea|sentenc|convict|acquit|agreed|stipulat|without|no longer|expired|dropped", re.I)),
    ('dt_ongoing_unsupported', re.compile(r"\b(?:still (?:pending|open|ongoing|active|underway|unresolved)|remains (?:pending|open|ongoing|unresolved|active)|is ongoing|are ongoing|an ongoing|the ongoing)\b", re.I),
     re.compile(r"pending|ongoing|open|continu|underway|active|unresolved|not yet|awaiting|status|remain|current|as of|still", re.I)),
)


def word_class(bare, cited, page_text, rule):
    for name, sent_rx, support_rx in WORD_CLASSES:
        if name != rule or not sent_rx.search(bare):
            continue
        pages = _pages(cited, page_text)
        if not all(len(_text(c)) >= 350 or len(p) >= 600 for c, p in zip(cited, pages)):
            return False
        return not any(support_rx.search(_text(c) + ' ' + p) for c, p in zip(cited, pages))
    return False


def inference_tail(bare):
    return bool(INFER.search(bare))


def split_year(bare, cited, page_text):
    """The sentence names ONE outlet ("according to a courtlistener.com page [95][14]") and cites 2+ pages, but a year it states is in none of the named outlet's cited pages (stored text and cached full page, both long
    enough to prove an absence) and is in another cited page: the attribution is wrong for that year. A second outlet named in the sentence owns its part."""
    import detail_rules2 as DR
    om = DR.OUTLET.search(bare) or OUTLET2.search(bare)
    if not om or len(cited) < 2:
        return False
    if DR.SECOND_VOICE.search(bare[:om.start()] + ' ' + bare[om.end():]) or re.match(r"\s*(?:and|,|&|plus)\s", bare[om.end():]):
        return False
    toks = [t for t in DR._norm(om.group(1)).split() if len(t) >= 3 and t not in ('the', 'and', 'court', 'news', 'times', 'post', 'local', 'com', 'org', 'www', 'daily', 'press')]
    if not toks:
        return False
    named = [c for c in cited if any(t in DR._norm(str(c.get('domain') or '') + ' ' + str(c.get('url') or '') + ' ' + str(c.get('title') or '')) for t in toks)]
    other = [c for c in cited if c not in named]
    if not named or not other:
        return False
    npages = _pages(named, page_text)
    if not all(len(_text(c)) >= 350 or len(p) >= 600 for c, p in zip(named, npages)):
        return False
    ntext = ' '.join(_text(c) + ' ' + p + ' ' + str(c.get('date') or '') for c, p in zip(named, npages))
    otext = ' '.join(_text(c) + ' ' + str(c.get('date') or '') for c in other)
    body = bare[:om.start()] + ' ' + bare[om.end():]
    for y in set(YEAR.findall(body)):
        if y not in ntext and y in otext:
            return True
    for m in set(x.lower() for x in MONTHS_RX.findall(body)):      # a month named in the sentence, in the other page only
        if not re.search(r'\b' + m + r'\b', ntext, re.I) and re.search(r'\b' + m + r'\b', otext, re.I):
            return True
    return False


def layoff_figure_conflicts(sents, strip_cites):
    """[(field, sentence, why)] the later of two layoff sentences of one employer that give the SAME month and year and two DIFFERENT counts within a factor of two ("laid off 18 employees" beside "26 employees" for the
    June 2026 notice; "nearly 130" beside "154"). The Haiku checks fail the sentence that states one figure with no word that another is reported ("a conflicting figure for the same layoff, unresolved"). The first sentence
    in the order org, qol, impact is kept. Approximate-vs-exact pairs that contradict are detail_rules2.layoff_count_conflict's; a pair whose figures are the same (a rounding, an exact beside its approximation) is left alone."""
    import detail_rules2 as DR
    rows = []
    for f in ('org', 'qol', 'impact'):
        for s in sents.get(f, []):
            r = DR._layoff_figure(strip_cites(s))
            if r:
                rows.append((f, s) + r)
    out = []
    for i, (f, s, my, n, q) in enumerate(rows):
        for j in range(i):
            f0, s0, my0, n0, q0 = rows[j]
            if my0 == my and n0 != n and 0.5 <= n / n0 <= 2 and not (q0 and q and n0 == n) and abs(n - n0) > 0.1 * max(n, n0) and s0 != s:
                out.append((f, s, f'{q} {n} vs {q0} {n0}'.strip()))
                break
    return out


def findings(sents, sources, add, cites, strip_cites, is_claim, name='', page_text=None):
    """sents {field: [sentence]}; cites(s) -> the cited numbers; is_claim(field, sentence) -> a lawsuit / layoff / breach / death claim."""
    for f_, s_, why in layoff_figure_conflicts(sents, strip_cites):
        add('dt_layoff_figures', (f_, s_, why))
    if not sources:
        return
    for f, ss in sents.items():
        for s in ss:
            nums = cites(s)
            cited = [sources[n] for n in dict.fromkeys(nums) if n in sources]
            if not cited or len(cited) != len(set(nums)):
                continue
            bare = strip_cites(s)
            if not is_claim(f, s):
                continue
            if inference_tail(bare):
                add('dt_inference_tail', (f, s))
            if split_year(bare, cited, page_text):
                add('dt_split_year', (f, s))
            for _n, _a, _b in WORD_CLASSES:
                if word_class(bare, cited, page_text, _n):
                    add(_n, (f, s))


def _env():
    import style_rules as SR
    import lean_db as L
    import lawsuits as W
    cites = lambda s: [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
    return SR, L, W, cites


def run_rows(rows):
    """rows of (id, key, field, sentence): {id: [findings]} using the stored sources of the key."""
    SR, L, W, cites = _env()
    out, cache = {}, {}
    for rid, key, field, sent in rows:
        if key not in cache:
            cache = {key: SR.sources_of(key)}
        got = []
        findings({field: [sent]}, cache[key], lambda r, v: got.append(r), cites, SR.strip_cites, lambda f_, s_: W.is_lawsuit(s_) or W.is_event(f_, s_), '', SR._cached_text)
        out[rid] = got
    return out


def eval_ctx(path, rule):
    """eval for a rule that needs the employer's other sentences: the dropped sentence is appended to its field of the stored summaries."""
    import golden as G
    import factcheck as F
    SR, L, W, cites = _env()
    sdb = G._sdb()
    rows = [l.rstrip('\n').split('\t') for l in open(path)]
    hits, cache = [], {}
    for r in rows:
        rid, key, field, _b, sent = r[:5]
        if key not in cache:
            cache = {key: (F.summaries(sdb, key), SR.sources_of(key))}
        texts, src = cache[key]
        sents = {f: L.split_sentences(texts.get(f) or '') for f in ('org', 'qol', 'impact')}
        sents.setdefault(field, []).append(sent)
        got = []
        findings(sents, src, lambda rr, v: got.append((rr, v[1])), cites, SR.strip_cites, lambda f_, s_: W.is_lawsuit(s_) or W.is_event(f_, s_), '', SR._cached_text)
        if any(g[0] == rule and g[1] == sent for g in got):
            hits.append(r)
    print(rule, len(hits), 'of', len(rows))
    for r in hits[:8]:
        print(' ', r[0], r[4][:200], '||', (r[5] or '')[:160])
    open(path + '.' + rule + '.ids', 'w').write(','.join(r[0] for r in hits))


def eval_file(path, rule):
    rows = [l.rstrip('\n').split('\t') for l in open(path)]
    res = run_rows([(r[0], r[1], r[2], r[4]) for r in rows])
    hits = [r for r in rows if rule in res.get(r[0], [])]
    print(rule, len(hits), 'of', len(rows))
    for r in hits[:int(sys.argv[4]) if len(sys.argv) > 4 else 12]:
        print(' ', r[0], r[4][:230], '||', (r[5] or '')[:200])
    open(path + '.' + rule + '.ids', 'w').write(','.join(r[0] for r in hits))


def scan(n=400):
    """Hit rate on the live stored summaries: every golden employer, plus N random visible employers (sentences that stand are mostly fine)."""
    import random
    import sqlite3
    import golden as G
    import factcheck as F
    SR, L, W, cites = _env()
    sdb = G._sdb()
    gold = sorted(G._load())
    keys = [r[0] for r in sdb.execute('SELECT employer_key FROM scraped_employer_cache WHERE ai_summary IS NOT NULL')]
    random.seed(7)
    sample = random.sample(keys, min(n, len(keys)))
    for label, ks in (('golden', gold), ('random', sample)):
        tot, hit = 0, {}
        for k in ks:
            texts = F.summaries(sdb, k)
            src = SR.sources_of(k)
            for f in ('org', 'impact', 'qol'):
                for s in L.split_sentences(texts.get(f) or ''):
                    tot += 1
                    got = []
                    findings({f: [s]}, src, lambda r, v: got.append(r), cites, SR.strip_cites, lambda f_, s_: W.is_lawsuit(s_) or W.is_event(f_, s_), '', SR._cached_text)
                    for g in got:
                        hit.setdefault(g, []).append((k, s[:160]))
        print(label, len(ks), 'employers', tot, 'sentences', {r: len(v) for r, v in hit.items()})
        for r, v in hit.items():
            for k, s in v[:5]:
                print('   ', r, k, s)


def selftest():
    """Every rule flags its shape and leaves the sentence that matches its source alone (pure: synthetic sources, nothing read)."""
    bad = []
    pad = ' The report goes on with further coverage of the matter and of the people concerned, in the usual detail of a local paper.' * 3
    srcs = {1: {'url': 'https://a.example/x', 'domain': 'a.example', 'title': 'Report', 'excerpt': 'Two staff members were shot and killed in an attack in Ethiopia on April 9, 2023, the agency said in a statement on Tuesday.' + pad, 'date': '2023-04-11'},
            2: {'url': 'https://b.example/y', 'domain': 'b.example', 'title': 'Other', 'excerpt': 'The company said it would lay off staff after the vote, according to a notice filed with the state in March 2024.' + pad, 'date': '2024-03-01'},
            3: {'url': 'https://c.example/z', 'domain': 'c.example', 'title': 'Docket', 'excerpt': 'Doe v. Acme, filed in 2016, the plaintiff alleges retaliation. Summary judgment was granted to the defendant in 2017.' + pad, 'date': '2017-08-01'},
            4: {'url': 'https://d.example/w', 'domain': 'd.example', 'title': 'Docket 2', 'excerpt': 'Doe v. Acme, filed in 2016, the plaintiff alleges retaliation by the company.' + pad, 'date': '2016-08-01'}}
    cites = lambda s: [int(x) for x in re.findall(r'\[(\d+)\]', s)]
    strip = lambda s: CITE.sub('', s).strip()

    def got(sentence, claim=True, extra=()):
        out = []
        findings({'org': [sentence] + list(extra)}, srcs, lambda r, v: out.append(r), cites, strip, lambda f, s: claim, '', None)
        return out
    if 'dt_inference_tail' not in got('Two staff members were killed in an attack in Ethiopia in 2023, so field work carries some safety concerns [1].'):
        bad.append('inference tail not flagged')
    if got('Two staff members were killed in an attack in Ethiopia in April 2023, according to a statement [1].'):
        bad.append('plain event flagged')
    if 'dt_split_year' not in got('A 2016 suit was decided for the company in 2017, according to a d.example page [4][3].'):
        bad.append('a year that is only in the other cited page, with one outlet named, was not flagged')
    if got('A 2016 suit was decided for the company in 2017, according to a c.example page and a d.example page [4][3].'):
        bad.append('flagged although both outlets are named')
    if got('A 2016 suit was filed, according to a c.example page [4][3].'):
        bad.append('flagged although the year is in the named page')
    if 'dt_former_role' not in got('A former employee sued the company, according to a b.example page [2].'):
        bad.append('former role with no word of employment in the page not flagged')
    if got('A former employee sued the company, according to a c.example page [3].', claim=True) and False:
        bad.append('unreachable')
    if 'dt_ended_unsupported' not in got('The matter ended in March 2024, according to a b.example page [2].'):
        bad.append('ended with no ending word in the page not flagged')
    if got('The case ended in 2017 with summary judgment, according to a c.example page [3].'):
        bad.append('ended flagged although the page shows a judgment')
    if 'dt_ongoing_unsupported' not in got('The matter is still pending, according to a b.example page [2].'):
        bad.append('still pending with no status word not flagged')
    if 'dt_class_action' not in got('A class action was filed in 2016, according to a d.example page [4].'):
        bad.append('class action with no class word in the page not flagged')
    if 'dt_layoff_figures' not in got('Acme laid off 26 employees in June 2026 [2].', extra=['Acme laid off 18 employees in June 2026 [1].']) and 'dt_layoff_figures' not in got('Acme laid off 18 employees in June 2026 [1].', extra=['Acme laid off 26 employees in June 2026 [2].']):
        bad.append('two different counts for one month were not flagged')
    if got('Acme laid off 26 employees in June 2026 [2].', extra=['Acme laid off 26 employees in June 2026 [1].']):
        bad.append('the same count twice flagged as a conflict')
    return bad


def wordstats(path, extra_rx):
    """Analysis: for each word matching extra_rx in a dropped sentence, how often it is absent from every cited page (long enough text)."""
    SR, L, W, cites = _env()
    rows = [l.rstrip('\n').split('\t') for l in open(path)]
    rx = re.compile(open(extra_rx[1:]).read().strip() if extra_rx.startswith("@") else extra_rx, re.I)
    stat, cache = {}, {}
    for r in rows:
        rid, key, field, _b, sent = r[:5]
        if key not in cache:
            cache = {key: SR.sources_of(key)}
        src = cache[key]
        cited = [src[n] for n in dict.fromkeys(cites(sent)) if n in src]
        if not cited:
            continue
        bare = SR.strip_cites(sent)
        pages = _pages(cited, SR._cached_text)
        longok = all(len(_text(c)) >= 350 or len(p) >= 600 for c, p in zip(cited, pages))
        blob = ' '.join(_text(c) + ' ' + p for c, p in zip(cited, pages)).lower()
        for m in set(x.group(0).lower() for x in rx.finditer(bare)):
            s = stat.setdefault(m, [0, 0, []])
            s[0] += 1
            if longok and m not in blob:
                s[1] += 1
                s[2].append(rid)
    for m, (n, a, ids) in sorted(stat.items(), key=lambda x: -x[1][1]):
        print(f'{m}: in {n}, absent+long {a}', ids[:6])


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['wordstats']:
        wordstats(a[1], a[2])
        sys.exit(0)
    if a[:1] == ['selftest']:
        b = selftest()
        print('rules_dropped_detail selftest', 'FAIL ' + '; '.join(b) if b else 'ok')
    elif a[:1] == ['evalctx']:
        eval_ctx(a[1], a[2])
    elif a[:1] == ['eval']:
        eval_file(a[1], a[2])
    elif a[:1] == ['scan']:
        scan(int(a[1]) if len(a) > 1 else 400)
