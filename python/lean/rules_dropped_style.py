"""Step 4 rules from the error queue, the errsweep STYLE kinds (marketing_language, unhelpful_filler, wrong_summary_placement, repeated_*, stat_without_context, contradiction,
unsupported_superlative, unexplained_jargon ...). One narrow rule per recurring shape; each is a pure function of one sentence (and its cited stored sources where noted). style_rules.findings calls
findings() through the plug tag 'rdstyle'; the pull drops a flagged sentence (tool dropdead).
`fails OUT.json [KINDPREFIX]` / `eval FILE RULE` / `selftest`: read-only helpers (python/lean/dbc.sh py lean/rules_dropped_style.py ...)."""
import json
import re
import sqlite3
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ('rs_repeat', 'rs_place_review', 'rs_place_benefit', 'rs_place_headcount', 'rs_page_pointer', 'rs_identifier', 'rs_tagline', 'rs_place_jobad', 'rs_repeat_para')
CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
_STOP = set('according the that with from this have been their page website company says which also its and for are was were has had not but they them his her our can will into over such than more most other some any these those who whom whose what when where while about under between during within without through after before above below against among both each few many much only own same very'.split())
_FIG = re.compile(r'\d[\d,.]*\d|\d')
_NOEV = 'Not enough evidence was available'


def _cw(s):
    return {w for w in re.sub(r'[^a-z0-9% ]', ' ', CITE.sub(' ', s).lower()).split() if len(w) > 2 and w not in _STOP}


# speed (2026-12-04, go green step 1: a whatitdoes filing used 5.9 CPU seconds): the pure per-word / per-sentence helpers below are memoised. repeat_pairs / para_pairs compare every sentence pair, and each
# comparison recomputed both sentences' word sets (692,000 _stem calls for 15 filed lines: over half of the vetting's CPU). Same results, as frozensets (never mutated).
@lru_cache(maxsize=20000)
def _cites(s):
    return frozenset(x for g in CITE.findall(s) for x in re.findall(r'\d+', g))


@lru_cache(maxsize=20000)
def _figs(s):
    return frozenset(x.replace(',', '').rstrip('.') for x in _FIG.findall(CITE.sub(' ', s)))


# 1. the same fact twice (narrowed 2026-12-03, after an independent read of 30 drops found 4 that lost information): a sentence is flagged ONLY when it adds NOTHING to another sentence of the same employer (any fields):
#    every content word (stemmed; stopwords and cite markers out) of the flagged one is in the kept one, every figure and every capitalised name too, every hedge / qualifier word (probable, alleged, own, mid-size,
#    approximately, only, at least, not ...) too, the kept one has at least as many content words (on an exact tie the later one is flagged), and it cites every source the flagged one cites. Mutual paraphrases that each
#    carry something the other lacks are NOT flagged (writers / Haiku decide). Source: errsweep repeated_* kinds.
_QUAL = set('probable probably alleged allegedly reportedly reported apparently approximately about around roughly nearly almost over under only at least most some several own mid-size midsize mid small large major minor possible possibly likely unlikely suspected suspect claimed claims claim not no never none without but however although though except unless first last largest smallest second third new former previous formerly currently now once twice per each every all both either neither than less fewer more'.split())


@lru_cache(maxsize=100000)
def _stem(w):
    for suf, rep in (('ies', 'y'), ('ing', ''), ('ed', ''), ('es', ''), ('s', '')):
        if len(w) > len(suf) + 3 and w.endswith(suf) and not w.endswith('ss'):
            return w[:-len(suf)] + rep
    return w


def _toks(s):
    return re.findall(r"[a-z0-9%][a-z0-9%'-]*", CITE.sub(' ', s).lower().replace('’', "'"))


@lru_cache(maxsize=20000)
def _cws(s):
    return frozenset(_stem(w.replace("'s", '')) for w in _toks(s) if len(w) > 2 and w not in _STOP)


@lru_cache(maxsize=20000)
def _caps(s):
    t = re.findall(r"[A-Za-z0-9][\w'&.-]*", CITE.sub(' ', s))
    return frozenset(_stem(w.lower().replace("'s", '')) for i, w in enumerate(t) if w[0].isupper() and (i or any(c.isupper() for c in w[1:])) and w.lower() not in _STOP)


@lru_cache(maxsize=20000)
def _qual(s):
    return frozenset(w for w in _toks(s) if w in _QUAL)


def adds_nothing(d, k):
    """True when sentence d states nothing that sentence k does not (the rule above); d and k are two different sentences."""
    wd, wk = _cws(d), _cws(k)
    if len(wd) < 4 or not wd <= wk or len(wk) < len(wd):
        return False
    cd = _cites(d)
    return bool(cd) and cd <= _cites(k) and _figs(d) <= _figs(k) and _caps(d) <= _caps(k) and _qual(d) <= _qual(k)


_PRON = re.compile(r"^\s*(?:it|its|they|their|this|these|he|she|his|her|the (?:company|firm|organi[sz]ation|employer|agency|hospital|school|university|city|charity)'s?)\b", re.I)


def _opener(s, others):
    """True when s is the first sentence of the IMPACT summary (its employer-naming opening): never dropped as a repeat (2026-12-03, independent read: 14 of 15 live hits real, the false one removed the opening)."""
    return bool(others) and others[0] == s


def repeat_pairs(sents):
    items = [(f, s) for f in ('org', 'impact', 'qol') for s in sents.get(f, []) if CITE.search(s) and not s.strip().startswith(_NOEV)]
    out, gone = [], set()
    imp = [x for x in sents.get('impact', [])]
    for i, d in enumerate(items):
        if d[1] in gone:
            continue
        if d[0] == 'impact' and _opener(d[1], imp):
            continue
        for j, k in enumerate(items):
            if j == i or k[1] in gone or k[1] == d[1] or not adds_nothing(d[1], k[1]):
                continue
            if _PRON.match(k[1]) and not _PRON.match(d[1]):      # the kept twin opens with a pronoun: the dropped one is the only sentence naming the employer
                continue
            if len(_cws(k[1])) > len(_cws(d[1])) or _cws(k[1]) != _cws(d[1]) or j < i:      # an exact tie: the later one goes
                gone.add(d[1])
                out.append((d[0], d[1], k[0]))
                break
    return out


