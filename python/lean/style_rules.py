"""Summary style and consistency rules (the owner, 2026-11-20: "go through all of the summaries and look for logical inconsistencies, poor writing, duplicates and other issues, then build rules in
the go green script to fix them"; groups A and B approved in the popup that followed the report summaryReadabilityReport.md; US spelling is the default; placeholders keep their three lines).

Per employer (visible, with a summary), over its three summaries:
  spelling    one spelling standard inside an employer's summaries: US unless the employer is in the UK, Ireland, Australia or New Zealand (website domain or location); an employer that MIXES the two standards has each lowercase word of the other standard as a finding
  dup         a sentence repeated inside one summary, or in two of the employer's three summaries (exact, or the same words 85%+)
  latin       a run of CJK / Cyrillic / Arabic / Hebrew / Devanagari / Thai letters with no Latin rendering beside it in the sentence
  headcount   two headcounts of the employer (has / employs / about N employees) that differ 1.5x or more, with the same year or no year, not reconciled in one sentence that says they differ
  founded     two "founded / established" years that differ, with no word saying why (renamed, acquired, merged, formerly, originally, ...)
  rating      two overall ratings of the same review site that differ by 0.3+, with no distinct year and no word naming a different page (US, jobs, salaries, a country ...)
  scale       a financial total under $20 million for an employer whose summaries state 1,000 or more staff (probably another entity's filing)
  undated_event  a news event in the present tense with no year ("lays off", "agrees to pay", "settles", "sues")
  stat        a statistic that says nothing by itself ("the highest reported salary is ...")

    bash python/lean/dbc.sh py lean/style_rules.py audit [--json]      # go green step 5: counts, examples (chunked, cached)
    bash python/lean/dbc.sh py lean/style_rules.py test KEY~WITH~TILDES # one employer's findings
    bash python/lean/dbc.sh py lean/style_rules.py pull [--dry]            # the automatic fix: respell a mixed employer to its standard, drop every other offending sentence (no agents)
vet.admit refuses a submission that INTRODUCES any finding (`introduced`).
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
import lean_db as L  # noqa: E402

FIELDS = (('org', 'ai_summary'), ('impact', 'ai_impact_summary'), ('qol', 'employee_qol_summary'))
CITE = re.compile(r'\s*\[\d+\]')

# UK form -> US form. Only forms with no other meaning in the other standard (program, license, while, center in a proper name are handled by being lowercase-only).
PAIRS = [('organisation', 'organization'), ('organisations', 'organizations'), ('organisational', 'organizational'), ('organise', 'organize'), ('organised', 'organized'), ('organises', 'organizes'),
         ('organising', 'organizing'), ('recognise', 'recognize'), ('recognised', 'recognized'), ('recognises', 'recognizes'), ('recognising', 'recognizing'), ('centre', 'center'), ('centres', 'centers'),
         ('labour', 'labor'), ('labourer', 'laborer'), ('labourers', 'laborers'), ('behaviour', 'behavior'), ('behavioural', 'behavioral'), ('behaviours', 'behaviors'), ('favour', 'favor'),
         ('favourable', 'favorable'), ('favourite', 'favorite'), ('colour', 'color'), ('colours', 'colors'), ('catalogue', 'catalog'), ('catalogues', 'catalogs'), ('defence', 'defense'),
         ('offence', 'offense'), ('neighbourhood', 'neighborhood'), ('neighbourhoods', 'neighborhoods'), ('analyse', 'analyze'), ('analysed', 'analyzed'), ('fibre', 'fiber'), ('theatre', 'theater'),
         ('theatres', 'theaters'), ('honour', 'honor'), ('honours', 'honors'), ('harbour', 'harbor'), ('whilst', 'while'), ('judgement', 'judgment'), ('ageing', 'aging'), ('cancelled', 'canceled'),
         ('travelling', 'traveling'), ('modelling', 'modeling'), ('enrolment', 'enrollment'), ('artefact', 'artifact'), ('sceptical', 'skeptical'), ('programme', 'program'), ('programmes', 'programs'),
         ('licence', 'license'), ('licences', 'licenses')]
UK2US = dict(PAIRS)
US2UK = {us: uk for uk, us in PAIRS if us not in ('program', 'programs', 'license', 'licenses', 'while')}      # a US word that is also fine in the UK standard is never a finding there
UK_WORDS = re.compile(r'\b(' + '|'.join(sorted(UK2US, key=len, reverse=True)) + r')\b')      # lowercase only: a capitalised word is part of a name ("Community Health Centre")
US_WORDS = re.compile(r'\b(' + '|'.join(sorted(US2UK, key=len, reverse=True)) + r')\b')
RESPELL_WORDS = set(UK2US) | set(UK2US.values()) | set(US2UK) | set(US2UK.values())

UK_TLD = re.compile(r'\.(uk|ie|au|nz)(/|$)|\.(co|com|org|ac|gov)\.(uk|au|nz)(/|$)', re.I)
UK_PLACE = re.compile(r'\b(United Kingdom|England|Scotland|Wales|Northern Ireland|Ireland|Australia|New Zealand)\b')

NONLATIN = re.compile(r'[Ѐ-ӿ֐-׿؀-ۿऀ-ॿ฀-๿぀-ヿ㐀-䶿一-鿿가-힯]{2,}')
NONLATIN_RENDERED = re.compile(r'[Ѐ-ӿ֐-׿؀-ۿऀ-ॿ฀-๿぀-ヿ㐀-䶿一-鿿가-힯]+[\s)]*\([A-Za-z][^)]*\)|\([A-Za-z][^)]*\)\s*[Ѐ-ӿ֐-׿؀-ۿऀ-ॿ฀-๿぀-ヿ㐀-䶿一-鿿가-힯]')

HC_NOT = re.compile(r'\b(laid off|lay off|layoffs?|cut|cuts|fired|terminated|dismissed|strike|struck|union|members|represented|victims|injured|harmed|affected|eliminated|displaced|hired|hire|trained|helped|served|volunteers?|donat\w+|surveyed|reviewers?|respondents|say|said|rated|recommend|approve|percent|%|of its|of the)\b', re.I)
HC = re.compile(r'\b(?:has|had|employs|employing|employed|with|about|approximately|around|roughly|over|more than|nearly|estimated|estimates|lists|gives|reports|shows|headcount of|workforce of|staff of)\s+(?:about |around |roughly |approximately |nearly |more than |over |an estimated |some )?(\d{1,3}(?:,\d{3})+|\d{2,6})\s*(?:\+|plus)?\s*(?:full[- ]time |part[- ]time |total )?(employees|staff members|staff|workers|team members|people)\b', re.I)
HC_ACK = re.compile(r'\b(differ|differs|range|ranges|varies|vary|between|conflict|versus|whereas)\b', re.I)
YEAR = re.compile(r'\b(?:19|20)\d\d\b')
FOUNDED = re.compile(r'\b(founded|established)\b[^.;]{0,40}?\b((?:18|19|20)\d\d)\b', re.I)
FOUNDED_WHY = re.compile(r'\b(renamed|rebrand\w*|acquired|merged|merger|formerly|originally|predecessor|re-?founded|re-?established|relaunch\w*|spun|split|incorporated|registered|began|first|earlier)\b', re.I)
SITES = ('Glassdoor', 'Indeed', 'Niche', 'ZipRecruiter', 'Comparably', 'Kununu', 'Great Place To Work')
RATING = re.compile(r'\b(\d\.\d)\s*(?:out of|/)\s*5\b')
RATING_PAGE = re.compile(r'\b(US|U\.S\.|United States|UK|India|Canada|Australia|Germany|France|jobs|salaries|interviews?|benefits|Q&A|managers?|leadership|culture|work-life|senior|recommend\w*|CEO|detailed|rating of|category|categories|culture and values|compensation|diversity)\b', re.I)
REV = re.compile(r'\b(?:total )?revenue of \$(\d{1,3}(?:,\d{3})+)\b(?!\.\d|\s?(?:million|billion|thousand|trillion|[MBK]\b))', re.I)
EVENT = re.compile(r'\b(lays off|cuts (?:\d|jobs|staff|positions|workers)|agrees to pay|settles|sues|faces (?:a |an )?(?:lawsuit|probe|fine|charges|investigation)|shuts down|closes (?:its|a|the))\b', re.I)      # a news event in the present tense
STAT = re.compile(r'\b(?:the )?(?:highest|lowest) (?:reported|listed|known|recorded|stated) (?:salary|pay|wage)\b', re.I)


_SC = {}


def strip_cites(s):
    # speed only (optimize go green, 2026-12-03): 430k calls over 987 rows, about 30 per sentence; a pure function of the text, remembered per text
    try:
        return _SC[s]
    except KeyError:
        pass
    except TypeError:
        return CITE.sub('', s or '').strip()
    if len(_SC) > 60000:
        _SC.clear()
    r = _SC[s] = CITE.sub('', s or '').strip()
    return r


def locale_of(website, location):
    if (website and UK_TLD.search(website)) or (location and UK_PLACE.search(location)):
        return 'uk'
    return 'us'


def _norm(s):
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9 ]', '', strip_cites(s).lower())).strip()


_CW_STOP = set('the a an of in on at to for and or by with from its it is was are were as that this which has have had be been according page report says said state states stated also over into than their his her not but can will would one two'.split())


def _cw(s):
    return {w for w in re.sub(r'[^a-z0-9 ]', ' ', strip_cites(s).lower()).split() if len(w) > 2 and w not in _CW_STOP}


_THATYEAR = re.compile(r'\b(that year|this year|last year|next year)\b', re.I)


def _jacc(a, b):
    A, B = set(a.split()), set(b.split())
    return len(A & B) / max(1, len(A | B))


def spelling_hits(text, locale):
    return sorted(set((UK_WORDS if locale == 'us' else US_WORDS).findall(text or '')))


def respell(text, locale):
    """The text in the employer's standard (lowercase words only, citations untouched)."""
    if locale == 'us':
        return UK_WORDS.sub(lambda m: UK2US[m.group(1)], text or '')
    return US_WORDS.sub(lambda m: US2UK[m.group(1)], text or '')


# ------------------------------------------------------------------ typography (the owner, 2026-11-20 popup: "Build check and auto-fix"): stray whitespace and punctuation and raw HTML entities.
# tidy() only removes or decodes: it never adds a word (a decoded entity keeps its token count), so it is MECHANICAL for vet (tool 'tidy').
import html as _html  # noqa: E402

_ENT = re.compile(r'&(?:amp|quot|lt|gt|apos|nbsp|#\d+|#x[0-9a-fA-F]+);')


# A truncated source title or snippet left in a sentence ('Delegated Machine ...', 'equity and ... says'): the sentence is cut mid-thought (the owner, 2026-11-21 summary scan: 41 employers); no template can finish it, so it is dropped.
_ELLIPSIS = re.compile(r'\S\s?\.\.\.(?!\.)')


_PER_CENT = re.compile(r'(?<![\w.,])(\d+(?:,\d{3})*(?:\.\d+)?)[ \t]+per[ \t]+cent\b', re.I)      # "40 per cent", "2.5 per cent", "1,200 per cent" (a digit figure only: "six per cent" is left)
_MOJI = re.compile('[\u00c2-\u00f4][\u0080-\u00bf]+')
_ZEROSTAT = re.compile(r'\b0(?:\.0)? from 0 reviews\b|\bhas 0 reviews\b|\bwith 0(?:\.0)? from 0\b|\b0 reviews\b', re.I)      # 'a rating of 0.0 from 0 reviews' states nothing (the owner, 2026-11-21 summary scan: 8 employers): dropped


def _demoji(m):
    try:
        return m.group(0).encode('latin-1').decode('utf-8')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return m.group(0)


def tidy(text):
    """The text with HTML entities decoded and stray whitespace / punctuation removed: runs of spaces collapsed, no space before , ; . ! ? (a decimal like '2 .5' is left), ',,' / ', ,' -> ',', ',.' -> '.', a double full stop (not an ellipsis) -> one, no leading or trailing space, no zero-width or non-breaking space."""
    t = text or ''
    if _ENT.search(t):
        t = _html.unescape(t)
    t = _MOJI.sub(_demoji, t)      # UTF-8 read as Latin-1 ('fÃ¼r' -> 'für'; the owner, 2026-11-21 summary scan)
    t = re.sub('[\u00a0\u200b\u200c\u200d\ufeff]', ' ', t)
    t = re.sub(r'(?<=\S)[ \t]{2,}(?=\S)', ' ', t)
    t = re.sub(r',[ \t]*,+', ',', t)
    t = re.sub(r',\.', '.', t)
    t = re.sub(r'(?<=\S)[ \t]+([,;!?])(?=\s|$)', r'\1', t)
    t = re.sub(r'(?<=[A-Za-z\]\)])[ \t]+\.(?!\d)(?=\s|$)', '.', t)
    t = re.sub(r'(?<![.])\.\.(?![.])', '.', t)
    t = re.sub(r',[ \t]*((?:\[\d+\])+)(?=[ \t]*[.!?]?[ \t]*(?:\n|$))', r' \1', t)      # the owner, 2026-11-21 summary scan: 'in 2025, [73].' (a comma left in front of the citation at a sentence's end)
    t = re.sub(r', which makes claims,(?= (?:was|were|is|are|has|have|had)\b)', '', t)      # 'a complaint, which makes claims, was filed' -> 'a complaint was filed'
    t = re.sub(r', which makes claims(?=,)', '', t)      # step 15 batch 2, 2026-12-02: what an old word swap left ('a class action ..., which makes claims, according to'; OpenAI, Nemours)
    t = re.sub(r'\bclaimed (?=(?:[a-z-]+ ){1,3}claim\b)', '', t)      # ('a claimed sexual misconduct claim': Carleton, Lone Star)
    t = re.sub(r'\b([Aa]nd) and\b', r'\1', t)      # 'and and' (a doubled joining word)
    t = re.sub(r'\[(\d+(?:[ \t]*,[ \t]*\d+)+)\]', lambda m: ''.join('[%s]' % n.strip() for n in m.group(1).split(',')), t)      # the owner's summary scan, 2026-11-22: '[4, 7, 13]' is written '[4][7][13]' like every other marker
    t = re.sub(r'(?:\[\d+\][ \t]*){2,}', lambda m: _dedupe_markers(m.group(0)), t)      # the owner's rule-book audit, 2026-11-29: a stack that cites the same number twice ('[89] [89]', '[12][13][12]') keeps each number once (removal only)
    t = _PER_CENT.sub(r'\1%', t)      # the owner, 2026-12-14 (RadAI's summary: "90 per cent", "40 per cent"): a figure and "per cent" are written "90%" ("per cent" is dropped, so it is removal only)
    # (2026-11-22: the ', an allegation in a filed case' gloss is KEPT: the lawsuit rules and the serious-matter coverage check read it as the allegation label; removing it opened gaps)
    return t.strip()


def _dedupe_markers(stack):
    nums = re.findall(r'\[(\d+)\]', stack)
    if len(nums) == len(set(nums)):
        return stack      # no repeated number: untouched
    seen, out = set(), []
    for n in nums:
        if n not in seen:
            seen.add(n)
            out.append('[%s]' % n)
    return ''.join(out) + (' ' if stack.endswith((' ', '\t')) else '')


_PLUG_SKIP = False      # set only inside the audit's forked workers (_one_layered), which run the rule modules below separately from the core


def _plug_run(tag, sents, sources, name, add):
    """One rule module's findings (the calls findings() used to make inline, unchanged; each swallowed any exception exactly as before). True when it ran without an exception (only such a result is remembered by plugmemo)."""
    cit = lambda s: [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
    try:
        import lawsuits as _W
        ev = lambda f_, s_: _W.is_lawsuit(s_) or _W.is_event(f_, s_)
        if tag == 'entity':
            import entity_rules as ER
            ER.entity_findings(sents, sources, name, add, _W, strip_cites)
            import entity_rules2 as ER2
            ER2.entity_findings2(sents, sources, name, add, _W, strip_cites)
        elif tag == 'detail2':
            import detail_rules2 as DR2
            DR2.findings(sents, sources, add, cit, strip_cites, ev, name, _cached_text)
        elif tag == 'src2':
            import source_rules2 as SR2
            SR2.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'rdsrc':
            import rules_dropped_src as RDS
            RDS.findings(sents, sources, add, cit, strip_cites, ev)
        elif tag == 'rdentity':
            import rules_dropped_entity as RDE
            RDE.findings(sents, sources, name, add, _W, strip_cites, _cached_text)
        elif tag == 'detail':
            import rules_dropped_detail as RDD
            RDD.findings(sents, sources, add, cit, strip_cites, ev, name, _cached_text)
        elif tag == 'sweeps':
            import rules_dropped_sweeps as RDW
            RDW.findings(sents, sources, add)
        elif tag == 'rdstyle':
            import rules_dropped_style as RDST
            RDST.findings(sents, sources, add, name=name)
        elif tag == 'fact':
            import rules_dropped_fact as RDF
            RDF.findings(sents, sources, add, cit, strip_cites, _cached_text)
        elif tag == 'events':
            import rules_dropped_events as RDEV
            RDEV.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'fdang':
            import rules_fleet_dangle as _M_fdang
            _M_fdang.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'fconf':
            import rules_fleet_conflict as _M_fconf
            _M_fconf.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'fhost':
            import rules_fleet_host as _M_fhost
            _M_fhost.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'fstale':
            import rules_fleet_stale as _M_fstale
            _M_fstale.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'fgarb':
            import rules_fleet_garble as _M_fgarb
            _M_fgarb.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'frag':
            import rules_dropped_frag as RDFR
            RDFR.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'tense':
            import rules_dropped_tense as RDTN
            RDTN.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'lawnames':
            import rules_names_legal as RNL
            RNL.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'reltime':
            import rules_dropped_reltime as RDRT
            RDRT.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'eventdate':
            import rules_dropped_eventdate as RDED
            RDED.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'dups':
            import rules_dropped_dups as RDD2
            RDD2.findings(sents, sources, add, cit, strip_cites, ev, name)
        elif tag == 'matter':
            import matter_rules as MR
            MR.findings(sents, sources, add)
        return True
    except Exception:
        return False


def findings(texts, locale, sources=None, name='', key=None):
    """{rule: [items]} for one employer; texts = {'org': .., 'impact': .., 'qol': ..}. Items are (field, sentence) pairs unless noted."""
    out = {}
    add = lambda r, v: out.setdefault(r, []).append(v)
    sents = {f: L.split_sentences(texts.get(f) or '') for f, _c in FIELDS}
    alltext = ' '.join(texts.get(f) or '' for f, _c in FIELDS)
    mixed = bool(UK_WORDS.search(alltext)) and bool(US_WORDS.search(alltext))      # the defect is MIXING the two standards inside one employer's summaries (4,564 employers); an employer that is consistently UK or US is left alone (the owner can ask for the whole site on one standard)
    for f, _c in FIELDS:
        if texts.get(f):
            for _o, _n in repeat_attribution_fix(texts.get(f), f)[1]:
                add('repeatsrc', (f, _o))      # the same self-attribution on 3+ sentences: the later ones lose the phrase (tool restyle)
        if texts.get(f) and tidy(texts.get(f)) != texts.get(f):
            add('typography', (f, texts.get(f)[:200]))      # stray whitespace / punctuation / an HTML entity: tool 'tidy' fixes it
    for f, ss in sents.items():
        for s in ss:
            if dangling(s) and not dangling_fix(s):
                add('dangling', (f, s))      # ends on a joining word and cannot be repaired: dropped by the pull
            if _ZEROSTAT.search(strip_cites(s)):
                add('zerostat', (f, s))      # '0 reviews': nothing is stated; dropped by the pull
            if _ELLIPSIS.search(strip_cites(s)):
                add('ellipsis', (f, s))      # a truncated quote: dropped by the pull
            w = spelling_hits(s, locale) if mixed else []
            if w:
                add('spelling', (f, s, w))
            if NONLATIN.search(s) and not NONLATIN_RENDERED.search(s):
                add('latin', (f, s))
            if STAT.search(s):
                add('stat', (f, s))
            if EVENT.search(s) and not YEAR.search(s):
                add('undated_event', (f, s))      # "MUSC lays off 900" with no year reads as news from today; no agent can supply the year the source does not give here, so the sentence is dropped
    _cl = []      # the owner's summary scan, 2026-11-22: two sentences that cite a common source and say nearly the same thing (the same matter or service told twice), even when worded differently
    for f, _c in FIELDS:
        for s in sents[f]:
            if s.strip().startswith('Not enough evidence was available'):
                continue
            w = _cw(s)
            c = set(re.findall(r'\[(\d+)\]', s))
            nm = frozenset(re.findall(r'\d[\d,.]*\d|\d', strip_cites(s)))
            hit = None
            if len(w) >= 6 and c:
                for pf, ps, pw, pc, pn in _cl:
                    if len(pw) >= 6 and c == pc and nm == pn:
                        j = len(w & pw) / max(1, len(w | pw))
                        if 0.72 <= j < 0.85:
                            hit = (pf, ps)
                            break
            if hit:
                add('dupclaim', (f, s, hit[0]))
            else:
                _cl.append((f, s, w, c, nm))
            if _THATYEAR.search(strip_cites(s)) and not re.search(r'\b(19|20)\d\d\b', strip_cites(s)):
                add('thatyear', (f, s))      # 'that year' / 'this year' / 'next year' with no year anywhere in the sentence: the reader cannot place it; dropped by the pull
    seen = []      # (field, idx, normalised)
    for f, _c in FIELDS:
        for i, s in enumerate(sents[f]):
            n = _norm(s)
            if len(n.split()) < 8 or s.strip().startswith('Not enough evidence was available'):      # the placeholder of a summary that could not be written is meant to repeat across fields
                continue
            for pf, pi, pn in seen:
                if pn == n or _jacc(pn, n) >= 0.85:
                    add('dup', (f, s, pf))
                    break
            else:
                seen.append((f, i, n))
    try:      # the owner, 2026-11-26 ("widen the duplicate rule"): the same fact said twice in one summary, by content words (vet._content_duplicate: 0.8+ overlap, or 0.7+ for 8+ content words, same figures)
        import vet as _V
        for f, _c in FIELDS:
            _fs = [s for s in sents[f] if not s.strip().startswith('Not enough evidence was available')]
            _hit = set()
            for i, s in enumerate(_fs):
                if s in _hit:
                    continue
                for o in _fs[:i]:
                    if o not in _hit and _V._content_duplicate(s, o):
                        add('dupcontent', (f, s, f))
                        _hit.add(s)
                        break
    except ImportError:
        pass
    # headcounts
    per = []
    for f, ss in sents.items():
        for s in ss:
            p = strip_cites(s)
            if HC_NOT.search(re.sub(r'\b(with|has|had)\b', '', p, flags=re.I)):
                continue
            for m in HC.finditer(p):
                n = int(m.group(1).replace(',', ''))
                if n >= 10 and not (1900 <= n <= 2030):
                    per.append((n, f, s, [int(y) for y in YEAR.findall(p)]))
    conflict = False
    for i in range(len(per)):
        for j in range(i + 1, len(per)):
            a, b = per[i], per[j]
            if a[0] == b[0]:
                continue
            if max(a[0], b[0]) / min(a[0], b[0]) < 1.5:
                continue
            if not a[3] or not b[3] or set(a[3]) & set(b[3]):
                conflict = True
    if conflict:
        ack = {x[2] for x in per if HC_ACK.search(x[2]) and sum(1 for y in per if y[2] == x[2]) >= 2}
        others = [x for x in per if x[2] not in ack]
        if not (ack and not others):
            for n, f, s, _y in per:
                add('headcount', (f, s))
    # founded years
    fy = []
    for f, ss in sents.items():
        for s in ss:
            for m in FOUNDED.finditer(strip_cites(s)):
                fy.append((int(m.group(2)), f, s))
    if len({y for y, _f, _s in fy}) >= 2 and not any(FOUNDED_WHY.search(s) for _y, _f, s in fy):
        for _y, f, s in fy:
            add('founded', (f, s))
    # same-site ratings
    for site in SITES:
        rs = []
        for f, ss in sents.items():
            for s in ss:
                p = strip_cites(s)
                if site.lower() in p.lower() and RATING.search(p) and re.search(r'overall|rating|rates|rated|stars', p, re.I):
                    rs.append((float(RATING.search(p).group(1)), f, s, [int(y) for y in YEAR.findall(p)], bool(RATING_PAGE.search(p))))
        for i in range(len(rs)):
            for j in range(i + 1, len(rs)):
                a, b = rs[i], rs[j]
                if abs(a[0] - b[0]) < 0.3:
                    continue
                if a[3] and b[3] and not (set(a[3]) & set(b[3])):
                    continue
                if a[4] or b[4]:
                    continue
                add('rating', (a[1], a[2]))
                add('rating', (b[1], b[2]))
    # scale: a small total beside a large staff
    staff = max([n for n, _f, _s, _y in per] or [0])
    if staff < 1000:
        for f, ss in sents.items():
            for s in ss:
                for m in re.finditer(r'\b(\d{1,3}(?:,\d{3})+|\d{4,6})\s*(?:\+|plus)?\s*(?:employees|staff members|staff|workers|team members)\b', strip_cites(s), re.I):
                    if not HC_NOT.search(s):
                        staff = max(staff, int(m.group(1).replace(',', '')))
    if staff >= 1000:
        for f, ss in sents.items():
            for s in ss:
                m = REV.search(strip_cites(s))
                if m and int(m.group(1).replace(',', '')) < 20_000_000:
                    add('scale', (f, s))
    date_findings(sents, locale, sources, add)
    try:      # 2026-12-03: second set of date rules (date_rules2.py: undated_pagedate, undated_and_dated, date_malformed)
        import date_rules2 as DR2
        import lawsuits as _WD
        DR2.date_findings2(sents, sources, add, _WD, strip_cites, lambda s_: [int(x) for g in L.CITATION.findall(s_) for x in re.findall(r'\d+', g)], RD, UNDATED_WORD)
    except Exception:
        pass
    ratingsrc_findings(sents, sources, add)
    ownsite_findings(sents, sources, name, add)
    listingsrc_findings(sents, sources, add)
    import source_rules as SRCR      # the source of a lawsuit / layoff / breach / death claim (badsrc, trackerunlabelled, splitsrc)
    import lawsuits as _W2
    SRCR.findings(sents, sources, add, lambda s: [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)], strip_cites, lambda f_, s_: _W2.is_lawsuit(s_) or _W2.is_event(f_, s_))
    if not _PLUG_SKIP:      # the rule modules below run through _plug_run (round 23, speed only): the same calls as before, in one place, so the audit can memoise each module's findings by its own code (plugmemo.py)
        _plug_run('entity', sents, sources, name, add)      # entity_rules.py + entity_rules2.py (2026-12-03): a claim about another organisation than the employer; the event sentence says its subject is another organisation
        _plug_run('detail2', sents, sources, name, add)      # detail_rules2.py: splitfact, layoff_count_conflict
        _plug_run('src2', sents, sources, name, add)      # source_rules2.py: src_multihost, src_namedbad, src_poorhost, src_lawfirm_ad
        _plug_run('rdsrc', sents, sources, name, add)      # rules_dropped_src.py: a claim resting only on review-site, law-firm, student-press, vendor-listing, union or newswire pages
        _plug_run('rdentity', sents, sources, name, add)      # rules_dropped_entity.py: kinds entity and date
    unnamedsrc_findings(sents, sources, add)
    wording_findings(sents, sources, add)
    findings_outcome_findings(sents, add)
    unsupported_findings(sents, sources, add)
    hand_findings(sents, add)
    repeat_findings(sents, add)
    if not _PLUG_SKIP:
        _plug_run('detail', sents, sources, name, add)      # 2026-12-03: rules from the dropped-sentence queue, kind detail (rules_dropped_detail.py): dt_former_role, dt_split_year, dt_ended_unsupported, dt_ongoing_unsupported, dt_inference_tail
        _plug_run('fact', sents, sources, name, add)      # 2026-12-03: rules from the error queue, kinds factcheck / fixsweep / sonnet (rules_dropped_fact.py): ft_figure_unsupported, ft_age_person, ft_lawfirm_host
        _plug_run('sweeps', sents, sources, name, add)      # 2026-12-03: rules from the error queue, the new rows (rules_dropped_sweeps.py): sw_fragment, sw_stale_progressive, sw_cite_garble
        _plug_run('rdstyle', sents, sources, name, add)      # 2026-12-03: rules from the error queue, the errsweep style kinds (rules_dropped_style.py): rs_repeat, rs_place_review, rs_place_benefit, rs_place_headcount, rs_page_pointer
    if not _PLUG_SKIP:
        _plug_run('events', sents, sources, name, add)      # 2026-12-04 CANDIDATE rules (rules_dropped_events.py): ev_month_unsupported, ev_roundup_source, ev_entity_variant
        _plug_run('fdang', sents, sources, name, add)      # 2026-12-04 fleet candidate rules (rules_fleet_dangle.py)
        _plug_run('fconf', sents, sources, name, add)      # 2026-12-04 fleet candidate rules (rules_fleet_conflict.py)
        _plug_run('fhost', sents, sources, name, add)      # 2026-12-04 fleet candidate rules (rules_fleet_host.py)
        _plug_run('fstale', sents, sources, name, add)      # 2026-12-04 fleet candidate rules (rules_fleet_stale.py)
        _plug_run('fgarb', sents, sources, name, add)      # 2026-12-04 fleet candidate rules (rules_fleet_garble.py)
        _plug_run('frag', sents, sources, name, add)      # 2026-12-04 CANDIDATE rules (rules_dropped_frag.py): frag_noverb, frag_public_company
        _plug_run('tense', sents, sources, name, add)      # 2026-12-04 CANDIDATE rules (rules_dropped_tense.py): tense_old_source_now, tense_future_passed, tense_outlet_absent
        _plug_run('dups', sents, sources, name, add)      # 2026-12-04 CANDIDATE rules (rules_dropped_dups.py): dup_figure_topic, dup_quantity_conflict
        _plug_run('lawnames', sents, sources, name, add)      # 2026-12-13 CANDIDATE rule (rules_names_legal.py): legal_person_named (the owner: no filing or lawsuit ever names anyone by name)
        _plug_run('reltime', sents, sources, name, add)      # 2026-12-04 CANDIDATE rules (rules_dropped_reltime.py): rt_now_adverb, rt_this_period, rt_recent_noun, rt_plan_undated
        # _plug_run('eventdate', sents, sources, name, add)      # 2026-12-08 CANDIDATE rule (rules_dropped_eventdate.py): ed_event_date_unsupported (a legal/event month or year no cited title, excerpt or date holds)
        _plug_run('matter', sents, sources, name, add)     # 2026-12-03: the same matter told twice (matter_rules.py): two event sentences of one employer with an event class, a figure and a year in common that cite one source or two pages of one site; the pull drops the weaker
    charge_outcome_findings(sents, add)
    timing_findings(sents, sources, add)
    serious_findings(sents, sources, name, add)
    sweep_findings(sents, sources, name, add, key)
    unswept_findings(texts, key, add)
    opening_findings(texts, key, add)
    fix_findings(texts, key, add)
    try:      # 2026-11-26: a count taken from a source the sentence calls undated, with no year (rule-book figure_count_from_undated_source). The step 5 marker adds 'in an undated source' to a negative sentence, and the rule-book then wants the count dated or cut: the two cannot both hold for this sentence, so the pull drops it
        _fu = _figure_undated_rx()
        if _fu:
            for f, _c in FIELDS:
                for s in sents[f]:
                    if _fu.search(s):
                        add('figure_undated', (f, s))
    except Exception:
        pass
    try:      # the owner, 2026-11-26 (7: contradictions are yellow flags, but a FAILURE when one source's figure differs from itself): two sentences citing a common source give different counts of the same thing
        import flagrules as _FR
        for f, _c in FIELDS:
            for _i, _j, _noun, _vi, _vj in _FR.same_source_conflicts(sents[f]):
                add('conflict_samesource', (f, sents[f][_j], _noun))
    except ImportError:
        pass
    host_article_findings(sents, add)
    allege_findings(sents, add)
    legal_conclusion_findings(sents, sources, name, add)
    generic_source_findings(sents, sources, name, add)
    figure_findings(sents, sources, add)
    nm = '' if re.search(r'[|,]', name or '') else (name or '')
    for f, _c in FIELDS:
        for kind, old, _new in restyle_text(texts.get(f) or '', nm, f)[1]:
            add(kind, (f, old))
    return out


