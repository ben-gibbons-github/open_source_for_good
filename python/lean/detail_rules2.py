"""Go green step 4 DETAIL rules, second set (2026-12-03, from the Haiku and Sonnet 'detail' failures: lawsuit_haiku.py failures; the first set is lawsuit_rules.detail_rules and source_rules.splitsrc, which judge figures).
Each rule is a pure function of one sentence and the stored sources it cites (nothing is fetched) and is read by style_rules.findings. Findings:
  splitfact     the sentence names ONE outlet ("according to a dallasnews.com page [73][67][68]") and cites two or more sources, but a distinctive word of its claim (fired, restraint, commissioners, denies, semi-trailer ...)
                is in none of the named outlet's cited pages (its cached full text when there is one, else its stored excerpt) and is in another cited page: the attribution is wrong for that part of the claim
                (source_rules.splitsrc does the same for figures). Needs three such words and a cached full page of the named outlet (the stored excerpt is trimmed, so an absence there proves
                nothing), so a single paraphrase never counts. "according to the company's own website [120][259]" names the employer's own domain the same way. A second source named in the sentence ("and a BBC report
                says ...") owns its part and clears it.
  layoff_count_conflict  two layoff sentences of one employer give the same month and year, one with an approximate count and one exact, and the approximate one is logically contradicted by the exact one ("nearly 160" beside
                171; "more than 100" beside 99; "about 200" beside 150): the approximate sentence is dropped (the exact figure stays). Consistent roundings (more than 100 beside 106) are left alone.
Run `bash python/lean/dbc.sh py lean/detail_rules2.py selftest | live [--n N] | failing FILE` (read-only)."""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES = ('splitfact', 'layoff_count_conflict')

OUTLET = re.compile(r"according to (?:an?|the|its|their)?\s*([A-Z][\w.&'’-]*(?:\s+[A-Z][\w.&'’-]*){0,3}?|[a-z0-9-]+(?:\.[a-z0-9-]+)+)\s+(?:report|article|story|page|release|opinion|docket|notice|filing|news|piece)\b")
SECOND_VOICE = re.compile(r'\b(?:says|said|reports?|reported|lists|listed|listing|states|notes|records|shows|tracker|according to|a \w+ (?:page|article|report|post|piece)|an? [A-Z]\w+ (?:page|article|report))\b|\b[A-Z][a-zA-Z]+ (?:reports|says|said|notes|puts|counts|gives)\b')
WORD = re.compile(r"[A-Za-z][A-Za-z'’-]{4,}")
# Words that carry no claim of their own (connectives, reporting verbs, the vocabulary of every lawsuit / layoff / breach sentence). A word here is never a distinctive detail.
COMMON = set('''about after again against also although among another because before being between both could during either every first following found from gave have having into later least least might never other others
over several since some still such than that their them then there these they this those through under until upon used using were what when where whether which while whose will with within without would year years month months
according report reports reported page article story filing notice release news piece said says says stated states states claims claimed claim alleged alleging lawsuit lawsuits breach breaches layoff layoffs laid employees employee workers worker staff
people person patients patient students student county city state hospital school college university district system company group service services including included includes affected affecting reportedly according
january february march april may june july august september october november december monday tuesday wednesday thursday friday saturday sunday'''.split())
OWN = re.compile(r"\b(?:its|their|the [\w'’ -]{3,40}?['’]s) own (?:website|web site|page|site|press release|statement|message|notice|release)\b", re.I)

def _fold(t):
    import unicodedata
    return re.sub(r"[^a-z0-9 ]+", " ", unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()).strip()


_EMPLOYER_STOP = re.compile(r"[^a-z0-9]+")


def _text(src):
    return ' '.join(str(src.get(f) or '') for f in ('title', 'excerpt', 'passage'))


def _norm(t):
    return re.sub(r'[^a-z0-9.]+', ' ', t.lower().replace(',', ''))


def _stem(w):
    return w.lower().replace('’', "'").strip("'-")[:5]


def _distinct_words(p, name_tokens):
    out = {}
    for m in WORD.finditer(p):
        w = m.group(0)
        lw = w.lower()
        if lw in COMMON or lw in name_tokens or w[0].isupper() and m.start() > 0 and p[max(0, m.start() - 2):m.start()] not in ('. ', ': '):
            continue      # a capitalised word inside the sentence is a name (a place, an agency): names are the entity rules' business, not a detail of the claim
        out.setdefault(_stem(w), w)
    return out