# 1b. the same fact told again in other words (rs_repeat_para, candidate 2026-12-04, resubmission audit: 97 earlier rs_repeat drops that the exact-subset rule above no longer refuses because the twin names the employer as
#     "the company" / "it", words the fact differently, or adds a day to a month). A sentence is flagged only when ALL hold against another sentence k of the same employer: at least 4 content stems after the attribution words
#     (according to / report / page / release / says ...), the employer's own name tokens and cite markers are left out; at least 80% of them (at most 2 missing) are in k; every figure of d is in k (decimals and commas tolerated:
#     797.9 vs 797.95); every capitalised name of d that is not in the employer's name or an attribution tail is in k; no hedge / qualifier word of d is missing in k; d cites only sources k cites; k is at least as long;
#     an exact tie goes to the later one; never the impact opener; never when k opens with a pronoun and d does not.
_ATTRW = set('according report reports reported release page pages article articles website site sites news item says said states stated press announcement listing record records document published source own dated newswire journal blog post posts entry profile statement filing filings'.split())
_MONTHS = set('january february march april may june july august september october november december'.split())
_ATTR_TAIL = re.compile(r",?\s*\b(?:according to|as (?:an? |the )?[\w\x27 .&-]{0,60}?(?:reports?|says|states|records|lists)\b|(?:its|the (?:company|firm|school|city|county|hospital|district)'?s?) [\w\x27 -]{0,40}?(?:says|states|reports))\b.*$", re.I)


@lru_cache(maxsize=20000)
def _statement(s):
    return _ATTR_TAIL.sub('', CITE.sub(' ', s).strip().rstrip('.').strip())


def _pcws(s, nm):
    return {w for w in _cws(s) if w not in _ATTRW and w not in nm}      # a new set from the memoised words


def _fig_ok(fd, fk):
    def n(x):
        return re.sub(r'\D', '', x.replace(',', '').split('.')[0]) if len(x) > 4 else x
    for a in fd:
        if a in fk or any(b.startswith(a) or a.startswith(b) for b in fk if len(a) >= 3 and len(b) >= 3):
            continue
        return False
    return True


@lru_cache(maxsize=20000)
def _caps_all(s):
    return frozenset(_stem(w.lower().replace("'s", '')) for w in re.findall(r"[A-Za-z0-9][\w'&.-]*", CITE.sub(' ', s)) if w[0].isupper() and w.lower() not in _STOP)


def para_adds_nothing(d, k, nm=()):
    nmset = {_stem(x.lower().replace("'s", '')) for x in nm}
    sd, sk = _statement(d), _statement(k)
    wd, wk = _pcws(sd, nmset), _pcws(sk, nmset)
    if len(wd) < 4 or len(wk) < len(wd):
        return False
    miss = wd - wk
    if len(miss) > (1 if len(wd) < 8 else 2) or len(miss) / len(wd) > 0.2:      # read of 30 live hits: the one false hit missed 2 of 6 words ("also", "development")
        return False
    cd = _cites(d)
    if not cd or not cd <= _cites(k):
        return False
    if not _fig_ok(_figs(sd), _figs(sk) | _figs(k)):
        return False
    if (_caps(sd) - nmset - _caps_all(sk)) - {_stem(m) for m in _MONTHS}:
        return False
    return _qual(sd) <= _qual(sk)


def para_pairs(sents, name=''):
    nm = [w for w in re.findall(r"[A-Za-z0-9]{3,}", name or '')]
    items = [(f, s) for f in ('org', 'impact', 'qol') for s in sents.get(f, []) if CITE.search(s) and not s.strip().startswith(_NOEV)]
    out, gone = [], set()
    imp = list(sents.get('impact', []))
    for i, d in enumerate(items):
        if d[1] in gone or (d[0] == 'impact' and _opener(d[1], imp)):
            continue
        for j, k in enumerate(items):
            if j == i or k[1] in gone or k[1] == d[1] or not para_adds_nothing(d[1], k[1], nm):
                continue
            if _PRON.match(k[1]) and not _PRON.match(d[1]):
                continue
            if len(_pcws(_statement(k[1]), set())) > len(_pcws(_statement(d[1]), set())) or j < i:
                gone.add(d[1])
                out.append((d[0], d[1], k[0]))
                break
    return out


# 2. placement: an employee-review site's rating or recommend share sits in the IMPACT summary (it belongs in the quality of life summary). Source: errsweep wrong_summary_placement.
_REVSITE = re.compile(r"\b(?:Glassdoor|Indeed|Kununu|Comparably|InHerSight|Fairygodboss|AmbitionBox|JobTeaser)\b", re.I)
_REVRATE = re.compile(r"\b(?:overall (?:company )?rating|ratings?|rated|rates|(?:\d(?:\.\d)?|four|five|three) (?:out of|of) 5|stars?|would recommend|recommend (?:the|it|this)|recommended)\b", re.I)


def place_review(s):
    return bool(_REVSITE.search(s) and _REVRATE.search(s))


# 3. placement: a staff benefit or perk (a benefits page, paid leave, insurance, tuition help, assistance programme for employees) in the IMPACT summary.
_BEN = re.compile(r"\b(?:employee benefits? (?:page|summary|document|package|guide|program)|benefits? (?:page|summary|document|package|guide)|(?:offers?|offering|provides?|providing|gives?|giving|grants?|lists?)\s+(?:all |its |eligible |full-time |part-time )*(?:employees|staff|faculty|team members|workers|associates)\s+(?:[\w,&\x27 -]{0,50})?(?:health(?:care)? (?:insurance|benefits|coverage)|dental|vision|401\(?k\)?|retirement|pension|paid (?:time off|leave|vacation|holidays?|sick)|parental leave|tuition|employee assistance|flexible (?:schedul|hours|work)|remote work|wellness|childcare|bonus|vacation|PTO)|employees (?:can|may) (?:apply|use|take|receive|access))\b", re.I)
_BEN_BIZ = re.compile(r"\b(?:benefits (?:administration|consulting|brokerage)|employee benefits (?:consult|broker|solution|insurance|and (?:property|casualty|insurance))|Employee Benefits Security Administration)\b", re.I)