# ------------------------------------------------------------------ date rules (the owner, 2026-11-20: the date audit, section 7 of summaryReadabilityReport.md; D1 reviews dated or marked undated,
# D2 negative findings dated or reported as undated, D3 a year the cited source text does not hold, D4 one date format per employer, D5 no relative time word without a year, D6 a review site's stored
# date is never a review's date: review_dates.source_date)
import review_dates as RD  # noqa: E402

MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
DATE_WORDS = {m.lower() for m in MONTH_NAMES} | {'jan', 'feb', 'mar', 'apr', 'jun', 'jul', 'aug', 'sep', 'sept', 'oct', 'nov', 'dec', 'updated', 'on', 'an', 'undated', 'page', 'in', 'source'}      # the words a redate / respell may ADD (vet.admit)
REVSENT = re.compile(r'\b(ratings?|rated|scores?|reviews?|reviewers?|recommend\w*|approv\w+|\d(?:\.\d)?\s*(?:out of|/)\s*\d+|stars?)\b', re.I)
NEGEVENT = re.compile(r'\b(lawsuits?|sued|sues|settled|settles|settling|settlement (?:agreement|payment|of|with)|fined|fines?|penalt\w+|violations?|OSHA|fraud\w*|layoffs?|laid off|lays off|breach\w*|class action|subpoena\w*|wrongful|malpractice|indict\w+|convict\w+|consent (?:decree|order)|citations?|killed|fatal\w*|injur\w+|strikes?|struck|recall\w*|NLRB|unfair labor|discriminat\w+|harass\w+|investigat\w+|probe)\b', re.I)
POLICY = re.compile(r"\b(own (?:site|website|page|pages|policy|code)|company's own|employer's own|policy|policies|code of conduct|does not (?:tolerate|discriminate)|zero tolerance|prohibits?|committed to|commitment|no (?:record|evidence|lawsuit|violation|complaint|citation)s?|found no|has no|none|must not|may not|ethics|non-?discrimination|anti-?(?:harassment|discrimination)|equal opportunity)\b", re.I)
UNDATED_WORD = re.compile(r'\bundated\b|\bno (?:stated |known )?date\b|\bdate (?:is )?unknown\b|\bnot dated\b', re.I)
REL = re.compile(r'\b(currently|at present|presently|recently|this year|last year|so far this year|to date|these days|nowadays|as of now|at the moment|at this time|latest|newest|most recent(?:ly)?)\b', re.I)
# relative_date (the owner, 2026-12-03): a summary is read at any time, so "a week ago", "last year", "recently", "over the past decade" go stale. Flagged EVEN WITH a year in the sentence; the pull drops the sentence.
# Case-sensitive on purpose: lowercase phrases, plus the sentence-initial capitalised forms; Title-Case names (Today Show, Last Mile, Next Era, Recently Inc) never match; quoted titles are removed first.
_RD_UNIT = r'(?:days?|weeks?|months?|years?|decades?)'
_RD_PERIOD = r'(?:week|month|year|quarter|summer|winter|spring|fall|autumn|decade|season|weekend)'
RELDATE = re.compile('|'.join([
    r'\b' + _RD_UNIT + r' ago\b',
    r'\b(?:a few|several|some|\d+|one|two|three|four|five|six|seven|eight|nine|ten) ' + _RD_UNIT + r' back\b',
    r'(?<![\w-])(?:[Ll]ast|[Tt]his|[Nn]ext|[Tt]his past) ' + _RD_PERIOD + r'\b(?!\s+(?:of|to)\b)',
    r'\bearlier this\b|\bso far this\b',
    r'(?<![\w\'-])(?:yesterday|today|tomorrow|tonight)\b(?!\.\w)(?! and (?:for|into|in) (?:the )?future)|^(?:Yesterday|Today|Tomorrow|Tonight)\b(?! [A-Z])',
    r'\b[Ii]n recent (?:months|years|weeks|decades)\b|\brecent years\b',
    r'(?<![\w\'-])(?:(?<!most )recently(?! (?:returning|incarcerated|released from|arrived|homeless|unemployed|discharged))|currently|lately|presently|nowadays)\b|^(?:Recently|Currently|Lately|Presently|Nowadays)\b(?! [A-Z])',
    r'\bat present\b|(?<![Uu]p )(?<![Uu]p-)\bto date\b|\bas of now\b|\bthese days\b|\bat the moment\b|\bright now\b|\b(?:until|up to) now\b|\bfrom now on\b',
    r'\bjust (?:announced|released|launched|unveiled)\b',
    r'\b(?:is|are|has|have) now\b',
    r'\b(?:over|in|during|across|throughout|for) the (?:past|last) (?:[\w-]+ ){0,2}' + _RD_UNIT + r'\b',
    r'\bthe past (?:[\w-]+ ){0,2}' + _RD_UNIT + r'\b|\bthese (?:past|last) (?:[\w-]+ ){0,2}' + _RD_UNIT + r'\b',
    r'\bhace \d+ (?:años|meses|días|semanas)\b|\bil y a \d+ (?:ans|mois|jours|semaines)\b|\bvor \d+ (?:Jahren|Monaten|Tagen|Wochen)\b|\bel año pasado\b|\bl\'année dernière\b|\bletztes Jahr\b',
]))
_QUOTED = re.compile(r'"[^"]*"|“[^”]*”|‘[^’]*’')


def relative_date_phrase(sentence):
    """The relative-date phrase a sentence uses as its OWN timing (None if none); text inside quotation marks (a cited headline) is not the sentence's own timing."""
    p = _QUOTED.sub(' ', strip_cites(sentence))
    m = RELDATE.search(p)
    return m.group(0) if m else None


# relative_date_fix (2026-12-03): the pull REWRITES a relative-date sentence by REMOVING the time word or phrase when that is safe (tool restyle: removal only, no word is added); every other one is dropped.
# Present-state words (currently, presently, nowadays, "is now", at present, right now, to date, today ...) go when the sentence has no negation or condition. Event-timed phrases (recently, lately, N years ago, last year,
# in recent years, over the past decade, just announced) go only when the same sentence also states an absolute year, so the fact stays anchored. Anything else (yesterday, this year, "now expected", a quoted title,
# a phrase in the middle of a clause with no comma) is left to the drop.
_RD_AUX = {'is', 'are', 'was', 'were', 'has', 'have', 'had', 'be', 'been', 'also', 'and', 'but', 'which', 'that', 'who', 'will', 'can', 'may', 'would', 'could', 'should', 'does', 'did', 'then'}
_RD_NEG = re.compile(r"\b(?:not|no|never|none|neither|nor|without|cannot|unable|if|unless|until|whether|when|once|while|although|though)\b|n't", re.I)
_RD_PREP = {'in', 'at', 'by', 'with', 'to', 'from', 'as', 'for', 'after', 'over', 'on', 'and', 'under', 'near', 'across'}
_RD_NUMW = r'(?:an?|\d+|a few|a couple of|several|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty)'
_RD_APPROX = r'(?:(?:about|roughly|around|nearly|almost|approximately|some|more than|over|just over|barely) )?'
_RD_BADNEXT = {'expected', 'set', 'planned', 'due', 'likely', 'scheduled', 'about', 'being', 'going', 'poised', 'preparing', 'seeking', 'reportedly', 'called', 'named', 'known', 'renamed', 'branded'}
_RD_DET = {'a', 'an', 'the', 'its', 'their', 'our', 'his', 'her', 'this', 'these', 'those', 'of', 'in', 'for', 'with', 'by', 'as', 'to', 'very', 'most', 'more', 'other', 'any', 'some', 'no', 'each', 'one', 'two', 'three'}
_RD_PRESENT_ADV = {'currently', 'presently', 'nowadays'}
_RD_PRESENT_TAIL = {'at present', 'at the moment', 'right now', 'these days', 'as of now', 'to date', 'today'}
_RD_EVENT_ADV = {'recently', 'lately'}


def _rd_cap(t):
    return re.sub(r'^(\W*)([a-z])', lambda m: m.group(1) + m.group(2).upper(), t, count=1)


def _rd_fix_body(body):
    """body (a sentence without its citations / full stop) with every relative-date phrase removed, or None when one cannot be removed safely."""
    if re.search(r'["“”‘’″]', body) or "'s " in body and re.search(r"\btoday's\b", body, re.I):
        return None
    ms = list(RELDATE.finditer(body))
    if not ms:
        return None
    has_year = bool(YEAR_ANY.search(body))
    neg = bool(_RD_NEG.search(body))
    for m in reversed(ms):
        t, a, z = m.group(0), m.start(), m.end()
        low = t.lower()
        before, after = body[:a], body[z:]
        word_before = (re.findall(r"[\w'-]+", before[-30:]) or [''])[-1].lower() if before.strip() else ''
        nxt = (re.findall(r"[\w$%'-]+", after[:30]) or [''])[0].lower()
        present = low in _RD_PRESENT_ADV or low in _RD_PRESENT_TAIL or re.fullmatch(r'(?:is|are|has|have) now', low)
        if neg:      # an absence or a condition ("no layoffs in the past year", "not currently hiring") would turn into a timeless claim
            return None
        if not present and not has_year:
            return None
        if low.startswith('just '):
            body = before + t[5:] + after      # 'just announced' -> 'announced'
            continue
        mm = re.fullmatch(r'(is|are|has|have) now', low)
        if mm and re.search(r'\b(?:was|were|formerly|previously|used to|former|earlier|originally|began|founded|acquired|renamed|once|then)\b', body):      # 'is now' contrasts with a past state: the contrast would be lost
            return None
        if re.search(r'(?:past|last) ', low) and low.startswith(('in the ', 'over the ', 'for the ', 'during the ', 'the past', 'these ')) and re.search(r'\d', before[-60:]):      # a counted figure ('2,300 staff in the last year') would lose its period
            return None
        if mm:
            if nxt in _RD_BADNEXT or nxt.isdigit() or nxt.startswith('$'):
                return None
            body = before + t[:len(mm.group(1))] + after
            continue
        if low in ('yesterday', 'tomorrow', 'tonight', 'this year', 'next year', 'so far this year', 'earlier this', 'so far this', 'from now on') or re.match(r'(?:this|next) (?!past)', low) or low.startswith(('until now', 'up to now')):
            return None
        if re.search(r'\bago$|\bback$', low):      # 'about three years ago': take the number and its approximator with it ('a few months back' already holds its number)
            if low.endswith('ago'):
                b2 = before.rstrip() + ' '
                m2 = re.search(r'(?:(?:about|roughly|around|nearly|almost|approximately|some|more than|over|just over|barely) )?' + _RD_NUMW + ' $', b2)
                if not m2:
                    return None
                before = b2[:len(b2) - len(m2.group(0))].rstrip()
                a = len(before)
            loose = True
        elif low.startswith(('the past', 'these ')) and re.search(r'(?:^|\s)(?:[Oo]ver|[Ii]n|[Dd]uring|[Aa]cross|[Tt]hroughout|[Ff]or) $', before.rstrip() + ' '):
            before = re.sub(r'(?:^|\s)(?:[Oo]ver|[Ii]n|[Dd]uring|[Aa]cross|[Tt]hroughout|[Ff]or)\s*$', '', before)
            a = len(before)
            loose = False
        else:
            loose = low.lower().startswith(('last ', 'this past ')) or low in ('recently', 'lately')
        bb = before.rstrip()
        if bb.lower() in ('more', 'most'):      # 'More recently, ...' / 'Most recently, ...' lose the comparative with the adverb
            bb = before = ''
        aa = after.lstrip()
        adv =low in _RD_PRESENT_ADV or low in _RD_EVENT_ADV
        if a == 0 or not bb:      # leading: 'Currently, the firm ...' / 'Over the past decade, the firm ...'
            if aa.startswith(','):
                body = _rd_cap(aa[1:].lstrip())
            elif not aa[:1].isalpha():
                return None
            elif adv or low.startswith(('last ', 'this past ')) or low in _RD_PRESENT_TAIL:
                body = _rd_cap(aa)
            else:
                return None
        elif not aa or aa[0] in ',;':      # trailing, or closing a comma-bounded aside
            if bb.endswith(',') and aa.startswith(','):
                body = bb + aa[1:]
            elif aa.startswith(','):
                body = bb + aa
            else:
                body = bb.rstrip(',') + (' ' + aa if aa else '')
        elif bb.endswith(',') and (adv is False) and not aa.startswith(','):
            return None
        elif adv or (loose and nxt in _RD_PREP):
            nw = (re.findall(r"[a-z']+", nxt) or [''])[0]
            if adv and not (word_before in _RD_AUX or re.fullmatch(r'[a-z]+(?:s|ed)', nw) and nw not in ('this', 'its', 'as', 'is', 'was', 'has', 'less', 'was')):
                return None
            if adv and word_before not in _RD_AUX and word_before.endswith('s') and nw.endswith('ed'):      # 'companies currently owned' (a passive participle after a plural noun) does not read without the adverb
                return None
            if adv and (word_before in _RD_DET or re.match(r'\d|\$', nxt)):
                return None
            if bb.endswith(','):
                return None
            body = bb + ' ' + aa
        else:
            return None
    out = tidy(re.sub(r'[ \t]{2,}', ' ', body)).strip()
    if relative_date_phrase(out) or len(out.split()) < 4 or re.search(r',\s*$|\s,|^[,;]', out):
        return None
    return out


def relative_date_fix(sentence):
    """The sentence with its relative-date phrase removed (citations and the closing full stop kept), or None when it cannot be done safely (the pull then drops it). Removal only: no word is added."""
    m = re.match(r'^(.*?)((?:\s*\[\d+(?:,\s*\d+)*\])*\s*[.!?]?\s*)$', sentence, re.S)
    body, tail = m.group(1), m.group(2)
    if not relative_date_phrase(sentence) or '[' in body:
        return None
    nb = _rd_fix_body(body)
    if not nb or nb == body:
        return None
    return nb + tail


def relative_date_selftest():
    """Problems (empty = proven): each shape is rewritten by removal only, and the unsafe shapes are left for the drop."""
    bad = []
    good = [
        ('The firm currently employs 300 people in Texas [1].', 'The firm employs 300 people in Texas [1].'),
        ('The firm is currently led by a board of five [1].', 'The firm is led by a board of five [1].'),
        ('Currently, the firm operates 12 clinics [2].', 'The firm operates 12 clinics [2].'),
        ('The firm owns two plants today [3].', 'The firm owns two plants [3].'),
        ('The firm is now a subsidiary of Acme Corp [1].', 'The firm is a subsidiary of Acme Corp [1].'),
        ('The firm was fined in 2021, about three years ago, over unsafe wiring [1].', 'The firm was fined in 2021, over unsafe wiring [1].'),
        ('The firm was recently recognized in 2024 as a top employer [1].', 'The firm was recognized in 2024 as a top employer [1].'),
        ('In 2023 the firm opened a plant in Ohio last year [1].', 'In 2023 the firm opened a plant in Ohio [1].'),
        ('Over the past decade, the firm grew to 900 staff by 2024 [1].', 'The firm grew to 900 staff by 2024 [1].'),
        ('The firm has raised $5 million to date [1].', 'The firm has raised $5 million [1].'),
    ]
    for old, new in good:
        got = relative_date_fix(old)
        if got != new:
            bad.append(f'relative_date_fix({old[:50]!r}) = {got!r}, wanted {new!r}')
    keep = [
        'The firm announced a recall yesterday [1].',
        'The firm recently opened a second plant in Ohio [1].',      # no absolute year: an event with no anchor goes to the drop
        'The firm is not currently hiring in Ohio [1].',
        'The firm is now expected to open a plant in 2026 [1].',
        'The firm will open a plant this year [1].',
        'The firm has grown over the past decade to 900 staff [1].',
        'The firm opened an office a few months back in Leeds [1].',
        'The firm called it "the largest launch of the last year" in 2024 [1].',
    ]
    for s in keep:
        if relative_date_fix(s) is not None:
            bad.append(f'relative_date_fix should leave {s[:55]!r} to the drop')
    return bad