def split_fact(sentence, cited, name='', page_text=None, need=3):
    """[words] of the sentence that are only in a cited source other than the named outlet's; empty when the rule does not apply."""
    p = sentence
    om = OUTLET.search(p)
    own = OWN.search(p) if not om else None
    if len(cited) < 2 or not (om or own):
        return []
    cut = om or own
    if SECOND_VOICE.search(p[:cut.start()] + " " + p[cut.end():]) or re.match(r"\s*(?:and|,|&|plus)\s", p[cut.end():]):      # "a D Magazine report and a Justia court record": two outlets named, each owns its part
        return []
    if om:
        toks = [t for t in _norm(om.group(1)).split() if len(t) >= 3 and t not in ("the", "and", "court", "news", "times", "post", "local", "com", "org", "www", "daily", "press")]
        if not toks:
            return []
        named = [c for c in cited if any(t in _norm(str(c.get("domain") or "") + " " + str(c.get("url") or "") + " " + str(c.get("title") or "")) for t in toks)]
    else:      # "according to the company's own website [120][259]": the named source is the employer's own domain
        ntok = [t for t in _fold(name).split() if len(t) >= 4 and t not in ("university", "college", "health", "county", "city", "department", "school", "schools", "hospital", "group", "system", "kommun", "region")]
        named = [c for c in cited if ntok and any(t in re.sub(r"[^a-z0-9]", "", _fold(str(c.get("domain") or c.get("url") or ""))) for t in ntok)]
    other = [c for c in cited if c not in named]
    if own:
        other = [c for c in other if not re.search(r"cdn|files|static|assets|cloud|amazonaws|wix|squarespace|storage|blob|content|\.pdf", str(c.get("domain") or "") + " " + str(c.get("url") or ""), re.I)]      # the employer's own file host is the own website
    if not named or not other:
        return []
    pages = [(page_text(str(c.get("url") or "")) if page_text else "") or "" for c in named]
    if not all(pages):
        return []      # the named outlet's full page is not cached yet (step 3 fetches it): its stored excerpt is trimmed, so an absence there proves nothing
    ntext = _norm(" ".join(_text(c) + " " + t for c, t in zip(named, pages)))
    otext = _norm(' '.join(_text(c) for c in other))
    if len(ntext) < 200 or len(otext) < 100:
        return []      # a stub or a bare title: nothing to compare
    nt = set(_EMPLOYER_STOP.sub(' ', (name or '').lower()).split())
    body = (p[:cut.start()] + ' ' + p[cut.end():])
    body = re.sub(r'\[[\d,\s\]\[]+\]', ' ', body)
    hits = []
    for st, w in _distinct_words(body, nt).items():
        if len(st) < 5:
            continue
        pat = r'\b' + re.escape(st)
        if not re.search(pat, ntext) and re.search(pat, otext):
            hits.append(w)
    return hits if len(hits) >= need else []


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------
QUAL_RX = r'(at least|more than|over|up to|as many as|fewer than|less than|no more than|under|nearly|almost|about|around|roughly|approximately|an estimated|estimated|some)'
COUNT_NOUN = r'(?:[a-z-]+\s+){0,3}?(?:employees|workers|staff|jobs|positions|people|teachers|roles|layoffs|patients|students|victims|residents|customers|records|individuals)\b'
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------
# layoff_count_conflict: two layoff sentences of one employer give the same month and year, one with an approximate count ("nearly 800") and one with an exact count (761, 770) within 12% of it: the approximate one is the
# source's headline rounding, and the summary tells the reader two figures for one round. The approximate sentence is the one that is dropped (the exact figure stays).
MONTHS = 'January February March April May June July August September October November December'.split()
MONTH_YEAR = re.compile(r'\b(?:\d{1,2}\s+)?(' + '|'.join(MONTHS) + r')\s+(?:\d{1,2},\s+)?(20\d\d)\b')
LAYOFF = re.compile(r'\b(?:laid off|lay off|laying off|layoffs?|let go|job cuts|redundanc\w+)\b', re.I)
LCOUNT = re.compile(r'(?:\b(?:laid off|lay off|laying off|cut|eliminat\w+|layoffs? of|let go)\s+(?:(?:' + QUAL_RX + r')\s+)?(\d{1,3}(?:,\d{3})+|\d{2,5})\b(?!\s*(?:%|percent|per cent))|(?<![\w$.,/-])(?:' + QUAL_RX + r'\s+)?(\d{1,3}(?:,\d{3})+|\d{2,5})\s+' + COUNT_NOUN + ')', re.I)