_BENTERM = re.compile(r"\b(?:health(?:care)?|medical|dental|vision|insurance|401\(?k\)?|retirement|pension|paid|leave|tuition|assistance program|flexible|remote|wellness|childcare|bonus|vacation|PTO|disability|incentive|reimburse\w*|holidays?|time off|perks|stipend|savings plan)\b", re.I)
_BEN_COMMUNITY = re.compile(r"\bcommunity benefits?\b", re.I)


def place_benefit(s, qol=()):
    """A staff benefit in the impact summary that the quality of life summary ALSO states (two or more benefit terms in common): the same fact in the wrong summary. (A lone benefit sentence in impact is not flagged: golden HonorHealth.)"""
    if not (_BEN.search(s) and _BENTERM.search(s)) or _BEN_BIZ.search(s) or _BEN_COMMUNITY.search(s):
        return False
    mine = {m.lower() for m in _BENTERM.findall(s)}
    return any(len(mine & {m.lower() for m in _BENTERM.findall(o)}) >= 2 for o in qol)


# 4. placement: a bare headcount in the IMPACT summary while the org or quality of life summary states a headcount too (the same figure belongs in org health; it also conflicts with the other count).
_HC = re.compile(r"^(?:The |A |An )?[^,.;\d]{2,90}?\b(?:has|had|employs|employed|lists|reports|gives)\s+(?:a (?:total )?(?:headcount|workforce|staff) of |about |approximately |around |roughly |more than |over |nearly |at least |some )*[\d,]{2,}\s+(?:total |full-time |full time |part-time |permanent )*(?:employees|staff|workers|team members|colleagues|FTEs?)\b(?:(?!\band\b)[^.;]){0,150}\.?\s*$", re.I)
_HC_ANY = re.compile(r"\b[\d,]{2,}\s+(?:total |full-time |full time |part-time |permanent )*(?:employees|staff|workers|team members|FTEs?)\b", re.I)


def _hcnums(t):
    out = []
    for m in _HC_ANY.finditer(CITE.sub('', t)):
        try:
            out.append(int(re.sub(r'\D', '', m.group(0).split()[0])))
        except ValueError:
            pass
    return out


def place_headcount(s, others):
    """Narrowed 2026-12-03 (independent read: 14 of 30 real, the figure-for-figure repeats): a bare headcount sentence in the impact summary is flagged only when another sentence states the SAME figure (within 3%): the same fact in the wrong summary. A different figure is a source conflict, not a placement fault (the conflicting-headcount rules and the writers decide which source stands)."""
    b = CITE.sub('', s).strip()
    if not _HC.search(b):
        return False
    vm = re.search(r"\b(?:has|had|employs|employed|lists|reports|gives)\s+(?:a (?:total )?(?:headcount|workforce|staff) of |about |approximately |around |roughly |more than |over |nearly |at least |some )*[\d,]{2,}", b, re.I)
    if vm and re.search(r"\b(?:is|are|was|as|and|describes|provider|partner|which|that)\b", b[:vm.start()], re.I):      # the sentence also says what the employer is or does
        return False
    tail = re.split(r",?\s*(?:according to|says|states)\b", b[vm.start():] if vm else b, maxsplit=1)[0] if vm else b
    if re.search(r"\b(?:across|beds|sites|locations|countries|offices|in \d{1,3}\b|working|spread|serving|including|of (?:whom|them)|operating|up from|down from|compared|and)\b", tail, re.I):      # a headcount sentence that also carries another fact
        return False
    if re.search(r"\b(?:differ\w*|conflict\w*|disagree\w*|range[sd]?|estimate\w*)\b", b, re.I):      # a conflict / estimate sentence is not a repeat
        return False
    after = re.search(r"\b[\d,]{2,}\s+(?:total |full-time |full time |part-time |permanent )*(?:employees|staff|workers|team members|colleagues|FTEs?)\b(.*)$", b, re.I)
    rest = after.group(1).strip() if after else ''
    attr = re.split(r",?\s*(?:according to|its \w+ (?:page )?says|says|states)\b", rest, maxsplit=1, flags=re.I)
    if attr[0].strip(' ,') and not re.match(r"^(?:worldwide|globally|in total|total|for (?:the |its )?[\w\x27 -]{1,40}|on (?:the |its )?(?:company )?profile)$", attr[0].strip(' ,'), re.I):      # an extra fact (a scope, a role count, a profile description)
        return False
    if len(attr) > 1 and (re.search(r"\b(?:that|which|who|describes|describing|as a|where|with)\b", attr[1], re.I) or len(attr[1].split()) > 12):
        return False
    mine = _hcnums(s)
    return any(_hc_adds_nothing(s, o, mine) for o in others)


_HC_SRC = re.compile(r"\b(?:LinkedIn|Revelio|Forbes|Indeed|Glassdoor|Built ?In|Rocketreach|ZoomInfo|Crunchbase|Zippia|Owler|Wikipedia|Dun ?& ?Bradstreet|Comparably|Kununu|Growjo|Craft)\b", re.I)
_HC_OWN = re.compile(r"\b(?:own|its|the (?:company|city|municipality|hospital|firm|agency)'?s?)\s+(?:own\s+)?(?:web ?site|site|about page|careers? page|jobs? page|job page|pages?)\b|\bown (?:web ?site|about page|pages?)\b", re.I)
_HC_DATE = re.compile(r"\b(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+(?:\d{1,2},?\s+)?)?(?:19|20)\d\d\b|\b(?:as of|updated|dated)\b", re.I)