YEAR_ANY = re.compile(r'\b(?:19[5-9]\d|20[0-3]\d)\b')
YEAR_CLAIM = re.compile(r'(?<![:\d/-])\b((?:19[5-9]|20[0-3])\d)\b(?![-:/])')
SKIP_YEAR = re.compile(r'\b(fiscal|FY|since|between|founded|established|incorporated|valid|expires?|through|until|by)\b|\b(?:19|20)\d\d (?:to|and|-) (?:19|20)\d\d\b', re.I)
DATEFMTS = {'mdy': re.compile(r'\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?) (\d{1,2}), ((?:19|20)\d\d)\b'),
            'dmy': re.compile(r'\b(\d{1,2}) ((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?) ((?:19|20)\d\d)\b'),
            'iso': re.compile(r'\b((?:19|20)\d\d)-(\d\d)-(\d\d)\b')}
# ------------------------------------------------------------------ group C: style rewrites (the owner, 2026-11-20 popups: "build checks and the automatic fixes"; statement first for "Y says X")
# Every rewrite here is MECHANICAL and meaning-preserving; a sentence the templates cannot rewrite is left alone (never dropped: dropping the 100,000+ source-first sentences would delete the site's content).
SRC_NOUN = re.compile(r'\b(page|pages|site|website|profile|listing|docket|release|report|article|filing|record|statement|announcement|database|directory|post|piece|document|brochure|record|bulletin|summary|profile|policy)\b', re.I)
SRCFIRST = re.compile(r"^((?:The|A|An|Its|Their) [^,;.\[\]]{3,90}?|[A-Z][\w&'.-]*(?: [A-Z][\w&'.-]*){0,4}'s [^,;.\[\]]{3,60}?|[A-Z][\w&'.-]*(?: [A-Z][\w&'.-]*){0,3}) (says|states|reports|notes|explains) (?:that )?(.+?)((?:\s*\[\d+\])+)\s*([.!?]?)\s*$", re.S)
SAMEPAGE = re.compile(r'^(?:The same|That|This) (?:page|site|website|source|report|article|listing|profile|record|filing|document|release|study|review|ranking|survey|entry|post|directory)\b')      # 'That page also says ...' (the owner's summary scan, 2026-11-21: 201 employers) leans on the sentence before it just like 'The same page ...': joined to it
PRON_FIRST = re.compile(r'^(It|Its|They|Their)\b')
IDENT = re.compile(r"^[A-Z][^.]{0,140}?\b(?:is|are|was) (?:a|an|the|one of the|an? (?:independent|private|public|nonprofit|non-profit))\b[^.]{0,200}?\b(?:company|organi[sz]ation|nonprofit|non-profit|firm|agency|hospital|university|college|school|district|authority|foundation|charity|system|centre|center|provider|manufacturer|developer|operator|business|group|institute|association|council|clinic|network|service|startup|cooperative|co-operative)\b", re.I)
NEG_OPEN = re.compile(r'\b(lawsuit|sued|settle\w*|fined|penalt\w+|violation\w*|osha|fraud|layoffs?|laid off|breach|class action|subpoena\w*|wrongful|malpractice|indict\w+|convict\w+)\b', re.I)


def _lower_first(s):
    return (s[0].lower() + s[1:]) if s and re.match(r'(?:The|A|An|Its|Their)\b', s) else s


def _upper_first(s):
    return s[0].upper() + s[1:] if s else s


def _named(clause, name):
    """The clause with a leading pronoun replaced by the employer's name (no antecedent at the start of a sentence)."""
    if not name:
        return clause
    m = re.match(r'^(it|its|they|their)\b(.*)$', clause, re.S | re.I)
    if not m:
        return clause
    w = m.group(1).lower()
    if w in ('it', 'they'):
        return f'{name}{m.group(2)}'
    return f"{name}'s{m.group(2)}"


_TAILRX = re.compile(r'^(.*?)((?:\s*\[\d+\])+)\s*([.!?]?)\s*$', re.S)


def fix_midcites(s):
    """The sentence with every citation marker gathered in one run at its end (nothing else changes); None when they already are."""
    import vet as _V
    _ps = _V._strict_split(s.strip()) if s.strip() else []
    if len(_ps) > 1:      # 2026-12-04: '... website [5]. $2.4B ... [54].' is two sentences: gathering the markers moved [5] onto the second claim
        _fx = [fix_midcites(p) for p in _ps]
        return ' '.join(f or p for f, p in zip(_fx, _ps)) if any(_fx) else None
    m = _TAILRX.match(s)
    body, end = (m.group(1), m.group(3)) if m else (s.rstrip('.!?'), (s.strip()[-1] if s.strip()[-1:] in ('.', '!', '?') else '.'))
    if not re.search(r'\[\d+\]', body):
        return None
    nums = list(dict.fromkeys(re.findall(r'\[(\d+)\]', s)))
    clean = re.sub(r'\s*\[\d+\]', '', body).rstrip()
    return f"{clean} {''.join(f'[{x}]' for x in nums)}{end or '.'}"


# A sentence that ends on a joining word before its citation ("..., according to a workforce data site gives 70 employees in 2026 and [5].", 835 sentences in 815 employers, owner's summary scan 2026-11-21): the
# statement-first rewrite of "Y says A and Y says B" kept the second clause's verb and cut its object. The first clause and its source are sound, so everything after the source's name is removed
# ("..., according to a workforce data site [5]."); a dangling sentence with no such source phrase cannot be repaired and is dropped by the pull.
_DANGLE = re.compile(r'\b(?:and|but|or|with|of|the|a|an|while|who|which|including)\s*(?:\[\d+\])+\s*[.!?]?\s*$')
_DANGLE_FIX = re.compile(r"^(.*?, according to (?:an? |the )?[^,.\[;]+?)\s+(?:gives|lists|names|introduces|says|shows|puts|reports|states|describes|offers|notes|adds|carries|carry|has|have|holds|identifies|calls|counts|credits|places|publishes|gave|listed|named|reported|provides|mentions|presents|details|explains|highlights|confirms|reveals)\b[^\[]*?((?:\s*\[\d+\])+)\s*([.!?]?)\s*$", re.S)


def dangling(s):
    """True when the sentence ends on a joining word before its citation."""
    return bool(_DANGLE.search(s))


def dangling_fix(s):
    """The repaired sentence (None when it is not dangling or cannot be repaired)."""
    if not _DANGLE.search(s):
        return None
    m = _DANGLE_FIX.match(s)
    if not m:
        return None
    return f"{m.group(1).rstrip()}{m.group(2)}{m.group(3) or '.'}"


# A sentence that opens on a currency figure and has no verb before its first comma ("$28,427,407 in revenue, as shown in an IRS 990 record, according to ...": 236 sentences in 235 employers, the owner's summary
# scan 2026-11-21; the financial-statement writers dropped the subject). The employer's name and "reported" are put in front, which is the sentence's own meaning.
_FRAG_START = re.compile(r'^[$€£]\s?\d')
_FRAG_VERB = re.compile(r'\b(is|are|was|were|has|have|had|will|would|can|could|may|reported|raised|received|totals?|totalled|generated|employs?|serves?|provides?|offers?|operates?|spent|paid|earned|made|exceeds?|exceeded|represents?|reaches?|reached|grew|rose|fell|increased|decreased|lists?|shows?|states?|says?|ranks?|ranked|holds?|gave|gives|put|puts|cost|costs|funds?|funded|invested|invests?|committed|pledged|awarded|donated|distributed)\b', re.I)


def fragment_fix(s, name):
    """'<Name> reported <the sentence>' for a sentence that opens on a currency figure with no verb in its first clause (None otherwise, or without a name)."""
    if not name or not _FRAG_START.match(s) or _FRAG_VERB.search(s.split(',')[0]):
        return None
    return f'{name} reported {s}'


# "A and that B" with no saying verb before it (the owner, 2026-11-21 summary scan: 2,802 sentences in 2,497 employers; the statement-first rewrite of "Y says that A and that B" left the second "that" behind): the "that" is dropped.
_ANDTHAT = re.compile(r'( and) that (?=\S)')
_SAYING = re.compile(r'\b(says?|said|states?|stated|reports?|reported|notes?|noted|explains?|adds?|added|claims?|alleges?|alleged|found|finds?|shows?|showed|describes?|lists?|indicates?|confirms?|reveals?|argues?|warns?|stresses|emphasi[sz]es|announced?|announces?|highlights?|mentions?|means?|ensures?|ensure|ensured|saying|stating|reporting|according|believes?|noting|adding|stipulates?|requires?|promises?|guarantees?|certif\w+|commit\w*|ensuring|clarif\w+)\b', re.I)


def andthat_fix(s):
    """The sentence with a dangling ' and that ' turned into ' and ' (None when it has none, or a saying verb makes the 'that' legitimate)."""
    m = _ANDTHAT.search(s)
    if not m or _SAYING.search(s[:m.start()]):
        return None
    return _ANDTHAT.sub(r'\1 ', s, count=1)


# The owner, 2026-11-22 (scan classes promotional_tone 1,253 and unsupported_superlative 1,116): marketing adjectives that no source can verify are removed from a sentence (removal only; a / an agreement is repaired).
PUFFERY = re.compile(r'\b(?:([Aa]n?) )?(?:top-tier|world-class|world class|landmark|renowned|premier|cutting-edge|state-of-the-art|best-in-class|industry-leading|unparalleled|unrivaled|unrivalled|groundbreaking|revolutionary|prestigious|highly respected|trusted|passionate|innovative|dynamic|vibrant|award-winning leader) ([a-z][\w-]*)')      # case-sensitive: a capitalised word is part of a name (Innovative Health Systems) and is never touched


def puffery_fix(s):
    p = strip_cites(s)
    if '"' in p or '\u201c' in p or not PUFFERY.search(p):
        return None
    def rep(m):
        art, nxt = m.group(1), m.group(2)
        if art:
            art = ('an' if nxt[0].lower() in 'aeiou' else 'a') if art.islower() else ('An' if nxt[0].lower() in 'aeiou' else 'A')
            return f'{art} {nxt}'
        return nxt
    new = PUFFERY.sub(rep, s)
    return new if new != s and len(strip_cites(new).split()) >= 4 else None


def restyle_sentence(s, name, first=False):
    """[(kind, new_sentence)] for one sentence: 'srcfirst' (Y says X -> X, according to Y), 'pronoun_first' (a field's first sentence starting It/Its/They/Their), 'longsplit' (a sentence over 45 words split at a semicolon). One kind at most."""
    fm = fix_midcites(s)
    if fm and fm != s:
        return [('citefix', fm)]
    # puffery_fix(s) is switched off (the owner, 2026-11-22: promotional tone is fine and can be ignored)
    _fr = fragment_fix(s, name)
    if _fr:
        return [('fragment', _fr)]
    _dg = dangling_fix(s)
    if _dg:
        return [('danglingconj', _dg)]
    _at = andthat_fix(s)
    if _at:
        return [('andthat', _at)]
    p = strip_cites(s)
    m = SRCFIRST.match(s)
    if m and SRC_NOUN.search(m.group(1)) and not re.search(r'\baccording to\b', s, re.I) and len(m.group(3).split()) >= 5 and not re.match(r'^(?:The|A|An) (?:same|following)\b', m.group(1)):
        subj, clause, cites, end = m.group(1), m.group(3), m.group(4), m.group(5) or '.'
        if not re.match(r'^(?:and|but|which|who|whose)\b', clause, re.I):
            new = f"{_upper_first(_named(clause.strip(), name).rstrip('.'))}, according to {_lower_first(subj)}{cites}{end}"
            return [('srcfirst', new)]
    if first and PRON_FIRST.match(s) and name:
        m2 = re.match(r'^(It|They)\b(.*)$', s, re.S)
        m3 = re.match(r'^(Its|Their)\b(.*)$', s, re.S)
        if m2:
            return [('pronoun_first', f'{name}{m2.group(2)}')]
        if m3:
            return [('pronoun_first', f"{name}'s{m3.group(2)}")]
    if len(p.split()) > 45 and '; ' in p:
        m4 = re.match(r'^(.*?)((?:\s*\[\d+\])+)\s*([.!?]?)\s*$', s, re.S)
        if m4:
            core, cites, end = m4.groups()
            parts = [x.strip() for x in core.split('; ') if x.strip()]
            if len(parts) >= 2 and all(len(x.split()) >= 5 for x in parts) and not any(re.match(r'the same\b', x, re.I) for x in parts[1:]):      # splitting before "the same page ..." would recreate the sentence the same-page join just closed (a loop)
                return [('longsplit', ' '.join(f'{_upper_first(x.rstrip("."))}{cites}.' for x in parts))]
    return []


def restyle_text(text, name, field='org'):
    """(new text, [(kind, old sentence, new sentence)]) : the text with every safe rewrite applied: Y-says-X sentences statement first, 'The same page ...' joined to the sentence before it, a first-sentence pronoun
    replaced by the employer's name, a long semicolon sentence split, and (org) an identity sentence moved to the front when the summary opens with something else."""
    sents = L.split_sentences(text or '')
    changes = []
    out = []
    for i, s in enumerate(sents):
        if SAMEPAGE.match(s) and out and L.CITATION.search(out[-1]) and not out[-1].endswith('?'):
            prev = out.pop()
            pm, cm = _TAILRX.match(prev), _TAILRX.match(s)
            if pm and cm:      # one run of citations at the end: the sentences' markers, in order, once each
                nums = list(dict.fromkeys(re.findall(r'\[(\d+)\]', pm.group(2) + cm.group(2))))
                joined = f"{pm.group(1).rstrip()}; {cm.group(1).lstrip()[:1].lower()}{cm.group(1).lstrip()[1:]} {''.join(f'[{x}]' for x in nums)}{cm.group(3) or '.'}"
            else:
                joined = prev.rstrip().rstrip('.') + '; ' + s[0].lower() + s[1:]
            changes.append(('samepage', s, joined))
            out.append(joined)
            continue
        r = restyle_sentence(s, name, first=(not out))
        if r and field == 'impact' and not out and r[0][0] == 'srcfirst':
            r = None      # the impact summary's FIRST sentence keeps its 'Y says X' wording: the what-it-does opening check reads it, and the statement-first form is not recognised there (the owner's step 5 pair of checks, 2026-11-21)
        if r:
            changes.append((r[0][0], s, r[0][1]))
            out.append(r[0][1])
        else:
            out.append(s)
    if field == 'org' and len(out) >= 3:
        head = ' '.join(strip_cites(x) for x in out[:2])
        if not re.search(r'\b(?:is|are|was) (?:a|an|the|one of)\b|headquartered|\bfounded\b|registered|incorporated', head) or NEG_OPEN.search(strip_cites(out[0])[:140]):
            for j in range(2, len(out)):
                if IDENT.match(strip_cites(out[j])) and not NEG_OPEN.search(strip_cites(out[j])[:140]) and L.CITATION.search(out[j]):
                    moved = out.pop(j)
                    out.insert(0, moved)
                    changes.append(('identity_order', moved, moved))
                    break
    joined = ' '.join(out)
    t2, ch2 = repeat_attribution_fix(joined, field)
    if ch2:
        joined = t2
        changes += [('repeatsrc', o, n) for o, n in ch2]
    return joined, changes


_SRC = {}


def sources_of(key):
    """{n: item} of the employer's stored search results (the lean `sources` row)."""
    if 'db' not in _SRC:
        _SRC['db'] = sqlite3.connect(str(L.DB), timeout=120, check_same_thread=False)      # shared by the audit's worker threads and the vet self-test
    r = _SRC['db'].execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
    try:
        return {int(x.get('n') or 0): x for x in json.loads(r[0]) if isinstance(x, dict)} if r else {}
    except ValueError:
        return {}


def _src_text(items):
    return ' '.join(str(x.get(f) or '') for x in items for f in ('title', 'excerpt', 'passage', 'date', 'url'))


# ------------------------------------------------------------------ rating source (the owner, 2026-11-20 popup: "Rewrite to name the cited site"): a review-rating sentence that names one review site but cites a page of a
# DIFFERENT review site (an aggregator that republishes Indeed's figures, such as SimplyHired) must say whose page it cites: ", according to a SimplyHired page" is added before the citation, or "on an undated page" becomes
# "according to an undated SimplyHired page". The figures, the dates and the citation are untouched (tool 'redate').
REVSITE_NAMES = {'indeed': 'Indeed', 'glassdoor': 'Glassdoor', 'trustpilot': 'Trustpilot', 'comparably': 'Comparably', 'kununu': 'Kununu', 'ambitionbox': 'AmbitionBox', 'payscale': 'PayScale',
                 'careerbliss': 'CareerBliss', 'jobstore': 'JobStore', 'simplyhired': 'SimplyHired', 'ziprecruiter': 'ZipRecruiter', 'niche': 'Niche', 'builtin': 'Built In'}
RATINGSRC_WORDS = {'according', 'to', 'a', 'an', 'undated', 'page'} | {w.lower() for n in REVSITE_NAMES.values() for w in n.split()}      # the words a ratingsrc rewrite may add (vet.admit)
_RATING_WORDS = re.compile(r'\b(ratings?|rated|rates?|reviews?|scores?|stars?|recommend\w*)\b', re.I)


def _site_of(item):
    hay = f"{item.get('domain') or ''} {item.get('url') or ''}".lower()
    return {k for k in REVSITE_NAMES if k in hay}


def ratingsrc_findings(sents, sources, add):
    if not sources:
        return
    for f, ss in sents.items():
        for s in ss:
            p = strip_cites(s)
            if not _RATING_WORDS.search(p):
                continue
            nums = {int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)}
            cited = [sources[n] for n in nums if n in sources]
            if not cited:
                continue
            have = set().union(*[_site_of(x) for x in cited])
            named = {k for k, nm in REVSITE_NAMES.items() if re.search(r'\b' + re.escape(nm) + r'\b', p, re.I) or (k == 'simplyhired' and re.search(r'simply hired', p, re.I))}
            if not named or (named & have) or not have:
                continue
            ysite = sorted(have - named)
            if not ysite:
                continue
            add('ratingsrc', (f, s, REVSITE_NAMES[ysite[0]]))


# ------------------------------------------------------------------ "own website" that is someone else's (the hand review of go green step 15, 2026-12-02: Houston ISD's Houston Chronicle and FOX 26 findings read
# "according to the company's own website"): a sentence that attributes itself to the employer's OWN website / page while EVERY source it cites is a third party's (a news outlet, a review or company-data site, an
# encyclopedia or a court library) names the cited site instead (tool 'redate'). The employer's own LinkedIn page, press-wire releases and filings are its own words and are not judged; neither is an employer that IS the site.
_OWNSITE = re.compile(r"according to (?:(?:the )?(?:company|district|organi[sz]ation|hospital|university|firm|agency|school|employer)['’]s|its) own (?:website|site|web ?page|about page|history page|home ?page|page|news page)\b", re.I)
_THIRDPARTY = re.compile(r'(^|\.)(oregonlive|mlive|masslive|pennlive|lehighvalleylive|silive|gulflive|syracuse|newyorkupstate|al|nj|cleveland|psychologytoday|vanderbilthustler|cincinnati|berkeleyside|nmsuroundup|capitolnewsillinois|rockfordnewsfirst|elpasoinc|myedmondsnews|aberdeeninsider|foodsafetynews|tvedestrandsposten|wlwt|wkrc|thedartmouth|thecrimson|dailybruin|theaggie|ninertimes|cleveland|cbs6albany|mississippifreepress|timesunion|columbuscountynews|wect|atlantanewsfirst|bizjournals|educationnewscanada|koco|latimes|newsbreak|heraldnews|westnewsmagazine|cbs2iowa|jewishlink|burlingtoncountytimes|dailylocal|laduenews|ktsm|timeshighereducation|desmoinesregister|kcci|reuters|apnews|bloomberg|bloomberglaw|nytimes|wsj|washingtonpost|theguardian|bbc|cnbc|cnn|forbes|houstonchronicle|seattletimes|boston|bostonglobe|fox\d{1,2}[a-z]*|abc\d{1,2}[a-z]*|nbc(?:boston|newyork|chicago|losangeles|dfw|miami|news|washington|bayarea)|cbsnews|khou|kut|texastribune|houstonpublicmedia|npr|businessinsider|yahoo|'
                         r'law360|justia|courtlistener|findlaw|pacermonitor|unicourt|indeed|glassdoor|wikipedia|comparably|zoominfo|craft|tracxn|crunchbase|propublica)\.(com|org|net|news|co|co\.uk|org\.uk)$', re.I)

# the same claim as the SUBJECT of the sentence ("the company's own website says guards struck the man", Yakima County, 2026-12-02: it was a newspaper's report)
_OWNSAYS = re.compile(r"\b(?:(?:the )?(?:company|district|organi[sz]ation|hospital|university|firm|agency|school|employer|county|city)['’]s|its) own (?:website|site|web ?page|about page|home ?page|news page)(?=,? (?:says|said|reports|reported|states|stated|notes|describes|lists)\b)", re.I)


def _host(item):
    d = str(item.get('domain') or '') or (str(item.get('url') or '').split('/') + ['', '', ''])[2]
    return d.lower().removeprefix('www.')


_NEWSNAMED = re.compile(r'(sun|news|dailynews|gazette|times|herald|tribune|journal|post|chronicle|register|daily|courant|uniontribune|citynews)$')
_OWN_NEWS_SITES = ('swgeneralnews.com', 'neabsconews.org')      # an employer's own news site that is not recognisable from its name (read one by one, 2026-12-02)


def _newspaper(host, compact):
    """A site with a newspaper's kind of name (kitsapsun.com, yakimaherald.com) that is not the employer's own news domain (2026-12-02 hand review: Kitsap Sun reports credited to "the company's own website")."""
    p = host.split('.')
    if len(p) < 2 or host in _OWN_NEWS_SITES:
        return False
    sld = p[-3] if len(p) > 2 and p[-2] in ('co', 'org', 'com') else p[-2]
    sld = re.sub(r'[^a-z0-9]', '', sld)
    if not _NEWSNAMED.search(sld):
        return False
    stem = re.sub(r'news$', '', sld)
    return not (compact.startswith(sld) or sld.startswith(compact or '?') or (len(stem) >= 8 and compact.startswith(stem)))


from listing_pages import listing_page  # noqa: E402