def _layoff_figure(bare):
    if not LAYOFF.search(bare):
        return None
    my = MONTH_YEAR.findall(bare)
    if len(set(my)) != 1:
        return None
    m = LCOUNT.search(bare)
    if not m:
        return None
    q = (m.group(1) or m.group(3) or '').lower()
    n = int((m.group(2) or m.group(4)).replace(',', ''))
    return my[0], n, q


def layoff_count_conflicts(sents, strip_cites):
    """[(field, sentence, 'about N vs M')] approximate-count layoff sentences contradicted by an exact one for the same month and year."""
    rows = []
    for f, ss in sents.items():
        for s in ss:
            r = _layoff_figure(strip_cites(s))
            if r:
                rows.append((f, s) + r)
    out = []
    for f, s, my, n, q in rows:
        if q not in ('nearly', 'almost', 'about', 'around', 'roughly', 'approximately', 'more than', 'over', 'at least'):
            continue
        for _f2, _s2, my2, n2, q2 in rows:
            if my2 != my or q2 or n2 == n:
                continue
            wrong = (n2 > n) if q in ('nearly', 'almost') else (n2 <= n) if q in ('more than', 'over', 'at least') else abs(n - n2) > 0.1 * n2      # "nearly 160" with an exact 171; "more than 100" with an exact 99; "about 200" with 150
            if wrong and abs(n - n2) <= 0.35 * n2:      # within a third: the same round told twice, not a part of it
                out.append((f, s, f'{q} {n} vs {n2}'))
                break
    return out


def findings(sents, sources, add, cites, strip_cites, is_claim, name='', page_text=None):
    """sents {field: [sentence]}; cites(s) -> the cited numbers; is_claim(field, sentence) -> a lawsuit / layoff / breach / death claim."""
    for f, s, why in layoff_count_conflicts(sents, strip_cites):
        add('layoff_count_conflict', (f, s, why))
    if not sources:
        return
    for f, ss in sents.items():
        for s in ss:
            nums = cites(s)
            cited = [sources[n] for n in dict.fromkeys(nums) if n in sources]
            if not cited or len(cited) != len(set(nums)) or not is_claim(f, s):
                continue
            hit = split_fact(strip_cites(s), cited, name, page_text)
            if hit:
                add('splitfact', (f, s, ', '.join(hit[:3])))


def selftest():
    """The shape is flagged; the same sentence that names both pages, one that cites one page, and one with a single paraphrased word are left alone."""
    bad = []
    pad = ' The report continues with further coverage of the matter and of the people concerned, in the usual detail of a local paper.' * 3
    srcs = {1: {'domain': 'wsp.wa.gov', 'url': 'https://wsp.wa.gov/x', 'title': 'Release', 'excerpt': 'Investigators found no criminal negligence in the death of an inmate arrested in May 2020.' + pad},
            2: {'domain': 'kitsapsun.com', 'url': 'https://kitsapsun.com/y', 'title': 'Investigation of jail death', 'excerpt': 'Officers subdued the inmate and strapped him into a restraint chair after the struggle, investigators wrote.' + pad}}
    PAGES = {"https://wsp.wa.gov/x": "Investigators found no criminal negligence in the death of an inmate arrested in May 2020. " + pad}      # the named outlet's cached full page
    ok = []
    s = 'An inmate died in the county jail in May 2020 after being subdued and strapped into a restraint chair, according to a wsp.wa.gov page [1][2].'
    findings({'org': [s]}, srcs, lambda r, v: ok.append(r), lambda x: [1, 2], lambda x: re.sub(r"\[[\d,\s]+\]", "", x).strip(), lambda f, x: True, "", PAGES.get)
    if ok != ['splitfact']:
        bad.append('a detail only in the second cited page, with a different outlet named, was not flagged')
    un = []
    findings({"org": [s]}, srcs, lambda r, v: un.append(r), lambda x: [1, 2], lambda x: re.sub(r"\[[\d,\s]+\]", "", x).strip(), lambda f, x: True, "", {}.get)
    if un:
        bad.append("flagged although the named outlet's full page is not cached (its excerpt is trimmed)")
    for sent, cs, why in (
            ('An inmate died in the county jail in May 2020 after being subdued and strapped into a restraint chair, according to a wsp.wa.gov page and a Kitsap Sun report [1][2].', [1, 2], 'a second outlet named'),
            ('An inmate died in the county jail in May 2020 after being strapped into a restraint chair, according to a Kitsap Sun report [2].', [2], 'one page cited'),
            ('An inmate died in the county jail in May 2020 after a struggle, according to a wsp.wa.gov page [1][2].', [1, 2], 'nothing only in the other page')):
        got = []
        findings({'org': [sent]}, srcs, lambda r, v: got.append(r), lambda x, _c=cs: _c, lambda x: re.sub(r"\[[\d,\s]+\]", "", x).strip(), lambda f, x: True, "", PAGES.get)
        if got:
            bad.append('flagged although ' + why)
    conf = []
    strip = lambda x: re.sub(r"\[[\d,\s]+\]", "", x).strip()
    findings({"org": ["Denver laid off nearly 160 employees in August 2025 [1].", "Denver laid off 171 employees in August 2025 [2]."]}, {}, lambda r, v: conf.append((r, v[1][:12])), lambda x: [], strip, lambda f, x: True)
    if conf != [("layoff_count_conflict", "Denver laid ")]:
        bad.append("nearly 160 beside an exact 171 for the same month was not flagged: " + str(conf))
    ok2 = []
    findings({"org": ["F5 laid off more than 100 employees in August 2025 [1].", "F5 laid off 106 employees in August 2025 [2]."]}, {}, lambda r, v: ok2.append(r), lambda x: [], strip, lambda f, x: True)
    if ok2:
        bad.append("more than 100 beside an exact 106 (consistent) was flagged")
    return bad