def _hc_adds_nothing(s, o, mine):
    """Narrowed again 2026-12-03 (independent read of the first narrowing: 25 of 30 real; false when the flagged sentence carried a date, a different source or an own-site attribution the twin lacks, or a figure only near the twin's): the other sentence must state the SAME figure exactly, cite every source number the flagged one cites, name every site / own-page attribution and every date the flagged one names."""
    if not any(a in _hcnums(o) for a in mine):
        return False
    cs = {int(x) for x in re.findall(r"\[(\d+)\]", s)}
    co = {int(x) for x in re.findall(r"\[(\d+)\]", o)}
    if not cs or not cs <= co:
        return False
    bs, bo = CITE.sub('', s), CITE.sub('', o)
    if {m.lower().replace(' ', '') for m in _HC_SRC.findall(bs)} - {m.lower().replace(' ', '') for m in _HC_SRC.findall(bo)}:
        return False
    if _HC_OWN.search(bs) and not _HC_OWN.search(bo):
        return False
    return all(m.group(0).lower() in bo.lower() for m in _HC_DATE.finditer(bs))


# 5. a sentence that only says a page or section exists ("The company's own website has a Visita Virtual page", "The hospital has a career and training section on its own website") in the IMPACT summary: no fact about the employer.
_PAGE = re.compile(r"\b(?:lists|publishes|has|carries|features|hosts)\s+(?:a|an|the|its)\s+(?:[\w\x27\u2019&-]+\s+){0,3}(?:page|pages|section|webpage)\b", re.I)


def page_pointer(s):
    b = CITE.sub('', s)
    m = _PAGE.search(b)
    if m and re.match(r"\s+(?:covering|covers|describing|describes|explaining|setting|listing|giving|showing|detailing|that|which|with)\b", b[m.end():], re.I):
        return False      # the page's content is stated (golden West Virginia University)
    return bool(m) and not re.search(r"\b(?:\d[\d,.]*\s*(?:%|percent|million|billion|employees|staff|patients|students|clients|members|jobs|beds)|rated|rating|score|award|accredit|certif)\b", b, re.I)


# 6. a street address or registry identifier as the whole point of an IMPACT sentence ("The company's own website gives its address as Wieseder Straße 19 in Friedeburg", "A grants directory lists X under EIN 77-0475165", "registered on February 13, 2007 in the System for Award Management"): it says nothing about the employer's work.
_IDENT = re.compile(r"\b(?:(?:gives|lists|shows|records|has)\s+(?:its|the|an?)\s+(?:[a-z]+\s+)?address\s+(?:as|at)\s+[^.]{0,60}\d|(?:under|with|has|is|as)\s+(?:its\s+)?(?:EIN|NPI(?: number)?|SIREN(?: registration)? number|DUNS(?: number)?|UEI|CAGE code|company number|registration number|tax ID)\s*:?\s*(?:is\s+|as\s+)?[0-9][0-9 .-]{5,}|registered (?:on|in) [^.]{0,40}(?:System for Award Management|SAM\b))", re.I)


_IDENT_EXTRA = re.compile(r"\b(?:and|which|that|while|whose|mission|years?|since|founded|501\s*\(?c\)?|nonprofit|non-profit|foundation|B\.?V\.?|GmbH|status|active|classe?s?|classified|exempt\w*|organi[sz]ation|serves?|serving|provides?|offers?|operates?|runs?|employs?|staff|patients|students|clients|is an?|is the|centre|center|hospital|rehabilitation)\b|[;:]", re.I)


def identifier_only(s):
    """Narrowed 2026-12-03 (independent read: 25 of 30 real; false when the sentence also carried mission, services or legal type): flagged only when the identifier / address IS the whole sentence (one clause, at most 32 words after the attribution tail is cut, none of the words that add a legal type, activity, status or date range)."""
    b = CITE.sub('', s)
    if not _IDENT.search(b):
        return False
    b = re.sub(r",?\s*according to [^,.]*$", '', b.strip().rstrip('.'), flags=re.I)
    b = re.sub(r"^according to [^,]*,\s*", '', b, flags=re.I)
    return len(b.split()) <= 32 and not _IDENT_EXTRA.search(b)


# 7. a sentence that only quotes the employer's slogan, tagline or motto (no other fact: no figure besides the citation markers): marketing copy, nothing a reader can check.
_TAG = re.compile(r"\b(?:tagline|slogan|motto|strapline|catchphrase)\b", re.I)


def tagline_only(s):
    b = CITE.sub(' ', s)
    return bool(_TAG.search(b)) and not re.search(r"\d|greenwash|accused|criticis|controvers|lawsuit|campaign", b, re.I)


# 8. placement: a vacancy (a job ad, an open-role count, "seeks a teacher") in the IMPACT summary: recruitment information, not what the employer does. (A workplace-award placement rule was tried and REJECTED: it failed golden futurecare and qualcomm, and 608 live sentences.)
_JOBAD = re.compile(r"\b(?:seeks?|is recruiting|are recruiting|is hiring|are hiring|advertises|advertised|is advertising|lists? (?:\w+ ){0,3}(?:open|current|job|vacan)\w*|has (?:\w+ ){0,3}open (?:roles|positions|jobs|vacancies)|job (?:ads?|listing|posting)s? (?:for|lists|shows|advertises))\b[^.]{0,100}\b(?:role|post|position|job|vacanc|opening|teacher|nurse|engineer|analyst|accountant|manager|assistant|specialist|technician)\w*", re.I)
_AWARD = re.compile(r"\b(?:named|ranked|certified|recogni[sz]ed|honou?red|won|wins|earned|listed|is|as)\b[^.]{0,80}\b(?:Best Places to Work|Great Place to Work|Top Workplaces?|Best Workplaces?|Best Employers?|Best Companies to Work|Best Nonprofits to Work|Employer of Choice|top workplace)\b", re.I)