def listingsrc_findings(sents, sources, add):
    """A claim (a lawsuit sentence anywhere; a layoff, breach or death sentence of the org or quality-of-life summary) whose every cited source is a story list."""
    if not sources:
        return
    import lawsuits as W
    for f, ss in sents.items():
        for s in ss:
            if not (W.is_lawsuit(s) or W.is_event(f, s)):
                continue
            nums = [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
            if nums and all(n in sources and listing_page(sources[n].get('url')) for n in nums):
                add('listingsrc', (f, s))


# Step 15 batch 2, 2026-12-02: three summaries stated a criminal investigation that the cited report had only from unnamed sources, without saying so (Contra Costa also left out the county's denial; Applied Materials'
# probe was since closed; Chicanos Por La Causa's came from a rumour page).
PROBE_CLAIM = re.compile(r'\b(criminal (?:investigation|probe|inquiry)|under (?:federal |criminal )?investigation|grand jury)\b', re.I)
UNNAMED_REPORT = re.compile(r'\b(sources (?:say|said|tell|told|close to|familiar with|confirm)|according to (?:multiple |several |two |three )?sources|unnamed (?:sources|officials)|anonymous (?:sources|officials))\b', re.I)
SAYS_UNNAMED = re.compile(r'\b(unnamed|anonymous|sources)\b', re.I)


def unnamedsrc_findings(sents, sources, add):
    """A criminal-investigation claim whose cited report rests on unnamed sources, stated without saying so."""
    if not sources:
        return
    for f, ss in sents.items():
        for s in ss:
            if not PROBE_CLAIM.search(s) or SAYS_UNNAMED.search(s):
                continue
            nums = [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
            if any(n in sources and UNNAMED_REPORT.search(' '.join(str(sources[n].get(k) or '') for k in ('title', 'excerpt', 'passage'))) for n in nums):
                add('unnamedsrc', (f, s))


# Step 15 batch 2, 2026-12-02: Parkland read "a federal court dismissed organ transplant fraud charges" of a civil lawsuit; Helse Bergen read "a breach protocol signed in 2025" for the Norwegian "bruddprotokoll"
# (the minutes of a broken-off negotiation, no breach).
DISMISSED_CHARGES = re.compile(r'\bdismiss\w*\b[^.]{0,60}\bcharges\b|\bcharges\b[^.]{0,40}\bdismissed\b', re.I)
CRIMINAL_SOURCE = re.compile(r'\b(indict\w*|criminal|charged with|prosecutor|police|grand jury)\b', re.I)


def wording_findings(sents, sources, add):
    """A civil lawsuit's claims called "charges", and a foreign labour term mistranslated as a breach."""
    if not sources:
        return
    for f, ss in sents.items():
        for s in ss:
            nums = [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
            xs = [sources[n] for n in nums if n in sources]
            text = ' '.join(str(x.get(k) or '') for x in xs for k in ('title', 'excerpt', 'passage'))
            if DISMISSED_CHARGES.search(s) and any('lawsuit' in str(x.get('title') or '').lower() for x in xs) and not CRIMINAL_SOURCE.search(text):
                add('civil_charges', (f, s))
            if 'breach protocol' in s.lower() and 'bruddprotokoll' in text.lower():
                add('mistranslated', (f, s))


# Step 15 batch 2, 2026-12-02: Missoula County carried a 2014 Justice Department finding with no word of what followed (an agreement that June). Not pulled automatically: dropping it would drop a serious matter.
GOV_FINDINGS = re.compile(r'\b(Justice Department|Department of Justice|DOJ)\b[^.]{0,80}\bfindings?\b|\bfindings letter\b', re.I)
OLD_YEAR = re.compile(r'\b(19\d\d|20[01]\d|202[0-3])\b')
SAYS_FOLLOWED = re.compile(r'\b(agreement|agreed|settle\w*|resolv\w*|consent|closed|to date|compliance|decree|lawsuit|sued)\b', re.I)


def findings_outcome_findings(sents, add):
    """An old government finding with no word of what followed, here or in another sentence of the same summary."""
    for f, ss in sents.items():
        for s in ss:
            if not (GOV_FINDINGS.search(s) and OLD_YEAR.search(s)) or SAYS_FOLLOWED.search(s):
                continue
            if not any(re.search(r'\b(Justice|federal|DOJ)\b', o) and SAYS_FOLLOWED.search(o) for o in ss if o != s):
                add('findings_outcome', (f, s))


# Step 15 batch 2, 2026-12-02: Louisville Water's "fatal crash" was in neither cited source; Dexcom's FDA adverse-event reports "record a death" with no word that a report shows no cause; a state audit table
# came through as "and it points to a numbered finding".
FATAL_EVENT = re.compile(r'\bfatal (crash|collision|fall|accident|incident|shooting|fire|explosion)\b', re.I)
SAYS_DEATH = re.compile(r'fatal|death|die[ds]?\b|dying|kill|deceas|passed away|homicid|murder|slain|drown|electrocut|mort|död|døde|dood|muert|fallec|décès|死|사망', re.I)


def unsupported_findings(sents, sources, add):
    for f, ss in sents.items():
        for s in ss:
            if re.search(r'\bnumbered finding\b', s, re.I):
                add('audit_garble', (f, s))
            if re.search(r'\badverse[- ]event report', s, re.I) and re.search(r'\b(deaths?|died)\b', s, re.I) and not re.search(r'\bcaus', s, re.I):
                add('adverse_cause', (f, s))
            if sources and FATAL_EVENT.search(s):
                xs = [sources[n] for g in L.CITATION.findall(s) for n in map(int, re.findall(r'\d+', g)) if n in sources]
                if xs and not any(SAYS_DEATH.search(' '.join(str(x.get(k) or '') for k in ('title', 'excerpt', 'passage', 'url'))) for x in xs):
                    add('fatal_unsupported', (f, s))


# Step 15 batch 2, 2026-12-02: the same settlement told twice (Washington $80M, Lucia Mar $10M, Alcon four times); "a 2019 suit ... claims the person died"; a civil Violation Tracker record read "a False Claims Act offense".
def repeat_findings(sents, add):
    for f, ss in sents.items():
        seen = set()
        for s in ss:
            if re.search(r'\bFalse Claims Act offen[cs]e\b', s, re.I):
                add('fca_offense', (f, s))
            if re.search(r'\bsuit\b[^.]{0,60}\bclaims the (person|patient) died\b|^A lawsuit [^,]{0,80} concerns a (child|person|student|minor|patient|former employee),|\bnames [^.]{2,80} among its [\w ]{0,30}(items|entries|stories|listings)\b', s, re.I):
                add('empty_claim', (f, s))
            m = re.search(r'\$[\d.,]+ (million|billion)', s, re.I)
            if not m or not re.search(r'\b(settle[ds]?|settlement|agreed to pay|will pay)\b', s, re.I):
                continue
            key = (m.group(0).lower(), frozenset(x for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)))
            if key[1] and key in seen:
                add('dupsettle', (f, s))
            seen.add(key)


# Step 15 batch 2, 2026-12-02: Mendocino County kept a 2023 felony charge a judge dismissed in 2025; five other old charges stood with no outcome and no word that they were unproven. Not pulled automatically.
OLD_CHARGE = re.compile(r'\b(district attorney|prosecutors?|grand jury)\b[^.]{0,60}\b(charged|indicted)\b|\b(was|were) (charged|indicted)\b[^.]{0,60}\bfelony\b', re.I)
CHARGE_OUTCOME = re.compile(r'\b(plead\w*|pled|convict\w*|sentenc\w*|dismiss\w*|acquit\w*|pending|not guilty|dropped|unproven|trial|outcome|settle\w*|claim\w*|returned to|penalty|fined)\b', re.I)


def charge_outcome_findings(sents, add):
    for f, ss in sents.items():
        for s in ss:
            if f == 'impact' or not OLD_CHARGE.search(s) or re.search(r'\b202[5-9]\b', s) or not re.search(r'\b(19\d\d|20[01]\d|202[0-4])\b', s):
                continue
            if not any(CHARGE_OUTCOME.search(o) for o in ss):
                add('charge_outcome', (f, s))


# Step 15 batch 2, 2026-12-02: Home Depot read "a settlement found ... harassed" (a settlement finds nothing); EvergreenHealth read "in 2024 a nurse was charged" for a 2026 charge (2024 was the first incident); NSW RFS
# still described a test case as pending after it settled. Not pulled automatically.
def timing_findings(sents, sources, add):
    for f, ss in sents.items():
        for s in ss:
            if re.search(r'\bsettlement (found|determined)\b', s, re.I):
                add('settlement_found', (f, s))
            if re.search(r'\bif (its|a|the) [\w ]{0,30}(case|claim|suit) (succeeds|succeeded|is successful)\b|\blooming\b[^.]{0,40}\bcase\b|\b(is|are) scheduled (to|for) (appear|be heard|go to trial|trial|a hearing)', s, re.I):
                add('stale_pending', (f, s))
            m = re.match(r'In (?:\w+ )?(20\d\d),? [^.]{0,140}\bwas charged\b', s)
            if m and sources:
                xs = [sources[n] for g in L.CITATION.findall(s) for n in map(int, re.findall(r'\d+', g)) if n in sources]
                years = [int(str(x.get('date'))[:4]) for x in xs if str(x.get('date') or '')[:2] == '20']
                if years and len(years) == len(xs) and min(years) >= int(m.group(1)) + 2 and any('charge' in str(x.get('title') or '').lower() for x in xs):
                    add('charge_year', (f, s))


# 2026-12-03 (the owner: "any submitted sentence that would fail any check in 4 is rejected"): the sentence-level step 4 checks that lived only in green.check.ts, ported so a submission is refused and the pull drops them.
HAND_RULES = {
    'hand_recall': re.compile(r'\brecall\w*\b[^.]{0,90}\bfor\b[^.]{0,90}\b(lymphoma|leuka?emia|carcinoma|indications?)\b', re.I),
    'hand_anotherlisting': re.compile(r'^(Another|A second|A separate|A different) (listing|source|page|site|account|report|record|tracker)\b[^\[]*\b(gives|puts|states|lists|reports|says)\b[^\[]*\bsettlement\b[^\[]*\$[\d.,]+', re.I),
    'hand_stitched': re.compile(r',? and (press|media|news) coverage includes\b', re.I),
    'hand_ago': re.compile(r'(?=.*\b(died|fell|killed|sued|suit|claim|accident|breach|attack|lawsuit)\b)(?=.*\b(a|one) (year|month|week) ago\b)', re.I),
    'hand_departure_paid': re.compile(r'\b(resign\w*|stepp?ed down)\b[^.]{0,60}\bagreed to an? \$[\d.,]+( million|,\d{3})?[^.]{0,20}\bsettlement\b', re.I),
    'hand_doubled': re.compile(r'\bclaimed (?:[a-z-]+ ){0,2}(?:breach|misconduct|discrimination|violations?|harassment|negligence|fraud|abuse) claims?\b|\bclaim that is claimed\b', re.I),
}
class _NeedsAgo:
    """Speed only (optimize go green, 2026-12-03): 'hand_ago' is two lookaheads that each scan to the end of the line from every start position (4 s of a 26 s profile of 987 rows); its second lookahead needs the literal letters 'ago' (a / g / o have no other case-folding match under re.I), so a text whose lowercase form lacks 'ago' cannot match and the pattern is not run on it. A text that has them is searched by the unchanged pattern."""
    __slots__ = ('rx',)

    def __init__(self, rx):
        self.rx = rx

    def search(self, s):
        return self.rx.search(s) if 'ago' in s.lower() else None

    def __getattr__(self, n):
        return getattr(self.rx, n)


HAND_RULES['hand_ago'] = _NeedsAgo(HAND_RULES['hand_ago'])
HAND_DEMAND = re.compile(r'\bnegotiat(e|ing)\b[^.]{0,40}\bto (prevent|avoid|stop) the (release|leak|publication)\b', re.I)
HAND_ACTOR = re.compile(r'\b(hacker\w*|attacker\w*|group|ransom\w*|extort\w*|criminal\w*|ShinyHunters|intruder\w*|threat actor\w*)\b', re.I)


HAND_VERBLESS = re.compile(r'^An? (?:\d{4} )?[^,]*?\b(?:decision|ruling|opinion|record|filing|order|docket) in an? (?:suit|case|lawsuit|appeal)\b[^,]*, (?:claiming|alleging|asserting) [^\[]*?, according to [^\[]*\[', re.I)
HAND_VERB1 = re.compile(r'\b(is|was|were|has|had|concerns?|says?|lists?|shows?|records|names|reports|describes|reviews|addresses|ruled|held|found|upheld|dismissed|granted|denied|involves?|involved|filed|decided|brought|claims|claimed|came|resolved|ended|issued)\b', re.I)
HAND_TWO_ITEMS = re.compile(r'^(A|An) [^.;]{0,90} in (19|20)\d\d, and (a|an) (second|third|another|further) [^.;]{0,90} in (19|20)\d\d, according to ')
HAND_VERB2 = re.compile(r'\b(was|were|is|are|had|has|have|closed|filed|ended|settled|followed|occurred|affected|exposed|came|led|drew|hit)\b', re.I)
HAND_DATED_SHAPE = re.compile(r'^An? (19|20)\d\d [^.;]{0,140}, and an? (19|20)\d\d [^.;]{0,140}\[')
HAND_VERB3 = re.compile(r'\b(\b(was|were|is|are|had|has|have|followed|ended|led|came|drew|names?|named|concerns?|concerned|claim(s|ed)|record(s|ed)?|show(s|ed)?|said|says|report(s|ed)|filed|closed|settled|resolved|brought|cost|found|exposed|affected|involved|reached|describes?|described|puts?|gives?|gave|presents?|calls?|called|lists?|listed|examined|reviewed|compromised|states?|stated|notes?|noted|marks?|marked|announced?|adds?|added|ranks?|ranked|awarded|opened|began|sets?|received|won|earned|includes?|included|covers?|covered|counts?|counted|offers?|offered|recognises?|recognizes?|features?|profiles?)\b)\b', re.I)
HAND_VERDICT = re.compile(r'^((physical |workplace |job )?safety|pay|culture|management|morale|turnover|job security|work-life balance)\b[^,:.]{0,20}\bis a (serious |real |major |clear )?(concern|problem|worry|red flag)\b', re.I)


def hand_findings2(sents, add):
    for f, ss in sents.items():
        for s in ss:
            head = s.split(', according to ')[0]
            if HAND_VERBLESS.search(s) and not HAND_VERB1.search(re.split(r', (?:claiming|alleging|asserting) ', s)[0]) and not re.search(r', (was|is|were|has) ', s):
                add('hand_verbless', (f, s))
            if HAND_TWO_ITEMS.search(s) and not HAND_VERB2.search(head):
                add('hand_twoitems', (f, s))
            if HAND_DATED_SHAPE.search(s) and not HAND_VERB3.search(s.split(', according to')[0]):
                add('hand_datedshape', (f, s))
            if HAND_VERDICT.search(s):
                add('hand_verdict', (f, s))


def hand_findings(sents, add):
    hand_findings2(sents, add)
    for f, ss in sents.items():
        for s in ss:
            for rule, rx in HAND_RULES.items():
                if rx.search(s):
                    add(rule, (f, s))
            if HAND_DEMAND.search(s) and not HAND_ACTOR.search(s):
                add('hand_demand', (f, s))


_DIRHOST = re.compile(r'(^|\.)(findglocal|himalayas|cbinsights|causeiq|mapquest|yelp|simplyhired|ziprecruiter|jooble|talent|careerbuilder|monster|adzuna|learn4good|idealist|charitynavigator|guidestar|candid|opencorporates|dnb|manta|bbb|yellowpages|zoominfo|rocketreach|apollo|owler|tofler|kununu|ambitionbox|comparably|indeed|glassdoor)\.(com|org|net|app|io|co|de|in)$', re.I)


_PRESS_OK = ('linkedin.com', 'facebook.com', 'instagram.com', 'youtube.com', 'x.com', 'twitter.com', 'tiktok.com')


def _unrelated_host(h, name):
    """2026-12-04 CANDIDATE helper: the host has no word of the employer's name (4+ letters) and is not one of its social profiles."""
    if not h or any(h == d or h.endswith('.' + d) for d in _PRESS_OK):
        return False
    sld = re.sub(r'[^a-z0-9]', '', h.split('.')[-2] if h.count('.') >= 1 else h)
    if len(h.split('.')) > 2 and h.split('.')[-2] in ('co', 'org', 'com', 'gov', 'ac', 'edu'):
        sld = re.sub(r'[^a-z0-9]', '', h.split('.')[-3])
    compact = re.sub(r'[^a-z0-9]', '', (name or '').lower())
    toks = [w for w in re.findall(r'[a-z0-9]+', (name or '').lower()) if len(w) >= 4]
    hl = re.sub(r'[^a-z0-9]', '', h)
    if not sld or (compact and (compact in hl or (len(sld) >= 4 and sld in compact))):
        return False
    if any(w in hl for w in toks):
        return False
    initials = ''.join(w[0] for w in re.findall(r'[a-z0-9]+', (name or '').lower()))
    if len(initials) >= 3 and (initials in sld or sld in initials):
        return False
    return True


_OWNPAGE = re.compile(r"according to (?:(?:the )?(?:company|employer|organi[sz]ation|firm|agency|school|district|hospital|university|practice|clinic)['\u2019]s|its) (?:own )?(?:careers?|jobs?|job listings?|job postings?|vacanc(?:y|ies)|recruitment|hiring|employment|benefits|faq|services|programs?|team|staff|contact|about) (?:page|site|listing|posting|portal)\b", re.I)      # 2026-12-04 CANDIDATE ownpage_dir: 'its careers/jobs/faq page' where every cited host is a job aggregator or directory
_JOBAGG = re.compile(r'(^|\.)(builtin|himalayas|ziprecruiter|simplyhired|indeed|glassdoor|simplify|trueup|tracxn|pitchbook|crunchbase|signalhire|wellfound|jooble|adzuna|careerbuilder|monster|zoominfo|learn4good|idealist|talent|goldenvolunteer|vaia|prospeo)\.(com|org|net|app|io|co|de|in|jobs)$', re.I)


def ownsite_findings(sents, sources, name, add):
    if not sources:
        return
    compact = re.sub(r'[^a-z0-9]', '', (name or '').lower())
    for f, ss in sents.items():
        for s in ss:
            if _OWNPAGE.search(s) and not (_OWNSITE.search(s) or _OWNSAYS.search(s)) and not re.search(r'\bon an? (?:jobs?|careers?|benefits?)(?:[- ]\w+)? (?:site|board|portal)\b', s, re.I):
                _n = [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
                _h = [_host(sources[n]) for n in _n if n in sources]
                if _n and len(_h) == len(_n) and all(_JOBAGG.search(h) and re.sub(r'[^a-z0-9]', '', h.split('.')[-2]) != compact and not re.search(re.escape(h.split('.')[-2]), re.sub(r'[^a-z0-9 ]', '', s.lower()).replace('built in', 'builtin'), re.I) for h in _h):
                    add('ownpage_dir', (f, s, _h[0]))
                continue
            if not (_OWNSITE.search(s) or _OWNSAYS.search(s)):
                continue
            nums =[int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
            hosts = [_host(sources[n]) for n in nums if n in sources]
            if not nums or len(hosts) != len(nums):
                continue
            if all((_THIRDPARTY.search(h) and re.sub(r'[^a-z0-9]', '', h.split('.')[-2]) != compact) or _newspaper(h, compact) for h in hosts):
                add('ownsite', (f, s, hosts[0]))
            elif all(_DIRHOST.search(h) and re.sub(r'[^a-z0-9]', '', h.split('.')[-2]) != compact for h in hosts):
                add('ownsite_dir', (f, s, hosts[0]))      # 2026-12-04 CANDIDATE (golden batches 10-12: findglocal, himalayas, cbinsights, causeiq, x.com, facebook, linkedin called "its own page")
            elif False and all(_unrelated_host(h, name) for h in hosts):      # REJECTED 2026-12-04 (9.8% broad, golden hits): kept for the record
                add('ownsite_host', (f, s, hosts[0]))      # 2026-12-04 CANDIDATE: the cited host shares no word with the employer's name (press-wire, vendor, parent, mirror, funder hosts called its own)


def fix_ownsite(s, host):
    """The sentence with the cited third-party site named where it said "own website"."""
    article = 'an' if host[:1] in 'aeio' else 'a'
    if _OWNSITE.search(s):
        return _OWNSITE.sub(f'according to {article} {host} page', s, count=1)
    return _OWNSAYS.sub(lambda m: (article.capitalize() if m.start() == 0 else article) + f' {host} page', s, count=1)


def fix_ratingsrc(s, ysite):
    """The sentence with the cited review site named, or None when it already names it / ends with no citation."""
    if re.search(r'\b' + re.escape(ysite) + r'\b', s, re.I):
        return None
    m = re.match(r'^(.*?)((?:\s*\[\d+(?:,\s*\d+)*\])+)\s*([.!?]?)\s*$', s, re.S)
    if not m:
        return None
    core, cites, end = m.groups()
    core = core.rstrip().rstrip(',')
    if core.endswith(', on an undated page'):
        core = core[:-len(', on an undated page')] + f', according to an undated {ysite} page'
    else:
        core = f'{core}, according to a {ysite} page'
    return f'{core}{cites}{end or "."}'


# ------------------------------------------------------------------ serious matters name their source (the owner, 2026-11-23: "In 2017 it admitted that customer email addresses were accessed in a breach and then targeted by phishing emails"
# should have an 'according to X'. Any admission of wrongdoing, allegation of wrongdoing, or safety or security breach should have a cited source in the summary"). A sentence that states one (admitted, alleged, accused, breach, hack, ransomware,
# cyberattack, data leak, security incident, safety violation, fraud, misconduct, wrongdoing, violation) and names no source gets ", according to <the cited site> page" before its citation (tool 'redate', no agent).
SERIOUS_TRIGGER = re.compile(r"\b(admit(?:s|ted)?|admission|acknowledg(?:ed|es)|confess(?:ed|es)|alleg(?:es|ed|ation|ations|edly)|accus(?:es|ed|ation|ations)|breach(?:es|ed)?|hack(?:ed|ers?)|ransomware|cyber-?attack|data leak|leaked|security incident|safety (?:violation|incident|breach)|wrongdoing|misconduct|fraud(?:ulent)?|violat(?:ed|ion|ions|es)|sued|lawsuits?|settle(?:d|ment|ments)|fined|penalt(?:y|ies)|penali[sz]ed|recall(?:ed|s)?|injur(?:y|ies|ed)|fatal(?:ity|ities)?|discriminat(?:ion|ory|ed)|harass(?:ed|ment)|unsafe|investigat(?:ion|ions|ed|ing)|convict(?:ed|ion)|indicted|arrest(?:ed)?|bankruptcy|scandal|embezzl\w*|brib(?:e|ery)|phishing|malware|vulnerabilit(?:y|ies)|suits?|sue|laid off|lays? off|layoffs?|job cuts?|redundanc(?:y|ies)|furlough\w*|strikes?|struck|walkout|lockout|suspend(?:ed|s)?|complaints?|motions? to dismiss|whistleblow\w*|retaliat\w*|sanction(?:s|ed)?|evict(?:ed|ion|ions)|abuse[sd]?|neglect(?:ed)?|assault(?:ed)?|explosion|spill(?:ed)?|contaminat\w*|negligen\w*|malpractice|misleading|deceptive|antitrust|kickback|corrupt\w*|money laundering|insider trading|restat(?:ed|ement)|material weakness|going concern|died|killed|deaths?|cut (?:\d[\d,]* |hundreds of |dozens of |thousands of )?(?:jobs|staff|employees|workers|positions)|warning letters?|charged with|felony|criminal charges?|police (?:operation|raid)|raid(?:ed)?|attacks?|attacked|compromised|stolen|theft|thieves|stole|data incident|privacy incident|exposed|did not (?:comply|properly|meet|fully|disclose|follow)|failed to|non-?complian\w*|deficien\w*|injunctions?|restraining order|halt(?:ed)?|refused|fines?|broke|broken|ruled against|departures? from (?:the )?law|chapter 11|insolven\w*|class action|liable|liability|clos(?:e|es|ed|ing|ure|ures) (?:its|the|a|an|down)|shut(?:s|ting)? down|shutter\w*|discontinu\w*|operating loss(?:es)?|net loss(?:es)?|financially struggl\w*|records affected|individuals affected|people affected|cuts? to|cease and desist|lose (?:their |its )?jobs|job losses|dismissed|resign(?:s|ed|ing|ation|ations)|step(?:s|ped|ping)? down|paused|halted|loss(?:es)?|deficit|unpaid|downgrad\w+|criticis\w+|criticiz\w+|protest(?:s|ed|ing|ers)?|boycott\w*|scandal|controvers\w+|probe|inquiry|disputes?|backlash|case (?:brought|filed) (?:by|against)|concerns? an? (?:case|suit|claim|dispute|appeal)|(?:job|staff|budget|funding|workforce|headcount|pay|salary|benefits?|services?) cuts?|the (?:planned |proposed )?cuts|errors?|irregularit(?:y|ies)|misstat\w+|shortcomings?|failings?|lapses?|flaws?|inaccura\w+|mismanag\w+|accidents?|warning notices?|improvement notices?|special measures|(?:serious |willful |repeat )?citations?|closures?|clos(?:e|es|ed|ing)\b[^.]{0,30}\b(?:plant|facility|facilities|site|store|stores|location|locations|hospital|campus|school|unit|branch|office)|agreed to pay|fell short|eliminat(?:es|ed|ing)\b[^.]{0,20}\bpositions?|fired|firing|voted to fire|ousted)\b", re.I)      # tiers 4-6 after sweeps 7-16 of 2026-11-23      # tier 2 + 3, after the six manual sweeps of 2026-11-23, after the manual sweeps of 2026-11-23      # the wider net of 2026-11-23 (owner: "do a sweep, find more negative sentences like this")
SERIOUS_ATTR = re.compile(r"(^\W*(?:(?:an?|the|its|their|his|her|\d{4}|[A-Z][\w.&-]*)\s+){0,6}[\w\s,'-]{0,60}?\b(?:record|records|report|reports|filing|filings|notice|database|register|inspection|packet|listing|page|docket|statement|release|article|summary|disclosure|letter|alert|log)\b|according to|reported by|as reported|reports? (?:that|from)|\bper\b|said in|stated in|\bin (?:an?|its|the|their) [\w\s'-]{0,40}?(?:report|filing|article|press release|record|complaint|lawsuit|statement|notice|page|post|database|register|listing)\b|\b(?:court|docket|regulator|agency|commission|department|bureau|OSHA|SEC|FTC|EEOC|attorney general)\b[\w\s,'-]{0,30}\b(?:record|filing|order|notice|database|website|site|report)\b)|\b(?:site|website|outlet|newspaper|portal|magazine|journal|network|broadcaster|agency)\b.{0,60}?\b(?:reports?|reported|says?|said|states?|stated|describes?|notes?|noted|writes|wrote)\b", re.I)
NAMED_SAYS = re.compile(r"(?:\b[A-Z][\w.&'-]*(?: [A-Z][\w.&'-]*){0,4}|\b(?:union|council|regulator|ministry|agency|court|board|officials?|police|authority|press release|statement|spokesperson|spokeswoman|spokesman|the (?:company|employer|university|hospital|school|district|city|state|county))) (?:reports?|reported|says?|said|states?|stated|notes?|noted|writes|wrote|claims?|claimed|alleges?|alleged|announced|confirmed|told|found|ruled)\b|\b(?:reports?|reported|says?|said|states?|stated|noted|wrote|claims?|claimed) (?:by|in|that)\b|, according\b|\b(?:statement|report|filing|notice|order|ruling|release|article|post|memo|letter) (?:from|by|dated|of)\b", re.I)
REVIEWISH = re.compile(r"\b(?:reviews?|reviewers?|reviewed|glassdoor|indeed|comparably|kununu|ambitionbox|employees (?:say|describe|report|mention)|staff (?:say|describe|report)|ratings?|rated)\b", re.I)
NEGSENT = re.compile(r"\b(cut (?:its |their |the )?(?:pay|wages|salaries|hours|benefits|funding|services|programs?|programmes?|budgets?|prices?)|(?:jobs|positions|posts|roles|staff|management|managers|employees|workers) (?:were|are|was|is|had|have)(?: set to be| to be| being)? (?:cut|laid off|let go|reduced|eliminated)|(?:were|are) cut\b|reduc\w+ (?:its |their |the )?(?:staff|workforce|headcount|hours|pay|services|staffing|budget)|(?:slight|small|large|further|major) reduction in (?:staff|staffing|hours|services)|letting go of|let go of|denied (?:an |the |its )?(?:application|request|appeal|claim|bid|petition|license|licence|permit)|lost (?:one of )?(?:its |the |a )?(?:largest |biggest |major |key )?(?:contracts?|clients?|accreditation|licen[sc]e|funding|customers?|tender)|(?:workforce|staff|headcount|enrol\w+|membership|revenue|sales) (?:fell|dropped|declined|shrank|decreased)|headcount change of minus|declined (?:voluntary )?recognition|union (?:election|drive|vote|campaign|petition|busting)|unioni[sz]\w+|condemn\w*|demot\w+|disabl\w+ (?:its |the |a )?(?:feature|service|tool)|ripping off|racial slurs?|segregat\w+|recurring audit|audit findings?|(?:highest|top|lowest) tier of|fiscal concerns?|(?:planned|plans|considering|proposed|proposal|set) (?:to )?(?:cuts?|close|closing|closure|layoffs?|reduce|shut)|considering cuts|staffing gaps?|time pressure|(?:uneven|heavy|long|extra|unpaid|mandatory|required|expected) overtime|overtime expectations|challenges from|project-driven intensity|work intensity|high intensity|negative (?:review|feedback|press|coverage)|bad press|(?:public|media) criticism|resolution agreement|defendants?|named party|plaintiffs?|vacated|remand(?:ed|ing)?|(?:court|chancery) of appeals?|appeals? court|(?:legal|court|civil|criminal) (?:case|action|proceedings?)|proceedings? (?:against|naming)|the action seeks|pending (?:case|appeal|suit)|interim supervision|non-?renewal|(?:agreed |is |are |will have )?to pay (?:the )?(?:state|government|federal|us|\$)[\w\s$.,]{0,25}(?:million|billion|thousand)|eliminated \d+|expected to shrink|(?:vice )?(?:president|director|executive|officer|manager|chair)[^.]{0,40}(?:has |have )?(?:also )?(?:left|resigned|stepped down|departed|was removed|were removed|is leaving)|(?:fear|fears|feared) (?:that|the|of)|insolvenc(?:y|ies)|privati[sz]\w+|not (?:BBB )?accredited|requires? improvement|improvement plan|high[- ]risk rating|(?:quality|safety|inspection|staffing|star|health inspection) (?:rating|score|ranking)s? (?:is|of|at|was)? ?(?:\d|one|two|three)|(?:rating|score|ranking)s?[^.]{0,60}(?:against a national average|below the (?:sector|national|state|industry)|lowest of|is the lowest)|rates? (?:the )?(?:hospital|school|home|agency|provider|centre|center|employer|company) (?:an average of|as|at)|left without supervision|without authori[sz]ation|(?:accessed|exposed|disclosed) without|unregistered|escape[sd]? from|culture of fear|strained relationship|run-down|hard to find|variable hours|less than average|paid less than|cut\w* (?:[\w%.,$-]+ ){0,5}?(?:jobs|posts|roles|positions|staff|workers|employees|workforce)|lacks?|lacking|incidents?(?! (?:reporting|response|responder|management|command|commander|report))|credit rating|negative outlook|downgrad\w*|(?:declin\w+|shrink\w*|falling|fell|drop(?:ped)?) (?:in )?(?:enrol\w+|assets|funding|revenue|ridership|membership|donations)|enrol\w+ decline|plan of correction|did not (?:complete|meet|comply|follow|provide|maintain|renew)|systemic issues?|deficienc\w+|non-?complian\w+|weakest|below[- ]average|(?:mixed|poor|low) (?:ratings?|sentiment|scores?)|buyouts?|short seller|facilities issue|shuttered|ceased|(?:continuing|ongoing|major|significant|key) challenges|challenges (?:include|are|remain)|required to work overtime|dismissals?|dismissed|unprofessional\w*|shortages?|deficits?|dismissals? of|dismissed (?:\d+|dozens|hundreds|staff|workers|employees)|cancel(?:l)?ed (?:the rest of|its|a|the|\d+) [\w\s-]{0,30}?(?:season|contract|program(?:me)?s?|services?|accounts?|classes|flights?)|stopped (?:paying|pay)|stopped pay|denied (?:\w+ )?(?:union|rights|access|benefits|pay|entry|requests?)|apologi[sz]ed for|(?:drastic |deep |severe )?(?:spending|budget|funding|programme|program|service) cuts?|(?:budget|funding|revenue|projected|operating) (?:shortfall|deficit|gap|strain)|(?:is|are|was|were) under (?:budget )?strain|delayed (?:telling|notifying|paying|informing)|(?:has|have|had) closed|(?:was|were|been) closed|closed (?:its|the|at|\d+|more than \d+) [\w\s-]{0,20}?(?:beds|stores|branches|centers|centres|sites|clinics|plants|offices|units|locations|schools)|beds closed|reduce hours|reduced hours|reassign(?:ed)?|reduction (?:in|of) (?:hours|staff|force|services|workforce|beds)|warned (?:of|that|about)|declined to comment|(?:terminated|suspended|revoked|withdrawn) (?:program|status|license|licence|contract|accreditation)|defunded|(?:below[- ]market|thin|limited|stagnant|slow) (?:pay|incentives|growth|raises|promotions|advancement)|concerns? about|worr(?:y|ies|ied) about|workers? (?:warn|worry|fear)|instabilit(?:y|ies)|unstable|change fatigue|burn(?:ed|t)? out|burnout|stressful|high[- ]stress|stress(?:ed)? out|overwork(?:ed|ing)?|overloaded|heav(?:y|ier) (?:workloads?|work ?loads?|pressure|hours)|workload pressure|understaffed|under-staffed|staffing (?:shortages?|crisis|problems?|issues?)|short-staffed|low morale|poor morale|toxic|micromanag\w*|favou?ritism|nepotism|high turnover|turnover (?:is|was|has been) high|disorgani[sz]ed|chaotic|poor (?:communication|management|leadership|work-life balance|culture|pay|benefits)|lack of (?:communication|support|transparency|direction|growth|advancement|training|recognition|work-life balance)|long hours|unpaid overtime|mandatory overtime|underpaid|low (?:pay|salar(?:y|ies)|wages?)|pay cuts?|hiring freeze|cutbacks?|downsiz\w*|(?:high|great|growing) uncertaint(?:y|ies)|criticis\w+|criticiz\w+|dissatisf\w+|unhappy|frustrat\w+|disengag\w+|demorali[sz]\w*|unrealistic (?:expectations|deadlines|targets)|bullying|hostile|treated unfairly|shifting priorities|declin(?:e|ed|ing) (?:in )?(?:morale|revenue|sales|enrollment|profit\w*)|financial (?:strain|difficult\w+|trouble|losses?)|operating losses?|net loss(?:es)?|debt (?:burden|load|problems?))\b", re.I)      # the owner, 2026-11-26: "any negative sentence should have a source and a date or undated": workplace-sentiment and business-trouble negatives ("the instability after a merger fuels change fatigue, shifting priorities and heavier workloads") count like the legal and incident terms of SERIOUS_TRIGGER
class _MemoSearch:
    """Speed only (optimize go green, 2026-12-03): SERIOUS_TRIGGER and NEGSENT are searched 3 to 5 times on the same sentence text by different rule families (about 9 s of a 26 s profile of 987 rows); the match (or None) of a pure compiled pattern is remembered per text. Every other attribute (pattern, flags, finditer, sub ...) is the pattern's own."""
    __slots__ = ('rx', 'c')

    def __init__(self, rx):
        self.rx, self.c = rx, {}

    def search(self, s):
        try:
            return self.c[s]
        except KeyError:
            if len(self.c) > 60000:
                self.c.clear()
            r = self.c[s] = self.rx.search(s)
            return r

    def __getattr__(self, n):
        return getattr(self.rx, n)


SERIOUS_TRIGGER = _MemoSearch(SERIOUS_TRIGGER)
NEGSENT = _MemoSearch(NEGSENT)


SERIOUSATTR_WORDS = {'according', 'to', 'a', 'an', 'page', 'the', 'companys', 'own', 'website', 'on'}      # the words a serious-attribution rewrite may add besides the cited site's own host words (vet.admit)


def _host_label(item, name='', own_ok=True):
    host = re.sub(r'^www\.', '', re.sub(r'^https?://', '', str(item.get('url') or '')).split('/')[0].lower()) or str(item.get('domain') or '').lower()
    if not host:
        return None
    stem = re.sub(r'[^a-z0-9]', '', (name or '').lower())[:6]
    if own_ok and len(stem) >= 4 and stem in re.sub(r'[^a-z0-9]', '', host):
        return "the company's own website"
    return ('an' if host[:1] in 'aeiou' else 'a') + f' {host} page'


_OWN = "the company's own website"


def _own_used(sents):
    return sum(s.count(_OWN) for ss in sents.values() for s in ss)


def _pick_label(sources, nums, name, own):
    """The label for a sentence's source. The employer's own website reads best, but the same phrase on a third sentence is itself a finding (repeatsrc): from the third on, the host is named instead."""
    lab = next((_host_label(sources[n], name) for n in nums if n in sources and _host_label(sources[n], name)), None)
    if lab == _OWN:
        if own['n'] >= 2:
            lab = next((_host_label(sources[n], name, False) for n in nums if n in sources and _host_label(sources[n], name, False)), None)
        else:
            own['n'] += 1
    return lab


_SWEEP = {}


def _sweep_rows(key):
    """The Haiku sweep's verdicts for one employer (negsweep_found: the sentences the readers judged NEGATIVE that name no source or give no date)."""
    if not _SWEEP:
        try:
            db = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
            for k, f, snt, hs, ds in db.execute("SELECT key, field, sentence, has_source, date_state FROM negsweep_found WHERE negative = 1 AND (has_source = 0 OR date_state = 'missing')"):
                _SWEEP.setdefault(k[3:] if k.startswith('p2|') else k, []).append((f, snt, hs, ds))
            db.close()
        except Exception:
            pass
        _SWEEP['\x00'] = []
    return _SWEEP.get(key, [])


UNPULLED = ('negative_unswept', 'opening_unswept', 'opening_not_doing', 'fix_unjudged')      # findings for a Haiku pool or a writer to clear, never for the pull
_DONE = {}
_ANS = {}


def _sweep_answered(key):
    """The sentences of one employer the sweep has already judged (negsweep_found, both passes)."""
    if not _ANS:
        try:
            db = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
            for k, sn in db.execute('SELECT key, sentence FROM negsweep_found'):
                _ANS.setdefault(k[3:] if k.startswith('p2|') else k, set()).add(sn)
            db.close()
        except Exception:
            pass
        _ANS['\x00'] = set()
    return _ANS.get(key, ())


def _sweep_done(key):
    """{'': sha, 'p2': sha} of the summaries as the Haiku sweep last read them (negsweep_done; pass 1 = the sentences with negative-sounding words, pass 2 = the rest)."""
    if not _DONE:
        try:
            db = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
            for k, sha in db.execute('SELECT key, sha FROM negsweep_done'):
                _DONE.setdefault(k[3:] if k.startswith('p2|') else k, {})['p2' if k.startswith('p2|') else ''] = sha
            db.close()
        except Exception:
            pass
        _DONE['\x00'] = {}
    return _DONE.get(key, {})


def unswept_findings(texts, key, add):
    """The owner, 2026-11-26 (\"every negative sentence names a source and a date, or says undated with a source\"): a summary the Haiku sweep (python/lean/negsweep.py, agent/workflows/lean_negsweep.js) has not read since it last
    changed, and that holds candidate sentences (negative-sounding wording, or any wording, lacking a citation, a year or 'undated', and an attribution), is a finding. No pull can fix it: a sweep pool reads it, and the verdicts become
    findings the pulls fix (sweep_findings)."""
    if not key:
        return
    try:
        import negsweep as NSW
        sha = L.R.summaries_hash(texts.get('impact') or '', texts.get('qol') or '', texts.get('org') or '')
    except Exception:
        return
    ans = _sweep_answered(key)
    n1, n2 = NSW.unswept_counts(texts, ans)      # one definition, shared with negsweep.plan / claim
    if n1 or n2:
        add('negative_unswept', ('org', f'{n1 + n2} candidate sentence(s) not read by the sweep since the summaries last changed'))


_FUR = {}


def _figure_undated_rx():
    if 'rx' not in _FUR:
        _FUR['rx'] = None
        try:
            _rb = json.loads((HERE / 'rule_book.json').read_text())
            for r in (_rb.get('rules') if isinstance(_rb, dict) else _rb) or []:
                if r.get('id') == 'figure_count_from_undated_source':
                    _FUR['rx'] = re.compile(r['pattern'], re.I)
        except Exception:
            pass
    return _FUR['rx']


_RBD = {'m': None, 'v': ''}


def _rb_digest():
    """Round 24 (speed only): the part of rule_book.json the style findings can use (rules whose id starts with _GENERIC_NEWS_RULES, and figure_count_from_undated_source; pending rules are applied nowhere), hashed: the chunk memo and the plug memo key on it instead of on the whole book, which changes all day."""
    import hashlib
    try:
        m = (HERE / 'rule_book.json').stat().st_mtime_ns
    except OSError:
        return ''
    if _RBD['m'] != m:
        h = hashlib.md5()
        try:
            _rb = json.loads((HERE / 'rule_book.json').read_text())
            for r in (_rb.get('rules') if isinstance(_rb, dict) else _rb) or []:
                i = str(r.get('id'))
                if not r.get('pending') and (i.startswith(_GENERIC_NEWS_RULES) or i == 'figure_count_from_undated_source'):
                    h.update(f"{i}\t{r.get('pattern')}\n".encode())
        except Exception:
            h.update(str(m).encode())      # unreadable: key on the file's own time (never a stale reuse)
        _RBD['m'], _RBD['v'] = m, h.hexdigest()[:12]
    return _RBD['v']


_FIXV = {}
_FIXQ = {'db': None}


def _fix_quotes(key, kind):
    """The sweep's own flags (errsweep_found, either reader) of one kind for one employer, as quotes."""
    import fixsweep as _FX
    try:
        if _FIXQ['db'] is None:
            _FIXQ['db'] = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
        rx = _FX.FAMILY[kind]
        return [_FX._norm(q) for k, q in _FIXQ['db'].execute('SELECT kind, quote FROM errsweep_found WHERE key = ?', (key,)) if rx.search(k)]
    except Exception:
        return []


def fix_findings(texts, key, add):
    """The owner, 2026-11-26 (16 personal details, 13 wrong entity, 9 stale facts in the present tense): a candidate sentence (a sweep reader flagged it or a precise pattern matches) with a Haiku verdict of yes is a finding
    (personal_detail / wrong_entity / stale_tense, the stored rewrite as the third item); a candidate no Haiku has judged is fix_unjudged. The pull applies a stored rewrite (tool restyle) or drops a wrong-entity sentence;
    a verdict belongs to the exact sentence it judged (python/lean/fixsweep.py)."""
    if not key:
        return
    try:
        import fixsweep as _FX
    except ImportError:
        return
    if not _FIXV:
        _FIXV.update(_FX.verdicts())
        _FIXV['\x00'] = None
    for kind, rule in (('personal', 'personal_detail'), ('entity', 'wrong_entity'), ('stale', 'stale_tense')):
        for _cid, f, s in _FX.candidates(key, texts, kind, _fix_quotes(key, kind)):
            r = _FIXV.get((key, kind, s))
            if r is None:
                add('fix_unjudged', (f, s, kind))
            elif r[0] == 'yes':
                add(rule, (f, s, r[1]))


_OPENV = {}


def opening_findings(texts, key, add):
    """The owner, 2026-11-26 (\"flag any employer that doesn't have the correct opening sentence that explains what the employer does\"): a Haiku read every impact opening sentence (python/lean/opensweep.py). An opening it judged NOT to say what the employer
    does is a finding (opening_not_doing); an opening no Haiku has read is opening_unswept. No pull acts on either: the what-it-does writers add a new opening sentence in front (nothing is dropped; whatitdoes.failing)."""
    if not key:
        return
    imp = (texts.get('impact') or '').strip()
    if not imp or re.match(r'^Not enough evidence was available during \d+ searches?\.?$', imp):
        return
    try:
        import whatitdoes as W
        import opensweep as OS
        if not _OPENV:
            _OPENV.update(OS.verdicts())
            _OPENV['\x00'] = ('', 1)
            _OPENV['\x01'] = OS.tried_keys()
            try:      # the owner, 2026-12-09 (popup): an employer with an exempted (blocked) sentence can no longer be flagged for missing something else, an opening included
                _OPENV['\x02'] = set(json.loads((Path(__file__).resolve().parent / 'blocked_exempt.json').read_text()).get('keys', []))
            except Exception:
                _OPENV['\x02'] = set()
        op = W.green_first_sentence(imp)
    except Exception:
        return
    v = _OPENV.get(key)
    if not v or v[0] != op:
        add('opening_unswept', ('impact', op[:200]))
    elif v[1] == 0 and key not in _OPENV.get('\x01', ()) and key not in _OPENV.get('\x02', ()):      # an opening the writers have rewritten twice is excused (opensweep.tried_keys)
        add('opening_not_doing', ('impact', op[:200]))


def sweep_findings(sents, sources, name, add, key):
    """The owner, 2026-11-26 ("every negative sentence names a source and a date, or says undated with a source"): a sentence the Haiku sweep judged negative and missing its source or its date is a finding while it stands as
    written: the same pulls as the wording rules fix it (the source named at the end, the date or \"undated\" added). Sentences written after the sweep are caught by the wording rules (NEGSENT, SERIOUS_TRIGGER)."""
    rows = _sweep_rows(key) if key else []
    if not rows or not sources:
        return
    own = {'n': _own_used(sents)}
    for f, snt, hs, ds in rows:
        if snt not in sents.get(f, []):
            continue
        p = strip_cites(snt)
        nums = [int(x) for g in L.CITATION.findall(snt) for x in re.findall(r'\d+', g)]
        if not nums:
            continue
        if not hs and not (SERIOUS_ATTR.search(p) or NAMED_SAYS.search(p)):
            lab = _pick_label(sources, nums, name, own)
            add('serious_unattributed', (f, snt, lab or ''))
        if ds == 'missing' and not YEAR_ANY.search(p) and not UNDATED_WORD.search(p):
            add('negative_undated', (f, snt))


def serious_findings(sents, sources, name, add):
    if not sources:
        return
    own = {'n': _own_used(sents)}
    for f, ss in sents.items():
        for s in ss:
            p = strip_cites(s)
            _neg_only = NEGSENT.search(p) and not SERIOUS_TRIGGER.search(p)
            if _neg_only and (REVIEWISH.search(p) or POLICY.search(p)):      # a review sentence names its site and is dated by review_undated; a policy sentence is a commitment, not a negative claim
                continue
            if _neg_only and NAMED_SAYS.search(p):
                continue
            if not (SERIOUS_TRIGGER.search(p) or NEGSENT.search(p)) or SERIOUS_ATTR.search(p):
                continue
            nums = [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
            lab = _pick_label(sources, nums, name, own)
            add('serious_unattributed', (f, s, lab or ''))      # no stored source can be named: the pull drops the sentence (a negative claim nothing backs)


_HOSTART = re.compile(r'\b([Aa]) ([aeiou][a-z0-9-]*\.[a-z0-9.-]* page)\b')      # "a asc.ca page" -> "an asc.ca page" (the owner's 2026-11-23 sweeps: 331 sentences)


def host_article_findings(sents, add):
    for f, ss in sents.items():
        for s in ss:
            if _HOSTART.search(s):
                add('hostarticle', (f, s, ''))


def fix_hostart(s):
    return _HOSTART.sub(lambda m: ('An ' if m.group(1) == 'A' else 'an ') + m.group(2), s)


# ------------------------------------------------------------------ figures must match their source (the owner, 2026-11-23: "negative statements that don't match their source in some way"). A dollar amount or a head-count in a
# negative sentence has to appear, within 6%, in the title or excerpt of a cited source or in a cited source's cached full page (sourceDatabase.db). Measured 2026-11-23 over all visible employers: 1,800 such sentences, 3 unsupported
# (0.17%); uncached and non-English pages never count as a mismatch. The sentence nothing backs is dropped (tool dropdead), as the owner's rule for unverifiable claims says.
_FIG_AMT = re.compile(r'(?:[$\u00a3\u20ac]|USD |EUR )\s?(\d[\d,]*(?:\.\d+)?)(?:\s?(thousand|million|billion|mn|bn|m|k|b)\b)?', re.I)
_FIG_CNT = re.compile(r'\b(\d[\d,]*)\s+(?:employees|workers|staff|jobs|positions|patients|people|records|individuals|students|residents|customers|members|victims|children)\b', re.I)
_FIG_MULT = {'thousand': 1e3, 'k': 1e3, 'million': 1e6, 'm': 1e6, 'mn': 1e6, 'mln': 1e6, 'billion': 1e9, 'bn': 1e9, 'b': 1e9, 'millones': 1e6, 'mil': 1e3}
_BLOB_NUM = re.compile(r'(\d[\d.,]*\d|\d)[\s-]?(thousand|million|billion|millones|milh\w*|bilh\w*|mil|mln|mn|bn|m|k|b)?\b', re.I)
_NUMWORDS = {1: 'one', 2: 'two', 3: 'three', 4: 'four', 5: 'five', 6: 'six', 7: 'seven', 8: 'eight', 9: 'nine', 10: 'ten'}
_PAGEDB = None


def _figures(sentence):
    t = re.sub(r'\[\d+\]', '', sentence)
    out = []
    for m in _FIG_AMT.finditer(t):
        out.append(float(m.group(1).replace(',', '')) * _FIG_MULT.get((m.group(2) or '').lower(), 1))
    for m in _FIG_CNT.finditer(t):
        out.append(float(m.group(1).replace(',', '')))
    return out


def _blob_numbers(b):
    out = []
    for m in _BLOB_NUM.finditer(b):
        t = m.group(1)
        try:
            if re.fullmatch(r'\d{1,3}(,\d{3})+(\.\d+)?', t):
                x = float(t.replace(',', ''))
            elif re.fullmatch(r'\d{1,3}(\.\d{3})+(,\d+)?', t):
                x = float(t.replace('.', '').replace(',', '.'))
            else:
                x = float(t.replace(',', '.'))
        except ValueError:
            continue
        suf = (m.group(2) or '').lower()
        mu = _FIG_MULT.get(suf) or (1e6 if suf.startswith('milh') else 1e9 if suf.startswith('bilh') else 1)
        out.append(x * mu)
    return out


def _figure_in(blob, v):
    if any(abs(x - v) <= 0.06 * v for x in _blob_numbers(blob)):
        return True
    w = _NUMWORDS.get(int(v)) if v == int(v) else None
    return bool(w and re.search(r'\b' + w + r'\b', blob, re.I))


def _cached_text(url):
    """The cached full text of a page (sourceDatabase.db), '' when there is none."""
    global _PAGEDB
    try:
        import sqlite3, zlib
        if _PAGEDB is None:
            _PAGEDB = sqlite3.connect('file:' + str(Path(__file__).resolve().parent / 'sourceDatabase.db') + '?mode=ro', uri=True, timeout=5)
        r = _PAGEDB.execute("SELECT text FROM pages WHERE url=? AND outcome='cached' AND text_len>0", (url,)).fetchone()
        return zlib.decompress(r[0]).decode('utf-8', 'ignore') if r and r[0] else ''
    except Exception:
        return ''


def figure_findings(sents, sources, add):
    if not sources:
        return
    for f, ss in sents.items():
        for s in ss:
            p = strip_cites(s)
            if not SERIOUS_TRIGGER.search(p):
                continue
            figs = _figures(p)
            if not figs:
                continue
            nums = [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g) if int(x) in sources]
            if not nums:
                continue
            blob = ' '.join(f"{sources[n].get('title') or ''} {sources[n].get('excerpt') or ''}" for n in nums)
            miss = [v for v in figs if not _figure_in(blob, v)]
            if not miss:
                continue
            pages = [_cached_text(str(sources[n].get('url') or '')) for n in nums]
            pages = [t for t in pages if t]
            if not pages or not any(len(re.findall(r'\b(?:the|and|of|to)\b', t[:6000], re.I)) >= 8 for t in pages):
                continue      # nothing cached, or not an English page: unverified, never a mismatch
            full = ' '.join(pages)
            if all(_figure_in(full, v) for v in miss):
                continue
            add('figure_unsupported', (f, s, ''))


# ------------------------------------------------------------------ the word "alleged" and its family is banned (the owner, 2026-11-23: "a legally charged word ... ban it and explore alternate usage"). Measured 2026-11-23 over the visible
# summaries: 695 sentences (584 employers) with alleges 272, alleged 364, allegedly 44, allege 22, plus 389 sentences with allegation(s) (mostly the hedge "a filed case whose claims are allegations"). unallege() swaps the word and keeps the
# hedge: the verb and adjective become claims / claimed / claiming / claim; "for/over allegedly <verb>ing" becomes "over claims of <verb>ing"; any other "allegedly" becomes "reportedly"; "claims are allegations" becomes "claims are
# unproven"; "an allegation" becomes "an unproven claim"; "allegation(s)" becomes "claim(s)". Tool 'redate' (the only words it adds are in ALLEGE_WORDS).
ALLEGE_RX = re.compile(r'\balleg(?:e|es|ed|ing|edly|ation|ations)\b|\baccusations?\b', re.I)      # accusation(s) is the noun twin of allegation(s); the verb accuse stays (plain English, 80% of its uses cannot be swapped by a word: "accused X of manipulating")
ALLEGE_WORDS = {'claim', 'claims', 'claimed', 'claiming', 'unproven', 'reportedly', 'over', 'of', 'assert', 'asserts', 'asserted', 'asserting'}
_ALLEGE_SUBS = [
    (r'\bclaims are allegations\b', 'claims are unproven'),
    (r'\bclaims that are allegations\b', 'claims that are unproven'),
    (r'\b(are|were) (only |just )?allegations\b', lambda m: f"{m.group(1)} {m.group(2) or ''}unproven claims"),
    (r'\b(is|was) (?:only |just )?an allegation\b', r'\1 an unproven claim'),
    (r'\bunproven allegations\b', 'unproven claims'),
    (r'\bunproven allegation\b', 'unproven claim'),
    (r'\ban allegation (until proven|not yet|that is not|only)\b', r'a claim \1'),
    (r'\ban allegation\b', 'an unproven claim'),
    (r'\b(?:for|over) allegedly (\w+ing)\b', r'over claims of \1'),
    (r'\ballegations\b', 'claims'),
    (r'\ballegation\b', 'claim'),
    (r'\baccusations\b', 'claims'),
    (r'\baccusation\b', 'claim'),
    (r'\balleges\b', 'claims'),
    (r'\balleging\b', 'claiming'),
    (r'\balleged\b', 'claimed'),
    (r'\ballege\b', 'claim'),
    (r'\ballegedly\b', 'reportedly'),
]


def unallege(s):
    """The sentence with every form of 'allege' swapped for a hedged plain word (see the block comment above); the citation and every other word stay."""
    def go(pat, repl, t):
        def f(m):
            r = repl(m) if callable(repl) else m.expand(repl)
            return r[:1].upper() + r[1:] if m.group(0)[:1].isupper() else r
        return re.sub(pat, f, t, flags=re.I)
    t = s
    for pat, repl in _ALLEGE_SUBS:
        t = go(pat, repl, t)
    t = re.sub(r'\b(claim|claims|claimed|claiming) claims\b', lambda m: {'claim': 'assert', 'claims': 'asserts', 'claimed': 'asserted', 'claiming': 'asserting'}[m.group(1).lower()] + ' claims', t, flags=re.I)      # "alleges claims" -> "asserts claims", not "claims claims"
    t = re.sub(r'\b(claims?) claiming\b', r'\1 asserting', t, flags=re.I)
    t = re.sub(r'\b(claims?) claimed\b', r'\1 asserted', t, flags=re.I)      # "claims alleged in the complaint" -> "claims asserted in the complaint"      # "a claim alleging" -> "a claim asserting"
    t = re.sub(r'\b([Aa])n (?=claim)', r'\1 ', t)      # "an claimed" -> "a claimed"
    t = re.sub(r'\b([Aa]) (?=unproven)', r'\1n ', t)      # "a unproven" -> "an unproven"
    return t


# ------------------------------------------------------------------ legal-conclusion words name their source (the owner, 2026-11-23: "scan for other legally charged words"). illegal(ly), unlawful(ly), fraudulent(ly), defrauded, guilty, liable,
# negligent, discriminated, retaliated, violated, bribed, embezzled, stole, misled, deceived ... state a legal conclusion; a sentence using one says who says so (the same fix as serious_unattributed: ", according to <the cited site>",
# or the sentence goes when no stored source can be named). Measured 2026-11-23: 390 visible sentences use one, 4 name no source (all benign), so the check stays quiet on the stored text and guards new text.
LEGAL_CONCL = re.compile(r"\b(?:illegal(?:ly)?|unlawful(?:ly)?|fraudulent(?:ly)?|defrauded|defrauding|guilty|liable|negligent(?:ly)?|discriminated|retaliated|violated|violates|violating|bribed|embezzled|stole|misled|deceived|deceiving|misappropriated|wrongfully)\b", re.I)


def legal_conclusion_findings(sents, sources, name, add):
    if not sources:
        return
    own = {'n': _own_used(sents)}
    for f, ss in sents.items():
        for s in ss:
            p = strip_cites(s)
            if not LEGAL_CONCL.search(p) or SERIOUS_TRIGGER.search(p) or SERIOUS_ATTR.search(p) or HEDGE_WORDS.search(p):
                continue
            nums = [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
            lab = _pick_label(sources, nums, name, own)
            add('legal_conclusion', (f, s, lab or ''))


HEDGE_WORDS = re.compile(r'\b(?:claims?|claimed|claiming|says?|said|according to|sued|suits?|lawsuits?|complaints?|charged|charges?|settle\w*|fined|found|ruled|court|investigat\w*|unproven|reviews?|reviewers?|reports?|reported|policy|prohibit\w*|commit\w*|pledge\w*|reject\w*)\b', re.I)


def allege_findings(sents, add):
    for f, ss in sents.items():
        for s in ss:
            if ALLEGE_RX.search(strip_cites(s)):
                add('allege_word', (f, s, ''))


# ------------------------------------------------------------------ a negative statement names its article (the owner, 2026-11-23: "negative statements ... missing ... sources, and articles"). "according to a news report", "a business
# news report says", "a news article from October 2025 reports" name no outlet: the reader cannot find the article. Measured 2026-11-23: 292 such negative sentences in 263 visible employers. The generic phrase is replaced by the cited
# page's own host ("a reuters.com page"), tool 'redate' (host words are allowed additions); a sentence that already names an outlet or a site is untouched.
GENERIC_SRC = re.compile(r"\b(?:an?|the)\s+(?:(?:local|regional|national|trade|industry|news|newspaper|business|press|online|daily|weekly|student|community)\s+)*(?:news(?:\s?paper)?|press|media)\s+(?:reports?|articles?|stor(?:y|ies)|items?)\b|\ban?\s+report\b(?!\s+(?:from|by|on|of|in|at|about|headed|titled|called|carried|published\s+by)\b)|\b(?:an?|the)\s+(?:later|earlier|second|follow-up|separate|further|same)\s+(?:news\s+|newspaper\s+)?(?:reports?|articles?|stor(?:y|ies)|broadcaster|outlet|newspaper|source|publication)\b|\b(?:an?|the)\s+(?:[a-z-]+\s+){0,2}(?:listing|directory|tracker|aggregator|review|ratings?|data|jobs?)\s+(?:site|website|platform|portal)\b|\b(?:an?|the)\s+(?:news\s+)?headlines?\b|\ban?\s+(?:[A-Za-z]+\s+)?(?:\d{1,2},?\s+)?(?:19|20)\d\d\s+(?:news\s+)?(?:reports?|articles?|stor(?:y|ies))\b|\b(?:an?|the)\s+(?:[a-z-]+\s+){0,2}(?:news|newspaper|press|media)\s+(?:sites?|websites?|outlets?|portals?|agenc(?:y|ies)|networks?|channels?|stations?)\b", re.I)
_HOSTLIKE = re.compile(r"\b[a-z0-9-]{2,}\.[a-z]{2,10}\b", re.I)      # any host-like word (reuters.com, eextra.news, wctv.tv)


_GENERIC_NEWS_RULES = ('logic_negative_generic_news', 'logic_unnamed_news', 'logic_tail_unnamed_news', 'logic_generic_unnamed_page')


def _generic_news_rule_hit(s):
    """True when a rule-book rule about an unnamed news report / page (the rules the hand audit approved 2026-11-29) flags this sentence: the same mechanical fix (the cited page's host after the generic phrase) repairs it, so the pull does it instead of an agent pool (cleanup writers could not: dropping the sentence opens a coverage gap)."""
    try:
        import rule_book as _RB
        return any(str(i).startswith(_GENERIC_NEWS_RULES) for i in _RB.hits(s))
    except Exception:
        return False


def generic_source_findings(sents, sources, name, add):
    if not sources:
        return
    for f, ss in sents.items():
        for s in ss:
            p = strip_cites(s)
            if not (SERIOUS_TRIGGER.search(p) or NEGEVENT.search(p) or _generic_news_rule_hit(s)):
                continue
            m = GENERIC_SRC.search(p)
            if not m or _HOSTLIKE.search(p) or re.search(r'according to (?:an?|the) (?!(?:January|February|March|April|May|June|July|August|September|October|November|December)\b)[A-Z][\w\u2019&.-]+', p):
                continue
            if re.search(r"[A-Z][\w'\u2019&.-]+ (?:[A-Z][\w'\u2019&.-]+ )?$", p[max(0, m.start() - 28):m.start()]):
                continue      # a proper name sits just before it ("Dallas News report"): the outlet is named
            nums = [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
            lab = next((_host_only(sources[n]) for n in nums if n in sources and _host_only(sources[n])), None)
            if lab and lab.lower() not in p.lower():      # idempotent: a sentence that already holds the host is never given it again
                add('generic_source', (f, s, lab))


def _host_only(item):
    return re.sub(r'^www\.', '', re.sub(r'^https?://', '', str(item.get('url') or '')).split('/')[0].lower()) or str(item.get('domain') or '').lower()


def fix_generic_source(s, host):
    """The generic phrase keeps every word and gains the cited page's host: "according to a news report on reuters.com" (every existing word stays, so no evidence match is lost)."""
    m = GENERIC_SRC.search(s)
    if not m or not host:
        return None
    return s[:m.end()] + ' on ' + host + s[m.end():]


def fix_serious(s, label):
    """The sentence with its source named before the citation, or None when it ends with no citation."""
    m = re.match(r'^(.*?)((?:\s*\[\d+(?:,\s*\d+)*\])+)\s*([.!?]?)\s*$', s, re.S)
    if not m:
        return None
    core, cites, end = m.groups()
    mk = re.search(r',\s*(?:in an undated source|on an undated page|updated (?:[A-Z][a-z]+ )?\d{4})\s*$', core)      # the date marker stays LAST: "..., according to X, in an undated source [n]."
    if mk:
        return f"{core[:mk.start()].rstrip().rstrip(',')}, according to {label}{mk.group(0).rstrip()}{cites}{end or '.'}"
    return f"{core.rstrip().rstrip(',')}, according to {label}{cites}{end or '.'}"


# ------------------------------------------------------------------ repeated attribution (the owner, 2026-11-20 popup: "Keep the first two, drop the phrase after"): statement-first writing put the same
# ", according to the company's own website" on sentence after sentence. In a summary where one identical SELF-attribution (the employer's own site / page) ends 3+ sentences, the first two keep it and the later ones
# lose the phrase (their [n] citation stays, so each fact still points to its source). Only plain descriptive sentences: never a negative finding, a review or a third-party attribution, and never when the removal
# would take the summary under its word floor (tool 'restyle': removal only).
_ATTR = re.compile(r',\s*according to ([^\[,.;]{3,60}?)(\s*)(?=(?:\[\d+(?:,\s*\d+)*\])+\s*[.!?]?\s*$)', re.S)
_SELFSRC = re.compile(r'\b(?:web)?sites?\b|\babout page\b|\bcareers page\b|\bhome ?page\b', re.I)
_NOTSELF = re.compile(r'\b(news|article|review|listing|directory|profile|wikipedia|court|docket|report|press|filing|database|register|registry|census|ranking|rating)\b', re.I)
_FLOORS = {'impact': 100, 'org': 50, 'qol': 25}


def repeat_attribution_fix(text, field):
    """(new text, [(old sentence, new sentence)]): the text with the repeated self-attribution removed from its third and later sentences; (text, []) when there is nothing to do or it would cross the word floor."""
    sents = L.split_sentences(text or '')
    groups = {}
    for i, sent in enumerate(sents):
        m = _ATTR.search(sent)
        if not m:
            continue
        x = m.group(1).strip().lower()
        p = strip_cites(sent)
        if not _SELFSRC.search(x) or _NOTSELF.search(x) or NEGEVENT.search(p) or REVSENT.search(p):
            continue
        groups.setdefault(x, []).append(i)
    drop = {i for idx in groups.values() if len(idx) >= 3 for i in idx[2:]}
    if not drop:
        return text, []
    new, changes = text, []
    for i in sorted(drop):
        old = sents[i]
        nw = _ATTR.sub(lambda m: m.group(2) or ' ', old, count=1)
        if nw != old and new.count(old) == 1:
            new = new.replace(old, nw, 1)
            changes.append((old, nw))
    w_old, w_new = len(strip_cites(text).split()), len(strip_cites(new).split())
    if w_old < _FLOORS.get(field, 0) or w_new < _FLOORS.get(field, 0):
        return text, []
    return new, changes


# ------------------------------------------------------------------ date rule of 2026-12-03 (Haiku / Sonnet date failures, verified by hand): undated_claim_wrong - the sentence calls its source "undated" but a cited non-review page states
# its own date (a full date in its title, or after "Published / Posted / Updated / Stand:" in its excerpt). Fixed mechanically to ", in a source dated Month YYYY" (tool redate); a sentence the template does not fit is dropped by the pull.
# Review sites are excluded (their stored date is the search date). TRIED AND REJECTED (golden set, 10 of 100 employers hit): flagging an event year or month that only a PAGE DATE holds (the page date is usually the event's too).
DATE_WORDS |= {'a', 'dated'}      # the words the undated-claim fix may add (vet.admit, tool redate)
_PAGEDATE = re.compile(r'^(\d{4})-(\d{2})(?:-\d{2})?')
_UNDATED_PHRASE = re.compile(r',?\s*(?:in an undated source|on an undated page|in an undated page|an undated source|undated)\b(?=\s*(?:\[\d|,|\.|$))', re.I)


def _page_dates(cited):
    """[(year, month)] of the stored page dates of the cited sources that are not review sites."""
    out = []
    for x in cited:
        if RD.REVIEW_SITE.search(f"{x.get('domain') or ''} {x.get('url') or ''}"):
            continue
        m = _PAGEDATE.match(str(x.get('date') or x.get('published') or ''))
        if m and 1 <= int(m.group(2)) <= 12:
            out.append((int(m.group(1)), int(m.group(2))))
    return out


_TEXTDATE = re.compile(r'\b(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+((?:19|20)\d\d)|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+((?:19|20)\d\d)|((?:19|20)\d\d)-(\d\d)-\d\d|\d{1,2}\.\d{1,2}\.((?:19|20)\d\d))\b')


_PUBMARK = re.compile(r'(?:published|posted|updated|last updated|stand|released|issued|dated|date)\s*:?\s*(?:on\s+)?$', re.I)

def _text_dates(cited):
    """[(year, month or 0)] of the full dates (Month D, YYYY / D Month YYYY / ISO / dd.mm.yyyy) a cited non-review source's OWN text (title, excerpt, passage) states."""
    out = []
    for x in cited:
        if RD.REVIEW_SITE.search(f"{x.get('domain') or ''} {x.get('url') or ''}"):
            continue
        t = ' | '.join(str(x.get(f) or '') for f in ('title', 'excerpt', 'passage'))
        ttl = len(str(x.get('title') or ''))
        for m in _TEXTDATE.finditer(t):
            if m.start() >= ttl and not _PUBMARK.search(t[max(0, m.start() - 22):m.start()]):      # a date in the title is the page's; one in the excerpt counts only after "published / posted / updated / Stand:" (an event or fiscal date is not the page's)
                continue
            g = m.group(0)
            y = int(m.group(1) or m.group(2) or m.group(3) or m.group(5))
            mo = 0
            if m.group(4):
                mo = int(m.group(4))
            else:
                mm = re.search(r'(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)', g)
                mo = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'].index(mm.group(1)) + 1 if mm else 0
            if 1990 <= y <= 2030:
                out.append((y, mo))
    return out


def undated_claim_wrong(s, cited):
    """True when the sentence calls its source undated although a cited non-review source states a date in its own text (title, excerpt)."""
    p = strip_cites(s)
    return bool(UNDATED_WORD.search(p)) and bool(_text_dates(cited)) and not re.search(r'\bundated\s+\w+\s+(?:page|listing|profile)\b', p, re.I)


def fix_undated_claim(s, cited):
    """The sentence with its 'undated' marker replaced by ', in a source dated Month YYYY' (the first cited page date); None when the template does not fit."""
    d = _text_dates(cited)
    m = re.match(r'^(.*?)((?:\s*\[\d+(?:,\s*\d+)*\])+)\s*([.!?]?)\s*$', s, re.S)
    if not d or not m:
        return None
    core, cites, end = m.groups()
    core2, n = _UNDATED_PHRASE.subn('', core, count=1)
    if n != 1 or UNDATED_WORD.search(core2):
        return None
    y, mo = d[0]
    return f'{core2.rstrip().rstrip(",")}, in a source dated {(MONTH_NAMES[mo - 1] + " ") if mo else ""}{y}{cites}{end or "."}'



def date_findings(sents, locale, sources, add):
    alltext = ' '.join(' '.join(ss) for ss in sents.values())
    std = 'dmy' if locale == 'uk' else 'mdy'
    used = {n for n, rx in DATEFMTS.items() if rx.search(alltext)}
    mixed = len(used) >= 2
    for f, ss in sents.items():
        for s in ss:
            p = strip_cites(s)
            if mixed and any(rx.search(s) for n, rx in DATEFMTS.items() if n != std):
                add('datefmt', (f, s))
            if REL.search(p) and not YEAR_ANY.search(p):
                add('relative_time', (f, s))
            if relative_date_phrase(s):
                add('relative_date', (f, s))      # a relative date even when the sentence also has a year (2026-12-03): dropped by the pull
            if sources is None:
                continue
            nums = {int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)}
            cited = [sources[n] for n in nums if n in sources]
            if not cited:
                continue
            if undated_claim_wrong(s, cited):
                add('undated_claim_wrong', (f, s))
            has_year, undated = bool(YEAR_ANY.search(p)), bool(UNDATED_WORD.search(p))
            is_review = (REVSENT.search(p) or NEGSENT.search(p) or SERIOUS_TRIGGER.search(p)) and any(RD.REVIEW_SITE.search(f"{x.get('domain') or ''} {x.get('url') or ''}") for x in cited)
            if is_review and not has_year and not undated:
                add('review_undated', (f, s))
            elif not is_review and (NEGEVENT.search(p) or SERIOUS_TRIGGER.search(p) or (NEGSENT.search(p) and not REVIEWISH.search(p))) and not POLICY.search(p) and not has_year and not undated and not p.startswith('Not enough evidence'):
                add('negative_undated', (f, s))
            years = [int(y) for y in YEAR_CLAIM.findall(p) if int(y) <= 2026]
            if years and not SKIP_YEAR.search(p):
                text = _src_text(cited)
                if len(text) >= 600 and not any(str(y) in text for y in years):
                    add('year_unsupported', (f, s))


def fix_date_formats(text, locale):
    """Every date of the text in the employer's one format: 'Month D, YYYY' (US) or 'D Month YYYY' (UK)."""
    us = locale != 'uk'

    def fmt(day, mon, year):
        return f'{mon} {int(day)}, {year}' if us else f'{int(day)} {mon} {year}'
    t = DATEFMTS['iso'].sub(lambda m: fmt(m.group(3), MONTH_NAMES[int(m.group(2)) - 1], m.group(1)) if 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31 else m.group(0), text or '')
    if us:
        t = DATEFMTS['dmy'].sub(lambda m: f'{m.group(2)} {int(m.group(1))}, {m.group(3)}', t)
    else:
        t = DATEFMTS['mdy'].sub(lambda m: f'{int(m.group(2))} {m.group(1)} {m.group(3)}', t)
    return t


def mark_sentence(s, kind, sources):
    """The sentence with its date marker inserted before the citations (None when it does not end in citations): a review gets ', updated Month YYYY' when the page's own text states one, else ', on an undated page'; a negative finding gets ', in an undated source'."""
    m = re.match(r'^(.*?)((?:\s*\[\d+(?:,\s*\d+)*\])+)\s*([.!?]?)\s*$', s, re.S)
    if not m:
        return None
    core, cites, end = m.groups()
    if kind == 'review_undated':
        nums = {int(x) for x in re.findall(r'\d+', cites)}
        d = None
        for n in sorted(nums):
            it = sources.get(n)
            if it and RD.REVIEW_SITE.search(f"{it.get('domain') or ''} {it.get('url') or ''}"):
                d = RD.source_date(it) or d
        phrase = (f', updated {MONTH_NAMES[d[1] - 1]} {d[0]}' if d[1] else f', updated {d[0]}') if d else ', on an undated page'
    else:
        pd = _text_dates([sources[int(x)] for x in re.findall(r'\d+', cites) if int(x) in sources])      # 2026-12-03: a cited page whose own text states a date is not "undated"
        phrase = f', in a source dated {(MONTH_NAMES[pd[0][1] - 1] + " ") if pd[0][1] else ""}{pd[0][0]}' if pd else ', in an undated source'
    return f'{core}{phrase}{cites}{end or "."}'


_NAMES = {}


_ONE_NAME, _ONE_LOC = {}, {}      # key -> (read at, value): the single-employer lookups of a submission (below), kept apart from the whole-table maps so those are never mistaken for complete
_SINGLE_MAX = 300                 # past this many different employers the whole table is read once, as before


def _name_of(key):
    # speed (2026-12-04, go green step 1): a filing right after a start or a hot reload read the names of all 291,000 rows to answer for ONE employer; the first few employers are now looked up by key
    if not _NAMES and key:
        hit = _ONE_NAME.get(key)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        if len(_ONE_NAME) < _SINGLE_MAX:
            try:
                c = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
                r = c.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
                c.close()
                _ONE_NAME[key] = (time.time(), (r[0] or '') if r else '')
                return _ONE_NAME[key][1]
            except Exception:
                pass
    if not _NAMES:
        try:
            c = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
            _NAMES.update({k: n or '' for k, n in c.execute('SELECT employer_key, name FROM scraped_employer_cache')})
            c.close()
        except Exception:
            pass
    return _NAMES.get(key, '')


_LOC = {}


def _locales():
    if not _LOC:
        c = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        web = {k: w for k, w in c.execute('SELECT employer_key, website FROM employer_context')}
        _ul = {}      # speed only (round 25): the UK-place regex runs once per DISTINCT location string (291,000 rows share a few thousand), the website test per row; locale_of(w, loc) == 'uk' exactly when the place matches or locale_of(w, None) is 'uk'
        for k, loc in c.execute('SELECT employer_key, location_fallback FROM scraped_employer_cache'):
            _u = _ul.get(loc)
            if _u is None:
                _u = _ul[loc] = bool(loc and UK_PLACE.search(loc))
            _LOC[k] = 'uk' if _u else locale_of(web.get(k), None)
        c.close()
    return _LOC


def locale_for(key):
    try:
        if not _LOC and key:      # one employer: read its own two rows (the same rule as _locales)
            hit = _ONE_LOC.get(key)
            if hit and time.time() - hit[0] < 600:
                return hit[1]
            if len(_ONE_LOC) < _SINGLE_MAX:
                c = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
                r = c.execute('SELECT location_fallback FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
                web = [w for (w,) in c.execute('SELECT website FROM employer_context WHERE employer_key = ?', (key,))] if r else []
                c.close()
                value = locale_of(web[-1] if web else None, r[0]) if r else 'us'
                _ONE_LOC[key] = (time.time(), value)
                return value
        return _locales().get(key, 'us')
    except Exception:
        return 'us'


def introduced(key, old, new, skip=(), find=None):      # find: findings(), or the caller's memo of it (vet._findings)
    """Reasons to refuse a submission: findings the NEW texts have that the OLD texts did not (a submission may not add a spelling slip, a repeat, a conflict ...). old / new = {'org','impact','qol'}."""
    import rule_status as _RS
    loc = locale_for(key)
    src = sources_of(key)
    nm = _name_of(key)
    find = find or (lambda k_, *a_: findings(*a_))
    fo, fn = find(key, old, loc, src, nm), find(key, new, loc, src, nm)
    problems = []
    for rule, items in fn.items():
        if rule in skip or not _RS.accepted(rule):      # a rule that is not ACCEPTED (rule_status.py: a candidate or a rejected one) reports but never refuses a submission (the owner, 2026-12-03); a fixsweep rewrite keeps the original sentence's own defects (a missing date or attribution): the step 5 pulls repair those, the rewrite does not introduce them
            continue
        if rule in ('headcount', 'founded', 'rating', 'scale'):
            if rule not in fo:
                f, s = items[0][0], items[0][1]
                problems.append(f'{f}: this edit creates a {rule} inconsistency in the employer\'s summaries ({strip_cites(s)[:80]!r}): see the style rules (state the figures once, with their dates, and say when they differ)')
            continue
        have = {x[1] for x in fo.get(rule, [])}
        for it in items:
            if it[1] not in have:
                f, s = it[0], it[1]
                if rule == 'spelling':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": uses {", ".join(it[2])}, but this employer\'s standard is {"US" if loc == "us" else "UK"} spelling')
                elif rule == 'dup':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": repeats a sentence of this employer\'s {it[2]} summary: say each fact once, in the summary it belongs to')
                elif rule == 'latin':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": a name in another script needs its Latin spelling beside it, for example "Name (Latin spelling)"')
                elif rule == 'dupcontent':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": states the same fact as another sentence of this summary in other words: say each fact once')
                elif rule == 'samematter':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": tells the same matter (same event, figure and year, same source or site) as another sentence of this employer\'s summaries: say each matter once, in the summary it belongs to, or add what this sentence lacks (the outcome, a different figure, a different date)')
                elif rule == 'dupclaim':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": says nearly the same as another sentence that cites the same source: say each fact once')
                elif rule == 'generic_source':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": name the article: "according to a news report" names no outlet; write the outlet ("according to Reuters") or the site ("according to a reuters.com page")')
                elif rule == 'legal_conclusion':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": a legal conclusion (illegal, unlawful, fraudulent, guilty, liable, negligent, violated, discriminated ...) says who says so: "according to <the source>" or "the complaint claims"')
                elif rule in ('entity_other_org', 'entity_place_differs', 'entity_warn_place', 'entity_self_separate'):
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": the claim looks to be about another organisation or place than this employer ({it[2] if len(it) > 2 else ""}): no cited source ties it to the employer; cite a page that names the employer itself, or leave the sentence out')
                elif rule in __import__('rules_dropped_entity').RULES:      # rules_dropped_entity.py
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": ' + {'entity_caption_other': 'every cited source is a court record of another case (its caption names none of this employer\'s words)', 'entity_aggregator_warning': 'the cited docket site says it groups records by name and the parties may be different, so it cannot show the case is this employer\'s', 'date_garbled_text': 'a date is missing its month (on 23 2025): write the full date the source gives, or only the year', 'date_undated_filed': 'the sentence calls the source undated but the court record carries its own Filed stamp'}[rule] + ': say only what the source shows, or delete the sentence')
                elif rule in FLEET_RULES():      # 2026-12-04: accepted rules of the step 5 fleet's modules (rules_fleet_*.py)
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": breaks a step 4 rule ({rule}): rewrite the sentence so it states one complete fact, with what it refers to, from its cited source, or leave it out')
                elif rule == 'badsrc':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": every cited source is a law-firm or claim-lead page, a vendor blog, a forum, a social post, a petition or an unlisted aggregator: cite a court record, a regulator, a recognised news outlet or the employer\'s own statement, or leave the sentence out')
                elif rule in ('src_multihost', 'src_namedbad', 'src_poorhost', 'src_lawfirm_ad'):
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": the source is wrong for this claim ({rule}' + (f': {it[2]}' if len(it) > 2 else '') + '): name the outlet that holds each part, cite a court record, regulator or recognised news outlet, or leave the sentence out')
                elif rule in __import__('rules_dropped_src').RULES:      # rules_dropped_src.py
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": the cited sources do not carry this claim ({rule}: a review site, law firm, student paper, third-party listing, vendor blog, union or law-firm wire release; or a source called undated that shows its own filing date): cite a court record, a regulator, a recognised news outlet or the employer\'s own statement, or leave the sentence out')
                elif rule == 'trackerunlabelled':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": the cited site is a layoff tracker or breach-listing site: say so in the sentence ("according to warntracker.com, a layoff tracker") or cite the notice itself')
                elif rule == 'splitsrc':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": the figure {it[2]} is not in the page the sentence names but in another cited page: name the outlet that holds each part, or state only what the named page shows')
                elif rule == 'listingsrc':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": a claim cited only to a page that lists many stories is unverified: cite the story itself, or leave the sentence out')
                elif rule == 'unnamedsrc':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": the cited report has this investigation only from unnamed sources: say so ("citing unnamed sources"), give the employer\'s denial if a stored source holds one, or leave it out')
                elif rule == 'civil_charges':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": the source is a civil lawsuit: write "claims in a lawsuit", never "charges" (a reader takes charges for a prosecution)')
                elif rule == 'mistranslated':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": "bruddprotokoll" records a broken-off negotiation, not a breach: translate it correctly or leave it out')
                elif rule == 'findings_outcome':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": an old government finding says what followed (an agreement, a lawsuit, a closure) or that it was the finding "to date"')
                elif rule == 'fatal_unsupported':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": no cited source says anyone died: do not call it fatal')
                elif rule == 'adverse_cause':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": an adverse-event report does not show the device caused a death: say it was reported and that cause is not established, or leave it out')
                elif rule == 'audit_garble':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": audit-table wording ("a numbered finding") tells a reader nothing: state the finding itself')
                elif rule == 'dupsettle':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": this settlement (same amount, same sources) is already in the summary: tell each matter once')
                elif rule == 'fca_offense':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": a civil False Claims Act record is not an offense: write "a civil False Claims Act matter"')
                elif rule == 'empty_claim':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": say what the suit claims the organisation did')
                elif rule == 'charge_outcome':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": an old criminal charge says how it ended, or that it is an unproven charge')
                elif rule == 'settlement_found':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": a settlement finds nothing: say who found it (an investigation, a court) and that it was settled')
                elif rule == 'stale_pending':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": a case described as still to be decided: say how it ended, from a stored source, or leave it out')
                elif rule == 'charge_year':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": the year is the incident\'s, not the charge\'s: give the year the charge was made')
                elif rule == 'ownsite':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": says the employer\'s own website, but every cited source is someone else\'s: write "according to a {it[2]} page"')
                elif rule in ('ownsite_dir', 'ownpage_dir'):
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": calls a job-board or directory page ({it[2]}) the employer\'s own page: write "according to a {it[2]} page" or leave it out')
                elif rule == 'allege_word':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": the word "allege" (alleges, alleged, allegedly, allegation, accusation) is not used: write "claims" / "claimed" ("the lawsuit claims that ..."), "over claims of <doing>", "an unproven claim" or "reportedly"')
                elif rule == 'thatyear':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": no "that year / this year / next year" without a year in the sentence: state the year')
                elif rule == 'undated_event':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": a news event needs its year in the sentence ("In 2020 MUSC laid off ..."), never the present tense with no date')
                elif rule == 'review_undated':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": a review sentence states the date of its page ("updated March 2026") or says it is undated ("on an undated page")')
                elif rule == 'negative_undated':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": a negative finding states its year, or says its source is undated ("in an undated source")')
                elif rule == 'year_unsupported':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": the year in this sentence is not in the text of the source it cites: state the date the source gives')
                elif rule in ('undated_pagedate', 'undated_pagedate_corr', 'undated_and_dated', 'date_malformed'):
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": ' + {'undated_pagedate': 'says its source is undated, but a cited page carries a stored page date: write "in a source dated Month YYYY", not "undated"', 'undated_pagedate_corr': 'says its source is undated, but a cited page carries a page date its own url or text confirms: write "in a source dated Month YYYY", not "undated"', 'undated_and_dated': 'calls its source undated and also dates it: give the one date the source states', 'date_malformed': 'a source date with a day and a year but no month: give the full date (Month D, YYYY) or only the year'}[rule])
                elif rule == 'undated_claim_wrong':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": says its source is undated, but a cited page states a date in its own text: write "in a source dated Month YYYY", not "undated"')
                elif rule == 'relative_time':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": no "currently / recently / latest / to date": state the date ("as of March 2026")')
                elif rule == 'relative_date':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": no relative date ("{relative_date_phrase(s)}": a week ago, last year, recently, over the past decade): a summary is read at any time, so state the absolute date ("in March 2024") or leave it out')
                elif rule == 'datefmt':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": use one date format for this employer ({"Month D, YYYY" if loc == "us" else "D Month YYYY"})')
                elif rule == 'stat':
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": a highest or lowest reported figure says nothing by itself: give the typical figure or leave it out')
                elif rule in ('rs_repeat', 'rs_repeat_para', 'rs_place_review', 'rs_place_benefit', 'rs_place_headcount', 'rs_page_pointer', 'rs_identifier', 'rs_tagline', 'rs_place_jobad'):      # rules_dropped_style.py
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": ' + {'rs_repeat': 'states the same fact as another sentence of this employer\'s summaries (same figures, same source): say each fact once', 'rs_repeat_para': 'tells a fact another sentence of this employer\'s summaries already tells, in other words (same figures, same source): say each fact once', 'rs_place_review': 'an employee-review site\'s rating belongs in the quality of life summary, not the impact summary',
                                                                         'rs_place_benefit': 'a staff benefit belongs in the quality of life summary, not the impact summary', 'rs_place_headcount': 'a headcount belongs in the org health summary (it is stated there too), not the impact summary',
                                                                         'rs_page_pointer': 'only says that a page or section exists: state what the page says, or leave it out',
                                                                         'rs_identifier': 'a street address or registry number says nothing about the employer\'s work: leave it out', 'rs_place_jobad': 'a vacancy is recruitment information, not what the employer does: leave it out of the impact summary', 'rs_tagline': 'only quotes the employer\'s slogan or tagline (marketing copy, nothing a reader can check): state what it does, or leave it out'}[rule])
                elif 'unswept' not in rule and 'unjudged' not in rule:      # 2026-12-02: EVERY style finding refuses; a sentence not yet swept or judged is missing work, not a failure
                    problems.append(f'{f}: "{strip_cites(s)[:60]}": fails the step 4 style check "{rule}" (python/lean/style_rules.py): rewrite it so the rule no longer matches')
                break
    return problems


# ------------------------------------------------------------------ the audit (chunked, cached)
def _one(row):
    key, a, i, q, loc, _sl, nm, _sw = row
    f = findings({'org': a, 'impact': i, 'qol': q}, loc, sources_of(key), nm, key)
    return {r: [(x[0], x[1][:200]) + tuple(x[2:3]) if r in ('spelling', 'dup') else (x[0], x[1][:200]) for x in v] for r, v in f.items()}


_PM = {'sigs': None}


def _one_layered(row):
    """_one with the core and each rule module memoised row by row under their own code signatures (plugmemo.py; speed only, round 23): same findings as _one, an edit to one rule module recomputes only that module."""
    global _PLUG_SKIP
    import plugmemo as PM
    sg = _PM['sigs']
    if not sg:
        return _one(row)
    key, a, i, q, loc, _sl, nm, _sw = row
    d_plug, d_core = PM.row_digests(key, a, i, q, nm, _sl, loc, _sw)
    texts = {'org': a, 'impact': i, 'qol': q}
    src = {}

    def sources():
        if 'v' not in src:
            src['v'] = sources_of(key)
        return src['v']
    merged = []
    core = PM.get('core', sg['core'], d_core)
    if core is None:
        out = {}
        _PLUG_SKIP = True
        try:
            f = findings(texts, loc, sources(), nm, key)
        finally:
            _PLUG_SKIP = False
        core = [[r, list(x)] for r, v in f.items() for x in v]
        PM.put('core', sg['core'], d_core, core)
    merged += core
    for tag in PM.PLUGS:
        res = PM.get(tag, sg[tag], d_plug)
        if res is None:
            rec = []
            sents = {f_: L.split_sentences(texts.get(f_) or '') for f_, _c in FIELDS}
            ok = _plug_run(tag, sents, sources(), nm, lambda r, v: rec.append([r, list(v) if isinstance(v, tuple) else v]))
            res = rec
            if ok:
                PM.put(tag, sg[tag], d_plug, res)
        merged += res
    f = {}
    for r, v in merged:
        f.setdefault(r, []).append(v)
    return {r: [(x[0], x[1][:200]) + tuple(x[2:3]) if r in ('spelling', 'dup') else (x[0], x[1][:200]) for x in v] for r, v in f.items()}


def audit(examples=6, sample_n=None, seed=None):
    """sample_n: the golden gate's broad-rule pass (the owner, 2026-12-03): the same findings over a RANDOM sample of sample_n visible (not hidden) employers drawn with `seed`; same row function, same plug memos, own chunk memo (5 minutes)."""
    import chunkmemo as CM
    vis = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    fill = not _LOC      # speed only (2026-12-03): the locale of every employer used to be read by a SECOND full scan of scraped_employer_cache (_locales(): location_fallback sits behind the three wide summary columns, so the scan followed every overflow chain); the one scan below fills it too
    if fill:
        _web = {k: w for k, w in s.execute('SELECT employer_key, website FROM employer_context')}
    loc = _LOC
    sl = dict(L.connect().execute(f"SELECT key, {'octet_length' if __import__('sqlite3').sqlite_version_info >= (3, 43) else 'length'}(results) FROM sources").fetchall())      # the stored results' size stands in for their content in the chunk hash
    swfp = {}
    try:      # the sweep's verdicts and read-marks per employer stand in the chunk hash, so a new verdict or a re-read refreshes only its own chunk
        _ldb = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
        for _k, _c, _m in _ldb.execute('SELECT key, count(*), max(at) FROM negsweep_found GROUP BY key'):
            _k = _k[3:] if _k.startswith('p2|') else _k
            swfp[_k] = swfp.get(_k, '') + f'f{_c}.{_m}|'
        for _k, _c in _ldb.execute('SELECT key, count(*) FROM whatitdoes_log GROUP BY key'):
            swfp[_k] = swfp.get(_k, '') + f'w{_c}|'
        for _k, _c in (_ldb.execute('SELECT key, n FROM whatitdoes_attempts').fetchall() if _ldb.execute("SELECT 1 FROM sqlite_master WHERE name = 'whatitdoes_attempts'").fetchone() else []):      # the opening writers' attempts decide the 'tried twice' excuse
            swfp[_k] = swfp.get(_k, '') + f'w{_c}|'
        for _k, _c, _m in _ldb.execute('SELECT key, count(*), max(at) FROM fixsweep_found GROUP BY key'):
            swfp[_k] = swfp.get(_k, '') + f'x{_c}.{_m}|'
        for _k, _s, _d in _ldb.execute('SELECT key, sentence, does FROM opensweep_found'):
            swfp[_k] = swfp.get(_k, '') + f'o{__import__("zlib").crc32(_s.encode()) & 0xffffff}.{_d}|'
        for _k, _sh in _ldb.execute('SELECT key, sha FROM negsweep_done'):
            _k = _k[3:] if _k.startswith('p2|') else _k
            swfp[_k] = swfp.get(_k, '') + f'd{_sh}|'
        _ldb.close()
    except Exception:
        pass
    try:      # 2026-12-10: the opening rule's excuses (writers' attempts, blocked employers) belong to each employer's own fingerprint, so one writer claim re-checks one chunk, not all of them
        import opensweep as _OSx
        for _k in _OSx.tried_keys():
            swfp[_k] = swfp.get(_k, '') + 't|'
        for _k in json.loads((Path(__file__).resolve().parent / 'blocked_exempt.json').read_text()).get('keys', []):
            swfp[_k] = swfp.get(_k, '') + 'b|'
    except Exception:
        pass
    _scan = s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary, name, location_fallback FROM scraped_employer_cache' if fill else 'SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary, name, NULL FROM scraped_employer_cache')
    rows = []
    for k, a, i, q, nm, lf in _scan:
        if fill:
            _LOC[k] = locale_of(_web.get(k), lf)
        if k in vis and (a or i or q):
            rows.append((k, a or '', i or '', q or '', loc.get(k, 'us'), sl.get(k, 0), nm or '', swfp.get(k, '')))
    s.close()
    if sample_n:
        import random as _rnd
        import handreview as _HR
        _ok = set(_HR.visible())
        _pool = [r for r in rows if r[0] in _ok]
        rows = _rnd.Random(seed).sample(_pool, min(int(sample_n), len(_pool)))
    try:      # round 23 (speed only): the core and each rule module are memoised row by row under their own code signatures (plugmemo.py), so an edit to one rule module recomputes only that module's findings
        import plugmemo as _PMM
        _PM['sigs'] = _PMM.sigs() if os.environ.get('STYLE_LAYERED') != '0' else None
        if _PM['sigs']:
            _PMM.prune(_PM['sigs'])
    except Exception:
        _PM['sigs'] = None
    rbd = _rb_digest()      # speed only: once per audit, not a stat of the rule book for each of 29,000 rows
    res, st = CM.run('style_rules_sample' if sample_n else 'style_rules', rows, _one_layered, lambda r: rbd + '|' + '|'.join(str(x) for x in r[1:]), lambda x: not x, max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], use_epoch=False, ttl=(300 if sample_n else CM.TTL), reach=(__file__, ['_one', '_one_layered'], 'style_rules'))      # speed only (optimize go green, 2026-12-03): the code key is what _one reaches in this file and the rule modules (codesig.deep), so an edit to the pull / fix functions or a selftest no longer re-audits every employer; review_dates.py is covered by what the row function reaches there too (date_rules2's RD alias is bound by its own import, so RD.attr resolves; codesig styletest proves the key follows it)
    rules = {}
    for row, f in zip(rows, res):
        for rule, items in f.items():
            e = rules.setdefault(rule, {'employers': 0, 'sentences': 0, 'examples': [], 'keys': []})
            e['employers'] += 1
            e['sentences'] += len(items)
            e['keys'].append(row[0])
            if len(e['examples']) < examples:
                e['examples'].append(f'{row[0]}: [{items[0][0]}] {items[0][1][:150]}' + (f' ({", ".join(items[0][2])})' if rule == 'spelling' and len(items[0]) > 2 else ''))
    # 'pullable' (optimize go green, 2026-12-02): how many rules with findings the pull can act on (it skips UNPULLED); with none, pull() has no keys, so go green does not call it
    import rule_status as _RSa
    _RSa.note_seen(list(rules))      # an unregistered finding name becomes a CANDIDATE row (it is reported, never pulled, until golden.py rule-accept)
    return {'employers': len(rows), 'seed': seed, 'sampleKeys': ([r[0] for r in rows] if sample_n else None), 'rules': rules, 'chunks': st, 'pullable': sum(1 for rule in rules if rule not in UNPULLED), 'candidateRules': sorted(r for r in rules if not _RSa.accepted(r))}


# ------------------------------------------------------------------ the automatic fixes (no agents)
def _write(s, d, key, field, text):
    col, lcol = {'org': ('ai_summary', 'org_summary'), 'impact': ('ai_impact_summary', 'impact_summary'), 'qol': ('employee_qol_summary', 'qol_summary')}[field]
    import time as _t
    for _try in range(8):      # 2026-11-26: the sweep pools write lean.sqlite all day; a locked database is waited out, never a crash of the whole pull
        try:
            s.execute(f'UPDATE scraped_employer_cache SET {col} = ? WHERE employer_key = ?', (text, key))
            s.commit()
            d.execute(f'UPDATE answers SET {lcol} = ? WHERE key = ?', (text, key))
            d.commit()
            return
        except sqlite3.OperationalError as e:
            if 'locked' not in str(e) or _try == 7:
                raise
            _t.sleep(4 + 3 * _try)


def _texts(s, key):
    r = s.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
    return {'org': r[0] or '', 'impact': r[1] or '', 'qol': r[2] or ''} if r else None


def _reviews_of(sentence):
    m = re.search(r'from (?:about )?(\d[\d,]*)\s*(?:US |UK )?reviews', sentence)
    return int(m.group(1).replace(',', '')) if m else 0


SAMEMATTER_COVERAGE_GUARD = False      # the owner, 2026-12-03: a drop for a rule violation is forced through even when it opens a step 6 coverage gap (the gap is the next step's work)
SAMEMATTER_PULL = True      # enabled 2026-12-03 (the owner accepted the rule: golden entries retired where the rule was right; a rule violation is dropped, forced through)


def FLEET_RULES():
    """Accepted rule ids of the step 5 fleet's modules (their RULES tuples)."""
    out = []
    for m in ["rules_fleet_dangle","rules_fleet_conflict","rules_fleet_host","rules_fleet_stale","rules_fleet_garble"]:
        try:
            out += list(__import__(m).RULES)
        except Exception:
            pass
    return tuple(out)


def drop_list(f):
    """[(field, sentence)] to DROP for one employer's findings (no agent can improve them better than removing them). Where several sentences make the same claim, the best one is KEPT:
    headcount - the sentence with the latest year (else the first); founded - the first; rating - per site, the one from the most reviews (else the first)."""
    import rule_status as _RS
    f = _RS.keep_accepted(f)      # the owner, 2026-12-03: the pull acts only on ACCEPTED rules (rule_status.py); a candidate's findings are reported, never dropped
    drop = []
    drop += [(x[0], x[1]) for x in f.get('serious_unattributed', []) if not x[2]]
    drop += [(x[0], x[1]) for x in f.get('legal_conclusion', []) if not x[2]]
    for rule in (('samematter',) if SAMEMATTER_PULL else ()) + ('entity_other_org', 'entity_place_differs', 'entity_warn_place', 'entity_self_separate', 'listingsrc', 'hand_recall', 'hand_anotherlisting', 'hand_stitched', 'hand_ago', 'hand_departure_paid', 'hand_doubled', 'hand_demand', 'hand_verbless', 'hand_twoitems', 'hand_datedshape', 'hand_verdict', 'dupsettle', 'fatal_unsupported', 'adverse_cause', 'audit_garble', 'unnamedsrc', 'civil_charges', 'mistranslated', 'dup', 'dupcontent', 'wrong_entity', 'conflict_samesource', 'figure_undated', 'latin', 'stat', 'scale', 'undated_event', 'year_unsupported', 'relative_time', 'relative_date', 'ellipsis', 'zerostat', 'dangling', 'dupclaim', 'thatyear', 'figure_unsupported'):
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    for rule in FLEET_RULES():      # 2026-12-04: the step 5 fleet's accepted rules (rules_fleet_*.py: keep_accepted above filters the candidates)
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    for rule in ('ownsite_dir', 'ownpage_dir'):      # 2026-12-04: accepted rules whose pull was never wired (a job board or directory called the employer's own page: no template names the right source, the sentence is dropped)
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    for rule in ('undated_claim_wrong', 'undated_pagedate', 'undated_pagedate_corr', 'undated_and_dated', 'date_malformed'):      # 2026-12-12: undated_pagedate_corr added (owner: forced through); 2026-12-03 date rules (date_rules2.py: what the template could not fix is dropped); the rule: an "undated" label over a page that states its own date, which the template could not fix, is dropped
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    for rule in ('badsrc', 'trackerunlabelled', 'splitsrc', 'splitfact', 'layoff_count_conflict'):      # the source of the claim is wrong (source_rules.py), a detail sits in another cited page, or an approximate count is contradicted by an exact one (detail_rules2.py): no template can fix them
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    for rule in ('dt_former_role', 'dt_split_year', 'dt_ended_unsupported', 'dt_ongoing_unsupported', 'dt_inference_tail'):      # rules_dropped_detail.py: a detail the cited page does not hold; no template can supply it, so the sentence is dropped (tool dropdead)
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    for rule in ('src_namedbad', 'src_poorhost', 'src_lawfirm_ad') + tuple(__import__('rules_dropped_src').RULES) + tuple(__import__('rules_dropped_entity').RULES):      # the last six: rules_dropped_src.py (error-queue rules)      # source_rules2.py (src_multihost is NOT pulled: about 75% precision, 2 of 4 non-failing live hits were passed by every reviewer; it is only a finding and a submission refusal): the source is wrong for the claim; no template can name the right one
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    for rule in ('ft_figure_unsupported', 'ft_age_person', 'ft_lawfirm_host'):      # rules_dropped_fact.py: a figure no cited page holds, a private person's exact age; no template can fix them, the sentence is dropped (tool dropdead)
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    for rule in ('rs_repeat', 'rs_repeat_para', 'rs_place_review', 'rs_place_benefit', 'rs_place_headcount', 'rs_page_pointer', 'rs_identifier', 'rs_tagline', 'rs_place_jobad'):      # rules_dropped_style.py (error-queue rules, errsweep style kinds): a repeat of another sentence, a review rating / staff benefit / headcount in the impact summary, a page-pointer sentence; no template fixes them, the sentence is dropped (tool dropdead)
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    for rule in ('dup_figure_topic', 'dup_quantity_conflict'):      # rules_dropped_dups.py: the later near-duplicate fact (keep_accepted above filters these until the rule is accepted)
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    for rule in ('rt_now_adverb', 'rt_this_period', 'rt_recent_noun', 'rt_plan_undated'):      # rules_dropped_reltime.py: relative-time wording (keep_accepted above filters the candidates)
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    for rule in ('sw_fragment', 'sw_stale_progressive', 'sw_cite_garble', 'frag_noverb'):      # rules_dropped_sweeps.py (error-queue rules): a fragment, a stale progressive / future claim, garbled citation markers; no template can fix them, the sentence is dropped (tool dropdead)
        drop += [(x[0], x[1]) for x in f.get(rule, [])]
    hc = list(dict.fromkeys((x[0], x[1]) for x in f.get('headcount', [])))
    if len(hc) == 1:      # one sentence that states two conflicting counts (often two different organisations): no template can pick one, so it goes
        drop += hc
    if len(hc) > 1:
        best = max(range(len(hc)), key=lambda i: (max([int(y) for y in YEAR.findall(hc[i][1])] or [0]), -i))
        drop += [x for i, x in enumerate(hc) if i != best]
    fo = list(dict.fromkeys((x[0], x[1]) for x in f.get('founded', [])))
    drop += fo if len(fo) == 1 else fo[1:]      # one sentence holding two founding years: no template picks one
    rs = list(dict.fromkeys((x[0], x[1]) for x in f.get('rating', [])))
    for site in SITES:
        grp = [x for x in rs if site.lower() in x[1].lower()]
        if len(grp) > 1:
            best = max(range(len(grp)), key=lambda i: (_reviews_of(grp[i][1]), -i))
            drop += [x for i, x in enumerate(grp) if i != best]
    return list(dict.fromkeys(drop))


def pull(budget_s=900, apply=True, only=None, r=None):
    """The go green step 5 pull (the owner, 2026-11-20: where no automatic rewrite is possible the offending sentences are DROPPED by the new tests): 1) an employer that mixes spelling standards or date formats is
    rewritten to its own standard (tool respell: the same words, vetted, never an agent); 2) a review or a negative finding with no date gets its marker (tool redate: ', updated Month YYYY' from the page's own text,
    else 'on an undated page' / 'in an undated source'); 3) every other finding is removed by dropping the sentence (vet.autodrop_dead: tool dropdead, which no other rule can refuse, as the people-names pull).
    4) a source-first or otherwise clumsy sentence that a safe template can rewrite is rewritten (tool restyle). Returns {respelled, marked, restyled, employersWithDrops, dropped}."""
    import time
    import vet
    t0 = time.time()
    if r is None:      # speed only (2026-12-03): `audit-pull` hands in the audit it has just made instead of auditing a second time
        r = audit()
    c_only = ('srcfirst', 'samepage', 'pronoun_first', 'identity_order', 'longsplit', 'citefix', 'andthat', 'danglingconj', 'fragment')      # the group C rewrites are the most numerous: the dated, spelling and consistency findings go FIRST
    first = {k for rule, v in r['rules'].items() if rule not in c_only and rule not in UNPULLED for k in v['keys']}
    keys = sorted({k for rule, v in r['rules'].items() if rule not in UNPULLED for k in v['keys']}, key=lambda k: (k not in first, k))      # 'negative_unswept' is for a sweep pool to clear, never for the pull
    if only:      # a pilot on named employers only (--keys a~b,c)
        keys = [k for k in keys if k in only]
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    d = sqlite3.connect(str(L.DB), timeout=120)
    loc = _locales()
    respelled = marked = restyled = tidied = held_cov = 0
    plan = {}
    _why = {}
    for key in keys:
        if time.time() - t0 > budget_s * 0.6:      # 60% of the budget for the rewrites, 40% for the drops: a call must END inside the client's 15 minutes (dbclient timeout 900 s) or its result is lost
            break
        cur = _texts(sdb, key)
        if not cur:
            continue
        lc = loc.get(key, 'us')
        src = sources_of(key)
        nm = _name_of(key)
        f = findings(cur, lc, src, nm, key)
        if apply and 'typography' in f:
            ups = {fld: tidy(t) for fld, t in cur.items() if tidy(t) != t}
            if ups and not vet.handled(key, dict(ups), 'tidy', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                tidied += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and ('spelling' in f or 'datefmt' in f):
            new = {fld: (fix_date_formats(respell(t, lc) if 'spelling' in f else t, lc) if 'datefmt' in f else respell(t, lc)) for fld, t in cur.items()}
            ups = {fld: new[fld] for fld in cur if new[fld] != cur[fld]}
            if ups and not vet.handled(key, dict(ups), 'respell', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                respelled += 1
                cur = new
                f = findings(cur, lc, src, nm, key)
        if apply and ('review_undated' in f or 'negative_undated' in f):
            ups = {}
            for rule in ('review_undated', 'negative_undated'):
                for fld, sent in dict.fromkeys((x[0], x[1]) for x in f.get(rule, [])):
                    m2 = mark_sentence(sent, rule, src)
                    if m2:
                        base = ups.get(fld, cur[fld])
                        if base.count(sent) == 1:
                            ups[fld] = base.replace(sent, m2)
            if ups and not vet.handled(key, dict(ups), 'redate', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                marked += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and ('undated_pagedate' in f or 'undated_pagedate_corr' in f):      # 2026-12-03 (date_rules2): "undated" over a news page with a stored page date -> ", in a source dated Month YYYY" (tool redate); 2026-12-12 also the corroborated non-event form
            import date_rules2 as DR2
            ups = {}
            for fld, sent in dict.fromkeys((x[0], x[1]) for r_ in ('undated_pagedate', 'undated_pagedate_corr') for x in f.get(r_, [])):
                nums = {int(x) for g in L.CITATION.findall(sent) for x in re.findall(r'\d+', g)}
                m2 = DR2.fix_undated_pagedate(sent, [src[n] for n in nums if n in src], RD, _UNDATED_PHRASE)
                base = ups.get(fld, cur[fld])
                if m2 and base.count(sent) == 1:
                    ups[fld] = base.replace(sent, m2)
            if ups and not vet.handled(key, dict(ups), 'redate', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                marked += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and 'undated_claim_wrong' in f:      # 2026-12-03: "undated" over a cited page that carries a page date -> ", in a source dated Month YYYY" (tool redate)
            ups = {}
            for fld, sent in dict.fromkeys((x[0], x[1]) for x in f.get('undated_claim_wrong', [])):
                nums = {int(x) for g in L.CITATION.findall(sent) for x in re.findall(r'\d+', g)}
                m2 = fix_undated_claim(sent, [src[n] for n in nums if n in src])
                base = ups.get(fld, cur[fld])
                if m2 and base.count(sent) == 1:
                    ups[fld] = base.replace(sent, m2)
            if ups and not vet.handled(key, dict(ups), 'redate', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                marked += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and ('personal_detail' in f or 'stale_tense' in f):      # the stored Haiku rewrite replaces the sentence (generalized details; past tense), vetted like every in-place edit
            ups = {}
            for rule in ('personal_detail', 'stale_tense'):
                for fld, sent, rw in dict.fromkeys((x[0], x[1], x[2]) for x in f.get(rule, [])):
                    base = ups.get(fld, cur[fld])
                    if rw and base.count(sent) == 1:
                        ups[fld] = base.replace(sent, rw)
            if ups and not vet.handled(key, dict(ups), 'fixsweep', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                restyled += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and 'repeatsrc' in f:
            ups = {fld: repeat_attribution_fix(t, fld)[0] for fld, t in cur.items()}
            ups = {fld: t for fld, t in ups.items() if t != cur[fld]}
            if ups and not vet.handled(key, dict(ups), 'restyle', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                restyled += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and 'serious_unattributed' in f:
            ups = {}
            for fld, sent, lab in dict.fromkeys((x[0], x[1], x[2]) for x in f.get('serious_unattributed', [])):
                m2 = fix_serious(sent, lab) if lab else None
                base = ups.get(fld, cur[fld])
                if m2 and base.count(sent) == 1:
                    ups[fld] = base.replace(sent, m2)
            if ups and not vet.handled(key, dict(ups), 'redate', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                marked += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and 'generic_source' in f:
            ups = {}
            for fld, sent, lab in dict.fromkeys((x[0], x[1], x[2]) for x in f.get('generic_source', [])):
                m2 = fix_generic_source(sent, lab)
                base = ups.get(fld, cur[fld])
                if m2 and base.count(sent) == 1:
                    ups[fld] = base.replace(sent, m2)
            if ups and not vet.handled(key, dict(ups), 'redate', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                marked += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and 'legal_conclusion' in f:
            ups = {}
            for fld, sent, lab in dict.fromkeys((x[0], x[1], x[2]) for x in f.get('legal_conclusion', [])):
                m2 = fix_serious(sent, lab) if lab else None
                base = ups.get(fld, cur[fld])
                if m2 and base.count(sent) == 1:
                    ups[fld] = base.replace(sent, m2)
            if ups and not vet.handled(key, dict(ups), 'redate', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                marked += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and 'allege_word' in f:
            ups = {}
            for fld, sent, _x in dict.fromkeys((x[0], x[1], x[2]) for x in f.get('allege_word', [])):
                base = ups.get(fld, cur[fld])
                if base.count(sent) == 1:
                    ups[fld] = base.replace(sent, unallege(sent))
            if ups and not vet.handled(key, dict(ups), 'redate', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                marked += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and 'hostarticle' in f:
            ups = {}
            for fld, sent, _x in dict.fromkeys((x[0], x[1], x[2]) for x in f.get('hostarticle', [])):
                base = ups.get(fld, cur[fld])
                if base.count(sent) == 1:
                    ups[fld] = base.replace(sent, fix_hostart(sent))
            if ups and not vet.handled(key, dict(ups), 'redate', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                marked += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and 'ownsite' in f:
            ups = {}
            for fld, sent, host in dict.fromkeys((x[0], x[1], x[2]) for x in f.get('ownsite', [])):
                base = ups.get(fld, cur[fld])
                if base.count(sent) == 1:
                    ups[fld] = base.replace(sent, fix_ownsite(sent, host))
            if ups and not vet.handled(key, dict(ups), 'redate', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                marked += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and 'ratingsrc' in f:
            ups = {}
            for fld, sent, ysite in dict.fromkeys((x[0], x[1], x[2]) for x in f.get('ratingsrc', [])):
                m2 = fix_ratingsrc(sent, ysite)
                base = ups.get(fld, cur[fld])
                if m2 and base.count(sent) == 1:
                    ups[fld] = base.replace(sent, m2)
            if ups and not vet.handled(key, dict(ups), 'redate', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                marked += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        if apply and 'relative_date' in f:      # 2026-12-03: the relative-date word or phrase is REMOVED where that is safe (relative_date_fix: removal only, tool restyle); the rest is dropped below
            ups = {}
            for fld, sent in dict.fromkeys((x[0], x[1]) for x in f.get('relative_date', [])):
                nw = relative_date_fix(sent)
                base = ups.get(fld, cur[fld])
                if nw and base.count(sent) == 1:
                    ups[fld] = base.replace(sent, nw)
            if ups and not vet.handled(key, dict(ups), 'restyle', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                restyled += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        _c_kinds = ('srcfirst','samepage', 'pronoun_first', 'identity_order', 'longsplit', 'citefix', 'andthat', 'danglingconj', 'fragment', 'puffery')
        _tried_c = bool(apply and any(k in f for k in _c_kinds))
        if apply and any(k in f for k in _c_kinds):
            nm2 = '' if re.search(r'[|,]', nm or '') else (nm or '')
            ups = {}
            for fld in cur:
                t2, ch = restyle_text(cur[fld], nm2, fld)
                if ch and t2 != cur[fld]:
                    ups[fld] = t2
            if ups and not vet.handled(key, dict(ups), 'restyle', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                restyled += 1
                cur = {**cur, **ups}
                f = findings(cur, lc, src, nm, key)
        drops = drop_list(f)
        _sm = [(x[0], x[1]) for x in f.get('samematter', [])] if (SAMEMATTER_PULL and SAMEMATTER_COVERAGE_GUARD) else []
        if _sm:      # the same matter told twice (matter_rules.py): a drop that would open a step 6 coverage gap is refused (the pull bypasses vetting, so the guard is here)
            import matter_rules as MR
            _ok, _no, _sw = MR.coverage_safe(key, cur, nm, _sm, {x[1]: x[2] for x in f.get('samematter', [])})
            if _no or _sw:
                drops = [x for x in drops if x not in set(_no) and x not in set(_sw)] + [x for x in _ok if x not in drops]
                held_cov += len(_no)
        if _tried_c:      # the owner's rule (2026-11-20): where no automatic rewrite is possible the sentence is DROPPED; a sentence the rewrite was tried on and that still stands (refused by vetting, or no template fits) goes now
            for _kk in ('srcfirst', 'samepage', 'pronoun_first', 'longsplit', 'danglingconj', 'fragment', 'andthat', 'puffery'):
                drops += [(x[0], x[1]) for x in f.get(_kk, [])]
            drops = list(dict.fromkeys(drops))
        if drops:
            plan[key] = [(fld, sent, ['dead']) for fld, sent in drops]
            _ds = set(drops)      # the error queue (vet.dropped_sentences): the rule that found each dropped sentence
            _why[key] = {}
            for _rule, _its in f.items():
                for _x in _its:
                    if isinstance(_x, (tuple, list)) and len(_x) >= 2 and (_x[0], _x[1]) in _ds:
                        _why[key].setdefault((_x[0], _x[1]), (_rule, ""))
    dropped = vet.autodrop_dead(plan, 1_000_000, sdb, max(60, budget_s - (time.time() - t0)), "style_rules.pull", _why) if (plan and apply) else 0
    sdb.close()
    d.close()
    return {'tidied': tidied, 'respelled': respelled, 'marked': marked, 'restyled': restyled, 'employersWithDrops': len(plan), 'dropped': dropped, 'applied': apply, 'samematterHeldCoverage': held_cov}


def matter_selftest():
    """Unit proof of the same-matter rule (matter_rules.py), for the step 4 guard registry."""
    import matter_rules
    return matter_rules.selftest()


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        r = audit()
        if '--json' in a:
            print(json.dumps(r))
        else:
            print(json.dumps({'employers': r['employers'], 'rules': {k: {x: v[x] for x in ('employers', 'sentences', 'examples')} for k, v in r['rules'].items()}, 'chunks': r['chunks']}, indent=1))
    elif a[:1] == ['hits'] and len(a) > 1:      # 2026-12-04 (read-only helper for the strict hit read of a new rule): every live hit of one finding, `hits RULE [N]`
        _r = audit(examples=int(a[2]) if len(a) > 2 else 60)
        for _x in (_r['rules'].get(a[1]) or {}).get('examples', []):
            print(_x)
    elif a[:1] == ['audit-pull']:      # speed only (2026-12-03): go green's "audit, pull when findings are pullable, audit again" in ONE call; the second audit runs only when the pull changed something (else it would read the same text)
        r = audit()
        pulled = 0
        if sum(v['employers'] for v in r.get('rules', {}).values()) > 0 and r.get('pullable') != 0:
            try:
                pr = pull(900, '--dry' not in a, None, r)
                pulled = sum(int(pr.get(x) or 0) for x in ('tidied', 'respelled', 'marked', 'restyled', 'dropped'))
            except Exception:
                pulled = 1      # a failed pull may have written part of its work: audit again, as the two-call form did
            if pulled:
                r = audit()
        r['pulled'] = pulled
        print(json.dumps(r))
    elif a[:1] == ['reldate-selftest']:
        print(json.dumps(relative_date_selftest()))
    elif a[:1] == ['reldate-dry']:      # read-only dry run of relative_date_fix over every stored summary: counts and samples, nothing written
        _s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        _n = _fix = 0
        _emps, _ex = set(), []
        for _k, *_ts in _s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
            for _t in _ts:
                for _sent in L.split_sentences(_t or ''):
                    if relative_date_phrase(_sent):
                        _n += 1
                        _emps.add(_k)
                        _nw = relative_date_fix(_sent)
                        if _nw:
                            _fix += 1
                            _ex.append((relative_date_phrase(_sent), _sent, _nw))
        import random as _rnd
        _rnd.Random(7).shuffle(_ex)
        print(json.dumps({'flagged': _n, 'employers': len(_emps), 'rewritten': _fix, 'dropped': _n - _fix, 'samples': _ex[:int(a[1]) if len(a) > 1 else 25]}, indent=1))
    elif a[:1] == ['test']:
        key = a[1].replace('~', ' ')
        s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        r = s.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        src = sources_of(key)
        nm0 = _name_of(key)
        f = findings({'org': r[0], 'impact': r[1], 'qol': r[2]}, locale_for(key), src, nm0)
        rs = [{'kind': k, 'was': o[:170], 'becomes': n_[:210]} for fld, t in (('org', r[0]), ('impact', r[1]), ('qol', r[2])) for k, o, n_ in restyle_text(t, '' if re.search(r'[|,]', nm0) else nm0, fld)[1]][:6]
        marks = [{'was': x[1][:150], 'becomes': (mark_sentence(x[1], rule, src) or '')[:190]} for rule in ('review_undated', 'negative_undated') for x in f.get(rule, [])][:6]
        print(json.dumps({'locale': locale_for(key), 'findings': {k: [list(x[:2]) for x in v][:3] for k, v in f.items()}, 'markerPreview': marks, 'restylePreview': rs}, indent=1))
    elif a[:1] == ['tidydiff']:      # read-only: what tidy would change in one employer's summaries (KEY~WITH~TILDES)
        _k = a[1].replace('~', ' ')
        _s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        _r = _s.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (_k,)).fetchone()
        import difflib as _dl
        for _f, _t in zip(('org', 'impact', 'qol'), _r):
            if _t and tidy(_t) != _t:
                _m = _dl.SequenceMatcher(None, _t, tidy(_t))
                print(_f, [(_t[max(0, i1 - 25):i2 + 25], tidy(_t)[max(0, j1 - 25):j2 + 25]) for tag, i1, i2, j1, j2 in _m.get_opcodes() if tag != 'equal'][:4])
    elif a[:1] == ['respell-keys']:      # respell-keys KEY~A,KEY~B: respells every summary of the named employers to their own standard (the same vetted tool respell as the pull) although no spelling finding fires yet: a UK word in a US employer's summaries is dormant until a US marker word is added, and then it blocks that submission
        import vet
        sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
        sdb.execute('PRAGMA busy_timeout=120000')
        d = sqlite3.connect(str(L.DB), timeout=120)
        loc = _locales()
        n_done = 0
        for key in [x.replace('~', ' ') for x in a[1].split(',')]:
            cur = _texts(sdb, key)
            if not cur:
                continue
            lc = loc.get(key, 'us')
            new = {fld: respell(t, lc) for fld, t in cur.items()}
            ups = {fld: new[fld] for fld in cur if new[fld] != cur[fld]}
            if ups and not vet.handled(key, dict(ups), 'respell', sdb):
                for fld, t in ups.items():
                    _write(sdb, d, key, fld, t)
                n_done += 1
        print(json.dumps({'respelled': n_done}))
    elif a[:1] == ['fixtest']:      # debugging aid (2026-11-26): the personal / stale / entity findings of one employer and what vetting says about applying their rewrites
        import vet as _vt
        key = a[1].replace('~', ' ')
        sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
        cur = _texts(sdb, key)
        f = findings(cur, _locales().get(key, 'us'), sources_of(key), _name_of(key), key)
        out = {r: [(x[0], x[1][:90], (x[2][:90] if len(x) > 2 and isinstance(x[2], str) else '')) for x in f.get(r, [])] for r in ('personal_detail', 'stale_tense', 'wrong_entity', 'fix_unjudged')}
        ups = {}
        for rule in ('personal_detail', 'stale_tense'):
            for fld, sent, rw in dict.fromkeys((x[0], x[1], x[2]) for x in f.get(rule, [])):
                base = ups.get(fld, cur[fld])
                if rw and base.count(sent) == 1:
                    ups[fld] = base.replace(sent, rw)
        out['ups'] = {k: len(v) for k, v in ups.items()}
        if ups:
            import io
            from contextlib import redirect_stdout
            out['vet_problems'] = _vt.admit(key, dict(ups), 'fixsweep', sdb)
            out['handled'] = _vt.handled(key, dict(ups), 'fixsweep', sdb)
        print(json.dumps(out, default=str)[:3000])
    elif a[:1] == ['pull']:      # go green step 5 runs this when an audit finds anything; --dry shows what it would do
        only = set(x.replace('~', ' ') for x in a[a.index('--keys') + 1].split(',')) if '--keys' in a else None
        budget = int(a[a.index('--budget') + 1]) if '--budget' in a else 900
        print(json.dumps(pull(budget, '--dry' not in a, only)))
    else:
        print(__doc__)