if __name__ == "__main__" and sys.argv[1:2] == ["selftest"]:
    print(json.dumps(selftest()))
    sys.exit(0)


if __name__ == '__main__':      # live [--n N]: every visible employer's stored summaries through the rules; failing FILE: the sentences of a failures dump (JSON lines with key, sentence)
    sys.path.insert(0, str(HERE))
    import sqlite3
    import lean_db as L
    import lawsuits as W
    import style_rules as SR
    a = sys.argv[1:]
    lim = int(a[a.index('--n') + 1]) if '--n' in a else 30
    cites = lambda s: [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
    isc = lambda f_, s_: W.is_lawsuit(s_) or W.is_event(f_, s_)
    if a[:1] == ['notes']:      # notes FILE [FROM]: the failing sentences with the reviewers' notes, one line each
        for i_, line in enumerate(Path(a[1]).read_text().splitlines()):
            if i_ >= int(a[2] if len(a) > 2 else 0):
                d = json.loads(line)
                print(i_, d['sentence'][:120], '||', d['note'][9:230])
    elif a[:1] == ['failing']:
        n = hit = 0
        for line in Path(a[1]).read_text().splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            n += 1
            out = []
            findings({'org': [d['sentence']]}, SR.sources_of(d['key']), lambda r, v: out.append((r,) + tuple(v)), cites, SR.strip_cites, isc, SR._name_of(d['key']), SR._cached_text)
            if out:
                hit += 1
                print('HIT', out[0][0], d['key'], '|', d['sentence'][:200], '|', out[0][3])
        print(f'{hit} of {n}')
    else:
        c = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        vis = set(L.visible_grades())
        cnt = 0
        for key, name, o, i, q in c.execute('SELECT employer_key, name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE ai_summary IS NOT NULL'):
            if key not in vis:
                continue
            sents = {f: L.split_sentences(t or '') for f, t in (('org', o), ('impact', i), ('qol', q))}
            out = []
            findings(sents, SR.sources_of(key), lambda r, v: out.append((r,) + tuple(v)), cites, SR.strip_cites, isc, name or '', SR._cached_text)
            for rr, f, s, why in out:
                cnt += 1
                if cnt <= lim:
                    print('LIVE', rr, key, '|', s[:230], '|', why)
                    if '--explain' in a:
                        srcs_ = SR.sources_of(key)
                        w1 = why.split(',')[0].strip()[:5].lower()
                        for n_ in dict.fromkeys(cites(s)):
                            t_ = _text(srcs_.get(n_, {}))
                            i_ = t_.lower().find(w1)
                            print(f"      [{n_}] {srcs_.get(n_, {}).get('domain')} cached={bool(SR._cached_text(str(srcs_.get(n_, {}).get('url') or '')))} holds {w1!r}: {t_[max(0, i_ - 60):i_ + 80] if i_ >= 0 else '-'}")
        print('live hits', cnt)
    sys.stdout.flush()