_JOBAD_BUSINESS = re.compile(r"\b(?:placed|placement|staffing|recruiter for|recruits? for|recruiting for|on behalf of|clients?|consortium|programmes?|programs?|services?|covers?|covering|serv(?:es|ing)|provides?|providing|offers? (?:care|support|therapy|training)|works? (?:in|with)|founded|since \d{4}|including|such as|families|older people|disabilit\w+|patients|therapy|therapist|care for|hospitals?|agencies|facilities|schools|districts|nationwide|across|empowers?|helps?|educat\w*|builds?|delivers?|runs|operates|where|seeks? to|mission)\b", re.I)


def jobad_only(s):
    """Narrowed 2026-12-03 (independent read: 25 of 30 real; false when the sentence also states what the employer does, its work areas or services, or says it recruits for a client): a vacancy sentence is flagged only when it holds nothing beyond the vacancy (role, place, date, board, terms)."""
    b = CITE.sub('', s)
    return bool(_JOBAD.search(b)) and not _JOBAD_BUSINESS.search(b) and len(b.split()) <= 40


def findings(sents, sources, add, *_a, **_k):
    _rp = repeat_pairs(sents)      # once (it was computed twice)
    for f, s, pf in _rp:
        add('rs_repeat', (f, s, pf))
    _already = {s for f, s, pf in _rp}
    for f, s, pf in para_pairs(sents, _k.get('name') or ''):
        if s not in _already:
            add('rs_repeat_para', (f, s, pf))
    allsent = [x for f in ('org', 'impact', 'qol') for x in sents.get(f, [])]
    for s in sents.get('impact', []):
        if s.strip().startswith(_NOEV) or not CITE.search(s):
            continue
        if place_review(s):
            add('rs_place_review', ('impact', s))
        if place_benefit(s, sents.get('qol', [])):
            add('rs_place_benefit', ('impact', s))
        if place_headcount(s, [o for o in allsent if o != s]):
            add('rs_place_headcount', ('impact', s))
        if page_pointer(s):
            add('rs_page_pointer', ('impact', s))
        if jobad_only(s):
            add('rs_place_jobad', ('impact', s))
        if identifier_only(s):
            add('rs_identifier', ('impact', s))
    for f in ('org', 'impact', 'qol'):
        for s in sents.get(f, []):
            if CITE.search(s) and not s.strip().startswith(_NOEV) and tagline_only(s):
                add('rs_tagline', (f, s))


def fails(out, prefix='errsweep:'):
    """Dump the FAILS rows (admitted by the door, not excused) of the failure kinds starting with `prefix` to a json file."""
    import resubmit as RS
    import dropped_queue as DQ
    c = DQ.conn()
    rows = c.execute('SELECT rowid, key, field, sentence, sha, reviewed, rule, standing, failure_kind, failure_note FROM dropped_sentences ORDER BY key, rowid').fetchall()
    c.close()
    seen, uniq = set(), []
    for r in rows:
        k = (r[1], (r[3] or '').strip())
        if k in seen or not (r[3] or '').strip():
            continue
        seen.add(k)
        uniq.append(r)
    blocked = RS._blocked()
    by = {r[0]: r for r in uniq}
    import multiprocessing as mp
    chunks, cur = [], []
    for r in uniq:
        if len(cur) >= RS.CHUNK_ROWS and cur[-1][1] != r[1]:
            chunks.append(cur)
            cur = []
        cur.append(r)
    if cur:
        chunks.append(cur)
    RS.signature()
    res = {}
    pool = mp.get_context('fork').Pool(RS.WORKERS)
    try:
        for part in pool.imap_unordered(RS._chunk, [([x[:8] for x in ch], None) for ch in chunks]):
            for rid, cls, lab, why in part:
                res[rid] = (cls, lab)
    finally:
        pool.terminate()
    outl = []
    for rid, r in by.items():
        if rid not in res:
            continue
        cls, lab = res[rid]
        if cls is None:
            cls, lab = RS.final(r[5], r[6] or '', r[1], r[3], blocked)
        if cls == 'fails' and (r[8] or '').startswith(prefix):
            outl.append({'id': rid, 'key': r[1], 'field': r[2], 'sentence': r[3], 'kind': r[8], 'note': r[9], 'rule': r[6], 'reviewed': r[5], 'standing': r[7]})
    Path(out).write_text(json.dumps(outl))
    return len(outl)


def livedump(out):
    """Every stored sentence of every employer (key, field, sentence, whether it ever failed a check) to a jsonl file; read only."""
    import lean_db as L
    import dropped_queue as DQ
    c = DQ.conn()
    dropped = {(r[0], (r[1] or '').strip()) for r in c.execute('SELECT key, sentence FROM dropped_sentences')}
    c.close()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    n = 0
    with open(out, 'w') as fh:
        for key, o, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
            for f, t in (('org', o), ('impact', i), ('qol', q)):
                for s in L.split_sentences(re.sub(r'\s+', ' ', t or '').strip()):
                    fh.write(json.dumps({'key': key, 'field': f, 's': s, 'failed': (key, s.strip()) in dropped}) + '\n')
                    n += 1
    return n


def evaluate(failsfile, livefile, outfile):
    """Run findings() per employer (all its stored sentences) and write per-rule hit lists: FAILS rows hit (by id), live sentences hit (never failed a check), and failed live sentences hit."""
    res = {}
    by = {}
    for line in open(livefile):
        x = json.loads(line)
        by.setdefault(x["key"], []).append(x)
    fl = {}
    for x in json.loads(Path(failsfile).read_text()):
        fl.setdefault(x["key"], []).append(x)
    for key, rows in by.items():
        sents = {"org": [], "impact": [], "qol": []}
        for x in rows:
            sents[x["field"]].append(x["s"])
        got = []
        findings(sents, {}, lambda r, v: got.append((r, v[1])), name=key)
        if not got:
            continue
        failed = {x["s"] for x in rows if x["failed"]}
        for r, s in got:
            d = res.setdefault(r, {"fails": [], "live": [], "liveFailed": 0})
            if s in failed:
                d["liveFailed"] += 1
            else:
                d["live"].append([key, s])
            for fx in fl.get(key, []):
                if fx["sentence"].strip() == s.strip():
                    d["fails"].append(fx["id"])
    Path(outfile).write_text(json.dumps(res))
    return {r: (len(d["fails"]), len(d["live"]), d["liveFailed"]) for r, d in res.items()}


def renorule(path):
    """Record a per-row norule reason for FAILS rows (including rows marked with a weak rule such as opening_unswept, which are reopened first). File: [{"id","reason","text"}]."""
    import dropped_queue as DQ
    rows = json.loads(Path(path).read_text())
    c = DQ.conn()
    done = 0
    for r in rows:
        k = c.execute("SELECT key, sentence FROM dropped_sentences WHERE rowid = ?", (r["id"],)).fetchone()
        ids = [x[0] for x in c.execute("SELECT rowid FROM dropped_sentences WHERE key = ? AND sentence = ?", k)] if k else [r["id"]]
        with c:
            c.executemany("UPDATE dropped_sentences SET reviewed = 0 WHERE rowid = ?", [(i,) for i in ids])
        done += DQ.norule(ids, r["reason"], r["text"])["recorded"]
    c.close()
    return done


def measure(out):
    """Read only: for every dropped sentence of kind rs_repeat*, would the narrowed rule have dropped it, given the sentences still stored for its employer? Writes the ones it would NOT (key, field, sentence, twin) as jsonl."""
    import lean_db as L
    import dropped_queue as DQ
    c = DQ.conn()
    rows = c.execute("SELECT key, field, sentence FROM dropped_sentences WHERE failure_kind LIKE 'rs_repeat%'").fetchall()
    c.close()
    by = {}
    for k, f, s in rows:
        by.setdefault(k, []).append((f, s))
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    n = would = missing = 0
    with open(out, 'w') as fh:
        for key, o, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
            if key not in by:
                continue
            live = [(f, s) for f, t in (('org', o), ('impact', i), ('qol', q)) for s in L.split_sentences(re.sub(r'\s+', ' ', t or '').strip())]
            for f, s in by.pop(key):
                n += 1
                twin = [x for x in live if x[1].strip() != s.strip() and adds_nothing(s, x[1]) and not (_PRON.match(x[1]) and not _PRON.match(s))]
                imp0 = next((x[1] for x in live if x[0] == 'impact'), '')
                if twin and f == 'impact' and _PRON.match(imp0) and not _PRON.match(s):      # the live impact opener is a pronoun sentence: the dropped one was the opener
                    twin = []
                if twin:
                    would += 1
                    open(out + '.flag', 'a').write(json.dumps({'key': key, 'field': f, 'sentence': s, 'twin': twin[0][1]}) + '\n')
                    continue
                best = max(live, key=lambda x: len(_cws(s) & _cws(x[1])) / max(1, len(_cws(s))), default=(None, ''))
                fh.write(json.dumps({'key': key, 'field': f, 'sentence': s, 'twin': best[1], 'twinField': best[0]}) + '\n')
    missing = sum(len(v) for v in by.values())
    return {'rows': n + missing, 'employerMissing': missing, 'wouldDrop': would, 'wouldNotDrop': n - would}


def reeval(out):
    """Read only: for the earlier-dropped rows of rs_place_jobad / rs_identifier / rs_place_headcount, would the narrowed rule still flag the sentence (headcount: against the employer's stored sentences)? Writes the still-flagged rows to out.<rule>.jsonl and prints counts."""
    import lean_db as L
    import dropped_queue as DQ
    c = DQ.conn()
    rows = {r: c.execute("SELECT key, field, sentence FROM dropped_sentences WHERE failure_kind LIKE ?", (r + '%',)).fetchall() for r in ('rs_place_jobad', 'rs_identifier', 'rs_place_headcount')}
    c.close()
    need = {k for rr in rows['rs_place_headcount'] for k in (rr[0],)}
    live = {}
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    for key, o, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if key in need:
            live[key] = [s for t in (o, i, q) for s in L.split_sentences(re.sub(r'\s+', ' ', t or '').strip())]
    res = {}
    for rule, fn in (('rs_place_jobad', lambda k, s: jobad_only(s)), ('rs_identifier', lambda k, s: identifier_only(s)), ('rs_place_headcount', lambda k, s: place_headcount(s, [x for x in live.get(k, []) if x.strip() != s.strip()]))):
        n = 0
        with open(f'{out}.{rule}.jsonl', 'w') as fh:
            for k, f, s in rows[rule]:
                if fn(k, s):
                    n += 1
                    fh.write(json.dumps({'key': k, 'field': f, 'sentence': s}) + '\n')
        res[rule] = (len(rows[rule]), n)
    return res


REEVAL_RULES = ('rs_repeat', 'rs_place_jobad', 'rs_identifier', 'rs_place_headcount')


def reeval_historic(rule):
    """Uniform re-evaluation hook of the golden gate's historic share (the owner's 5% limit is unchanged): the distinct employers whose earlier-dropped rows (the style pull's drops of `rule`) the CURRENT, narrowed rule would still flag.
    A row whose employer has no stored sentences left (or, for rs_repeat, no stored twin; for the headcount rule no stored sentences) cannot be shown narrower, so its employer still counts (conservative). Read only. Returns a set of employer keys, or None when the rule has no hook."""
    import lean_db as L
    import dropped_queue as DQ
    rule = re.sub(r'^style:', '', rule)
    if rule not in REEVAL_RULES:
        return None
    c = DQ.conn()
    rows = c.execute("SELECT key, field, sentence FROM dropped_sentences WHERE dropped_by LIKE 'style_rules.pull%' AND (failure_kind IN (?, ?) OR failure_kind LIKE ? || '+%' OR failure_kind LIKE 'style:' || ? || '+%')", (rule, 'style:' + rule, rule, rule)).fetchall()
    c.close()
    need = {r[0] for r in rows}
    live = {}
    if rule in ('rs_repeat', 'rs_place_headcount'):
        sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        for key, o, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
            if key in need:
                live[key] = [(f, s) for f, t in (('org', o), ('impact', i), ('qol', q)) for s in L.split_sentences(re.sub(r'\s+', ' ', t or '').strip())]
        sdb.close()
    taken = set()
    for key, f, s in rows:
        if key in taken:
            continue
        lv = live.get(key)
        if rule == 'rs_place_jobad':
            still = jobad_only(s)
        elif rule == 'rs_identifier':
            still = identifier_only(s)
        elif not lv:
            still = True
        elif rule == 'rs_place_headcount':
            still = bool(place_headcount(s, [x[1] for x in lv if x[1].strip() != s.strip()]))
        else:
            twin = [x for x in lv if x[1].strip() != s.strip() and adds_nothing(s, x[1]) and not (_PRON.match(x[1]) and not _PRON.match(s))]
            imp0 = next((x[1] for x in lv if x[0] == 'impact'), '')
            if twin and f == 'impact' and _PRON.match(imp0) and not _PRON.match(s):
                twin = []
            still = bool(twin) or not any(x[1].strip() != s.strip() for x in lv) or not _has_twin_candidate(s, lv)
        if still:
            taken.add(key)
    return taken


def _has_twin_candidate(s, live):
    """No stored sentence resembles the dropped one at all (a rewrite replaced it): it cannot be refuted, so it still counts."""
    cw = _cws(s)
    return any(len(cw & _cws(x[1])) / max(1, len(cw)) >= 0.5 for x in live if x[1].strip() != s.strip())


def hits(livefile, out):
    """Read only: the narrowed rs_repeat's hits on a livedump file, with each hit's twin, as jsonl; returns (hits, employers with a hit, employers)."""
    by = {}
    for line in open(livefile):
        x = json.loads(line)
        by.setdefault(x['key'], []).append(x)
    import handreview as _HR
    vis = set(_HR.visible())
    n = emp = 0
    with open(out, 'w') as fh:
        for key, rows in by.items():
            if key not in vis:
                continue
            sents = {'org': [], 'impact': [], 'qol': []}
            for x in rows:
                sents[x['field']].append(x['s'])
            got = repeat_pairs(sents)
            emp += bool(got)
            for f, s, pf in got:
                tw = [o for ff in ('org', 'impact', 'qol') for o in sents[ff] if o != s and adds_nothing(s, o)]
                fh.write(json.dumps({'key': key, 'field': f, 'sentence': s, 'twin': tw[0] if tw else ''}) + '\n')
                n += 1
    return n, emp, len(vis & set(by))


def selftest():
    bad = []
    pos = {
        'rs_repeat': {'org': ['ArchCare\'s seven facilities and programs were certified by Great Place to Work, according to its press release dated January 20, 2022 [152].', 'Seven ArchCare facilities and programs were certified by Great Place to Work, according to an ArchCare press release dated January 20, 2022 [152].']},
        'rs_place_review': {'impact': ['An Indeed page gives Scooter\'s Coffee an overall rating of 3.0 from 1,094 reviews, updated August 2026 [8].']},
        'rs_place_benefit': {'impact': ['Oxfam America offers an employee assistance program, generous paid time off, paid sick days and bereavement leave, its employee benefits page says [45].'], 'qol': ['Employees get paid time off, paid sick days and an employee assistance program, according to its benefits page [45].']},
        'rs_place_headcount': {'impact': ['The company has 52 employees, according to its LinkedIn page [4].'], 'org': ['It has about 52 employees, according to a LinkedIn page [4].']},
        'rs_page_pointer': {'impact': ['The hospital has a career and training section on its own website [4].']},
        'rs_identifier': {'impact': ['The district\'s own website gives its address as 200 Glass Ave., Hopkinsville, KY 42240 [4].']},
        'rs_place_jobad': {'impact': ['A job board listing advertises a physiotherapist post at the Nuernberg site [9].']},
        'rs_tagline': {'org': ['The company\'s LinkedIn page carries the tagline Quality Home Care You Can Trust [3].']}}
    neg = [{'org': ['The firm has 40 staff, according to its website [1].', 'The firm was founded in 1995, according to a press release [2].']},
           {'impact': ['The company has 52 employees, according to its LinkedIn page [4].'], 'org': ['It runs 12 clinics in Ohio, according to its website [2].']},      # a headcount alone is not flagged
           {'impact': ['Oxfam America offers an employee assistance program and paid time off, its benefits page says [45].']},      # a lone benefit sentence is not flagged (golden HonorHealth)
           {'impact': ['West Virginia University\'s Information Technology Services publishes a Security Policies page covering computer security incident response, according to a wvu.edu page [3].']},
           {'impact': ['The company has 52 employees, according to its LinkedIn page [4].'], 'org': ['It has about 500 employees, according to its website [2].']},
           {'impact': ['Headcounts on record differ: its own website says it has over 1,000 employees [1][2].'], 'org': ['A profile gives 1,700 and the site over 1,000 employees [1][2].']},      # attributed conflict
           {'impact': ['NuScale has approximately 470 total employees worldwide as of June 2026, according to a Revelio Labs workforce data page [10].'], 'org': ['NuScale has about 470 employees worldwide, according to Revelio Labs, a workforce data site [10].']},      # date lost
           {'impact': ['The company has 52 employees, according to Built In [3].'], 'org': ['It has 52 employees, according to its own pages [3].']},      # source differs
           {'impact': ['The firm has 5,760 employees, according to Built In [3].'], 'org': ['The firm has 5,853 employees, according to LinkedIn [4].']},      # different figures
           {'impact': ['The company has 52 employees, according to its own website [3].'], 'org': ['It has 52 employees, according to a LinkedIn page [3].']},      # own-site attribution differs      # a different figure is a source conflict, not a placement fault
           {'impact': ['A solar power company is described on its page [1].', 'The solar power company is described on its page, with systems for businesses [1].']},      # the impact opener is never dropped as a repeat
           {'impact': ['Hutco has placed skilled craftsmen and professionals in contract and direct-hire jobs nationwide since 1986, and advertises a marine shipyard recruiter role in Harvey, Louisiana, according to a job listing [4].']},      # also says what it does
           {'impact': ['Its career portal advertises positions with VA hospitals, military treatment facilities and federal agencies [3].']},
           {'impact': ['ADMR advertises a permanent home-care post in Vitré that covers housework and upkeep for families and older people, according to a job-listing site [4].']},
           {'impact': ['It is a 501(c)(3) organization with EIN 95-2833205, and its own site says its mission has run for more than 55 years [130][7].']},      # legal type and mission beside the id
           {'impact': ['The Eulerpool company profile lists the firm as a Belgian B.V. with registration number 0651.712.019 and an active status [1].']},
           {'impact': ['The company empowers utilities and their customers to create a clean energy future, according to a job listing for the associate general counsel role [35].']},
           {'impact': ['Harvey Mudd College seeks to educate engineers, scientists and mathematicians, according to the college\'s own website [59].']},
           {'impact': ['The AWO job site advertises nursing posts in Höchstädt, where the association says it runs 22 care homes [7].']},
           {'impact': ['A LinkedIn page describes it as a global recruitment partner for brands and lists 52 employees [6].'], 'org': ['It has 52 employees, according to its website [2].']},
           {'impact': ['The hospital is the cantonal hospital of Fribourg and employs some 3,800 staff, according to its own about page [3].'], 'org': ['It has 3,800 staff, according to its website [2].']},
           {'impact': ['The Klinik Rosenhof in Bad Birnbach is an orthopaedic rehabilitation centre, according to a directory entry that lists its address as Brunnaderstraße 24 84364 Bad Birnbach [1].']},
           {'impact': ['The hospital has about 400 staff across its 140 beds, according to its careers site [1].'], 'org': ['It has 400 staff, according to its website [2].']},
           {'impact': ['Its foundation has held a US tax exemption since June 2004, under EIN 20-0097189 [140].']},
           {'org': ['An Indeed page gives Acme an overall rating of 3.0 from 1,094 reviews, updated August 2026 [8].', 'A Glassdoor page gives Acme an overall rating of 3.9 from 94 reviews, updated May 2026 [9].']}]      # reviews in the right summary; different figures
    for d, k in (('The service district is a public agency serving ten districts in Coos Bay, Oregon, according to its website [4].', 'The service district is a public agency serving ten districts in Oregon counties, according to its website [4].'),
                 ('The agency asked police to investigate burning of waste by its own staff, which it considers probable, according to a press release [16].', 'The agency asked police to investigate burning of waste, according to a press release dated June 2022 [16].'),
                 ('The agency asked police to investigate burning of waste, according to a press release dated June 2022 [16].', 'The agency asked police to investigate burning of waste at the site, according to a press release dated June 2022 [17].')):
        if adds_nothing(d, k):
            bad.append('narrowed rs_repeat dropped information: ' + d[:50])
    if not adds_nothing('The agency asked police to investigate burning of waste, according to a press release dated June 2022 [16].', 'The agency asked police to investigate burning of waste at the Repovesi site, according to a press release dated June 2022 [16].'):
        bad.append('narrowed rs_repeat missed a strict subset')
    for rule, sents in pos.items():
        got = []
        findings({'org': [], 'impact': [], 'qol': [], **sents}, {}, lambda r, v: got.append(r))
        if rule not in got:
            bad.append(f'{rule} missed')
    for sents in neg:
        got = []
        findings({'org': [], 'impact': [], 'qol': [], **sents}, {}, lambda r, v: got.append(r))
        if got:
            bad.append(f'{got} wrongly on {str(sents)[:70]}')
    return bad


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['selftest']:
        b = selftest()
        print('rules_dropped_style selftest', 'FAIL ' + '; '.join(b) if b else 'ok')
    elif a[:1] == ['renorule']:
        print(renorule(a[1]))
    elif a[:1] == ['livedump']:
        print(livedump(a[1]))
    elif a[:1] == ['hits']:
        print(hits(a[1], a[2]))
    elif a[:1] == ['reeval']:
        print(reeval(a[1]))
    elif a[:1] == ['historic']:
        print({r: len(reeval_historic(r)) for r in REEVAL_RULES})
    elif a[:1] == ['measure']:
        print(measure(a[1]))
    elif a[:1] == ['para']:      # debug: para "D sentence" "K sentence" [name]: the rs_repeat_para verdict and the sets it compared
        a = [x.replace('~', ' ') for x in a]
        _nm = {_stem(x.lower().replace("'s", '')) for x in re.findall(r"[A-Za-z0-9]{3,}", a[3] if len(a) > 3 else '')}
        _sd, _sk = _statement(a[1]), _statement(a[2])
        print(repr(_sd), repr(_sk))
        print(para_adds_nothing(a[1], a[2], re.findall(r"[A-Za-z0-9]{3,}", a[3] if len(a) > 3 else '')), sorted(_pcws(_sd, _nm) - _pcws(_sk, _nm)), sorted(_figs(_sd) - _figs(_sk)), sorted(_caps(_sd) - _nm - _caps_all(_sk)), sorted(_qual(_sd) - _qual(_sk)), _cites(a[1]) - _cites(a[2]), len(_pcws(_sd, _nm)), len(_pcws(_sk, _nm)))
    elif a[:1] == ['eval']:
        print(evaluate(a[1], a[2], a[3]))
    elif a[:1] == ['fails']:
        print(fails(a[1], a[2] if len(a) > 2 else 'errsweep:'))
